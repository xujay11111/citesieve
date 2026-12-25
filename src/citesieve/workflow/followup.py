"""Evidence-based second-pass follow-up verification for unresolved entries."""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from citesieve import core, sources
from citesieve.workflow.pipeline import (
    candidate_identity,
    distant_title_candidate,
    entry_arxiv_id,
    is_non_paper_url_entry,
    record_arxiv_id,
    unrelated_component,
    verify_reference,
)

# Choices requiring explicit user/input revision — never auto-cleared by a later lookup.
PERSISTENT_CONSTRAINTS: frozenset[str] = frozenset(
    {
        "CANDIDATE_AMBIGUOUS",
        "ARXIV_VERSION_CHOICE",
        "SOURCE_VERSION_CONFLICT",
        "SOURCE_METADATA_CONFLICT",
    }
)

_PUBLICATION_DATE_KINDS: frozenset[str] = frozenset(
    {
        "published-print",
        "published-online",
        "published",
        "issued",
        "released",
        "citation_publication_date",
        "citation_date",
        "datePublished",
        "bibtex_year",
    }
)

# Only explicit non-paper types skip scholarly expanded title search; @misc MUST NOT be skipped!
_NON_SCHOLARLY_TYPES: frozenset[str] = frozenset({"software", "online", "webpage"})

# Benign warning codes on already-matched papers that do not require expensive Pass 2 searches.
_BENIGN_WARNING_CODES: frozenset[str] = frozenset(
    {
        "AUTHORS_INCOMPLETE",
        "AUTHOR_INITIAL_VARIANT",
        "AUTHOR_ORDER_VARIANT",
        "SOURCE_AUTHOR_ENTRY_MISSING",
        "VENUE_DIFFERENCE",
        "PDF_TITLE_SUFFIX_GLUED",
    }
)


def _is_benign_matched_warning(result: dict[str, Any]) -> bool:
    """Return True when an already-matched paper only has benign/incomplete-list WARNING issues."""
    if result.get("status") != "WARNING" or not result.get("api_data") or result.get("retracted"):
        return False
    risk_level = str((result.get("hallucination_risk") or {}).get("level") or "")
    if risk_level not in {"none", "low"}:
        return False
    checks = result.get("checks") or {}
    if not isinstance(checks, dict) or (checks.get("title") or {}).get("state") != "matched":
        return False
    secondary = result.get("arxiv_comparison")
    if isinstance(secondary, dict) and secondary and secondary.get("status") != "OK":
        return False
    if (result.get("follow_up_constraints") or {}).get("issue_codes"):
        return False
    issue_details = result.get("issue_details") or []
    if not issue_details:
        return False
    year_drift_check = bool((checks.get("year") or {}).get("benign_preprint_year_drift"))
    for item in issue_details:
        if not isinstance(item, dict):
            return False
        code = str(item.get("code") or "")
        if code in _BENIGN_WARNING_CODES:
            continue
        if code == "YEAR_DIFFERENCE" and (
            bool(item.get("benign_preprint_year_drift")) or year_drift_check
        ):
            continue
        return False
    return True


def needs_follow_up(result: dict[str, Any]) -> bool:
    """Return True if an entry is unresolved and has not completed follow-up yet."""
    review = result.get("follow_up") or {}
    if result.get("manual_only") or result.get("locator_lookup") or result.get("status") == "OK" or bool(review.get("completed")):
        return False
    # If Pass 1 already fetched a reachable webpage for a non-paper URL resource,
    # Pass 2 has no additional academic registries to query.
    if result.get("source") == "webpage" and result.get("api_data"):
        entry_fields = result.get("resolved_fields") or result.get("original_fields") or {}
        if isinstance(entry_fields, dict) and is_non_paper_url_entry(entry_fields):
            return False
    if _is_benign_matched_warning(result):
        return False
    return True


def _strip_version(arxiv_id: str) -> str:
    return re.sub(r"v\d+$", "", arxiv_id)


def _is_pdf_url(url: str) -> bool:
    try:
        path = urlsplit(url).path.lower()
    except ValueError:
        return False
    return path.endswith(".pdf") or (
        path.startswith("/pdf/") and bool(entry_arxiv_id({"url": url}))
    )


def _record_matches_arxiv(record: dict[str, Any], identifier: str) -> bool:
    actual = record_arxiv_id(record)
    if re.search(r"v\d+$", identifier):
        return actual == identifier
    if actual and _strip_version(actual) == identifier:
        return True
    doi = core.normalize_doi(str(record.get("doi") or "")).lower()
    return doi == f"10.48550/arxiv.{identifier}"


def _document_version_conflict(record: dict[str, Any], identifier: str) -> bool:
    if record.get("source") not in {"document_pdf", "arxiv_document_cover", "pdf_front_matter"}:
        return False
    url_id = entry_arxiv_id({"url": record.get("url", "")})
    header_id = record_arxiv_id(record)
    if not url_id or not header_id:
        return False
    return (
        _strip_version(url_id) != _strip_version(header_id)
        or bool(re.search(r"v\d+$", url_id) and url_id != header_id)
        or bool(re.search(r"v\d+$", identifier) and identifier != header_id)
    )


def follow_up_constraints(result: dict[str, Any]) -> dict[str, Any]:
    """Recover persistent unresolved constraints across follow-up rounds."""
    saved = result.get("follow_up_constraints") or {}
    codes = set(saved.get("issue_codes") or [])
    identities = {tuple(x) for x in (saved.get("candidate_identities") or [])}
    reviews = [*(result.get("follow_up_history") or []), result.get("follow_up") or {}]
    for review in reviews:
        if not isinstance(review, dict):
            continue
        codes.update(set(review.get("remaining_issue_codes") or []) & PERSISTENT_CONSTRAINTS)
        matches: set[tuple[Any, ...]] = set()
        for position, item in enumerate(review.get("evidence") or []):
            if item.get("submitted_source"):
                codes.update(
                    set(item.get("issue_codes") or []) & {"TITLE_MISMATCH", "DOI_MISMATCH"}
                )
            if item.get("comparison_status") != "OK" or not item.get("full_names_supported", True):
                continue
            rec = dict(item.get("record") or {})
            rec["doi"] = rec.get("doi") or rec.get("linked_registry_doi", "")
            matches.add(candidate_identity(rec, position))
        if len(matches) > 1:
            codes.add("CANDIDATE_AMBIGUOUS")
            identities.update(matches)
    if not codes:
        return {}
    return {
        "issue_codes": sorted(codes),
        "candidate_identities": [list(x) for x in sorted(identities)],
    }


def unverified_follow_up(
    initial: dict[str, Any],
    error: Exception,
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Preserve initial evidence safely if follow-up raises unexpectedly."""
    result = copy.deepcopy(initial)
    constraints = follow_up_constraints(initial)
    if constraints:
        result["follow_up_constraints"] = constraints
    explanation = (
        "Follow-up verification could not complete; initial evidence preserved."
        if lang == "en"
        else "进一步复核未完成，已保留初检证据。"
    )
    result["follow_up"] = {
        "outcome": "UNVERIFIED",
        "completed": False,
        "initial_status": initial.get("status", "UNVERIFIED"),
        "explanation": explanation,
        "resolved_issue_codes": [],
        "remaining_issue_codes": sorted(
            {i["code"] for i in initial.get("issue_details", [])}
            | set(constraints.get("issue_codes", []))
        ),
        "evidence": [],
        "source_trace": [
            {"source": "follow_up", "outcome": "failed", "reason": type(error).__name__}
        ],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "input_changed": False,
        "claim_support_checked": False,
    }
    return result


def _append_followup_records(
    records: list[dict[str, Any]],
    items: list[dict[str, Any]] | None,
    *,
    default_source: str = "",
) -> None:
    if not items:
        return
    for item in items[:15]:
        if not isinstance(item, dict):
            continue
        rec = copy.deepcopy(item)
        if default_source and not rec.get("source"):
            rec["source"] = default_source
        records.append(rec)


def _run_followup_lookup(
    name: str,
    operation: Callable[[], Any],
    *,
    cancelled: Callable[[], bool],
    rt: sources.Runtime | None,
) -> tuple[Any, dict[str, Any] | None]:
    if cancelled():
        return None, None
    active_rt = sources.current_runtime() or rt
    hits_before = active_rt.cache_hits if active_rt else 0
    try:
        res = operation()
        return res, {
            "source": name,
            "outcome": "found" if res else "no_match",
            "cached": bool(active_rt and active_rt.cache_hits > hits_before),
        }
    except sources.SourceNotFound as exc:
        return None, {"source": name, "outcome": "no_match", "reason": str(exc)[:200]}
    except (sources.ApiRequestError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return None, {"source": name, "outcome": "failed", "reason": str(exc)[:250]}


def _collect_retained_evidence(
    initial: dict[str, Any],
    records: list[dict[str, Any]],
    trace: list[dict[str, Any]],
) -> None:
    retained = initial.get("api_data")
    if isinstance(retained, dict) and retained.get("title"):
        records.append(
            {
                **copy.deepcopy(retained),
                "source": initial.get("source") or retained.get("source") or "initial_evidence",
                "retained_initial_evidence": initial.get("evidence_id") or True,
            }
        )
        trace.append({"source": "retained_initial_evidence", "outcome": "found", "cached": False})

    for ver in initial.get("arxiv_version_evidence", []):
        rec = ver.get("record")
        if isinstance(rec, dict) and rec.get("title"):
            records.append(
                {
                    **copy.deepcopy(rec),
                    "source": rec.get("source") or "arxiv",
                    "retained_initial_evidence": initial.get("evidence_id") or True,
                    "version_role": ver.get("role"),
                }
            )


def _collect_submitted_url_evidence(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    identifier: str,
    lookup: Callable[[str, Callable[[], Any]], Any],
    records: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    cancelled: Callable[[], bool],
) -> bool:
    """Inspect submitted URL directly; return True if expanded scholarly search should be skipped."""
    submitted_url = str(entry.get("url") or "").strip()
    if not submitted_url or cancelled():
        return False

    non_paper_url = is_non_paper_url_entry(entry)
    already_inspected_url = any(
        isinstance(tr, dict)
        and tr.get("source") in {"github", "webpage"}
        and tr.get("outcome") in {"found", "no_match"}
        for tr in (initial.get("source_trace") or [])
    )

    if core.github_repository(submitted_url):
        if not (non_paper_url and already_inspected_url):
            repo_recs = lookup(
                "github_follow_up",
                lambda: sources.repository_records(
                    submitted_url,
                    cancelled=cancelled,
                    version=str(entry.get("version") or ""),
                ),
            )
            if repo_recs:
                for rec in repo_recs:
                    records.append({**copy.deepcopy(rec), "submitted_url": submitted_url})
            elif not cancelled():
                web_rec = lookup(
                    "webpage_follow_up",
                    lambda: sources.webpage_metadata(submitted_url),
                )
                if web_rec:
                    records.append({**copy.deepcopy(web_rec), "submitted_url": submitted_url})
        if (
            not (entry.get("journal") or entry.get("booktitle"))
            and not entry.get("doi")
            and not identifier
        ):
            trace.append(
                {
                    "source": "expanded_title_search",
                    "outcome": "skipped",
                    "reason": "explicit_github_repository",
                }
            )
            return True
        return False

    if _is_pdf_url(submitted_url):
        pdf_rec = lookup(
            "pdf_front_matter_follow_up",
            lambda: sources.fetch_pdf_front_matter(submitted_url),
        )
        if pdf_rec:
            records.append({**copy.deepcopy(pdf_rec), "submitted_url": submitted_url})
            if not entry.get("doi") and not identifier:
                return True
        return False

    if not (non_paper_url and already_inspected_url):
        web_rec = lookup(
            "webpage_follow_up",
            lambda: sources.webpage_metadata(submitted_url),
        )
        if web_rec:
            records.append({**copy.deepcopy(web_rec), "submitted_url": submitted_url})
    if non_paper_url:
        trace.append(
            {
                "source": "expanded_title_search",
                "outcome": "skipped",
                "reason": "non_paper_url_resource",
            }
        )
        return True
    return False


def _collect_direct_identifier_evidence(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    identifier: str,
    lookup: Callable[[str, Callable[[], Any]], Any],
    records: list[dict[str, Any]],
    cancelled: Callable[[], bool],
) -> None:
    if identifier and not cancelled():
        arxiv_rec = lookup(
            "arxiv_follow_up",
            lambda: sources.fetch_arxiv_metadata(identifier),
        )
        if arxiv_rec:
            records.append(copy.deepcopy(arxiv_rec))

    dois = list(
        dict.fromkeys(
            core.normalize_doi(str(d))
            for d in (entry.get("doi"), (initial.get("api_data") or {}).get("doi"))
            if d
        )
    )
    for d in dois[:2]:
        if cancelled():
            break
        cr_rec = lookup("crossref_doi_follow_up", lambda doi=d: sources.fetch_crossref_doi(doi))
        if cr_rec:
            records.append(copy.deepcopy(cr_rec))
        else:
            dc_rec = lookup("datacite_doi_follow_up", lambda doi=d: sources.fetch_datacite_doi(doi))
            if dc_rec:
                records.append(copy.deepcopy(dc_rec))


def _build_expanded_title_tasks(
    entry: dict[str, Any],
    rt: sources.Runtime | None,
    title: str,
) -> list[tuple[str, str, Callable[[], Any]]]:
    authors = core.split_authors(str(entry.get("author") or ""))
    first_author = authors[0] if authors and authors[0].lower() not in {"others", "et al"} else ""

    tasks: list[tuple[str, str, Callable[[], Any]]] = [
        (
            "crossref_expanded_title",
            "crossref",
            lambda: sources.search_crossref_title(title, rows=10),
        ),
    ]
    active_rt = sources.current_runtime() or rt
    if not (active_rt and active_rt.paused_source("api.openalex.org")):
        tasks.append(
            (
                "openalex_expanded_title",
                "openalex",
                lambda: sources.search_openalex_title(title, rows=10),
            )
        )
    tasks.extend(
        [
            (
                "datacite_expanded_title",
                "datacite",
                lambda: sources.search_datacite_title(title, rows=10),
            ),
            (
                "arxiv_expanded_title",
                "arxiv",
                lambda: sources.search_arxiv_candidates(title, author=first_author, max_results=5),
            ),
            (
                "openreview_expanded_title",
                "openreview",
                lambda: sources.search_openreview(title, limit=5),
            ),
            (
                "dblp_expanded_title",
                "dblp",
                lambda: sources.search_dblp(title, limit=5),
            ),
            (
                "acl_expanded_title",
                "acl_anthology",
                lambda: sources.search_acl_anthology(title, limit=5),
            ),
            (
                "semantic_scholar_expanded_title",
                "semantic_scholar",
                lambda: sources.search_semantic_scholar(title, limit=5),
            ),
        ]
    )
    return tasks


def _collect_expanded_title_evidence(
    entry: dict[str, Any],
    *,
    title: str,
    rt: sources.Runtime | None,
    records: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    cancelled: Callable[[], bool],
) -> None:
    entry_type = str(entry.get("ENTRYTYPE") or "article").lower()
    if not title or entry_type in _NON_SCHOLARLY_TYPES or cancelled():
        return

    expanded_tasks = _build_expanded_title_tasks(entry, rt, title)
    with ThreadPoolExecutor(max_workers=max(1, min(6, len(expanded_tasks)))) as pool:
        futures = [
            sources.submit_in_context(
                pool, _run_followup_lookup, name, op, cancelled=cancelled, rt=rt
            )
            for name, _default_source, op in expanded_tasks
        ]
        for (_name, default_source, _op), fut in zip(expanded_tasks, futures, strict=True):
            if cancelled():
                for pending in futures:
                    pending.cancel()
                break
            res, trace_entry = fut.result()
            if trace_entry is not None:
                trace.append(trace_entry)
            _append_followup_records(records, res, default_source=default_source)


def _collect_arxiv_history_evidence(
    entry: dict[str, Any],
    *,
    identifier: str,
    title: str,
    lookup: Callable[[str, Callable[[], Any]], Any],
    records: list[dict[str, Any]],
    cancelled: Callable[[], bool],
    lang: str,
) -> None:
    arxiv_recs = [r for r in records if record_arxiv_id(r)]
    if not arxiv_recs or re.search(r"v\d+$", identifier) or cancelled():
        return
    best_arxiv = max(
        arxiv_recs,
        key=lambda r: fuzz.token_sort_ratio(
            core.normalize_title(title),
            core.normalize_title(str(r.get("title") or "")),
        ),
    )
    base = _strip_version(record_arxiv_id(best_arxiv))
    if identifier and base != identifier:
        return
    compared = core.compare_entry(
        entry,
        api_data=best_arxiv,
        source=best_arxiv.get("source"),
        match_score=100,
        lang=lang,
    )
    codes = {i["code"] for i in compared.get("issue_details", [])}
    if not codes & {
        "TITLE_MISMATCH",
        "AUTHOR_MISMATCH",
        "AUTHOR_ORDER",
        "AUTHOR_ORDER_VARIANT",
        "AUTHORS_INCOMPLETE",
        "YEAR_DIFFERENCE",
    }:
        return
    hist = lookup(
        "arxiv_history_follow_up",
        lambda: sources.arxiv_history_metadata(base, initial=best_arxiv),
    )
    if hist:
        hist_list = hist.get("records", []) if isinstance(hist, dict) else list(hist)
        _append_followup_records(records, hist_list, default_source="arxiv")


def _collect_followup_sources(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    cancelled: Callable[[], bool],
    lang: str = "zh",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []
    rt = sources.current_runtime()

    def lookup(name: str, operation: Callable[[], Any]) -> Any:
        res, trace_entry = _run_followup_lookup(name, operation, cancelled=cancelled, rt=rt)
        if trace_entry is not None:
            trace.append(trace_entry)
        return res

    identifier = entry_arxiv_id(entry)
    title = str(entry.get("title") or "").strip()

    _collect_retained_evidence(initial, records, trace)
    if _collect_submitted_url_evidence(
        entry,
        initial,
        identifier=identifier,
        lookup=lookup,
        records=records,
        trace=trace,
        cancelled=cancelled,
    ):
        return records, trace

    _collect_direct_identifier_evidence(
        entry,
        initial,
        identifier=identifier,
        lookup=lookup,
        records=records,
        cancelled=cancelled,
    )
    _collect_expanded_title_evidence(
        entry,
        title=title,
        rt=rt,
        records=records,
        trace=trace,
        cancelled=cancelled,
    )
    _collect_arxiv_history_evidence(
        entry,
        identifier=identifier,
        title=title,
        lookup=lookup,
        records=records,
        cancelled=cancelled,
        lang=lang,
    )
    return records, trace


def _review_locator_retry(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    cancelled: Callable[[], bool] | None,
    is_cancelled: Callable[[], bool],
    lang: str,
) -> dict[str, Any]:
    updated = verify_reference(entry, cancelled=cancelled, lang=lang)
    if is_cancelled():
        return initial
    for field in ("source_page", "raw_reference", "extraction_review_required", "evidence_id"):
        if field in initial:
            updated[field] = initial[field]
    lookup = updated.get("locator_lookup") or {}
    if lookup.get("state") == "failed":
        lookup["records"] = copy.deepcopy(initial["locator_lookup"]["records"])
    return updated


def _check_full_names_supported(
    entry: dict[str, Any],
    record: dict[str, Any],
    original_codes: set[str],
) -> bool:
    if not (original_codes & {"AUTHOR_MISMATCH", "AUTHOR_GIVEN_NAME_VARIANT"}):
        return True
    src_authors = record.get("authors") or []
    for name in core.split_authors(str(entry.get("author") or "")):
        if name.lower() in {"others", "et al"}:
            continue
        parsed_in = core.parse_author(name)
        if parsed_in.given and len(parsed_in.given[0]) > 1:
            if not any(
                core.same_person(name, act)
                and core.parse_author(act).given
                and len(core.parse_author(act).given[0]) > 1
                for act in src_authors
            ):
                return False
    return True


def _apply_record_conflict_issues(
    assessed: dict[str, Any],
    record: dict[str, Any],
    *,
    identifier: str,
    lang: str,
) -> None:
    if record.get("metadata_conflicts"):
        msg = (
            "Page contains conflicting structured metadata; cannot confirm entry automatically."
            if lang == "en"
            else "同一页面存在冲突的结构化元数据，不能自动确认引用。"
        )
        assessed["issue_details"].append(
            {
                "code": "SOURCE_METADATA_CONFLICT",
                "field": "existence",
                "severity": "warning",
                "input_value": None,
                "source_value": record["metadata_conflicts"],
                "message": msg,
            }
        )
        assessed["issues"].append(msg)
        if assessed["status"] == "OK":
            assessed["status"] = "WARNING"

    if _document_version_conflict(record, identifier):
        msg = (
            "PDF URL, document header version, and cited arXiv version disagree."
            if lang == "en"
            else "官方 PDF 的地址、文档版本头或指定版本不一致，不能据此确认引用版本。"
        )
        assessed["issue_details"].append(
            {
                "code": "SOURCE_VERSION_CONFLICT",
                "field": "arxiv",
                "severity": "warning",
                "input_value": identifier,
                "source_value": record_arxiv_id(record),
                "message": msg,
            }
        )
        assessed["issues"].append(msg)
        if assessed["status"] == "OK":
            assessed["status"] = "WARNING"


def _evaluate_followup_record(
    entry: dict[str, Any],
    record: dict[str, Any],
    position: int,
    *,
    initial: dict[str, Any],
    original_codes: set[str],
    identifier: str,
    title: str,
    entry_doi: str,
    evidence_prefix: str | None,
    lang: str,
) -> dict[str, Any] | None:
    rec_title = str(record.get("title") or "")
    score = fuzz.token_sort_ratio(
        core.normalize_title(title),
        core.normalize_title(rec_title),
    )
    direct_source = bool(entry.get("url") and record.get("submitted_url") == entry.get("url"))
    rec_doi = core.normalize_doi(str(record.get("doi") or "")).lower()
    precise_source = (
        direct_source
        or bool(identifier and _record_matches_arxiv(record, identifier))
        or bool(entry_doi and rec_doi == entry_doi)
    )
    compact_match = (
        bool(core.normalize_title(title))
        and core.normalize_title(title).replace(" ", "")
        == core.normalize_title(rec_title).replace(" ", "")
    )
    if score < 88 and not precise_source and not compact_match:
        return None

    compared_rec = {
        **record,
        "doi": record.get("doi") or record.get("linked_registry_doi") or "",
    }
    comparison = core.compare_entry(
        entry,
        api_data=compared_rec,
        source=str(record.get("source") or "follow_up"),
        match_score=int(round(score)),
        lang=lang,
    )

    alternative = None
    year_str = str(entry.get("year") or "").strip()
    pub_dates = record.get("publication_dates") or {}
    matching_dates = [
        kind
        for kind, val in pub_dates.items()
        if kind in _PUBLICATION_DATE_KINDS
        and re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", str(val))
        and str(val)[:4] == year_str
    ]
    if matching_dates and comparison["checks"].get("year", {}).get("state") == "needs_review":
        alternative = core.compare_entry(
            entry,
            api_data={**compared_rec, "year": year_str},
            source=str(record.get("source") or "follow_up"),
            match_score=int(round(score)),
            lang=lang,
        )

    assessed = alternative or comparison
    _apply_record_conflict_issues(assessed, record, identifier=identifier, lang=lang)

    component = not precise_source and unrelated_component(str(entry.get("title") or ""), record)
    rejected_identity = not precise_source and distant_title_candidate(assessed, record)
    codes = {i["code"] for i in assessed.get("issue_details", [])}
    year_resolved = (
        assessed["checks"].get("authors", {}).get("state") == "matched"
        and assessed["checks"].get("title", {}).get("state") == "matched"
        and assessed["checks"].get("year", {}).get("state") == "matched"
    )

    prefix = (
        f"{evidence_prefix}:{entry['ID']}"
        if evidence_prefix
        else str(initial.get("evidence_id") or entry.get("ID", "ref"))
    )
    ev_id = f"{prefix}:follow-up-{position + 1}"
    full_names_supported = _check_full_names_supported(entry, record, original_codes)

    evidence_item = {
        "evidence_id": ev_id,
        "record": record,
        "comparison_status": assessed["status"],
        "issue_codes": sorted(codes),
        "matching_publication_dates": matching_dates,
        "checks": assessed["checks"],
        "issue_details": assessed["issue_details"],
        "submitted_source": direct_source,
        "full_names_supported": full_names_supported,
        "selection": (
            "rejected_component"
            if component
            else "rejected_year_author_conflict"
            if rejected_identity
            else "eligible"
        ),
        "date_interpretation": (
            "Alternate explicit publication date; original record year retained"
            if alternative
            else None
        ),
    }

    eligible = not (component or rejected_identity)
    matched_entry = (
        (candidate_identity(compared_rec, position), record)
        if eligible and assessed["status"] == "OK" and full_names_supported
        else None
    )
    return {
        "evidence": evidence_item,
        "eligible": eligible,
        "assessment": (assessed, ev_id, record),
        "full_names_supported": full_names_supported,
        "matched": matched_entry,
        "year_resolved": year_resolved,
    }


def _resolve_followup_constraints(
    initial: dict[str, Any],
    evidence: list[dict[str, Any]],
    matched: list[tuple[tuple[Any, ...], dict[str, Any]]],
    identities: set[tuple[Any, ...]],
    original_codes: set[str],
    resolved_codes: set[str],
    identifier: str,
) -> tuple[set[str], set[str], dict[str, Any]]:
    protected = {
        code
        for code in original_codes
        if "ARXIV" in code
        or "IDENTIFIER" in code
        or code in {"DOI_MISMATCH", "INPUT_YEAR_INVALID", "CANDIDATE_AMBIGUOUS", "RETRACTED"}
    }
    inherited_constraints = follow_up_constraints(initial)
    extra_constraints = set(inherited_constraints.get("issue_codes") or [])
    if len(identities) > 1:
        extra_constraints.add("CANDIDATE_AMBIGUOUS")

    if identifier and any(
        not item["record"].get("retained_initial_evidence")
        and _record_matches_arxiv(item["record"], identifier)
        and not _document_version_conflict(item["record"], identifier)
        for item in evidence
    ):
        confirmed = original_codes & {"ARXIV_UNVERIFIED"}
        protected.difference_update(confirmed)
        resolved_codes.update(confirmed)

    if identifier and matched:
        if not any(
            not rec.get("retained_initial_evidence") and _record_matches_arxiv(rec, identifier)
            for _, rec in matched
        ):
            extra_constraints.add("ARXIV_VERSION_CHOICE")
            protected.update(extra_constraints)

    for item in evidence:
        item_codes = set(item.get("issue_codes") or [])
        extra_constraints.update(item_codes & {"SOURCE_VERSION_CONFLICT"})
        if item.get("submitted_source"):
            extra_constraints.update(
                item_codes & {"TITLE_MISMATCH", "DOI_MISMATCH", "SOURCE_METADATA_CONFLICT"}
            )
    protected.update(extra_constraints)
    resolved_codes.difference_update(protected)
    return protected, extra_constraints, inherited_constraints


def _select_best_followup_assessment(
    assessments: list[tuple[dict[str, Any], str, dict[str, Any]]],
) -> tuple[dict[str, Any], str, dict[str, Any]] | None:
    if not assessments:
        return None
    return max(
        assessments,
        key=lambda item: (
            item[0]["status"] == "OK",
            item[0]["status"] != "ERROR",
            sum(
                item[0]["checks"].get(f, {}).get("state") == "matched"
                for f in ("title", "authors", "year")
            ),
            -len(item[0].get("issue_details", [])),
        ),
    )


def _compute_followup_outcome(
    initial: dict[str, Any],
    best: tuple[dict[str, Any], str, dict[str, Any]] | None,
    evidence: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    matched: list[tuple[tuple[Any, ...], dict[str, Any]]],
    identities: set[tuple[Any, ...]],
    original_codes: set[str],
    resolved_codes: set[str],
    protected: set[str],
    identifier: str,
    is_cancelled: Callable[[], bool],
    lang: str,
) -> tuple[str, str, set[str], set[str]]:
    new_codes: set[str] = set()
    field_improvement = False
    if best:
        comp, ev_id, _ = best
        best_full = next(
            (e["full_names_supported"] for e in evidence if e["evidence_id"] == ev_id),
            True,
        )
        best_codes = {i["code"] for i in comp.get("issue_details", [])}
        new_codes = best_codes - original_codes
        for issue in initial.get("issue_details", []):
            fld = issue.get("field")
            code = issue["code"]
            if (
                fld in comp.get("checks", {})
                and comp["checks"][fld].get("state") == "matched"
                and code not in best_codes
                and code not in protected
                and not code.startswith("INPUT_")
                and (fld != "authors" or best_full)
            ):
                resolved_codes.add(code)
        if comp["checks"].get("title", {}).get("state") == "matched":
            resolved_codes.update(original_codes & {"SOURCE_UNAVAILABLE", "SOURCE_NOT_FOUND"})
        field_improvement = any(
            chk.get("state") == "matched"
            and initial.get("checks", {}).get(fld, {}).get("state")
            in {"unverified", "source_missing", "mismatch", "needs_review"}
            for fld, chk in comp.get("checks", {}).items()
        )

    fresh_matching = any(
        not rec.get("retained_initial_evidence")
        and (not identifier or _record_matches_arxiv(rec, identifier))
        for _, rec in matched
    )

    if len(identities) == 1 and fresh_matching and not protected and not is_cancelled():
        outcome = "SUPPORTED"
        resolved_codes = set(original_codes)
        explanation = (
            "Follow-up source confirms submitted title, authors, and year; initial evidence retained."
            if lang == "en"
            else "新增来源支持提交的标题、作者和年份；初检记录与差异已保留，请按该来源核对引用版本。"
        )
    elif (resolved_codes & original_codes) or field_improvement:
        outcome = "PARTIALLY_SUPPORTED"
        explanation = (
            "Follow-up evidence supports some fields; remaining discrepancies or edition choices still need confirmation."
            if lang == "en"
            else "部分字段获得来源证据支持；其余缺失字段、差异或版本选择仍需确认。"
        )
    elif (
        not any(not item["record"].get("retained_initial_evidence") for item in evidence)
        and any(item.get("outcome") == "failed" for item in trace)
    ):
        outcome = "UNVERIFIED"
        explanation = (
            "Follow-up sources were rate-limited or unreachable; initial findings preserved."
            if lang == "en"
            else "补查来源受限或查询失败，保留初检结论，仍需复核。"
        )
    else:
        outcome = "NEEDS_REVIEW"
        explanation = (
            "Follow-up search did not find sufficient evidence to resolve discrepancies; manual review required."
            if lang == "en"
            else "补查尚未取得足以解释全部差异的证据，仍需人工复核。"
        )
    return outcome, explanation, resolved_codes, new_codes


def _build_followup_result(
    initial: dict[str, Any],
    *,
    outcome: str,
    explanation: str,
    original_codes: set[str],
    resolved_codes: set[str],
    extra_constraints: set[str],
    inherited_constraints: dict[str, Any],
    identities: set[tuple[Any, ...]],
    new_codes: set[str],
    field_support: dict[str, list[dict[str, Any]]],
    assessments: list[tuple[dict[str, Any], str, dict[str, Any]]],
    evidence: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    is_cancelled: Callable[[], bool],
) -> dict[str, Any]:
    options = [
        {
            "evidence_id": ev_id,
            "source": rec.get("source"),
            "title": rec.get("title"),
            "year": rec.get("year"),
            "url": rec.get("url"),
            "doi": rec.get("doi"),
            "venue": rec.get("venue") or "",
            "entry_type": rec.get("entry_type") or "",
            "author_count": len(rec.get("authors") or []),
            "comparison_status": comp["status"],
            "issue_codes": [i["code"] for i in comp.get("issue_details", [])],
        }
        for comp, ev_id, rec in assessments
    ]

    result = copy.deepcopy(initial)
    if extra_constraints:
        prior_identities = {
            tuple(x) for x in (inherited_constraints.get("candidate_identities") or [])
        }
        if "CANDIDATE_AMBIGUOUS" in extra_constraints:
            prior_identities.update(identities)
        result["follow_up_constraints"] = {
            "issue_codes": sorted(extra_constraints),
            "candidate_identities": [list(x) for x in sorted(prior_identities)],
        }

    result["follow_up"] = {
        "outcome": outcome,
        "explanation": explanation,
        "initial_status": initial.get("status", "UNVERIFIED"),
        "resolved_issue_codes": sorted(original_codes & resolved_codes),
        "remaining_issue_codes": sorted(
            (original_codes - resolved_codes) | extra_constraints | new_codes
        ),
        "new_issue_codes": sorted(new_codes),
        "field_support": field_support,
        "citation_options": options[:6],
        "citation_options_omitted": max(0, len(options) - 6),
        "evidence": evidence,
        "source_trace": trace,
        "completed": not is_cancelled(),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "input_changed": False,
        "claim_support_checked": False,
    }
    return result


def _review_reference_impl(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    cancelled: Callable[[], bool] | None = None,
    evidence_prefix: str | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    is_cancelled = cancelled or (lambda: False)
    if initial.get("manual_only"):
        return initial
    if initial.get("locator_lookup"):
        return _review_locator_retry(
            entry, initial, cancelled=cancelled, is_cancelled=is_cancelled, lang=lang
        )

    records, trace = _collect_followup_sources(
        entry, initial, cancelled=is_cancelled, lang=lang
    )

    evidence: list[dict[str, Any]] = []
    matched: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    assessments: list[tuple[dict[str, Any], str, dict[str, Any]]] = []
    field_support: dict[str, list[dict[str, Any]]] = {}

    original_codes = {i["code"] for i in initial.get("issue_details", [])}
    resolved_codes: set[str] = set()
    identifier = entry_arxiv_id(entry)
    title = str(entry.get("title") or "")
    entry_doi = core.normalize_doi(str(entry.get("doi") or "")).lower()

    for position, record in enumerate(records):
        evaluated = _evaluate_followup_record(
            entry,
            record,
            position,
            initial=initial,
            original_codes=original_codes,
            identifier=identifier,
            title=title,
            entry_doi=entry_doi,
            evidence_prefix=evidence_prefix,
            lang=lang,
        )
        if evaluated is None:
            continue
        if evaluated["year_resolved"]:
            resolved_codes.add("YEAR_DIFFERENCE")
        evidence.append(evaluated["evidence"])
        if not evaluated["eligible"]:
            continue
        assessed, ev_id, rec = evaluated["assessment"]
        assessments.append((assessed, ev_id, rec))
        full_ok = evaluated["full_names_supported"]
        for field_name, chk in assessed.get("checks", {}).items():
            if chk.get("state") == "matched" and (field_name != "authors" or full_ok):
                field_support.setdefault(field_name, []).append(
                    {
                        "evidence_id": ev_id,
                        "source_value": chk.get("source_value"),
                        "retained_initial_evidence": bool(rec.get("retained_initial_evidence")),
                    }
                )
        if evaluated["matched"] is not None:
            matched.append(evaluated["matched"])

    identities = {ident for ident, _ in matched}
    protected, extra_constraints, inherited_constraints = _resolve_followup_constraints(
        initial, evidence, matched, identities, original_codes, resolved_codes, identifier
    )
    best = _select_best_followup_assessment(assessments)
    outcome, explanation, resolved_codes, new_codes = _compute_followup_outcome(
        initial,
        best,
        evidence,
        trace,
        matched,
        identities,
        original_codes,
        resolved_codes,
        protected,
        identifier,
        is_cancelled,
        lang,
    )
    return _build_followup_result(
        initial,
        outcome=outcome,
        explanation=explanation,
        original_codes=original_codes,
        resolved_codes=resolved_codes,
        extra_constraints=extra_constraints,
        inherited_constraints=inherited_constraints,
        identities=identities,
        new_codes=new_codes,
        field_support=field_support,
        assessments=assessments,
        evidence=evidence,
        trace=trace,
        is_cancelled=is_cancelled,
    )


def review_reference(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    cancelled: Callable[[], bool] | None = None,
    evidence_prefix: str | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    """Run evidence-based second-pass follow-up verification on an unresolved entry."""
    if sources.current_runtime() is None:
        with sources.use_runtime(sources.Runtime()):
            return _review_reference_impl(
                entry,
                initial,
                cancelled=cancelled,
                evidence_prefix=evidence_prefix,
                lang=lang,
            )
    return _review_reference_impl(
        entry,
        initial,
        cancelled=cancelled,
        evidence_prefix=evidence_prefix,
        lang=lang,
    )


__all__ = [
    "PERSISTENT_CONSTRAINTS",
    "follow_up_constraints",
    "needs_follow_up",
    "review_reference",
    "unverified_follow_up",
]
