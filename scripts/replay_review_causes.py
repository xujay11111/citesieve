#!/usr/bin/env python3
"""Measure first-pass review causes from recorded public citations, offline."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from unittest.mock import patch

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import benchmark_runner as runner  # noqa: E402

DEFAULT_SNAPSHOTS = (
    _REPO_ROOT / "benchmarks" / "real_public_recorded.jsonl",
    _REPO_ROOT / "benchmarks" / "real_public_additional.jsonl",
)
REVIEW_LEVELS = ("low", "unknown")


def issue_codes(result: dict[str, Any]) -> set[str]:
    """Count each issue once across the primary and secondary arXiv checks."""
    return {
        str(item["code"])
        for comparison in (result, result.get("arxiv_comparison") or {})
        for item in comparison.get("issue_details", [])
        if item.get("code")
    }


def review_cause(result: dict[str, Any], codes: set[str]) -> str:
    """Assign one primary actionable cause to a low/unknown first-pass result.

    Prefers structured ``hallucination_risk["reason_codes"]`` / ``["code"]``
    emitted by ``assess_risk`` (locale-independent), falling back to English
    reason-prefix matching for older serialized snapshots without reason codes.
    """
    triage = result["hallucination_risk"]
    reasons = triage.get("reasons") or []
    reason_codes: set[str] = {
        str(code) for code in (triage.get("reason_codes") or []) if code
    }
    if triage.get("code"):
        reason_codes.add(str(triage["code"]))

    def has_code(*targets: str) -> bool:
        return bool(reason_codes.intersection(targets))

    def has_reason(prefix: str) -> bool:
        return any(reason.startswith(prefix) for reason in reasons)

    if triage["level"] == "unknown":
        if has_code("BOOK_UNVERIFIED_UNKNOWN") or has_reason("Book/monograph entries"):
            return "check_book_catalog_or_isbn"
        if has_code("NON_PAPER_UNKNOWN") or has_reason("Likely non-paper"):
            return "check_non_paper_resource_directly"
        if has_code("PDF_GLUED_UNKNOWN") or has_reason("Title appears to contain glued-word"):
            return "check_pdf_extraction"
        if has_code("PRIMARY_REGISTRY_UNAVAILABLE") or has_reason("Core general registries"):
            return "retry_core_registries"
        if has_code("CANDIDATE_AMBIGUOUS") or "CANDIDATE_AMBIGUOUS" in codes:
            return "disambiguate_candidates"
        if "SOURCE_UNAVAILABLE" in codes:
            return "retry_unavailable_sources"
        if "SOURCE_NOT_FOUND" in codes:
            return "expand_search_or_add_identifier"
        if result.get("api_data"):
            return "complete_missing_metadata"
        return "other_inconclusive"

    if (
        has_code("NON_PAPER_WEBPAGE_TITLE")
        or has_reason("Non-paper webpage")
        or "WEBPAGE_TITLE_DECORATION" in codes
    ):
        return "check_webpage_title_and_content"
    if (
        has_code("HF_DOI_TITLE_LOW", "ZENODO_SINGLE_UPLOADER_LOW")
        or has_reason("Record uses a Hugging Face")
        or has_reason("Zenodo artifact deposit")
    ):
        return "check_artifact_or_model_metadata"
    if (
        has_code("PDF_SUFFIX_GLUED_LOW")
        or has_reason("Title appears to have a trailing")
        or "PDF_TITLE_SUFFIX_GLUED" in codes
    ):
        return "check_pdf_extraction"
    if has_code("GITHUB_CITATION_TARGET") or has_reason("GitHub repository citation metadata"):
        return "check_software_citation_target"
    if has_code("CANDIDATE_AMBIGUOUS") or "CANDIDATE_AMBIGUOUS" in codes:
        return "disambiguate_candidates"
    if (
        has_code("PREPRINT_ARXIV_DOI_LOW")
        or has_reason("Title and authors match, but the source matched")
        or codes & {"ARXIV_VERSION_VARIANT", "DOI_MISMATCH"}
    ):
        return "check_version_or_identifier"
    if any(code.startswith(("SOURCE_", "INPUT_")) for code in codes) or codes & {
        "ARXIV_METADATA_INCOMPLETE", "ARXIV_UNVERIFIED", "IDENTIFIER_UNVERIFIED",
    }:
        return "complete_missing_metadata"
    if codes & {"VENUE_DIFFERENCE", "YEAR_DIFFERENCE", "TITLE_MINOR_DIFFERENCE"}:
        return "check_venue_year_or_title"
    if codes & {
        "AUTHORS_INCOMPLETE", "AUTHOR_ORDER", "AUTHOR_MISMATCH",
        "AUTHOR_GIVEN_NAME_VARIANT", "AUTHOR_GROUP_UNVERIFIED",
    }:
        return "check_author_list"
    return "other_minor_issue"


def replay_with_details(case: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Capture the normal verifier result before the runner strips its details."""
    captured = []
    verify_reference = runner.verify_reference

    def capture(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = verify_reference(*args, **kwargs)
        captured.append(result)
        return result

    with patch.object(runner, "verify_reference", side_effect=capture):
        row = runner._run_offline_single(case)
    return row, captured


def summarize(paths: list[Path] | tuple[Path, ...]) -> dict[str, Any]:
    """Replay each input once with the runner's recorded-source and socket guards."""
    risks: Counter[str] = Counter()
    replay_status: Counter[str] = Counter()
    by_risk_replay = defaultdict(Counter)
    by_risk_issues = defaultdict(Counter)
    by_risk_causes = defaultdict(Counter)
    by_risk_status = defaultdict(Counter)
    issues_only = defaultdict(Counter)
    ids: set[str] = set()

    for path in paths:
        for case in runner.load_jsonl(path):
            case_id = case["id"]
            if case_id in ids:
                raise ValueError(f"Duplicate citation id: {case_id}")
            ids.add(case_id)
            row, captured = replay_with_details(case)
            replay_status[row["replay_status"]] += 1
            risk = row["predicted_risk"] or "unreplayable"
            risks[risk] += 1
            by_risk_replay[risk][row["replay_status"]] += 1
            if row["replay_status"] != "evaluated" or risk not in REVIEW_LEVELS:
                continue
            result, = captured
            codes = issue_codes(result)
            by_risk_issues[risk].update(codes)
            if len(codes) == 1:
                issues_only[risk].update(codes)
            by_risk_causes[risk][review_cause(result, codes)] += 1
            by_risk_status[risk][result["status"]] += 1

    if not ids:
        raise ValueError("No snapshot references")

    return {
        "references": len(ids),
        "risk_counts": risks,
        "replay_status_counts": replay_status,
        "replay_status_by_risk": by_risk_replay,
        "complete_review_counts": {
            risk: sum(by_risk_status[risk].values()) for risk in REVIEW_LEVELS
        },
        "status_by_risk": by_risk_status,
        "issue_codes_by_risk": by_risk_issues,
        "sole_issue_codes_by_risk": issues_only,
        "primary_causes_by_risk": by_risk_causes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Issue counts are per reference and may overlap. Primary cause counts are exclusive. "
        "Cause and issue breakdowns include only complete replays."
    ))
    parser.add_argument("snapshots", nargs="*", type=Path, default=DEFAULT_SNAPSHOTS)
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.snapshots), indent=2, sort_keys=True))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
