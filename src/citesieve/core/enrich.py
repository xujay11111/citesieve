"""Safe, evidence-backed BibTeX auto-enrichment planner compatible with bib_patch."""

from __future__ import annotations

import re
from typing import Any

from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi
from citesieve.core.compare.venues import canonical_venue_display
from citesieve.core.risk import IDENTIFIER_ROUTES, assess_risk
from citesieve.i18n import normalize_lang

_DISQUALIFYING_CODES = frozenset(
    {
        "RETRACTED",
        "CANDIDATE_AMBIGUOUS",
        "AUTHOR_MISMATCH",
        "EDITOR_MISMATCH",
        "AUTHOR_ORDER_VARIANT",
        "TITLE_MINOR_DIFFERENCE",
        "TITLE_MISMATCH",
        "DOI_MISMATCH",
        "ARXIV_MISMATCH",
        "ARXIV_NOT_FOUND",
    }
)

_CONFERENCE_ENTRY_TYPES = frozenset({"inproceedings", "conference", "incollection", "proceedings"})
_NON_JOURNAL_ENTRY_TYPES = frozenset(
    {"misc", "software", "online", "webpage", "electronic", "dataset", "unpublished"}
)
_CONFERENCE_API_TYPES = frozenset({"proceedings-article", "conference-paper", "inproceedings", "conference"})
_ARXIV_VERSION_SUFFIX_RE = re.compile(r"v[1-9]\d*$", re.I)
_PREPRINT_OR_HOSTING_RE = re.compile(
    r"^(?:"
    r"arxiv(?:\.org)?(?:\s*:\s*\S+|\s+preprint(?:\s+arxiv\s*:\s*\S+)?)?"
    r"|corr(?:\s+abs/\S+)?"
    r"|hugging\s*face(?:\s+(?:hub|models?|datasets?|spaces?))?"
    r"|github(?:\.com)?(?:\s+(?:repository|repo|pages|releases?))?"
    r"|gitlab(?:\.com)?(?:\s+(?:repository|repo))?"
    r"|zenodo(?:\.org)?"
    r"|osf(?:\.io)?(?:\s+(?:preprints?|registries|home))?"
    r"|open\s+science\s+framework"
    r"|biorxiv|medrxiv|chemrxiv|psyarxiv|socarxiv|techrxiv|eartharxiv|engrxiv"
    r"|ssrn(?:\s+electronic\s+journal)?"
    r"|research\s+square|preprints(?:\.org)?|figshare|dryad|kaggle"
    r")$",
    re.I,
)
_CONFERENCE_VENUE_RE = re.compile(
    r"\b(?:proceedings|proc\.?|conference|conf\.?|symposium|workshop|"
    r"neurips|nips|iclr|icml|cvpr|iccv|eccv|wacv|bmvc|accv|"
    r"acl|emnlp|naacl|eacl|coling|lrec|aaai|ijcai|aistats|uai|colt|colm|"
    r"rss|icra|iros|corl|kdd|www|sigir|wsdm|cikm|recsys|chi|uist|cscw|"
    r"sigmod|icde|osdi|sosp|nsdi|eurosys|atc|asplos|isca|micro|hpca|"
    r"sigcomm|mobicom|ccs|usenix|ndss|popl|pldi|oopsla|icse|fse|stoc|focs|soda|miccai|ismb)\b",
    re.I,
)
_ADDITIVE_FIELDS: tuple[str, ...] = ("pages", "volume", "number", "publisher")
_VALID_VENUE_STYLES = frozenset({"preserve", "short", "full"})

_MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "add_field": "从已验证来源（{source}）补全缺失字段 `{field}`",
        "venue_style": "按 `{style}` 风格规范发表场所 `{field}`",
    },
    "en": {
        "add_field": "Add missing `{field}` from verified source ({source})",
        "venue_style": "Normalize `{field}` to canonical `{style}` venue style",
    },
}


def _msg(key: str, lang: str, **kwargs: Any) -> str:
    resolved = normalize_lang(lang)
    template = _MESSAGES.get(resolved, _MESSAGES["zh"]).get(key, key)
    return template.format(**kwargs) if kwargs else template


def _is_eligible(entry: dict[str, Any], result: dict[str, Any] | None, lang: str) -> bool:
    if not isinstance(result, dict):
        return False
    if str(entry.get("ENTRYTYPE") or "").casefold() == "xdata":
        return False
    if str(result.get("status") or "") not in {"OK", "WARNING"}:
        return False
    if bool(result.get("retracted")):
        return False
    issue_details = [
        item for item in (result.get("issue_details") or []) if isinstance(item, dict)
    ]
    codes = {str(item.get("code")) for item in issue_details if item.get("code")}
    if codes & _DISQUALIFYING_CODES:
        return False
    if any(
        item.get("code") == "YEAR_DIFFERENCE" and not item.get("benign_preprint_year_drift")
        for item in issue_details
    ):
        return False
    risk = result.get("hallucination_risk") or assess_risk(result, lang=lang)
    if str(risk.get("level") or "") not in {"none", "low"}:
        return False
    if (result.get("checks") or {}).get("title", {}).get("state") != "matched":
        return False
    api_data = result.get("api_data")
    return isinstance(api_data, dict) and bool(api_data)


def _has_verified_author_or_id_match(result: dict[str, Any]) -> bool:
    """Require verified author/editor match or verified identifier match before adding doi/eprint."""
    checks = result.get("checks") or {}
    authors_state = str((checks.get("authors") or {}).get("state") or "")
    editors_state = str((checks.get("editors") or {}).get("state") or "")
    id_state = str((checks.get("identifier") or {}).get("state") or "")
    if authors_state == "matched" or editors_state == "matched":
        return True
    if id_state == "matched" and authors_state != "mismatch":
        return True
    trace = result.get("source_trace") or []
    via_id_trace = any(
        isinstance(item, dict)
        and item.get("source") in IDENTIFIER_ROUTES
        and item.get("outcome") == "found"
        for item in trace
    )
    via_id_source = not trace and str(result.get("source") or "") in IDENTIFIER_ROUTES
    return (via_id_trace or via_id_source) and authors_state not in {
        "mismatch",
        "source_missing",
        "needs_review",
    }


def _source_urls(api_data: dict[str, Any], api_doi: str) -> list[str]:
    urls: list[str] = []
    raw_url = str(api_data.get("url") or "").strip()
    if raw_url.startswith(("http://", "https://")):
        urls.append(raw_url)
    if api_doi:
        doi_url = f"https://doi.org/{api_doi}"
        if doi_url not in urls:
            urls.append(doi_url)
    return urls


def _clean_arxiv_eprint(raw_id: str) -> str:
    """Strip trailing arXiv version suffixes (e.g. '2507.18546v1' -> '2507.18546')."""
    cleaned = (raw_id or "").strip()
    return _ARXIV_VERSION_SUFFIX_RE.sub("", cleaned) if cleaned else ""


def _is_preprint_or_hosting_venue(venue: str) -> bool:
    """Return True when `venue` is a preprint server or code/dataset hosting platform."""
    cleaned = re.sub(r"\s+", " ", (venue or "").strip())
    if not cleaned:
        return False
    without_paren = re.sub(r"\s*\([^)]*\)\s*$", "", cleaned).strip()
    return bool(
        _PREPRINT_OR_HOSTING_RE.fullmatch(cleaned)
        or (without_paren and _PREPRINT_OR_HOSTING_RE.fullmatch(without_paren))
    )


def _target_venue_field(entry: dict[str, Any], api_data: dict[str, Any], venue_text: str) -> str:
    if str(entry.get("booktitle") or "").strip():
        return "booktitle"
    if str(entry.get("journal") or "").strip():
        return "journal"
    entry_type = str(entry.get("ENTRYTYPE") or "").casefold()
    api_type = str(api_data.get("entry_type") or "").casefold()
    if (
        entry_type in _CONFERENCE_ENTRY_TYPES
        or api_type in _CONFERENCE_API_TYPES
        or bool(_CONFERENCE_VENUE_RE.search(venue_text))
    ):
        return "booktitle"
    return "journal"


def _make_change(
    *,
    key: str,
    field: str,
    old_value: str,
    new_value: str,
    reason: str,
    evidence_ids: list[str],
    source_urls: list[str],
) -> dict[str, Any]:
    return {
        "key": key,
        "field": field,
        "from": old_value,
        "to": new_value,
        "fields": {field: new_value},
        "reason": reason,
        "evidence_ids": list(evidence_ids),
        "source_urls": list(source_urls),
    }


def _plan_entry_changes(
    entry: dict[str, Any],
    result: dict[str, Any],
    *,
    venue_style: str,
    lang: str,
) -> list[dict[str, Any]]:
    key = str(entry.get("ID") or result.get("key") or "").strip()
    if not key:
        return []
    api_data = result["api_data"]
    source_name = str(result.get("source") or api_data.get("source") or "verified")
    api_doi = normalize_doi(str(api_data.get("doi") or ""))
    evidence_ids = [str(result["evidence_id"])] if result.get("evidence_id") else []
    urls = _source_urls(api_data, api_doi)
    changes: list[dict[str, Any]] = []

    def add_missing(field: str, value: str) -> None:
        changes.append(
            _make_change(
                key=key,
                field=field,
                old_value="",
                new_value=value,
                reason=_msg("add_field", lang, source=source_name, field=field),
                evidence_ids=evidence_ids,
                source_urls=urls,
            )
        )

    can_add_identifier = _has_verified_author_or_id_match(result)

    # 1. Missing DOI
    if can_add_identifier and not str(entry.get("doi") or "").strip() and api_doi:
        add_missing("doi", api_doi)

    # 2. Missing arXiv eprint (+ archiveprefix), normalized without version suffix
    api_arxiv = _clean_arxiv_eprint(extract_arxiv_id(api_data))
    existing_eprint = str(entry.get("eprint") or "").strip()
    existing_archive_prefix = str(
        entry.get("archiveprefix") or entry.get("archivePrefix") or ""
    ).strip()
    if can_add_identifier and not existing_eprint and api_arxiv:
        add_missing("eprint", api_arxiv)
        if not existing_archive_prefix:
            add_missing("archiveprefix", "arXiv")
    elif can_add_identifier and existing_eprint and not existing_archive_prefix and api_arxiv:
        if _clean_arxiv_eprint(extract_arxiv_id(existing_eprint)) == api_arxiv:
            add_missing("archiveprefix", "arXiv")

    # 3. Missing bibliographic edition fields (pages, volume, number, publisher)
    for field in _ADDITIVE_FIELDS:
        if not str(entry.get(field) or "").strip():
            raw_val = str(api_data.get(field) or "").strip()
            if raw_val:
                add_missing(field, raw_val)

    # 4. Venue backfill or style normalization (preserve / short / full)
    entry_type = str(entry.get("ENTRYTYPE") or "").casefold()
    existing_booktitle = str(entry.get("booktitle") or "").strip()
    existing_journal = str(entry.get("journal") or "").strip()
    existing_venue = existing_booktitle or existing_journal
    api_venue = str(api_data.get("venue") or "").strip()
    if api_venue.casefold() == "web page" or (
        entry_type in _NON_JOURNAL_ENTRY_TYPES and _is_preprint_or_hosting_venue(api_venue)
    ):
        api_venue = ""

    if not existing_venue and api_venue:
        target_field = _target_venue_field(entry, api_data, api_venue)
        formatted = canonical_venue_display(api_venue, style=venue_style)
        if formatted:
            add_missing(target_field, formatted)
    elif existing_venue and venue_style in {"short", "full"}:
        target_field = "booktitle" if existing_booktitle else "journal"
        formatted = canonical_venue_display(existing_venue, style=venue_style)
        if formatted and formatted != existing_venue:
            changes.append(
                _make_change(
                    key=key,
                    field=target_field,
                    old_value=existing_venue,
                    new_value=formatted,
                    reason=_msg("venue_style", lang, style=venue_style, field=target_field),
                    evidence_ids=evidence_ids,
                    source_urls=urls,
                )
            )
    return changes


def plan_enrichment_changes(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    venue_style: str = "preserve",
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Plan safe, additive BibTeX enrichment changes for high-confidence verified entries.

    Returns per-field change dicts directly compatible with `project.bib_patch.build_bib_patch`
    (each carrying `key`, `field`, `from`, `to`, `fields`, `reason`, `evidence_ids`, `source_urls`).
    """
    resolved_lang = normalize_lang(lang)
    style = (venue_style or "preserve").strip().lower()
    if style not in _VALID_VENUE_STYLES:
        raise ValueError(f"Unsupported venue_style: {venue_style!r}; expected preserve|short|full")

    result_by_key = {
        str(r.get("key") or ""): r
        for r in (results or [])
        if isinstance(r, dict) and r.get("key")
    }
    planned: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("ID") or "").strip()
        if not key:
            continue
        res = result_by_key.get(key)
        if not _is_eligible(entry, res, resolved_lang):
            continue
        assert res is not None
        planned.extend(_plan_entry_changes(entry, res, venue_style=style, lang=resolved_lang))
    return planned


__all__ = ["plan_enrichment_changes"]
