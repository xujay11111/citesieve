"""Unit tests for Layer-0 text unification, TypedDict contracts, and structured risk reason_codes."""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import get_type_hints

import pytest

import citesieve.core as core
import citesieve.core.compare.identifiers as core_identifiers
import citesieve.core.compare.title as core_title
import citesieve.core.names as core_names
import citesieve.models as models
import citesieve.sources._text as sources_text
import citesieve.text as text_mod
from citesieve.core.compare import compare_entry
from citesieve.core.risk import assess_risk

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import replay_review_causes as replay_causes  # noqa: E402


def _trace(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"source": src, "outcome": out} for src, out in pairs]


def test_layer0_text_is_pure_stdlib_only() -> None:
    text_path = Path(text_mod.__file__).resolve()
    tree = ast.parse(text_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                assert root in sys.stdlib_module_names, f"Non-stdlib import: {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".", 1)[0]
            assert root in sys.stdlib_module_names, f"Non-stdlib from-import: {node.module}"


def test_single_source_of_truth_identity_across_core_and_sources() -> None:
    assert sources_text.expand_latex_commands is text_mod.expand_latex_commands
    assert sources_text.strip_html_tags is text_mod.strip_html_tags
    assert sources_text.normalize_title is text_mod.normalize_title
    assert sources_text.normalize_doi is text_mod.normalize_doi
    assert sources_text.extract_arxiv_id is text_mod.extract_arxiv_id
    assert sources_text.split_authors is text_mod.split_authors
    assert sources_text.first_author_surname is text_mod.first_author_surname
    assert sources_text.github_repository is text_mod.github_repository
    assert sources_text.clean_text is text_mod.clean_text

    assert core_names.expand_latex_commands is text_mod.expand_latex_commands
    assert core_names.split_authors is text_mod.split_authors
    assert core_title.normalize_title is text_mod.normalize_title
    assert core_title.strip_thousands_commas is text_mod.strip_thousands_commas
    assert core_identifiers.normalize_doi is text_mod.normalize_doi
    assert core_identifiers.extract_arxiv_id is text_mod.extract_arxiv_id
    assert core_identifiers.github_repository is text_mod.github_repository

    # Top-level core re-exports also point to the exact same Layer-0 objects.
    assert core.expand_latex_commands is text_mod.expand_latex_commands
    assert core.split_authors is text_mod.split_authors
    assert core.normalize_title is text_mod.normalize_title
    assert core.normalize_doi is text_mod.normalize_doi
    assert core.extract_arxiv_id is text_mod.extract_arxiv_id
    assert core.github_repository is text_mod.github_repository


def test_layer0_text_preserves_phase0_to_phase2_improvements() -> None:
    # /html/ arXiv URL + all 5 dict fields + embedded URL in note
    assert text_mod.extract_arxiv_id("https://arxiv.org/html/2401.12345v2") == "2401.12345v2"
    assert text_mod.extract_arxiv_id({"arxiv_id": "2305.00001"}) == "2305.00001"
    assert text_mod.extract_arxiv_id({"journal": "arXiv:2203.01234"}) == "2203.01234"
    assert text_mod.extract_arxiv_id({"note": "See https://arxiv.org/html/2402.54321"}) == "2402.54321"
    assert text_mod.extract_arxiv_id({"booktitle": "Preprint arXiv:2106.09685v1"}) == "2106.09685v1"
    assert text_mod.extract_arxiv_id({"howpublished": "https://arxiv.org/abs/1706.03762"}) == "1706.03762"

    # Semicolons, CJK delimiters, ASCII-comma CJK lists, Initial. Surname lists, braced collectives
    assert text_mod.split_authors("Alice Smith; Bob Jones") == ["Alice Smith", "Bob Jones"]
    assert text_mod.split_authors("周志华、张三、李四") == ["周志华", "张三", "李四"]
    assert text_mod.split_authors("周志华，张三；李四") == ["周志华", "张三", "李四"]
    assert text_mod.split_authors("周志华, 张三, 李四") == ["周志华", "张三", "李四"]
    assert text_mod.split_authors("V. Avanesov, N. Buzun") == ["V. Avanesov", "N. Buzun"]
    assert text_mod.split_authors("Vaswani, Ashish and {Foo and Bar Labs}") == [
        "Vaswani, Ashish",
        "{Foo and Bar Labs}",
    ]

    # HTML/JATS stripping, deep nested unbracing, CJK space collapse, thousands commas, LaTeX accents
    assert text_mod.strip_html_tags("CO<sub>2</sub> &amp; <jats:italic>H<sub>2</sub>O</jats:italic>") == "CO2 & H2O"
    assert text_mod.normalize_title("深度 学习 与 注意力 机制") == "深度学习与注意力机制"
    assert text_mod.normalize_title("{{{{{{Deep}}}}}} Learning with 1,000,000 Tokens") == (
        "deep learning with 1000000 tokens"
    )
    assert text_mod.expand_latex_commands(r"\emph{M{\"u}ller} in \LaTeX{}") == "Müller in LaTeX"
    assert text_mod.first_author_surname(r"M{\"u}ller, Hans and Bob Jones") == "Muller"
    assert text_mod.github_repository("https://github.com/OpenAI/Tiktoken.git") == "openai/tiktoken"
    assert text_mod.github_repository("https://github.com/OpenAI/Tiktoken/issues/42") == ""


def test_typeddict_contracts_in_models() -> None:
    for name in (
        "BibEntryDict",
        "CheckResultDict",
        "SourceRecordDict",
        "RiskDict",
        "VerificationResultDict",
        "ReportDict",
    ):
        cls = getattr(models, name)
        assert cls.__total__ is False, f"{name} must be TypedDict(total=False)"
        hints = get_type_hints(cls)
        assert hints, f"{name} should define typed fields"

    risk_hints = get_type_hints(models.RiskDict)
    assert "level" in risk_hints
    assert "reason_codes" in risk_hints
    assert "reasons" in risk_hints

    report_hints = get_type_hints(models.ReportDict)
    for key in ("schema_version", "lang", "run", "coverage", "summary", "references"):
        assert key in report_hints


def test_assess_risk_emits_structured_reason_codes_across_all_tiers() -> None:
    # 1. high: RETRACTED
    retracted_res = {
        "key": "ret1",
        "status": "OK",
        "retracted": True,
        "issue_details": [{"code": "RETRACTED"}],
    }
    for lang in ("en", "zh"):
        r = assess_risk(retracted_res, lang=lang)
        assert r["level"] == "high"
        assert "RETRACTED" in r["reason_codes"]

    # 2. high: MULTI_SOURCE_NOT_FOUND
    not_found_res = {
        "key": "nf1",
        "status": "NOT_FOUND",
        "original_fields": {"title": "Completely Fabricated Deep Learning Survey Paper"},
        "source_trace": _trace(
            ("crossref_title", "no_match"),
            ("openalex_title", "no_match"),
            ("arxiv_title", "no_match"),
        ),
    }
    r_nf = assess_risk(not_found_res, lang="zh")
    assert r_nf["level"] == "high"
    assert r_nf["reason_codes"] == ["MULTI_SOURCE_NOT_FOUND"]

    # 3. medium: DOI_CONFLICT
    doi_conflict_res = {
        "key": "doi1",
        "status": "ERROR",
        "bib_title": "Attention Is All You Need",
        "bib_doi": "10.1234/wrong",
        "api_data": {"title": "Attention Is All You Need", "authors": ["Ashish Vaswani"], "doi": "10.9999/real"},
        "checks": {"title": {"state": "matched"}, "authors": {"state": "matched"}},
        "issue_details": [{"code": "DOI_MISMATCH", "severity": "error"}],
    }
    r_doi = assess_risk(doi_conflict_res, lang="en")
    assert r_doi["level"] == "medium"
    assert "DOI_CONFLICT" in r_doi["reason_codes"]

    # 4. medium: AUTHOR_MAJORITY_MISMATCH
    auth_entry = {
        "ID": "auth1",
        "ENTRYTYPE": "article",
        "title": "Deep Residual Learning for Image Recognition",
        "author": "Fake Person One and Fake Person Two",
        "year": "2016",
    }
    auth_api = {
        "title": "Deep Residual Learning for Image Recognition",
        "authors": ["Kaiming He", "Xiangyu Zhang"],
        "year": "2016",
    }
    auth_cmp = compare_entry(auth_entry, api_data=auth_api, source="crossref_title", match_score=100, lang="en")
    r_auth = assess_risk(auth_cmp, lang="zh")
    assert r_auth["level"] == "medium"
    assert "AUTHOR_MAJORITY_MISMATCH" in r_auth["reason_codes"]

    # 5. medium: YEAR_EXTREME_MISMATCH
    year_entry = {
        "ID": "yr1",
        "ENTRYTYPE": "article",
        "title": "Deep Residual Learning for Image Recognition",
        "author": "Kaiming He and Xiangyu Zhang",
        "year": "2024",
    }
    year_cmp = compare_entry(year_entry, api_data=auth_api, source="crossref_title", match_score=100, lang="en")
    r_yr = assess_risk(year_cmp, lang="en")
    assert r_yr["level"] == "medium"
    assert "YEAR_EXTREME_MISMATCH" in r_yr["reason_codes"]

    # 6. low: BIB_SLIP & CANDIDATE_AMBIGUOUS
    bib_slip_res = {
        "key": "slip1",
        "status": "WARNING",
        "api_data": {"title": "Some Paper", "authors": ["Alice Smith"], "year": "2024"},
        "issue_details": [{"code": "YEAR_DIFFERENCE", "severity": "warning"}],
    }
    r_slip = assess_risk(bib_slip_res, lang="zh")
    assert r_slip["level"] == "low"
    assert r_slip["reason_codes"] == ["BIB_SLIP"]

    ambig_low_res = {
        "key": "amb1",
        "status": "WARNING",
        "api_data": {"title": "Some Paper", "authors": ["Alice Smith"], "year": "2024"},
        "issue_details": [{"code": "CANDIDATE_AMBIGUOUS", "severity": "warning"}],
    }
    r_amb_low = assess_risk(ambig_low_res, lang="zh")
    assert r_amb_low["level"] == "low"
    assert "CANDIDATE_AMBIGUOUS" in r_amb_low["reason_codes"]
    assert "BIB_SLIP" in r_amb_low["reason_codes"]

    # 7. unknown: BOOK_UNVERIFIED_UNKNOWN, NON_PAPER_UNKNOWN, PDF_GLUED_UNKNOWN, CANDIDATE_AMBIGUOUS
    book_res = {
        "key": "bk1",
        "status": "NOT_FOUND",
        "original_fields": {"ENTRYTYPE": "book", "title": "Principles of Compiler Design"},
        "source_trace": _trace(("crossref_title", "no_match")),
    }
    assert assess_risk(book_res, lang="zh")["reason_codes"] == ["BOOK_UNVERIFIED_UNKNOWN"]
    assert assess_risk(book_res, lang="en")["reason_codes"] == ["BOOK_UNVERIFIED_UNKNOWN"]

    ambig_unk_res = {
        "key": "amb_unk",
        "status": "UNVERIFIED",
        "issue_details": [{"code": "CANDIDATE_AMBIGUOUS", "severity": "warning"}],
        "source_trace": _trace(("crossref_title", "no_match")),
    }
    r_amb_unk = assess_risk(ambig_unk_res, lang="zh")
    assert r_amb_unk["level"] == "unknown"
    assert "CANDIDATE_AMBIGUOUS" in r_amb_unk["reason_codes"]
    assert "PENDING_CONSTRAINTS" in r_amb_unk["reason_codes"]

    # 8. none: clean OK & FOLLOWUP_SUPPORTED
    ok_res = {"key": "ok1", "status": "OK", "api_data": {"title": "Valid"}}
    r_ok = assess_risk(ok_res, lang="en")
    assert r_ok["level"] == "none"
    assert r_ok["reason_codes"] == []

    fu_res = {
        "key": "fu1",
        "status": "WARNING",
        "follow_up": {"completed": True, "outcome": "SUPPORTED", "resolved_issue_codes": ["YEAR_DIFFERENCE"]},
        "issue_details": [{"code": "YEAR_DIFFERENCE"}],
    }
    r_fu = assess_risk(fu_res, lang="zh")
    assert r_fu["level"] == "none"
    assert r_fu["reason_codes"] == ["FOLLOWUP_SUPPORTED"]


@pytest.mark.parametrize(
    ("level", "reason_codes", "expected_cause"),
    [
        ("unknown", ["BOOK_UNVERIFIED_UNKNOWN"], "check_book_catalog_or_isbn"),
        ("unknown", ["NON_PAPER_UNKNOWN"], "check_non_paper_resource_directly"),
        ("unknown", ["PDF_GLUED_UNKNOWN"], "check_pdf_extraction"),
        ("unknown", ["PRIMARY_REGISTRY_UNAVAILABLE"], "retry_core_registries"),
        ("unknown", ["PENDING_CONSTRAINTS", "CANDIDATE_AMBIGUOUS"], "disambiguate_candidates"),
        ("low", ["NON_PAPER_WEBPAGE_TITLE"], "check_webpage_title_and_content"),
        ("low", ["HF_DOI_TITLE_LOW"], "check_artifact_or_model_metadata"),
        ("low", ["ZENODO_SINGLE_UPLOADER_LOW"], "check_artifact_or_model_metadata"),
        ("low", ["PDF_SUFFIX_GLUED_LOW"], "check_pdf_extraction"),
        ("low", ["GITHUB_CITATION_TARGET"], "check_software_citation_target"),
        ("low", ["PREPRINT_ARXIV_DOI_LOW"], "check_version_or_identifier"),
        ("low", ["BIB_SLIP", "CANDIDATE_AMBIGUOUS"], "disambiguate_candidates"),
    ],
)
def test_replay_review_causes_uses_structured_reason_codes_locale_independently(
    level: str,
    reason_codes: list[str],
    expected_cause: str,
) -> None:
    # Chinese prose reasons — English prefix matching alone would fail,
    # proving structured reason_codes drive classification first.
    result = {
        "hallucination_risk": {
            "level": level,
            "reasons": ["中文判定说明（不应依赖英文前缀）"],
            "reason_codes": reason_codes,
        },
        "issue_details": [],
    }
    assert replay_causes.review_cause(result, set()) == expected_cause


def test_replay_review_causes_falls_back_to_english_prose_for_legacy_snapshots() -> None:
    legacy_book = {
        "hallucination_risk": {
            "level": "unknown",
            "reasons": ["Book/monograph entries have limited coverage in academic paper registries"],
        },
        "issue_details": [{"code": "SOURCE_NOT_FOUND"}],
    }
    assert replay_causes.review_cause(legacy_book, {"SOURCE_NOT_FOUND"}) == "check_book_catalog_or_isbn"

    legacy_code_field = {
        "hallucination_risk": {
            "level": "low",
            "code": "GITHUB_CITATION_TARGET",
            "reasons": ["中文说明"],
        },
        "issue_details": [],
    }
    assert replay_causes.review_cause(legacy_code_field, set()) == "check_software_citation_target"
