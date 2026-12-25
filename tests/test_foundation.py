"""Smoke tests for the CiteSieve foundation package (version, i18n, models)."""

from __future__ import annotations

import json
import re
import sys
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

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_version_and_constants() -> None:
    config = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', config, re.MULTILINE)
    assert version and citesieve.__version__ == version[1]
    assert SCHEMA_VERSION == 2
    assert ENTRY_STATUSES == ("OK", "WARNING", "ERROR", "NOT_FOUND", "UNVERIFIED")
    assert RISK_LEVELS == ("high", "medium", "low", "unknown", "none")
    assert [RISK_ORDER[level] for level in RISK_LEVELS] == [0, 1, 2, 3, 4]
    assert "matched" in CHECK_STATES
    assert "SUPPORTED" in FOLLOW_UP_OUTCOMES


def test_version_consistency_across_project_files() -> None:
    config = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"$', config, re.MULTILINE)
    assert match is not None
    expected_version = match[1]
    minor_match = re.match(r"^(\d+\.\d+)\.", expected_version)
    assert minor_match is not None
    expected_series = f"`{minor_match[1]}.x`"

    assert citesieve.__version__ == expected_version

    security_md = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert expected_series in security_md

    architecture_md = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert f'"tool_version": "{expected_version}"' in architecture_md

    demo_json = json.loads(
        (REPO_ROOT / "src" / "citesieve" / "web" / "demo.json").read_text(encoding="utf-8")
    )
    assert demo_json["report"]["run"]["tool_version"] == expected_version


def test_packaging_and_action_hygiene() -> None:
    action_text = (REPO_ROOT / "action.yml").read_text(encoding="utf-8")
    version_pos = action_text.find('if [ -n "$INPUT_CITESIEVE_VERSION" ]')
    local_pos = action_text.find('elif [ -f "${ACTION_PATH}/pyproject.toml" ]')
    assert version_pos != -1 and local_pos != -1 and version_pos < local_pos

    pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.setuptools.exclude-package-data]" in pyproject_text
    assert ".gitkeep" in pyproject_text
    assert not (REPO_ROOT / "src" / "citesieve" / "web" / ".gitkeep").exists()

    for rel in ("Dockerfile", "docker-compose.yml", ".github/dependabot.yml"):
        assert (REPO_ROOT / rel).is_file()


def test_benchmark_runner_review_burden_metrics() -> None:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts.benchmark_runner import compute_metrics, render_summary_markdown

    rows = [
        {"category": "real:test", "label": "negative", "status": "OK", "predicted_risk": "none"},
        {
            "category": "real:test",
            "label": "negative",
            "status": "ERROR",
            "predicted_risk": "medium",
        },
        {
            "category": "real:test",
            "label": "negative",
            "status": "UNVERIFIED",
            "predicted_risk": "unknown",
        },
        {
            "category": "real:test",
            "label": "negative",
            "status": "WARNING",
            "predicted_risk": "low",
        },
    ]
    metrics = compute_metrics(rows, total_seconds=0.1)
    assert metrics["fpr_high"] == 0.0
    assert metrics["fpr_medium"] == 0.25
    assert metrics["unknown_rate"] == 0.25
    assert metrics["review_burden"] == 0.75
    assert metrics["real_review_rate"] == 0.75

    summary_md = render_summary_markdown(metrics, mode="offline")
    assert "FPR@medium" in summary_md
    assert "Unknown rate" in summary_md
    assert "Review burden" in summary_md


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
