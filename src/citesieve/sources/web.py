"""Webpage structured citation metadata and bounded PDF front-matter extraction."""

from __future__ import annotations

import copy
import hashlib
import importlib
import io
import json
import re
import urllib.parse
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from typing import Any

from bibtexparser.bparser import BibTexParser
from bibtexparser.latexenc import latex_to_unicode

from citesieve.models import SourceRecord
from citesieve.sources._text import (
    clean_text,
    github_repository,
    normalize_doi,
    normalize_title,
    split_authors,
)
from citesieve.sources.http import (
    ApiRequestError,
    SourceNotFound,
    fetch_bytes_with_meta,
    fetch_text_with_url,
    validate_http_url,
)
from citesieve.sources.runtime import cache_get, cache_get_entry, cache_set, cache_set_not_found

ARTICLE_TYPES = frozenset({"Article", "ScholarlyArticle", "TechArticle", "NewsArticle", "BlogPosting"})
LANGUAGE_PARAMS = frozenset({"lang", "language", "hl", "locale"})
MAX_HTML = 2_000_000
MAX_EMBEDDED = 200_000
MAX_RECORDS = 50

MAX_PDF_BYTES_CAP = 12 * 1024 * 1024
MAX_PDF_TOTAL_PAGES = 150
MAX_PAGE_STREAM_BYTES = 2_000_000
MAX_FRONT_TEXT = 60_000

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_MONTH_PATTERN = "(?:" + "|".join(f"{name}|{name[:3]}" for name in _MONTHS) + ")"
_DATE_PATTERN = (
    rf"(?:\d{{4}}-\d{{2}}(?:-\d{{2}})?|{_MONTH_PATTERN}\s+(?:\d{{1,2}}[,]?\s+)?\d{{4}}"
    rf"|\d{{1,2}}\s+{_MONTH_PATTERN}\s+\d{{4}}|\d{{4}})"
)
_DATE_LABEL_RE = re.compile(
    rf"\b(Published|Updated|Released|Release date|Issued)\s*:\s*({_DATE_PATTERN})\b", re.I
)
_ARXIV_HEADER_RE = re.compile(
    rf"\barXiv:(\d{{4}}\.\d{{4,5}}(?:v\d+)?)\s*(?:\[[^\]\n]+\])?\s+({_DATE_PATTERN})\b", re.I
)


# ── URL identity helpers ──────────────────────────────────────────────────────


def _url_key(url: str, *, ignore_language: bool = False) -> tuple[str, str, str, tuple[tuple[str, str], ...]] | None:
    try:
        value = urllib.parse.urlsplit(url)
        if value.scheme not in {"http", "https"} or not value.hostname or value.username or value.password:
            return None
        pairs = urllib.parse.parse_qsl(value.query, keep_blank_values=True)
        if ignore_language:
            pairs = [(k, v) for k, v in pairs if k not in LANGUAGE_PARAMS]
        keys = [k for k, _ in pairs]
        query = tuple(pairs if len(keys) != len(set(keys)) else sorted(pairs))
        return value.scheme, value.netloc.casefold(), value.path or "/", query
    except (TypeError, ValueError):
        return None


def same_document_url(left: str, right: str) -> bool:
    """Return True if two HTTP(S) URLs refer to the same document (ignoring fragments)."""
    key = _url_key(left)
    return key is not None and key == _url_key(right)


def _language_variant(left: str, right: str) -> bool:
    key = _url_key(left, ignore_language=True)
    return key is not None and key == _url_key(right, ignore_language=True)


def _extract_year(value: Any) -> str | None:
    cleaned = clean_text(value)
    try:
        if re.fullmatch(r"\d{4}", cleaned):
            year = int(cleaned)
        elif re.fullmatch(r"\d{4}[-/]\d{1,2}", cleaned):
            year, month = map(int, re.split(r"[-/]", cleaned))
            datetime(year, month, 1)
        elif re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", cleaned):
            year, month, day = map(int, cleaned.split("/"))
            datetime(year, month, day)
        elif re.fullmatch(
            r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?",
            cleaned,
        ):
            year = datetime.fromisoformat(cleaned.replace("Z", "+00:00")).year
        else:
            return None
        if not 1000 <= year <= datetime.now(timezone.utc).year + 1:
            return None
        return str(year)
    except (ValueError, OverflowError):
        return None


def _clean_doi(value: Any) -> str:
    raw = normalize_doi(value) if isinstance(value, str) else ""
    return raw if re.fullmatch(r"10\.\d{4,9}/\S+", raw, re.I) else ""


# ── Single-pass HTML parser (no double-parsing) ──────────────────────────────


class _Page(HTMLParser):
    """Parse title, citation_* meta tags, links, JSON-LD, embedded BibTeX, and h1 in one pass."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: dict[str, list[str]] = {}
        self.links: list[dict[str, str]] = []
        self.jsonld: list[str] = []
        self.bibtex: list[str] = []
        self.headings: list[str] = []
        self.title_parts: list[str] = []
        self._in_title = False
        self._capture: str | None = None
        self._parts: list[str] = []
        self._nesting = 0
        self._capture_size = 0
        self._capture_truncated = False

    @property
    def page_title(self) -> str:
        return clean_text(" ".join(self.title_parts))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag_l == "title":
            self._in_title = True
        if tag_l == "meta":
            name = values.get("name", "").lower()
            if name.startswith("citation_"):
                self.tags.setdefault(name, []).append(values.get("content", ""))
        if tag_l in {"link", "a"} and values.get("href"):
            self.links.append(values)

        if self._capture:
            if tag_l in {"pre", "code"} and self._capture == "bibtex":
                self._nesting += 1
            return

        kind: str | None = None
        mime = values.get("type", "").lower()
        if tag_l == "script" and mime == "application/ld+json":
            kind = "jsonld"
        elif tag_l == "script" and mime in {"application/x-bibtex", "text/x-bibtex", "text/bibtex"}:
            kind = "bibtex_script"
        elif tag_l in {"pre", "code"}:
            kind = "bibtex"
        elif tag_l == "h1":
            kind = "heading"
        if kind:
            self._capture = kind
            self._parts = []
            self._nesting = 1
            self._capture_size = 0
            self._capture_truncated = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._capture:
            if self._capture_size + len(data) > MAX_EMBEDDED:
                self._capture_truncated = True
            elif not self._capture_truncated:
                self._parts.append(data)
                self._capture_size += len(data)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title":
            self._in_title = False
        end = (
            (self._capture in {"jsonld", "bibtex_script"} and tag_l == "script")
            or (self._capture == "heading" and tag_l == "h1")
        )
        if self._capture == "bibtex" and tag_l in {"pre", "code"}:
            self._nesting -= 1
            end = self._nesting == 0
        if end:
            text = "".join(self._parts)
            target = (
                self.jsonld
                if self._capture == "jsonld"
                else (self.headings if self._capture == "heading" else self.bibtex)
            )
            if not self._capture_truncated:
                target.append(text)
            self._capture = None
            self._parts = []


def _aliases(page: _Page, final_url: str) -> list[str]:
    aliases = [final_url]
    for link in page.links:
        if "canonical" in link.get("rel", "").lower().split():
            candidate = urllib.parse.urljoin(final_url, link["href"])
            if _language_variant(candidate, final_url):
                aliases.append(candidate)
    return aliases


def _alternate(page: _Page, final_url: str) -> str | None:
    for link in page.links:
        rel = link.get("rel", "").lower().split()
        if (not link.get("hreflang") and "alternate" not in rel) or "stylesheet" in rel:
            continue
        mime = link.get("type", "").lower()
        if mime and mime not in {"text/html", "application/xhtml+xml"}:
            continue
        candidate = urllib.parse.urljoin(final_url, link["href"])
        if not same_document_url(candidate, final_url) and _language_variant(candidate, final_url):
            return candidate
    return None


def _build_page_record(
    title: str,
    authors: list[str],
    dates: dict[str, Any],
    final_url: str,
    route: str,
    *,
    doi: str = "",
    venue: str = "",
    claimed_url: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    date_evidence = [
        {"kind": key, "value": value, "year": _extract_year(value)}
        for key, raw in dates.items()
        for value in (raw if isinstance(raw, list) else [raw])
    ]
    valid: dict[str, str] = {}
    for item in date_evidence:
        if item["year"]:
            key = item["kind"]
            if key in valid and valid[key] != item["year"]:
                key = f"{key}#{len(valid) + 1}"
            valid[key] = item["year"]

    same_kind_conflict = any(
        len({item["year"] for item in date_evidence if item["kind"] == kind and item["year"]}) > 1
        for kind in dates
    )
    year = "" if same_kind_conflict else next(iter(valid.values()), "")
    merged_extra: dict[str, Any] = {
        "date_evidence": date_evidence,
        "metadata_claimed_url": claimed_url,
        "page_identity_state": "current_page",
    }
    if same_kind_conflict:
        merged_extra["metadata_conflicts"] = ["year"]
    invalid_dates = [item for item in date_evidence if not item["year"]]
    if invalid_dates:
        merged_extra["invalid_publication_dates"] = invalid_dates
    if extra:
        merged_extra.update(extra)

    return SourceRecord(
        source="page_metadata",
        title=clean_text(title),
        authors=authors,
        year=year,
        doi=_clean_doi(doi),
        venue=clean_text(venue),
        url=final_url,
        metadata_route=route,
        publication_dates=valid,
        extra=merged_extra,
    ).to_dict()


def _citation_records(page: _Page, final_url: str, aliases: list[str]) -> list[dict[str, Any]]:
    fields = page.tags
    titles = list(dict.fromkeys(clean_text(item) for item in fields.get("citation_title", []) if clean_text(item)))
    claimed = fields.get("citation_html_url", [])
    if any(
        not any(same_document_url(urllib.parse.urljoin(final_url, item), alias) for alias in aliases)
        for item in claimed
    ):
        return []
    authors = [clean_text(item) for item in fields.get("citation_author", []) if clean_text(item)]
    dates = {
        key: fields[key]
        for key in ("citation_publication_date", "citation_date", "citation_online_date")
        if key in fields
    }
    dois = list(dict.fromkeys(_clean_doi(item) for item in fields.get("citation_doi", []) if _clean_doi(item)))
    venue = next(
        iter(fields.get("citation_journal_title", []) or fields.get("citation_conference_title", [])),
        "",
    )
    output: list[dict[str, Any]] = []
    for title in titles:
        row = _build_page_record(
            title,
            authors,
            dates,
            final_url,
            "citation_tags",
            doi=dois[0] if len(dois) == 1 else "",
            venue=venue,
            claimed_url=claimed[0] if claimed else None,
        )
        conflicts = set(row.get("metadata_conflicts") or [])
        if len(titles) > 1:
            conflicts.add("title")
        if len(dois) > 1:
            conflicts.add("doi")
            row["source_doi_values"] = dois
        if conflicts:
            row["metadata_conflicts"] = sorted(conflicts)
        output.append(row)
    return output


def _article_nodes(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, list):
        if len(value) > MAX_RECORDS:
            return found
        for item in value:
            found.extend(_article_nodes(item))
    elif isinstance(value, dict):
        types = value.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if isinstance(types, list) and ARTICLE_TYPES.intersection(
            str(item).rsplit("/", 1)[-1] for item in types
        ):
            found.append(value)
        else:
            found.extend(_article_nodes(value.get("@graph")))
            found.extend(_article_nodes(value.get("mainEntity")))
    return found


def _jsonld_authors(value: Any) -> tuple[list[str], list[dict[str, str]]]:
    names: list[str] = []
    parts: list[dict[str, str]] = []
    values = value if isinstance(value, list) else [value]
    for item in values[:5000]:
        given = family = ""
        if isinstance(item, str):
            name = clean_text(item)
            if name.startswith(("http://", "https://")):
                continue
        elif isinstance(item, dict):
            given = clean_text(item.get("givenName"))
            family = clean_text(item.get("familyName"))
            name = clean_text(item.get("name")) or clean_text(f"{given} {family}")
        else:
            continue
        if name:
            names.append(name)
            parts.append({"given": given, "family": family})
    return names, parts


def _jsonld_records(page: _Page, final_url: str, aliases: list[str]) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for raw in page.jsonld[:MAX_RECORDS]:
        try:
            nodes.extend(_article_nodes(json.loads(raw)))
        except (ValueError, TypeError, RecursionError):
            continue
    output: list[dict[str, Any]] = []
    for node in nodes[:MAX_RECORDS]:
        identity = node.get("url") or node.get("mainEntityOfPage") or node.get("@id")
        if isinstance(identity, dict):
            identity = identity.get("@id") or identity.get("url")
        if identity and (
            not isinstance(identity, str)
            or not any(same_document_url(urllib.parse.urljoin(final_url, identity), alias) for alias in aliases)
        ):
            continue
        title = node.get("headline") or node.get("name")
        if not clean_text(title):
            continue
        authors, author_parts = _jsonld_authors(node.get("author"))
        identifier = node.get("identifier", "")
        if isinstance(identifier, dict):
            identifier = (
                identifier.get("value", "")
                if str(identifier.get("propertyID", "")).lower() == "doi"
                else ""
            )
        dates = {"datePublished": node["datePublished"]} if "datePublished" in node else {}
        extra: dict[str, Any] = {"author_names": author_parts}
        if not identity and len(nodes) > 1:
            extra["page_identity_state"] = "ambiguous"
        row = _build_page_record(
            str(title),
            authors,
            dates,
            final_url,
            "json_ld_article",
            doi=str(identifier or ""),
            claimed_url=identity if isinstance(identity, str) else None,
            extra=extra,
        )
        if not identity and len(nodes) > 1:
            row["metadata_conflicts"] = sorted(set(row.get("metadata_conflicts") or []) | {"page_identity"})
        output.append(row)
    return output


def _bibtex_records(page: _Page, final_url: str, aliases: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for block in page.bibtex[:MAX_RECORDS]:
        if not re.search(r"@(article|inproceedings|misc|techreport|report|book|online)\s*[({]", block, re.I):
            continue
        try:
            parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
            entries.extend(parser.parse(block).entries)
        except (ValueError, TypeError, AttributeError):
            continue
    output: list[dict[str, Any]] = []
    for entry in entries[:MAX_RECORDS]:
        title = clean_text(latex_to_unicode(str(entry.get("title") or "")).replace("{", "").replace("}", ""))
        if not title:
            continue
        claimed = entry.get("url")
        if claimed:
            if not any(same_document_url(urllib.parse.urljoin(final_url, str(claimed)), alias) for alias in aliases):
                continue
        elif len(entries) != 1 or not any(
            normalize_title(title) == normalize_title(heading) for heading in page.headings
        ):
            continue
        authors = [
            clean_text(latex_to_unicode(a).strip("{} "))
            for a in split_authors(str(entry.get("author") or ""))
            if clean_text(a)
        ]
        row = _build_page_record(
            title,
            authors,
            {"bibtex_year": entry["year"]} if "year" in entry else {},
            final_url,
            "embedded_bibtex",
            doi=str(entry.get("doi") or ""),
            venue=str(entry.get("journal") or entry.get("booktitle") or ""),
            claimed_url=str(claimed) if claimed else None,
            extra={"bibliographic_entry_id": entry.get("ID")},
        )
        output.append(row)
    return output


def _extract_from_parsed_page(
    page: _Page,
    final_url: str,
    *,
    document_aliases: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    if len(page.jsonld) > MAX_RECORDS or len(page.bibtex) > MAX_RECORDS:
        return []
    aliases = _aliases(page, final_url)
    aliases.extend(alias for alias in document_aliases if _language_variant(alias, final_url))
    rows = (
        _citation_records(page, final_url, aliases)
        + _jsonld_records(page, final_url, aliases)
        + _bibtex_records(page, final_url, aliases)
    )
    if len(rows) > MAX_RECORDS:
        return []
    unique: dict[str, dict[str, Any]] = {}
    for row in rows[:MAX_RECORDS]:
        unique.setdefault(json.dumps(row, sort_keys=True, ensure_ascii=False), row)
    deduped = list(unique.values())
    conflicts: set[str] = set()
    for field_name in ("title", "authors", "year", "doi"):
        values = {
            json.dumps(row[field_name], ensure_ascii=False, sort_keys=True)
            for row in deduped
            if row.get(field_name)
        }
        if len(values) > 1:
            conflicts.add(field_name)
    if conflicts:
        for row in deduped:
            existing = set(row.get("metadata_conflicts") or [])
            row["metadata_conflicts"] = sorted(conflicts | existing)
    return deduped


def extract_page_records(
    text: str,
    final_url: str,
    *,
    document_aliases: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Extract all structured citation records from HTML text in a single parse pass."""
    if not isinstance(text, str) or len(text) > MAX_HTML or _url_key(final_url) is None:
        return []
    page = _Page()
    page.feed(text)
    return _extract_from_parsed_page(page, final_url, document_aliases=document_aliases)


def webpage_metadata(url: str) -> dict[str, Any] | None:
    """Fetch a webpage once (with disk caching) and extract citation metadata or page title.

    Supports ``citation_*`` tags, article JSON-LD, embedded BibTeX, same-document alternate
    language links, and declared GitHub repository titles without double-parsing HTML.
    Returns ``None`` on HTTP 404 or when no usable title/metadata is present.
    """
    cache_id = f"webpage-meta-v1:{url}"
    cache_status, cached_value = cache_get_entry(cache_id)
    if cache_status == "ok" and isinstance(cached_value, dict):
        return copy.deepcopy(cached_value)
    if cache_status == "not_found":
        return None

    try:
        text, final_url = fetch_text_with_url(url)
    except SourceNotFound:
        cache_set_not_found(cache_id)
        return None

    page = _Page()
    if len(text) <= MAX_HTML:
        page.feed(text)

    records = _extract_from_parsed_page(page, final_url) if _url_key(final_url) is not None else []
    if not records:
        alternate_url = _alternate(page, final_url)
        if alternate_url:
            try:
                alt_text, alt_final = fetch_text_with_url(alternate_url)
                if _language_variant(alt_final, final_url):
                    records = extract_page_records(
                        alt_text,
                        alt_final,
                        document_aliases=(final_url,),
                    )
                    for row in records:
                        row["original_requested_url"] = url
                        row["explicit_alternate_url"] = alternate_url
            except ApiRequestError:
                pass

    if records:
        primary = dict(records[0])
        if len(records) > 1:
            primary["all_records"] = records
        cache_set(cache_id, primary)
        return primary

    repository = github_repository(url)
    if repository:
        if github_repository(final_url) != repository:
            raise ApiRequestError("GitHub repository redirected to a different repository or host")
        match = re.match(
            r"^GitHub\s*-\s*([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)(?=[:\s]|$)",
            page.page_title,
        )
        if not match or f"{match.group(1)}/{match.group(2)}".casefold() != repository:
            raise ApiRequestError("GitHub page does not declare the requested repository identity")
        gh_record = SourceRecord(
            source="webpage",
            title=match.group(2),
            venue="Web page",
            url=final_url,
            metadata_route="github_repository_title",
            extra={
                "page_title": page.page_title,
                "repository": repository,
                "field_provenance": [
                    {
                        "field": "title",
                        "method": "declared_repository_page_title",
                        "url": final_url,
                        "excerpt": match.group(0),
                    }
                ],
            },
        ).to_dict()
        cache_set(cache_id, gh_record)
        return gh_record

    if not page.page_title:
        return None

    html_record = SourceRecord(
        source="webpage",
        title=page.page_title,
        venue="Web page",
        url=final_url,
        metadata_route="html_title",
    ).to_dict()
    cache_set(cache_id, html_record)
    return html_record


# ── Bounded PDF front-matter extraction ───────────────────────────────────────


def _normalized_pdf_date(value: str) -> str | None:
    cleaned = clean_text(value)
    if re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", cleaned):
        bits = [int(part) for part in cleaned.split("-")]
    else:
        match = re.fullmatch(rf"({_MONTH_PATTERN})\s+(?:(\d{{1,2}})[,]?\s+)?(\d{{4}})", cleaned, re.I)
        if match:
            month_name, day_s, year_s = match.groups()
        else:
            match = re.fullmatch(rf"(\d{{1,2}})\s+({_MONTH_PATTERN})\s+(\d{{4}})", cleaned, re.I)
            if not match:
                return None
            day_s, month_name, year_s = match.groups()
        month_num = next(
            (idx + 1 for idx, name in enumerate(_MONTHS) if name.lower().startswith(month_name.lower())),
            None,
        )
        if month_num is None:
            return None
        bits = [int(year_s), month_num] + ([int(day_s)] if day_s else [])
    try:
        date(bits[0], bits[1] if len(bits) > 1 else 1, bits[2] if len(bits) > 2 else 1)
    except (ValueError, TypeError):
        return None
    return "-".join(str(bit).zfill(4 if idx == 0 else 2) for idx, bit in enumerate(bits))


def _visual_lines(page: Any) -> tuple[str, list[dict[str, Any]]]:
    contents = page.get_contents()
    if contents is not None and len(contents.get_data()) > MAX_PAGE_STREAM_BYTES:
        raise ApiRequestError("PDF page content stream exceeds the extraction limit")
    chunks: list[dict[str, Any]] = []
    characters = 0

    def visitor(text: str, cm: list[float], tm: list[float], _font: Any, size: float) -> None:
        nonlocal characters
        cleaned = clean_text(text)
        if not cleaned:
            return
        characters += len(cleaned)
        if characters > MAX_FRONT_TEXT:
            raise ApiRequestError("PDF front matter exceeds the text limit")
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        chunks.append({"text": cleaned, "x": x, "y": y, "size": abs(size * (cm[0] or 1.0))})

    raw = page.extract_text(visitor_text=visitor) or ""
    if len(raw) > MAX_FRONT_TEXT:
        raise ApiRequestError("PDF front matter exceeds the text limit")

    lines: list[dict[str, Any]] = []
    for chunk in sorted(chunks, key=lambda item: (-item["y"], item["x"])):
        if lines and abs(lines[-1]["y"] - chunk["y"]) < 2.0:
            lines[-1]["parts"].append(chunk)
        else:
            lines.append({"y": chunk["y"], "parts": [chunk]})
    for line in lines:
        line["text"] = " ".join(item["text"] for item in sorted(line["parts"], key=lambda item: item["x"]))
        line["size"] = max(item["size"] for item in line["parts"])
    return raw, lines


def _extract_byline(value: str, *, explicit: bool = False) -> list[str]:
    cleaned = value.strip()
    if cleaned.lower() in {
        "model information",
        "model cards",
        "description",
        "technical report",
        "summary",
        "safety",
        "evaluation",
        "authors",
    }:
        return []
    if not cleaned or len(cleaned) > 400 or re.search(
        r"[\d@:/.]|\b(?:Abstract|Introduction|Contents|Published|Updated|Copyright|We|Our|This|In this)\b",
        cleaned,
        re.I,
    ):
        return []
    if re.search(r"\b(?:Team|Consortium|Collaboration|Institute|Corporation|Organization)\b", cleaned):
        return [cleaned]
    if re.fullmatch(r"[A-Z][A-Za-z-]+", cleaned) and (
        explicit or cleaned.isupper() or re.search(r"[a-z][A-Z]", cleaned)
    ):
        return [cleaned]
    names = [part.strip() for part in re.split(r",\s*|\s+and\s+|\s*&\s*", cleaned) if part.strip()]
    if names and all(
        2 <= len(name.split()) <= 6
        and all(word[0].isupper() or word in {"de", "van", "von", "di", "da"} for word in name.split())
        for name in names
    ):
        return names
    return []


def _load_pypdf_reader() -> Any:
    try:
        mod = importlib.import_module("pypdf")
        return mod.PdfReader
    except ImportError as exc:
        raise ApiRequestError(
            "Optional dependency 'pypdf' is required for PDF front-matter extraction. "
            "Install it with: pip install 'citesieve[pdf]'"
        ) from exc


def parse_pdf_front_matter(
    data: bytes,
    *,
    url: str = "",
    max_pages: int = 2,
    total_pages_cap: int = MAX_PDF_TOTAL_PAGES,
) -> dict[str, Any]:
    """Extract explicit title, authors, dates, and arXiv ID from PDF front matter."""
    if not isinstance(data, bytes) or not data or len(data) > MAX_PDF_BYTES_CAP or not data.startswith(b"%PDF-"):
        raise ApiRequestError("Invalid or oversized PDF document")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= 5:
        raise ApiRequestError("max_pages must be an integer between 1 and 5")

    pdf_reader_cls = _load_pypdf_reader()
    try:
        reader = pdf_reader_cls(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ApiRequestError("PDF is encrypted and cannot be read")
        total_pages = len(reader.pages)
        if not 1 <= total_pages <= total_pages_cap:
            raise ApiRequestError(f"PDF page count ({total_pages}) exceeds limit ({total_pages_cap})")
        pages = [_visual_lines(page) for page in reader.pages[:max_pages]]
        first_page_height = float(reader.pages[0].mediabox.height)
    except ApiRequestError:
        raise
    except Exception as exc:
        raise ApiRequestError(f"Unable to read PDF front matter: {type(exc).__name__}") from exc

    raw_first, lines = pages[0]
    eligible = [
        line
        for line in lines
        if line["y"] > first_page_height * 0.35 and len(line["text"]) > 3 and not line["text"].isdigit()
    ]
    biggest = max((line["size"] for line in eligible), default=0.0)
    title_lines = [line for line in eligible if line["size"] >= biggest * 0.94]
    if (
        biggest < 14
        or not title_lines
        or title_lines[0]["text"].upper() in {"ABSTRACT", "CONTENTS", "DRAFT", "CONFIDENTIAL", "PREPRINT"}
    ):
        raise ApiRequestError("PDF front matter has no unambiguous displayed title")
    if any(
        abs(first["y"] - second["y"]) > biggest * 2.5
        for first, second in zip(title_lines, title_lines[1:], strict=False)
    ):
        raise ApiRequestError("PDF has multiple separated title candidates")

    title = " ".join(line["text"] for line in title_lines).rstrip(".")
    if len(title) > 1000:
        raise ApiRequestError("PDF displayed title is too long")

    provenance: list[dict[str, Any]] = [
        {"field": "title", "page": 1, "excerpt": title[:500], "method": "displayed_largest_front_matter_type"}
    ]

    authors: list[str] = []
    below = [line for line in lines if title_lines[-1]["y"] - 90 < line["y"] < title_lines[-1]["y"] - 3]
    if below:
        authors = _extract_byline(below[0]["text"])
        if authors:
            provenance.append(
                {
                    "field": "authors",
                    "page": 1,
                    "excerpt": below[0]["text"][:400],
                    "method": "explicit_front_matter_byline",
                }
            )
    if not authors:
        for page_num, (_, page_lines) in enumerate(pages[:1], 1):
            for line in page_lines:
                match = re.fullmatch(r"(?:Authors?|Written by)\s*:\s*(.+)", line["text"], re.I)
                found = _extract_byline(match.group(1), explicit=True) if match else []
                if found:
                    authors = found
                    provenance.append(
                        {
                            "field": "authors",
                            "page": page_num,
                            "excerpt": line["text"][:400],
                            "method": "explicit_author_label",
                        }
                    )
                    break

    dates: list[dict[str, Any]] = []
    for page_num, (_, page_lines) in enumerate(pages, 1):
        for line in page_lines:
            match = _DATE_LABEL_RE.match(line["text"])
            val = _normalized_pdf_date(match.group(2)) if match else None
            if val and match:
                kind = match.group(1).lower().replace("release date", "released")
                dates.append({"type": kind, "date": val, "page": page_num, "excerpt": match.group(0)[:180]})

    for line in eligible:
        if line["y"] > title_lines[-1]["y"] - 160 and re.fullmatch(_DATE_PATTERN, line["text"], re.I):
            val = _normalized_pdf_date(line["text"])
            if val:
                dates.append({"type": "document_date", "date": val, "page": 1, "excerpt": line["text"][:180]})

    arxiv_id = ""
    arxiv_match = _ARXIV_HEADER_RE.search(clean_text(raw_first))
    if arxiv_match:
        arxiv_id = arxiv_match.group(1)
        val = _normalized_pdf_date(arxiv_match.group(2))
        if val:
            dates.append({"type": "arxiv_version", "date": val, "page": 1, "excerpt": arxiv_match.group(0)[:180]})

    deduped_dates = list({(item["type"], item["date"]): item for item in reversed(dates)}.values())
    grouped: dict[str, set[str]] = {}
    for item in deduped_dates:
        grouped.setdefault(item["type"], set()).add(item["date"])
        provenance.append({"field": "publication_dates", **item, "method": "literal_front_matter_date"})

    publication_dates = {kind: next(iter(vals)) for kind, vals in grouped.items() if len(vals) == 1}
    pub_years = {item["date"][:4] for item in deduped_dates if item["type"] in {"published", "released", "issued"}}
    year = next(iter(pub_years)) if len(pub_years) == 1 else ""

    extra: dict[str, Any] = {
        "dates": deduped_dates,
        "field_provenance": provenance,
        "document_sha256": hashlib.sha256(data).hexdigest(),
        "document_bytes": len(data),
        "document_pages": total_pages,
        "front_pages_read": len(pages),
        "claim_support_checked": False,
        "extraction_scope": "explicit_pdf_front_matter",
    }
    if arxiv_id:
        extra["eprint"] = arxiv_id
        extra["archiveprefix"] = "arXiv"
    groups = [name for name in authors if re.search(r"\b(?:Team|Consortium|Collaboration)\b", name)]
    if groups:
        extra["author_groups"] = groups

    return SourceRecord(
        source="document_pdf",
        title=title,
        authors=authors,
        year=year,
        arxiv_id=arxiv_id,
        url=url,
        metadata_route="pdf_front_matter",
        publication_dates=publication_dates,
        extra=extra,
    ).to_dict()


def fetch_pdf_front_matter(
    url: str,
    *,
    timeout: float = 20.0,
    max_bytes: int = 10 * 1024 * 1024,
    max_pages: int = 2,
) -> dict[str, Any] | None:
    """Download a bounded PDF and extract front-matter metadata (requires optional ``pypdf``).

    Returns ``None`` on HTTP 404. Raises ``ApiRequestError`` if ``pypdf`` is absent,
    URL fails SSRF validation, payload is not a PDF, or limits are exceeded.
    """
    validate_http_url(url, allow_private=False, context_label="PDF request")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout <= 60:
        raise ApiRequestError("PDF timeout must be between 0 and 60 seconds")
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or not 0 < max_bytes <= MAX_PDF_BYTES_CAP:
        raise ApiRequestError(f"PDF max_bytes must be between 1 and {MAX_PDF_BYTES_CAP}")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= 5:
        raise ApiRequestError("PDF max_pages must be between 1 and 5")

    # Fail fast with a clear install message before consuming network bandwidth.
    _load_pypdf_reader()

    cache_id = f"document-pdf-v1:{max_pages}:{max_bytes}:{url}"
    cached, cached_record = cache_get(cache_id)
    if (
        cached
        and isinstance(cached_record, dict)
        and cached_record.get("source") == "document_pdf"
        and cached_record.get("document_sha256")
    ):
        return copy.deepcopy(cached_record)

    try:
        raw, final_url, resp_headers = fetch_bytes_with_meta(
            url,
            timeout=timeout,
            max_bytes=max_bytes,
            headers={"Accept": "application/pdf"},
            retries=1,
        )
    except SourceNotFound:
        return None

    content_type = resp_headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if not raw.startswith(b"%PDF-") or content_type not in {
        "",
        "application/pdf",
        "application/octet-stream",
        "binary/octet-stream",
    }:
        raise ApiRequestError("Source did not return a valid PDF document")

    record = parse_pdf_front_matter(raw, url=final_url, max_pages=max_pages)
    record["requested_url"] = url
    cache_set(cache_id, record)
    return record
