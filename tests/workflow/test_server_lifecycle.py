"""Loopback end-to-end lifecycle & security tests for WorkbenchServer across the /api/* endpoints."""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.workflow import jobs
from citesieve.workflow.server import create_server


def _request(
    port: int,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    host_header: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        req_headers = {"Host": host_header if host_header is not None else f"127.0.0.1:{port}"}
        if headers:
            req_headers.update(headers)
        encoded: bytes | None = None
        if body is not None:
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
            req_headers["Content-Length"] = str(len(encoded))
        conn.putrequest(method, path, skip_host=True)
        for k, v in req_headers.items():
            conn.putheader(k, v)
        conn.endheaders(encoded)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
    finally:
        conn.close()


@pytest.mark.loopback
@pytest.mark.parametrize("terminal_status", ["cancelled", "failed"])
def test_incomplete_workbench_job_refuses_exports(
    terminal_status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    result_published = threading.Event()
    finish_audit = threading.Event()

    def verify(entries: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        result = jobs.unverified_reference(entries[0], RuntimeError("source unavailable"), lang="en")
        kwargs["on_result"](result)
        result_published.set()
        if not finish_audit.wait(timeout=10):
            raise RuntimeError("test did not release the audit")
        if terminal_status == "failed":
            raise RuntimeError("audit failed")
        return [result]

    monkeypatch.setattr(jobs, "PROGRESS_INTERVAL", 0)
    monkeypatch.setattr(jobs, "verify_entries", verify)
    monkeypatch.setattr(
        jobs,
        "review_reference",
        lambda entry, result, **kwargs: {**result, "evidence_id": "followed-up"},
    )
    server = create_server(host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    headers = {"X-CiteSieve-Token": server.token}
    try:
        st, _, raw = _request(
            server.server_port,
            "POST",
            "/api/jobs",
            body={
                "filename": "refs.bib",
                "entries": [
                    {"ID": "first", "ENTRYTYPE": "article", "title": "First"},
                    {"ID": "second", "ENTRYTYPE": "article", "title": "Second"},
                ],
                "settings": {"follow_up": False, "cache": False},
            },
            headers=headers,
        )
        assert st == 202
        path = f"/api/jobs/{json.loads(raw)['id']}"
        assert result_published.wait(timeout=5)
        st, _, raw = _request(server.server_port, "POST", f"{path}/delete", headers=headers)
        assert st == 409
        assert json.loads(raw)["code"] == "JOB_ACTIVE"

        def assert_export_conflict(status: str) -> None:
            for method, suffix in [
                *(("GET", f"export/{fmt}") for fmt in ("html", "md", "json", "csv", "bib", "patch")),
                ("POST", "revise"),
                ("POST", "enrich"),
            ]:
                st, response_headers, raw = _request(
                    server.server_port,
                    method,
                    f"{path}/{suffix}",
                    body={} if method == "POST" else None,
                    headers=headers,
                )
                assert st == 409, (suffix, raw)
                assert "content-disposition" not in response_headers
                payload = json.loads(raw)
                assert payload["code"] == "JOB_NOT_COMPLETED"
                assert status in payload["error"]

        def wait_for_terminal_job() -> dict[str, Any]:
            for _ in range(100):
                st, _, raw = _request(server.server_port, "GET", path, headers=headers)
                assert st == 200
                snapshot = json.loads(raw)
                if snapshot["status"] != "running":
                    return snapshot
                time.sleep(0.01)
            pytest.fail("Audit did not settle")

        assert_export_conflict("running")
        if terminal_status == "cancelled":
            st, _, _ = _request(server.server_port, "POST", f"{path}/cancel", headers=headers)
            assert st == 200
        finish_audit.set()
        snapshot = wait_for_terminal_job()
        assert snapshot["status"] == terminal_status
        assert snapshot["report"]["run"]["completed"] is False
        assert snapshot["report"]["references"][0]["key"] == "first"
        assert_export_conflict(terminal_status)

        st, _, raw = _request(
            server.server_port,
            "POST",
            f"{path}/continue",
            body={"keys": ["first"]},
            headers=headers,
        )
        assert st == 202
        assert json.loads(raw)["target_keys"] == ["first"]
        snapshot = wait_for_terminal_job()
        assert snapshot["status"] == terminal_status
        assert snapshot["report"]["run"]["completed"] is False
        assert snapshot["report"]["references"][0]["evidence_id"] == "followed-up"
        assert_export_conflict(terminal_status)
    finally:
        finish_audit.set()
        server.shutdown()
        server.server_close()


@pytest.mark.loopback
def test_history_deletion_prevents_a_delayed_snapshot_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        jobs,
        "verify_entries",
        lambda entries, **kwargs: [
            jobs.unverified_reference(entries[0], RuntimeError("source unavailable"), lang="en")
        ],
    )
    pending_write = threading.Event()
    release_write = threading.Event()
    original_write = jobs.AuditJobs._write_snapshot

    def delay_final_write(
        manager: jobs.AuditJobs, job_id: str, version: int, encoded: str
    ) -> None:
        if json.loads(encoded)["status"] == "completed":
            pending_write.set()
            assert release_write.wait(timeout=10)
        original_write(manager, job_id, version, encoded)

    monkeypatch.setattr(jobs.AuditJobs, "_write_snapshot", delay_final_write)
    server = create_server(port=0, state_dir=tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    headers = {"X-CiteSieve-Token": server.token}
    try:
        assert _request(port, "GET", "/api/jobs")[0] == 403
        st, _, raw = _request(
            port,
            "POST",
            "/api/jobs",
            body={
                "filename": "refs.bib",
                "entries": [{"ID": "first", "ENTRYTYPE": "article", "title": "First"}],
                "settings": {"follow_up": False, "cache": False},
            },
            headers=headers,
        )
        assert st == 202
        job_id = json.loads(raw)["id"]
        delete_path = f"/api/jobs/{job_id}/delete"
        assert pending_write.wait(timeout=5)
        assert server.jobs.snapshots.path(job_id).exists()

        st, _, raw = _request(port, "GET", "/api/jobs", headers=headers)
        assert st == 200
        [summary] = json.loads(raw)["jobs"]
        assert summary == {
            "id": job_id,
            "filename": "refs.bib",
            "status": "completed",
            "created_at": summary["created_at"],
            "updated_at": summary["updated_at"],
            "progress": {"checked": 1, "total": 1, "phase": "completed"},
            "risk_counts": server.jobs.get(job_id)["report"]["summary"]["risk_counts"],
        }
        assert _request(port, "POST", delete_path)[0] == 403
        st, _, raw = _request(port, "POST", delete_path, headers=headers)
        assert st == 200
        assert json.loads(raw) == {"id": job_id, "deleted": True}
        assert _request(port, "POST", delete_path, headers=headers)[0] == 404
        assert _request(port, "GET", f"/api/jobs/{job_id}", headers=headers)[0] == 404
        st, _, raw = _request(port, "GET", "/api/jobs", headers=headers)
        assert st == 200
        assert json.loads(raw) == {"jobs": []}
    finally:
        release_write.set()
        server.shutdown()
        server.server_close()
    assert not server.jobs.snapshots.path(job_id).exists()
    with create_server(port=0, state_dir=tmp_path) as restarted:
        assert restarted.jobs.list_recent() == []


@pytest.mark.loopback
def test_workbench_server_full_lifecycle_and_security(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    # Verify startup NEVER triggers ACL index download
    with patch.object(sources, "update_acl_index") as mocked_acl_update:
        server = create_server(
            host="127.0.0.1",
            port=0,
            cache_dir=None,
            state_dir=state_dir,
            allow_private_provider=False,
        )
        mocked_acl_update.assert_not_called()

    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Security: malformed Host header returns clean 403 JSON (NOT 500)
        st, _, raw = _request(port, "GET", "/api/bootstrap", host_header="bad::host:notaport")
        assert st == 403
        assert json.loads(raw)["code"] == "FORBIDDEN_HOST"

        # 2. Security: non-local Host returns 403 JSON
        st, _, raw = _request(port, "GET", "/api/bootstrap", host_header="evil.example:8765")
        assert st == 403

        # 3. GET /api/bootstrap (endpoint #1)
        st, hdrs, raw = _request(port, "GET", "/api/bootstrap")
        assert st == 200
        assert hdrs["cache-control"] == "no-store"
        assert "default-src 'self'" in hdrs["content-security-policy"]
        boot = json.loads(raw)
        token = boot["token"]
        assert isinstance(token, str) and len(token) >= 20
        assert boot["supported_langs"] == ["zh", "en"]
        assert "capabilities" in boot
        auth_headers = {"X-CiteSieve-Token": token}

        # 4. Static assets served from src/citesieve/web/
        st_idx, _, raw_idx = _request(port, "GET", "/")
        assert st_idx == 200 and b"CiteSieve" in raw_idx
        st_js, _, _ = _request(port, "GET", "/app.js")
        assert st_js == 200
        st_css, _, _ = _request(port, "GET", "/style.css")
        assert st_css == 200

        # 5. Security: missing token on POST returns 403
        st, _, raw = _request(port, "POST", "/api/preview", body={"filename": "a.bib", "content": ""})
        assert st == 403
        assert json.loads(raw)["code"] == "INVALID_TOKEN"

        # 6. POST /api/preview (endpoint #2)
        sample_bib = (
            "% Original comment\n"
            "@inproceedings{he2016,\n"
            "  title = {Deep Residual Learning for Image Recognition},\n"
            "  author = {Kaiming He and Xiangyu Zhang},\n"
            "  booktitle = {CVPR},\n"
            "  year = {2015}\n"
            "}\n"
        )
        st, _, raw = _request(
            port,
            "POST",
            "/api/preview",
            body={"filename": "refs.bib", "content": sample_bib},
            headers=auth_headers,
        )
        assert st == 200
        preview = json.loads(raw)
        assert preview["format"] == "bib"
        assert preview["raw_bib"] == sample_bib
        assert len(preview["entries"]) == 1

        # 7. POST /api/jobs (endpoint #3) + GET /api/jobs/<id> (endpoint #4)
        cr_rec = {
            "source": "crossref",
            "title": "Deep Residual Learning for Image Recognition",
            "authors": ["Kaiming He", "Xiangyu Zhang"],
            "year": "2016",
            "venue": "Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition",
            "doi": "10.1109/cvpr.2016.90",
            "url": "https://doi.org/10.1109/cvpr.2016.90",
        }
        with (
            patch.object(sources, "search_crossref_title", return_value=[cr_rec]),
            patch.object(sources, "search_openalex_title", return_value=[]),
            patch.object(sources, "search_arxiv_candidates", return_value=[]),
            patch.object(sources, "search_openreview", return_value=[]),
            patch.object(sources, "search_datacite_title", return_value=[]),
            patch.object(sources, "search_acl_anthology", return_value=[]),
            patch.object(sources, "search_dblp", return_value=[]),
            patch.object(sources, "search_semantic_scholar", return_value=[]),
            patch.object(sources, "search_europe_pmc", return_value=[]),
            patch.object(sources, "fetch_crossref_doi", return_value=cr_rec),
        ):
            st, _, raw = _request(
                port,
                "POST",
                "/api/jobs",
                body={
                    "filename": "refs.bib",
                    "entries": preview["entries"],
                    "diagnostics": preview["diagnostics"],
                    "raw_bib": preview["raw_bib"],
                    "settings": {"follow_up": False, "cache": False},
                },
                headers=auth_headers,
            )
            assert st == 202
            job_id = json.loads(raw)["id"]

            # Missing token on job GET returns 403
            st_no_tok, _, _ = _request(port, "GET", f"/api/jobs/{job_id}")
            assert st_no_tok == 403

            # Poll until completed
            snap: dict[str, Any] = {}
            for _ in range(50):
                st, _, raw = _request(port, "GET", f"/api/jobs/{job_id}", headers=auth_headers)
                assert st == 200
                snap = json.loads(raw)
                if snap["status"] in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(0.05)
            assert snap["status"] == "completed"
            assert snap["report"]["references"][0]["key"] == "he2016"

            # 8. POST /api/jobs/<id>/ack (endpoint #8)
            st, _, raw = _request(
                port,
                "POST",
                f"/api/jobs/{job_id}/ack",
                body={"key": "he2016", "acknowledged": True, "note": "Verified against CVPR proceedings"},
                headers=auth_headers,
            )
            assert st == 200
            ack_resp = json.loads(raw)
            assert ack_resp["acknowledged"] is True
            assert ack_resp["acknowledgements"]["he2016"]["note"] == "Verified against CVPR proceedings"

            # 9. POST /api/jobs/<id>/revise (endpoint #7: preview & apply)
            st, _, raw = _request(
                port,
                "POST",
                f"/api/jobs/{job_id}/revise",
                body={
                    "mode": "preview",
                    "selections": [{"key": "he2016", "field": "year", "to": "2016"}],
                },
                headers=auth_headers,
            )
            assert st == 200
            rev_prev = json.loads(raw)
            assert "-  year = {2015}" in rev_prev["bib_patch"]["unified_diff"]
            assert "+  year = {2016}" in rev_prev["bib_patch"]["unified_diff"]

            st, _, raw = _request(
                port,
                "POST",
                f"/api/jobs/{job_id}/revise",
                body={
                    "mode": "apply",
                    "selections": [{"key": "he2016", "field": "year", "to": "2016"}],
                    "rerun": False,
                },
                headers=auth_headers,
            )
            assert st == 200
            assert "% Original comment" in json.loads(raw)["bib_patch"]["patched_bib"]

            # 10. GET /api/jobs/<id>/export/<fmt> (endpoint #9 — ALL 6 formats!)
            for fmt, expected_marker in (
                ("md", b"# CiteSieve Citation Verification Report"),
                ("html", b"<!DOCTYPE html>"),
                ("json", b'"schema_version": 2'),
                ("csv", b"he2016"),
                ("bib", b"year = {2016}"),
                ("patch", b"+  year = {2016}"),
            ):
                st, hdrs, raw = _request(
                    port,
                    "GET",
                    f"/api/jobs/{job_id}/export/{fmt}?lang=en",
                    headers=auth_headers,
                )
                assert st == 200, f"Export {fmt} failed with {st}"
                assert "attachment;" in hdrs.get("content-disposition", "")
                assert expected_marker in raw, f"Missing marker in {fmt} export"

            # 11. POST /api/jobs/<id>/continue (endpoint #6)
            st, _, raw = _request(
                port,
                "POST",
                f"/api/jobs/{job_id}/continue",
                body={"keys": ["he2016"]},
                headers=auth_headers,
            )
            assert st == 202
            assert json.loads(raw)["target_keys"] == ["he2016"]

            # Wait for follow-up to settle
            for _ in range(50):
                st, _, raw = _request(port, "GET", f"/api/jobs/{job_id}", headers=auth_headers)
                if json.loads(raw)["status"] != "running":
                    break
                time.sleep(0.05)
            followed_up = json.loads(raw)
            assert followed_up["status"] == "completed"
            assert followed_up["acknowledgements"]["he2016"]["acknowledged"] is False
            st, _, _ = _request(
                port, "GET", f"/api/jobs/{job_id}/export/json", headers=auth_headers
            )
            assert st == 200

            # 12. POST /api/jobs/<id>/cancel (endpoint #5)
            st, _, raw = _request(
                port,
                "POST",
                f"/api/jobs/{job_id}/cancel",
                body={},
                headers=auth_headers,
            )
            assert st == 200
            assert json.loads(raw)["cancelled"] is True

        # 13. POST /api/sources/health (endpoint #10)
        with patch.object(
            sources,
            "check_sources_health",
            return_value={"ok": True, "sources": {"crossref": {"ok": True}}},
        ):
            st, _, raw = _request(
                port,
                "POST",
                "/api/sources/health",
                body={"timeout": 3},
                headers=auth_headers,
            )
            assert st == 200
            assert json.loads(raw)["ok"] is True

        # 14. POST /api/assist/investigate (endpoint #11 — deterministic + SSRF guard)
        st, _, raw = _request(
            port,
            "POST",
            "/api/assist/investigate",
            body={"job_id": job_id, "key": "he2016", "lang": "en"},
            headers=auth_headers,
        )
        assert st == 200
        inv = json.loads(raw)
        assert inv["mode"] == "deterministic"
        assert inv["key"] == "he2016"
        assert len(inv["evidence_links"]) >= 3
        assert len(inv["next_steps"]) >= 1

        # SSRF guard on /api/assist/investigate blocks 169.254.169.254 and 10.x private IPs!
        for bad_url in ("http://169.254.169.254/v1", "http://10.1.2.3:8000/v1"):
            st, _, raw = _request(
                port,
                "POST",
                "/api/assist/investigate",
                body={
                    "job_id": job_id,
                    "key": "he2016",
                    "provider": {"enabled": True, "base_url": bad_url, "model": "test"},
                },
                headers=auth_headers,
            )
            assert st == 400
            assert "Blocked" in json.loads(raw)["error"]
        # 15. POST /api/preview with arxiv_id (200 ok, 400 invalid ID, 502 upstream error)
        fake_arxiv_preview = {
            "filename": "arxiv:2612.13684v1",
            "format": "bbl",
            "source_kind": "arxiv_bbl",
            "arxiv_id": "2612.13684v1",
            "entries": [{"ID": "dots2026", "ENTRYTYPE": "misc", "title": "dots.tts Technical Report"}],
            "diagnostics": [],
            "tex_files": ["main.tex"],
            "selected_main": "main.tex",
            "extraction_review_required": False,
            "raw_bib": None,
        }
        with patch("citesieve.project.arxiv_source.fetch_arxiv_paper", return_value=fake_arxiv_preview):
            st, _, raw = _request(
                port,
                "POST",
                "/api/preview",
                body={"arxiv_id": "2612.13684v1"},
                headers=auth_headers,
            )
            assert st == 200
            arx_prev = json.loads(raw)
            assert arx_prev["source_kind"] == "arxiv_bbl"

        # Invalid arXiv ID -> 400
        st, _, raw = _request(
            port,
            "POST",
            "/api/preview",
            body={"arxiv_id": "not-an-arxiv-id"},
            headers=auth_headers,
        )
        assert st == 400
        assert json.loads(raw)["code"] == "BAD_REQUEST"

        # Upstream fetch failure -> 502
        with patch(
            "citesieve.project.arxiv_source.fetch_arxiv_paper",
            side_effect=sources.ApiRequestError("arXiv unreachable"),
        ):
            st, _, raw = _request(
                port,
                "POST",
                "/api/preview",
                body={"arxiv_id": "2612.13684v1"},
                headers=auth_headers,
            )
            assert st == 502
            assert json.loads(raw)["code"] == "BAD_GATEWAY"
    finally:
        server.shutdown()
        server.server_close()

    # 15. Verify atomic snapshot persistence across server restart!
    restarted = create_server(host="127.0.0.1", port=0, state_dir=state_dir)
    try:
        restored = restarted.jobs.get(job_id)
        assert restored["acknowledgements"] == followed_up["acknowledgements"]
        assert restored["acknowledgements"]["he2016"]["note"] == "Verified against CVPR proceedings"
        assert "acknowledged" not in restored["report"]["references"][0]
    finally:
        restarted.server_close()


def test_revision_comparison_distinguishes_removed_and_resolved() -> None:
    def snapshot(**levels: str) -> dict[str, Any]:
        return {
            "lang": "en",
            "cancel": threading.Event(),
            "report": {
                "references": [
                    {"key": key, "hallucination_risk": {"level": level}}
                    for key, level in levels.items()
                ],
            },
        }

    manager = jobs.AuditJobs()
    try:
        manager.jobs["old"] = snapshot(removed="high", fixed="medium", same="low")
        manager.jobs["new"] = snapshot(added="medium", fixed="none", same="low")
        result = manager.compare_jobs("old", "new")
        assert result["resolved_keys"] == ["fixed"]
        assert result["changes"] == [
            {"key": "added", "before": None, "after": "medium"},
            {"key": "fixed", "before": "medium", "after": "none"},
            {"key": "removed", "before": "high", "after": None},
        ]
    finally:
        manager.close()


@pytest.mark.loopback
def test_only_binary_previews_get_base64_overhead(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    from citesieve.project import intake
    from citesieve.workflow import server as web

    for module in (intake, web):
        monkeypatch.setattr(module, "MAX_PROJECT_BYTES", 300)
        monkeypatch.setattr(module, "MAX_REQUEST_BYTES", 300)
    with web.create_server(port=0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        headers = {"X-CiteSieve-Token": server.token}
        try:
            with patch.object(intake, "_preview_zip", return_value={"format": "zip"}) as unzip:
                def post(path, body):
                    return _request(server.server_port, "POST", path, body=body, headers=headers)[0]

                payload = {"filename": "a.zip", "content_base64": base64.b64encode(b"x"*300).decode()}
                assert post("/api/preview", payload) == 200
                assert post("/api/jobs", payload) == 400
                assert post("/api/preview", {"content": "x"*310}) == 400
                payload["content_base64"] = base64.b64encode(b"x"*301).decode()
                assert post("/api/preview", payload) == 400
                unzip.assert_called_once()
        finally:
            server.shutdown()
