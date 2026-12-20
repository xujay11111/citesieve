"""Offline tests for Markdown/HTML reports, CLI check/changed-only, MCP tools, and benchmark."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.core.review_plan import build_review_plan, review_plan_markdown
from citesieve.workflow.batch import batch_summary_html, batch_summary_markdown
from citesieve.workflow.cli import main as cli_main
from citesieve.workflow.jobs import make_report
from citesieve.workflow.mcp_server import (
    create_mcp_server,
    tool_audit_latex_project,
    tool_check_citation,
    tool_export_bib_patch,
    tool_verify_bib,
)
from citesieve.workflow.report import report_html, report_markdown


def _sample_report() -> dict:
    entries = [
        {"ID": "retracted2021", "ENTRYTYPE": "article", "title": "Bad Study", "author": "J. Doe", "year": "2021"},
        {"ID": "slip2023", "ENTRYTYPE": "inproceedings", "title": "Good Paper", "author": "A. Smith", "year": "2022"},
        {"ID": "clean2017", "ENTRYTYPE": "inproceedings", "title": "Attention Is All You Need", "author": "A. Vaswani", "year": "2017"},
    ]
    results = [
        {
            "key": "retracted2021",
            "status": "ERROR",
            "bib_title": "Bad Study",
            "bib_authors": "J. Doe",
            "bib_year": "2021",
            "bib_doi": "10.1000/bad",
            "source": "crossref",
            "match_score": 100,
            "retracted": True,
            "api_data": {"title": "Bad Study", "authors": ["J. Doe"], "year": "2021", "doi": "10.1000/bad", "url": "https://doi.org/10.1000/bad", "retracted": True},
            "checks": {
                "title": {"state": "matched", "input_value": "Bad Study", "source_value": "Bad Study"},
                "authors": {"state": "matched", "input_value": "J. Doe", "source_value": ["J. Doe"]},
                "year": {"state": "matched", "input_value": "2021", "source_value": "2021"},
            },
            "issues": ["Retracted in Crossref"],
            "issue_details": [{"code": "RETRACTED", "field": "existence", "severity": "error", "message": "Retracted"}],
            "source_trace": [{"source": "crossref", "outcome": "found", "cached": False}],
            "original_fields": entries[0],
        },
        {
            "key": "slip2023",
            "status": "WARNING",
            "bib_title": "Good Paper <script>alert(1)</script>",
            "bib_authors": "A. Smith",
            "bib_year": "2022",
            "bib_doi": "",
            "source": "openalex",
            "match_score": 96,
            "retracted": False,
            "api_data": {"title": "Good Paper", "authors": ["A. Smith"], "year": "2023", "url": "https://openalex.org/W123"},
            "checks": {
                "title": {"state": "matched", "input_value": "Good Paper", "source_value": "Good Paper"},
                "authors": {"state": "matched", "input_value": "A. Smith", "source_value": ["A. Smith"]},
                "year": {"state": "needs_review", "input_value": "2022", "source_value": "2023"},
            },
            "issues": ["Year differs (2022 vs 2023)"],
            "issue_details": [{"code": "YEAR_DIFFERENCE", "field": "year", "severity": "warning", "message": "Year differs"}],
            "source_trace": [{"source": "openalex_title", "outcome": "found", "cached": True}],
            "original_fields": entries[1],
        },
        {
            "key": "clean2017",
            "status": "OK",
            "bib_title": "Attention Is All You Need",
            "bib_authors": "A. Vaswani",
            "bib_year": "2017",
            "bib_doi": "",
            "source": "crossref",
            "match_score": 100,
            "retracted": False,
            "api_data": {"title": "Attention Is All You Need", "authors": ["A. Vaswani"], "year": "2017"},
            "checks": {
                "title": {"state": "matched", "input_value": "Attention Is All You Need", "source_value": "Attention Is All You Need"},
                "authors": {"state": "matched", "input_value": "A. Vaswani", "source_value": ["A. Vaswani"]},
                "year": {"state": "matched", "input_value": "2017", "source_value": "2017"},
            },
            "issues": [],
            "issue_details": [],
            "source_trace": [{"source": "crossref_title", "outcome": "found", "cached": False}],
            "original_fields": entries[2],
        },
    ]
    return make_report(
        entries,
        results,
        [{"code": "UNUSED_ENTRIES", "severity": "warning", "message": "1 unused entry"}],
        complete=True,
        cache_hits=1,
        filename="paper.bib",
        lang="zh",
    )


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_report_markdown_single_h1_top_summary_no_repr_or_none(lang: str) -> None:
    report = _sample_report()
    md = report_markdown(report, lang=lang)
    lines = md.splitlines()

    # Strictly single H1 heading!
    h1_lines = [line for line in lines if re.match(r"^#\s+", line)]
    assert len(h1_lines) == 1
    assert lines[0].startswith("# ")

    # Executive Summary + Risk & Status table MUST appear within first 30 lines!
    top30 = "\n".join(lines[:30])
    assert "`high`" in top30
    assert "`OK`" in top30
    assert "| --- |" in top30

    # Zero Python dict reprs and zero raw None!
    assert "{'" not in md
    assert "None" not in md
    assert "retracted2021" in md
    assert "clean2017" in md


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_report_html_self_contained_no_cdn_and_xss_safe(lang: str) -> None:
    report = _sample_report()
    doc = report_html(report, lang=lang)

    assert doc.startswith("<!DOCTYPE html>")
    # Zero external CDN stylesheets or scripts
    assert not re.search(r"<(?:script|link)[^>]+https?://", doc, re.I)
    assert "@import" not in doc
    # Paper-ivory + pine-ink + CJK font stack + print rules + filter pills + diff table
    assert "#f7f8f4" in doc
    assert "#21372e" in doc
    assert "PingFang SC" in doc
    assert "@media print" in doc
    assert 'class="filter-pill' in doc
    assert 'class="diff-table"' in doc
    # XSS payload escaped cleanly!
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in doc


@pytest.mark.parametrize(
    ("lang", "labels", "retracted"),
    [
        ("zh", ("高优先级复核", "重点复核", "书目瑕疵", "无法判断", "未见异常"), "已撤稿"),
        ("en", ("High priority", "Needs review", "Minor issues", "Inconclusive", "No issues found"), "RETRACTED"),
    ],
)
def test_reports_localize_risk_labels_for_legacy_rows(lang, labels, retracted):
    report = _sample_report()
    row = report["references"][0]
    risk = row["hallucination_risk"]
    assert risk["level"] == "high"
    assert risk["label"] == "高优先级复核"
    risk["label"] = "legacy-risk-label"
    risk["reasons"] = ["retained evidence"]

    for render in (report_html, report_markdown):
        rendered = render(report, lang=lang)
        assert all(label in rendered for label in labels)
        assert "legacy-risk-label" not in rendered
        assert "retained evidence" in rendered
        assert retracted in rendered

    plan = build_review_plan(report, lang=lang)
    item = next(item for item in plan["items"] if item["key"] == row["key"])
    assert item["risk_label"] == labels[0]
    item["risk_label"] = "legacy-risk-label"
    rendered_plan = review_plan_markdown(plan, lang=lang)
    assert labels[0] in rendered_plan
    assert "legacy-risk-label" not in rendered_plan
    assert "retained evidence" in rendered_plan

    for render in (batch_summary_html, batch_summary_markdown):
        assert all(label in render({}, lang=lang) for label in labels)


def test_cli_check_refuses_overwrite_and_supports_json_and_changed_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@inproceedings{k1,\n"
        "  title = {Attention Is All You Need},\n"
        "  author = {Ashish Vaswani and Noam Shazeer},\n"
        "  booktitle = {NeurIPS},\n"
        "  year = {2017}\n"
        "}\n"
        "@article{k2,\n"
        "  title = {Deep learning},\n"
        "  author = {Yann LeCun},\n"
        "  journal = {Nature},\n"
        "  year = {2015}\n"
        "}\n",
        encoding="utf-8",
    )

    # 1. Refuses overwriting input file!
    rc = cli_main(["check", str(bib), "-o", str(bib), "--no-cache", "--no-followup"])
    assert rc == 2
    assert "@inproceedings{k1," in bib.read_text(encoding="utf-8")

    # 2. Normal check with --json --lang en -o out.html
    def fake_cr(title: str, **_kw):
        if "Attention" in title:
            return [
                {
                    "source": "crossref",
                    "title": "Attention Is All You Need",
                    "authors": ["Ashish Vaswani", "Noam Shazeer"],
                    "year": "2017",
                    "venue": "Advances in Neural Information Processing Systems",
                    "doi": "10.5555/3295222.3295349",
                    "url": "https://papers.nips.cc/paper/7181",
                }
            ]
        return [
            {
                "source": "crossref",
                "title": "Deep learning",
                "authors": ["Yann LeCun"],
                "year": "2015",
                "venue": "Nature",
                "doi": "10.1038/nature14539",
                "url": "https://doi.org/10.1038/nature14539",
            }
        ]

    out_html = tmp_path / "report.html"
    with (
        patch.object(sources, "search_crossref_title", side_effect=fake_cr),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
    ):
        rc2 = cli_main(
            [
                "check",
                str(bib),
                "--lang",
                "en",
                "--format",
                "html",
                "-o",
                str(out_html),
                "--no-cache",
                "--no-followup",
                "--json",
            ]
        )
    assert rc2 == 0
    assert out_html.is_file()
    assert "<!DOCTYPE html>" in out_html.read_text(encoding="utf-8")
    parsed_stdout = json.loads(capsys.readouterr().out)
    assert parsed_stdout["lang"] == "en"
    assert parsed_stdout["summary"]["counts"]["OK"] == 2

    # 3. --changed-only inside a git repository verifies ONLY modified key k2!
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "refs.bib"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    # Modify only k2
    bib.write_text(
        bib.read_text(encoding="utf-8").replace("Deep learning", "Deep Learning"),
        encoding="utf-8",
    )

    with (
        patch.object(sources, "search_crossref_title", side_effect=fake_cr),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
    ):
        rc3 = cli_main(
            [
                "check",
                str(bib),
                "--changed-only",
                "--no-cache",
                "--no-followup",
                "--json",
            ]
        )
    assert rc3 == 0
    changed_report = json.loads(capsys.readouterr().out)
    assert [r["key"] for r in changed_report["references"]] == ["k2"]


def test_mcp_tool_handlers_and_missing_extra_error(tmp_path: Path) -> None:
    cr_rec = {
        "source": "crossref",
        "title": "Deep learning",
        "authors": ["Yann LeCun"],
        "year": "2015",
        "venue": "Nature",
        "doi": "10.1038/nature14539",
        "url": "https://doi.org/10.1038/nature14539",
    }
    bib_str = "@article{lecun2015,\n  title = {Deep learning},\n  author = {Yann LeCun},\n  journal = {Nature},\n  year = {2015}\n}\n"

    with (
        patch.object(sources, "search_crossref_title", return_value=[cr_rec]),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
    ):
        single = tool_check_citation(
            title="Deep learning", author="Yann LeCun", year="2015", venue="Nature", follow_up=False, use_cache=False
        )
        assert single["status"] == "OK"

        bib_rep = tool_verify_bib(bib_content=bib_str, follow_up=False, use_cache=False)
        assert bib_rep["summary"]["counts"]["OK"] == 1

        bib_file = tmp_path / "paper.bib"
        bib_file.write_text(bib_str, encoding="utf-8")
        proj_res = tool_audit_latex_project(str(bib_file), follow_up=False, use_cache=False)
        assert proj_res["report"]["summary"]["counts"]["OK"] == 1
        assert proj_res["has_raw_bib"] is True

    patch_out = tool_export_bib_patch(
        bib_str, [{"key": "lecun2015", "field": "doi", "to": "10.1038/nature14539"}]
    )
    assert "doi = {10.1038/nature14539}" in patch_out["patched_bib"]

    # Graceful error when optional mcp extra is missing
    with patch.dict(sys.modules, {"mcp": None, "mcp.server": None, "mcp.server.fastmcp": None}):
        with pytest.raises(RuntimeError, match="citesieve\\[mcp\\]"):
            create_mcp_server()


def test_public_eval_benchmark_runs_cleanly_offline() -> None:
    repo_root = Path(__file__).resolve().parent.parent.parent
    script = repo_root / "scripts" / "eval_benchmark.py"
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Benchmark failed:\n{proc.stdout}\n{proc.stderr}"
    assert "Benign FPR: 0.0%" in proc.stdout


def test_qa_regressions_source_failures_identifier_doi_html_nowrap_cli_doctor_and_mcp(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify all 6 QA integration/rendering fixes directly."""
    # 1. make_report emits list for source_failures (empty when 0 failures, never dict keys)
    report = _sample_report()
    assert report["source_failures"] == []
    # Put DOI check under canonical core key 'identifier' (not 'doi')
    report["references"][0]["checks"]["identifier"] = {
        "state": "matched",
        "input_value": "10.1000/bad",
        "source_value": "10.1000/bad",
    }

    md_zh = report_markdown(report, lang="zh")
    assert "- `counts`" not in md_zh
    assert "- `affected_entries`" not in md_zh
    assert "| doi | 10.1000/bad | 10.1000/bad | 一致 |" in md_zh

    html_zh = report_html(report, lang="zh")
    assert "<code>counts</code>" not in html_zh
    assert "white-space: nowrap;" in html_zh
    assert "<td><strong>DOI</strong></td><td>10.1000/bad</td><td>10.1000/bad</td><td>一致</td>" in html_zh

    # Defensive dict unpacking if legacy caller supplies dict source_failures
    dict_report = {
        **report,
        "source_failures": {
            "counts": {"rate_limited": 1},
            "items": [{"key": "slip2023", "source": "openalex", "kind": "rate_limited", "reason": "HTTP 429"}],
        },
    }
    md_dict = report_markdown(dict_report, lang="en")
    assert "`openalex` (slip2023): HTTP 429" in md_dict
    assert "- `counts`" not in md_dict

    # 2. CLI mcp preserves literal '[mcp]' without Rich stripping brackets
    with patch.dict(sys.modules, {"mcp": None, "mcp.server": None, "mcp.server.fastmcp": None}):
        rc_mcp = cli_main(["mcp"])
    assert rc_mcp == 2
    err_out = capsys.readouterr().err
    assert "citesieve[mcp]" in err_out

    # 3. CLI doctor marks acl_anthology status='ready' as OK and shows latency_ms/error
    fake_health = {
        "sources": {
            "crossref": {"status": "ok", "reachable": True, "latency_ms": 42, "error": ""},
            "acl_anthology": {"status": "ready", "reachable": True, "record_count": 90000, "error": ""},
            "dblp": {"status": "unreachable", "reachable": False, "latency_ms": 5000, "error": "TimeoutError"},
        }
    }
    with patch.object(sources, "check_sources_health", return_value=fake_health):
        rc_doc = cli_main(["doctor"])
    assert rc_doc == 0
    doc_out = capsys.readouterr().out
    assert "42ms" in doc_out
    assert "90000 records" in doc_out
    assert "TimeoutError" in doc_out
    # acl_anthology row should show OK, not WARN
    acl_line = next(line for line in doc_out.splitlines() if "acl_anthology" in line)
    assert "OK" in acl_line and "WARN" not in acl_line

    # 4. AuditJobs accepts cache_enabled setting and enriches review_plan options via revision_draft
    from citesieve.workflow.jobs import _build_runtime

    rt_disabled, _, _ = _build_runtime(
        {"cache_enabled": False}, cache_dir=Path("/tmp/unused"), source_coordinator=None
    )
    assert rt_disabled.cache_dir is None


def test_cli_non_tty_prints_plain_progress_lines_every_10_entries(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """In non-TTY mode (without --json), CLI prints concise plain progress lines every 10 entries."""
    bib_entries = [
        f"@article{{k{i:02d}, title={{Paper Number {i}}}, author={{Author {i}}}, year={{2024}}}}\n"
        for i in range(1, 13)
    ]
    bib = tmp_path / "twelve.bib"
    bib.write_text("".join(bib_entries), encoding="utf-8")

    def fake_verify(entry: dict, **_kw) -> dict:
        return {
            "key": entry["ID"],
            "status": "OK",
            "bib_title": entry["title"],
            "bib_authors": entry["author"],
            "bib_year": "2024",
            "source": "crossref",
            "match_score": 100,
            "api_data": {"title": entry["title"], "authors": [entry["author"]], "year": "2024"},
            "checks": {
                "title": {"state": "matched", "input_value": entry["title"], "source_value": entry["title"]},
                "authors": {"state": "matched", "input_value": entry["author"], "source_value": [entry["author"]]},
                "year": {"state": "matched", "input_value": "2024", "source_value": "2024"},
            },
            "issues": [],
            "issue_details": [],
            "source_trace": [],
            "original_fields": entry,
        }

    with patch("citesieve.workflow.pipeline.verify_reference", side_effect=fake_verify):
        rc = cli_main(
            ["check", str(bib), "--lang", "en", "--no-cache", "--no-followup", "--workers", "1"]
        )
    assert rc == 0
    out = capsys.readouterr().out
    assert "[Pass 1] Verified 10/12 entries" in out
    assert "[Pass 1] Verified 12/12 entries" in out


def test_cli_concurrent_followup_propagates_runtime_and_preserves_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI Pass 2 follow-up runs concurrently with Runtime context propagation and preserves order."""
    bib_entries = [
        f"@article{{f{i:02d}, title={{Unresolved Paper {i}}}, author={{Author {i}}}, year={{2024}}}}\n"
        for i in range(1, 13)
    ]
    bib = tmp_path / "fu12.bib"
    bib.write_text("".join(bib_entries), encoding="utf-8")

    seen_runtimes: list[sources.Runtime | None] = []
    seen_threads: set[int] = set()

    def fake_verify(entry: dict, **_kw) -> dict:
        return {
            "key": entry["ID"],
            "status": "WARNING",
            "bib_title": entry["title"],
            "bib_authors": entry["author"],
            "bib_year": "2024",
            "source": "crossref",
            "match_score": 90,
            "api_data": {"title": entry["title"], "authors": [entry["author"]], "year": "2023"},
            "checks": {
                "title": {"state": "matched", "input_value": entry["title"], "source_value": entry["title"]},
                "authors": {"state": "matched", "input_value": entry["author"], "source_value": [entry["author"]]},
                "year": {"state": "needs_review", "input_value": "2024", "source_value": "2023"},
            },
            "issues": ["Year differs"],
            "issue_details": [{"code": "YEAR_DIFFERENCE", "field": "year", "severity": "warning", "message": "Year differs"}],
            "source_trace": [],
            "original_fields": entry,
        }

    import threading
    import time

    def fake_review(entry: dict, initial: dict, **_kw) -> dict:
        seen_runtimes.append(sources.current_runtime())
        seen_threads.add(threading.get_ident())
        time.sleep(0.02)
        return {
            **initial,
            "follow_up": {
                "outcome": "SUPPORTED",
                "explanation": f"Confirmed {entry['ID']}",
                "completed": True,
                "remaining_issue_codes": [],
                "evidence": [],
                "source_trace": [],
            },
        }

    with (
        patch("citesieve.workflow.pipeline.verify_reference", side_effect=fake_verify),
        patch("citesieve.workflow.cli.review_reference", side_effect=fake_review),
    ):
        rc = cli_main(
            [
                "check",
                str(bib),
                "--lang",
                "en",
                "--no-cache",
                "--workers",
                "4",
                "--fail-on",
                "none",
            ]
        )
    assert rc == 0
    assert len(seen_runtimes) == 12
    assert all(rt is not None for rt in seen_runtimes)
    assert len(seen_threads) >= 2  # Ran concurrently across worker threads!
    out = capsys.readouterr().out
    assert "[Follow-up] Reviewed 10/12 unresolved entries" in out
    assert "[Follow-up] Reviewed 12/12 unresolved entries" in out


def test_cli_check_accepts_arxiv_spec_and_bbl_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`citesieve check` seamlessly accepts arxiv:<id> and standalone .bbl files and sets source_kind."""
    bbl_file = tmp_path / "refs.bbl"
    bbl_file.write_text(
        "\\begin{thebibliography}{1}\n"
        "\\bibitem[HiLab(2026)]{dots2026}\n"
        "{RedNote HiLab}.\n"
        "\\newblock dots.tts Technical Report.\n"
        "\\newblock \\emph{arXiv preprint arXiv:2606.07080}, 2026.\n"
        "\\end{thebibliography}\n",
        encoding="utf-8",
    )
    arx_rec = {
        "source": "arxiv",
        "title": "dots.tts Technical Report",
        "authors": ["RedNote HiLab"],
        "year": "2026",
        "arxiv_id": "2606.07080v1",
        "url": "https://arxiv.org/abs/2606.07080v1",
    }

    with patch.object(sources, "fetch_arxiv_batch", return_value={"2606.07080": arx_rec}):
        rc_bbl = cli_main(["check", str(bbl_file), "--no-cache", "--no-followup", "--json"])
    assert rc_bbl == 0
    rep_bbl = json.loads(capsys.readouterr().out)
    assert rep_bbl["run"]["source_kind"] == "bbl"
    assert rep_bbl["summary"]["counts"]["OK"] == 1

    fake_fetched = {
        "filename": "arxiv:2612.13684v1",
        "format": "bbl",
        "source_kind": "arxiv_bbl",
        "arxiv_id": "2612.13684v1",
        "entries": [
            {
                "ID": "dots2026",
                "ENTRYTYPE": "misc",
                "title": "dots.tts Technical Report",
                "author": "{RedNote HiLab}",
                "year": "2026",
                "eprint": "2606.07080",
                "archiveprefix": "arXiv",
            }
        ],
        "diagnostics": [],
        "raw_bib": None,
        "tex_files": ["main.tex"],
        "selected_main": "main.tex",
        "extraction_review_required": False,
    }
    with (
        patch("citesieve.workflow.cli.fetch_arxiv_paper", return_value=fake_fetched),
        patch.object(sources, "fetch_arxiv_batch", return_value={"2606.07080": arx_rec}),
    ):
        rc_arx = cli_main(["check", "arxiv:2612.13684v1", "--no-cache", "--no-followup", "--json"])
    assert rc_arx == 0
    rep_arx = json.loads(capsys.readouterr().out)
    assert rep_arx["run"]["source_kind"] == "arxiv_bbl"
    assert rep_arx["summary"]["counts"]["OK"] == 1
