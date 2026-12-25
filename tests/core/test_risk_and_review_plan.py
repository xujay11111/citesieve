"""Adversarial P0/P1 regression tests for risk triage, review_plan, and core exports."""

from __future__ import annotations

import csv
import io
import json

import pytest

import citesieve.core as core
from citesieve.core.compare import compare_entry
from citesieve.core.review_plan import (
    build_review_plan,
    review_plan_csv,
    review_plan_markdown,
    review_section,
)
from citesieve.core.risk import annotate_results, assess_risk, resource_reasons


def _trace(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"source": src, "outcome": out} for src, out in pairs]


def test_p0_rule1_retracted_is_always_high_risk() -> None:
    res = {
        "key": "ret1",
        "status": "ERROR",
        "retracted": True,
        "issue_details": [{"code": "RETRACTED", "severity": "error"}],
        "follow_up": {"completed": True, "outcome": "SUPPORTED"},
    }
    risk = assess_risk(res, lang="en")
    assert risk["level"] == "high"
    assert any("retract" in r.lower() for r in risk["reasons"])


def test_p0_rule2_identifier_failures_are_high_risk() -> None:
    for res in (
        {"status": "ERROR", "issue_details": [{"code": "ARXIV_NOT_FOUND"}]},
        {"status": "ERROR", "issue_details": [{"code": "ARXIV_MISMATCH"}]},
        {
            "status": "ERROR",
            "original_fields": {"doi": "10.1000/fake"},
            "source_trace": _trace(("crossref", "no_match"), ("datacite", "no_match")),
        },
        {
            "status": "ERROR",
            "api_data": {"title": "Other Work"},
            "issue_details": [{"code": "TITLE_MISMATCH"}],
            "source_trace": _trace(("crossref", "found")),
        },
    ):
        assert assess_risk(res, lang="en")["level"] == "high"


def test_p0_rule3_generic_cs_title_words_never_downgrade_high_risk() -> None:
    # "Adaptive Memory Module" without journal MUST stay high (never downgraded by 'module')!
    for title in (
        "Adaptive Memory Module",
        "Model Context Protocol for Multi-Agent Planning",
        "A Scalable Neural Engine Framework and Toolkit",
        "Distributed Simulation Platform for Embodied Agents",
    ):
        res = {
            "key": "fake",
            "status": "NOT_FOUND",
            "bib_title": title,
            "original_fields": {"ENTRYTYPE": "misc", "title": title, "author": "Alice Fake", "year": "2025"},
            "source_trace": _trace(
                ("crossref_title", "no_match"),
                ("openalex_title", "no_match"),
                ("arxiv_title", "no_match"),
            ),
        }
        assert resource_reasons(res, lang="en") == []
        assert assess_risk(res, lang="en")["level"] == "high"


@pytest.mark.parametrize(
    "fields",
    [
        {"ENTRYTYPE": "software", "title": "PyBullet"},
        {"ENTRYTYPE": "online", "title": "Some Webpage"},
        {"ENTRYTYPE": "webpage", "title": "Docs"},
        {"ENTRYTYPE": "manual", "title": "Manual"},
        {"ENTRYTYPE": "misc", "title": "PyBullet", "url": "https://github.com/bulletphysics/bullet3"},
        {"ENTRYTYPE": "misc", "title": "Llama 3", "url": "https://huggingface.co/meta-llama/Llama-3"},
        {"ENTRYTYPE": "misc", "title": "Nerfies", "url": "https://nerfies.github.io/"},
        {"ENTRYTYPE": "misc", "title": "PyTorch", "url": "https://docs.pytorch.org/en/stable/"},
        {"ENTRYTYPE": "misc", "title": "Release Post", "url": "https://openai.com/blog/gpt-4"},
    ],
)
def test_p0_rule3_strong_non_paper_signals_become_unknown(fields: dict) -> None:
    res = {
        "key": "res1",
        "status": "NOT_FOUND",
        "original_fields": fields,
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    assert resource_reasons(res, lang="en")
    assert assess_risk(res, lang="en")["level"] == "unknown"


@pytest.mark.parametrize(
    "fields",
    [
        {
            "title": "gliner2-privacy-filter-PII-multi",
            "howpublished": "Hugging Face model card, https://huggingface.co/fastino/gliner2-privacy-filter-PII-multi",
        },
        {
            "title": "synthetic_pii_finance_multilingual",
            "howpublished": "Hugging Face dataset, https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual",
        },
        {"title": "CVE-2022-36043", "note": "https://nvd.nist.gov/vuln/detail/CVE-2022-36043"},
    ],
)
def test_misc_huggingface_howpublished_and_exact_nvd_note(fields: dict) -> None:
    result = {
        "status": "NOT_FOUND",
        "original_fields": {"ENTRYTYPE": "misc", **fields},
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    for lang in ("en", "zh"):
        assert resource_reasons(result, lang=lang)
        assert assess_risk(result, lang=lang)["level"] == "unknown"
        assert assess_risk({**result, "retracted": True}, lang=lang)["level"] == "high"
        assert assess_risk(
            {**result, "issue_details": [{"code": "ARXIV_NOT_FOUND"}]}, lang=lang
        )["level"] == "high"


@pytest.mark.parametrize(
    "fields",
    [
        {"howpublished": "Hugging Face model card"},
        {"howpublished": "Hugging Face model card, https://huggingface.co.example.org/org/model"},
        {"howpublished": "Hugging Face model card, https://huggingface.co@evil.org/org/model"},
        {"howpublished": "Hugging Face model card, https://huggingface.co/docs/transformers"},
        {"howpublished": "Hugging Face model card, https://huggingface.co/org/model/tree/main"},
        {"howpublished": "Hugging Face dataset, https://huggingface.co/org/model"},
        {"howpublished": "Hugging Face dataset, https://huggingface.co/datasets/org"},
        {"howpublished": "Hugging Face model card, https://huggingface.co/org/model", "ENTRYTYPE": "article"},
        {"howpublished": "Hugging Face model card, https://huggingface.co/org/model", "journal": "Journal of Example Studies"},
        {"howpublished": "Hugging Face model card, https://huggingface.co/org/model", "doi": "10.1000/paper"},
        {"howpublished": "Hugging Face model card, https://huggingface.co/org/model", "eprint": "2501.00001"},
        {"title": "CVE-2022-36043", "note": "https://nvd.nist.gov/vuln/detail/CVE-2022-36044"},
        {"title": "CVE-2022-36043", "note": "https://nvd.nist.gov.example.org/vuln/detail/CVE-2022-36043"},
        {"title": "CVE-2022-36043", "note": "https://nvd.nist.gov/search/CVE-2022-36043"},
        {"title": "CVE-2022-36043", "note": "See https://nvd.nist.gov/vuln/detail/CVE-2022-36043"},
        {"title": "An analysis of CVE-2022-36043", "note": "https://nvd.nist.gov/vuln/detail/CVE-2022-36043"},
        {"title": "CVE-2022-36043", "note": "https://nvd.nist.gov/vuln/detail/CVE-2022-36043", "booktitle": "NeurIPS"},
    ],
)
def test_misc_resource_fields_do_not_downgrade_ambiguous_links_or_papers(fields: dict) -> None:
    result = {
        "status": "NOT_FOUND",
        "original_fields": {"ENTRYTYPE": "misc", "title": "A scholarly paper title", **fields},
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    assert resource_reasons(result, lang="en") == []
    assert assess_risk(result, lang="en")["level"] == "high"


def test_p0_rule3_pdf_glued_title_becomes_unknown() -> None:
    res = {
        "key": "glued1",
        "status": "NOT_FOUND",
        "bib_title": "Compositional3dassetscreationusing diffusion",
        "original_fields": {
            "ENTRYTYPE": "article",
            "title": "Compositional3dassetscreationusing diffusion",
            "author": "Alice Smith",
        },
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
            ("dblp_title", "no_match"),
        ),
    }
    risk = assess_risk(res, lang="en")
    assert risk["level"] == "unknown"
    assert "pdf" in risk["reasons"][0].lower() or "glued" in risk["reasons"][0].lower()


def test_p0_rule4_needs_review_title_with_fake_authors_stays_medium() -> None:
    # "Deep Residual Learning for Visual Recognition" vs "Image Recognition" -> title.state == needs_review
    entry = {
        "ID": "chimera1",
        "ENTRYTYPE": "inproceedings",
        "title": "Deep Residual Learning for Visual Recognition",
        "author": "Alice Fake and Bob Hallucinated",
        "year": "2016",
    }
    api_data = {
        "title": "Deep Residual Learning for Image Recognition",
        "authors": ["Kaiming He", "Xiangyu Zhang", "Shaoqing Ren", "Jian Sun"],
        "year": "2016",
    }
    compared = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=91, lang="en")
    assert compared["checks"]["title"]["state"] == "needs_review"
    assert compared["checks"]["authors"]["state"] == "mismatch"
    risk = assess_risk(compared, lang="en")
    assert risk["level"] == "medium"


def test_p0_rule5_github_repository_title_exempt_from_medium_escalation() -> None:
    for key, title, repo in (
        ("pybullet", "PyBullet, a Python module for physics simulation for games, robotics and machine learning", "bullet3"),
        ("trimesh", "trimesh: Python library for loading and using triangular meshes", "trimesh"),
    ):
        entry = {
            "ID": key,
            "ENTRYTYPE": "misc",
            "title": title,
            "author": "Erwin Coumans",
            "url": f"https://github.com/org/{repo}",
        }
        api_data = {
            "title": repo,
            "authors": [],
            "year": None,
            "url": f"https://github.com/org/{repo}",
            "metadata_route": "github_repository_title",
        }
        compared = compare_entry(entry, api_data=api_data, source="webpage", match_score=40, lang="en")
        risk = assess_risk(compared, lang="en")
        assert risk["level"] != "medium"
        assert risk["level"] != "high"


def test_p0_rule6_missing_declared_fields_and_counts_use_neutral_wording() -> None:
    res = {
        "key": "nocounts",
        "status": "ERROR",
        "api_data": {"title": "Long Distinctive Academic Title Here"},
        "checks": {"title": {"state": "matched"}},
        "issue_details": [{"code": "AUTHOR_MISMATCH", "severity": "error"}],
    }
    risk_zh = assess_risk(res, lang="zh")
    risk_en = assess_risk(res, lang="en")
    assert risk_zh["level"] == "medium"
    assert "至少半数" not in " ".join(risk_zh["reasons"])
    assert risk_en["level"] == "medium"
    assert "at least half" not in " ".join(risk_en["reasons"]).lower()


def test_review_plan_includes_not_found_and_unverified_sorted_by_risk() -> None:
    rows = [
        {
            "key": "z_low",
            "status": "WARNING",
            "bib_title": "Year Slip Paper Title Example",
            "original_fields": {"ID": "z_low", "title": "Year Slip Paper Title Example", "author": "Alice Smith", "year": "2023"},
            "api_data": {"title": "Year Slip Paper Title Example", "authors": ["Alice Smith"], "year": "2024", "url": "https://doi.org/10.1000/ok"},
            "evidence_id": "ev-1",
            "checks": {"title": {"state": "matched"}, "authors": {"state": "matched"}, "year": {"state": "needs_review"}},
            "issue_details": [{"code": "YEAR_DIFFERENCE", "severity": "warning"}],
        },
        {
            "key": "a_unverified",
            "status": "UNVERIFIED",
            "bib_title": "Network Failed Paper Title Example",
            "original_fields": {"ID": "a_unverified", "title": "Network Failed Paper Title Example", "author": "Bob Jones"},
            "source_trace": _trace(("crossref_title", "failed"), ("openalex_title", "no_match")),
            "issue_details": [{"code": "SOURCE_UNAVAILABLE", "severity": "unverified"}],
        },
        {
            "key": "b_notfound",
            "status": "NOT_FOUND",
            "bib_title": "=HYPERLINK(\"http://evil\", \"Fabricated Title\")",
            "original_fields": {"ID": "b_notfound", "title": "=HYPERLINK(\"http://evil\", \"Fabricated Title\")", "author": "Fake Person"},
            "source_trace": _trace(
                ("crossref_title", "no_match"),
                ("openalex_title", "no_match"),
                ("arxiv_title", "no_match"),
            ),
            "issue_details": [{"code": "SOURCE_NOT_FOUND", "severity": "unverified"}],
        },
        {
            "key": "m_chimera",
            "status": "ERROR",
            "bib_title": "+Chimera Paper Title Example",
            "original_fields": {"ID": "m_chimera", "title": "+Chimera Paper Title Example", "author": "Fake One and Fake Two"},
            "api_data": {"title": "+Chimera Paper Title Example", "authors": ["Real One", "Real Two"], "year": "2024"},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "mismatch"}},
            "issue_details": [{"code": "AUTHOR_MISMATCH", "severity": "error", "unmatched_count": 2, "declared_count": 2}],
        },
        {
            "key": "ok_entry",
            "status": "OK",
            "bib_title": "Completely Fine Paper",
            "issue_details": [],
        },
    ]

    counts = annotate_results(rows, lang="en")
    assert counts == {"high": 1, "medium": 1, "low": 1, "unknown": 1, "none": 1}

    assert review_section(rows[1]) == "primary"  # UNVERIFIED
    assert review_section(rows[2]) == "primary"  # NOT_FOUND
    assert review_section(rows[4]) is None  # OK

    report = {
        "run": {"selected_input": "paper.bib", "completed": True, "checked_at": "2026-12-09T00:00:00Z"},
        "coverage": {"input_complete": True},
        "references": rows,
    }
    plan = build_review_plan(report, lang="en")
    keys = [item["key"] for item in plan["items"]]
    # Sorted by RISK_ORDER: high (b_notfound) -> medium (m_chimera) -> low (z_low) -> unknown (a_unverified)
    assert keys == ["b_notfound", "m_chimera", "z_low", "a_unverified"]
    by_key = {item["key"]: item for item in plan["items"]}
    assert by_key["b_notfound"]["category"] == "high_risk"
    assert by_key["a_unverified"]["category"] == "source_required"

    # Markdown renders cleanly in both languages
    md_en = review_plan_markdown(plan, lang="en")
    md_zh = review_plan_markdown(plan, lang="zh")
    assert "b_notfound" in md_en and "a_unverified" in md_en
    assert "b_notfound" in md_zh and "a_unverified" in md_zh

    # CSV has flat human-readable columns, zero JSON blobs, and formula-injection protection
    csv_text = review_plan_csv(plan, lang="en")
    parsed_rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(parsed_rows) == 4
    assert [r["key"] for r in parsed_rows] == ["b_notfound", "m_chimera", "z_low", "a_unverified"]
    assert parsed_rows[0]["title"].startswith("'=")
    assert parsed_rows[1]["title"].startswith("'+")
    for row in parsed_rows:
        for val in row.values():
            if val.startswith(("{", "[")):
                with pytest.raises(json.JSONDecodeError):
                    json.loads(val)


@pytest.mark.parametrize("payload", ["=1+1", "+CMD()", "-2+3", "@SUM(A1)", "\t=foo", "\r=bar", "\n=baz", "  =leading_space"])
def test_csv_formula_injection_all_triggers(payload: str) -> None:
    report = {
        "run": {"selected_input": "inj.bib", "completed": True},
        "coverage": {"input_complete": True},
        "references": [
            {
                "key": payload,
                "status": "NOT_FOUND",
                "bib_title": payload,
                "original_fields": {"ID": payload, "title": payload},
                "source_trace": _trace(
                    ("crossref_title", "no_match"),
                    ("openalex_title", "no_match"),
                    ("arxiv_title", "no_match"),
                ),
            }
        ],
    }
    plan = build_review_plan(report, lang="en")
    csv_text = review_plan_csv(plan, lang="en")
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert rows[0]["key"].startswith("'")
    assert rows[0]["title"].startswith("'")


def test_core_exports_all_locked_symbols() -> None:
    required = [
        "BibInput",
        "load_bib",
        "inspect_bib",
        "resolve_inheritance",
        "mask_bib_comments",
        "ParsedAuthor",
        "parse_author",
        "author_checks",
        "normalize_name",
        "split_authors",
        "same_person",
        "unicode_entry",
        "expand_latex_commands",
        "normalize_title",
        "title_word_difference",
        "is_pdf_glued_title",
        "normalize_doi",
        "extract_arxiv_id",
        "github_repository",
        "normalize_venue",
        "canonical_venue_match",
        "compare_entry",
        "assess_risk",
        "annotate_results",
        "resource_reasons",
        "review_section",
        "build_review_plan",
        "review_plan_markdown",
        "review_plan_csv",
    ]
    for name in required:
        assert hasattr(core, name), f"Missing locked core export: {name}"


def test_review_plan_missing_year_recommendation_and_zh_csv() -> None:
    report = {
        "run": {"selected_input": "paper.bib", "completed": True},
        "coverage": {"input_complete": True},
        "references": [
            {
                "key": "noyear2024",
                "status": "WARNING",
                "bib_title": "Attention Is All You Need",
                "evidence_id": "ev-42",
                "original_fields": {
                    "ID": "noyear2024",
                    "ENTRYTYPE": "inproceedings",
                    "title": "Attention Is All You Need",
                    "author": "Ashish Vaswani",
                },
                "api_data": {
                    "title": "Attention Is All You Need",
                    "authors": ["Ashish Vaswani"],
                    "year": "2017",
                    "url": "https://doi.org/10.1000/vaswani",
                },
                "checks": {
                    "title": {"state": "matched"},
                    "authors": {"state": "matched"},
                    "year": {"state": "not_provided"},
                },
                "issue_details": [{"code": "INPUT_YEAR_MISSING", "severity": "warning"}],
            }
        ],
    }
    plan = build_review_plan(report, lang="zh")
    assert len(plan["items"]) == 1
    item = plan["items"][0]
    assert item["category"] == "missing_year"
    assert item["recommendations"][0]["field"] == "year"
    assert item["recommendations"][0]["to"] == "2017"

    csv_zh = review_plan_csv(plan, lang="zh")
    rows = list(csv.DictReader(io.StringIO(csv_zh)))
    assert len(rows) == 1
    assert rows[0]["引用键"] == "noyear2024"
    assert "year:" in rows[0]["建议修改字段"] and "2017" in rows[0]["建议修改字段"]
    assert "https://doi.org/10.1000/vaswani" in rows[0]["证据链接"]


def test_core_layer_isolation_never_imports_higher_layers() -> None:
    import ast
    from pathlib import Path

    core_dir = Path(core.__file__).resolve().parent
    forbidden = ("citesieve.sources", "citesieve.project", "citesieve.workflow", "citesieve.web")
    for path in core_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden), f"{path} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), f"{path} imports {node.module}"


def test_github_citation_recommended_paper_is_low_not_medium() -> None:
    # ref-001: GitHub repo "Sophon-Realtime v1" whose README/CFF recommends "Speak Early, Commit Late"
    entry = {
        "ID": "ref001",
        "ENTRYTYPE": "misc",
        "title": "Sophon-Realtime v1",
        "author": "{Sophon Team}",
        "year": "2026",
        "url": "https://github.com/example/sophon-realtime",
    }
    api_data = {
        "source": "github_citation",
        "title": "Speak Early, Commit Late: Streaming Speech Models",
        "authors": ["Alice Zhang", "Bob Li"],
        "year": "2026",
        "citation_role": "recommended_work",
    }
    compared = compare_entry(entry, api_data=api_data, source="github_citation", match_score=20, lang="en")
    risk_en = assess_risk(compared, lang="en")
    risk_zh = assess_risk(compared, lang="zh")
    assert risk_en["level"] == "low"
    assert risk_zh["level"] == "low"
    assert any("software repository" in r.lower() and "recommended paper" in r.lower() for r in risk_en["reasons"])
    assert any("软件仓库" in r and "推荐论文" in r for r in risk_zh["reasons"])

    # Even if title matches and only authors differ on github_citation, must stay low (not medium)
    same_title_entry = {**entry, "title": "Speak Early, Commit Late: Streaming Speech Models"}
    compared_auth = compare_entry(
        same_title_entry, api_data=api_data, source="github_citation", match_score=100, lang="en"
    )
    assert assess_risk(compared_auth, lang="en")["level"] == "low"


def test_pdf_glued_venue_suffix_stays_low_while_real_hallucinations_stay_high_medium() -> None:
    # ref-060: glued Thinking Machines Lab venue suffix
    ref60_entry = {
        "ID": "ref060",
        "ENTRYTYPE": "article",
        "title": "Interaction models for collaborative agents . Thinking Machines Lab: Connectionism",
        "author": "Alice Smith and Bob Jones",
        "year": "2025",
        "_extraction_review": True,
    }
    ref60_api = {
        "title": "Interaction models for collaborative agents",
        "authors": ["Alice Smith", "Bob Jones"],
        "year": "2025",
    }
    ref60 = compare_entry(ref60_entry, api_data=ref60_api, source="crossref_title", match_score=74, lang="en")
    assert assess_risk(ref60, lang="en")["level"] == "low"

    # ref-055: glued Science Advances, 9(13) even on identifier-routed Crossref match
    ref55_entry = {
        "ID": "ref055",
        "ENTRYTYPE": "article",
        "title": "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation.Science Advances, 9(13)",
        "author": "Andrew Reece and Gus Cooney",
        "year": "2023",
        "doi": "10.1126/sciadv.adf3197",
        "_extraction_review": True,
    }
    ref55_api = {
        "title": "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation",
        "authors": ["Andrew Reece", "Gus Cooney"],
        "year": "2023",
        "doi": "10.1126/sciadv.adf3197",
    }
    ref55 = compare_entry(ref55_entry, api_data=ref55_api, source="crossref", match_score=85, lang="en")
    ref55["source_trace"] = _trace(("crossref", "found"))
    assert assess_risk(ref55, lang="en")["level"] == "low"

    # Pre-built snapshot with TITLE_MISMATCH + _extraction_review=True + glued suffix also stays low
    legacy_snapshot = {
        "key": "ref055_snap",
        "status": "ERROR",
        "original_fields": {
            "title": ref55_entry["title"],
            "_extraction_review": True,
        },
        "api_data": ref55_api,
        "source_trace": _trace(("crossref", "found")),
        "issue_details": [{"code": "TITLE_MISMATCH", "severity": "error"}],
    }
    assert assess_risk(legacy_snapshot, lang="en")["level"] == "low"

    # Real mid-title negation / model-number swap / fabricated sequel MUST remain high/medium!
    for bad_title, api_title in (
        ("Learning Representations without Contrastive Loss", "Learning Representations with Contrastive Loss"),
        ("GPT-5 Technical Report for Multimodal Reasoning. Science Advances, 9(13)", "GPT-4 Technical Report for Multimodal Reasoning"),
        ("Deep Residual Learning for Image Recognition: Part 2", "Deep Residual Learning for Image Recognition"),
    ):
        bad_entry = {
            "ID": "adv",
            "ENTRYTYPE": "article",
            "title": bad_title,
            "author": "Alice Smith",
            "year": "2024",
            "_extraction_review": True,
        }
        bad_api = {"title": api_title, "authors": ["Alice Smith"], "year": "2024"}
        title_routed = compare_entry(bad_entry, api_data=bad_api, source="crossref_title", match_score=88, lang="en")
        assert assess_risk(title_routed, lang="en")["level"] == "medium"

        id_routed = compare_entry(bad_entry, api_data=bad_api, source="crossref", match_score=88, lang="en")
        id_routed["source_trace"] = _trace(("crossref", "found"))
        assert assess_risk(id_routed, lang="en")["level"] == "high"


def test_reachable_non_paper_webpage_title_mismatch_is_low_not_medium() -> None:
    # Reachable standalone product/docs/model pages (webpage & page_metadata) stay low
    for key, title, url, html_title, source, route in (
        (
            "ref027",
            "Nemotron-3.5-ASR-Streaming-0.6B Model Card",
            "https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b",
            "nvidia/nemotron-3.5-asr-streaming-0.6b · Hugging Face",
            "webpage",
            "html_title",
        ),
        (
            "ref049",
            "Pipecat Real-Time Voice Framework Documentation",
            "https://docs.pipecat.ai/guides/supported-services",
            "Supported Services - Pipecat",
            "webpage",
            "html_title",
        ),
        (
            "ref053_live",
            "Alibaba Cloud Real-Time Speech Recognition Service",
            "https://www.alibabacloud.com/help/en/isi/developer-reference/overview",
            "Overview - Intelligent Speech Interaction - Alibaba Cloud Documentation Center",
            "webpage",
            "html_title",
        ),
        (
            "mcp_page",
            "Model context protocol",
            "https://modelcontextprotocol.io",
            "What is the Model Context Protocol (MCP)?",
            "page_metadata",
            "json_ld_article",
        ),
        (
            "aa_page",
            "Artificial Analysis Speech Reasoning",
            "https://artificialanalysis.ai/methodology/speech-reasoning",
            "Speech Reasoning Benchmarking Methodology | Artificial Analysis",
            "webpage",
            "html_title",
        ),
    ):
        entry = {"ID": key, "ENTRYTYPE": "misc", "title": title, "url": url}
        api_data = {
            "source": source,
            "title": html_title,
            "authors": [],
            "year": None,
            "url": url,
            "metadata_route": route,
        }
        compared = compare_entry(entry, api_data=api_data, source=source, match_score=30, lang="en")
        risk_en = assess_risk(compared, lang="en")
        risk_zh = assess_risk(compared, lang="zh")
        assert risk_en["level"] == "low"
        assert risk_zh["level"] == "low"
        assert any("html <title>" in r.lower() for r in risk_en["reasons"])
        assert any("网页" in r and "标题" in r for r in risk_zh["reasons"])

    # Academic articles (with journal/DOI/arXiv) OR academic DB sources MUST stay medium/high!
    for academic_entry in (
        {
            "ID": "journal_paper",
            "ENTRYTYPE": "article",
            "title": "Totally Fabricated Paper Title Here",
            "journal": "Nature",
            "url": "https://www.alibabacloud.com/help/en/some-page",
        },
        {
            "ID": "doi_paper",
            "ENTRYTYPE": "misc",
            "title": "Totally Fabricated Paper Title Here",
            "doi": "10.1000/real-doi",
            "url": "https://modelcontextprotocol.io",
        },
    ):
        api_data = {
            "source": "webpage",
            "title": "Unrelated Completely Different Subject Matter",
            "authors": [],
            "year": None,
            "url": academic_entry["url"],
            "metadata_route": "html_title",
        }
        compared = compare_entry(academic_entry, api_data=api_data, source="webpage", match_score=10, lang="en")
        assert assess_risk(compared, lang="en")["level"] == "medium"

    # Academic DB source TITLE_MISMATCH stays medium (title-routed) / high (identifier-routed)
    for src, trace_src, expected in (
        ("crossref_title", "crossref_title", "medium"),
        ("arxiv_title", "arxiv_title", "medium"),
        ("crossref", "crossref", "high"),
        ("arxiv", "arxiv", "high"),
    ):
        entry = {
            "ID": f"acad_{src}",
            "ENTRYTYPE": "misc",
            "title": "Totally Fabricated Paper Title Here",
            "url": "https://modelcontextprotocol.io",
        }
        api_data = {"source": src, "title": "Completely Different Real Paper", "authors": ["Alice Smith"], "year": "2024"}
        compared = compare_entry(entry, api_data=api_data, source=src, match_score=20, lang="en")
        compared["source_trace"] = _trace((trace_src, "found"))
        assert assess_risk(compared, lang="en")["level"] == expected


def test_help_docs_path_and_platform_blurb_journal_not_found_is_unknown() -> None:
    # ref-053 / qwen_audio_realtime_2026: strong non-paper URL with no DOI/arXiv stays unknown
    # even when a .bbl/PDF extractor placed a platform blurb in journal!
    for fields in (
        {
            "ENTRYTYPE": "misc",
            "title": "Alibaba Cloud Speech Synthesis API Guide",
            "url": "https://www.alibabacloud.com/help/en/isi/getting-started",
        },
        {
            "ENTRYTYPE": "article",
            "title": "Qwen3-ASR-Flash-Realtime",
            "journal": "2026. Alibaba Cloud Model Studio",
            "url": "https://www.alibabacloud.com/help/en/model-studio/qwen-asr",
        },
        {
            "ENTRYTYPE": "article",
            "title": "Nemotron ASR Model Card",
            "journal": "Hugging Face",
            "url": "https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b",
        },
    ):
        res = {
            "key": "nonpaper",
            "status": "NOT_FOUND",
            "original_fields": fields,
            "source_trace": _trace(
                ("crossref_title", "no_match"),
                ("openalex_title", "no_match"),
                ("arxiv_title", "no_match"),
            ),
        }
        assert resource_reasons(res, lang="en")
        assert assess_risk(res, lang="en")["level"] == "unknown"

    # Genuine academic journal article with companion GitHub URL MUST still stay high!
    fake_article = {
        "key": "fake_art",
        "status": "NOT_FOUND",
        "original_fields": {
            "ENTRYTYPE": "article",
            "title": "Hierarchical Retrieval Distillation for Multimodal Reasoning",
            "journal": "Journal of Example Studies",
            "url": "https://github.com/org/repo",
        },
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    assert resource_reasons(fake_article, lang="en") == []
    assert assess_risk(fake_article, lang="en")["level"] == "high"


@pytest.mark.parametrize(
    ("wrong", "declared", "expected_level"),
    [
        (1, 3, "medium"),  # 33.3% partial coauthor swap -> medium
        (2, 5, "medium"),  # 40.0% partial coauthor swap -> medium
        (2, 4, "medium"),  # 50.0% -> medium
        (1, 1, "medium"),  # single author wrong -> medium
        (1, 5, "low"),     # 20.0% < 30% -> low
        (1, 10, "low"),    # 10.0% consortium slip -> low
        (2, 12, "low"),    # 16.7% consortium slip -> low
    ],
)
def test_partial_coauthor_swap_threshold_at_30_percent(
    wrong: int, declared: int, expected_level: str
) -> None:
    res = {
        "key": f"swap_{wrong}_{declared}",
        "status": "ERROR",
        "api_data": {"title": "Deep Residual Learning for Image Recognition"},
        "original_fields": {"title": "Deep Residual Learning for Image Recognition"},
        "checks": {"title": {"state": "matched"}},
        "issue_details": [
            {
                "code": "AUTHOR_MISMATCH",
                "severity": "error",
                "unmatched_count": wrong,
                "declared_count": declared,
            }
        ],
    }
    risk_zh = assess_risk(res, lang="zh")
    risk_en = assess_risk(res, lang="en")
    assert risk_zh["level"] == expected_level
    assert risk_en["level"] == expected_level
    # Sub-50% medium escalations MUST NOT falsely claim "至少半数" / "at least half"
    if 0.30 <= wrong / declared < 0.50:
        assert "至少半数" not in " ".join(risk_zh["reasons"])
        assert "at least half" not in " ".join(risk_en["reasons"]).lower()
        assert f"{wrong}/{declared}" in " ".join(risk_zh["reasons"])
        assert f"{wrong}/{declared}" in " ".join(risk_en["reasons"])


def test_preprint_arxiv_doi_vs_published_doi_on_same_paper_is_low() -> None:
    # clear2026: submitted ACM DOI, DataCite matched exact same paper under 10.48550/arXiv.*
    entry = {
        "ID": "clear2026",
        "ENTRYTYPE": "inproceedings",
        "title": "CLEAR: Scalable Fault Tolerance for Distributed Cloud Systems",
        "author": "Alice Smith and Bob Jones",
        "year": "2026",
        "doi": "10.1145/3600006.3613142",
    }
    api_data = {
        "source": "datacite_title",
        "title": "CLEAR: Scalable Fault Tolerance for Distributed Cloud Systems",
        "authors": ["Alice Smith", "Bob Jones"],
        "year": "2026",
        "doi": "10.48550/arxiv.2601.12345",
    }
    compared = compare_entry(entry, api_data=api_data, source="datacite_title", match_score=100, lang="en")
    assert any(i["code"] == "DOI_MISMATCH" for i in compared["issue_details"])
    risk_en = assess_risk(compared, lang="en")
    risk_zh = assess_risk(compared, lang="zh")
    assert risk_en["level"] == "low"
    assert risk_zh["level"] == "low"
    assert any("10.48550/arXiv" in r for r in risk_en["reasons"])

    # Different publisher DOI (not arXiv preprint DOI) MUST stay medium!
    other_pub = {**api_data, "doi": "10.1145/9999999.0000001"}
    other_compared = compare_entry(entry, api_data=other_pub, source="crossref_title", match_score=100, lang="en")
    assert assess_risk(other_compared, lang="en")["level"] == "medium"

    # Confirmed nonexistent DOI (absent in Crossref + DataCite) MUST still stay high!
    fake_doi = dict(compared)
    fake_doi["source_trace"] = _trace(("crossref", "no_match"), ("datacite", "no_match"))
    assert assess_risk(fake_doi, lang="en")["level"] == "high"


def test_classic_print_books_without_doi_are_unknown_not_high() -> None:
    for kind, key, title, year in (
        ("book", "raiffa1982art", "The Art and Science of Negotiation", "1982"),
        ("book", "lax1986manager", "The Manager as Negotiator", "1986"),
        ("inbook", "chap1985", "Classic Chapter Without Digital Identifier", "1985"),
        ("booklet", "notes1980", "Lecture Booklet on Optimization Theory", "1980"),
        ("manual", "man1988", "UNIX Programmer Reference Manual", "1988"),
    ):
        res = {
            "key": key,
            "status": "NOT_FOUND",
            "original_fields": {"ENTRYTYPE": kind, "title": title, "year": year},
            "source_trace": _trace(
                ("crossref_title", "no_match"),
                ("openalex_title", "no_match"),
                ("arxiv_title", "no_match"),
            ),
        }
        risk_zh = assess_risk(res, lang="zh")
        risk_en = assess_risk(res, lang="en")
        assert risk_zh["level"] == "unknown"
        assert risk_en["level"] == "unknown"

    # A @book WITH a fake DOI absent in Crossref+DataCite MUST still stay high!
    fake_book = {
        "key": "fake_book",
        "status": "NOT_FOUND",
        "original_fields": {"ENTRYTYPE": "book", "title": "Fabricated Book With Fake DOI", "doi": "10.1000/fake-book"},
        "source_trace": _trace(
            ("crossref", "no_match"),
            ("datacite", "no_match"),
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    assert assess_risk(fake_book, lang="en")["level"] == "high"


def test_zenodo_single_uploader_and_hf_doi_triage() -> None:
    # Zenodo deposit with 1 uploader who matches one of the BibTeX authors -> low (not medium)
    zen_entry = {
        "ID": "zen1",
        "ENTRYTYPE": "misc",
        "title": "Artifact Dataset for Distributed Systems Evaluation",
        "author": "Alice Smith and Bob Jones and Carol Lee and Dan Park",
        "year": "2025",
    }
    zen_api = {
        "source": "datacite_title",
        "title": "Artifact Dataset for Distributed Systems Evaluation",
        "authors": ["Alice Smith"],
        "year": "2025",
        "doi": "10.5281/zenodo.1234567",
    }
    zen_res = compare_entry(zen_entry, api_data=zen_api, source="datacite_title", match_score=100, lang="en")
    assert assess_risk(zen_res, lang="en")["level"] == "low"
    assert assess_risk(zen_res, lang="zh")["level"] == "low"

    # Zenodo with 1 uploader who does NOT match any BibTeX author -> MUST stay medium!
    zen_wrong = {**zen_api, "authors": ["Completely Unrelated Uploader"]}
    zen_wrong_res = compare_entry(zen_entry, api_data=zen_wrong, source="datacite_title", match_score=100, lang="en")
    assert assess_risk(zen_wrong_res, lang="en")["level"] == "medium"

    # Hugging Face DOI (10.57967/hf/*): minor suffix difference (-v3) stays low (not medium)
    hf_entry = {
        "ID": "hf_model",
        "ENTRYTYPE": "misc",
        "title": "DeepSeek Model Weights for Reasoning",
        "author": "{DeepSeek Team}",
        "year": "2025",
    }
    hf_api = {
        "source": "datacite_title",
        "title": "deepseek-ai/DeepSeek-Model-v3",
        "authors": ["DeepSeek"],
        "year": "2025",
        "doi": "10.57967/hf/4242",
    }
    hf_res = compare_entry(hf_entry, api_data=hf_api, source="datacite_title", match_score=55, lang="en")
    assert resource_reasons(hf_res, lang="en")
    assert assess_risk(hf_res, lang="en")["level"] == "low"
    assert assess_risk(hf_res, lang="zh")["level"] == "low"

    # Unfound entry carrying a 10.57967/hf/* DOI (no confirmed DOI absence) -> unknown (not high)
    hf_unfound = {
        "key": "hf_nf",
        "status": "NOT_FOUND",
        "original_fields": {
            "ENTRYTYPE": "misc",
            "title": "Some Hugging Face Model Card",
            "doi": "10.57967/hf/9999",
        },
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    assert resource_reasons(hf_unfound, lang="en")
    assert assess_risk(hf_unfound, lang="en")["level"] == "unknown"


def test_primary_registry_quorum_guard_on_unverified_entries() -> None:
    # ransac / candor2023: UNVERIFIED where Crossref + OpenAlex BOTH failed while 3 specialized
    # sources (datacite, arxiv, openreview) returned no_match -> MUST stay unknown (not high)!
    unverified_no_primary = {
        "key": "ransac",
        "status": "UNVERIFIED",
        "original_fields": {
            "ENTRYTYPE": "article",
            "title": "Random sample consensus: A paradigm for model fitting",
            "journal": "Communications of the ACM",
            "year": "1981",
        },
        "source_trace": _trace(
            ("crossref_title", "failed"),
            ("openalex_title", "failed"),
            ("datacite_title", "no_match"),
            ("arxiv_title", "no_match"),
            ("openreview_title", "no_match"),
        ),
    }
    risk_zh = assess_risk(unverified_no_primary, lang="zh")
    risk_en = assess_risk(unverified_no_primary, lang="en")
    assert risk_zh["level"] == "unknown"
    assert risk_en["level"] == "unknown"
    assert any("Crossref/OpenAlex" in r for r in risk_zh["reasons"])
    assert any("Crossref/OpenAlex" in r for r in risk_en["reasons"])

    # When Crossref (or OpenAlex) DID complete with no_match alongside 2 others -> MUST escalate to high!
    for primary_src in ("crossref_title", "openalex_title"):
        unverified_with_primary = {
            **unverified_no_primary,
            "source_trace": _trace(
                (primary_src, "no_match"),
                ("datacite_title", "no_match"),
                ("arxiv_title", "no_match"),
                ("openreview_title", "failed"),
            ),
        }
        assert assess_risk(unverified_with_primary, lang="en")["level"] == "high"

    # When status == NOT_FOUND (all queried sources succeeded without error) -> stays high!
    not_found = {
        **unverified_no_primary,
        "status": "NOT_FOUND",
        "source_trace": _trace(
            ("datacite_title", "no_match"),
            ("arxiv_title", "no_match"),
            ("openreview_title", "no_match"),
        ),
    }
    assert assess_risk(not_found, lang="en")["level"] == "high"


def test_book_review_collision_stays_unknown_not_medium() -> None:
    entry = {
        "ID": "tsiatis2006semiparametric",
        "ENTRYTYPE": "book",
        "title": "Semiparametric Theory and Missing Data",
        "author": "Anastasios A. Tsiatis",
        "publisher": "Springer",
        "year": "2006",
    }
    api_data = {
        "source": "crossref_title",
        "crossref_type": "journal-article",
        "entry_type": "article",
        "title": "Semiparametric Theory and Missing Data",
        "authors": ["Konstantinos Fokianos"],
        "year": "2008",
        "venue": "Journal of the American Statistical Association",
    }
    compared = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    risk = assess_risk(compared, lang="en")
    assert risk["level"] == "unknown"
    assert any("book" in r.lower() or "isbn" in r.lower() for r in risk["reasons"])


def test_short_title_100_percent_fake_authors_and_editor_mismatch_escalate_medium() -> None:
    # Short title (3 words) + 100% fake authors + no matching alternative candidate -> medium
    entry = {
        "ID": "fake_gan",
        "ENTRYTYPE": "inproceedings",
        "title": "Generative Adversarial Nets",
        "author": "Fake Person and Ghost Author",
        "year": "2014",
    }
    api_data = {
        "title": "Generative Adversarial Nets",
        "authors": ["Ian Goodfellow", "Jean Pouget-Abadie"],
        "year": "2014",
    }
    compared = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    assert assess_risk(compared, lang="en")["level"] == "medium"

    # If an alternative candidate shares a declared author, short title stays low (namesake collision)
    with_alt = {
        **compared,
        "candidates": [
            {"selection": "selected", "authors": ["Ian Goodfellow"]},
            {"selection": "rejected", "authors": ["Fake Person"]},
        ],
    }
    assert assess_risk(with_alt, lang="en")["level"] == "low"

    # 100% fake editors on @proceedings -> medium (EDITOR_MISMATCH)
    proc_entry = {
        "ID": "fake_proc",
        "ENTRYTYPE": "proceedings",
        "title": "Proceedings of the International Conference on Reliable Citation Verification",
        "editor": "Ghost Editor and Phantom Chair",
        "year": "2024",
    }
    proc_api = {
        "title": "Proceedings of the International Conference on Reliable Citation Verification",
        "authors": [],
        "editors": ["Alice Real", "Bob Genuine"],
        "year": "2024",
    }
    proc_compared = compare_entry(proc_entry, api_data=proc_api, source="crossref_title", match_score=100, lang="en")
    assert any(i["code"] == "EDITOR_MISMATCH" for i in proc_compared["issue_details"])
    assert assess_risk(proc_compared, lang="en")["level"] == "medium"


def test_one_of_four_coauthor_swap_nonfuzzy_vs_fuzzy_and_extreme_year() -> None:
    # 1-of-4 non-fuzzy fake author swap -> medium
    entry_fake = {
        "ID": "swap1of4",
        "ENTRYTYPE": "inproceedings",
        "title": "Deep Residual Learning for Image Recognition",
        "author": "Kaiming He and Xiangyu Zhang and Shaoqing Ren and Ghost Author",
        "year": "2016",
    }
    api_data = {
        "title": "Deep Residual Learning for Image Recognition",
        "authors": ["Kaiming He", "Xiangyu Zhang", "Shaoqing Ren", "Jian Sun"],
        "year": "2016",
    }
    res_fake = compare_entry(entry_fake, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    assert assess_risk(res_fake, lang="en")["level"] == "medium"

    # 1-of-4 minor surname typo (Smyth vs Smith) -> stays low
    entry_typo = {
        "ID": "typo1of4",
        "ENTRYTYPE": "inproceedings",
        "title": "Deep Residual Learning for Image Recognition",
        "author": "Kaiming He and Xiangyu Zhang and Shaoqing Ren and Alice Smyth",
        "year": "2016",
    }
    api_typo = {**api_data, "authors": ["Kaiming He", "Xiangyu Zhang", "Shaoqing Ren", "Alice Smith"]}
    res_typo = compare_entry(entry_typo, api_data=api_typo, source="crossref_title", match_score=100, lang="en")
    assert assess_risk(res_typo, lang="en")["level"] == "low"

    # Extreme year difference (>= 5y) -> medium (except @book and matched anthology reprints)
    entry_yr = {
        "ID": "yr_far",
        "ENTRYTYPE": "article",
        "title": "Deep Residual Learning for Image Recognition",
        "author": "Kaiming He and Xiangyu Zhang and Shaoqing Ren and Jian Sun",
        "year": "2008",
    }
    res_yr = compare_entry(entry_yr, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    assert assess_risk(res_yr, lang="en")["level"] == "medium"

    # Multi-edition @book with 10-year difference stays low
    book_yr = {**entry_yr, "ENTRYTYPE": "book"}
    res_book_yr = compare_entry(book_yr, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    assert assess_risk(res_book_yr, lang="en")["level"] == "low"

    # Guardrails: non-distinctive short title, _extraction_review, UNVERIFIED, or missing/ambiguous authors
    # must NOT false-escalate YEAR_EXTREME_MISMATCH to medium!
    short_yr = compare_entry(
        {"ID": "short_yr", "ENTRYTYPE": "article", "title": "The Viterbi Algorithm", "author": "G. David Forney", "year": "1973"},
        api_data={"title": "The Viterbi Algorithm", "authors": ["G. David Forney"], "year": "2011"},
        source="crossref_title",
        match_score=100,
        lang="en",
    )
    assert assess_risk(short_yr, lang="en")["level"] == "low"

    extraction_yr = compare_entry(
        {**entry_yr, "_extraction_review": True},
        api_data=api_data,
        source="crossref_title",
        match_score=100,
        lang="en",
    )
    assert assess_risk(extraction_yr, lang="en")["level"] == "low"

    missing_src_auth = compare_entry(
        entry_yr,
        api_data={**api_data, "authors": []},
        source="crossref_title",
        match_score=100,
        lang="en",
    )
    assert missing_src_auth["status"] == "UNVERIFIED"
    assert assess_risk(missing_src_auth, lang="en")["level"] != "medium"

    ambig_yr = {
        **res_yr,
        "issue_details": [
            *res_yr["issue_details"],
            {"code": "CANDIDATE_AMBIGUOUS", "severity": "warning"},
        ],
    }
    assert assess_risk(ambig_yr, lang="en")["level"] == "low"

    missing_in_auth = compare_entry(
        {k: v for k, v in entry_yr.items() if k != "author"},
        api_data=api_data,
        source="crossref_title",
        match_score=100,
        lang="en",
    )
    assert assess_risk(missing_in_auth, lang="en")["level"] == "low"


def test_explicit_404_not_found_distinguished_from_unsearched_for_book_and_github() -> None:
    # @book with Open Library explicitly searched and no_match + general quorum -> medium
    checked_book = {
        "key": "fake_book_ol",
        "status": "NOT_FOUND",
        "original_fields": {
            "ENTRYTYPE": "book",
            "title": "Completely Fabricated Textbook of Nonexistent Methods",
            "author": "Ghost Author",
            "year": "2024",
        },
        "source_trace": _trace(
            ("openlibrary_title", "no_match"),
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    assert assess_risk(checked_book, lang="en")["level"] == "medium"

    # GitHub URL checked directly (github + webpage both no_match or explicit 404) -> medium
    dead_gh = {
        "key": "dead_gh",
        "status": "NOT_FOUND",
        "original_fields": {
            "ENTRYTYPE": "misc",
            "title": "Nonexistent Repo",
            "url": "https://github.com/nonexistent-org/nonexistent-repo-xyz",
        },
        "source_trace": [
            {"source": "github", "outcome": "no_match", "http_status": 404},
            {"source": "webpage", "outcome": "no_match", "http_status": 404},
        ],
    }
    assert assess_risk(dead_gh, lang="en")["level"] == "medium"

    # Failed/rate-limited GitHub check MUST remain unknown
    failed_gh = {
        **dead_gh,
        "status": "UNVERIFIED",
        "source_trace": [
            {"source": "github", "outcome": "failed", "reason": "rate limit"},
            {"source": "webpage", "outcome": "failed", "reason": "timeout"},
        ],
    }
    assert assess_risk(failed_gh, lang="en")["level"] == "unknown"


def test_review_plan_name_codes_includes_spelling_variant_and_forwards_lang() -> None:
    from citesieve.core.review_plan import NAME_CODES

    assert "AUTHOR_SPELLING_VARIANT" in NAME_CODES
    report = {
        "run": {"selected_input": "paper.bib", "completed": True},
        "coverage": {"input_complete": True},
        "references": [
            {
                "key": "umlaut1",
                "status": "WARNING",
                "bib_title": "Statistical Learning Theory Fundamentals",
                "evidence_id": "ev-umlaut",
                "original_fields": {
                    "ID": "umlaut1",
                    "title": "Statistical Learning Theory Fundamentals",
                    "author": "Hans Mueller and Alice Smith",
                    "year": "2020",
                    "doi": "10.1000/umlaut",
                },
                "api_data": {
                    "title": "Statistical Learning Theory Fundamentals",
                    "authors": ["Hans Müller", "Alice Smith"],
                    "year": "2020",
                    "doi": "10.1000/umlaut",
                    "url": "https://doi.org/10.1000/umlaut",
                },
                "checks": {"title": {"state": "matched"}, "authors": {"state": "needs_review"}},
                "issue_details": [{"code": "AUTHOR_SPELLING_VARIANT", "severity": "warning"}],
            }
        ],
    }
    plan = build_review_plan(report, lang="en")
    assert plan["items"][0]["category"] == "author_review"
    assert review_section(report["references"][0], lang="en") == "primary"
