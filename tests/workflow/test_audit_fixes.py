"""Regression tests for P0/P1/P2 audit fixes (export RFC5987, pre-commit multi-bib, PR diff-base, CSV, proxies, MCP, action.yml)."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from citesieve.project import grobid, intake
from citesieve.workflow import batch, claims, cli, mcp_server, server
from citesieve.workflow.jobs import AuditJobs, _safe_export_stem


def _init_git_repo(repo: Path) -> None:
    def _git(*args: str) -> None:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.returncode == 0

    _git("init", "-b", "main")
    _git("config", "user.name", "Test Author")
    _git("config", "user.email", "test@example.com")


def _commit_all(repo: Path, msg: str) -> None:
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", msg], cwd=str(repo), check=True, capture_output=True)


def test_safe_export_stem_preserves_arxiv_and_utf8() -> None:
    assert _safe_export_stem("arxiv:2612.13684v1") == "arxiv-2612.13684v1"
    assert _safe_export_stem("我的论文.bib") == "我的论文"
    assert _safe_export_stem('bad"name:1.zip') == "bad-name-1"
    assert _safe_export_stem("bundle.tar.gz") == "bundle"


@pytest.mark.loopback
def test_server_export_chinese_and_special_filenames_no_protocol_corruption() -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    srv = server.create_server(host="127.0.0.1", port=0, cache_dir=None, state_dir=None)
    port = srv.server_port
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        boot = json.loads(opener.open(f"{base}/api/bootstrap", timeout=5).read())
        token = boot["token"]

        cases = [
            ("我的论文.bib", "我的论文-report.md"),
            ('bad"name.bib', "bad-name-report.md"),
            ("arxiv:2612.13684v1", "arxiv-2612.13684v1-report.md"),
        ]
        for idx, (fname, expected_utf8_name) in enumerate(cases):
            jid = f"export_case_{idx}"
            srv.jobs.jobs[jid] = {
                "id": jid,
                "status": "completed",
                "filename": fname,
                "source_kind": "bib",
                "lang": "zh",
                "created": time.time(),
                "created_at": "2026-12-14T00:00:00Z",
                "updated_at": "2026-12-14T00:00:00Z",
                "entries": [{"ID": "k1", "ENTRYTYPE": "article", "title": "Test Title"}],
                "diagnostics": [],
                "raw_bib": "@article{k1, title={Test Title}}\n",
                "patched_bib": None,
                "latest_diff": "",
                "follow_up_enabled": False,
                "revision_context": None,
                "citation_contexts": {},
                "claim_checks": None,
                "settings": {},
                "acknowledgements": {},
                "progress": {"checked": 1, "total": 1, "phase": "completed"},
                "report": {
                    "schema_version": 2,
                    "lang": "zh",
                    "run": {
                        "checked_at": "2026-12-14T00:00:00Z",
                        "tool_version": "0.2.0",
                        "selected_input": fname,
                        "input_files": [fname],
                        "scope": "bibliography_metadata",
                        "claim_support_checked": False,
                        "completed": True,
                        "cache_hits": 0,
                        "execution_status": "completed",
                    },
                    "coverage": {
                        "input_complete": True,
                        "bibliography_entries": 1,
                        "checked_entries": 1,
                        "unverified_entries": 0,
                        "extraction_review_required": False,
                        "unused_entries": 0,
                        "used_keys": None,
                    },
                    "summary": {
                        "counts": {"OK": 1, "WARNING": 0, "ERROR": 0, "NOT_FOUND": 0, "UNVERIFIED": 0},
                        "risk_counts": {"high": 0, "medium": 0, "low": 0, "unknown": 0, "none": 1},
                        "duplicate_groups": 0,
                        "needs_review": False,
                    },
                    "diagnostics": [],
                    "source_failures": [],
                    "duplicates": [],
                    "references": [],
                },
                "error": None,
                "version": 1,
                "published": 0.0,
                "cancel": threading.Event(),
            }
            req = urllib.request.Request(
                f"{base}/api/jobs/{jid}/export/md",
                headers={"X-CiteSieve-Token": token},
            )
            with opener.open(req, timeout=5) as resp:
                assert resp.status == 200
                body = resp.read().decode("utf-8")
                cd = resp.headers.get("Content-Disposition") or ""
                assert cd.isascii()
                assert body.startswith("# ")
                if not expected_utf8_name.isascii():
                    assert "filename*=UTF-8''" in cd
                    encoded_part = cd.split("filename*=UTF-8''", 1)[1].split(";", 1)[0]
                    assert unquote(encoded_part) == expected_utf8_name
                else:
                    assert expected_utf8_name in cd
                    assert ":" not in cd
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_check_accepts_multiple_bib_files_and_pr_diff_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _init_git_repo(tmp_path)
    bib_a = tmp_path / "a.bib"
    bib_b = tmp_path / "b.bib"
    bib_a.write_text(
        "@article{base_a,\n  title = {Base Paper A},\n  author = {Alice Smith},\n  year = {2021}\n}\n",
        encoding="utf-8",
    )
    bib_b.write_text(
        "@article{base_b,\n  title = {Base Paper B},\n  author = {Bob Lee},\n  year = {2022}\n}\n",
        encoding="utf-8",
    )
    _commit_all(tmp_path, "initial")

    # Create PR branch with committed edits (clean working tree + index!)
    subprocess.run(["git", "checkout", "-b", "feat/pr"], cwd=str(tmp_path), check=True, capture_output=True)
    bib_a.write_text(
        bib_a.read_text(encoding="utf-8")
        + "\n@article{pr_added_a,\n  title = {PR Added A},\n  author = {Carol Wu},\n  year = {2025}\n}\n",
        encoding="utf-8",
    )
    bib_b.write_text(
        bib_b.read_text(encoding="utf-8")
        + "\n@article{pr_added_b,\n  title = {PR Added B},\n  author = {Dave Kim},\n  year = {2025}\n}\n",
        encoding="utf-8",
    )
    _commit_all(tmp_path, "add pr citations")

    # 1. Explicit diff_base finds both committed PR entries even when working tree is clean
    keys_explicit = cli._git_changed_bib_keys([bib_a, bib_b], diff_base="main")
    assert keys_explicit == {"pr_added_a", "pr_added_b"}

    # 2. GITHUB_BASE_REF auto-detection works in CI PR workflows
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    keys_ci = cli._git_changed_bib_keys([bib_a, bib_b])
    assert keys_ci == {"pr_added_a", "pr_added_b"}

    # 3. Untracked brand-new .bib file treats all its entries as changed
    bib_new = tmp_path / "untracked.bib"
    bib_new.write_text(
        "@article{brand_new,\n  title = {Brand New Entry},\n  author = {Eve Zhang},\n  year = {2026}\n}\n",
        encoding="utf-8",
    )
    keys_untracked = cli._git_changed_bib_keys([bib_new])
    assert keys_untracked == {"brand_new"}

    # 4. End-to-end CLI check accepts 2 positional .bib paths (pre-commit hook scenario)
    seen_keys: list[str] = []

    def _fake_verify_entries(entries: list[dict[str, Any]], **_kwargs: Any) -> list[dict[str, Any]]:
        seen_keys.extend(str(e["ID"]) for e in entries)
        return [
            {
                "key": e["ID"],
                "status": "OK",
                "source": "crossref",
                "match_score": 100.0,
                "bib_title": e.get("title", ""),
                "bib_authors": e.get("author", ""),
                "bib_year": e.get("year", ""),
                "original_fields": dict(e),
                "checks": {"title": {"state": "matched"}},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
            }
            for e in entries
        ]

    monkeypatch.setattr(cli, "verify_entries", _fake_verify_entries)
    rc = cli.main(
        [
            "check",
            "--changed-only",
            "--fail-on",
            "high",
            "--no-followup",
            str(bib_a),
            str(bib_b),
        ]
    )
    assert rc == 0
    assert set(seen_keys) == {"pr_added_a", "pr_added_b"}


def test_batch_summary_csv_sanitizes_formula_injection() -> None:
    report = {
        "lang": "en",
        "totals": {"papers": 1, "references": 0},
        "papers": [
            {
                "input": "=HYPERLINK(\"http://evil\",\"click\")",
                "label": "+1+1",
                "source_kind": "@evil",
                "total": 0,
                "retracted_count": 0,
                "high_count": 0,
                "medium_count": 0,
                "unknown_count": 0,
                "low_count": 0,
                "none_count": 0,
                "duplicate_groups": 0,
                "elapsed_s": 0.1,
                "error": "-2+3",
            }
        ],
    }
    csv_text = batch.batch_summary_csv(report)
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(rows) == 2
    row = rows[1]
    assert row[1].startswith("'=")
    assert row[2].startswith("'+")
    assert row[3].startswith("'@")
    assert row[13].startswith("'-")


def test_cli_batch_fail_on_and_all_failed_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        cli,
        "run_batch_audit",
        lambda *_a, **_kw: {
            "lang": "en",
            "totals": {"papers": 1, "failed_papers": 1, "references": 0, "retracted": 0, "high": 0, "medium": 0, "unknown": 0, "low": 0, "none": 0, "duplicate_groups": 0, "elapsed_s": 0.01},
            "papers": [{"input": "missing.bib", "label": "missing.bib", "source_kind": "error", "total": 0, "retracted_count": 0, "high_count": 0, "medium_count": 0, "unknown_count": 0, "low_count": 0, "none_count": 0, "duplicate_groups": 0, "elapsed_s": 0.01, "error": "not found", "report": None}],
        },
    )
    assert cli.main(["batch", "missing.bib"]) == 2

    monkeypatch.setattr(
        cli,
        "run_batch_audit",
        lambda *_a, **_kw: {
            "lang": "en",
            "totals": {"papers": 1, "failed_papers": 0, "references": 2, "retracted": 0, "high": 1, "medium": 0, "unknown": 0, "low": 0, "none": 1, "duplicate_groups": 0, "elapsed_s": 0.05},
            "papers": [{"input": "p.bib", "label": "p.bib", "source_kind": "bib", "total": 2, "retracted_count": 0, "high_count": 1, "medium_count": 0, "unknown_count": 0, "low_count": 0, "none_count": 1, "duplicate_groups": 0, "elapsed_s": 0.05, "error": "", "report": {}}],
        },
    )
    assert cli.main(["batch", "p.bib", "--fail-on", "high", "--email", "u@example.edu"]) == 1
    assert cli.main(["batch", "p.bib", "--fail-on", "none"]) == 0


def test_jobs_restore_preserves_source_kind_and_runs_parallel_followup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from citesieve.workflow import jobs as jobs_mod

    monkeypatch.setattr(
        jobs_mod,
        "verify_entries",
        lambda entries, **_kw: [
            {
                "key": e["ID"],
                "status": "NOT_FOUND",
                "bib_title": e.get("title", ""),
                "original_fields": dict(e),
                "checks": {},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
            }
            for e in entries
        ],
    )
    called_keys: list[str] = []

    def _fake_review(entry: dict[str, Any], res: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        called_keys.append(entry["ID"])
        if entry["ID"] == "boom":
            raise RuntimeError("transient follow-up error")
        updated = dict(res)
        updated["follow_up"] = {"completed": True, "outcome": "NEEDS_REVIEW", "explanation": "checked"}
        return updated

    monkeypatch.setattr(jobs_mod, "review_reference", _fake_review)

    mgr = AuditJobs(cache_dir=None, state_dir=tmp_path, max_workers=2)
    try:
        jid = mgr.start(
            {
                "filename": "arxiv:2612.13684v1",
                "source_kind": "arxiv_bbl",
                "entries": [
                    {"ID": "ok_fu", "ENTRYTYPE": "article", "title": "Paper One"},
                    {"ID": "boom", "ENTRYTYPE": "article", "title": "Paper Two"},
                ],
                "settings": {"follow_up": True},
            }
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            snap = mgr.get(jid)
            if snap["status"] == "completed":
                break
            time.sleep(0.05)
        snap = mgr.get(jid)
        assert snap["status"] == "completed"
        assert set(called_keys) == {"ok_fu", "boom"}
        assert snap["report"]["run"]["source_kind"] == "arxiv_bbl"
    finally:
        mgr.close()

    # Restore from disk and verify source_kind survives
    mgr2 = AuditJobs(cache_dir=None, state_dir=tmp_path)
    try:
        assert mgr2.jobs[jid]["source_kind"] == "arxiv_bbl"
        assert mgr2.get(jid)["report"]["run"]["source_kind"] == "arxiv_bbl"
    finally:
        mgr2.close()


def test_mcp_audit_supports_arxiv_and_handles_followup_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        mcp_server,
        "fetch_arxiv_paper",
        lambda spec: {
            "filename": spec,
            "source_kind": "arxiv_bbl",
            "entries": [{"ID": "r1", "ENTRYTYPE": "article", "title": "Remote Paper"}],
            "diagnostics": [],
            "raw_bib": "",
        },
    )
    monkeypatch.setattr(
        mcp_server,
        "verify_entries",
        lambda entries, **_kw: [
            {
                "key": entries[0]["ID"],
                "status": "NOT_FOUND",
                "bib_title": entries[0]["title"],
                "original_fields": dict(entries[0]),
                "checks": {},
                "issues": [],
                "issue_details": [],
                "source_trace": [],
            }
        ],
    )
    monkeypatch.setattr(
        mcp_server,
        "review_reference",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("upstream hiccup")),
    )

    out = mcp_server.tool_audit_latex_project("arxiv:2612.13684v1", use_cache=False)
    assert out["report"]["run"]["source_kind"] == "arxiv_bbl"
    ref = out["report"]["references"][0]
    assert ref["follow_up"]["outcome"] == "UNVERIFIED"


def test_loopback_proxy_bypass_in_grobid_and_llm_openers(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_handlers: list[list[type]] = []

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return b'{"choices":[{"message":{"content":"{\\"verdict\\":\\"NOT_IN_ABSTRACT\\",\\"claim_quote\\":\\"c\\",\\"abstract_quote\\":\\"\\",\\"rationale\\":\\"ok\\"}"}}]}'

    class _FakeOpener:
        def open(self, *_a: Any, **_kw: Any) -> _FakeResp:
            return _FakeResp()

    def _capture_build_opener(*handlers: Any) -> _FakeOpener:
        captured_handlers.append([type(h) for h in handlers])
        return _FakeOpener()

    monkeypatch.setattr(urllib.request, "build_opener", _capture_build_opener)

    # 1. claims._llm_claim_check on 127.0.0.1 bypasses system proxy
    claims._llm_claim_check(
        "Claim sentence",
        "Claim context",
        "Abstract text",
        {"base_url": "http://127.0.0.1:11434/v1", "model": "local-llm"},
        allow_private_provider=False,
        lang="en",
    )
    assert urllib.request.ProxyHandler in captured_handlers[-1]

    # 2. server.investigate_reference on localhost bypasses system proxy
    server.investigate_reference(
        {
            "key": "k1",
            "entry": {"ID": "k1", "title": "Paper"},
            "result": {"key": "k1", "status": "NOT_FOUND"},
            "provider": {"base_url": "http://localhost:11434/v1", "model": "local-llm"},
        }
    )
    assert urllib.request.ProxyHandler in captured_handlers[-1]

    # 3. grobid.extract_references_grobid on 127.0.0.1 bypasses system proxy
    with pytest.raises(RuntimeError):
        grobid.extract_references_grobid(b"%PDF-1.4\n", grobid_url="http://127.0.0.1:8070")
    assert urllib.request.ProxyHandler in captured_handlers[-1]

    # 4. intake.llm_extract_references on 127.0.0.1 bypasses system proxy
    with pytest.raises(ValueError):
        intake.llm_extract_references(
            ["[1] Author. Title. 2024."],
            {"base_url": "http://127.0.0.1:11434/v1", "model": "local-llm"},
        )
    assert urllib.request.ProxyHandler in captured_handlers[-1]


def test_action_yml_has_no_inline_input_injection_and_installs_pdf_extra() -> None:
    action_path = Path(__file__).resolve().parents[2] / "action.yml"
    text = action_path.read_text(encoding="utf-8")
    assert "citesieve[pdf]" in text
    assert "${ACTION_PATH}[pdf]" in text
    assert "RUNNER_TEMP" in text
    assert "==0.1.0" not in text

    # Ensure ${{ inputs.* }} never appears inside run: blocks
    in_run = False
    run_indent = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith("run:"):
            in_run = True
            run_indent = indent
            continue
        if in_run and stripped and indent <= run_indent:
            in_run = False
        if in_run:
            assert "${{ inputs." not in line, f"Inline input expression in action.yml:{lineno}"
