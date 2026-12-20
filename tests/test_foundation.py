"""Smoke tests for the CiteSieve foundation package (version, i18n, models)."""

from __future__ import annotations

import re
from pathlib import Path

import citesieve
from citesieve.i18n import (
    DEFAULT_LANG,
    SUPPORTED_LANGS,
    category_label,
    normalize_lang,
    risk_label,
    status_label,
    t,
)
from citesieve.models import (
    CHECK_STATES,
    ENTRY_STATUSES,
    FOLLOW_UP_OUTCOMES,
    RISK_LEVELS,
    RISK_ORDER,
    SCHEMA_VERSION,
    CheckResult,
    PatchHunk,
    SourceRecord,
    VerificationResult,
)


def test_version_and_constants() -> None:
    config = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', config, re.MULTILINE)
    assert version and citesieve.__version__ == version[1]
    assert SCHEMA_VERSION == 2
    assert ENTRY_STATUSES == ("OK", "WARNING", "ERROR", "NOT_FOUND", "UNVERIFIED")
    assert RISK_LEVELS == ("high", "medium", "low", "unknown", "none")
    assert [RISK_ORDER[level] for level in RISK_LEVELS] == [0, 1, 2, 3, 4]
    assert "matched" in CHECK_STATES
    assert "SUPPORTED" in FOLLOW_UP_OUTCOMES


def test_i18n_zh_and_en() -> None:
    assert DEFAULT_LANG == "zh"
    assert SUPPORTED_LANGS == ("zh", "en")
    assert normalize_lang("zh-CN") == "zh"
    assert normalize_lang("en-US") == "en"
    assert normalize_lang(None) == "zh"

    for level in RISK_LEVELS:
        assert risk_label(level, "zh") != f"risk.{level}"
        assert risk_label(level, "en") != f"risk.{level}"

    for status in ENTRY_STATUSES:
        assert status_label(status, "zh") != f"status.{status}"
        assert status_label(status, "en") != f"status.{status}"

    assert category_label("source_required", "en") != "category.source_required"
    assert "78.5%" in t("issue.TITLE_MISMATCH", lang="en", score=78.5)
    assert "78.5%" in t("issue.TITLE_MISMATCH", lang="zh", score=78.5)
    assert t("missing.key.example", lang="en") == "missing.key.example"


def test_model_roundtrips() -> None:
    check = CheckResult(state="matched", input_value="2024", source_value="2024")
    assert CheckResult.from_dict(check.to_dict()) == check

    rec = SourceRecord(
        source="crossref",
        title="Attention Is All You Need",
        authors=["Ashish Vaswani"],
        year="2017",
        doi="10.48550/arXiv.1706.03762",
        retracted=False,
    )
    restored_rec = SourceRecord.from_dict(rec.to_dict())
    assert restored_rec.title == rec.title
    assert restored_rec.authors == rec.authors
    assert restored_rec.retracted is False

    res = VerificationResult(
        key="vaswani2017",
        status="OK",
        bib_title="Attention Is All You Need",
        source="crossref",
        match_score=100,
        checks={"title": check.to_dict()},
    )
    restored_res = VerificationResult.from_dict(res.to_dict())
    assert restored_res.key == "vaswani2017"
    assert restored_res.status == "OK"
    assert restored_res.match_score == 100

    hunk = PatchHunk(
        key="vaswani2017",
        field="year",
        old_value="2016",
        new_value="2017",
        start_offset=42,
        end_offset=46,
        line_start=4,
        line_end=4,
        reason="Match Crossref year",
        evidence_ids=["ev-1"],
        source_urls=["https://doi.org/10.48550/arXiv.1706.03762"],
    )
    assert PatchHunk.from_dict(hunk.to_dict()) == hunk
