"""Adversarial P0/P1 regression tests for risk triage, review_plan, and core exports."""

from __future__ import annotations

import csv
import io
import json

import pytest

import citeguard.core as core
from citeguard.core.compare import compare_entry
from citeguard.core.review_plan import (
    build_review_plan,
    review_plan_csv,
    review_plan_markdown,
    review_section,
)
from citeguard.core.risk import annotate_results, assess_risk, resource_reasons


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
    forbidden = ("citeguard.sources", "citeguard.project", "citeguard.workflow", "citeguard.web")
    for path in core_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden), f"{path} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), f"{path} imports {node.module}"
