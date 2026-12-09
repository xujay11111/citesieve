#!/usr/bin/env python3
"""CiteGuard Cross-Discipline Benchmark Runner (offline, collect, and live modes).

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
from pathlib import Path
from typing import Any
from unittest.mock import patch

from rich.console import Console
from rich.table import Table

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REPO_SRC = _REPO_ROOT / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from citeguard import sources  # noqa: E402
from citeguard.models import RISK_LEVELS, RISK_ORDER  # noqa: E402
from citeguard.project.arxiv_source import fetch_arxiv_paper  # noqa: E402
from citeguard.workflow.followup import (  # noqa: E402
    needs_follow_up,
    review_reference,
    unverified_follow_up,
)
from citeguard.workflow.pipeline import verify_entries, verify_reference  # noqa: E402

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
    "openalex_title": "openalex_title",
    "arxiv_title": "arxiv_title",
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


def _mock_sources_from_snapshot(case: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Build (mock_values, mock_errors) from `mock_sources` or a collected `real_snapshot` row.

    Any source recorded with `outcome` in {"failed", "error"} (or skipped due to pause) in
    `source_trace` or listed in `api_errors` is replayed as raising `sources.ApiRequestError`
    so offline replay faithfully mirrors live `UNVERIFIED` / circuit-breaker behavior.
    """
    errors: dict[str, str] = {}
    raw_errors = case.get("api_errors")
    if isinstance(raw_errors, dict):
        for src_name, reason in raw_errors.items():
            adapter_key = _TRACE_SOURCE_TO_ADAPTER.get(str(src_name), str(src_name))
            errors[adapter_key] = str(reason or "upstream_error")

    raw_trace = case.get("source_trace")
    if isinstance(raw_trace, list):
        for tr in raw_trace:
            if not isinstance(tr, dict):
                continue
            src_name = str(tr.get("source") or "")
            outcome = str(tr.get("outcome") or "").lower()
            reason = str(tr.get("reason") or "")
            if outcome in {"failed", "error"} or (outcome == "skipped" and reason == "source_paused"):
                adapter_key = _TRACE_SOURCE_TO_ADAPTER.get(src_name)
                if adapter_key and adapter_key not in errors:
                    errors[adapter_key] = reason or "upstream_error"

    if isinstance(case.get("mock_sources"), dict):
        return dict(case["mock_sources"]), errors

    # Support replay of real_snapshot.jsonl produced by --mode collect
    values: dict[str, Any] = {}
    api_data = case.get("api_data")
    src = str(case.get("source") or "")
    if isinstance(api_data, dict):
        rec = {**api_data, "source": api_data.get("source") or src or "crossref"}
        if src == "crossref":
            values["crossref_doi"] = rec
            values["crossref_title"] = [rec]
        elif src == "datacite":
            values["datacite_doi"] = rec
            values["datacite_title"] = [rec]
        elif src.startswith("arxiv"):
            values["arxiv"] = rec
            values["arxiv_title"] = [rec]
        elif src == "openalex":
            values["openalex_title"] = [rec]
        elif src == "openreview":
            values["openreview_title"] = [rec]
        elif src == "dblp":
            values["dblp_title"] = [rec]
        elif src == "acl_anthology":
            values["acl_title"] = [rec]
        elif src == "semantic_scholar":
            values["semantic_scholar_title"] = [rec]
        elif src == "europe_pmc":
            values["europe_pmc_title"] = [rec]
        elif src == "openlibrary":
            values["openlibrary_title"] = [rec]
        elif src in {"github", "github_citation"}:
            values["github"] = [rec]
        elif src in {"webpage", "page_metadata"}:
            values["webpage"] = rec
        else:
            values["crossref_title"] = [rec]

    arxiv_data = case.get("arxiv_api_data")
    if isinstance(arxiv_data, dict):
        values.setdefault("arxiv", dict(arxiv_data))

    # Do not raise an error on an adapter that has an explicit found record
    for key in list(errors):
        if key in values:
            errors.pop(key, None)

    return values, errors


def _adapter_patch_kwargs(
    adapter_key: str,
    mocks: dict[str, Any],
    errors: dict[str, str],
    default: Any,
) -> dict[str, Any]:
    if adapter_key in errors:
        return {"side_effect": sources.ApiRequestError(errors[adapter_key])}
    return {"return_value": mocks.get(adapter_key, default)}


def _run_offline_single(case: dict[str, Any]) -> dict[str, Any]:
    mocks, errors = _mock_sources_from_snapshot(case)
    t0 = time.monotonic()
    with (
        patch.object(
            sources, "fetch_crossref_doi", **_adapter_patch_kwargs("crossref_doi", mocks, errors, None)
        ),
        patch.object(
            sources, "fetch_datacite_doi", **_adapter_patch_kwargs("datacite_doi", mocks, errors, None)
        ),
        patch.object(
            sources, "fetch_arxiv_metadata", **_adapter_patch_kwargs("arxiv", mocks, errors, None)
        ),
        patch.object(sources, "arxiv_history_metadata", return_value=[]),
        patch.object(
            sources,
            "search_crossref_title",
            **_adapter_patch_kwargs("crossref_title", mocks, errors, []),
        ),
        patch.object(
            sources,
            "search_openalex_title",
            **_adapter_patch_kwargs("openalex_title", mocks, errors, []),
        ),
        patch.object(
            sources,
            "search_arxiv_candidates",
            **_adapter_patch_kwargs("arxiv_title", mocks, errors, []),
        ),
        patch.object(
            sources,
            "search_openreview",
            **_adapter_patch_kwargs("openreview_title", mocks, errors, []),
        ),
        patch.object(
            sources,
            "search_datacite_title",
            **_adapter_patch_kwargs("datacite_title", mocks, errors, []),
        ),
        patch.object(
            sources,
            "search_acl_anthology",
            **_adapter_patch_kwargs("acl_title", mocks, errors, []),
        ),
        patch.object(
            sources, "search_dblp", **_adapter_patch_kwargs("dblp_title", mocks, errors, [])
        ),
        patch.object(
            sources,
            "search_semantic_scholar",
            **_adapter_patch_kwargs("semantic_scholar_title", mocks, errors, []),
        ),
        patch.object(
            sources, "repository_records", **_adapter_patch_kwargs("github", mocks, errors, [])
        ),
        patch.object(
            sources, "webpage_metadata", **_adapter_patch_kwargs("webpage", mocks, errors, None)
        ),
        patch.object(
            sources,
            "search_europe_pmc",
            create=True,
            **_adapter_patch_kwargs("europe_pmc_title", mocks, errors, []),
        ),
        patch.object(
            sources,
            "search_openlibrary_books",
            create=True,
            **_adapter_patch_kwargs("openlibrary_title", mocks, errors, []),
        ),
    ):
        with sources.use_runtime(sources.Runtime(cache_dir=None)):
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
        "status": res.get("status"),
        "predicted_risk": predicted_risk,
        "source": res.get("source"),
        "retracted": bool(res.get("retracted", False)),
        "pass": passed,
        "elapsed_ms": elapsed_ms,
        "reasons": (res.get("hallucination_risk") or {}).get("reasons", []),
    }


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[k], 2)


def compute_metrics(rows: list[dict[str, Any]], *, total_seconds: float) -> dict[str, Any]:
    positives = [r for r in rows if r.get("label") == "positive"]
    negatives = [r for r in rows if r.get("label") != "positive"]

    pos_detected = sum(1 for r in positives if r["predicted_risk"] in {"high", "medium"})
    recall_hm = round(pos_detected / len(positives), 4) if positives else None

    ret_rows = [r for r in positives if r["category"] == "retracted_paper"]
    recall_retracted = (
        round(sum(1 for r in ret_rows if r["predicted_risk"] == "high") / len(ret_rows), 4)
        if ret_rows
        else None
    )

    id_rows = [r for r in positives if r["category"] == "fake_or_hijacked_identifier"]
    recall_fake_id = (
        round(sum(1 for r in id_rows if r["predicted_risk"] == "high") / len(id_rows), 4)
        if id_rows
        else None
    )

    fpr_high = (
        round(sum(1 for r in negatives if r["predicted_risk"] == "high") / len(negatives), 4)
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
    triage_burden = fpr_hm

    by_category: dict[str, dict[str, Any]] = {}
    for row in rows:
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

    latencies = [float(r["elapsed_ms"]) for r in rows if r.get("elapsed_ms") is not None]
    source_counts = Counter(str(r.get("source") or "none") for r in rows)
    total_rows = max(1, len(rows))
    source_hit_share = {
        src: round(cnt / total_rows, 4) for src, cnt in source_counts.most_common()
    }

    exit_checks = {
        "recall_high_medium_ge_95": (recall_hm is None or recall_hm >= 0.95),
        "recall_retracted_eq_100": (recall_retracted is None or recall_retracted == 1.0),
        "recall_fake_or_hijacked_id_ge_95": (recall_fake_id is None or recall_fake_id >= 0.95),
        "fpr_high_le_2pct": (fpr_high is None or fpr_high <= 0.02),
    }

    return {
        "total_cases": len(rows),
        "positive_cases": len(positives),
        "real_negative_cases": len(negatives),
        "recall_high_medium": recall_hm,
        "recall_retracted": recall_retracted,
        "recall_fake_or_hijacked_identifier": recall_fake_id,
        "fpr_high": fpr_high,
        "fpr_high_medium": fpr_hm,
        "triage_burden": triage_burden,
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
        f"# CiteGuard Benchmark Summary (`{mode}`)",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Total Cases | {metrics['total_cases']} ({metrics['positive_cases']} adversarial / {metrics['real_negative_cases']} real) |",
        f"| Recall@(high+medium) | {_pct(metrics['recall_high_medium'])} |",
        f"| Recall@retracted | {_pct(metrics['recall_retracted'])} |",
        f"| Recall@fake_or_hijacked_identifier | {_pct(metrics['recall_fake_or_hijacked_identifier'])} |",
        f"| FPR@high | {_pct(metrics['fpr_high'])} |",
        f"| FPR@(high+medium) | {_pct(metrics['fpr_high_medium'])} |",
        f"| Triage Burden | {_pct(metrics['triage_burden'])} |",
        f"| Latency (median / p90 / total) | {metrics['latency_ms']['median']:.1f}ms / {metrics['latency_ms']['p90']:.1f}ms / {metrics['latency_ms']['total_s']:.2f}s |",
        f"| Exit Criteria Passed | {'YES' if metrics['all_exit_criteria_passed'] else 'NO'} |",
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
    lines.append("")
    return "\n".join(lines)


def run_offline_mode(
    dataset_path: Path,
    *,
    real_snapshot_path: Path | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    cases = load_jsonl(dataset_path)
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
    cache_dir = (Path.home() / ".cache" / "citeguard" / "metadata") if use_cache else None
    sampled_cases: list[dict[str, Any]] = []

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
            for idx, entry in enumerate(chosen, 1):
                sampled_cases.append(
                    {
                        "id": f"{arxiv_id}:{entry.get('ID', f'e{idx:03d}')}",
                        "paper": arxiv_id,
                        "discipline": discipline,
                        "category": f"real:{discipline}",
                        "source_kind": fetched.get("source_kind", ""),
                        "label": "negative",
                        "entry": {k: v for k, v in entry.items() if not k.startswith("_") or k == "_extraction_review"},
                    }
                )

    rows, raw_results, total_s = _run_live_entries(
        sampled_cases, workers=workers, follow_up=follow_up, cache_dir=cache_dir
    )
    metrics = compute_metrics(rows, total_seconds=total_s)
    summary_md = render_summary_markdown(metrics, mode="collect")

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
    cache_dir = (Path.home() / ".cache" / "citeguard" / "metadata") if use_cache else None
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
    table = Table(title=f"CiteGuard Benchmark ({mode})", show_header=True)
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
        f"Recall@(high+medium)={metrics['recall_high_medium']} | "
        f"Recall@retracted={metrics['recall_retracted']} | "
        f"Recall@fake_id={metrics['recall_fake_or_hijacked_identifier']} | "
        f"FPR@high={metrics['fpr_high']} | "
        f"Latency p50={metrics['latency_ms']['median']}ms p90={metrics['latency_ms']['p90']}ms "
        f"total={metrics['latency_ms']['total_s']}s | "
        f"ExitCriteria={'PASS' if metrics['all_exit_criteria_passed'] else 'FAIL'}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CiteGuard Cross-Discipline Benchmark Runner")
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
        help="Return exit code 1 when any benchmark exit criterion fails",
    )
    args = parser.parse_args(argv)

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
    if args.strict and not res["metrics"]["all_exit_criteria_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
