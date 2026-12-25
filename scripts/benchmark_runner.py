#!/usr/bin/env python3
"""CiteSieve Cross-Discipline Benchmark Runner (offline, collect, and live modes).

Modes:
  --mode offline  Fast (<5s) offline replay of adversarial_hallucinations.jsonl
                  (plus optional --real-snapshot) through the real verify_reference
                  + compare_entry + assess_risk pipeline.
  --mode collect  Fetches public arXiv papers across disciplines via fetch_arxiv_paper,
                  deterministically samples up to --per-paper entries WITHOUT OK
                  pre-filtering, runs live verification + concurrent follow-up, and
                  writes real_results.jsonl, real_snapshot.jsonl, and summary.md.
  --mode live     Runs live verification + optional follow-up on a JSONL dataset and
                  reports latency percentiles, source hit shares, and risk metrics.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

from rich.console import Console
from rich.table import Table

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REPO_SRC = _REPO_ROOT / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from citesieve import core, sources  # noqa: E402
from citesieve.models import RISK_LEVELS, RISK_ORDER  # noqa: E402
from citesieve.project.arxiv_source import fetch_arxiv_paper  # noqa: E402
from citesieve.workflow.followup import (  # noqa: E402
    needs_follow_up,
    review_reference,
    unverified_follow_up,
)
from citesieve.workflow.pipeline import (  # noqa: E402
    entry_arxiv_id,
    verify_entries,
    verify_reference,
)

DEFAULT_ADVERSARIAL_PATH = _REPO_ROOT / "benchmarks" / "adversarial_hallucinations.jsonl"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        records.append(json.loads(stripped))
    return records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _meets_min_risk(predicted: str, expected_min: str) -> bool:
    """Return True if predicted risk is at least as severe as expected_min."""
    return RISK_ORDER.get(predicted, 9) <= RISK_ORDER.get(expected_min, 9)


_TRACE_SOURCE_TO_ADAPTER: dict[str, str] = {
    "crossref": "crossref_doi",
    "datacite": "datacite_doi",
    "arxiv": "arxiv",
    "arxiv_abstract_html": "arxiv",
    "arxiv_version_html": "arxiv",
    "datacite_arxiv": "arxiv",
    "crossref_title": "crossref_title",
    "crossref_bibliographic": "crossref_bibliographic",
    "openalex_title": "openalex_title",
    "arxiv_title": "arxiv_title",
    "arxiv_history": "arxiv_history",
    "openreview_title": "openreview_title",
    "datacite_title": "datacite_title",
    "acl_anthology_title": "acl_title",
    "dblp_title": "dblp_title",
    "semantic_scholar_title": "semantic_scholar_title",
    "europe_pmc_title": "europe_pmc_title",
    "openlibrary_title": "openlibrary_title",
    "github": "github",
    "webpage": "webpage",
}
_REPLAY_ADAPTERS = frozenset(_TRACE_SOURCE_TO_ADAPTER.values())
_LEGACY_SOURCE_TO_ADAPTER = {
    "openalex": "openalex_title",
    "openreview": "openreview_title",
    "dblp": "dblp_title",
    "acl_anthology": "acl_title",
    "semantic_scholar": "semantic_scholar_title",
    "europe_pmc": "europe_pmc_title",
    "openlibrary": "openlibrary_title",
    "github_citation": "github",
    "page_metadata": "webpage",
}


def _adapter_name(source: str) -> str:
    return _TRACE_SOURCE_TO_ADAPTER.get(source, _LEGACY_SOURCE_TO_ADAPTER.get(source, source))


def _record_adapter(case: dict[str, Any], record: dict[str, Any], found: set[str]) -> str | None:
    source = str(case.get("source") or record.get("source") or "")
    adapter = _adapter_name(source)
    if source in {"crossref", "datacite", "arxiv"}:
        title_adapter = f"{source}_title"
        routes = found & {adapter, title_adapter}
        if source == "crossref" and "crossref_bibliographic" in found:
            routes.add("crossref_bibliographic")
        if len(routes) == 1:
            return next(iter(routes))
        if routes:
            return None
        entry = case["entry"]
        if source == "arxiv":
            return adapter if entry_arxiv_id(entry) else title_adapter
        doi = core.normalize_doi(str(entry.get("doi") or "")).casefold()
        record_doi = core.normalize_doi(str(record.get("doi") or "")).casefold()
        if not doi:
            return title_adapter
        return adapter if doi == record_doi else None
    return adapter if adapter in _REPLAY_ADAPTERS else None


def _mock_sources_from_snapshot(
    case: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, str], set[str]]:
    """Reconstruct source records, errors and explicit misses from retained evidence."""
    errors = {
        _adapter_name(str(source)): str(reason or "upstream_error")
        for source, reason in (case.get("api_errors") or {}).items()
    }
    if isinstance(case.get("recorded_sources"), dict):
        return dict(case["recorded_sources"]), errors, set()

    misses: set[str] = set()
    found: set[str] = set()
    queries: dict[str, set[str]] = {}
    for trace in case.get("source_trace") or []:
        if not isinstance(trace, dict):
            continue
        adapter = _adapter_name(str(trace.get("source") or ""))
        query = str(trace.get("query") or "")
        if query:
            queries.setdefault(adapter, set()).add(query)
        outcome = str(trace.get("outcome") or "").lower()
        reason = str(trace.get("reason") or "")
        if outcome == "found":
            found.add(adapter)
        elif outcome == "no_match":
            misses.add(adapter)
        elif outcome in {"failed", "error"} or (outcome == "skipped" and reason == "source_paused"):
            errors.setdefault(adapter, reason or "upstream_error")

    if isinstance(case.get("mock_sources"), dict):
        return dict(case["mock_sources"]), errors, misses

    values: dict[str, Any] = {}
    api_data = case.get("api_data")
    if isinstance(api_data, dict) and api_data:
        adapter = _record_adapter(case, api_data, found)
        if adapter:
            record = {**api_data, "source": api_data.get("source") or case.get("source") or adapter}
            values[adapter] = [record] if adapter.endswith("_title") or adapter in {"github", "crossref_bibliographic"} else record
    arxiv_data = case.get("arxiv_api_data")
    if isinstance(arxiv_data, dict) and arxiv_data:
        values.setdefault("arxiv", dict(arxiv_data))

    # A compact trace can contain several requests to the same adapter.
    # A conflict cannot be assigned to a particular request without its query.
    ambiguous = {
        adapter for adapter in found | values.keys() | misses
        if adapter in errors or (adapter in misses and (adapter in found or adapter in values))
    }
    ambiguous.update(adapter for adapter, requests in queries.items() if len(requests) > 1)
    for adapter in ambiguous:
        values.pop(adapter, None)
        misses.discard(adapter)
        errors.pop(adapter, None)
    return values, errors, misses


def _run_offline_single(case: dict[str, Any]) -> dict[str, Any]:
    mocks, errors, misses = _mock_sources_from_snapshot(case)
    is_snapshot = isinstance(case.get("recorded_sources"), dict) or (
        not isinstance(case.get("mock_sources"), dict) and (
            case.get("label") == "negative"
            or case.get("paper")
            or str(case.get("category") or "").startswith("real:")
            or any(key in case for key in ("api_data", "arxiv_api_data", "source_trace", "api_errors"))
        )
    )
    known = _REPLAY_ADAPTERS.intersection(mocks.keys() | errors.keys() | misses)
    # OpenAlex can be skipped by the pipeline before its adapter is called.
    # Compact captures retain the skipped outcome, which this pipeline emits
    # only for a paused OpenAlex source.
    openalex_paused = isinstance(case.get("recorded_sources"), dict) and (
        "openalex_title" not in known
        and any(
            trace.get("source") == "openalex_title" and trace.get("outcome") == "skipped"
            and trace.get("reason", "source_paused") == "source_paused"
            for trace in case.get("source_trace") or []
            if isinstance(trace, dict)
        )
    )
    if is_snapshot and not known and not openalex_paused:
        return {
            "id": case.get("id") or case["entry"].get("ID", "case"),
            "category": str(case.get("category") or "unknown"),
            "discipline": str(case.get("discipline") or "unknown"),
            "label": str(case.get("label") or "negative"),
            "replay_status": "unreplayable",
            "replay_reason": "missing_source_evidence",
            "status": None,
            "predicted_risk": None,
            "pass": None,
            "reasons": ["Snapshot has no replayable source record, search outcome, or source failure."],
            "snapshot": case,
        }

    missing: set[str] = set()

    def adapter_kwargs(adapter: str, default: Any) -> dict[str, Any]:
        def unavailable(*args: Any, **kwargs: Any) -> Any:
            missing.add(adapter)
            raise sources.ApiRequestError(f"Offline snapshot has no evidence for {adapter}")

        if adapter == "arxiv_history" and isinstance(case.get("recorded_sources"), dict):
            history = mocks.get(adapter)
            if isinstance(history, dict) and isinstance(history.get("by_base"), dict):
                by_base = history["by_base"]
                used_bases: set[str] = set()

                def replay_history(base: str, **kwargs: Any) -> Any:
                    result = by_base.get(base)
                    if base in used_bases or not isinstance(result, dict):
                        return unavailable()
                    used_bases.add(base)
                    if "error" in result:
                        raise sources.ApiRequestError(result["error"])
                    if "response" in result:
                        return result["response"]
                    return unavailable()

                return {"side_effect": replay_history}
            if adapter in known:
                # Older recordings held just one response or failure, without
                # the requested base. Do not reuse it for another invocation.
                used = False

                def replay_legacy_history(*args: Any, **kwargs: Any) -> Any:
                    nonlocal used
                    if used:
                        return unavailable()
                    used = True
                    if adapter in errors:
                        raise sources.ApiRequestError(errors[adapter])
                    return mocks.get(adapter, default)

                return {"side_effect": replay_legacy_history}

        if adapter in errors:
            return {"side_effect": sources.ApiRequestError(errors[adapter])}
        if adapter in known or not is_snapshot:
            return {"return_value": mocks.get(adapter, default)}

        return {"side_effect": unavailable}

    def optional_adapter_kwargs(adapter: str, default: Any) -> dict[str, Any]:
        if adapter in errors:
            return {"side_effect": sources.ApiRequestError(errors[adapter])}
        return {"return_value": mocks.get(adapter, default)}

    t0 = time.monotonic()
    patches = [
        patch.object(sources, "fetch_crossref_doi", **adapter_kwargs("crossref_doi", None)),
        patch.object(sources, "fetch_datacite_doi", **adapter_kwargs("datacite_doi", None)),
        patch.object(sources, "fetch_arxiv_metadata", **adapter_kwargs("arxiv", None)),
        patch.object(sources, "arxiv_history_metadata", **adapter_kwargs("arxiv_history", [])),
        patch(
            "socket.socket.connect",
            side_effect=AssertionError("Network access during offline replay"),
        ),
        patch(
            "socket.socket.connect_ex",
            side_effect=AssertionError("Network access during offline replay"),
        ),
        patch.object(sources, "search_crossref_title", **adapter_kwargs("crossref_title", [])),
        patch.object(
            sources, "search_crossref_locator", **adapter_kwargs("crossref_bibliographic", [])
        ),
        patch.object(sources, "search_openalex_title", **adapter_kwargs("openalex_title", [])),
        patch.object(sources, "search_arxiv_candidates", **adapter_kwargs("arxiv_title", [])),
        patch.object(sources, "search_openreview", **adapter_kwargs("openreview_title", [])),
        patch.object(sources, "search_datacite_title", **adapter_kwargs("datacite_title", [])),
        patch.object(sources, "search_acl_anthology", **adapter_kwargs("acl_title", [])),
        patch.object(sources, "search_dblp", **adapter_kwargs("dblp_title", [])),
        patch.object(
            sources, "search_semantic_scholar", **adapter_kwargs("semantic_scholar_title", [])
        ),
        patch.object(sources, "repository_records", **adapter_kwargs("github", [])),
        patch.object(sources, "webpage_metadata", **adapter_kwargs("webpage", None)),
        patch.object(
            sources, "search_europe_pmc", create=True, **adapter_kwargs("europe_pmc_title", [])
        ),
        patch.object(
            sources,
            "search_openlibrary_books",
            create=True,
            **adapter_kwargs("openlibrary_title", []),
        ),
        patch.object(
            sources,
            "search_inspire_hep",
            create=True,
            **optional_adapter_kwargs("inspire_hep_title", []),
        ),
        patch.object(
            sources,
            "fetch_inspire_hep_doi",
            create=True,
            **optional_adapter_kwargs("inspire_hep_doi", None),
        ),
        patch.object(
            sources,
            "search_zbmath",
            create=True,
            **optional_adapter_kwargs("zbmath_title", []),
        ),
    ]
    with ExitStack() as stack:
        for ctx_mgr in patches:
            stack.enter_context(ctx_mgr)
        runtime = sources.Runtime(cache_dir=None)
        if openalex_paused:
            runtime.pause_source("api.openalex.org", 3600, "source_paused")
        with sources.use_runtime(runtime):
            res = verify_reference(case["entry"], lang="en")
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    predicted_risk = str((res.get("hallucination_risk") or {}).get("level") or "unknown")
    label = str(case.get("label") or "positive")
    expected_min = str(case.get("expected_min_risk") or ("medium" if label == "positive" else "none"))
    if label == "positive":
        passed = _meets_min_risk(predicted_risk, expected_min)
    else:
        passed = predicted_risk not in {"high", "medium"}
    return {
        "id": case.get("id") or case["entry"].get("ID", "case"),
        "category": str(case.get("category") or "unknown"),
        "discipline": str(case.get("discipline") or "unknown"),
        "label": label,
        "expected_min_risk": expected_min,
        **_review_flags(case, res),
        "status": res.get("status"),
        "predicted_risk": predicted_risk,
        "source": res.get("source"),
        "retracted": bool(res.get("retracted", False)),
        "pass": None if missing else passed,
        "replay_status": "partial" if missing else "evaluated",
        "missing_adapters": sorted(missing),
        "source_trace": res.get("source_trace", []),
        "elapsed_ms": elapsed_ms,
        "reasons": (res.get("hallucination_risk") or {}).get("reasons", []),
        **({"locator_lookup": res["locator_lookup"]} if "locator_lookup" in res else {}),
    }


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[k], 2)


def _review_flags(case: dict[str, Any], res: dict[str, Any]) -> dict[str, bool]:
    traces = [*(res.get("source_trace") or []), *((res.get("follow_up") or {}).get("source_trace") or [])]
    return {
        "extraction_review": bool(case["entry"].get("_extraction_review")),
        "lookup_interrupted": any(
            t.get("outcome") in {"error", "failed"} or
            (t.get("outcome") == "skipped" and t.get("reason") == "source_paused")
            for t in traces
        ),
    }


def compute_metrics(rows: list[dict[str, Any]], *, total_seconds: float) -> dict[str, Any]:
    skipped = [r for r in rows if r.get("replay_status") == "unreplayable"]
    partial = [r for r in rows if r.get("replay_status") == "partial"]
    evaluated = [r for r in rows if r.get("replay_status") not in {"unreplayable", "partial"}]
    runnable = [r for r in rows if r.get("replay_status") != "unreplayable"]
    runnable_negatives = [r for r in runnable if r.get("label") != "positive"]
    positives = [r for r in evaluated if r.get("label") == "positive"]
    negatives = [r for r in evaluated if r.get("label") != "positive"]

    pos_detected = sum(1 for r in positives if r["predicted_risk"] in {"high", "medium"})
    recall_hm = round(pos_detected / len(positives), 4) if positives else None

    ret_rows = [r for r in positives if r["category"] == "retracted_paper"]
    retracted_detected = sum(r["predicted_risk"] == "high" for r in ret_rows)
    recall_retracted = (
        round(retracted_detected / len(ret_rows), 4)
        if ret_rows
        else None
    )

    id_rows = [r for r in positives if r["category"] == "fake_or_hijacked_identifier"]
    fake_id_detected = sum(r["predicted_risk"] == "high" for r in id_rows)
    recall_fake_id = (
        round(fake_id_detected / len(id_rows), 4)
        if id_rows
        else None
    )

    fpr_high = (
        round(sum(1 for r in negatives if r["predicted_risk"] == "high") / len(negatives), 4)
        if negatives
        else None
    )
    fpr_medium = (
        round(sum(1 for r in negatives if r["predicted_risk"] == "medium") / len(negatives), 4)
        if negatives
        else None
    )
    fpr_hm = (
        round(
            sum(1 for r in negatives if r["predicted_risk"] in {"high", "medium"}) / len(negatives),
            4,
        )
        if negatives
        else None
    )
    unknown_rate = (
        round(sum(1 for r in negatives if r["predicted_risk"] == "unknown") / len(negatives), 4)
        if negatives
        else None
    )
    # Backward-compatible alias. This excludes low and unknown risks.
    runnable_high = sum(r["predicted_risk"] == "high" for r in runnable_negatives)
    runnable_high_medium = sum(r["predicted_risk"] in {"high", "medium"} for r in runnable_negatives)
    runnable_high_rate = round(runnable_high / len(runnable_negatives), 4) if runnable_negatives else None
    triage_burden = (
        round(runnable_high_medium / len(runnable_negatives), 4) if runnable_negatives else None
    )

    by_category: dict[str, dict[str, Any]] = {}
    for row in evaluated:
        cat = row["category"]
        bucket = by_category.setdefault(
            cat,
            {
                "total": 0,
                "passed": 0,
                "risk_counts": {lvl: 0 for lvl in RISK_LEVELS},
            },
        )
        bucket["total"] += 1
        if row.get("pass"):
            bucket["passed"] += 1
        lvl = row["predicted_risk"]
        bucket["risk_counts"][lvl] = bucket["risk_counts"].get(lvl, 0) + 1
    for bucket in by_category.values():
        bucket["pass_rate"] = round(bucket["passed"] / bucket["total"], 4) if bucket["total"] else 0.0

    latencies = [float(r["elapsed_ms"]) for r in evaluated if r.get("elapsed_ms") is not None]
    source_counts = Counter(str(r.get("source") or "none") for r in evaluated)
    total_rows = max(1, len(evaluated))
    source_hit_share = {
        src: round(cnt / total_rows, 4) for src, cnt in source_counts.most_common()
    }

    review_count = sum(
        r["predicted_risk"] != "none" or bool(r.get("extraction_review")) or
        bool(r.get("retracted")) or r.get("status") in {"UNVERIFIED", "NOT_FOUND", "ERROR"}
        for r in negatives
    )
    review_burden = round(review_count / len(negatives), 4) if negatives else None
    exit_checks = {
        "recall_high_medium_ge_95": 100 * pos_detected >= 95 * len(positives) if positives else None,
        "recall_retracted_eq_100": retracted_detected == len(ret_rows) if ret_rows else None,
        "recall_fake_or_hijacked_id_ge_95": 100 * fake_id_detected >= 95 * len(id_rows) if id_rows else None,
        "fpr_high_le_2pct": 100 * runnable_high <= 2 * len(runnable_negatives) if runnable_negatives else None,
        "evaluated_cases_present": bool(evaluated),
        "no_partial_replays": not partial,
        "all_cases_replayable": not skipped,
    }

    missing_checks = [name for name, passed in exit_checks.items() if passed is None]
    passed = all(value is not False for value in exit_checks.values())
    return {
        "untested_criteria": missing_checks,
        "applicable_criteria_passed": passed,
        "real_review_count": review_count,
        "real_review_rate": review_burden,
        "review_burden": review_burden,
        "real_interrupted": sum(bool(r.get("lookup_interrupted")) for r in negatives),
        "total_cases": len(rows),
        "evaluated_cases": len(evaluated),
        "runnable_cases": len(runnable),
        "runnable_real_cases": len(runnable_negatives),
        "runnable_real_high": runnable_high,
        "runnable_real_high_medium": runnable_high_medium,
        "runnable_real_high_rate": runnable_high_rate,
        "unreplayable_cases": len(skipped),
        "partial_replay_cases": len(partial),
        "missing_replay_adapters": dict(Counter(
            adapter for row in partial for adapter in row["missing_adapters"]
        )),
        "unreplayable_by_reason": dict(Counter(r["replay_reason"] for r in skipped)),
        "positive_cases": len(positives),
        "real_negative_cases": len(negatives),
        "recall_high_medium": recall_hm,
        "recall_retracted": recall_retracted,
        "recall_fake_or_hijacked_identifier": recall_fake_id,
        "fpr_high": fpr_high,
        "fpr_medium": fpr_medium,
        "fpr_high_medium": fpr_hm,
        "unknown_rate": unknown_rate,
        "triage_burden": triage_burden,
        "real_low": sum(r["predicted_risk"] == "low" for r in runnable_negatives),
        "real_unknown": sum(r["predicted_risk"] == "unknown" for r in runnable_negatives),
        "latency_ms": {
            "median": round(statistics.median(latencies), 2) if latencies else 0.0,
            "p90": _percentile(latencies, 90.0),
            "total_s": round(total_seconds, 2),
        },
        "source_hit_share": source_hit_share,
        "by_category": by_category,
        "exit_criteria": exit_checks,
        "all_exit_criteria_passed": all(exit_checks.values()),
    }


def render_summary_markdown(metrics: dict[str, Any], *, mode: str) -> str:
    def _pct(val: float | None) -> str:
        return "N/A" if val is None else f"{val * 100:.1f}%"

    lines = [
        f"# CiteSieve Benchmark Summary (`{mode}`)",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Total Cases | {metrics['total_cases']} |",
        f"| Evaluated Cases | {metrics['evaluated_cases']} "
        f"({metrics['positive_cases']} adversarial / {metrics['real_negative_cases']} real) |",
        f"| Unreplayable Cases | {metrics['unreplayable_cases']} |",
        f"| Partial Replay Cases | {metrics['partial_replay_cases']} |",
        f"| Recall@(high+medium) | {_pct(metrics['recall_high_medium'])} |",
        f"| Recall@retracted | {_pct(metrics['recall_retracted'])} |",
        f"| Recall@fake_or_hijacked_identifier | {_pct(metrics['recall_fake_or_hijacked_identifier'])} |",
        f"| Runnable real cases | {metrics['runnable_real_cases']} |",
        f"| High priority among runnable real cases | {metrics['runnable_real_high']}/{metrics['runnable_real_cases']} ({_pct(metrics['runnable_real_high_rate'])}) |",
        f"| High or medium among runnable real cases | {metrics['runnable_real_high_medium']}/{metrics['runnable_real_cases']} ({_pct(metrics['triage_burden'])}) |",
        f"| FPR@high (complete replay) | {_pct(metrics['fpr_high'])} |",
        f"| FPR@medium (complete replay) | {_pct(metrics['fpr_medium'])} |",
        f"| FPR@(high+medium) (complete replay) | {_pct(metrics['fpr_high_medium'])} |",
        f"| Unknown rate (complete replay) | {_pct(metrics['unknown_rate'])} |",
        f"| Review burden (evaluated) | {metrics['real_review_count']}/{metrics['real_negative_cases']} ({_pct(metrics['review_burden'])}) |",
        f"| Real cases with a failed or paused lookup (evaluated) | {metrics['real_interrupted']} |",
        f"| Real cases with low risk | {metrics['real_low']} |",
        f"| Real cases with unknown risk | {metrics['real_unknown']} |",
        f"| Latency (median / p90 / total) | {metrics['latency_ms']['median']:.1f}ms / {metrics['latency_ms']['p90']:.1f}ms / {metrics['latency_ms']['total_s']:.2f}s |",
        f"| Applicable checks passed | {'YES' if metrics['applicable_criteria_passed'] else 'NO'} |",
        *([f"| Complete offline release gate | {'PASS' if metrics['release_gate_passed'] else 'NOT PASSED'} |"]
          if "release_gate_passed" in metrics else []),
        f"| Untested criteria | {', '.join(metrics['untested_criteria']) or 'None'} |",
        "",
        "Review counts include unresolved statuses, extraction flags, retractions and every risk level except none. "
        "Each entry counts once. A failed lookup can coexist with a match from another source. "
        "Real papers are assumed negatives. A passing risk threshold does not establish bibliographic accuracy.",
        "",
        "## Per-Category Breakdown",
        "",
        "| Category | Total | high | medium | low | unknown | none | Pass Rate |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for cat, info in sorted(metrics["by_category"].items()):
        rc = info["risk_counts"]
        lines.append(
            f"| `{cat}` | {info['total']} | {rc.get('high', 0)} | {rc.get('medium', 0)} "
            f"| {rc.get('low', 0)} | {rc.get('unknown', 0)} | {rc.get('none', 0)} "
            f"| {info['pass_rate'] * 100:.1f}% |"
        )
    if metrics["partial_replay_cases"]:
        lines.extend([
            "",
            "Partial rows retain provisional triage and list missing adapter evidence. "
            "They count in runnable warning rates and are excluded from recall, false-positive "
            "rates, and evaluated risk counts. Strict mode requires complete replay.",
            "",
            "| Missing Adapter Evidence | Affected Cases |",
            "| --- | ---: |",
        ])
        lines.extend(
            f"| `{adapter}` | {count} |"
            for adapter, count in sorted(metrics["missing_replay_adapters"].items())
        )
    if metrics["unreplayable_cases"]:
        lines.extend([
            "",
            "Unreplayable records are retained in `offline_results.jsonl` and excluded from evaluation metrics.",
            "",
            "| Unreplayable Reason | Cases |",
            "| --- | ---: |",
        ])
        lines.extend(
            f"| `{reason}` | {count} |"
            for reason, count in sorted(metrics["unreplayable_by_reason"].items())
        )
    lines.append("")
    return "\n".join(lines)


def run_offline_mode(
    dataset_path: Path,
    *,
    real_snapshot_path: Path | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    cases = load_jsonl(dataset_path)
    controls = len(cases)
    if real_snapshot_path is not None:
        for item in load_jsonl(real_snapshot_path):
            snap_case = dict(item)
            snap_case.setdefault("label", "negative")
            snap_case.setdefault("category", f"real:{snap_case.get('discipline', 'general')}")
            cases.append(snap_case)

    t0 = time.monotonic()
    rows = [_run_offline_single(case) for case in cases]
    total_s = time.monotonic() - t0
    metrics = compute_metrics(rows, total_seconds=total_s)
    ids = {case.get("id") for case in cases}
    metrics["release_gate_passed"] = (
        dataset_path.resolve() == DEFAULT_ADVERSARIAL_PATH.resolve()
        and controls == 100
        and all(case.get("label") == "positive" for case in cases[:controls])
        and len(cases) > controls
        and all(case.get("label") == "negative" for case in cases[controls:])
        and len(ids) == len(cases) and all(ids)
        and metrics["all_exit_criteria_passed"]
    )
    summary_md = render_summary_markdown(metrics, mode="offline")

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        write_jsonl(out_dir / "offline_results.jsonl", rows)
        (out_dir / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (out_dir / "summary.md").write_text(summary_md, encoding="utf-8")

    return {"metrics": metrics, "rows": rows, "summary_md": summary_md}


def _run_live_entries(
    cases: list[dict[str, Any]],
    *,
    workers: int,
    follow_up: bool,
    cache_dir: Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """Run live verify_entries + concurrent follow-up over case dicts; return (rows, raw_results, total_s)."""
    t0 = time.monotonic()
    rt = sources.Runtime(cache_dir=cache_dir)
    entries = []
    for idx, case in enumerate(cases):
        e = dict(case["entry"])
        e["ID"] = f"bench-{idx:04d}-{e.get('ID', 'ref')}"
        entries.append(e)

    per_entry_ms: dict[str, float] = {}
    with sources.use_runtime(rt):
        entry_t0 = time.monotonic()
        results = verify_entries(entries, max_workers=max(1, workers), lang="en")
        avg_ms = ((time.monotonic() - entry_t0) * 1000.0) / max(1, len(entries))
        for r in results:
            trace_ms = sum(float(tr.get("elapsed_ms") or 0) for tr in (r.get("source_trace") or []))
            per_entry_ms[r["key"]] = round(trace_ms if trace_ms > 0 else avg_ms, 2)

        if follow_up:
            by_key = {e["ID"]: e for e in entries}
            targets = [i for i, r in enumerate(results) if needs_follow_up(r)]
            if targets:
                fu_workers = max(1, min(workers, len(targets)))

                def _fu(slot: int) -> tuple[int, dict[str, Any], float]:
                    ft0 = time.monotonic()
                    res = results[slot]
                    try:
                        updated = review_reference(by_key[res["key"]], res, lang="en")
                    except Exception as exc:
                        updated = unverified_follow_up(res, exc, lang="en")
                    return slot, updated, (time.monotonic() - ft0) * 1000.0

                with ThreadPoolExecutor(max_workers=fu_workers) as pool:
                    futs = [sources.submit_in_context(pool, _fu, slot) for slot in targets]
                    for fut in as_completed(futs):
                        slot, updated, fu_ms = fut.result()
                        results[slot] = updated
                        per_entry_ms[updated["key"]] = round(
                            per_entry_ms.get(updated["key"], 0.0) + fu_ms, 2
                        )

    total_s = time.monotonic() - t0
    rows: list[dict[str, Any]] = []
    for case, res in zip(cases, results, strict=True):
        predicted_risk = str((res.get("hallucination_risk") or {}).get("level") or "unknown")
        label = str(case.get("label") or "negative")
        expected_min = str(case.get("expected_min_risk") or ("medium" if label == "positive" else "none"))
        passed = (
            _meets_min_risk(predicted_risk, expected_min)
            if label == "positive"
            else predicted_risk not in {"high", "medium"}
        )
        rows.append(
            {
                "id": case.get("id") or res["key"],
                "category": str(case.get("category") or f"real:{case.get('discipline', 'general')}"),
                "discipline": str(case.get("discipline") or "unknown"),
                "paper": str(case.get("paper") or ""),
                "source_kind": str(case.get("source_kind") or ""),
                "label": label,
                "expected_min_risk": expected_min,
                **_review_flags(case, res),
                "status": res.get("status"),
                "predicted_risk": predicted_risk,
                "source": res.get("source"),
                "retracted": bool(res.get("retracted", False)),
                "pass": passed,
                "elapsed_ms": per_entry_ms.get(res["key"], 0.0),
                "reasons": (res.get("hallucination_risk") or {}).get("reasons", []),
            }
        )
    return rows, results, total_s


def run_collect_mode(
    papers_spec_path: Path,
    *,
    out_dir: Path,
    per_paper: int = 25,
    workers: int = 4,
    seed: int = 42,
    follow_up: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch public arXiv papers, sample without OK pre-filtering, run live audit, and snapshot."""
    spec = json.loads(papers_spec_path.read_text(encoding="utf-8"))
    if not isinstance(spec, list):
        raise ValueError("papers_spec must be a JSON list of {arxiv_id, discipline} objects")

    rng = random.Random(seed)
    cache_dir = (Path.home() / ".cache" / "citesieve" / "metadata") if use_cache else None
    sampled_cases: list[dict[str, Any]] = []
    papers = []

    with sources.use_runtime(sources.Runtime(cache_dir=cache_dir)):
        for item in spec:
            arxiv_id = str(item["arxiv_id"]).strip()
            discipline = str(item.get("discipline") or "general").strip()
            fetched = fetch_arxiv_paper(arxiv_id)
            raw_entries = list(fetched.get("entries") or [])
            if per_paper > 0 and len(raw_entries) > per_paper:
                chosen = rng.sample(raw_entries, per_paper)
            else:
                chosen = raw_entries
            papers.append({
                "arxiv_id": arxiv_id, "discipline": discipline, "source_kind": fetched.get("source_kind", ""),
                "extracted": len(raw_entries), "sampled": len(chosen),
            })
            for idx, entry in enumerate(chosen, 1):
                sampled_cases.append(
                    {
                        "id": f"{arxiv_id}:{entry.get('ID', f'e{idx:03d}')}",
                        "paper": arxiv_id,
                        "discipline": discipline,
                        "category": f"real:{discipline}",
                        "source_kind": fetched.get("source_kind", ""),
                        "label": "negative",
                        "entry": {
                            k: v for k, v in entry.items()
                            if not k.startswith("_") or k in {
                                "_extraction_review", "_authors_truncated", "_unparsed_reference",
                            }
                        },
                    }
                )

    rows, raw_results, total_s = _run_live_entries(
        sampled_cases, workers=workers, follow_up=follow_up, cache_dir=cache_dir
    )
    metrics = compute_metrics(rows, total_seconds=total_s)
    metrics["papers_requested"] = len(papers)
    metrics["papers_without_entries"] = sum(p["extracted"] == 0 for p in papers)
    summary_md = render_summary_markdown(metrics, mode="collect")
    summary_md += (
        f"\nPapers with no extracted references: {metrics['papers_without_entries']}/{len(papers)}. "
        "See paper_manifest.jsonl for extraction and sampling counts.\n"
    )

    snapshots: list[dict[str, Any]] = []
    for case, res in zip(sampled_cases, raw_results, strict=True):
        raw_trace = res.get("source_trace") or []
        compact_trace = [
            {
                "source": str(tr.get("source") or ""),
                "outcome": str(tr.get("outcome") or ""),
                "reason": str(tr.get("reason") or ""),
            }
            for tr in raw_trace
            if isinstance(tr, dict) and tr.get("source")
        ]
        api_errors = {
            tr["source"]: tr["reason"] or "upstream_error"
            for tr in compact_trace
            if tr["outcome"] in {"failed", "error"}
            or (tr["outcome"] == "skipped" and tr["reason"] == "source_paused")
        }
        snap: dict[str, Any] = {
            "id": case["id"],
            "paper": case["paper"],
            "discipline": case["discipline"],
            "category": case["category"],
            "source_kind": case["source_kind"],
            "label": "negative",
            "entry": case["entry"],
            "source": res.get("source"),
            "api_data": res.get("api_data"),
            "source_trace": compact_trace,
            "api_errors": api_errors,
            "status": res.get("status"),
            "predicted_risk": (res.get("hallucination_risk") or {}).get("level"),
        }
        arxiv_comp = res.get("arxiv_comparison")
        if isinstance(arxiv_comp, dict) and isinstance(arxiv_comp.get("api_data"), dict):
            snap["arxiv_api_data"] = arxiv_comp["api_data"]
        snapshots.append(snap)

    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "paper_manifest.jsonl", papers)
    write_jsonl(out_dir / "real_results.jsonl", rows)
    write_jsonl(out_dir / "real_snapshot.jsonl", snapshots)
    (out_dir / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(summary_md, encoding="utf-8")
    return {"metrics": metrics, "rows": rows, "snapshots": snapshots, "summary_md": summary_md}


def run_live_mode(
    dataset_path: Path,
    *,
    out_dir: Path,
    workers: int = 4,
    follow_up: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    cases = load_jsonl(dataset_path)
    cache_dir = (Path.home() / ".cache" / "citesieve" / "metadata") if use_cache else None
    rows, _raw, total_s = _run_live_entries(
        cases, workers=workers, follow_up=follow_up, cache_dir=cache_dir
    )
    metrics = compute_metrics(rows, total_seconds=total_s)
    summary_md = render_summary_markdown(metrics, mode="live")

    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "live_results.jsonl", rows)
    (out_dir / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(summary_md, encoding="utf-8")
    return {"metrics": metrics, "rows": rows, "summary_md": summary_md}


def _print_rich_summary(metrics: dict[str, Any], mode: str) -> None:
    console = Console()
    table = Table(title=f"CiteSieve Benchmark ({mode})", show_header=True)
    table.add_column("Category", style="bold")
    table.add_column("Total", justify="right")
    table.add_column("high", justify="right")
    table.add_column("medium", justify="right")
    table.add_column("low", justify="right")
    table.add_column("unknown", justify="right")
    table.add_column("none", justify="right")
    table.add_column("Pass%", justify="right")
    for cat, info in sorted(metrics["by_category"].items()):
        rc = info["risk_counts"]
        table.add_row(
            cat,
            str(info["total"]),
            str(rc.get("high", 0)),
            str(rc.get("medium", 0)),
            str(rc.get("low", 0)),
            str(rc.get("unknown", 0)),
            str(rc.get("none", 0)),
            f"{info['pass_rate'] * 100:.1f}%",
        )
    console.print(table)
    console.print(
        f"Evaluated={metrics['evaluated_cases']} / {metrics['total_cases']} | "
        f"Unreplayable={metrics['unreplayable_cases']} | Partial={metrics['partial_replay_cases']} | "
        f"Recall@(high+medium)={metrics['recall_high_medium']} | "
        f"Recall@retracted={metrics['recall_retracted']} | "
        f"Recall@fake_id={metrics['recall_fake_or_hijacked_identifier']} | "
        f"FPR@high(complete)={metrics['fpr_high']} | "
        f"FPR@medium={metrics['fpr_medium']} | "
        f"Unknown={metrics['unknown_rate']} | "
        f"ReviewBurden={metrics['review_burden']} | "
        f"Runnable high={metrics['runnable_real_high']}/{metrics['runnable_real_cases']} | "
        f"Latency p50={metrics['latency_ms']['median']}ms p90={metrics['latency_ms']['p90']}ms "
        f"total={metrics['latency_ms']['total_s']}s | "
        f"ApplicableChecks={'PASS' if metrics['applicable_criteria_passed'] else 'FAIL'} | "
        f"Untested={','.join(metrics['untested_criteria']) or 'none'}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CiteSieve Cross-Discipline Benchmark Runner")
    parser.add_argument("--mode", choices=["offline", "collect", "live"], default="offline")
    parser.add_argument("--dataset", default=str(DEFAULT_ADVERSARIAL_PATH), help="JSONL dataset path")
    parser.add_argument("--real-snapshot", default="", help="Optional real_snapshot.jsonl for offline replay")
    parser.add_argument("--papers-spec", default="", help="JSON papers list for --mode collect")
    parser.add_argument("--out-dir", default="", help="Output directory for JSONL, metrics.json, summary.md")
    parser.add_argument("--per-paper", type=int, default=25, help="Deterministic sample cap per paper")
    parser.add_argument("--workers", type=int, default=4, help="Concurrent workers for collect/live modes")
    parser.add_argument("--seed", type=int, default=42, help="Sampling PRNG seed")
    parser.add_argument("--no-followup", action="store_true", help="Skip Pass 2 follow-up")
    parser.add_argument("--no-cache", action="store_true", help="Disable metadata disk cache")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require nonempty evaluation and all applicable checks to pass",
    )
    parser.add_argument(
        "--release", action="store_true",
        help="Require complete offline coverage of the fixed adversarial suite and a real snapshot",
    )
    args = parser.parse_args(argv)
    if args.release and (args.mode != "offline" or not args.real_snapshot or
                         Path(args.dataset).resolve() != DEFAULT_ADVERSARIAL_PATH.resolve()):
        parser.error("--release requires offline mode, the default adversarial dataset and --real-snapshot")

    out_dir = Path(args.out_dir) if args.out_dir else None

    if args.mode == "offline":
        snap = Path(args.real_snapshot) if args.real_snapshot else None
        res = run_offline_mode(Path(args.dataset), real_snapshot_path=snap, out_dir=out_dir)
    elif args.mode == "collect":
        if not args.papers_spec or not out_dir:
            parser.error("--mode collect requires --papers-spec and --out-dir")
        res = run_collect_mode(
            Path(args.papers_spec),
            out_dir=out_dir,
            per_paper=args.per_paper,
            workers=args.workers,
            seed=args.seed,
            follow_up=not args.no_followup,
            use_cache=not args.no_cache,
        )
    else:
        if not out_dir:
            parser.error("--mode live requires --out-dir")
        res = run_live_mode(
            Path(args.dataset),
            out_dir=out_dir,
            workers=args.workers,
            follow_up=not args.no_followup,
            use_cache=not args.no_cache,
        )

    _print_rich_summary(res["metrics"], args.mode)
    if args.release:
        passed = res["metrics"]["release_gate_passed"]
        print("Complete offline release gate:", "PASS" if passed else "FAIL")
        if not passed:
            return 1
    if args.strict and not res["metrics"]["applicable_criteria_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
