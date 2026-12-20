"""Conservative identity corroboration for Crossref and OpenReview conference records."""

from __future__ import annotations

import re
from typing import Any

from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi

# These are formal main-conference proceedings names, with explicit year/volume
# mappings. A generic venue similarity or a substring match is insufficient.
_CROSSREF_VENUES = {
    "cvpr": r"{year} ieee(?:/cvf)? conference on computer vision and pattern recognition(?: \(cvpr\))?",
    "iccv": r"{year} ieee(?:/cvf)? international conference on computer vision(?: \(iccv\))?",
    "emnlp": r"proceedings of the {year} conference on empirical methods in natural language processing",
}
_FORMAL_PRESENTATION = r"poster|oral|spotlight|accept|accepted|main"
_OPENREVIEW_FORUM = re.compile(r"https://openreview\.net/forum\?id=([A-Za-z0-9_-]+)")
_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s<>]+")
_PREPRINT_PREFIXES = (
    "10.48550/", "10.1101/", "10.21203/", "10.20944/", "10.31219/",
    "10.2139/", "10.26434/", "10.22541/", "10.5281/zenodo.",
)
_CONFLICT_FIELDS = (
    "retracted", "retraction_notice", "withdrawn", "rejected", "submission_only",
    "metadata_conflicts", "version_conflicts", "identifier_conflicts",
    "metadata_conflict", "version_conflict", "identifier_conflict", "status_conflict",
    "authors_truncated", "author_list_truncated", "authors_incomplete",
    "incomplete_author_list", "author_list_incomplete", "arxiv_id", "eprint",
    "archiveprefix", "archivePrefix", "pmid", "pmcid", "isbn",
    "openalex_id", "semantic_scholar_id", "dblp_id", "external_ids", "identifiers",
)


def _strict_text(value: Any) -> str:
    """Normalize case and whitespace only; keep punctuation and mathematical symbols."""
    return " ".join(value.lower().split()) if isinstance(value, str) else ""


def _full_name(name: str) -> bool:
    parts = name.split()
    if len(parts) < 2 or name in {"et al", "et al.", "and others"}:
        return False
    if any(part in {"anonymous", "unknown", "others", "et", "al."} for part in parts):
        return False
    # Require substantially spelled out given and family names; allow middle
    # initials and accents but no author-list placeholder or initials-only name.
    return (
        all(re.fullmatch(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*\.?", part) for part in parts)
        and sum(character.isalpha() for character in parts[0]) >= 2
        and sum(character.isalpha() for character in parts[-1]) >= 2
    )


def _complete_authors(record: dict[str, Any]) -> tuple[str, ...]:
    raw = record.get("authors")
    if not isinstance(raw, list):
        return ()
    authors = tuple(_strict_text(name) for name in raw)
    if len(authors) < 2 or len(set(authors)) != len(authors) or not all(map(_full_name, authors)):
        return ()
    structured = record.get("author_names")
    if structured is not None:
        if not isinstance(structured, list) or len(structured) != len(authors):
            return ()
        for author, name in zip(authors, structured, strict=True):
            if not isinstance(name, dict):
                return ()
            given, family = _strict_text(name.get("given")), _strict_text(name.get("family"))
            if not given or not family or f"{given} {family}" != author:
                return ()
    return authors


def _crossref_venue(record: dict[str, Any], year: str) -> str:
    venue = _strict_text(record.get("venue"))
    # Advances in Neural Information Processing Systems volume 1 was 1988.
    volume = int(year) - 1987
    if volume > 0 and venue == f"advances in neural information processing systems {volume}":
        return "neurips"
    for acronym, pattern in _CROSSREF_VENUES.items():
        if re.fullmatch(pattern.format(year=year), venue):
            return acronym
    return ""


def _formal_openreview(record: dict[str, Any], conference: str, year: str) -> bool:
    if record.get("entry_type") != "inproceedings" or record.get("submission_only") is not False:
        return False
    raw_venue = _strict_text(record.get("openreview_venue"))
    if raw_venue != _strict_text(record.get("venue")):
        return False
    route = record.get("metadata_route")
    if route == "dblp_via_openreview":
        # This is an independent bibliographic index record, not acceptance
        # metadata inferred from an OpenReview submission invitation.
        presentation = rf"(?: (?:{_FORMAL_PRESENTATION}))?"
    elif route in {"openreview_v1", "openreview_v2"}:
        # A bare venue can be synthesized from an invitation by the adapter.
        # Require a formal-track or acceptance marker for a native note.
        presentation = rf" (?:{_FORMAL_PRESENTATION})"
    else:
        return False
    return bool(re.fullmatch(rf"{conference} {year}{presentation}", raw_venue))


def _unconflicted(record: dict[str, Any], doi: str, year: str) -> bool:
    if (
        record.get("retracted") is not False
        or any(record.get(field) for field in _CONFLICT_FIELDS)
        or extract_arxiv_id(record)
    ):
        return False
    if any(
        field in record and record[field] is not True
        for field in ("authors_complete", "authors_complete_in_record")
    ):
        return False
    for field in ("status", "decision"):
        raw_value = record.get(field)
        if raw_value is not None and not isinstance(raw_value, str):
            return False
        value = _strict_text(raw_value)
        if value and value not in {
            "ok", "published", "accepted", "accept", "main", "poster", "oral", "spotlight",
        }:
            return False
    for field in ("doi", "linked_registry_doi"):
        if record.get(field) and normalize_doi(record[field]).lower() != doi:
            return False
    dates = record.get("publication_dates")
    if dates:
        if not isinstance(dates, dict) or any(
            not re.fullmatch(rf"{year}(?:-\d{{2}}(?:-\d{{2}})?)?", str(value))
            for value in dates.values()
        ):
            return False
    return True


def corroborating_conference_records(records: list[dict]) -> bool:
    """Return whether every record supports one strictly matched conference DOI.

    This deliberately supports only explicit proceedings and main-conference
    records. An ambiguous alternative, missing formal status or author list,
    or conflicting identifier keeps the original ambiguity.
    """
    if len(records) < 2 or any(not isinstance(record, dict) for record in records):
        return False
    crossrefs = [record for record in records if record.get("source") == "crossref"]
    openreviews = [record for record in records if record.get("source") == "openreview_title"]
    if len(crossrefs) != 1 or len(openreviews) != len(records) - 1:
        return False
    crossref = crossrefs[0]
    doi = normalize_doi(crossref.get("doi", "")).lower()
    year = crossref.get("year")
    if (
        not _DOI_RE.fullmatch(doi)
        or doi.startswith(_PREPRINT_PREFIXES)
        or crossref.get("crossref_type") != "proceedings-article"
        or crossref.get("entry_type") != "inproceedings"
        or not isinstance(year, str)
        or not re.fullmatch(r"(?:19|20)\d{2}", year)
    ):
        return False
    if any(
        crossref.get(field) and normalize_doi(crossref[field]).lower() != doi
        for field in ("raw_id", "url")
    ):
        return False
    title = _strict_text(crossref.get("title"))
    authors = _complete_authors(crossref)
    conference = _crossref_venue(crossref, year)
    if not title or not authors or not conference:
        return False

    forums: set[str] = set()
    for record in records:
        if (
            _strict_text(record.get("title")) != title
            or _complete_authors(record) != authors
            or record.get("year") != year
            or not _unconflicted(record, doi, year)
        ):
            return False
        if record is crossref:
            continue
        forum = _OPENREVIEW_FORUM.fullmatch(str(record.get("url") or ""))
        if (
            not forum
            or forum[1] in forums
            or (record.get("raw_id") and record["raw_id"] != forum[1])
            or not _formal_openreview(record, conference, year)
        ):
            return False
        forums.add(forum[1])
    return True
