"""Offline tests for Wave 1-3 workflow expansion: Open Library/Europe PMC, claims, batch, enrich, compare, CLI, pre-commit."""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from citeguard import sources
from citeguard.workflow.batch import (
    batch_summary_csv,
    batch_summary_html,
    batch_summary_markdown,
    run_batch_audit,
)
from citeguard.workflow.claims import check_claims
from citeguard.workflow.cli import main as cli_main
from citeguard.workflow.jobs import make_report
from citeguard.workflow.pipeline import verify_reference
from citeguard.workflow.report import report_html, report_markdown
from citeguard.workflow.server import create_server


def test_pipeline_routes_books_to_openlibrary_and_biomed_to_europe_pmc() -> None:
    # 1. @book without DOI/arXiv hits Open Library and verifies cleanly
    book_entry = {
        "ID": "raiffa1982",
        "ENTRYTYPE": "book",
        "title": "The Art and Science of Negotiation",
        "author": "Howard Raiffa",
        "publisher": "Harvard University Press",
        "year": "1982",
    }
    ol_rec = {
        "source": "openlibrary",
        "entry_type": "book",
        "title": "The Art and Science of Negotiation",
        "authors": ["Howard Raiffa"],
        "year": "1982",
        "publisher": "Harvard University Press",
        "url": "https://openlibrary.org/works/OL12345W",
    }
    with (
        patch.object(sources, "search_crossref_title", return_value=[]),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_openlibrary_books", return_value=[ol_rec]),
    ):
        res_book = verify_reference(book_entry, lang="en")
    assert res_book["status"] == "OK"
    assert res_book["source"] == "openlibrary"
    assert res_book["hallucination_risk"]["level"] == "none"

    # 2. Tier 2 fallback reaches Europe PMC and preserves retraction -> high!
    biomed_entry = {
        "ID": "retracted_biomed",
        "ENTRYTYPE": "article",
        "title": "Retracted Clinical Biomarker Study in Acute Care",
        "author": "Jane Smith and John Doe",
        "journal": "The Lancet",
        "year": "2020",
    }
    epmc_rec = {
        "source": "europe_pmc",
        "title": "Retracted Clinical Biomarker Study in Acute Care",
        "authors": ["Jane Smith", "John Doe"],
        "year": "2020",
        "venue": "The Lancet",
        "doi": "10.1016/s0140-6736(20)99999-9",
        "retracted": True,
        "retraction_notice": "Retracted Publication (Europe PMC)",
        "url": "https://europepmc.org/article/MED/12345678",
    }
    with (
        patch.object(sources, "search_crossref_title", return_value=[]),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_dblp", return_value=[]),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
        patch.object(sources, "search_europe_pmc", return_value=[epmc_rec]),
    ):
        res_epmc = verify_reference(biomed_entry, lang="en")
    assert res_epmc["retracted"] is True
    assert res_epmc["hallucination_risk"]["level"] == "high"
    assert res_epmc["source"] == "europe_pmc"


def test_claim_checks_deterministic_and_llm_grounding_enforcement() -> None:
    abstract_text = (
        "We propose PagedAttention, an attention algorithm inspired by virtual memory and paging "
        "in operating systems. Our serving system vLLM achieves near-zero waste in KV cache memory "
        "and improves throughput by 2.4x over existing LLM serving engines without sacrificing accuracy."
    )
    results = [
        {
            "key": "kwon2023",
            "status": "OK",
            "bib_title": "Efficient Memory Management for LLM Serving with PagedAttention",
            "source": "arxiv",
            "hallucination_risk": {"level": "none", "reasons": []},
            "api_data": {
                "title": "Efficient Memory Management for LLM Serving with PagedAttention",
                "url": "https://arxiv.org/abs/2309.06180",
                "extra": {"abstract": abstract_text},
            },
        }
    ]
    contexts_match = {
        "kwon2023": [
            {
                "key": "kwon2023",
                "file": "main.tex",
                "line": 12,
                "section": "Related Work",
                "sentence": "PagedAttention manages KV cache memory with paging and boosts throughput by 2.4x.",
                "context": "PagedAttention manages KV cache memory with paging and boosts throughput by 2.4x.",
            }
        ]
    }
    contexts_num_mismatch = {
        "kwon2023": [
            {
                "key": "kwon2023",
                "file": "main.tex",
                "line": 15,
                "section": "Related Work",
                "sentence": "PagedAttention reduces GPU power consumption by 87.5% on mobile phones.",
                "context": "PagedAttention reduces GPU power consumption by 87.5% on mobile phones.",
            }
        ]
    }

    with patch.object(
        sources,
        "fetch_abstract_for_result",
        return_value={"abstract": abstract_text, "source": "arxiv", "url": "https://arxiv.org/abs/2309.06180", "available": True},
    ) as mocked_fetch_abs:
        # 0. Multi-context key (cited 5 times) + duplicate keys list fetches abstract ONCE!
        multi_ctx = {
            "kwon2023": [
                {
                    "key": "kwon2023",
                    "file": "main.tex",
                    "line": 10 + i,
                    "section": "Related Work",
                    "sentence": f"PagedAttention manages KV cache memory with paging and boosts throughput by 2.4x (mention {i}).",
                    "context": "PagedAttention manages KV cache memory with paging and boosts throughput by 2.4x.",
                }
                for i in range(5)
            ]
        }
        out_multi = check_claims(
            multi_ctx,
            results,
            keys=["kwon2023", "kwon2023"],
            lang="zh",
        )
        assert out_multi["checked_count"] == 3  # capped at 3 contexts per key
        assert mocked_fetch_abs.call_count == 1

        # 1. Deterministic lexical match
        out_ok = check_claims(contexts_match, results, lang="zh")
        assert out_ok["mode"] == "lexical"
        assert out_ok["items"][0]["verdict"] == "LEXICAL_MATCH"
        assert "仅基于公开摘要" in out_ok["disclaimer"]
        # Bibliography status and risk MUST remain untouched
        assert results[0]["status"] == "OK"
        assert results[0]["hallucination_risk"]["level"] == "none"

        # 2. Deterministic numeric mismatch hint
        out_num = check_claims(contexts_num_mismatch, results, lang="en")
        assert out_num["items"][0]["verdict"] == "NUMERIC_MISMATCH_HINT"
        assert "NUMERIC_MISMATCH_HINT" in out_num["items"][0]["flags"]

        # 3. Mocked LLM with VERBATIM grounded quote -> SUPPORTED
        class _Resp:
            def __init__(self, payload: dict[str, Any]) -> None:
                self._payload = payload

            def __enter__(self) -> _Resp:
                return self

            def __exit__(self, *_a: object) -> None:
                return None

            def read(self, _n: int = -1) -> bytes:
                return json.dumps(
                    {"choices": [{"message": {"content": json.dumps(self._payload)}}]}
                ).encode("utf-8")

        grounded_llm = {
            "verdict": "SUPPORTED",
            "claim_quote": "boosts throughput by 2.4x",
            "abstract_quote": "improves throughput by 2.4x over existing LLM serving engines",
            "rationale": "Exact match in abstract.",
        }
        with patch("urllib.request.OpenerDirector.open", return_value=_Resp(grounded_llm)):
            out_llm_ok = check_claims(
                contexts_match,
                results,
                provider={"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"},
                lang="en",
            )
        assert out_llm_ok["mode"] == "llm"
        assert out_llm_ok["items"][0]["verdict"] == "SUPPORTED"
        assert out_llm_ok["items"][0]["grounding_verified"] is True
        assert out_llm_ok["items"][0]["grounding_failed"] is False

        # 4. Mocked LLM with FABRICATED quote -> mandatory downgrade to UNVERIFIED + GROUNDING_FAILED!
        ungrounded_llm = {
            "verdict": "SUPPORTED",
            "claim_quote": "reduces GPU power consumption by 87.5%",
            "abstract_quote": "Our mobile engine cuts battery draw by 87.5% across smartphones.",
            "rationale": "Hallucinated quote.",
        }
        with patch("urllib.request.OpenerDirector.open", return_value=_Resp(ungrounded_llm)):
            out_llm_bad = check_claims(
                contexts_num_mismatch,
                results,
                provider={"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"},
                lang="en",
            )
        assert out_llm_bad["items"][0]["verdict"] == "UNVERIFIED"
        assert out_llm_bad["items"][0]["grounding_failed"] is True
        assert "GROUNDING_FAILED" in out_llm_bad["items"][0]["flags"]

        # 5. SSRF guard blocks 169.254.169.254
        with pytest.raises(ValueError, match="Blocked link-local"):
            check_claims(
                contexts_match,
                results,
                provider={"base_url": "http://169.254.169.254/v1", "model": "x"},
                allow_private_provider=True,
            )


def test_batch_audit_leaderboard_sorting_and_formats(tmp_path: Path) -> None:
    clean_bib = tmp_path / "clean.bib"
    clean_bib.write_text(
        "@article{ok1, title={Attention Is All You Need}, author={Ashish Vaswani}, year={2017}}\n",
        encoding="utf-8",
    )
    risky_bib = tmp_path / "risky.bib"
    risky_bib.write_text(
        "@article{bad1, title={Retracted Paper <script>alert(1)</script>}, author={Fake Author}, year={2022}}\n",
        encoding="utf-8",
    )

    def fake_verify_entries(entries: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
        out = []
        for e in entries:
            if e["ID"] == "bad1":
                out.append(
                    {
                        "key": "bad1",
                        "status": "ERROR",
                        "retracted": True,
                        "bib_title": e["title"],
                        "hallucination_risk": {"level": "high", "reasons": ["retracted"]},
                        "issue_details": [{"code": "RETRACTED"}],
                    }
                )
            else:
                out.append(
                    {
                        "key": e["ID"],
                        "status": "OK",
                        "retracted": False,
                        "bib_title": e["title"],
                        "hallucination_risk": {"level": "none", "reasons": []},
                        "issue_details": [],
                    }
                )
        return out

    with patch("citeguard.workflow.batch.verify_entries", side_effect=fake_verify_entries):
        report = run_batch_audit([clean_bib, risky_bib], follow_up=False, use_cache=False, lang="en")

    # Risky paper with retracted=1, high=1 MUST sort first!
    assert [p["label"] for p in report["papers"]] == ["risky.bib", "clean.bib"]
    assert report["totals"]["retracted"] == 1
    assert report["totals"]["high"] == 1
    assert report["totals"]["none"] == 1

    md = batch_summary_markdown(report, lang="en")
    assert "risky.bib" in md and "clean.bib" in md
    csv_out = batch_summary_csv(report)
    assert "rank,input,label" in csv_out
    html_out = batch_summary_html(report, lang="en")
    assert "<script>alert(1)</script>" not in html_out
    assert "https://cdn" not in html_out


def test_server_enrich_claims_compare_and_report_duplicates_rendering(tmp_path: Path) -> None:
    raw_bib = (
        "@inproceedings{vaswani2017,\n"
        "  title = {Attention Is All You Need},\n"
        "  author = {Ashish Vaswani and Noam Shazeer},\n"
        "  booktitle = {Advances in Neural Information Processing Systems},\n"
        "  year = {2017}\n"
        "}\n\n"
        "@inproceedings{vaswani2017_dup,\n"
        "  title = {Attention Is All You Need},\n"
        "  author = {Ashish Vaswani and Noam Shazeer},\n"
        "  booktitle = {NeurIPS},\n"
        "  year = {2017},\n"
        "  doi = {10.5555/3295222.3295349}\n"
        "}\n"
    )
    entries = [
        {
            "ID": "vaswani2017",
            "ENTRYTYPE": "inproceedings",
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani and Noam Shazeer",
            "booktitle": "Advances in Neural Information Processing Systems",
            "year": "2017",
        },
        {
            "ID": "vaswani2017_dup",
            "ENTRYTYPE": "inproceedings",
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani and Noam Shazeer",
            "booktitle": "NeurIPS",
            "year": "2017",
            "doi": "10.5555/3295222.3295349",
        },
    ]

    def fake_verify(ents: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
        out = []
        for e in ents:
            out.append(
                {
                    "key": e["ID"],
                    "status": "OK",
                    "bib_title": e["title"],
                    "bib_authors": e["author"],
                    "bib_year": e["year"],
                    "source": "crossref",
                    "match_score": 100,
                    "api_data": {
                        "source": "crossref",
                        "title": "Attention Is All You Need",
                        "authors": ["Ashish Vaswani", "Noam Shazeer"],
                        "year": "2017",
                        "venue": "Advances in Neural Information Processing Systems",
                        "doi": "10.5555/3295222.3295349",
                        "pages": "5998--6008",
                        "extra": {"abstract": "The dominant sequence transduction models rely on self-attention mechanisms."},
                    },
                    "checks": {
                        "title": {"state": "matched", "input_value": e["title"], "source_value": "Attention Is All You Need"},
                        "authors": {"state": "matched", "input_value": e["author"], "source_value": ["Ashish Vaswani", "Noam Shazeer"]},
                        "year": {"state": "matched", "input_value": "2017", "source_value": "2017"},
                    },
                    "issues": [],
                    "issue_details": [],
                    "hallucination_risk": {"level": "none", "reasons": []},
                    "source_trace": [],
                }
            )
        return out

    server = create_server(host="127.0.0.1", port=0, cache_dir=None, state_dir=tmp_path / "jobs")
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def _req(method: str, path: str, body: dict[str, Any] | None = None, token: str = "") -> tuple[int, Any]:
        headers: dict[str, str] = {"Host": f"127.0.0.1:{port}"}
        data = None
        if token:
            headers["X-CiteGuard-Token"] = token
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw)
        finally:
            conn.close()

    try:
        with (
            patch("citeguard.workflow.jobs.verify_entries", side_effect=fake_verify),
            patch.object(
                sources,
                "fetch_abstract_for_result",
                return_value={
                    "abstract": "The dominant sequence transduction models rely on self-attention mechanisms.",
                    "source": "arxiv",
                    "url": "https://arxiv.org/abs/1706.03762",
                    "available": True,
                },
            ),
            patch.object(
                sources,
                "check_sources_health",
                return_value={"sources": {"europe_pmc": {"status": "ok"}, "openlibrary": {"status": "ok"}, "grobid": {"status": "ok"}}},
            ) as mocked_health,
        ):
            _, boot = _req("GET", "/api/bootstrap")
            tok = boot["token"]

            # 1. Health endpoint passes grobid_url
            st_h, h_body = _req(
                "POST",
                "/api/sources/health",
                {"timeout": 3, "grobid_url": "http://127.0.0.1:8070"},
                token=tok,
            )
            assert st_h == 200
            assert "grobid" in h_body["sources"]
            assert mocked_health.call_args.kwargs["grobid_url"] == "http://127.0.0.1:8070"

            # 2. Start job 1 & job 2
            st_j1, j1 = _req(
                "POST",
                "/api/jobs",
                {
                    "filename": "refs.bib",
                    "entries": entries,
                    "raw_bib": raw_bib,
                    "follow_up": False,
                    "citation_contexts": {
                        "vaswani2017": [
                            {
                                "key": "vaswani2017",
                                "file": "main.tex",
                                "line": 4,
                                "section": "Intro",
                                "sentence": "Sequence transduction models use self-attention mechanisms.",
                                "context": "Sequence transduction models use self-attention mechanisms.",
                            }
                        ]
                    },
                },
                token=tok,
            )
            assert st_j1 == 202
            job1_id = j1["id"]

            for _ in range(50):
                _, snap = _req("GET", f"/api/jobs/{job1_id}", token=tok)
                if snap["status"] == "completed":
                    break
                time.sleep(0.05)
            assert snap["status"] == "completed"
            assert len(snap["report"]["duplicates"]) == 1

            # 3. POST /api/jobs/<id>/enrich honors payload.lang and venue_style="short"
            st_e, enrich_res = _req(
                "POST",
                f"/api/jobs/{job1_id}/enrich",
                {"venue_style": "short", "lang": "en"},
                token=tok,
            )
            assert st_e == 200
            assert len(enrich_res["changes"]) >= 2
            assert any("Auto-enriched" in c["reason"] or "Normalized" in c["reason"] or "Missing" in c["reason"] or c["reason"].isascii() for c in enrich_res["changes"])
            assert "10.5555/3295222.3295349" in enrich_res["bib_patch"]["patched_bib"]
            assert "NeurIPS" in enrich_res["bib_patch"]["patched_bib"]
            assert "5998--6008" in enrich_res["bib_patch"]["patched_bib"]

            # 4. POST /api/jobs/<id>/claims merges sequential per-key checks without dropping prior keys
            st_c, claims_res = _req(
                "POST",
                f"/api/jobs/{job1_id}/claims",
                {"keys": ["vaswani2017"]},
                token=tok,
            )
            assert st_c == 200
            assert claims_res["checked_count"] == 1
            assert claims_res["items"][0]["verdict"] == "LEXICAL_MATCH"

            st_c2, claims_res2 = _req(
                "POST",
                f"/api/jobs/{job1_id}/claims",
                {"keys": ["vaswani2017_dup"]},
                token=tok,
            )
            assert st_c2 == 200
            assert claims_res2["checked_count"] == 1

            # Verify persisted claim_checks keeps BOTH vaswani2017 AND vaswani2017_dup!
            _, snap_after = _req("GET", f"/api/jobs/{job1_id}", token=tok)
            persisted_claims = snap_after["report"]["claim_checks"]
            assert persisted_claims["checked_count"] == 2
            assert {it["key"] for it in persisted_claims["items"]} == {
                "vaswani2017",
                "vaswani2017_dup",
            }
            md_txt = report_markdown(snap_after["report"], lang="zh")
            assert "重复引用提示" in md_txt
            assert "正文论断一致性核查" in md_txt
            html_txt = report_html(snap_after["report"], lang="en")
            assert "Duplicate Citations" in html_txt
            assert "Claim Consistency Checks" in html_txt

            # 5. GET /api/jobs/<id>/compare/<other_id>
            _, j2 = _req(
                "POST",
                "/api/jobs",
                {"filename": "refs.bib", "entries": [entries[0]], "raw_bib": raw_bib, "follow_up": False},
                token=tok,
            )
            job2_id = j2["id"]
            for _ in range(50):
                _, snap2 = _req("GET", f"/api/jobs/{job2_id}", token=tok)
                if snap2["status"] == "completed":
                    break
                time.sleep(0.05)

            st_cmp, cmp_res = _req("GET", f"/api/jobs/{job1_id}/compare/{job2_id}", token=tok)
            assert st_cmp == 200
            assert cmp_res["parent_job_id"] == job1_id
            assert cmp_res["child_job_id"] == job2_id
            assert cmp_res["before_total"] == 2
            assert cmp_res["after_total"] == 1
            assert "summary" in cmp_res
    finally:
        server.shutdown()
        server.server_close()


def test_cli_batch_enrich_and_precommit_hooks_yaml(tmp_path: Path) -> None:
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@inproceedings{vaswani2017,\n"
        "  title = {Attention Is All You Need},\n"
        "  author = {Ashish Vaswani and Noam Shazeer},\n"
        "  booktitle = {Advances in Neural Information Processing Systems},\n"
        "  year = {2017}\n"
        "}\n",
        encoding="utf-8",
    )
    enriched_out = tmp_path / "refs-enriched.bib"
    patch_out = tmp_path / "refs.patch"
    batch_html = tmp_path / "leaderboard.html"

    def fake_verify(ents: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
        return [
            {
                "key": ents[0]["ID"],
                "status": "OK",
                "bib_title": ents[0]["title"],
                "bib_authors": ents[0]["author"],
                "bib_year": "2017",
                "source": "crossref",
                "match_score": 100,
                "api_data": {
                    "source": "crossref",
                    "title": "Attention Is All You Need",
                    "authors": ["Ashish Vaswani", "Noam Shazeer"],
                    "year": "2017",
                    "venue": "Advances in Neural Information Processing Systems",
                    "doi": "10.5555/3295222.3295349",
                    "pages": "5998--6008",
                },
                "checks": {
                    "title": {"state": "matched"},
                    "authors": {"state": "matched"},
                    "year": {"state": "matched"},
                },
                "issues": [],
                "issue_details": [],
                "hallucination_risk": {"level": "none", "reasons": []},
                "source_trace": [],
            }
        ]

    with (
        patch("citeguard.workflow.cli.verify_entries", side_effect=fake_verify),
        patch("citeguard.workflow.batch.verify_entries", side_effect=fake_verify),
    ):
        rc_enrich = cli_main(
            [
                "enrich",
                str(bib),
                "-o",
                str(enriched_out),
                "--patch-out",
                str(patch_out),
                "--venue-style",
                "short",
                "--no-cache",
            ]
        )
        assert rc_enrich == 0
        assert enriched_out.is_file()
        assert "10.5555/3295222.3295349" in enriched_out.read_text(encoding="utf-8")
        assert "NeurIPS" in enriched_out.read_text(encoding="utf-8")
        assert patch_out.is_file()

        rc_batch = cli_main(
            [
                "batch",
                str(bib),
                "-o",
                str(batch_html),
                "--format",
                "html",
                "--no-cache",
                "--no-followup",
            ]
        )
        assert rc_batch == 0
        assert batch_html.is_file()
        assert "refs.bib" in batch_html.read_text(encoding="utf-8")

    # Verify .pre-commit-hooks.yaml exists and has valid hook definition
    hooks_file = Path(__file__).resolve().parents[2] / ".pre-commit-hooks.yaml"
    assert hooks_file.is_file()
    hooks_text = hooks_file.read_text(encoding="utf-8")
    assert "id: citeguard-changed" in hooks_text
    assert "citeguard check --changed-only --fail-on high" in hooks_text
    assert r"files: \.bib$" in hooks_text
    # Ensure YAML parses cleanly if PyYAML is installed
    try:
        import yaml

        parsed = yaml.safe_load(hooks_text)
        assert isinstance(parsed, list) and parsed[0]["id"] == "citeguard-changed"
    except ImportError:
        pass

    # Verify make_report includes duplicates list even when 0 duplicates
    rep = make_report([], [], [], complete=True, cache_hits=0, filename="empty.bib")
    assert rep["duplicates"] == []


def test_public_readiness_llm_ux_demo_zip_and_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify live LLM UX fixes, demo_paper.zip showcase, 5-discipline replay, and GitHub templates."""
    import base64
    from collections import Counter

    from citeguard import __version__
    from citeguard.core.duplicates import find_duplicate_entries
    from citeguard.project.intake import preview_input
    from citeguard.workflow.server import investigate_reference

    # 1. _llm_claim_check() zh prompt explicitly requests Simplified Chinese & sends User-Agent
    captured_reqs: list[Any] = []

    class _FakeLLMResp:
        def __init__(self, content: str) -> None:
            self._content = content

        def __enter__(self) -> _FakeLLMResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return json.dumps(
                {"choices": [{"message": {"content": self._content}}]}
            ).encode("utf-8")

    def _capture_open(req: Any, **_kw: Any) -> _FakeLLMResp:
        captured_reqs.append(req)
        return _FakeLLMResp(
            json.dumps(
                {
                    "verdict": "SUPPORTED",
                    "claim_quote": "boosts throughput",
                    "abstract_quote": "improves throughput by 2.4x over existing LLM serving engines",
                    "rationale": "摘要明确支持该性能提升结论。",
                },
                ensure_ascii=False,
            )
        )

    abs_txt = "Our serving system vLLM improves throughput by 2.4x over existing LLM serving engines."
    res_list = [
        {
            "key": "kwon2023",
            "status": "OK",
            "bib_title": "vLLM",
            "hallucination_risk": {"level": "none", "reasons": []},
            "api_data": {"title": "vLLM", "extra": {"abstract": abs_txt}},
        }
    ]
    ctx_map = {
        "kwon2023": [
            {
                "key": "kwon2023",
                "file": "main.tex",
                "line": 5,
                "section": "Intro",
                "sentence": "vLLM boosts throughput by 2.4x.",
                "context": "vLLM boosts throughput by 2.4x.",
            }
        ]
    }
    with (
        patch.object(
            sources,
            "fetch_abstract_for_result",
            return_value={"abstract": abs_txt, "source": "arxiv", "url": "", "available": True},
        ),
        patch("urllib.request.OpenerDirector.open", side_effect=_capture_open),
    ):
        zh_claims = check_claims(
            ctx_map,
            res_list,
            provider={"base_url": "http://10.1.2.3:8000/v1", "model": "deepseek-v4.1-flash"},
            allow_private_provider=True,
            lang="zh",
        )
    assert zh_claims["items"][0]["verdict"] == "SUPPORTED"
    assert len(captured_reqs) == 1
    sent_body = json.loads(captured_reqs[0].data.decode("utf-8"))
    assert "Simplified Chinese (简体中文)" in sent_body["messages"][0]["content"]
    assert captured_reqs[0].get_header("User-agent") == f"CiteGuard/{__version__}"

    # 2. CLI --allow-private-provider + CITEGUARD_LLM_API_KEY env fallback pass cleanly to check_claims
    demo_dir = Path(__file__).resolve().parents[2] / "examples" / "demo_paper"
    demo_zip = demo_dir / "demo_paper.zip"
    assert demo_zip.is_file()
    monkeypatch.setenv("CITEGUARD_LLM_API_KEY", "test-ephemeral-token")
    seen_claim_kwargs: dict[str, Any] = {}

    def _fake_cli_claims(contexts: Any, results: Any, **kw: Any) -> dict[str, Any]:
        seen_claim_kwargs.update(kw)
        return {"mode": "llm", "disclaimer": "", "checked_count": 0, "verdict_counts": {}, "items": []}

    def _fake_verify_ok(ents: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
        return [
            {
                "key": e["ID"],
                "status": "OK",
                "bib_title": e.get("title", ""),
                "hallucination_risk": {"level": "none", "reasons": []},
                "issues": [],
                "issue_details": [],
                "checks": {"title": {"state": "matched"}},
            }
            for e in ents
        ]

    with (
        patch("citeguard.workflow.cli.verify_entries", side_effect=_fake_verify_ok),
        patch("citeguard.workflow.cli.check_claims", side_effect=_fake_cli_claims),
    ):
        rc = cli_main(
            [
                "check",
                str(demo_zip),
                "--no-cache",
                "--no-followup",
                "--check-claims",
                "--llm-base-url",
                "http://10.1.2.3:8000/v1",
                "--llm-model",
                "deepseek-v4.1-flash",
                "--allow-private-provider",
                "--fail-on",
                "none",
            ]
        )
    assert rc == 0
    assert seen_claim_kwargs["allow_private_provider"] is True
    assert seen_claim_kwargs["provider"]["api_key"] == "test-ephemeral-token"

    # 3. /api/assist/investigate treats provider without explicit 'enabled' as enabled by default
    inv_reqs: list[Any] = []

    def _capture_inv_open(req: Any, **_kw: Any) -> _FakeLLMResp:
        inv_reqs.append(req)
        return _FakeLLMResp(json.dumps({"summary": "LLM summary", "next_steps": ["Check DOI"]}))

    with patch("urllib.request.OpenerDirector.open", side_effect=_capture_inv_open):
        inv_on = investigate_reference(
            {
                "key": "k1",
                "entry": {"ID": "k1", "title": "Paper"},
                "result": {"key": "k1", "status": "NOT_FOUND"},
                "provider": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"},
            }
        )
        inv_off = investigate_reference(
            {
                "key": "k1",
                "entry": {"ID": "k1", "title": "Paper"},
                "result": {"key": "k1", "status": "NOT_FOUND"},
                "provider": {"enabled": False, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"},
            }
        )
    assert inv_on["mode"] == "llm"
    assert inv_off["mode"] == "deterministic"
    assert len(inv_reqs) == 1
    assert inv_reqs[0].get_header("User-agent") == f"CiteGuard/{__version__}"

    # 4. examples/demo_paper/demo_paper.zip preview, cited-only filtering & duplicate detection
    prev = preview_input(
        {
            "filename": "demo_paper.zip",
            "content_base64": base64.b64encode(demo_zip.read_bytes()).decode("ascii"),
        }
    )
    entry_ids = [e["ID"] for e in prev["entries"]]
    assert len(entry_ids) == 7
    assert "uncited2020distractor" not in entry_ids
    assert set(prev["citation_contexts"]) == set(entry_ids)
    dups = find_duplicate_entries(prev["entries"], lang="en")
    assert len(dups) == 1
    assert set(dups[0]["keys"]) == {"vaswani2017attention", "vaswani2017dup"}

    # 5. Committed 5-discipline papers manifest, 50-case replay snapshot & GitHub templates
    repo_root = Path(__file__).resolve().parents[2]
    papers_manifest = json.loads(
        (repo_root / "benchmarks" / "papers_5disciplines.json").read_text(encoding="utf-8")
    )
    assert len(papers_manifest) == 10
    assert len({p["discipline"] for p in papers_manifest}) == 5

    replay_rows = [
        json.loads(line)
        for line in (repo_root / "benchmarks" / "real_public_replay.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(replay_rows) == 50
    assert Counter(r["discipline"] for r in replay_rows) == {
        "cv_multimodal": 10,
        "nlp_llm": 10,
        "robotics_embodied": 10,
        "systems_security": 10,
        "biomed_phys_math": 10,
    }
    assert all("source_trace" in r and "api_errors" in r for r in replay_rows)

    for rel in (
        ".github/ISSUE_TEMPLATE/bug_report.md",
        ".github/ISSUE_TEMPLATE/citation_edge_case.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
    ):
        assert (repo_root / rel).is_file(), f"Missing community template: {rel}"
