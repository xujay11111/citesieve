"""Check the effect of conference corroboration with recorded source responses."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.replay_review_causes import replay_with_details  # noqa: E402

from citesieve.workflow.followup import needs_follow_up  # noqa: E402


def recorded(key):
    return next(
        row
        for name in ("real_public_recorded", "real_public_additional")
        for row in map(json.loads, (ROOT / f"benchmarks/{name}.jsonl").read_text().splitlines())
        if row["entry"]["ID"] == key
    )


@pytest.mark.parametrize("key", ["cao2022pkd", "deng2019arcface", "liu2023geval"])
def test_matching_proceedings_keep_all_evidence_and_skip_unnecessary_retry(key):
    case = recorded(key)
    assert case["predicted_risk"] == "low"
    replay, (result,) = replay_with_details(case)
    assert replay["replay_status"] == "evaluated"
    assert result["status"] == "OK"
    assert not needs_follow_up(result)
    assert "tied_candidates" not in result
    assert result["hallucination_risk"]["level"] == "none"
    records = result["corroborating_records"]
    assert records[0]["doi"] == result["api_data"]["doi"]
    assert records[0]["source"] == result["source"] == "crossref"
    assert len(records) == (3 if key == "liu2023geval" else 2)
    assert all(r["url"].startswith("https://openreview.net/forum?id=") for r in records[1:])
    assert all("abstract" not in r for r in records)


@pytest.mark.parametrize("key", ["yin2024dmd2", "self_forcing", "ma2026rest3d", "lin2026bugauditor"])
def test_unresolved_conflicts_remain_visible(key):
    _, (result,) = replay_with_details(recorded(key))
    assert "corroborating_records" not in result
    assert len(result["tied_candidates"]) >= 2
    assert "CANDIDATE_AMBIGUOUS" in {issue["code"] for issue in result["issue_details"]}
