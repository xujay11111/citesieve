"""Tests for workflow, server hardening, claim checking, reports, CLI, pipeline, and MCP optimizations."""

from __future__ import annotations

import http.client
import io
import json
import threading
import time
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.workflow import claims, cli, jobs, mcp_server, pipeline, server
from citesieve.workflow.html_report import render_html_report


def _http_req(
    port: int,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | bytes | None = None,
    headers: dict[str, str] | None = None,
    host_header: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        req_headers = {"Host": host_header if host_header is not None else f"127.0.0.1:{port}"}
        if headers:
            req_headers.update(headers)
        encoded: bytes | None = None
        if isinstance(body, dict):
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
            req_headers["Content-Length"] = str(len(encoded))
        elif isinstance(body, (bytes, bytearray)):
            encoded = bytes(body)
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


def _wait_terminal(mgr: jobs.AuditJobs, job_id: str, timeout: float = 5.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = mgr.get(job_id)
        if snap["status"] not in mgr.ACTIVE:
            return snap
        time.sleep(0.01)
    raise AssertionError(f"Job {job_id} did not reach terminal state")


# ── 1. Polling Performance, Lock Hygiene, ETag, base_fingerprint & Resume ───


def test_lazy_review_plan_caching_and_invalidation(monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    release = threading.Event()
    draft_calls: list[str] = []
    real_draft = jobs.revision_draft

    def tracked_draft(job_id: str, entries: Any, report: Any, *, lang: str = "zh") -> dict[str, Any]:
        draft_calls.append(job_id)
        return real_draft(job_id, entries, report, lang=lang)

    def fake_verify(entries: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        started.set()
        assert release.wait(timeout=5)
        return [
            {
                "key": entries[0]["ID"],
                "status": "OK",
                "bib_title": entries[0]["title"],
                "bib_authors": "A. Smith",
                "bib_year": "2024",
                "source": "crossref",
                "match_score": 100,
                "api_data": {"title": entries[0]["title"], "authors": ["A. Smith"], "year": "2024"},
                "checks": {"title": {"state": "matched", "input_value": entries[0]["title"], "source_value": entries[0]["title"]}},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
                "original_fields": entries[0],
            }
        ]

    monkeypatch.setattr(jobs, "revision_draft", tracked_draft)
    monkeypatch.setattr(jobs, "verify_entries", fake_verify)
    mgr = jobs.AuditJobs()
    try:
        job_id = mgr.start(
            {
                "filename": "refs.bib",
                "entries": [{"ID": "k1", "ENTRYTYPE": "article", "title": "Paper One"}],
                "settings": {"follow_up": False, "cache": False},
            }
        )
        assert started.wait(timeout=5)
        # Polling while running must NOT compute revision_draft
        running_snap = mgr.get(job_id)
        assert running_snap["status"] == "running"
        assert running_snap["review_plan"] == {}
        assert running_snap["base_fingerprint"] is None
        assert draft_calls == []

        release.set()
        done1 = _wait_terminal(mgr, job_id)
        assert done1["status"] == "completed"
        assert done1["base_fingerprint"]
        assert len(draft_calls) == 1

        # Second get() at same version hits cache
        done2 = mgr.get(job_id)
        assert done2["base_fingerprint"] == done1["base_fingerprint"]
        assert len(draft_calls) == 1

        # Version bump via acknowledge() invalidates cache
        mgr.acknowledge(job_id, {"key": "k1", "acknowledged": True, "note": "ok"})
        done3 = mgr.get(job_id)
        assert done3["version"] > done2["version"]
        assert len(draft_calls) == 2
    finally:
        release.set()
        mgr.close()


def test_followup_progress_tracks_done_and_total(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_progress: list[dict[str, Any]] = []
    real_publish = jobs.AuditJobs._publish

    def spy_publish(self: jobs.AuditJobs, job: dict[str, Any], *args: Any, **kwargs: Any) -> None:
        real_publish(self, job, *args, **kwargs)
        if kwargs.get("phase") == "follow_up":
            seen_progress.append(dict(job["progress"]))

    def fake_verify(entries: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "key": e["ID"],
                "status": "WARNING",
                "bib_title": e["title"],
                "source": "crossref",
                "match_score": 90,
                "api_data": {"title": e["title"], "year": "2023"},
                "checks": {"year": {"state": "needs_review", "input_value": "2024", "source_value": "2023"}},
                "issues": ["Year differs"],
                "issue_details": [{"code": "YEAR_DIFFERENCE", "field": "year", "severity": "warning", "message": "Year differs"}],
                "source_trace": [],
                "original_fields": e,
            }
            for e in entries
        ]

    def fake_review(entry: dict[str, Any], initial: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        return {**initial, "follow_up": {"outcome": "SUPPORTED", "completed": True, "explanation": "ok"}}

    monkeypatch.setattr(jobs, "PROGRESS_INTERVAL", 0)
    monkeypatch.setattr(jobs.AuditJobs, "_publish", spy_publish)
    monkeypatch.setattr(jobs, "verify_entries", fake_verify)
    monkeypatch.setattr(jobs, "review_reference", fake_review)
    mgr = jobs.AuditJobs(max_workers=1)
    try:
        job_id = mgr.start(
            {
                "filename": "refs.bib",
                "entries": [
                    {"ID": "a", "ENTRYTYPE": "article", "title": "Paper A"},
                    {"ID": "b", "ENTRYTYPE": "article", "title": "Paper B"},
                ],
                "settings": {"follow_up": True, "cache": False},
            }
        )
        snap = _wait_terminal(mgr, job_id)
        assert snap["status"] == "completed"
        assert any(p.get("follow_up_total") == 2 and p.get("follow_up_done") == 0 for p in seen_progress)
        assert any(p.get("follow_up_total") == 2 and p.get("follow_up_done") == 2 for p in seen_progress)
    finally:
        mgr.close()


def test_partial_job_resume_unlocks_exports_and_persists_non_secret_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call_num = 0

    def flaky_verify(entries: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        nonlocal call_num
        call_num += 1
        out = []
        for idx, e in enumerate(entries):
            if call_num == 1 and idx == 1:
                # Simulate interruption after verifying first entry only
                break
            res = {
                "key": e["ID"],
                "status": "OK",
                "bib_title": e["title"],
                "bib_authors": "A. Smith",
                "bib_year": "2024",
                "source": "crossref",
                "match_score": 100,
                "api_data": {"title": e["title"], "authors": ["A. Smith"], "year": "2024"},
                "checks": {"title": {"state": "matched", "input_value": e["title"], "source_value": e["title"]}},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
                "original_fields": e,
            }
            if kwargs.get("on_result"):
                kwargs["on_result"](res)
            out.append(res)
        return out

    monkeypatch.setattr(jobs, "verify_entries", flaky_verify)
    mgr = jobs.AuditJobs(state_dir=tmp_path)
    try:
        job_id = mgr.start(
            {
                "filename": "refs.bib",
                "entries": [
                    {"ID": "first", "ENTRYTYPE": "article", "title": "First Paper"},
                    {"ID": "second", "ENTRYTYPE": "article", "title": "Second Paper"},
                ],
                "settings": {
                    "email": "user@example.edu",
                    "cache": False,
                    "grobid_url": "http://127.0.0.1:8070",
                    "openalex_key": "secret-oa-key",
                    "github_token": "secret-gh-token",
                    "follow_up": False,
                },
            }
        )
        partial = _wait_terminal(mgr, job_id)
        assert partial["status"] == "cancelled"
        assert [r["key"] for r in partial["report"]["references"]] == ["first"]
        with pytest.raises(jobs.JobNotCompletedError):
            mgr.export(job_id, "json")
    finally:
        mgr.close()

    # Restart manager: non-secret settings restored, secrets dropped!
    mgr2 = jobs.AuditJobs(state_dir=tmp_path)
    try:
        restored_settings = mgr2.jobs[job_id]["settings"]
        assert restored_settings.get("email") == "user@example.edu"
        assert restored_settings.get("cache") is False
        assert restored_settings.get("grobid_url") == "http://127.0.0.1:8070"
        assert "openalex_key" not in restored_settings
        assert "github_token" not in restored_settings

        # Resume verifies missing 'second' entry and unlocks exports!
        res = mgr2.resume(job_id)
        assert res["status"] == "running"
        assert res["missing_keys"] == ["second"]
        completed = _wait_terminal(mgr2, job_id)
        assert completed["status"] == "completed"
        assert [r["key"] for r in completed["report"]["references"]] == ["first", "second"]
        payload_bytes, _, _ = mgr2.export(job_id, "json")
        assert json.loads(payload_bytes)["run"]["completed"] is True
    finally:
        mgr2.close()


def test_check_claims_handles_deleted_job_and_pinned_eviction_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CITESIEVE_MAX_JOBS", "2")
    monkeypatch.setattr(
        jobs,
        "verify_entries",
        lambda entries, **kw: [
            {
                "key": entries[0]["ID"],
                "status": "OK",
                "bib_title": entries[0]["title"],
                "source": "crossref",
                "match_score": 100,
                "api_data": {"title": entries[0]["title"]},
                "checks": {"title": {"state": "matched"}},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
                "original_fields": entries[0],
            }
        ],
    )
    mgr = jobs.AuditJobs(state_dir=tmp_path)
    try:
        # Pinned job is never evicted when max_jobs=2 is reached
        pinned_id = mgr.start(
            {
                "filename": "pinned.bib",
                "entries": [{"ID": "p1", "ENTRYTYPE": "article", "title": "Pinned"}],
                "pinned": True,
                "settings": {"follow_up": False, "cache": False},
            }
        )
        _wait_terminal(mgr, pinned_id)
        j2 = mgr.start(
            {
                "filename": "second.bib",
                "entries": [{"ID": "p2", "ENTRYTYPE": "article", "title": "Second"}],
                "settings": {"follow_up": False, "cache": False},
            }
        )
        _wait_terminal(mgr, j2)
        j3 = mgr.start(
            {
                "filename": "third.bib",
                "entries": [{"ID": "p3", "ENTRYTYPE": "article", "title": "Third"}],
                "settings": {"follow_up": False, "cache": False},
            }
        )
        _wait_terminal(mgr, j3)
        assert pinned_id in mgr.jobs
        assert j2 not in mgr.jobs
        assert j3 in mgr.jobs

        # Deleting a job while check_claims runs must not raise KeyError
        def delete_mid_call(*args: Any, **kwargs: Any) -> dict[str, Any]:
            mgr.delete(j3)
            return {"mode": "lexical", "disclaimer": "", "checked_count": 0, "verdict_counts": {}, "items": []}

        monkeypatch.setattr(jobs, "run_claim_checks", delete_mid_call)
        outcome = mgr.check_claims(j3, {"keys": ["p3"]})
        assert outcome["mode"] == "lexical"
        assert j3 not in mgr.jobs
    finally:
        mgr.close()


@pytest.mark.loopback
def test_server_etag_since_version_base_fingerprint_hardening_and_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        jobs,
        "verify_entries",
        lambda entries, **kw: [
            {
                "key": e["ID"],
                "status": "OK",
                "bib_title": e["title"],
                "bib_authors": "A. Smith",
                "bib_year": "2024",
                "source": "crossref",
                "match_score": 100,
                "api_data": {"title": e["title"], "authors": ["A. Smith"], "year": "2024"},
                "checks": {"title": {"state": "matched", "input_value": e["title"], "source_value": e["title"]}},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
                "original_fields": e,
            }
            for e in entries
        ],
    )

    srv = server.create_server(host="127.0.0.1", port=0, request_timeout=15.0)
    assert srv.request_timeout == 15.0
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_port
    headers = {"X-CiteSieve-Token": srv.token}
    try:
        # Sec-Fetch-Site: cross-site rejected on /api/bootstrap
        st, _, raw = _http_req(port, "GET", "/api/bootstrap", headers={"Sec-Fetch-Site": "cross-site"})
        assert st == 403
        assert json.loads(raw)["code"] == "FORBIDDEN_CROSS_SITE"
        st_ok, _, _ = _http_req(port, "GET", "/api/bootstrap", headers={"Sec-Fetch-Site": "same-origin"})
        assert st_ok == 200

        # Per-route body limits: control route capped at MAX_CONTROL_BODY_BYTES (1 MiB)
        monkeypatch.setattr(server, "MAX_CONTROL_BODY_BYTES", 128)
        st_big_ctrl, _, raw_ctrl = _http_req(
            port,
            "POST",
            "/api/sources/health",
            body={"padding": "x" * 200},
            headers=headers,
        )
        assert st_big_ctrl == 400
        assert "exceeds maximum size" in json.loads(raw_ctrl)["error"]
        monkeypatch.setattr(server, "MAX_CONTROL_BODY_BYTES", 1 * 1024 * 1024)

        # Start job & verify ETag / If-None-Match / ?since_version= / base_fingerprint 409
        st, _, raw = _http_req(
            port,
            "POST",
            "/api/jobs",
            body={
                "filename": "refs.bib",
                "entries": [{"ID": "k1", "ENTRYTYPE": "article", "title": "Paper", "year": "2023"}],
                "raw_bib": "@article{k1,\n  title = {Paper},\n  year = {2023}\n}\n",
                "settings": {"follow_up": False, "cache": False},
            },
            headers=headers,
        )
        assert st == 202
        job_id = json.loads(raw)["id"]
        _wait_terminal(srv.jobs, job_id)

        st1, h1, raw1 = _http_req(port, "GET", f"/api/jobs/{job_id}", headers=headers)
        assert st1 == 200
        etag = h1["etag"]
        snap = json.loads(raw1)
        ver = snap["version"]

        # If-None-Match -> 304 Not Modified
        st_inm, _, raw_inm = _http_req(
            port,
            "GET",
            f"/api/jobs/{job_id}",
            headers={**headers, "If-None-Match": etag},
        )
        assert st_inm == 304 and raw_inm == b""

        # ?since_version=<current> -> 304; ?since_version=<current-1> -> 200
        st_sv, _, _ = _http_req(port, "GET", f"/api/jobs/{job_id}?since_version={ver}", headers=headers)
        assert st_sv == 304
        st_sv_old, _, _ = _http_req(port, "GET", f"/api/jobs/{job_id}?since_version={ver - 1}", headers=headers)
        assert st_sv_old == 200

        # base_fingerprint mismatch -> 409 REVISION_CONFLICT
        st_fp_bad, _, raw_fp_bad = _http_req(
            port,
            "POST",
            f"/api/jobs/{job_id}/revise",
            body={
                "mode": "preview",
                "base_fingerprint": "stale-fingerprint",
                "selections": [{"key": "k1", "field": "year", "to": "2024"}],
            },
            headers=headers,
        )
        assert st_fp_bad == 409
        assert json.loads(raw_fp_bad)["code"] == "REVISION_CONFLICT"

        # Matching base_fingerprint -> 200
        st_fp_ok, _, _ = _http_req(
            port,
            "POST",
            f"/api/jobs/{job_id}/revise",
            body={
                "mode": "preview",
                "base_fingerprint": snap["base_fingerprint"],
                "selections": [{"key": "k1", "field": "year", "to": "2024"}],
            },
            headers=headers,
        )
        assert st_fp_ok == 200

        # POST /api/jobs/<id>/resume route works
        st_res, _, raw_res = _http_req(port, "POST", f"/api/jobs/{job_id}/resume", body={}, headers=headers)
        assert st_res == 202
        assert json.loads(raw_res)["status"] == "running"
        _wait_terminal(srv.jobs, job_id)
    finally:
        srv.shutdown()
        srv.server_close()

    # Non-loopback bind host + allowed_origins permits configured origin/host
    srv_ext = server.create_server(
        host="0.0.0.0",
        port=0,
        allowed_origins=["https://citesieve.internal"],
    )
    threading.Thread(target=srv_ext.serve_forever, daemon=True).start()
    try:
        st_ext, _, _ = _http_req(
            srv_ext.server_port,
            "GET",
            "/api/bootstrap",
            host_header="citesieve.internal",
            headers={"Origin": "https://citesieve.internal"},
        )
        assert st_ext == 200
        st_bad_origin, _, _ = _http_req(
            srv_ext.server_port,
            "GET",
            "/api/bootstrap",
            host_header="citesieve.internal",
            headers={"Origin": "https://evil.example"},
        )
        assert st_bad_origin == 403
    finally:
        srv_ext.shutdown()
        srv_ext.server_close()


# ── 2. Claim Checking Reliability ───────────────────────────────────────────


def test_claim_checking_reasoning_retry_parallel_grounding_and_lexical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(claims, "_backoff_sleep", lambda _s: None)

    # 1. Reasoning model detection & balanced JSON extraction
    assert claims.is_reasoning_model("o1") is True
    assert claims.is_reasoning_model("o3-mini") is True
    assert claims.is_reasoning_model("openai/o4-mini") is True
    assert claims.is_reasoning_model("gpt-5") is True
    assert claims.is_reasoning_model("gpt-4o-mini") is False

    parsed = claims.extract_first_json_object(
        'Here is the evaluation:\n{"verdict":"NOT_IN_ABSTRACT","abstract_quote":"N/A","rationale":"Not mentioned."} Thanks!'
    )
    assert parsed["verdict"] == "NOT_IN_ABSTRACT"

    # 2. Ellipsis-split segment grounding (min 16 chars/segment)
    abstract = (
        "We introduce a novel paged attention mechanism that eliminates memory fragmentation in LLM serving. "
        "Across standard benchmarks our system achieves 2.4x higher throughput than existing baselines."
    )
    assert claims._verify_quote_grounding(
        "novel paged attention mechanism that eliminates memory ... system achieves 2.4x higher throughput than existing",
        abstract,
    ) is True
    assert claims._verify_quote_grounding("paged ... throughput", abstract) is False  # segments < 16 chars
    assert claims._verify_quote_grounding(
        "novel paged attention mechanism that eliminates memory ... completely fabricated second segment here",
        abstract,
    ) is False

    # 3. Lexical acronyms (2-3 char) & structural number exclusion (Table/Fig/Section/Eq N)
    kw = claims._extract_keywords("We evaluate LLM and CNN models using RAG and ViT on F1 and mAP and IoU.")
    for acr in ("llm", "cnn", "rag", "vit", "f1", "map", "iou"):
        assert acr in kw
    nums = claims._extract_claim_numbers(
        "As shown in Table 12, Fig. 4, Section 3, and Eq. (7), accuracy reaches 94.2%."
    )
    assert nums == {"94.2"}

    # 4. Reasoning model omits temperature, NOT_IN_ABSTRACT ignores "N/A" quote, and long abstract truncated
    sent_bodies: list[dict[str, Any]] = []

    class _FakeResp:
        def __init__(self, text: str) -> None:
            self._text = text

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return json.dumps({"choices": [{"message": {"content": self._text}}]}).encode("utf-8")

    def fake_open(req: Any, **_kw: Any) -> _FakeResp:
        body = json.loads(req.data.decode("utf-8"))
        sent_bodies.append(body)
        return _FakeResp(
            'Result: {"verdict": "NOT_IN_ABSTRACT", "claim_quote": "uses X", "abstract_quote": "N/A", "rationale": "Not in abstract."}'
        )

    long_abstract = ("Abstract sentence describing paged attention and serving. " * 200).strip()
    assert len(long_abstract) > 7000
    with patch("urllib.request.OpenerDirector.open", side_effect=fake_open):
        out = claims._llm_claim_check(
            "Claims something unrelated.",
            "Claims something unrelated.",
            long_abstract,
            {"base_url": "http://127.0.0.1:8000/v1", "model": "o3-mini"},
            allow_private_provider=True,
            lang="en",
        )
    assert "temperature" not in sent_bodies[0]
    user_payload = json.loads(sent_bodies[0]["messages"][1]["content"])
    assert len(user_payload["cited_abstract"]) <= 6010
    assert out["verdict"] == "NOT_IN_ABSTRACT"
    assert out["grounding_failed"] is False
    assert out["abstract_quote"] == ""

    # 5. HTTP 400 retry without temperature + HTTP 429 exponential backoff retry
    attempts: list[dict[str, Any]] = []

    def flaky_open(req: Any, **_kw: Any) -> _FakeResp:
        body = json.loads(req.data.decode("utf-8"))
        attempts.append(body)
        if len(attempts) == 1:
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b"no temp"))
        if len(attempts) == 2:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"rate"))
        return _FakeResp(
            json.dumps(
                {
                    "verdict": "SUPPORTED",
                    "claim_quote": "achieves 2.4x higher throughput",
                    "abstract_quote": "system achieves 2.4x higher throughput than existing baselines",
                    "rationale": "Supported.",
                }
            )
        )

    with patch("urllib.request.OpenerDirector.open", side_effect=flaky_open):
        out2 = claims._llm_claim_check(
            "Achieves 2.4x higher throughput.",
            "Achieves 2.4x higher throughput.",
            abstract,
            {"base_url": "http://127.0.0.1:8000/v1", "model": "custom-model"},
            allow_private_provider=True,
            lang="en",
        )
    assert out2["verdict"] == "SUPPORTED"
    assert "temperature" in attempts[0]
    assert "temperature" not in attempts[1]
    assert len(attempts) == 3

    # 6. Parallel LLM claim checks preserve input order
    seen_threads: set[int] = set()

    def slow_llm_open(req: Any, **_kw: Any) -> _FakeResp:
        seen_threads.add(threading.get_ident())
        time.sleep(0.03)
        user_obj = json.loads(json.loads(req.data.decode("utf-8"))["messages"][1]["content"])
        return _FakeResp(
            json.dumps(
                {
                    "verdict": "NOT_IN_ABSTRACT",
                    "claim_quote": user_obj["claim_sentence"],
                    "abstract_quote": "",
                    "rationale": user_obj["claim_sentence"],
                }
            )
        )

    res_list = [
        {"key": f"k{i}", "status": "OK", "bib_title": f"P{i}", "api_data": {"title": f"P{i}"}}
        for i in range(4)
    ]
    ctx_map = {f"k{i}": [{"sentence": f"Claim {i}", "context": f"Claim {i}"}] for i in range(4)}
    with (
        patch.object(sources, "fetch_abstract_for_result", return_value={"abstract": abstract, "source": "arxiv", "url": ""}),
        patch("urllib.request.OpenerDirector.open", side_effect=slow_llm_open),
    ):
        par = claims.check_claims(
            ctx_map,
            res_list,
            provider={"base_url": "http://127.0.0.1:8000/v1", "model": "o3-mini"},
            allow_private_provider=True,
            lang="en",
        )
    assert [it["key"] for it in par["items"]] == ["k0", "k1", "k2", "k3"]
    assert len(seen_threads) >= 2


# ── 3. Report Filter Bug, CLI Enrich Follow-Up & Pipeline Parity ────────────


def test_html_report_appendix_cards_and_suggested_fixes() -> None:
    report = {
        "lang": "en",
        "run": {"selected_input": "paper.bib", "tool_version": "0.3.0b1"},
        "coverage": {"checked_entries": 1, "bibliography_entries": 1},
        "references": [
            {
                "key": "he2016",
                "evidence_id": "job1:he2016",
                "status": "WARNING",
                "bib_title": "Deep Residual Learning",
                "bib_authors": "Kaiming He",
                "bib_year": "2015",
                "source": "crossref",
                "match_score": 100,
                "api_data": {
                    "title": "Deep Residual Learning",
                    "authors": ["Kaiming He"],
                    "year": "2016",
                    "doi": "10.1109/cvpr.2016.90",
                    "url": "https://doi.org/10.1109/cvpr.2016.90",
                },
                "checks": {
                    "title": {"state": "matched", "input_value": "Deep Residual Learning", "source_value": "Deep Residual Learning"},
                    "authors": {"state": "matched", "input_value": "Kaiming He", "source_value": ["Kaiming He"]},
                    "year": {"state": "needs_review", "input_value": "2015", "source_value": "2016"},
                },
                "issues": ["Year differs"],
                "issue_details": [{"code": "YEAR_DIFFERENCE", "field": "year", "severity": "warning", "input_value": "2015", "source_value": "2016", "message": "Year differs"}],
                "hallucination_risk": {"level": "low", "label": "Minor issues", "reasons": ["Year differs"]},
                "original_fields": {"ID": "he2016", "ENTRYTYPE": "inproceedings", "title": "Deep Residual Learning", "author": "Kaiming He", "year": "2015"},
            }
        ],
        "duplicates": [
            {"keys": ["he2016", "he2016_dup"], "canonical_key": "he2016", "match_basis": "doi", "reason": "Same DOI"}
        ],
        "claim_checks": {
            "disclaimer": "Abstract only.",
            "items": [{"key": "he2016", "verdict": "LEXICAL_MATCH", "claim_quote": "ResNet", "abstract_quote": "Residual", "rationale": "ok"}],
        },
        "diagnostics": [],
        "source_failures": [],
    }
    doc = render_html_report(report, lang="en")
    assert doc.count('class="ref-card"') == 1
    assert doc.count('class="appendix-card"') >= 2
    assert "Duplicate Citations" in doc
    assert "Claim Consistency Checks" in doc
    # Ensure Duplicates and Claim Checks do NOT carry ref-card data-risk="low"
    assert '<details class="ref-card" data-risk="low"><summary><span class="ref-title">Duplicate' not in doc
    assert '<details class="ref-card" data-risk="low" open><summary><span class="ref-title">Claim' not in doc
    assert "Suggested Fixes" in doc
    assert "Copy BibTeX" in doc
    assert 'id="cg-suggested-bib"' in doc


def test_cli_enrich_runs_followup_unless_disabled(tmp_path: Path) -> None:
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{k1,\n  title = {Sample Paper},\n  author = {Ada Lovelace},\n  year = {2024}\n}\n",
        encoding="utf-8",
    )
    out1 = tmp_path / "enriched1.bib"
    out2 = tmp_path / "enriched2.bib"

    def fake_verify(entries: list[dict[str, Any]], **kw: Any) -> list[dict[str, Any]]:
        return [
            {
                "key": "k1",
                "status": "WARNING",
                "bib_title": "Sample Paper",
                "source": "crossref",
                "match_score": 95,
                "api_data": {"title": "Sample Paper", "authors": ["Ada Lovelace"], "year": "2024"},
                "checks": {"year": {"state": "needs_review"}},
                "issues": ["Needs follow-up"],
                "issue_details": [{"code": "YEAR_DIFFERENCE", "field": "year", "severity": "warning", "message": "diff"}],
                "original_fields": entries[0],
            }
        ]

    followup_calls: list[str] = []

    def fake_review(entry: dict[str, Any], res: dict[str, Any], **kw: Any) -> dict[str, Any]:
        followup_calls.append(entry["ID"])
        return {**res, "status": "OK", "follow_up": {"outcome": "SUPPORTED", "completed": True}}

    with (
        patch("citesieve.workflow.cli.verify_entries", side_effect=fake_verify),
        patch("citesieve.workflow.cli.review_reference", side_effect=fake_review),
    ):
        assert cli.main(["enrich", str(bib), "-o", str(out1), "--no-cache"]) == 0
        assert followup_calls == ["k1"]

        followup_calls.clear()
        assert cli.main(["enrich", str(bib), "-o", str(out2), "--no-cache", "--no-followup"]) == 0
        assert followup_calls == []


def test_pipeline_pmid_and_rows10_and_as_completed() -> None:
    # 1. Phase 1 wires sources.fetch_pmid
    pmid_rec = {
        "source": "europe_pmc",
        "title": "Biomedical Study",
        "authors": ["Jane Doe"],
        "year": "2023",
        "venue": "Nature Medicine",
        "pmid": "12345678",
        "url": "https://europepmc.org/article/MED/12345678",
    }
    entry_pmid = {
        "ID": "bio2023",
        "ENTRYTYPE": "article",
        "title": "Biomedical Study",
        "author": "Jane Doe",
        "year": "2023",
        "pmid": "PMID: 12345678",
    }
    with (
        patch.object(sources, "fetch_pmid", return_value=pmid_rec) as mock_pmid,
        patch.object(sources, "search_crossref_title") as mock_cr,
    ):
        res = pipeline.verify_reference(entry_pmid, lang="en")
    mock_pmid.assert_called_once_with("12345678")
    mock_cr.assert_not_called()
    assert res["status"] == "OK"
    assert res["source"] == "europe_pmc"

    # 2. Pass 1 uses rows=10 consistently and slices top-5
    seen_rows: list[int] = []

    def cr_ten(title: str, *, rows: int = 5) -> list[dict[str, Any]]:
        seen_rows.append(rows)
        return [
            {
                "source": "crossref",
                "title": f"Unrelated Title {i}",
                "authors": ["Other Author"],
                "year": "2020",
            }
            for i in range(10)
        ]

    entry_t = {"ID": "t1", "ENTRYTYPE": "article", "title": "Target Paper", "author": "Ada", "year": "2024"}
    with (
        patch.object(sources, "search_crossref_title", side_effect=cr_ten),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_dblp", return_value=[]),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
        patch.object(sources, "search_europe_pmc", return_value=[]),
    ):
        pipeline.verify_reference(entry_t, lang="en")
    assert seen_rows == [10]


# ── 4. MCP Server Optimizations & Size Guard ────────────────────────────────


def test_mcp_compact_bib_files_path_patch_new_tools_and_size_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bib_file = tmp_path / "refs.bib"
    bib_text = (
        "@article{ok1,\n  title = {Deep learning},\n  author = {Yann LeCun},\n  journal = {Nature},\n  year = {2015}\n}\n"
        "@article{warn1,\n  title = {Residual Learning},\n  author = {Kaiming He},\n  journal = {CVPR},\n  year = {2015}\n}\n"
    )
    bib_file.write_text(bib_text, encoding="utf-8")

    def fake_cr(title: str, **_kw: Any) -> list[dict[str, Any]]:
        if "Deep" in title:
            return [{"source": "crossref", "title": "Deep learning", "authors": ["Yann LeCun"], "year": "2015", "venue": "Nature", "doi": "10.1038/nature14539"}]
        return [{"source": "crossref", "title": "Residual Learning", "authors": ["Kaiming He"], "year": "2016", "venue": "CVPR", "doi": "10.1109/cvpr.2016.90"}]

    with (
        patch.object(sources, "search_crossref_title", side_effect=fake_cr),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_dblp", return_value=[]),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
        patch.object(sources, "search_europe_pmc", return_value=[]),
    ):
        audit_compact = mcp_server.tool_audit_latex_project(
            str(bib_file), follow_up=False, use_cache=False, compact=True, include_ok=False
        )
        assert audit_compact["bib_files"] == [str(bib_file.resolve())]
        rep = audit_compact["report"]
        assert rep["compact"] is True
        assert [r["key"] for r in rep["references"]] == ["warn1"]
        assert "source_trace" not in rep["references"][0]
        assert "review_plan" in rep

        # export_bib_patch accepts path= directly
        patch_res = mcp_server.tool_export_bib_patch(
            path=str(bib_file),
            changes=[{"key": "warn1", "field": "year", "to": "2016"}],
        )
        assert "+  year = {2016}" in patch_res["unified_diff"]

        # enrich_bib tool
        enrich_res = mcp_server.tool_enrich_bib(path=str(bib_file), follow_up=False, use_cache=False)
        assert enrich_res["filename"] == "refs.bib"
        assert "bib_patch" in enrich_res

        # check_claims tool
        with patch.object(
            sources,
            "fetch_abstract_for_result",
            return_value={"abstract": "Deep learning allows computational models composed of multiple layers.", "source": "crossref", "url": ""},
        ):
            claim_res = mcp_server.tool_check_claims(
                path=str(bib_file),
                keys=["ok1"],
                contexts={"ok1": [{"sentence": "Deep learning models use multiple layers."}]},
                use_cache=False,
            )
        assert claim_res["checked_count"] == 1
        assert claim_res["items"][0]["verdict"] == "LEXICAL_MATCH"

    # check_sources_health tool
    with patch.object(sources, "check_sources_health", return_value={"ok": True, "sources": {}}):
        health = mcp_server.tool_check_sources_health(timeout=3.0, use_cache=False)
        assert health["ok"] is True

    # 50 MiB file size guard
    monkeypatch.setattr(mcp_server, "MAX_PROJECT_BYTES", 32)
    with pytest.raises(ValueError, match="maximum allowed size"):
        mcp_server.tool_verify_bib(path=str(bib_file), follow_up=False, use_cache=False)
    with pytest.raises(ValueError, match="maximum allowed size"):
        mcp_server.tool_export_bib_patch(path=str(bib_file), changes=[])


def test_verify_entries_prefetches_openalex_doi_batch_and_degrades_gracefully() -> None:
    entries_two = [
        {"ID": "d1", "ENTRYTYPE": "article", "title": "Paper 1", "doi": "10.1000/one"},
        {"ID": "d2", "ENTRYTYPE": "article", "title": "Paper 2", "doi": "https://doi.org/10.1000/two"},
        {"ID": "d3", "ENTRYTYPE": "article", "title": "Paper 3", "doi": "10.1000/one"},
    ]
    fake_res = {
        "key": "d1",
        "status": "OK",
        "bib_title": "Paper 1",
        "source": "crossref",
        "match_score": 100,
        "issues": [],
        "issue_details": [],
        "checks": {"title": {"state": "matched"}},
    }

    # 1. >=2 distinct DOIs triggers batch prefetch once with deduplicated normalized DOIs
    with (
        patch.object(sources, "fetch_openalex_doi_batch", return_value={}) as mock_oa_batch,
        patch.object(pipeline, "verify_reference", side_effect=lambda e, **kw: {**fake_res, "key": e["ID"]}),
    ):
        res = pipeline.verify_entries(entries_two, max_workers=2, lang="en")
    assert [r["key"] for r in res] == ["d1", "d2", "d3"]
    mock_oa_batch.assert_called_once_with(["10.1000/one", "10.1000/two"])

    # 2. <2 distinct DOIs skips batch prefetch
    with (
        patch.object(sources, "fetch_openalex_doi_batch", return_value={}) as mock_oa_single,
        patch.object(pipeline, "verify_reference", side_effect=lambda e, **kw: {**fake_res, "key": e["ID"]}),
    ):
        pipeline.verify_entries([entries_two[0]], max_workers=1, lang="en")
    mock_oa_single.assert_not_called()

    # 3. Offline runtime skips batch prefetch
    offline_rt = sources.Runtime(offline=True)
    with (
        sources.use_runtime(offline_rt),
        patch.object(sources, "fetch_openalex_doi_batch", return_value={}) as mock_oa_off,
        patch.object(pipeline, "verify_reference", side_effect=lambda e, **kw: {**fake_res, "key": e["ID"]}),
    ):
        pipeline.verify_entries(entries_two, max_workers=1, lang="en")
    mock_oa_off.assert_not_called()

    # 4. Batch prefetch exception degrades gracefully without failing verify_entries
    with (
        patch.object(sources, "fetch_openalex_doi_batch", side_effect=RuntimeError("boom")),
        patch.object(pipeline, "verify_reference", side_effect=lambda e, **kw: {**fake_res, "key": e["ID"]}),
    ):
        res_err = pipeline.verify_entries(entries_two, max_workers=1, lang="en")
    assert len(res_err) == 3

