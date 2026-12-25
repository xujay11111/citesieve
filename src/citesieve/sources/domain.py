"""Domain-specific bibliographic source adapters: INSPIRE-HEP (high-energy physics) and zbMATH Open (mathematics)."""

from __future__ import annotations

import re
from typing import Any

from citesieve.models import SourceRecord
from citesieve.sources._text import (
    clean_text,
    extract_arxiv_id,
    first_author_surname,
    normalize_doi,
)
from citesieve.sources.http import ApiRequestError, http_get
from citesieve.sources.runtime import Runtime, use_runtime

INSPIRE_HEP_API_URL = "https://inspirehep.net/api/literature"
ZBMATH_SEARCH_URL = "https://api.zbmath.org/v1/document/_search"

_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_LEADING_YEAR_RE = re.compile(r"^(\d{4})\b")
_QUERY_ESCAPE_RE = re.compile(r'["\\]+')

_INSPIRE_TYPE_MAP: dict[str, str] = {
    "article": "article",
    "conference paper": "inproceedings",
    "proceedings": "proceedings",
    "book": "book",
    "book chapter": "incollection",
    "thesis": "phdthesis",
    "report": "techreport",
    "note": "misc",
    "lectures": "misc",
}

_ZBMATH_TYPE_MAP: dict[str, str] = {
    "j": "article",
    "journal": "article",
    "journal article": "article",
    "article": "article",
    "b": "book",
    "book": "book",
    "monograph": "book",
    "a": "incollection",
    "book article": "incollection",
    "article in collection": "incollection",
    "book chapter": "incollection",
    "chapter": "incollection",
    "c": "inproceedings",
    "conference": "inproceedings",
    "conference paper": "inproceedings",
    "proceedings article": "inproceedings",
    "inproceedings": "inproceedings",
    "proceedings": "proceedings",
    "p": "misc",
    "preprint": "misc",
    "misc": "misc",
    "t": "phdthesis",
    "thesis": "phdthesis",
    "dissertation": "phdthesis",
}


def _flip_person_name(name: str) -> str:
    """Normalize 'Last, First' into 'First Last' while preserving plain names."""
    cleaned = clean_text(name.replace("{", "").replace("}", ""))
    if not cleaned:
        return ""
    if "," in cleaned:
        last, first = (part.strip() for part in cleaned.split(",", 1))
        return f"{first} {last}".strip() if first else last
    return cleaned


def _extract_year(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    leading = _LEADING_YEAR_RE.match(text)
    if leading:
        return leading.group(1)
    match = _YEAR_RE.search(text)
    return match.group(1) if match else ""


def _sanitize_query_phrase(text: str) -> str:
    return clean_text(_QUERY_ESCAPE_RE.sub(" ", clean_text(text)))


# ── INSPIRE-HEP ───────────────────────────────────────────────────────────────


def _extract_inspire_authors(meta: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    raw_authors = meta.get("authors")
    if isinstance(raw_authors, list):
        for person in raw_authors:
            if isinstance(person, str):
                name = _flip_person_name(person)
                if name:
                    authors.append(name)
                continue
            if not isinstance(person, dict):
                continue
            first = clean_text(person.get("first_name"))
            last = clean_text(person.get("last_name"))
            if first and last:
                authors.append(f"{first} {last}")
            else:
                full = clean_text(person.get("full_name"))
                display = _flip_person_name(full) if full else (first or last)
                if display:
                    authors.append(display)
    if authors:
        return authors

    raw_collabs = meta.get("collaborations")
    if isinstance(raw_collabs, list):
        for collab in raw_collabs:
            if isinstance(collab, dict):
                val = clean_text(collab.get("value"))
                if val:
                    authors.append(val)
            elif isinstance(collab, str) and clean_text(collab):
                authors.append(clean_text(collab))
    return authors


def _extract_inspire_record(hit: dict[str, Any]) -> dict[str, Any]:
    meta = hit.get("metadata") if isinstance(hit.get("metadata"), dict) else {}

    title = ""
    raw_titles = meta.get("titles")
    if isinstance(raw_titles, list):
        for item in raw_titles:
            candidate = (
                clean_text(item.get("title"))
                if isinstance(item, dict)
                else clean_text(item)
            )
            if candidate:
                title = candidate
                break
    elif isinstance(raw_titles, str):
        title = clean_text(raw_titles)

    authors = _extract_inspire_authors(meta)

    doi = ""
    raw_dois = meta.get("dois")
    if isinstance(raw_dois, list):
        for item in raw_dois:
            raw_val = item.get("value") if isinstance(item, dict) else item
            candidate = normalize_doi(str(raw_val or ""))
            if candidate:
                doi = candidate
                break

    arxiv_id = ""
    raw_eprints = meta.get("arxiv_eprints")
    if isinstance(raw_eprints, list):
        for item in raw_eprints:
            raw_val = item.get("value") if isinstance(item, dict) else item
            val_str = clean_text(str(raw_val or ""))
            if not val_str:
                continue
            arxiv_id = extract_arxiv_id(val_str) or val_str
            if arxiv_id:
                break

    venue = ""
    volume = ""
    number = ""
    pages = ""
    pub_year = ""
    raw_pub_info = meta.get("publication_info")
    if isinstance(raw_pub_info, list):
        for pub in raw_pub_info:
            if not isinstance(pub, dict):
                continue
            cand_venue = clean_text(pub.get("journal_title")) or clean_text(
                pub.get("pubinfo_freetext")
            )
            if cand_venue and not venue:
                venue = cand_venue
            if not volume:
                volume = clean_text(str(pub.get("journal_volume") or ""))
            if not number:
                number = clean_text(str(pub.get("journal_issue") or ""))
            if not pages:
                page_start = clean_text(str(pub.get("page_start") or ""))
                page_end = clean_text(str(pub.get("page_end") or ""))
                artid = clean_text(str(pub.get("artid") or ""))
                if page_start and page_end and page_start != page_end:
                    pages = f"{page_start}-{page_end}"
                else:
                    pages = page_start or artid
            if not pub_year:
                pub_year = _extract_year(pub.get("year"))
            if venue and pub_year:
                break

    earliest_year = _extract_year(meta.get("earliest_date"))
    year = pub_year or earliest_year
    publication_dates: dict[str, str] = {}
    if earliest_year:
        publication_dates["earliest_date"] = earliest_year
    if pub_year:
        publication_dates["published"] = pub_year

    abstract = ""
    raw_abstracts = meta.get("abstracts")
    if isinstance(raw_abstracts, list):
        for item in raw_abstracts:
            candidate = (
                clean_text(item.get("value"))
                if isinstance(item, dict)
                else clean_text(item)
            )
            if candidate:
                abstract = candidate
                break

    entry_type = ""
    raw_doc_types = meta.get("document_type")
    if isinstance(raw_doc_types, list):
        for doc_type in raw_doc_types:
            mapped = _INSPIRE_TYPE_MAP.get(clean_text(str(doc_type or "")).casefold(), "")
            if mapped:
                entry_type = mapped
                break
    elif isinstance(raw_doc_types, str):
        entry_type = _INSPIRE_TYPE_MAP.get(clean_text(raw_doc_types).casefold(), "")
    if not entry_type:
        if venue:
            entry_type = "article"
        elif arxiv_id:
            entry_type = "misc"

    record_id = clean_text(str(hit.get("id") or meta.get("control_number") or ""))
    links = hit.get("links") if isinstance(hit.get("links"), dict) else {}
    if record_id:
        url = f"https://inspirehep.net/literature/{record_id}"
    elif clean_text(links.get("html")):
        url = clean_text(links.get("html"))
    elif doi:
        url = f"https://doi.org/{doi}"
    elif arxiv_id:
        url = f"https://arxiv.org/abs/{arxiv_id}"
    else:
        url = ""

    withdrawn = bool(meta.get("withdrawn", False))
    extra: dict[str, Any] = {"withdrawn": withdrawn}
    if abstract:
        extra["abstract"] = abstract

    return SourceRecord(
        source="inspire_hep",
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        arxiv_id=arxiv_id,
        venue=venue,
        url=url,
        entry_type=entry_type,
        volume=volume,
        number=number,
        pages=pages,
        publication_dates=publication_dates,
        raw_id=record_id or doi or arxiv_id,
        extra=extra,
    ).to_dict()


def _parse_inspire_hits(data: Any) -> list[dict[str, Any]]:
    if data is None:
        return []
    if not isinstance(data, dict):
        raise ApiRequestError("INSPIRE-HEP returned malformed metadata")
    if isinstance(data.get("metadata"), dict):
        return [_extract_inspire_record(data)]
    hits_outer = data.get("hits")
    hits = hits_outer.get("hits") if isinstance(hits_outer, dict) else None
    if not isinstance(hits, list):
        raise ApiRequestError("INSPIRE-HEP returned no usable search response")
    return [
        _extract_inspire_record(hit)
        for hit in hits
        if isinstance(hit, dict) and isinstance(hit.get("metadata"), dict)
    ]


def fetch_inspire_hep_doi(
    doi: str,
    *,
    runtime: Runtime | None = None,
) -> dict[str, Any] | None:
    """Fetch normalized INSPIRE-HEP metadata for ``doi``, or ``None`` if not found."""
    normalized = normalize_doi(doi)
    if not normalized:
        return None

    def _run() -> dict[str, Any] | None:
        escaped = _sanitize_query_phrase(normalized)
        data = http_get(
            INSPIRE_HEP_API_URL,
            params={"q": f'doi:"{escaped}"', "size": 1},
            timeout=12.0,
        )
        records = _parse_inspire_hits(data)
        for record in records:
            if normalize_doi(str(record.get("doi") or "")).casefold() == normalized.casefold():
                return record
        return records[0] if records else None

    if runtime is not None:
        with use_runtime(runtime):
            return _run()
    return _run()


def search_inspire_hep(
    title: str,
    *,
    author: str = "",
    year: str = "",
    rows: int = 5,
    runtime: Runtime | None = None,
) -> list[dict[str, Any]]:
    """Search INSPIRE-HEP literature by title with optional author and year filters."""
    safe_title = _sanitize_query_phrase(title)
    if not safe_title:
        return []
    count = max(1, min(int(rows), 25))

    def _run() -> list[dict[str, Any]]:
        parts = [f't "{safe_title}"']
        surname = first_author_surname(author)
        if surname:
            parts.append(f'a "{_sanitize_query_phrase(surname)}"')
        year_val = _extract_year(year)
        if year_val:
            parts.append(f"date {year_val}")
        query = " and ".join(parts)
        data = http_get(
            INSPIRE_HEP_API_URL,
            params={"q": query, "size": count},
            timeout=15.0,
        )
        return _parse_inspire_hits(data)[:count]

    if runtime is not None:
        with use_runtime(runtime):
            return _run()
    return _run()


# ── zbMATH Open ───────────────────────────────────────────────────────────────


def _extract_zbmath_authors(item: dict[str, Any]) -> tuple[list[str], list[str]]:
    contributors = item.get("contributors")
    if not isinstance(contributors, dict):
        return [], []

    def _names(raw: Any) -> list[str]:
        out: list[str] = []
        if not isinstance(raw, list):
            return out
        for person in raw:
            if isinstance(person, dict):
                display = _flip_person_name(str(person.get("name") or ""))
            else:
                display = _flip_person_name(str(person or ""))
            if display:
                out.append(display)
        return out

    return _names(contributors.get("authors")), _names(contributors.get("editors"))


def _extract_zbmath_source(item: dict[str, Any]) -> tuple[str, str, str, str, str]:
    """Return ``(venue, volume, number, pages, publisher)`` from a zbMATH ``source`` block."""
    src = item.get("source")
    if not isinstance(src, dict):
        return "", "", "", "", ""

    venue = ""
    volume = ""
    number = ""
    pages = clean_text(str(src.get("pages") or ""))
    publisher = ""

    raw_series = src.get("series")
    series_items = (
        raw_series
        if isinstance(raw_series, list)
        else ([raw_series] if isinstance(raw_series, dict) else [])
    )
    for entry in series_items:
        if isinstance(entry, dict):
            cand = clean_text(entry.get("title")) or clean_text(entry.get("short_title"))
            if cand and not venue:
                venue = cand
            if not volume:
                volume = clean_text(str(entry.get("volume") or ""))
            if not number:
                number = clean_text(str(entry.get("issue") or ""))
            if not publisher:
                publisher = clean_text(entry.get("publisher"))
        elif isinstance(entry, str) and clean_text(entry) and not venue:
            venue = clean_text(entry)

    raw_books = src.get("book")
    book_items = (
        raw_books
        if isinstance(raw_books, list)
        else ([raw_books] if isinstance(raw_books, dict) else [])
    )
    for entry in book_items:
        if isinstance(entry, dict):
            cand = clean_text(entry.get("title"))
            if cand and not venue:
                venue = cand
            if not publisher:
                publisher = clean_text(entry.get("publisher"))
        elif isinstance(entry, str) and clean_text(entry) and not venue:
            venue = clean_text(entry)

    if not venue:
        venue = clean_text(src.get("source"))

    return venue, volume, number, pages, publisher


def _extract_zbmath_links(item: dict[str, Any]) -> tuple[str, str]:
    """Extract ``(doi, arxiv_id)`` from zbMATH ``links`` entries."""
    doi = ""
    arxiv_id = ""
    raw_links = item.get("links")
    if isinstance(raw_links, list):
        for link in raw_links:
            if not isinstance(link, dict):
                continue
            link_type = clean_text(link.get("type")).casefold()
            ident = clean_text(str(link.get("identifier") or ""))
            link_url = clean_text(str(link.get("url") or ""))
            if not doi and (
                link_type == "doi"
                or re.match(r"^https?://(?:dx\.)?doi\.org/", link_url, re.I)
            ):
                candidate = normalize_doi(ident or link_url)
                if candidate:
                    doi = candidate
            if not arxiv_id and (
                link_type == "arxiv" or "arxiv.org" in link_url.casefold()
            ):
                candidate = extract_arxiv_id(ident or link_url) or (
                    ident if link_type == "arxiv" else ""
                )
                if candidate:
                    arxiv_id = candidate
    if not doi:
        doi = normalize_doi(str(item.get("doi") or ""))
    return doi, arxiv_id


def _extract_zbmath_entry_type(item: dict[str, Any]) -> str:
    raw_type = item.get("document_type")
    if isinstance(raw_type, dict):
        for key in ("code", "description"):
            val = clean_text(raw_type.get(key)).casefold()
            if val in _ZBMATH_TYPE_MAP:
                return _ZBMATH_TYPE_MAP[val]
    elif isinstance(raw_type, str):
        val = clean_text(raw_type).casefold()
        if val in _ZBMATH_TYPE_MAP:
            return _ZBMATH_TYPE_MAP[val]
    return ""


def _extract_zbmath_record(item: dict[str, Any]) -> dict[str, Any]:
    raw_title = item.get("title")
    if isinstance(raw_title, dict):
        title = clean_text(raw_title.get("title"))
    else:
        title = clean_text(raw_title)

    authors, editors = _extract_zbmath_authors(item)
    year = _extract_year(item.get("year"))
    venue, volume, number, pages, publisher = _extract_zbmath_source(item)
    doi, arxiv_id = _extract_zbmath_links(item)
    entry_type = _extract_zbmath_entry_type(item)

    raw_id = clean_text(str(item.get("id") or item.get("identifier") or ""))
    url = clean_text(item.get("zbmath_url"))
    if not url:
        if raw_id:
            url = f"https://zbmath.org/{raw_id}"
        elif doi:
            url = f"https://doi.org/{doi}"
        elif arxiv_id:
            url = f"https://arxiv.org/abs/{arxiv_id}"

    return SourceRecord(
        source="zbmath",
        title=title,
        authors=authors,
        editors=editors,
        year=year,
        doi=doi,
        arxiv_id=arxiv_id,
        venue=venue,
        url=url,
        entry_type=entry_type,
        volume=volume,
        number=number,
        pages=pages,
        publisher=publisher,
        raw_id=raw_id or doi or arxiv_id,
    ).to_dict()


def search_zbmath(
    title: str,
    *,
    author: str = "",
    year: str = "",
    rows: int = 5,
    runtime: Runtime | None = None,
) -> list[dict[str, Any]]:
    """Search zbMATH Open mathematics literature by title with optional author/year filters."""
    safe_title = _sanitize_query_phrase(title)
    if not safe_title:
        return []
    count = max(1, min(int(rows), 25))

    def _run() -> list[dict[str, Any]]:
        parts = [f'ti:"{safe_title}"']
        surname = first_author_surname(author)
        if surname:
            parts.append(f"au:{_sanitize_query_phrase(surname)}")
        year_val = _extract_year(year)
        if year_val:
            parts.append(f"py:{year_val}")
        search_string = " ".join(parts)

        data = http_get(
            ZBMATH_SEARCH_URL,
            params={
                "search_string": search_string,
                "results_per_page": count,
                "page": 0,
            },
            timeout=15.0,
        )
        if data is None:
            return []
        if not isinstance(data, dict):
            raise ApiRequestError("zbMATH Open returned no usable search response")
        results = data.get("result")
        if results is None:
            return []
        if not isinstance(results, list):
            raise ApiRequestError("zbMATH Open returned no usable search response")
        return [
            _extract_zbmath_record(item)
            for item in results[:count]
            if isinstance(item, dict)
        ]

    if runtime is not None:
        with use_runtime(runtime):
            return _run()
    return _run()


__all__ = [
    "INSPIRE_HEP_API_URL",
    "ZBMATH_SEARCH_URL",
    "fetch_inspire_hep_doi",
    "search_inspire_hep",
    "search_zbmath",
]
