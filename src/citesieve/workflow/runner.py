"""Shared orchestration primitives for remote intake and parallel Pass-2 follow-up."""

from __future__ import annotations

from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from citesieve import sources
from citesieve.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec
from citesieve.project.remote_sources import (
    fetch_openreview_paper,
    fetch_pdf_url_paper,
    is_pdf_url,
    parse_openreview_spec,
)
from citesieve.workflow.followup import needs_follow_up, review_reference, unverified_follow_up


def _invoke_remote_fetcher(
    fetcher: Callable[..., dict[str, Any]],
    spec: str,
    *,
    grobid_url: str,
) -> dict[str, Any]:
    if grobid_url:
        return fetcher(spec, grobid_url=grobid_url)
    try:
        return fetcher(spec, grobid_url="")
    except TypeError:
        return fetcher(spec)


def resolve_remote_intake(
    target: str,
    *,
    grobid_url: str | None = None,
    allow_private_provider: bool = False,
    arxiv_fetcher: Callable[..., dict[str, Any]] | None = None,
    openreview_fetcher: Callable[..., dict[str, Any]] | None = None,
    pdf_url_fetcher: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Resolve an arXiv ID/URL, OpenReview ID/URL, or remote PDF URL into normalized intake data.

    Returns ``None`` when ``target`` points to an existing local path or does not match a
    supported remote paper specification.
    """
    _ = allow_private_provider  # Reserved for remote provider policy consistency.
    spec = str(target or "").strip()
    if not spec or Path(spec).exists():
        return None

    resolved_grobid = str(grobid_url or "").strip()
    remote_kind = ""
    default_source_kind = ""
    fetched: dict[str, Any] | None = None

    if parse_arxiv_spec(spec) is not None:
        remote_kind = "arxiv"
        default_source_kind = "arxiv_pdf"
        fetched = _invoke_remote_fetcher(
            arxiv_fetcher or fetch_arxiv_paper,
            spec,
            grobid_url=resolved_grobid,
        )
    elif parse_openreview_spec(spec) is not None:
        remote_kind = "openreview"
        default_source_kind = "openreview_pdf"
        fetched = _invoke_remote_fetcher(
            openreview_fetcher or fetch_openreview_paper,
            spec,
            grobid_url=resolved_grobid,
        )
    elif is_pdf_url(spec):
        remote_kind = "pdf_url"
        default_source_kind = "remote_pdf"
        fetched = _invoke_remote_fetcher(
            pdf_url_fetcher or fetch_pdf_url_paper,
            spec,
            grobid_url=resolved_grobid,
        )
    else:
        return None

    source_kind = str(fetched.get("source_kind") or default_source_kind)
    return {
        **fetched,
        "filename": fetched["filename"],
        "format": fetched.get("format") or source_kind,
        "source_kind": source_kind,
        "entries": fetched["entries"],
        "diagnostics": fetched["diagnostics"],
        "raw_bib": fetched.get("raw_bib") or "",
        "citation_contexts": dict(fetched.get("citation_contexts") or {}),
        "remote_kind": remote_kind,
    }


def followup_target_indices(
    results: list[dict[str, Any]],
    *,
    force_keys: Collection[str] | None = None,
    needs_followup_fn: Callable[[dict[str, Any]], bool] | None = None,
) -> list[int]:
    """Return slot indices in ``results`` eligible for Pass-2 follow-up verification."""
    if force_keys is not None:
        forced = {str(k) for k in force_keys}
        return [
            idx
            for idx, res in enumerate(results)
            if not res.get("manual_only") and str(res.get("key") or "") in forced
        ]
    predicate = needs_followup_fn or needs_follow_up
    return [idx for idx, res in enumerate(results) if predicate(res)]


def run_parallel_followup(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    max_workers: int = 4,
    should_cancel: Callable[[], bool] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    force_keys: Collection[str] | None = None,
    lang: str = "zh",
    evidence_prefix: str | None = None,
    review_fn: Callable[..., dict[str, Any]] | None = None,
    needs_followup_fn: Callable[[dict[str, Any]], bool] | None = None,
    unverified_fn: Callable[..., dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Run Pass-2 follow-up concurrently across unresolved (or forced) result slots in place."""
    is_cancelled = should_cancel or (lambda: False)
    if not results or is_cancelled():
        return results

    targets = followup_target_indices(
        results,
        force_keys=force_keys,
        needs_followup_fn=needs_followup_fn,
    )
    if not targets:
        return results

    review_callable = review_fn or review_reference
    unverified_callable = unverified_fn or unverified_follow_up
    by_key = {str(e.get("ID") or ""): e for e in entries}
    total = len(targets)
    workers = max(1, min(int(max_workers or 1), total))

    def _run_slot(slot: int, res_snap: dict[str, Any]) -> tuple[int, dict[str, Any], bool]:
        if is_cancelled():
            return slot, res_snap, False
        key = str(res_snap.get("key") or "")
        entry = by_key.get(key, res_snap.get("original_fields") or {})
        kwargs: dict[str, Any] = {"lang": lang}
        if should_cancel is not None:
            kwargs["cancelled"] = is_cancelled
        if evidence_prefix is not None:
            kwargs["evidence_prefix"] = evidence_prefix
        try:
            updated = review_callable(entry, res_snap, **kwargs)
        except Exception as exc:
            updated = unverified_callable(res_snap, exc, lang=lang)
        return slot, updated, True

    done = 0
    if workers == 1:
        for slot in targets:
            if is_cancelled():
                break
            idx, updated, executed = _run_slot(slot, results[slot])
            if executed:
                results[idx] = updated
                done += 1
                if on_progress is not None:
                    on_progress(done, total)
        return results

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            sources.submit_in_context(pool, _run_slot, slot, results[slot])
            for slot in targets
        ]
        for fut in as_completed(futures):
            if fut.cancelled():
                continue
            idx, updated, executed = fut.result()
            if executed:
                results[idx] = updated
                done += 1
                if on_progress is not None:
                    on_progress(done, total)
            if is_cancelled():
                for pending in futures:
                    pending.cancel()
    return results


__all__ = [
    "followup_target_indices",
    "resolve_remote_intake",
    "run_parallel_followup",
]
