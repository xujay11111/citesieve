"""arXiv Atom API, official abstract HTML, DataCite DOI, and historical version adapters."""

from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Any

from citesieve.models import SourceRecord
from citesieve.sources._text import (
    clean_text,
    extract_arxiv_id,
    first_author_surname,
    normalize_doi,
    normalize_title,
)
from citesieve.sources.http import ApiRequestError, SourceNotFound, fetch_text_with_url
from citesieve.sources.registries import fetch_datacite_doi
from citesieve.sources.runtime import cache_get, cache_get_entry, cache_set, cache_set_not_found

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ARXIV_ABS_URL = "https://arxiv.org/abs/"
_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"
_ARXIV_HOSTS = frozenset({"export.arxiv.org", "arxiv.org", "www.arxiv.org"})
_ARXIV_ID_FULL_RE = re.compile(r"(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z0-9.-]*/\d{7})(?:v[1-9]\d*)?")
_VERSION_SUFFIX_RE = re.compile(r"v([1-9]\d*)$")
_UNSAFE_XML_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)
_ARXIV_WITHDRAWN_RE = re.compile(
    r"(?:^\s*withdrawn\b|\b(?:withdrawn\s+by|has\s+been\s+withdrawn|paper\s+(?:was\s+)?withdrawn|retracted\s+by|has\s+been\s+retracted)\b)",
    re.I,
)

_GENERIC_COLON_PREFIXES = frozenset(
    {
        "a",
        "an",
        "analysis",
        "appendix",
        "benchmark",
        "beyond",
        "chapter",
        "comment",
        "corrigendum",
        "dataset",
        "deep",
        "discussion",
        "editorial",
        "erratum",
        "evaluating",
        "exploring",
        "foreword",
        "framework",
        "introduction",
        "learning",
        "method",
        "model",
        "neural",
        "note",
        "notes",
        "on",
        "overview",
        "paper",
        "part",
        "preface",
        "reply",
        "report",
        "rethinking",
        "retraction",
        "review",
        "revisiting",
        "section",
        "study",
        "survey",
        "system",
        "the",
        "toward",
        "towards",
        "tutorial",
        "understanding",
        "update",
    }
)

_QUERY_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
        "via",
        "with",
    }
)


def _arxiv_base(identifier: str) -> str:
    if not isinstance(identifier, str) or not _ARXIV_ID_FULL_RE.fullmatch(identifier):
        raise ApiRequestError(f"Invalid arXiv identifier: {identifier!r}")
    return _VERSION_SUFFIX_RE.sub("", identifier)


def _normalize_arxiv_input(arxiv_id: str) -> str:
    extracted = extract_arxiv_id(arxiv_id)
    if not extracted:
        raise ApiRequestError(f"Invalid arXiv identifier: {arxiv_id!r}")
    _arxiv_base(extracted)
    return extracted


def _record_arxiv_id(record: dict[str, Any]) -> str:
    explicit = str(record.get("returned_identifier") or record.get("arxiv_id") or "").strip()
    if explicit and _ARXIV_ID_FULL_RE.fullmatch(explicit):
        return explicit
    from_url = extract_arxiv_id(str(record.get("url") or ""))
    doi = normalize_doi(str(record.get("doi") or "")).casefold()
    from_doi = doi.removeprefix("10.48550/arxiv.") if doi.startswith("10.48550/arxiv.") else ""
    if from_doi and not re.fullmatch(r"\d{4}\.\d{4,5}", from_doi):
        from_doi = ""
    if from_url and from_doi and _arxiv_base(from_url) != from_doi:
        return ""
    return from_url or from_doi


def _parse_arxiv_xml(text: str, *, context: str = "arXiv Atom API") -> ET.Element:
    """Safely parse arXiv XML while rejecting DOCTYPE/ENTITY declarations (XXE guard)."""
    if not isinstance(text, str) or _UNSAFE_XML_DECL_RE.search(text):
        raise ApiRequestError(f"Unsafe XML declaration rejected from {context}")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ApiRequestError(f"Invalid XML from {context}") from exc


def _is_arxiv_withdrawn(comment: str) -> bool:
    return bool(comment and _ARXIV_WITHDRAWN_RE.search(comment))


class _ArxivAbstractParser(HTMLParser):
    """Parse official arXiv citation_* meta tags, abstract blockquote, and submission history."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.fields: dict[str, list[str]] = {}
        self.history_parts: list[str] = []
        self.history_links: list[str] = []
        self.abstract_parts: list[str] = []
        self._history_depth: int = 0
        self._abstract_depth: int = 0
        self._skip_descriptor: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k.lower(): (v or "") for k, v in attrs}
        classes = set(values.get("class", "").split())
        if tag == "meta":
            name = values.get("name", "").lower()
            if name.startswith("citation_"):
                self.fields.setdefault(name, []).append(values.get("content", ""))
        if tag == "div":
            if self._history_depth:
                self._history_depth += 1
            elif "submission-history" in classes:
                self._history_depth = 1
        if self._history_depth and tag == "a" and values.get("href"):
            self.history_links.append(values["href"])
        if tag == "blockquote":
            if self._abstract_depth:
                self._abstract_depth += 1
            elif "abstract" in classes:
                self._abstract_depth = 1
        elif self._abstract_depth and tag == "span" and "descriptor" in classes:
            self._skip_descriptor += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self._history_depth:
            self._history_depth -= 1
        if tag == "blockquote" and self._abstract_depth:
            self._abstract_depth -= 1
        elif tag == "span" and self._skip_descriptor:
            self._skip_descriptor -= 1

    def handle_data(self, data: str) -> None:
        if self._history_depth:
            self.history_parts.append(data)
        if self._abstract_depth and not self._skip_descriptor:
            self.abstract_parts.append(data)


def _parse_arxiv_atom_entry(
    entry: ET.Element,
    *,
    requested_identifier: str,
    final_url: str,
) -> dict[str, Any]:
    """Parse one Atom ``<entry>`` into a normalized arXiv ``SourceRecord`` dict."""
    base = _arxiv_base(requested_identifier)
    url = clean_text(entry.findtext(f"{_ATOM_NS}id", ""))
    if "arxiv.org/api/errors" in url:
        summary = clean_text(entry.findtext(f"{_ATOM_NS}summary", ""))[:200]
        raise SourceNotFound(f"arXiv API error: {summary}")

    returned = extract_arxiv_id(url)
    if not returned or _arxiv_base(returned) != base:
        raise ApiRequestError("arXiv Atom API returned a different identifier")
    explicit = bool(_VERSION_SUFFIX_RE.search(requested_identifier))
    if explicit and returned != requested_identifier:
        raise ApiRequestError("arXiv Atom API returned a different requested version")

    title = clean_text(entry.findtext(f"{_ATOM_NS}title", ""))
    if not title or title.casefold() == "error":
        raise SourceNotFound(f"arXiv returned no valid title for {requested_identifier}")

    published = clean_text(entry.findtext(f"{_ATOM_NS}published", ""))
    updated = clean_text(entry.findtext(f"{_ATOM_NS}updated", ""))
    year = published[:4] if re.match(r"\d{4}", published) else ""
    authors = [
        name
        for node in entry.findall(f"{_ATOM_NS}author")
        for name in [clean_text(node.findtext(f"{_ATOM_NS}name", ""))]
        if name
    ]
    doi = normalize_doi(clean_text(entry.findtext(f"{_ARXIV_NS}doi", "")))
    returned_version_match = _VERSION_SUFFIX_RE.search(returned)

    pub_dates: dict[str, str] = {}
    if published:
        pub_dates["published"] = published[:10]
    if updated:
        pub_dates["updated"] = updated[:10]

    abstract = clean_text(entry.findtext(f"{_ATOM_NS}summary", ""))
    comment = clean_text(entry.findtext(f"{_ARXIV_NS}comment", ""))
    extra: dict[str, Any] = {
        "metadata_url": final_url,
        "requested_identifier": requested_identifier,
        "returned_identifier": returned,
        "requested_version": requested_identifier if explicit else None,
        "returned_version": returned_version_match.group() if returned_version_match else None,
        "date_basis": {
            "year_field": "atom:published",
            "published": published,
            "updated": updated,
        },
    }
    if abstract:
        extra["abstract"] = abstract
    if comment:
        extra["arxiv_comment"] = comment
        if _is_arxiv_withdrawn(comment):
            extra["withdrawn"] = True
            extra["withdrawal_notice"] = comment

    return SourceRecord(
        source="arxiv",
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        arxiv_id=returned,
        venue="arXiv",
        url=url,
        entry_type="misc",
        metadata_route="arxiv_atom",
        publication_dates=pub_dates,
        raw_id=returned,
        extra=extra,
    ).to_dict()


def _fetch_arxiv_atom(identifier: str) -> dict[str, Any]:
    """Fetch a single arXiv record from the official Atom API."""
    _arxiv_base(identifier)
    cache_id = f"arxiv-atom-v1:{identifier}"
    cache_status, cached_record = cache_get_entry(cache_id)
    if (
        cache_status == "ok"
        and isinstance(cached_record, dict)
        and cached_record.get("requested_identifier") == identifier
    ):
        return cached_record
    if cache_status == "not_found":
        raise SourceNotFound(f"arXiv cached not-found for {identifier}")

    query_url = f"{ARXIV_API_URL}?{urllib.parse.urlencode({'id_list': identifier})}"
    try:
        text, final_url = fetch_text_with_url(query_url)
    except SourceNotFound:
        cache_set_not_found(cache_id)
        raise
    final_host = (urllib.parse.urlsplit(final_url).hostname or "").casefold()
    if final_host not in _ARXIV_HOSTS:
        raise ApiRequestError("arXiv API redirected to an unexpected host")

    root = _parse_arxiv_xml(text, context="arXiv Atom API")

    entry = root.find(f"{_ATOM_NS}entry")
    if entry is None:
        cache_set_not_found(cache_id)
        raise SourceNotFound(f"arXiv returned no entry for {identifier}")

    try:
        record = _parse_arxiv_atom_entry(
            entry,
            requested_identifier=identifier,
            final_url=final_url,
        )
    except SourceNotFound:
        cache_set_not_found(cache_id)
        raise
    cache_set(cache_id, record)
    return record


def fetch_arxiv_batch(
    arxiv_ids: list[str],
    *,
    batch_size: int = 40,
) -> dict[str, dict[str, Any]]:
    """Batch pre-fetch arXiv Atom metadata via ``id_list`` chunks, reusing disk cache first.

    Returns a mapping keyed by both requested canonical IDs and versionless base IDs
    (plus exact returned version IDs), never inventing records for missing or errored IDs.
    """
    if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if not arxiv_ids:
        return {}

    chunk_limit = min(batch_size, 100)
    canonical_ids: list[str] = []
    seen_canonical: set[str] = set()
    for raw_id in arxiv_ids:
        extracted = extract_arxiv_id(raw_id)
        if not extracted or extracted in seen_canonical:
            continue
        try:
            _arxiv_base(extracted)
        except ApiRequestError:
            continue
        seen_canonical.add(extracted)
        canonical_ids.append(extracted)

    if not canonical_ids:
        return {}

    results: dict[str, dict[str, Any]] = {}
    uncached: list[str] = []

    for identifier in canonical_ids:
        base = _arxiv_base(identifier)
        cached, cached_record = cache_get(f"arxiv-atom-v1:{identifier}")
        if (
            cached
            and isinstance(cached_record, dict)
            and cached_record.get("requested_identifier") == identifier
        ):
            results[identifier] = cached_record
            if not _VERSION_SUFFIX_RE.search(identifier):
                results[base] = cached_record
            else:
                results.setdefault(base, cached_record)
            returned = _record_arxiv_id(cached_record)
            if returned:
                results.setdefault(returned, cached_record)
        else:
            uncached.append(identifier)

    if not uncached:
        return results

    chunks = [
        uncached[idx : idx + chunk_limit]
        for idx in range(0, len(uncached), chunk_limit)
    ]
    succeeded_chunks = 0
    first_error: ApiRequestError | None = None

    for chunk in chunks:
        query_url = (
            f"{ARXIV_API_URL}?"
            f"{urllib.parse.urlencode({'id_list': ','.join(chunk), 'max_results': len(chunk)})}"
        )
        try:
            text, final_url = fetch_text_with_url(
                query_url,
                timeout=20.0,
                max_bytes=4 * 1024 * 1024,
            )
            final_host = (urllib.parse.urlsplit(final_url).hostname or "").casefold()
            if final_host not in _ARXIV_HOSTS:
                raise ApiRequestError("arXiv API redirected to an unexpected host")
            root = _parse_arxiv_xml(text, context="arXiv Atom API")
        except ApiRequestError as exc:
            if first_error is None:
                first_error = exc
            continue

        succeeded_chunks += 1
        explicit_requested = {item for item in chunk if _VERSION_SUFFIX_RE.search(item)}
        unversioned_bases = {_arxiv_base(item) for item in chunk if not _VERSION_SUFFIX_RE.search(item)}

        for entry in root.findall(f"{_ATOM_NS}entry"):
            entry_url = clean_text(entry.findtext(f"{_ATOM_NS}id", ""))
            entry_title = clean_text(entry.findtext(f"{_ATOM_NS}title", ""))
            if not entry_url or "arxiv.org/api/errors" in entry_url or entry_title.casefold() == "error":
                continue
            returned = extract_arxiv_id(entry_url)
            if not returned:
                continue
            try:
                ret_base = _arxiv_base(returned)
            except ApiRequestError:
                continue

            if returned in explicit_requested:
                try:
                    rec_explicit = _parse_arxiv_atom_entry(
                        entry,
                        requested_identifier=returned,
                        final_url=final_url,
                    )
                except ApiRequestError:
                    rec_explicit = None
                if rec_explicit is not None:
                    cache_set(f"arxiv-atom-v1:{returned}", rec_explicit)
                    results[returned] = rec_explicit
                    if ret_base not in unversioned_bases:
                        results.setdefault(ret_base, rec_explicit)

            if ret_base in unversioned_bases:
                try:
                    rec_base = _parse_arxiv_atom_entry(
                        entry,
                        requested_identifier=ret_base,
                        final_url=final_url,
                    )
                except ApiRequestError:
                    rec_base = None
                if rec_base is not None:
                    cache_set(f"arxiv-atom-v1:{ret_base}", rec_base)
                    results[ret_base] = rec_base
                    results.setdefault(returned, rec_base)

    if succeeded_chunks == 0 and first_error is not None:
        raise first_error
    return results


def _fetch_arxiv_abstract_html(identifier: str) -> dict[str, Any]:
    """Fetch official citation_* meta tags and submission history from arxiv.org/abs."""
    base = _arxiv_base(identifier)
    cache_id = f"arxiv-abs-v1:{identifier}"
    cached, cached_record = cache_get(cache_id)
    if (
        cached
        and isinstance(cached_record, dict)
        and cached_record.get("requested_identifier") == identifier
    ):
        returned_cached = _record_arxiv_id(cached_record)
        if (
            returned_cached
            and _arxiv_base(returned_cached) == base
            and (not _VERSION_SUFFIX_RE.search(identifier) or returned_cached == identifier)
        ):
            return cached_record

    text, final_url = fetch_text_with_url(f"{ARXIV_ABS_URL}{identifier}")
    final_host = (urllib.parse.urlsplit(final_url).hostname or "").casefold()
    if final_host not in _ARXIV_HOSTS:
        raise ApiRequestError("arXiv abstract page redirected to an unexpected host")

    returned = extract_arxiv_id(final_url)
    if not returned or _arxiv_base(returned) != base:
        raise ApiRequestError("arXiv abstract page returned a different identifier")
    explicit = bool(_VERSION_SUFFIX_RE.search(identifier))
    if explicit and returned != identifier:
        raise ApiRequestError("arXiv abstract page returned a different requested version")

    parser = _ArxivAbstractParser()
    parser.feed(text)
    fields = parser.fields
    if fields.get("citation_arxiv_id") != [base] or not fields.get("citation_title"):
        raise ApiRequestError("arXiv abstract metadata lacks matching identifier or title")

    history_text = "".join(parser.history_parts)
    history: list[dict[str, Any]] = []
    for match in re.finditer(r"\[v([1-9]\d*)\]\s*([^\[]*)", history_text):
        date_match = re.search(
            r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),\s*\d{1,2}\s+[A-Za-z]{3}\s+\d{4}[^\n]*",
            match.group(2),
        )
        history.append(
            {
                "identifier": f"{base}v{match.group(1)}",
                "version": int(match.group(1)),
                "submitted_at": date_match.group().strip() if date_match else None,
            }
        )

    linked = {
        extract_arxiv_id(urllib.parse.urljoin(final_url, href))
        for href in parser.history_links
    }
    current_versions = [row["identifier"] for row in history if row["identifier"] not in linked]
    if len(current_versions) == 1:
        if explicit and current_versions[0] != identifier:
            raise ApiRequestError("arXiv page displays a different requested version")
        if not explicit and not _VERSION_SUFFIX_RE.search(returned):
            returned = current_versions[0]

    citation_date = clean_text((fields.get("citation_date") or [""])[0])
    online_date = clean_text((fields.get("citation_online_date") or [""])[0])
    year = citation_date[:4] if re.match(r"\d{4}(?:\D|$)", citation_date) else ""
    authors = [clean_text(a) for a in fields.get("citation_author", []) if clean_text(a)]
    doi = normalize_doi(clean_text((fields.get("citation_doi") or [""])[0]))
    returned_version_match = _VERSION_SUFFIX_RE.search(returned)

    pub_dates: dict[str, str] = {}
    if citation_date:
        pub_dates["citation_date"] = citation_date
    if online_date:
        pub_dates["citation_online_date"] = online_date

    raw_meta_abstract = clean_text((fields.get("citation_abstract") or [""])[0])
    raw_block_abstract = clean_text(" ".join(parser.abstract_parts))
    raw_block_abstract = re.sub(r"^Abstract\s*:\s*", "", raw_block_abstract, flags=re.I)
    html_abstract = raw_meta_abstract or raw_block_abstract

    extra: dict[str, Any] = {
        "metadata_url": final_url,
        "requested_identifier": identifier,
        "returned_identifier": returned,
        "requested_version": identifier if explicit else None,
        "returned_version": returned_version_match.group() if returned_version_match else None,
        "submission_history": history,
        "date_basis": {
            "year_field": "citation_date",
            "citation_date": citation_date,
            "citation_online_date": online_date,
        },
    }
    if html_abstract:
        extra["abstract"] = html_abstract

    source_name = "arxiv_version_html" if explicit else "arxiv_abstract_html"
    record = SourceRecord(
        source=source_name,
        title=clean_text(fields["citation_title"][0]),
        authors=authors,
        year=year,
        doi=doi,
        arxiv_id=returned,
        venue="arXiv",
        url=f"{ARXIV_ABS_URL}{returned}",
        entry_type="misc",
        metadata_route=source_name,
        publication_dates=pub_dates,
        raw_id=returned,
        extra=extra,
    ).to_dict()
    cache_set(cache_id, record)
    return record


def _fetch_datacite_arxiv(identifier: str) -> dict[str, Any] | None:
    """Fallback to the unversioned arXiv-assigned DataCite DOI (10.48550/arxiv.<id>)."""
    if not re.fullmatch(r"\d{4}\.\d{4,5}", identifier):
        return None
    doi = f"10.48550/arxiv.{identifier}"
    record = fetch_datacite_doi(doi)
    if record is None:
        return None
    returned_doi = normalize_doi(str(record.get("doi") or "")).casefold()
    returned_id = extract_arxiv_id(str(record.get("url") or ""))
    if returned_doi != doi or returned_id != identifier:
        raise ApiRequestError("DataCite returned a different arXiv identifier")
    return {
        **record,
        "source": "datacite_arxiv",
        "arxiv_id": identifier,
        "venue": "arXiv",
        "metadata_route": "datacite_arxiv",
    }


def fetch_arxiv_metadata(arxiv_id: str) -> dict[str, Any] | None:
    """Fetch arXiv metadata with Atom API -> abstract HTML -> DataCite DOI fallbacks.

    Returns ``None`` only when completed official lookups establish that the ID does not exist.
    Raises ``ApiRequestError`` when the ID is malformed or all attempted routes failed transiently.
    """
    identifier = _normalize_arxiv_input(arxiv_id)
    errors: list[ApiRequestError] = []

    try:
        return _fetch_arxiv_atom(identifier)
    except SourceNotFound:
        pass
    except ApiRequestError as exc:
        errors.append(exc)

    try:
        return _fetch_arxiv_abstract_html(identifier)
    except SourceNotFound:
        pass
    except ApiRequestError as exc:
        errors.append(exc)

    if re.fullmatch(r"\d{4}\.\d{4,5}", identifier):
        try:
            dc_record = _fetch_datacite_arxiv(identifier)
            if dc_record is not None:
                return dc_record
        except ApiRequestError as exc:
            errors.append(exc)

    if errors:
        raise errors[0]
    return None


def _fetch_concrete_arxiv_version(identifier: str) -> dict[str, Any]:
    """Fetch a specific versioned arXiv record (Atom API with HTML fallback)."""
    _arxiv_base(identifier)
    if not _VERSION_SUFFIX_RE.search(identifier):
        raise ApiRequestError("A concrete arXiv version (e.g. 2301.00001v1) is required")
    cache_id = f"arxiv-version-v1:{identifier}"
    cached, cached_record = cache_get(cache_id)
    if cached and isinstance(cached_record, dict) and _record_arxiv_id(cached_record) == identifier:
        return cached_record
    try:
        record = _fetch_arxiv_atom(identifier)
    except ApiRequestError:
        record = _fetch_arxiv_abstract_html(identifier)
    cache_set(cache_id, record)
    return record


def arxiv_history_metadata(
    arxiv_id: str,
    *,
    initial: dict[str, Any] | None = None,
    max_versions: int = 5,
    accept: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]:
    """Inspect up to ``max_versions`` (1..5) concrete versions (v1..v3 and recent) of an arXiv paper."""
    identifier = _normalize_arxiv_input(arxiv_id)
    base = _arxiv_base(identifier)
    if not isinstance(max_versions, int) or isinstance(max_versions, bool) or not 1 <= max_versions <= 5:
        raise ValueError("arXiv history requires max_versions between 1 and 5")

    initial_id = _record_arxiv_id(initial) if isinstance(initial, dict) else ""
    if initial_id and _arxiv_base(initial_id) != base:
        raise ApiRequestError("Initial arXiv evidence belongs to a different work")

    explicit = bool(_VERSION_SUFFIX_RE.search(identifier))
    history: list[dict[str, Any]] = list((initial or {}).get("submission_history") or [])
    latest_match = _VERSION_SUFFIX_RE.search(initial_id)
    latest_num = int(latest_match.group(1)) if latest_match else None
    discovery: dict[str, Any] | None = None

    is_current_atom = (
        isinstance(initial, dict)
        and initial.get("source") in {"arxiv", "arxiv_title"}
        and not _VERSION_SUFFIX_RE.search(str(initial.get("requested_identifier") or ""))
    )
    if not explicit and not history and (latest_num is None or latest_num > 4 or not is_current_atom):
        try:
            discovery = _fetch_arxiv_abstract_html(base)
            history = list(discovery.get("submission_history") or [])
            disc_id = _record_arxiv_id(discovery)
            disc_match = _VERSION_SUFFIX_RE.search(disc_id)
            if disc_match:
                latest_num = int(disc_match.group(1))
        except ApiRequestError:
            discovery = None

    known_versions = sorted(
        {
            row["version"]
            for row in history
            if isinstance(row, dict) and isinstance(row.get("version"), int) and row["version"] >= 1
        }
    )

    if explicit:
        selected = [identifier]
    else:
        recent = known_versions[-1] if known_versions else latest_num
        priority = [1, 2, 3]
        if recent and recent > 3:
            if recent > 4:
                priority.append(recent - 1)
            priority.append(recent)
        if known_versions:
            priority = [num for num in priority if num == 1 or num in known_versions]
        elif recent:
            priority = [num for num in priority if num <= recent]
        selected = [f"{base}v{num}" for num in dict.fromkeys(priority)][:max_versions]
        if max_versions >= 2 and recent and f"{base}v{recent}" not in selected:
            selected[-1] = f"{base}v{recent}"

    records: list[dict[str, Any]] = []
    for requested in selected:
        record: dict[str, Any] | None
        if initial is not None and initial_id == requested:
            record = initial
        elif discovery is not None and _record_arxiv_id(discovery) == requested:
            record = discovery
        else:
            try:
                record = _fetch_concrete_arxiv_version(requested)
            except ApiRequestError:
                continue
        if not record or _record_arxiv_id(record) != requested:
            continue
        records.append(record)
        if accept is not None and accept(record):
            break
    return records


def _is_distinctive_colon_prefix(prefix: str) -> bool:
    """Return True only when a colon prefix looks like a distinctive acronym or system brand.

    Examples returning True: ``BERT``, ``StructDiffusion``, ``LLaMA``, ``LoRA``, ``GPT-4``,
    ``ATISS``, ``vLLM``, ``ResNet-50``, ``3DGS``.
    Examples returning False: ``Survey``, ``Review``, ``Tutorial``, ``Attention``, ``Introduction``.
    """
    trimmed = prefix.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,29}", trimmed):
        return False
    if trimmed.casefold() in _GENERIC_COLON_PREFIXES:
        return False
    if not any(ch.isalpha() for ch in trimmed):
        return False
    uppercase_count = sum(1 for ch in trimmed if ch.isupper())
    has_digit_or_symbol = any(ch.isdigit() or ch in "-.+_" for ch in trimmed)
    return uppercase_count >= 2 or has_digit_or_symbol


def build_arxiv_title_query(title: str, *, author: str = "") -> str:
    """Build an arXiv Atom ``search_query`` string with smart colon-subtitle handling."""
    norm_full = normalize_title(title)
    if not norm_full:
        return ""

    words: list[str] = []
    colon_match = re.match(r"^\s*([^:\s]+)\s*:", title)
    if colon_match and _is_distinctive_colon_prefix(colon_match.group(1)):
        prefix_norm = normalize_title(colon_match.group(1))
        prefix_tokens = [tok for tok in prefix_norm.split() if len(tok) > 1]
        if prefix_tokens:
            words = prefix_tokens

    if not words:
        tokens = [tok for tok in norm_full.split() if len(tok) > 1 and tok not in _QUERY_STOP_WORDS]
        if not tokens:
            tokens = [tok for tok in norm_full.split() if len(tok) > 1] or norm_full.split()
        words = list(dict.fromkeys(tokens))[:8]

    query = " AND ".join(f'ti:"{word}"' for word in words)
    surname = first_author_surname(author)
    if surname:
        query += f' AND au:"{surname}"'
    return query


def _run_arxiv_search_query(query: str, *, limit: int) -> list[dict[str, Any]]:
    cache_id = f"arxiv-search-v1:{limit}:{query}"
    cached, cached_results = cache_get(cache_id)
    if cached and isinstance(cached_results, list):
        return list(cached_results)

    url = (
        f"{ARXIV_API_URL}?"
        f"{urllib.parse.urlencode({'search_query': query, 'start': 0, 'max_results': limit, 'sortBy': 'relevance'})}"
    )
    text, final_url = fetch_text_with_url(url)
    final_host = (urllib.parse.urlsplit(final_url).hostname or "").casefold()
    if final_host not in _ARXIV_HOSTS:
        raise ApiRequestError("arXiv search redirected to an unexpected host")

    root = _parse_arxiv_xml(text, context="arXiv search API")

    results: list[dict[str, Any]] = []
    for entry in root.findall(f"{_ATOM_NS}entry")[:limit]:
        entry_url = clean_text(entry.findtext(f"{_ATOM_NS}id", ""))
        entry_title = clean_text(entry.findtext(f"{_ATOM_NS}title", ""))
        if not entry_url or "arxiv.org/api/errors" in entry_url or entry_title.casefold() == "error":
            continue
        identifier = extract_arxiv_id(entry_url)
        if not identifier:
            continue
        try:
            _arxiv_base(identifier)
        except ApiRequestError:
            continue
        published = clean_text(entry.findtext(f"{_ATOM_NS}published", ""))
        updated = clean_text(entry.findtext(f"{_ATOM_NS}updated", ""))
        year = published[:4] if re.match(r"\d{4}", published) else ""
        authors = [
            name
            for node in entry.findall(f"{_ATOM_NS}author")
            for name in [clean_text(node.findtext(f"{_ATOM_NS}name", ""))]
            if name
        ]
        doi = normalize_doi(clean_text(entry.findtext(f"{_ARXIV_NS}doi", "")))
        pub_dates: dict[str, str] = {}
        if published:
            pub_dates["published"] = published[:10]
        if updated:
            pub_dates["updated"] = updated[:10]

        abstract = clean_text(entry.findtext(f"{_ATOM_NS}summary", ""))
        comment = clean_text(entry.findtext(f"{_ARXIV_NS}comment", ""))
        extra: dict[str, Any] = {
            "query": query,
            "returned_identifier": identifier,
            "date_basis": {
                "year_field": "atom:published",
                "published": published,
                "updated": updated,
            },
        }
        if abstract:
            extra["abstract"] = abstract
        if comment:
            extra["arxiv_comment"] = comment
            if _is_arxiv_withdrawn(comment):
                extra["withdrawn"] = True
                extra["withdrawal_notice"] = comment

        results.append(
            SourceRecord(
                source="arxiv_title",
                title=entry_title,
                authors=authors,
                year=year,
                doi=doi,
                arxiv_id=identifier,
                venue="arXiv",
                url=entry_url,
                entry_type="misc",
                metadata_route="arxiv_atom_search",
                publication_dates=pub_dates,
                raw_id=identifier,
                extra=extra,
            ).to_dict()
        )
    cache_set(cache_id, results)
    return results


def search_arxiv_candidates(
    title: str,
    *,
    author: str = "",
    max_results: int = 5,
) -> list[dict[str, Any]]:
    """Search arXiv Atom API by title (and optional first-author surname), cached with no-author retry."""
    query = build_arxiv_title_query(title, author=author)
    if not query:
        return []
    limit = max(1, min(int(max_results), 20))
    results = _run_arxiv_search_query(query, limit=limit)
    if results or ' AND au:"' not in query:
        return results
    relaxed_query = build_arxiv_title_query(title, author="")
    if not relaxed_query or relaxed_query == query:
        return results
    return _run_arxiv_search_query(relaxed_query, limit=limit)
