"""Conservative identity corroboration across scholarly conference and preprint records."""

from __future__ import annotations

import re
from typing import Any

from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi
from citesieve.core.compare.title import normalize_title
from citesieve.core.compare.venues import _resolve_canonical_venue, _track_qualifiers
from citesieve.core.names import normalize_name, parse_author, same_person

_COVERED_CONFERENCES: frozenset[str] = frozenset(
    {
        "neurips",
        "cvpr",
        "iccv",
        "emnlp",
        "iclr",
        "icml",
        "acl",
        "naacl",
        "eacl",
        "aaai",
        "eccv",
        "kdd",
        "colm",
        "siggraph",
    }
)

_CROSSREF_SOURCES = frozenset({"crossref", "crossref_title", "crossref_follow_up"})
_OPENALEX_SOURCES = frozenset({"openalex", "openalex_title"})
_OPENREVIEW_SOURCES = frozenset({"openreview", "openreview_title"})
_DBLP_SOURCES = frozenset({"dblp", "dblp_title"})
_ACL_SOURCES = frozenset({"acl_anthology", "acl_anthology_title"})
_ARXIV_SOURCES = frozenset({"arxiv", "arxiv_title"})
_SUPPORTED_SOURCES = (
    _CROSSREF_SOURCES
    | _OPENALEX_SOURCES
    | _OPENREVIEW_SOURCES
    | _DBLP_SOURCES
    | _ACL_SOURCES
    | _ARXIV_SOURCES
)

_FORMAL_PRESENTATION = r"poster|oral|spotlight|accept|accepted|main"
_OPENREVIEW_FORUM = re.compile(r"https://openreview\.net/forum\?id=([A-Za-z0-9_-]+)")
_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s<>]+")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_NEURIPS_VOLUME_RE = re.compile(r"^advances in neural information processing systems (\d+)$")
_EMBEDDED_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_REJECTED_VENUE_MARKER_RE = re.compile(
    r"\b(?:withdrawn|rejected|desk\s+reject(?:ed)?|submitted\s+to)\b", re.I
)

_PREPRINT_PREFIXES = (
    "10.48550/",
    "10.1101/",
    "10.21203/",
    "10.20944/",
    "10.31219/",
    "10.2139/",
    "10.26434/",
    "10.22541/",
    "10.5281/zenodo.",
)

_HARD_CONFLICT_FIELDS = (
    "retraction_notice",
    "withdrawn",
    "rejected",
    "submission_only",
    "metadata_conflicts",
    "version_conflicts",
    "identifier_conflicts",
    "metadata_conflict",
    "version_conflict",
    "identifier_conflict",
    "status_conflict",
    "authors_truncated",
    "author_list_truncated",
    "authors_incomplete",
    "incomplete_author_list",
    "author_list_incomplete",
)

_EXTRA_ID_FIELDS = ("pmid", "pmcid", "isbn")
_PLACEHOLDER_AUTHOR_TOKENS = frozenset({"anonymous", "unknown", "others", "et", "al", "al."})


def _strict_text(value: Any) -> str:
    """Normalize case and whitespace only."""
    return " ".join(value.lower().split()) if isinstance(value, str) else ""


def _valid_year(value: Any) -> str:
    return value if isinstance(value, str) and _YEAR_RE.fullmatch(value) else ""


def _versionless_arxiv(value: str) -> str:
    return re.sub(r"v\d+$", "", value.strip()).casefold() if value else ""


def _valid_author_entry(name: str) -> bool:
    stripped = _strict_text(name)
    if not stripped or stripped in {"et al", "et al.", "and others"}:
        return False
    parts = stripped.split()
    if any(part in _PLACEHOLDER_AUTHOR_TOKENS for part in parts):
        return False
    parsed = parse_author(name)
    if parsed.is_collective or not parsed.family or not parsed.given:
        return False
    family_alpha = sum(ch.isalpha() for ch in parsed.family)
    given_alpha = sum(ch.isalpha() for tok in parsed.given for ch in tok)
    return family_alpha >= 2 and given_alpha >= 1


def _has_full_given_name(name: str) -> bool:
    parsed = parse_author(name)
    return any(sum(ch.isalpha() for ch in tok) >= 2 for tok in parsed.given)


def _extract_authors(record: dict[str, Any]) -> list[str]:
    raw = record.get("authors")
    if not isinstance(raw, list) or not raw:
        return []
    authors: list[str] = []
    seen_norm: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or not _valid_author_entry(item):
            return []
        norm = normalize_name(item)
        if not norm or norm in seen_norm:
            return []
        seen_norm.add(norm)
        authors.append(item.strip())

    structured = record.get("author_names")
    if structured is not None:
        if not isinstance(structured, list) or len(structured) != len(authors):
            return []
        for author, name in zip(authors, structured, strict=True):
            if not isinstance(name, dict):
                return []
            given, family = _strict_text(name.get("given")), _strict_text(name.get("family"))
            if not given or not family:
                return []
            if not same_person(author, f"{given} {family}"):
                return []
    return authors


def _authors_corroborate(author_lists: list[list[str]]) -> bool:
    if not author_lists or any(not lst for lst in author_lists):
        return False
    count = len(author_lists[0])
    if any(len(lst) != count for lst in author_lists):
        return False
    for pos in range(count):
        names_at_pos = [lst[pos] for lst in author_lists]
        # At least one corroborating record must spell out the given name so
        # initials-only pairs ("A. García" / "A. García") remain ambiguous.
        if not any(_has_full_given_name(name) for name in names_at_pos):
            return False
        anchor = names_at_pos[0]
        if any(not same_person(anchor, other) for other in names_at_pos[1:]):
            return False
    return True


def _resolve_covered_conference(venue: Any, year: str) -> str:
    text = _strict_text(venue)
    if not text:
        return ""
    if _REJECTED_VENUE_MARKER_RE.search(text) or _track_qualifiers(normalize_title(text)):
        return ""

    # Preserve strict NeurIPS volume-to-year consistency (volume 1 = 1988).
    neurips_vol = _NEURIPS_VOLUME_RE.fullmatch(text)
    if neurips_vol:
        expected_volume = int(year) - 1987
        return "neurips" if expected_volume > 0 and int(neurips_vol.group(1)) == expected_volume else ""

    embedded_years = _EMBEDDED_YEAR_RE.findall(text)
    if embedded_years and any(y != year for y in embedded_years):
        return ""

    canon = _resolve_canonical_venue(text)
    if canon in _COVERED_CONFERENCES:
        return canon
    return ""


def _openreview_conference(record: dict[str, Any], year: str) -> str:
    if record.get("entry_type") != "inproceedings" or record.get("submission_only") is not False:
        return ""
    raw_venue = _strict_text(record.get("openreview_venue"))
    if raw_venue != _strict_text(record.get("venue")) or not raw_venue:
        return ""
    if _REJECTED_VENUE_MARKER_RE.search(raw_venue) or _track_qualifiers(normalize_title(raw_venue)):
        return ""

    route = record.get("metadata_route")
    if route == "dblp_via_openreview":
        presentation = rf"(?: (?:{_FORMAL_PRESENTATION}))?"
    elif route in {"openreview_v1", "openreview_v2"}:
        presentation = rf" (?:{_FORMAL_PRESENTATION})"
    else:
        return ""

    year_pat = rf"(?:{re.escape(year)}|{re.escape(year[-2:])})"
    for conf in _COVERED_CONFERENCES:
        if re.fullmatch(rf"{re.escape(conf)} {year_pat}{presentation}", raw_venue):
            return conf
    return ""


def _record_unconflicted(record: dict[str, Any], year: str, *, is_arxiv: bool) -> bool:
    if record.get("retracted") is not False:
        return False
    if any(record.get(field) for field in _HARD_CONFLICT_FIELDS):
        return False
    if any(record.get(field) for field in _EXTRA_ID_FIELDS):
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
            "ok",
            "published",
            "accepted",
            "accept",
            "main",
            "poster",
            "oral",
            "spotlight",
        }:
            return False

    dates = record.get("publication_dates")
    if dates:
        if not isinstance(dates, dict) or any(
            not re.fullmatch(rf"{re.escape(year)}(?:-\d{{2}}(?:-\d{{2}})?)?", str(value))
            for value in dates.values()
        ):
            return False

    if not is_arxiv:
        for field in ("doi", "linked_registry_doi"):
            raw_doi = record.get(field)
            if raw_doi:
                norm = normalize_doi(str(raw_doi)).lower()
                if not _DOI_RE.fullmatch(norm) or norm.startswith(_PREPRINT_PREFIXES):
                    return False
    return True


def _validate_crossref(record: dict[str, Any], year: str) -> tuple[str, str]:
    """Validate Crossref conference proceedings record; return (conference, doi) or ('', '')."""
    doi = normalize_doi(str(record.get("doi") or "")).lower()
    if (
        not _DOI_RE.fullmatch(doi)
        or doi.startswith(_PREPRINT_PREFIXES)
        or record.get("crossref_type") != "proceedings-article"
        or record.get("entry_type") != "inproceedings"
    ):
        return "", ""
    if any(
        record.get(field) and normalize_doi(str(record[field])).lower() != doi
        for field in ("raw_id", "url")
    ):
        return "", ""
    conference = _resolve_covered_conference(record.get("venue"), year)
    return (conference, doi) if conference else ("", "")


def corroborating_conference_records(records: list[dict]) -> bool:
    """Return whether every record corroborates the exact same conference work.

    Supports Crossref, OpenAlex, OpenReview, DBLP, ACL Anthology, and arXiv
    (allowing benign ±1y preprint drift for arXiv against a formal published
    record), requiring identical normalized titles, compatible authors (with
    consistent initials and single-author support), and zero metadata/ID conflicts.
    """
    if len(records) < 2 or any(not isinstance(record, dict) for record in records):
        return False

    sources = [str(record.get("source") or "") for record in records]
    if any(src not in _SUPPORTED_SOURCES for src in sources):
        return False

    has_arxiv = any(src in _ARXIV_SOURCES for src in sources)
    formal_records = [rec for rec in records if str(rec.get("source") or "") not in _ARXIV_SOURCES]
    arxiv_records = [rec for rec in records if str(rec.get("source") or "") in _ARXIV_SOURCES]
    if not formal_records:
        return False

    crossrefs = [rec for rec in formal_records if str(rec.get("source") or "") in _CROSSREF_SOURCES]
    if len(crossrefs) > 1:
        return False

    # Strict normalized title match across every record.
    titles = [normalize_title(str(rec.get("title") or "")) for rec in records]
    if not titles[0] or any(t != titles[0] for t in titles):
        return False

    # Compatible ordered authors (supporting single-author works & consistent initials).
    author_lists = [_extract_authors(rec) for rec in records]
    if not _authors_corroborate(author_lists):
        return False

    # Every formal record must agree on year, conference (when stated), and non-preprint DOI.
    formal_years = {_valid_year(rec.get("year")) for rec in formal_records}
    if "" in formal_years or len(formal_years) != 1:
        return False
    formal_year = next(iter(formal_years))

    formal_dois: set[str] = set()
    conferences: set[str] = set()
    openreview_forums: set[str] = set()
    seen_arxiv_ids: set[str] = set()
    seen_formal_keys: set[tuple[str, str]] = set()

    for rec in formal_records:
        src = str(rec.get("source") or "")
        if not _record_unconflicted(rec, formal_year, is_arxiv=False):
            return False
        # Without an arXiv record in the group, reject uncorroborated arXiv IDs on formal records.
        if not has_arxiv and (rec.get("arxiv_id") or rec.get("eprint") or extract_arxiv_id(rec)):
            return False

        for field in ("doi", "linked_registry_doi"):
            if rec.get(field):
                formal_dois.add(normalize_doi(str(rec[field])).lower())

        if src in _CROSSREF_SOURCES:
            conf, doi = _validate_crossref(rec, formal_year)
            if not conf or not doi:
                return False
            conferences.add(conf)
            formal_dois.add(doi)
        elif src in _OPENREVIEW_SOURCES:
            forum = _OPENREVIEW_FORUM.fullmatch(str(rec.get("url") or ""))
            if (
                not forum
                or forum[1] in openreview_forums
                or (rec.get("raw_id") and rec["raw_id"] != forum[1])
            ):
                return False
            openreview_forums.add(forum[1])
            conf = _openreview_conference(rec, formal_year)
            if not conf:
                return False
            conferences.add(conf)
        elif src in _OPENALEX_SOURCES:
            raw_venue = _strict_text(rec.get("venue"))
            if raw_venue:
                conf = _resolve_covered_conference(raw_venue, formal_year)
                if not conf:
                    return False
                conferences.add(conf)
            elif not rec.get("doi"):
                return False
            key_id = normalize_doi(str(rec.get("doi") or "")).lower() or str(rec.get("url") or "")
            if key_id and (src, key_id) in seen_formal_keys:
                return False
            if key_id:
                seen_formal_keys.add((src, key_id))
        elif src in _DBLP_SOURCES:
            if rec.get("entry_type") not in {"inproceedings", "proceedings", None, ""}:
                return False
            conf = _resolve_covered_conference(rec.get("venue"), formal_year)
            if not conf:
                return False
            conferences.add(conf)
            key_id = str(rec.get("dblp_id") or rec.get("url") or rec.get("doi") or "")
            if key_id and (src, key_id) in seen_formal_keys:
                return False
            if key_id:
                seen_formal_keys.add((src, key_id))
        elif src in _ACL_SOURCES:
            if rec.get("entry_type") not in {"inproceedings", None, ""}:
                return False
            conf = _resolve_covered_conference(rec.get("venue"), formal_year)
            if not conf:
                return False
            conferences.add(conf)
            key_id = str(rec.get("url") or rec.get("doi") or "")
            if key_id and (src, key_id) in seen_formal_keys:
                return False
            if key_id:
                seen_formal_keys.add((src, key_id))

    if len(conferences) != 1 or len(formal_dois) > 1:
        return False

    # Validate any arXiv preprint records (must match title, authors, and year within ±1y).
    formal_year_int = int(formal_year)
    for rec in arxiv_records:
        arxiv_year = _valid_year(rec.get("year"))
        if not arxiv_year or abs(int(arxiv_year) - formal_year_int) > 1:
            return False
        if not _record_unconflicted(rec, arxiv_year, is_arxiv=True):
            return False
        aid = _versionless_arxiv(extract_arxiv_id(rec))
        if not aid or aid in seen_arxiv_ids:
            return False
        seen_arxiv_ids.add(aid)
        # If the arXiv record carries a non-preprint DOI, it must agree with the formal DOI.
        for field in ("doi", "linked_registry_doi"):
            raw_doi = rec.get(field)
            if raw_doi:
                norm_doi = normalize_doi(str(raw_doi)).lower()
                if not norm_doi.startswith(_PREPRINT_PREFIXES):
                    if not _DOI_RE.fullmatch(norm_doi):
                        return False
                    if formal_dois and norm_doi not in formal_dois:
                        return False
                    formal_dois.add(norm_doi)

    return len(formal_dois) <= 1
