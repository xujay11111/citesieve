"""Loopback end-to-end lifecycle & security tests for WorkbenchServer across all 11 /api/* endpoints."""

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
        assert restored["acknowledgements"]["he2016"]["acknowledged"] is True
        assert restored["report"]["references"][0]["acknowledged"] is True
    finally:
        restarted.server_close()
