"""Tests for first-pass review causes from recorded source evidence."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import replay_review_causes as causes  # noqa: E402


def test_issue_counts_do_not_repeat_primary_and_secondary_codes() -> None:
    result = {
        "hallucination_risk": {"level": "low", "reasons": []},
        "issue_details": [{"code": "CANDIDATE_AMBIGUOUS"}, {"code": "YEAR_DIFFERENCE"}],
        "arxiv_comparison": {
            "issue_details": [{"code": "YEAR_DIFFERENCE"}, {"code": "YEAR_DIFFERENCE"}],
        },
    }
    codes = causes.issue_codes(result)
    assert codes == {"CANDIDATE_AMBIGUOUS", "YEAR_DIFFERENCE"}
    assert causes.review_cause(result, codes) == "disambiguate_candidates"


def test_resource_reason_takes_precedence_over_lookup_issue() -> None:
    result = {
        "hallucination_risk": {
            "level": "unknown",
            "reasons": ["Likely non-paper software, webpage, or documentation resource"],
        },
        "issue_details": [{"code": "SOURCE_NOT_FOUND"}],
    }
    assert causes.review_cause(result, causes.issue_codes(result)) == "check_non_paper_resource_directly"


def test_summary_uses_only_complete_replay_for_issue_and_cause_counts(tmp_path: Path) -> None:
    snapshot = tmp_path / "recorded.jsonl"
    rows = [
        {"id": "complete", "entry": {"ID": "complete"}},
        {"id": "partial", "entry": {"ID": "partial"}},
        {"id": "unreplayable", "entry": {"ID": "unreplayable"}},
    ]
    snapshot.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")

    def verify(entry: dict, *, lang: str) -> dict:
        return {
            "status": "WARNING",
            "hallucination_risk": {"level": "low", "reasons": []},
            "issue_details": [{"code": "YEAR_DIFFERENCE"}, {"code": "YEAR_DIFFERENCE"}],
        }

    def replay(case: dict) -> dict:
        if case["id"] == "unreplayable":
            return {"replay_status": "unreplayable", "predicted_risk": None}
        causes.runner.verify_reference(case["entry"], lang="en")
        return {
            "replay_status": "evaluated" if case["id"] == "complete" else "partial",
            "predicted_risk": "low",
        }

    with (
        patch.object(causes.runner, "verify_reference", side_effect=verify) as original,
        patch.object(causes.runner, "_run_offline_single", side_effect=replay) as run,
    ):
        summary = causes.summarize([snapshot])
    assert run.call_count == 3
    assert original.call_count == 2
    assert summary["risk_counts"] == {"low": 2, "unreplayable": 1}
    assert summary["complete_review_counts"] == {"low": 1, "unknown": 0}
    assert summary["issue_codes_by_risk"]["low"] == {"YEAR_DIFFERENCE": 1}
    assert summary["primary_causes_by_risk"]["low"] == {"check_venue_year_or_title": 1}


def test_recorded_snapshot_matches_actual_pipeline() -> None:
    summary = causes.summarize([causes.DEFAULT_SNAPSHOTS[0]])
    assert summary["references"] == 50
    assert summary["replay_status_counts"] == {"evaluated": 50}
    for risk in causes.REVIEW_LEVELS:
        assert sum(summary["primary_causes_by_risk"][risk].values()) == summary["risk_counts"][risk]
        assert sum(summary["status_by_risk"][risk].values()) == summary["risk_counts"][risk]
