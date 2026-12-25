"""Open Library book and monograph search adapter."""

from __future__ import annotations

import re
from typing import Any

from citesieve.models import SourceRecord
from citesieve.sources._text import clean_text
from citesieve.sources.http import ApiRequestError, http_get

OPENLIBRARY_SEARCH_URL = "https://openlibrary.org/search.json"


def _extract_openlibrary_record(doc: dict[str, Any]) -> dict[str, Any]:
    title = clean_text(doc.get("title"))

    raw_authors = doc.get("author_name")
    authors: list[str] = []
    if isinstance(raw_authors, list):
        authors = [clean_text(a) for a in raw_authors if clean_text(a)]
    elif isinstance(raw_authors, str) and clean_text(raw_authors):
        authors = [clean_text(raw_authors)]

    raw_year = doc.get("first_publish_year")
    year_str = str(raw_year).strip() if raw_year is not None else ""
    year = year_str if re.fullmatch(r"\d{4}", year_str) else ""

    raw_publishers = doc.get("publisher")
    publisher = ""
    if isinstance(raw_publishers, list):
        for cand in raw_publishers:
            cleaned = clean_text(cand)
            if cleaned:
                publisher = cleaned
                break
    elif isinstance(raw_publishers, str):
        publisher = clean_text(raw_publishers)

    work_key = clean_text(doc.get("key"))
    if work_key.startswith("/"):
        url = f"https://openlibrary.org{work_key}"
    elif work_key:
        url = f"https://openlibrary.org/{work_key}"
    else:
        url = ""

    raw_isbns = doc.get("isbn")
    isbns: list[str] = []
    if isinstance(raw_isbns, list):
        isbns = [clean_text(str(item)) for item in raw_isbns if clean_text(str(item))][:5]
    elif isinstance(raw_isbns, str) and clean_text(raw_isbns):
        isbns = [clean_text(raw_isbns)]

    extra: dict[str, Any] = {}
    if isbns:
        extra["isbn"] = isbns[0]
        if len(isbns) > 1:
            extra["isbns"] = isbns

    return SourceRecord(
        source="openlibrary",
        title=title,
        authors=authors,
        year=year,
        venue=publisher,
        url=url,
        entry_type="book",
        publisher=publisher,
        raw_id=work_key,
        extra=extra,
    ).to_dict()


def _query_openlibrary(params: dict[str, Any], *, cap: int) -> list[dict[str, Any]]:
    data = http_get(OPENLIBRARY_SEARCH_URL, params=params, timeout=6.0, retries=1)
    if data is None:
        return []
    if not isinstance(data, dict) or not isinstance(data.get("docs"), list):
        raise ApiRequestError("Open Library returned no usable search response")
    return [
        _extract_openlibrary_record(doc)
        for doc in data["docs"][:cap]
        if isinstance(doc, dict) and clean_text(doc.get("title"))
    ]


def search_openlibrary_books(
    title: str,
    *,
    author: str = "",
    isbn: str = "",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Search Open Library for books/monographs by ISBN (with title fallback) or title."""
    cap = max(1, min(int(limit), 25))
    cleaned_isbn = re.sub(r"[^0-9Xx]", "", isbn or "")
    cleaned_title = clean_text(title)
    cleaned_author = clean_text(author)

    base_params: dict[str, Any] = {
        "limit": cap,
        "fields": "key,title,author_name,first_publish_year,publisher,isbn",
    }
    if cleaned_isbn:
        isbn_hits = _query_openlibrary({**base_params, "isbn": cleaned_isbn}, cap=cap)
        if isbn_hits or not cleaned_title:
            return isbn_hits

    if not cleaned_title:
        return []

    title_params: dict[str, Any] = {**base_params, "title": cleaned_title}
    if cleaned_author:
        title_params["author"] = cleaned_author
    return _query_openlibrary(title_params, cap=cap)
