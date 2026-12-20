"""Regression tests for the real-paper snapshot workload report."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.snapshot_review_burden import DEFAULT_SNAPSHOT, summarize  # noqa: E402


def test_recorded_results_report_unverified_separately_from_unknown() -> None:
    summary = summarize(DEFAULT_SNAPSHOT)
    assert summary.total.references == 50
    assert len(summary.papers) == 7
    assert sorted(group.references for group in summary.disciplines.values()) == [10] * 5
    assert summary.total.risks == {"high": 1, "low": 20, "unknown": 9, "none": 20}
    assert summary.total.unverified == 10
    assert summary.total.metadata == 41
    assert summary.total.source_failures == 11
    assert summary.total.review == 30
    cv = summary.disciplines["cv_multimodal"]
    assert cv.risks["unknown"] == 0
    assert cv.unverified == 1


def test_snapshot_missing_evidence_and_source_failures_are_counted_once(tmp_path: Path) -> None:
    rows = [
        {
            "paper": "first",
            "discipline": "one",
            "predicted_risk": "none",
            "status": "UNVERIFIED",
            "api_data": {"title": "Candidate"},
            "source_trace": [{"outcome": "skipped", "reason": "source_paused"}],
            "api_errors": {"arxiv": "error"},
        },
        {
            "paper": "second",
            "discipline": "one",
            "predicted_risk": "low",
            "status": "WARNING",
            "source_trace": [{"outcome": "failed"}, {"outcome": "error"}],
        },
        {
            "paper": "third",
            "discipline": "two",
            "entry": {"_extraction_review": True},
        },
    ]
    snapshot = tmp_path / "inputs.jsonl"
    snapshot.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    summary = summarize(snapshot)
    assert summary.total.review == 3
    assert summary.total.unverified == 2
    assert summary.total.metadata == 1
    assert summary.total.source_failures == 2
    assert summary.total.risks["unknown"] == 1
    assert summary.papers["one", "first"].review == 1

    script = REPO_ROOT / "scripts" / "snapshot_review_burden.py"
    output = subprocess.run(
        [sys.executable, str(script), str(snapshot)],
        check=True,
        capture_output=True,
        text=True,
        cwd=tmp_path,
    ).stdout
    assert "| **Overall** | 3 | 0 | 0 | 1 (33.3%) | 1 (33.3%) | 1 | " in output
    assert "2 (66.7%) | 1 (33.3%) | 2 (66.7%) | 3 (100.0%) |" in output


@pytest.mark.parametrize(
    ("text", "message"),
    [("", "no snapshot references"), ("\n[0]", ":2: expected a JSON object")],
)
def test_snapshot_input_validation(tmp_path: Path, text: str, message: str) -> None:
    snapshot = tmp_path / "empty.jsonl"
    snapshot.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        summarize(snapshot)


def test_compact_recording_counts_selected_sources_only() -> None:
    summary = summarize(DEFAULT_SNAPSHOT.with_name("real_public_recorded.jsonl"))
    assert summary.total.metadata == 48
    assert summary.total.references == 50
