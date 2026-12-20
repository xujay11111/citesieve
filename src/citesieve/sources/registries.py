"""Registry adapters for Crossref, DataCite, and OpenAlex."""

from __future__ import annotations

import html
import os
import re
import urllib.parse
from typing import Any

from citesieve.models import SourceRecord
from citesieve.sources._text import clean_text, normalize_doi, normalize_title
from citesieve.sources.http import ApiRequestError, http_get
from citesieve.sources.runtime import current_runtime

CR_URL = "https://api.crossref.org/works/"
DC_URL = "https://api.datacite.org/dois/"
OA_SEARCH_URL = "https://api.openalex.org/works"

_STOP_WORDS = frozenset(
    {
        "and",
        "or",
        "not",
        "for",
        "the",
        "with",
        "from",
        "without",
        "of",
        "to",
        "in",
        "an",
        "on",
        "by",
    }
)

_CROSSREF_TYPE_MAP: dict[str, str] = {
    "journal-article": "article",
    "proceedings-article": "inproceedings",
    "book": "book",
    "monograph": "book",
    "edited-book": "book",
    "reference-book": "book",
    "book-chapter": "incollection",
    "book-section": "incollection",
    "posted-content": "misc",
    "report": "techreport",
    "dissertation": "phdthesis",
    "dataset": "misc",
    "software": "software",
}

_OPENALEX_TYPE_MAP: dict[str, str] = {
    "article": "article",
    "journal-article": "article",
    "proceedings-article": "inproceedings",
    "book": "book",
    "book-chapter": "incollection",
    "preprint": "misc",
    "dissertation": "phdthesis",
    "report": "techreport",
    "dataset": "misc",
}


_JATS_TITLE_RE = re.compile(r"<\s*(?:jats:)?title\b[^>]*>\s*abstract\s*</\s*(?:jats:)?title\s*>", re.I)
_XML_TAG_RE = re.compile(r"<[^>]+>")
_OPENALEX_SELECT = (
    "id,title,authorships,publication_year,primary_location,doi,type,biblio,"
    "is_retracted,abstract_inverted_index"
)


def strip_jats_xml(text: Any) -> str:
    """Strip JATS/HTML markup from Crossref abstracts into clean plain text."""
    if not isinstance(text, str) or not text.strip():
        return ""
    without_heading = _JATS_TITLE_RE.sub(" ", text)
    plain = _XML_TAG_RE.sub(" ", without_heading)
    return clean_text(html.unescape(plain))


def reconstruct_openalex_abstract(inverted_index: Any) -> str:
    """Decode an OpenAlex ``abstract_inverted_index`` mapping back into plain text."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    tokens: list[tuple[int, str]] = []
    max_tokens = 10_000
    for word, positions in inverted_index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            continue
        cleaned_word = word.strip()
        if not cleaned_word:
            continue
        for pos in positions:
            if isinstance(pos, int) and not isinstance(pos, bool) and pos >= 0:
                tokens.append((pos, cleaned_word))
                if len(tokens) >= max_tokens:
                    break
        if len(tokens) >= max_tokens:
            break
    if not tokens:
        return ""
    tokens.sort(key=lambda item: item[0])
    return clean_text(" ".join(word for _, word in tokens))


def _extract_year_from_date_parts(value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    parts = value.get("date-parts")
    if not isinstance(parts, list) or not parts:
        return ""
    first = parts[0]
    if not isinstance(first, list) or not first:
        return ""
    candidate = str(first[0] or "").strip()
    return candidate if re.fullmatch(r"\d{4}", candidate) else ""


def _extract_crossref_people(raw_people: Any) -> tuple[list[str], list[dict[str, str]]]:
    """Safely extract Crossref author/editor lists, handling null and collective authors."""
    if not isinstance(raw_people, list):
        return [], []
    names: list[str] = []
    structured: list[dict[str, str]] = []
    for item in raw_people:
        if not isinstance(item, dict):
            continue
        collective = clean_text(item.get("name"))
        given = clean_text(item.get("given"))
        family = clean_text(item.get("family"))
        display = collective or f"{given} {family}".strip()
        if not display:
            continue
        names.append(display)
        if collective and not (given or family):
            structured.append({"name": collective, "given": "", "family": ""})
        else:
            structured.append({"given": given, "family": family})
    return names, structured


def _extract_crossref_retraction(msg: dict[str, Any]) -> tuple[bool, str]:
    """Detect Crossref retraction signals from update-to, updated-by, or relation."""
    notices: list[str] = []

    for field_name in ("update-to", "updated-by"):
        updates = msg.get(field_name)
        if not isinstance(updates, list):
            continue
        for item in updates:
            if not isinstance(item, dict):
                continue
            update_type = clean_text(item.get("type")).casefold()
            label = clean_text(item.get("label"))
            if "retract" in update_type or "retract" in label.casefold():
                target_doi = normalize_doi(str(item.get("DOI") or ""))
                detail = label or clean_text(item.get("type")) or "Retraction"
                if target_doi:
                    notices.append(f"{detail} (DOI: {target_doi})")
                else:
                    notices.append(detail)

    relation = msg.get("relation")
    if isinstance(relation, dict):
        for rel_key, rel_items in relation.items():
            if "retract" not in str(rel_key).casefold():
                continue
            if not isinstance(rel_items, list) or not rel_items:
                continue
            ids = [
                clean_text(entry.get("id"))
                for entry in rel_items
                if isinstance(entry, dict) and clean_text(entry.get("id"))
            ]
            if ids:
                notices.append(f"{rel_key}: {', '.join(ids)}")
            else:
                notices.append(str(rel_key))

    if not notices:
        return False, ""
    deduped = list(dict.fromkeys(notices))
    return True, "; ".join(deduped)


def _extract_crossref_record(
    msg: dict[str, Any],
    *,
    source: str = "crossref",
    fallback_doi: str = "",
) -> dict[str, Any]:
    raw_titles = msg.get("title")
    title = ""
    if isinstance(raw_titles, list):
        for candidate in raw_titles:
            cleaned = clean_text(candidate)
            if cleaned:
                title = cleaned
                break
    elif isinstance(raw_titles, str):
        title = clean_text(raw_titles)

    publication_dates: dict[str, str] = {}
    for date_key in ("published-print", "published-online", "published", "issued"):
        extracted = _extract_year_from_date_parts(msg.get(date_key))
        if extracted:
            publication_dates[date_key] = extracted
    year = (
        publication_dates.get("published-print")
        or publication_dates.get("published-online")
        or publication_dates.get("published")
        or publication_dates.get("issued")
        or ""
    )

    authors, author_names = _extract_crossref_people(msg.get("author"))
    editors, editor_names = _extract_crossref_people(msg.get("editor"))

    venue = ""
    for venue_key in ("container-title", "short-container-title"):
        raw_venue = msg.get(venue_key)
        if isinstance(raw_venue, list):
            for candidate in raw_venue:
                cleaned = clean_text(candidate)
                if cleaned:
                    venue = cleaned
                    break
        elif isinstance(raw_venue, str):
            venue = clean_text(raw_venue)
        if venue:
            break

    doi = normalize_doi(str(msg.get("DOI") or fallback_doi or ""))
    url = clean_text(msg.get("URL")) or (f"https://doi.org/{doi}" if doi else "")
    retracted, retraction_notice = _extract_crossref_retraction(msg)

    raw_type = clean_text(msg.get("type")).casefold()
    entry_type = _CROSSREF_TYPE_MAP.get(raw_type, "")
    resource = msg.get("resource")
    publisher_url = ""
    if isinstance(resource, dict):
        primary = resource.get("primary")
        if isinstance(primary, dict):
            publisher_url = clean_text(primary.get("URL"))

    extra: dict[str, Any] = {}
    if author_names:
        extra["author_names"] = author_names
    if editor_names:
        extra["editor_names"] = editor_names
    if publisher_url:
        extra["publisher_url"] = publisher_url
    if raw_type:
        extra["crossref_type"] = raw_type
    article_number = clean_text(msg.get("article-number"))
    if article_number:
        extra["article_number"] = article_number
    abstract = strip_jats_xml(msg.get("abstract"))
    if abstract:
        extra["abstract"] = abstract

    record = SourceRecord(
        source=source,
        title=title,
        authors=authors,
        editors=editors,
        year=year,
        doi=doi,
        venue=venue,
        url=url,
        entry_type=entry_type,
        volume=clean_text(msg.get("volume")),
        number=clean_text(msg.get("issue")),
        pages=clean_text(msg.get("page")),
        publisher=clean_text(msg.get("publisher")),
        publication_dates=publication_dates,
        retracted=retracted,
        retraction_notice=retraction_notice,
        raw_id=doi,
        extra=extra,
    )
    return record.to_dict()


def fetch_crossref_doi(doi: str) -> dict[str, Any] | None:
    """Fetch normalized Crossref metadata for ``doi``, or ``None`` if 404."""
    normalized = normalize_doi(doi)
    if not normalized:
        return None
    doi_encoded = urllib.parse.quote(normalized, safe="")
    data = http_get(f"{CR_URL}{doi_encoded}", timeout=12.0)
    if data is None:
        return None
    if not isinstance(data, dict) or data.get("status") != "ok" or not isinstance(data.get("message"), dict):
        raise ApiRequestError("Crossref returned malformed metadata")
    return _extract_crossref_record(data["message"], source="crossref", fallback_doi=normalized)


def search_crossref_title(title: str, *, rows: int = 5) -> list[dict[str, Any]]:
    """Search Crossref bibliographic works by title."""
    cleaned = clean_text(title)
    if not cleaned:
        return []
    count = max(1, min(int(rows), 25))
    data = http_get(
        CR_URL.rstrip("/"),
        params={"query.bibliographic": cleaned, "rows": count},
        timeout=15.0,
    )
    return _crossref_search_results(data)


def _crossref_search_results(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        raise ApiRequestError("Crossref returned no usable search response")
    message = data.get("message")
    items = message.get("items") if isinstance(message, dict) else None
    if not isinstance(items, list):
        raise ApiRequestError("Crossref returned no usable search response")
    return [
        _extract_crossref_record(item, source="crossref")
        for item in items
        if isinstance(item, dict)
    ]


def search_crossref_locator(query: str) -> list[dict[str, Any]]:
    """Search a complete journal locator, with a narrow PRC modern-ISSN fallback."""
    cleaned = clean_text(query)
    records = search_crossref_title(cleaned, rows=5)
    prc = re.fullmatch(
        r"(Physical Review C ([1-9]\d*) [A-Za-z]?\d+ ((?:19|20)\d{2})) (.+)",
        cleaned,
    )
    if not prc or int(prc[3]) < 2016:
        return records
    if any(
        re.sub(r"[.\s]", "", str(record.get("venue") or "")).lower() in {"physicalreviewc", "physrevc"}
        and str(record.get("volume") or "").strip() == prc[2]
        for record in records
    ):
        return records

    # Physical Review C adopted ISSN 2469-9985 in 2016. Its broad search can
    # return other APS journals or volumes, so scope a second query to that
    # ISSN and send the declared surname separately.
    fallback = http_get(
        CR_URL.rstrip("/"),
        params={
            "query.bibliographic": prc[1],
            "query.author": prc[4],
            "rows": 5,
            "filter": "issn:2469-9985",
        },
        timeout=15.0,
    )
    return _crossref_search_results(fallback) or records


def _extract_datacite_record(
    attrs: dict[str, Any],
    *,
    source: str = "datacite",
    fallback_doi: str = "",
) -> dict[str, Any]:
    raw_titles = attrs.get("titles")
    title = ""
    if isinstance(raw_titles, list):
        for item in raw_titles:
            if isinstance(item, dict):
                candidate = clean_text(item.get("title"))
                if candidate:
                    title = candidate
                    break

    authors: list[str] = []
    author_names: list[dict[str, str]] = []
    raw_creators = attrs.get("creators")
    if isinstance(raw_creators, list):
        for creator in raw_creators:
            if not isinstance(creator, dict):
                continue
            given = clean_text(creator.get("givenName"))
            family = clean_text(creator.get("familyName"))
            display = clean_text(creator.get("name")) or f"{given} {family}".strip()
            if not display:
                continue
            authors.append(display)
            author_names.append({"given": given, "family": family})

    raw_year = attrs.get("publicationYear")
    year_str = str(raw_year).strip() if raw_year is not None else ""
    year = year_str if re.fullmatch(r"\d{4}", year_str) else ""

    raw_publisher = attrs.get("publisher")
    publisher = ""
    if isinstance(raw_publisher, str):
        publisher = clean_text(raw_publisher)
    elif isinstance(raw_publisher, dict):
        publisher = clean_text(raw_publisher.get("name"))

    container = attrs.get("container")
    container_title = clean_text(container.get("title")) if isinstance(container, dict) else ""
    venue = container_title or publisher

    doi = normalize_doi(str(attrs.get("doi") or fallback_doi or ""))
    url = clean_text(attrs.get("url")) or (f"https://doi.org/{doi}" if doi else "")

    types = attrs.get("types")
    entry_type = clean_text(types.get("bibtex")).lower() if isinstance(types, dict) else ""

    extra: dict[str, Any] = {}
    if author_names:
        extra["author_names"] = author_names

    record = SourceRecord(
        source=source,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        venue=venue,
        url=url,
        entry_type=entry_type,
        publisher=publisher,
        raw_id=doi,
        extra=extra,
    )
    return record.to_dict()


def fetch_datacite_doi(doi: str) -> dict[str, Any] | None:
    """Fetch normalized DataCite metadata for ``doi``, or ``None`` if 404."""
    normalized = normalize_doi(doi)
    if not normalized:
        return None
    data = http_get(f"{DC_URL}{urllib.parse.quote(normalized, safe='/')}")
    if data is None:
        return None
    attrs = (data.get("data") or {}).get("attributes") if isinstance(data, dict) else None
    if not isinstance(attrs, dict):
        raise ApiRequestError("DataCite returned malformed metadata")
    return _extract_datacite_record(attrs, source="datacite", fallback_doi=normalized)


def search_datacite_title(title: str, *, rows: int = 5) -> list[dict[str, Any]]:
    """Search DataCite registered works (including arXiv DOIs) by title terms."""
    words = list(
        dict.fromkeys(
            word
            for word in normalize_title(title).split()
            if len(word) > 1 and word not in _STOP_WORDS
        )
    )
    if not words:
        return []
    count = max(1, min(int(rows), 25))
    query = " OR ".join(words)
    data = http_get(
        DC_URL.rstrip("/"),
        params={"query": f"titles.title:({query})", "page[size]": count, "sort": "relevance"},
    )
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ApiRequestError("DataCite returned no usable search response")
    results: list[dict[str, Any]] = []
    for item in data["data"]:
        if not isinstance(item, dict):
            continue
        attrs = item.get("attributes")
        if not isinstance(attrs, dict):
            continue
        fallback_doi = str(item.get("id") or "")
        results.append(
            _extract_datacite_record(attrs, source="datacite_title", fallback_doi=fallback_doi)
        )
    return results


def _extract_openalex_record(paper: dict[str, Any]) -> dict[str, Any]:
    title = clean_text(paper.get("title"))
    raw_year = paper.get("publication_year")
    year_str = str(raw_year).strip() if raw_year is not None else ""
    year = year_str if re.fullmatch(r"\d{4}", year_str) else ""

    authors: list[str] = []
    raw_authorships = paper.get("authorships")
    if isinstance(raw_authorships, list):
        for authorship in raw_authorships:
            if not isinstance(authorship, dict):
                continue
            author_obj = authorship.get("author")
            if isinstance(author_obj, dict):
                display = clean_text(author_obj.get("display_name"))
                if display:
                    authors.append(display)

    loc = paper.get("primary_location") if isinstance(paper.get("primary_location"), dict) else {}
    source_obj = loc.get("source") if isinstance(loc.get("source"), dict) else {}
    venue = clean_text(source_obj.get("display_name"))
    landing_url = clean_text(loc.get("landing_page_url"))

    doi = normalize_doi(str(paper.get("doi") or ""))
    raw_id = clean_text(paper.get("id"))
    url = raw_id or (f"https://doi.org/{doi}" if doi else landing_url)

    retracted = bool(paper.get("is_retracted", False))
    retraction_notice = "Marked as retracted in OpenAlex (is_retracted=true)" if retracted else ""

    biblio = paper.get("biblio") if isinstance(paper.get("biblio"), dict) else {}
    volume = clean_text(biblio.get("volume"))
    number = clean_text(biblio.get("issue"))
    first_page = clean_text(biblio.get("first_page"))
    last_page = clean_text(biblio.get("last_page"))
    if first_page and last_page and first_page != last_page:
        pages = f"{first_page}-{last_page}"
    else:
        pages = first_page

    raw_type = clean_text(paper.get("type")).casefold()
    entry_type = _OPENALEX_TYPE_MAP.get(raw_type, "")

    extra: dict[str, Any] = {}
    if landing_url:
        extra["publisher_url"] = landing_url
    if raw_type:
        extra["openalex_type"] = raw_type
    abstract = reconstruct_openalex_abstract(paper.get("abstract_inverted_index"))
    if abstract:
        extra["abstract"] = abstract

    record = SourceRecord(
        source="openalex",
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        venue=venue,
        url=url,
        entry_type=entry_type,
        volume=volume,
        number=number,
        pages=pages,
        retracted=retracted,
        retraction_notice=retraction_notice,
        raw_id=raw_id,
        extra=extra,
    )
    return record.to_dict()


def _openalex_auth_params() -> dict[str, str]:
    params: dict[str, str] = {}
    rt = current_runtime()
    api_key = (
        rt.credential_for("api.openalex.org")
        if rt is not None
        else os.environ.get("OPENALEX_API_KEY", "").strip()
    )
    if api_key:
        params["api_key"] = api_key
    email = (
        rt.effective_email()
        if rt is not None
        else (
            os.environ.get("CITESIEVE_EMAIL", "").strip()
            or os.environ.get("CROSSREF_MAILTO", "").strip()
        )
    )
    if email:
        params["mailto"] = email
    return params


def fetch_openalex_doi(doi: str) -> dict[str, Any] | None:
    """Fetch a single OpenAlex work by DOI (with abstract reconstruction), or ``None`` if 404."""
    normalized = normalize_doi(doi)
    if not normalized:
        return None
    doi_url = f"https://doi.org/{normalized}"
    endpoint = f"{OA_SEARCH_URL}/{urllib.parse.quote(doi_url, safe=':/')}"
    base_params: dict[str, Any] = {"select": _OPENALEX_SELECT}
    cache_url = f"{endpoint}?{urllib.parse.urlencode(base_params)}"
    request_params = {**base_params, **_openalex_auth_params()}
    data = http_get(endpoint, params=request_params, cache_url=cache_url)
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ApiRequestError("OpenAlex returned malformed work metadata")
    return _extract_openalex_record(data)


def search_openalex_title(title: str, *, rows: int = 5) -> list[dict[str, Any]]:
    """Search OpenAlex works by title, keeping ``api_key`` strictly out of disk cache keys."""
    query = normalize_title(title)
    if not query:
        return []
    count = max(1, min(int(rows), 25))
    base_params: dict[str, Any] = {
        "search": query,
        "per-page": count,
        "select": _OPENALEX_SELECT,
    }
    cache_url = f"{OA_SEARCH_URL}?{urllib.parse.urlencode(base_params)}"
    request_params = {**base_params, **_openalex_auth_params()}

    data = http_get(OA_SEARCH_URL, params=request_params, cache_url=cache_url)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ApiRequestError("OpenAlex returned no usable search response")
    return [
        _extract_openalex_record(paper)
        for paper in data["results"]
        if isinstance(paper, dict)
    ]
