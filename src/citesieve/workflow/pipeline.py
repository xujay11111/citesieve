"""Tiered concurrent citation verification pipeline."""

from __future__ import annotations

import contextvars
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from rapidfuzz import fuzz

from citesieve import core, sources
from citesieve.core.corroboration import corroborating_conference_records
from citesieve.core.locator import locator_query
from citesieve.core.submitted_links import attach_submitted_links
from citesieve.i18n import t
from citesieve.workflow.locator import attach_locator, candidate_records

SUPPLEMENTARY_SOURCES: frozenset[str] = frozenset(
    {
        "openreview_title",
        "acl_anthology_title",
        "dblp_title",
        "semantic_scholar_title",
    }
)

_ARXIV_NEW_RE = re.compile(r"(?<!\d)(\d{4}\.\d{4,5}(?:v\d+)?)(?!\d)")
_ARXIV_OLD_RE = re.compile(
    r"\b([a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)\b"
)

_NON_PAPER_ENTRYTYPES: frozenset[str] = frozenset(
    {"software", "online", "webpage", "manual"}
)
_NON_PAPER_EXACT_HOSTS: frozenset[str] = frozenset(
    {
        "github.com",
        "www.github.com",
        "gitlab.com",
        "www.gitlab.com",
        "bitbucket.org",
        "huggingface.co",
        "www.huggingface.co",
        "hf.co",
        "openai.com",
        "www.openai.com",
        "anthropic.com",
        "www.anthropic.com",
        "deepmind.google",
        "ai.google.dev",
        "modelcontextprotocol.io",
        "www.modelcontextprotocol.io",
        "artificialanalysis.ai",
        "www.artificialanalysis.ai",
        "pypi.org",
        "npmjs.com",
        "www.npmjs.com",
        "crates.io",
        "kaggle.com",
        "www.kaggle.com",
        "pytorch.org",
        "tensorflow.org",
    }
)
_NON_PAPER_HOST_SUFFIXES: tuple[str, ...] = (
    ".github.io",
    ".gitlab.io",
    ".readthedocs.io",
    ".readthedocs.org",
    ".gitbook.io",
)
_NON_PAPER_HOST_PREFIXES: tuple[str, ...] = (
    "docs.",
    "doc.",
    "developer.",
    "developers.",
    "platform.",
    "blog.",
    "wiki.",
)
_NON_PAPER_PATH_RE = re.compile(
    r"/(?:blog|blogs|docs|doc|documentation|help|news|models|datasets|spaces|releases|wiki)(?:[/?#]|$)",
    re.I,
)


def is_non_paper_url_entry(entry: dict[str, Any]) -> bool:
    """Return True if entry is a non-paper software/model/doc/blog URL resource (no DOI/arXiv/venue)."""
    url = str(entry.get("url") or "").strip()
    if not url:
        return False
    if str(entry.get("doi") or "").strip() or entry_arxiv_id(entry):
        return False
    if str(entry.get("journal") or "").strip() or str(entry.get("booktitle") or "").strip():
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return False

    entry_type = str(entry.get("ENTRYTYPE") or "").strip().lower()
    if entry_type in _NON_PAPER_ENTRYTYPES:
        return True
    if core.github_repository(url):
        return True
    host = parsed.hostname.lower()
    if host in _NON_PAPER_EXACT_HOSTS:
        return True
    if host.endswith(_NON_PAPER_HOST_SUFFIXES) or host.startswith(_NON_PAPER_HOST_PREFIXES):
        return True
    if _NON_PAPER_PATH_RE.search(parsed.path or ""):
        return True
    return False


def _search_with_rows(
    fn: Callable[..., list[dict[str, Any]]],
    title: str,
    *,
    rows: int = 10,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Query with rows=10 so Pass-2 follow-up reuses Pass-1 cache, slicing top-5 for Pass 1."""
    try:
        results = fn(title, rows=rows)
    except TypeError:
        results = fn(title)
    return list(results or [])[:limit]


def _clean_pmid(entry: dict[str, Any]) -> str:
    raw = str(entry.get("pmid") or "").strip()
    if not raw:
        return ""
    m = re.search(r"\b(\d{4,10})\b", raw)
    return m.group(1) if m else ""


def _submit_with_runtime(
    executor: ThreadPoolExecutor,
    fn: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Future[Any]:
    """Submit fn to executor while propagating the active contextvars Runtime."""
    ctx = contextvars.copy_context()
    return executor.submit(ctx.run, sources.run_in_context, fn, *args, **kwargs)


def _extract_arxiv_from_str(text: str) -> str:
    if not text:
        return ""
    try:
        found = core.extract_arxiv_id(text)
        if found:
            return str(found)
    except TypeError:
        pass
    m = _ARXIV_NEW_RE.search(text)
    if m:
        return m.group(1)
    m_old = _ARXIV_OLD_RE.search(text)
    if m_old:
        return m_old.group(1)
    return ""


def entry_arxiv_id(entry: dict[str, Any]) -> str:
    """Extract an arXiv identifier from a BibTeX entry dict."""
    try:
        found = core.extract_arxiv_id(entry)  # type: ignore[arg-type]
        if isinstance(found, str) and found:
            return found
    except (TypeError, AttributeError):
        pass

    eprint = str(entry.get("eprint") or "").strip()
    prefix = str(entry.get("archiveprefix") or entry.get("eprinttype") or "").strip().lower()
    if eprint and (not prefix or "arxiv" in prefix):
        aid = _extract_arxiv_from_str(eprint)
        if aid:
            return aid
    doi = core.normalize_doi(str(entry.get("doi") or "")).lower()
    if doi.startswith("10.48550/arxiv."):
        aid = _extract_arxiv_from_str(doi[len("10.48550/arxiv.") :])
        if aid:
            return aid
    for field_name in ("url", "journal", "booktitle", "note"):
        val = str(entry.get(field_name) or "")
        if "arxiv" in val.lower():
            aid = _extract_arxiv_from_str(val)
            if aid:
                return aid
    return ""


def record_arxiv_id(record: dict[str, Any] | None) -> str:
    """Extract an arXiv identifier from a normalized SourceRecord dict."""
    if not isinstance(record, dict):
        return ""
    for field_name in ("arxiv_id", "eprint"):
        val = str(record.get(field_name) or "").strip()
        if val:
            aid = _extract_arxiv_from_str(val)
            if aid:
                return aid
    doi = core.normalize_doi(str(record.get("doi") or "")).lower()
    if doi.startswith("10.48550/arxiv."):
        aid = _extract_arxiv_from_str(doi[len("10.48550/arxiv.") :])
        if aid:
            return aid
    url = str(record.get("url") or "")
    if "arxiv.org" in url.lower():
        aid = _extract_arxiv_from_str(url)
        if aid:
            return aid
    return ""


def _strip_arxiv_version(arxiv_id: str) -> str:
    return re.sub(r"v\d+$", "", arxiv_id)


def _spacing_variant(left: str, right: str) -> bool:
    norm_l = core.normalize_title(left)
    norm_r = core.normalize_title(right)
    if not norm_l or not norm_r or norm_l == norm_r:
        return False
    compact_l = norm_l.replace(" ", "")
    compact_r = norm_r.replace(" ", "")
    return len(compact_l) >= 12 and compact_l == compact_r


def unrelated_component(title: str, candidate: dict[str, Any]) -> bool:
    """Do not use a fuzzy match to a figure or supplement as its parent paper."""
    return (
        candidate.get("crossref_type") == "component"
        and core.normalize_title(title) != core.normalize_title(str(candidate.get("title") or ""))
    )


def distant_title_candidate(
    comparison: dict[str, Any],
    candidate: dict[str, Any],
) -> bool:
    """Identify fuzzy title hits with conflicting dates and little author overlap."""
    title = comparison["checks"]["title"]
    exact_title = core.normalize_title(title["input_value"]) == core.normalize_title(
        title["source_value"]
    )
    year = comparison["checks"]["year"]
    declared = str(year["input_value"] or "")
    returned = str(year["source_value"] or "")
    if not all(re.fullmatch(r"[1-9][0-9]{3}", value) for value in (declared, returned)):
        return False
    if abs(int(declared) - int(returned)) < 5:
        return False

    dates = candidate.get("publication_dates") or {}
    if any(
        re.fullmatch(r"[1-9][0-9]{3}(?:-[0-9]{2}(?:-[0-9]{2})?)?", str(dates.get(kind, "")))
        and abs(int(declared) - int(str(dates[kind])[:4])) < 5
        for kind in ("published-print", "published-online", "published", "issued")
    ):
        return False

    return any(
        issue["code"] == "AUTHOR_MISMATCH"
        and issue["matched_count"] <= (0 if exact_title else 1)
        and 2 * issue["matched_count"] <= issue["declared_count"]
        and 2 * issue["matched_count"] < issue["source_count"]
        for issue in comparison["issue_details"]
    )


def _candidate_summary(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        **{key: candidate.get(key) for key in ("source", "title", "year", "venue", "doi", "url")},
        "arxiv_id": record_arxiv_id(candidate) or None,
    }


def candidate_identity(candidate: dict[str, Any], position: int) -> tuple[Any, ...]:
    """Return a canonical identity tuple for deduplication and ambiguity checks."""
    doi = core.normalize_doi(str(candidate.get("doi") or "")).casefold()
    if doi:
        if doi.startswith("10.48550/arxiv."):
            aid = record_arxiv_id(candidate)
            if aid:
                return ("arxiv", _strip_arxiv_version(aid))
        return ("doi", doi)
    aid = record_arxiv_id(candidate)
    if aid:
        return ("arxiv", _strip_arxiv_version(aid))
    url = str(candidate.get("url") or candidate.get("raw_id") or "")
    if url:
        try:
            parsed = urlsplit(url)
        except ValueError:
            return ("unidentified", position)
        if parsed.hostname in {"doi.org", "dx.doi.org"}:
            return ("doi", core.normalize_doi(url).casefold())
        if parsed.hostname in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
            url_aid = _extract_arxiv_from_str(url)
            if url_aid:
                return ("arxiv", _strip_arxiv_version(url_aid))
        return (
            "url",
            urlunsplit(
                (
                    parsed.scheme.lower(),
                    parsed.netloc.lower(),
                    parsed.path.rstrip("/"),
                    parsed.query,
                    "",
                )
            ),
        )
    return ("unidentified", position)


def unverified_reference(
    entry: dict[str, Any],
    error: Exception,
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Return a safe UNVERIFIED result when verification raises unexpectedly."""
    kind = type(error).__name__
    result = core.compare_entry(
        entry,
        api_data=None,
        source=None,
        match_score=0,
        api_errors=[f"Verification error ({kind})"],
        lang=lang,
    )
    if result.get("issue_details"):
        result["issue_details"][0]["code"] = "VERIFICATION_FAILED"
    result.update(
        {
            "original_fields": entry.get(
                "_declared_fields",
                {k: v for k, v in entry.items() if not k.startswith("_")},
            ),
            "resolved_fields": {k: v for k, v in entry.items() if not k.startswith("_")},
            "inherited_fields": entry.get("_inherited_fields", {}),
            "source_file": entry.get("_source_file"),
            "source_line": entry.get("_source_line") or entry.get("_line_start"),
            "scope": "bibliography_metadata",
            "claim_support_checked": False,
            "source_trace": [
                {"source": "verification", "outcome": "failed", "reason": kind}
            ],
            "candidates": [],
        }
    )
    aid = entry_arxiv_id(entry)
    if aid:
        result["checks"]["arxiv"] = {
            "state": "unverified",
            "input_value": aid,
            "source_value": None,
        }
    result["hallucination_risk"] = core.assess_risk(result, lang=lang)
    attach_submitted_links(result)
    return result


def _verify_reference_impl(
    entry: dict[str, Any],
    *,
    title_threshold: int = 82,
    author_threshold: int = 72,
    cancelled: Callable[[], bool] | None = None,
    lang: str = "zh",
    prefetched_arxiv: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    is_cancelled = cancelled or (lambda: False)
    rt = sources.current_runtime()

    data: dict[str, Any] | None = None
    source: str | None = None
    errors: list[str] = []
    supplementary_failures: list[str] = []
    trace: list[dict[str, Any]] = []
    trace_lock = threading.Lock()

    identifier_issue: str | None = None
    identifier_issue_code: str = "IDENTIFIER_UNVERIFIED"
    identifier_issue_severity: str = "warning"
    arxiv_state: str = "not_provided"
    arxiv_record: dict[str, Any] | None = None
    arxiv_source: str | None = None
    arxiv_check: dict[str, Any] | None = None
    arxiv_issue: tuple[str, str] | None = None

    candidate_evidence: list[dict[str, Any]] = []
    tied_candidates: list[dict[str, Any]] = []
    corroborating_records: list[dict[str, Any]] = []
    version_evidence: list[dict[str, Any]] = []
    version_variant: dict[str, Any] | None = None
    inspected_histories: set[str] = set()

    def lookup(
        name: str,
        operation: Callable[[], Any],
        *,
        query: str = "",
        supplementary: bool = False,
    ) -> Any:
        if is_cancelled():
            return None
        t0 = time.monotonic()
        active_rt = sources.current_runtime() or rt
        hits_before = active_rt.cache_hits if active_rt else 0
        try:
            response = operation()
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            cached = bool(active_rt and active_rt.cache_hits > hits_before)
            outcome = "found" if response else "no_match"
            with trace_lock:
                trace.append(
                    {
                        "source": name,
                        "query": query,
                        "outcome": outcome,
                        "elapsed_ms": elapsed_ms,
                        "cached": cached,
                    }
                )
            return response
        except sources.SourceNotFound as exc:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            with trace_lock:
                trace.append(
                    {
                        "source": name,
                        "query": query,
                        "outcome": "no_match",
                        "reason": str(exc)[:300],
                        "elapsed_ms": elapsed_ms,
                        "cached": False,
                    }
                )
            return None
        except sources.ApiRequestError as exc:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            with trace_lock:
                if supplementary or name in SUPPLEMENTARY_SOURCES:
                    supplementary_failures.append(f"{name}: {exc}")
                else:
                    errors.append(f"{name}: {exc}")
                trace.append(
                    {
                        "source": name,
                        "query": query,
                        "outcome": "failed",
                        "reason": str(exc)[:300],
                        "elapsed_ms": elapsed_ms,
                        "cached": False,
                    }
                )
            return None
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            with trace_lock:
                errors.append(f"{name}: invalid source metadata ({type(exc).__name__})")
                trace.append(
                    {
                        "source": name,
                        "query": query,
                        "outcome": "failed",
                        "reason": f"invalid source metadata ({type(exc).__name__})",
                        "elapsed_ms": elapsed_ms,
                        "cached": False,
                    }
                )
            return None

    def historical_match(
        initial_rec: dict[str, Any],
        current_source: str | None,
    ) -> tuple[dict[str, Any], str | None]:
        nonlocal version_variant
        discovered = record_arxiv_id(initial_rec)
        declared = entry_arxiv_id(entry)
        if not discovered or re.search(r"v\d+$", declared):
            return initial_rec, current_source
        base = _strip_arxiv_version(discovered)
        if declared and _strip_arxiv_version(declared) != base:
            return initial_rec, current_source
        if base in inspected_histories or len(inspected_histories) >= 2:
            return initial_rec, current_source
        initial_check = core.compare_entry(
            entry,
            api_data=initial_rec,
            source=current_source,
            match_score=100,
            title_threshold=title_threshold,
            author_threshold=author_threshold,
            lang=lang,
        )
        conflict_codes = {i["code"] for i in initial_check.get("issue_details", [])}
        if not conflict_codes & {
            "TITLE_MISMATCH",
            "AUTHOR_MISMATCH",
            "AUTHOR_ORDER",
            "AUTHOR_ORDER_VARIANT",
            "AUTHORS_INCOMPLETE",
        }:
            return initial_rec, current_source
        inspected_histories.add(base)

        def acceptable(rec: dict[str, Any]) -> bool:
            chk = core.compare_entry(
                entry,
                api_data=rec,
                source=rec.get("source", "arxiv"),
                match_score=100,
                title_threshold=title_threshold,
                author_threshold=author_threshold,
                lang=lang,
            )
            return chk["status"] != "ERROR" and all(
                chk["checks"].get(f, {}).get("state") == "matched"
                for f in ("title", "authors")
            )

        history_raw = lookup(
            "arxiv_history",
            lambda: sources.arxiv_history_metadata(
                base, initial=initial_rec, accept=acceptable
            ),
            query=base,
        )
        if not history_raw:
            return initial_rec, current_source

        hist_records = (
            history_raw.get("records", [])
            if isinstance(history_raw, dict)
            else list(history_raw)
        )
        version_evidence.append(
            {
                "record": initial_rec,
                "comparison_status": initial_check["status"],
                "role": "initial_unversioned_record",
            }
        )
        for historical in hist_records:
            returned = record_arxiv_id(historical)
            if not returned or _strip_arxiv_version(returned) != base or historical == initial_rec:
                continue
            chk = core.compare_entry(
                entry,
                api_data=historical,
                source=historical.get("source", "arxiv"),
                match_score=100,
                title_threshold=title_threshold,
                author_threshold=author_threshold,
                lang=lang,
            )
            version_evidence.append(
                {
                    "record": historical,
                    "comparison_status": chk["status"],
                    "role": "historical_version",
                }
            )
            if chk["status"] != "ERROR" and all(
                chk["checks"].get(f, {}).get("state") == "matched"
                for f in ("title", "authors")
            ):
                version_variant = {
                    "requested_version": returned,
                    "latest_record": initial_rec,
                    "discovered_from": "submitted_identifier" if declared else "source_candidate",
                    "candidate_identifier": base,
                }
                return historical, historical.get("source", "arxiv")
        return initial_rec, current_source

    # ── Phase 1: Identifier Routing (DOI → PMID → arXiv → Web/GitHub) ────────
    doi = str(entry.get("doi") or "").strip()
    if doi and not is_cancelled():
        norm_doi = core.normalize_doi(doi)
        for src_name, fetcher in (
            ("crossref", sources.fetch_crossref_doi),
            ("datacite", sources.fetch_datacite_doi),
        ):
            rec = lookup(src_name, lambda f=fetcher, d=norm_doi: f(d), query=norm_doi)
            if rec:
                rec = dict(rec)
                rec["doi"] = rec.get("doi") or norm_doi
                data = rec
                source = rec.get("source") or src_name
                break

    pmid = _clean_pmid(entry)
    fetch_pmid_fn = getattr(sources, "fetch_pmid", None)
    if data is None and pmid and callable(fetch_pmid_fn) and not is_cancelled():
        pmid_rec = lookup(
            "europe_pmc_pmid",
            lambda fn=fetch_pmid_fn, p=pmid: fn(p),
            query=pmid,
        )
        if pmid_rec:
            data = dict(pmid_rec)
            source = data.get("source") or "europe_pmc"

    arxiv_id = entry_arxiv_id(entry)
    if arxiv_id and not is_cancelled():
        arxiv_source = "arxiv"
        prefetched_rec: dict[str, Any] | None = None
        if prefetched_arxiv:
            prefetched_rec = (
                prefetched_arxiv.get(arxiv_id)
                or prefetched_arxiv.get(_strip_arxiv_version(arxiv_id))
            )
        if prefetched_rec is not None:
            arxiv_record = dict(prefetched_rec)
            with trace_lock:
                trace.append(
                    {
                        "source": "arxiv",
                        "query": arxiv_id,
                        "outcome": "found",
                        "elapsed_ms": 0,
                        "cached": True,
                    }
                )
        else:
            arxiv_record = lookup(
                "arxiv",
                lambda aid=arxiv_id: sources.fetch_arxiv_metadata(aid),
                query=arxiv_id,
            )
        if arxiv_record and not re.search(r"v\d+$", arxiv_id):
            arxiv_record, arxiv_source = historical_match(
                arxiv_record, arxiv_record.get("source") or "arxiv"
            )
        if arxiv_record:
            arxiv_source = arxiv_record.get("source") or arxiv_source or "arxiv"
            arxiv_state = "matched"
            if data is not None:
                arxiv_check = core.compare_entry(
                    entry,
                    api_data=arxiv_record,
                    source=arxiv_source,
                    match_score=100,
                    title_threshold=title_threshold,
                    author_threshold=author_threshold,
                    lang=lang,
                )
                if arxiv_check["status"] != "OK":
                    conflict = arxiv_check["status"] == "ERROR"
                    arxiv_state = "mismatch" if conflict else "needs_review"
                    identifier_issue_code = (
                        "ARXIV_METADATA_CONFLICT" if conflict else "ARXIV_METADATA_INCOMPLETE"
                    )
                    identifier_issue_severity = "error" if conflict else "warning"
                    identifier_issue = "; ".join(arxiv_check.get("issues", []))
            else:
                data, source = arxiv_record, arxiv_source
        else:
            arxiv_traces = [item for item in trace if item["source"] == "arxiv"]
            if arxiv_traces and all(item["outcome"] == "no_match" for item in arxiv_traces):
                arxiv_state = "invalid_input"
                arxiv_issue = (
                    "ARXIV_NOT_FOUND",
                    t("issue.ARXIV_NOT_FOUND", lang=lang, arxiv_id=arxiv_id),
                )
            else:
                arxiv_state = "unverified"
                identifier_issue_code = "ARXIV_UNVERIFIED"
                identifier_issue = t("issue.IDENTIFIER_UNVERIFIED", lang=lang)

    url = str(entry.get("url") or "").strip()
    is_github = bool(url and core.github_repository(url))
    non_paper_url = is_non_paper_url_entry(entry)
    web_reference = bool(
        non_paper_url
        or (
            url
            and not (entry.get("journal") or entry.get("booktitle"))
            and (str(entry.get("ENTRYTYPE") or "").lower() == "misc" or not str(entry.get("title") or "").strip())
            and not doi
            and not arxiv_id
        )
    )

    if data is None and web_reference and not is_cancelled():
        if is_github:
            repo_recs = lookup(
                "github",
                lambda: sources.repository_records(
                    url, cancelled=is_cancelled, version=str(entry.get("version") or "")
                ),
                query=url,
            )
            if repo_recs:
                data = dict(repo_recs[0])
                source = data.get("source") or "github"
        if data is None and not is_cancelled():
            web_rec = lookup("webpage", lambda: sources.webpage_metadata(url), query=url)
            if web_rec:
                data = dict(web_rec)
                source = data.get("source") or "webpage"

    # ── Phase 2: Layered Concurrent Title Search ─────────────────────────────
    title = str(entry.get("title") or "").strip()
    query = locator_query(entry) if not (data or title or doi or arxiv_id or web_reference or identifier_issue) else ""
    locator = None
    if query and not is_cancelled():
        locator = lookup(
            "crossref_bibliographic",
            lambda: candidate_records(entry, sources.search_crossref_locator(query)),
            query=query,
        ) or []
    if data is None and non_paper_url:
        with trace_lock:
            trace.append(
                {
                    "source": "academic_title_search",
                    "query": title,
                    "outcome": "skipped",
                    "reason": "non_paper_url_resource",
                    "elapsed_ms": 0,
                    "cached": False,
                }
            )
    elif data is None and title and not is_cancelled():
        author_hint = str(entry.get("author") or "").strip()

        def assess(candidate: dict[str, Any]) -> tuple[list[dict[str, Any]], tuple[tuple[Any, ...], dict[str, Any]] | None]:
            evidence: list[dict[str, Any]] = []
            cand_title = str(candidate.get("title") or "")
            cand_source = str(candidate.get("source") or "unknown")
            score = fuzz.token_sort_ratio(
                core.normalize_title(title),
                core.normalize_title(cand_title),
            )
            spacing_cand = _spacing_variant(title, cand_title)
            if score < title_threshold and not spacing_cand:
                declared_authors = core.split_authors(author_hint)
                shared_author = any(
                    core.same_person(left, right)
                    for left in declared_authors
                    for right in (candidate.get("authors") or [])
                )
                if record_arxiv_id(candidate) and shared_author:
                    candidate, _ = historical_match(candidate, cand_source)
                    cand_title = str(candidate.get("title") or "")
                    score = fuzz.token_sort_ratio(
                        core.normalize_title(title),
                        core.normalize_title(cand_title),
                    )
                if score < title_threshold:
                    return evidence, None

            comparison = core.compare_entry(
                entry,
                api_data=candidate,
                source=cand_source,
                match_score=int(round(score)),
                title_threshold=title_threshold,
                author_threshold=author_threshold,
                lang=lang,
            )

            if (
                spacing_cand
                and score < title_threshold
                and comparison["checks"].get("authors", {}).get("state") != "matched"
            ):
                evidence.append(
                    {
                        "source": cand_source,
                        "title": cand_title,
                        "doi": candidate.get("doi"),
                        "url": candidate.get("url"),
                        "title_similarity": round(float(score), 1),
                        "status": comparison["status"],
                        "issue_codes": [i["code"] for i in comparison.get("issue_details", [])],
                        "selection": "rejected_identity",
                    }
                )
                return evidence, None

            declared_authors = core.split_authors(author_hint)
            actual_authors = candidate.get("authors") or []
            unrelated = (
                core.normalize_title(title) != core.normalize_title(cand_title)
                and bool(declared_authors and actual_authors)
                and not any(
                    core.same_person(left, right)
                    for left in declared_authors
                    for right in actual_authors
                )
            )
            candidate_doi = core.normalize_doi(str(candidate.get("doi") or "")).casefold()
            candidate_arxiv = record_arxiv_id(candidate)
            exact_identifier = bool(
                (doi and candidate_doi == doi.casefold())
                or (arxiv_id and candidate_arxiv == arxiv_id)
            )
            selection = "eligible"
            if not exact_identifier and unrelated_component(title, candidate):
                selection = "rejected_component"
            elif unrelated and not exact_identifier:
                selection = "rejected_identity"
            elif not exact_identifier and distant_title_candidate(comparison, candidate):
                selection = "rejected_year_author_conflict"
            match_evidence = {
                "source": cand_source,
                "title": cand_title,
                "doi": candidate.get("doi"),
                "url": candidate.get("url"),
                "title_similarity": round(float(score), 1),
                "status": comparison["status"],
                "issue_codes": [i["code"] for i in comparison.get("issue_details", [])],
                "selection": selection,
            }
            if selection in {"rejected_year_author_conflict", "rejected_identity"}:
                match_evidence["year"] = candidate.get("year")
                match_evidence["authors"] = actual_authors
            evidence.append(match_evidence)
            if selection != "eligible":
                return evidence, None
            rank = (
                comparison["status"] == "OK",
                comparison["status"] not in {"ERROR", "UNVERIFIED"},
                round(float(score), 2),
                -len(comparison.get("issues", [])),
            )
            return evidence, (rank, candidate)

        assessed_all: list[tuple[list[dict[str, Any]], tuple[tuple[Any, ...], dict[str, Any]] | None]] = []

        def run_tier(
            tier_specs: list[tuple[str, Callable[[], list[dict[str, Any]]], bool]],
        ) -> bool:
            """Run a concurrent tier of search sources via as_completed(); return True if an OK match was found."""
            nonlocal data, source, identifier_issue, identifier_issue_code, candidate_evidence
            nonlocal tied_candidates, corroborating_records
            if not tier_specs or is_cancelled():
                return False

            assessed_by_name: dict[
                str,
                list[tuple[list[dict[str, Any]], tuple[tuple[Any, ...], dict[str, Any]] | None]],
            ] = {}
            pool = ThreadPoolExecutor(max_workers=len(tier_specs))
            future_to_name: dict[Future[Any], str] = {}
            try:
                future_to_name = {
                    _submit_with_runtime(
                        pool,
                        lookup,
                        name,
                        fn,
                        query=title,
                        supplementary=supp,
                    ): name
                    for name, fn, supp in tier_specs
                }
                for fut in as_completed(future_to_name):
                    if is_cancelled():
                        for pending in future_to_name:
                            pending.cancel()
                        break
                    name = future_to_name[fut]
                    found = list(fut.result() or [])
                    local_assessed: list[
                        tuple[list[dict[str, Any]], tuple[tuple[Any, ...], dict[str, Any]] | None]
                    ] = []
                    for cand in found:
                        cand_copy = dict(cand)
                        if not cand_copy.get("source"):
                            cand_copy["source"] = name
                        local_assessed.append(assess(cand_copy))
                    assessed_by_name[name] = local_assessed
            finally:
                pool.shutdown(wait=not is_cancelled(), cancel_futures=is_cancelled())

            for name, _, _ in tier_specs:
                assessed_all.extend(assessed_by_name.get(name, ()))

            candidate_evidence = [ev for ev_list, _ in assessed_all for ev in ev_list]
            eligible = [choice for _, choice in assessed_all if choice is not None]
            if eligible:
                eligible.sort(key=lambda item: item[0], reverse=True)
                best_rank, best_cand = eligible[0]
                data = best_cand
                source = str(best_cand.get("source") or "")
                if identifier_issue_code == "CANDIDATE_AMBIGUOUS":
                    identifier_issue = None
                    identifier_issue_code = "IDENTIFIER_UNVERIFIED"
                # Check every top-ranked observation before deduplication. A
                # duplicate DOI must not conceal a conflicting conference record.
                top = [cand for rank, cand in eligible if rank == best_rank]
                distinct: dict[tuple[Any, ...], dict[str, Any]] = {}
                for pos, cand in enumerate(top):
                    distinct.setdefault(candidate_identity(cand, pos), cand)
                tied_candidates = []
                corroborating_records = []
                if len(distinct) > 1:
                    if (
                        best_rank[0] and not doi and not arxiv_id and not identifier_issue
                        and corroborating_conference_records(top)
                    ):
                        corroborating_records = [
                            {**_candidate_summary(cand), "metadata_route": cand.get("metadata_route")}
                            for cand in top
                        ]
                    else:
                        identifier_issue = (
                            "Multiple distinct candidates tied for best match; manual selection required"
                            if lang == "en"
                            else "存在同分且标识符不同的候选，需要人工确认"
                        )
                        identifier_issue_code = "CANDIDATE_AMBIGUOUS"
                        tied_candidates = [_candidate_summary(cand) for cand in distinct.values()]
                if bool(best_rank[0]):
                    return True
            return False

        # Tier 1: Crossref + OpenAlex (when not paused) + arXiv + OpenReview (v2+v1)
        # (+ Open Library for @book/@inbook/@booklet entries lacking DOI/arXiv)
        tier1: list[tuple[str, Callable[[], list[dict[str, Any]]], bool]] = [
            (
                "crossref_title",
                lambda: _search_with_rows(sources.search_crossref_title, title, rows=10, limit=5),
                False,
            ),
        ]
        active_rt = sources.current_runtime() or rt
        if active_rt and active_rt.paused_source("api.openalex.org"):
            with trace_lock:
                trace.append(
                    {
                        "source": "openalex_title",
                        "query": title,
                        "outcome": "skipped",
                        "reason": "source_paused",
                        "elapsed_ms": 0,
                        "cached": False,
                    }
                )
        else:
            tier1.append(
                (
                    "openalex_title",
                    lambda: _search_with_rows(sources.search_openalex_title, title, rows=10, limit=5),
                    False,
                )
            )
        tier1.extend(
            [
                (
                    "arxiv_title",
                    lambda: sources.search_arxiv_candidates(title, author=author_hint),
                    False,
                ),
                ("openreview_title", lambda: sources.search_openreview(title), True),
            ]
        )
        entry_type_lower = str(entry.get("ENTRYTYPE") or "").strip().lower()
        search_books_fn = getattr(sources, "search_openlibrary_books", None)
        if (
            callable(search_books_fn)
            and entry_type_lower in {"book", "inbook", "booklet"}
            and not doi
            and not arxiv_id
        ):
            isbn_hint = str(entry.get("isbn") or "").strip()
            tier1.append(
                (
                    "openlibrary_title",
                    lambda fn=search_books_fn, t_q=title, a_q=author_hint, i_q=isbn_hint: fn(
                        t_q, author=a_q, isbn=i_q
                    ),
                    True,
                )
            )

        ok_found = run_tier(tier1)

        # Tier 2 fallback: only when Tier 1 did NOT yield an OK match and not cancelled
        if not ok_found and not is_cancelled():
            tier2: list[tuple[str, Callable[[], list[dict[str, Any]]], bool]] = [
                (
                    "datacite_title",
                    lambda: _search_with_rows(sources.search_datacite_title, title, rows=10, limit=5),
                    False,
                ),
                ("acl_anthology_title", lambda: sources.search_acl_anthology(title), True),
                ("dblp_title", lambda: sources.search_dblp(title), True),
                (
                    "semantic_scholar_title",
                    lambda: sources.search_semantic_scholar(title),
                    True,
                ),
            ]
            search_epmc_fn = getattr(sources, "search_europe_pmc", None)
            if callable(search_epmc_fn):
                tier2.append(
                    (
                        "europe_pmc_title",
                        lambda fn=search_epmc_fn, t_q=title: fn(t_q),
                        True,
                    )
                )
            run_tier(tier2)

    # ── Phase 3: Cross-check identifiers, historical match & final compare ───
    selected_arxiv = record_arxiv_id(data) if (data and arxiv_id) else ""
    if selected_arxiv and _strip_arxiv_version(selected_arxiv) != _strip_arxiv_version(arxiv_id):
        arxiv_state = "mismatch"
        arxiv_issue = (
            "ARXIV_MISMATCH",
            t("issue.ARXIV_MISMATCH", lang=lang),
        )

    if version_variant and data:
        selected_id = record_arxiv_id(data)
        if not selected_id or _strip_arxiv_version(selected_id) != version_variant["candidate_identifier"]:
            version_variant = None

    if data and not version_variant and not is_cancelled():
        data, source = historical_match(data, source)

    if doi and source not in {"crossref", "datacite"} and data:
        doi_msg = (
            "Submitted DOI could not be confirmed by Crossref or DataCite. Check the identifier."
            if lang == "en"
            else "原 DOI 未通过注册库核验；保留查询记录，请检查标识符"
        )
        identifier_issue = f"{identifier_issue}; {doi_msg}" if identifier_issue else doi_msg

    manual_only = bool(
        entry.get("_unparsed_reference") and locator is None and not (data or title or doi or arxiv_id or web_reference)
    )
    if not manual_only and locator is None and not data and not title and not doi and not arxiv_id and not web_reference:
        errors.append(
            "Missing verifiable title or identifier"
            if lang == "en"
            else "缺少可核查标题或标识符"
        )

    final_score = (
        fuzz.token_sort_ratio(
            core.normalize_title(title),
            core.normalize_title(str(data.get("title") or "")),
        )
        if data
        else 0.0
    )

    result = core.compare_entry(
        entry,
        api_data=data,
        source=source,
        match_score=int(round(final_score)),
        title_threshold=title_threshold,
        author_threshold=author_threshold,
        api_errors=errors,
        doi_lookup_issue=identifier_issue,
        identifier_issue_code=identifier_issue_code,
        identifier_issue_severity=identifier_issue_severity,
        lang=lang,
    )

    if not data and any(
        candidate["selection"] == "rejected_year_author_conflict"
        for candidate in candidate_evidence
    ):
        message = (
            "A similar title was found, but its year and author list do not establish "
            "that it is the cited work."
            if lang == "en"
            else "检索到题名相近的候选，但年份相差较大且作者重合度低，需核实原引用。"
        )
        result["issues"].append(message)
        result["issue_details"].append(
            {
                "code": "TITLE_CANDIDATE_IDENTITY_CONFLICT",
                "field": "existence",
                "severity": "unverified",
                "input_value": title,
                "source_value": None,
                "message": message,
            }
        )

    if arxiv_id:
        if not arxiv_issue and source in {
            "arxiv",
            "datacite_arxiv",
            "arxiv_version_html",
            "arxiv_abstract_html",
            "arxiv_title",
        }:
            meta_states = [
                result["checks"].get(f, {}).get("state")
                for f in ("title", "authors", "year")
            ]
            if "mismatch" in meta_states:
                arxiv_state = "mismatch"
            elif any(s != "matched" for s in meta_states):
                arxiv_state = "needs_review"
        result["checks"]["arxiv"] = {
            "state": arxiv_state,
            "input_value": arxiv_id,
            "source_value": arxiv_record.get("url") if arxiv_record else None,
            "evidence_route": arxiv_source if arxiv_record else None,
        }

    if arxiv_check and arxiv_check.get("issue_details"):
        result["arxiv_comparison"] = {
            "source": arxiv_source,
            "checks": arxiv_check["checks"],
            "issue_details": arxiv_check["issue_details"],
        }

    if supplementary_failures:
        result["supplementary_source_failures"] = supplementary_failures

    if arxiv_issue:
        result["issue_details"].append(
            {
                "code": arxiv_issue[0],
                "field": "arxiv",
                "severity": "error",
                "input_value": arxiv_id,
                "source_value": selected_arxiv or None,
                "message": arxiv_issue[1],
            }
        )
        result["issues"].append(arxiv_issue[1])
        if result["status"] in {"OK", "WARNING", "UNVERIFIED"}:
            result["status"] = "ERROR"

    if version_variant:
        ver_msg = (
            f"Unversioned arXiv ID matched historical version {version_variant['requested_version']}; confirm cited edition."
            if lang == "en"
            else f"未指定 arXiv 版本；历史版本 {version_variant['requested_version']} 匹配提交的标题与作者，请确认实际引用版本。"
        )
        result["issue_details"].append(
            {
                "code": "ARXIV_VERSION_VARIANT",
                "field": "arxiv",
                "severity": "warning",
                "input_value": arxiv_id or None,
                "source_value": data.get("url") if data else None,
                "message": ver_msg,
            }
        )
        result["issues"].append(ver_msg)
        result["checks"].setdefault(
            "arxiv",
            {
                "input_value": arxiv_id or None,
                "source_value": data.get("url") if data else None,
            },
        )["state"] = "needs_review"
        if result["status"] == "OK":
            result["status"] = "WARNING"

    if version_evidence:
        result["arxiv_version_evidence"] = version_evidence

    ambiguous = entry.get("_ambiguous_identifiers")
    if isinstance(ambiguous, dict):
        for field_name, values in ambiguous.items():
            if (
                field_name not in {"doi", "eprint", "url"}
                or entry.get(field_name)
                or not isinstance(values, list)
                or len(values) < 2
            ):
                continue
            check_field = {"doi": "identifier", "eprint": "arxiv", "url": "url"}[field_name]
            msg = (
                f"Source text contains multiple distinct {field_name} values"
                if lang == "en"
                else f"原文包含多个不同的 {field_name}，尚未明确选择要核查的值"
            )
            result["issue_details"].append(
                {
                    "code": "INPUT_IDENTIFIER_AMBIGUOUS",
                    "field": check_field,
                    "severity": "warning",
                    "input_value": values,
                    "source_value": None,
                    "message": msg,
                }
            )
            result["issues"].append(msg)
            result["checks"][check_field] = {
                "state": "needs_review",
                "input_value": values,
                "source_value": None,
            }
            if result["status"] == "OK":
                result["status"] = "WARNING"

    result.update(
        {
            "original_fields": entry.get(
                "_declared_fields",
                {k: v for k, v in entry.items() if not k.startswith("_")},
            ),
            "resolved_fields": {k: v for k, v in entry.items() if not k.startswith("_")},
            "inherited_fields": entry.get("_inherited_fields", {}),
            "source_file": entry.get("_source_file"),
            "source_line": entry.get("_source_line") or entry.get("_line_start"),
            "manuscript_locations": list(entry.get("_citation_locations") or []),
            "source_trace": trace,
            "candidates": candidate_evidence,
            "evidence_url": data.get("url") if data else None,
            "scope": "bibliography_metadata",
            "claim_support_checked": False,
        }
    )
    if manual_only:
        message = (
            "Check the original citation. No usable title, identifier or journal locator was extracted."
            if lang == "en" else "未提取到可用的题名、标识符或卷页信息，请对照原文补充。"
        )
        result.update(
            status="UNVERIFIED", manual_only=True, issues=[message],
            issue_details=[{"code": "EXTRACTION_INCOMPLETE", "field": "existence",
                            "severity": "unverified", "message": message,
                            "input_value": None, "source_value": None}],
            raw_reference=entry.get("_raw_reference", ""),
        )
    if locator is not None:
        attach_locator(result, entry, locator, bool(errors), lang)
    if tied_candidates:
        result["tied_candidates"] = tied_candidates
    if corroborating_records:
        result["corroborating_records"] = corroborating_records
    result["hallucination_risk"] = core.assess_risk(result, lang=lang)
    attach_submitted_links(result)
    return result


def verify_reference(
    entry: dict[str, Any],
    *,
    title_threshold: int = 82,
    author_threshold: int = 72,
    cancelled: Callable[[], bool] | None = None,
    lang: str = "zh",
    prefetched_arxiv: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify a single bibliography entry inside an active Runtime context."""
    if sources.current_runtime() is None:
        with sources.use_runtime(sources.Runtime()):
            return _verify_reference_impl(
                entry,
                title_threshold=title_threshold,
                author_threshold=author_threshold,
                cancelled=cancelled,
                lang=lang,
                prefetched_arxiv=prefetched_arxiv,
            )
    return _verify_reference_impl(
        entry,
        title_threshold=title_threshold,
        author_threshold=author_threshold,
        cancelled=cancelled,
        lang=lang,
        prefetched_arxiv=prefetched_arxiv,
    )


def verify_entries(
    entries: list[dict[str, Any]],
    *,
    title_threshold: int = 82,
    author_threshold: int = 72,
    max_workers: int = 4,
    cancelled: Callable[[], bool] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Verify a batch of bibliography entries concurrently while preserving input order."""
    if not entries:
        return []
    is_cancelled = cancelled or (lambda: False)

    def _run_batch() -> list[dict[str, Any]]:
        # Batch pre-fetch all arXiv IDs in one chunked id_list call before spawning workers
        arxiv_ids = list(
            dict.fromkeys(aid for aid in (entry_arxiv_id(e) for e in entries) if aid)
        )
        prefetched_arxiv: dict[str, dict[str, Any]] = {}
        if arxiv_ids and not is_cancelled():
            try:
                prefetched_arxiv = sources.fetch_arxiv_batch(arxiv_ids) or {}
            except Exception:
                prefetched_arxiv = {}

        # Batch pre-fetch OpenAlex works when >=2 distinct DOIs exist to warm per-DOI cache
        active_rt = sources.current_runtime()
        distinct_dois = list(
            dict.fromkeys(
                norm_doi
                for norm_doi in (
                    core.normalize_doi(str(e.get("doi") or ""))
                    for e in entries
                )
                if norm_doi
            )
        )
        fetch_oa_batch = getattr(sources, "fetch_openalex_doi_batch", None)
        if (
            len(distinct_dois) >= 2
            and not is_cancelled()
            and callable(fetch_oa_batch)
            and not getattr(active_rt, "offline", False)
            and not (active_rt and active_rt.paused_source("api.openalex.org"))
        ):
            try:
                fetch_oa_batch(distinct_dois)
            except Exception:
                pass

        workers = max(1, min(max_workers, len(entries)))
        ordered: list[dict[str, Any] | None] = [None] * len(entries)

        def _worker(idx: int, entry: dict[str, Any]) -> tuple[int, dict[str, Any]]:
            if is_cancelled():
                return idx, unverified_reference(entry, InterruptedError("cancelled"), lang=lang)
            try:
                if prefetched_arxiv:
                    res = verify_reference(
                        entry,
                        title_threshold=title_threshold,
                        author_threshold=author_threshold,
                        cancelled=is_cancelled,
                        lang=lang,
                        prefetched_arxiv=prefetched_arxiv,
                    )
                else:
                    res = verify_reference(
                        entry,
                        title_threshold=title_threshold,
                        author_threshold=author_threshold,
                        cancelled=is_cancelled,
                        lang=lang,
                    )
            except Exception as exc:
                res = unverified_reference(entry, exc, lang=lang)
            if on_result is not None:
                on_result(res)
            return idx, res

        if workers == 1:
            for i, entry in enumerate(entries):
                if is_cancelled():
                    break
                _, res = _worker(i, entry)
                ordered[i] = res
            return [r for r in ordered if r is not None]

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                _submit_with_runtime(pool, _worker, idx, entry)
                for idx, entry in enumerate(entries)
            ]
            for fut in futures:
                idx, res = fut.result()
                ordered[idx] = res
        return [r for r in ordered if r is not None]

    if sources.current_runtime() is None:
        with sources.use_runtime(sources.Runtime()):
            return _run_batch()
    return _run_batch()


__all__ = [
    "SUPPLEMENTARY_SOURCES",
    "candidate_identity",
    "entry_arxiv_id",
    "is_non_paper_url_entry",
    "record_arxiv_id",
    "unverified_reference",
    "verify_entries",
    "verify_reference",
]
