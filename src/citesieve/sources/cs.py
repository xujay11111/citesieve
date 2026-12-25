"""Computer-science bibliographic sources: OpenReview (v2+v1), ACL Anthology (SQLite FTS5), DBLP, Semantic Scholar."""

from __future__ import annotations

import gzip
import json
import os
import re
import sqlite3
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from citesieve.models import SourceRecord
from citesieve.sources._text import (
    clean_text,
    expand_latex_commands,
    normalize_doi,
    normalize_title,
    split_authors,
)
from citesieve.sources.http import (
    ApiRequestError,
    fetch_bytes_with_meta,
    fetch_text_with_url,
    http_get,
)
from citesieve.sources.runtime import cache_get, cache_set, current_runtime

OPENREVIEW_V2_SEARCH = "https://api2.openreview.net/notes/search"
OPENREVIEW_V1_SEARCH = "https://api.openreview.net/notes/search"
DBLP_SEARCH = "https://dblp.org/search/publ/api"
S2_SEARCH = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_PAPER = "https://api.semanticscholar.org/graph/v1/paper/"
S2_FIELDS = "title,authors,year,venue,externalIds,url,publicationTypes,abstract"
ACL_BIB_GZ = "https://aclanthology.org/anthology.bib.gz"
ACL_MAX_DOWNLOAD = 64 * 1024 * 1024

SUPPLEMENTARY_SOURCES: frozenset[str] = frozenset(
    {"dblp_title", "semantic_scholar_title", "acl_anthology_title"}
)

_YEAR_RE = re.compile(r"\b(19[5-9]\d|20\d\d)\b")
_ENTRY_HEADER_RE = re.compile(r"@([A-Za-z]+)\s*[{(]\s*([^,\s]+)\s*,")
_FTS_STOP_WORDS = frozenset(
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
        "with",
    }
)

_DBLP_TYPE_MAP: dict[str, str] = {
    "conference and workshop papers": "inproceedings",
    "journal articles": "article",
    "informal and other publications": "misc",
    "books and theses": "book",
    "parts in books or collections": "incollection",
}


def _bib_field(bibtex: str, name: str) -> str:
    """Read one braced or quoted field from a BibTeX string, respecting nested braces."""
    if not bibtex:
        return ""
    match = re.search(rf"\b{re.escape(name)}\s*=\s*\{{", bibtex, re.I)
    if not match:
        qmatch = re.search(rf'\b{re.escape(name)}\s*=\s*"([^"]*)"', bibtex, re.I)
        if qmatch:
            val = expand_latex_commands(qmatch.group(1))
            return clean_text(re.sub(r"[{}]", "", val))
        bare = re.search(rf"\b{re.escape(name)}\s*=\s*(\d{{4}})\b", bibtex, re.I)
        return bare.group(1) if bare else ""
    depth = 1
    start = match.end()
    for pos in range(start, len(bibtex)):
        ch = bibtex[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                val = expand_latex_commands(bibtex[start:pos])
                return clean_text(re.sub(r"[{}]", "", val))
    return ""


def _person(name: str) -> str:
    """Normalize 'Smith, Alice' -> 'Alice Smith' and strip DBLP numeric disambiguators."""
    cleaned = clean_text(name.replace("{", "").replace("}", ""))
    cleaned = re.sub(r"\s+\d{4}$", "", cleaned)
    if "," in cleaned:
        last, first = (part.strip() for part in cleaned.split(",", 1))
        cleaned = f"{first} {last}".strip()
    return cleaned


# ── OpenReview (API v2 + API v1 fallback/merge) ───────────────────────────────


def _openreview_venue_from_invitation(invitation: str) -> str:
    if not invitation:
        return ""
    match = re.match(r"^([A-Za-z0-9._-]+?)(?:\.cc|\.org)?/(\d{4})/", invitation)
    if match:
        venue_name = match.group(1).replace("_", " ").replace(".", " ")
        return f"{venue_name} {match.group(2)}"
    return ""


def _openreview_record(note: dict[str, Any], *, api_version: str = "v2") -> dict[str, Any]:
    content = note.get("content") if isinstance(note.get("content"), dict) else {}

    def value(key: str) -> Any:
        item = content.get(key)
        return item.get("value") if isinstance(item, dict) else item

    bibtex = str(value("_bibtex") or "")
    raw_title = value("title") or _bib_field(bibtex, "title")
    title = clean_text(str(raw_title or ""))

    raw_authors = value("authors")
    if isinstance(raw_authors, list):
        authors = [_person(str(a)) for a in raw_authors if isinstance(a, str) and clean_text(a)]
    else:
        bib_authors = _bib_field(bibtex, "author")
        authors = [_person(a) for a in split_authors(bib_authors) if clean_text(a)]

    raw_venue = clean_text(str(value("venue") or ""))
    if not raw_venue:
        raw_venue = _bib_field(bibtex, "booktitle") or _bib_field(bibtex, "journal")
    if not raw_venue:
        invitations = note.get("invitations")
        first_inv = (
            invitations[0]
            if isinstance(invitations, list) and invitations
            else str(note.get("invitation") or "")
        )
        raw_venue = _openreview_venue_from_invitation(str(first_inv))

    year_match = _YEAR_RE.search(raw_venue) or _YEAR_RE.search(_bib_field(bibtex, "year"))
    year = year_match.group(1) if year_match else ""
    if not year:
        ts = note.get("pdate") or note.get("cdate") or note.get("tcdate")
        if isinstance(ts, (int, float)) and ts > 0:
            year = str(time.gmtime(ts / 1000.0).tm_year)

    html_link = str(value("html") or "")
    doi = normalize_doi(html_link) if re.match(r"^https?://(?:dx\.)?doi\.org/", html_link, re.I) else ""
    venueid = str(value("venueid") or "")
    forum_id = str(note.get("forum") or note.get("id") or "")
    url = f"https://openreview.net/forum?id={forum_id}" if forum_id else ""

    cleaned_venue = re.sub(r"^Submitted to\s+", "", raw_venue, flags=re.I).strip()
    venue_cf = raw_venue.casefold()
    venueid_cf = venueid.casefold()
    is_withdrawn_or_rejected = (
        "withdrawn" in venue_cf
        or "desk rejected" in venue_cf
        or "rejected" in venue_cf
        or "withdrawn" in venueid_cf
        or "rejected" in venueid_cf
        or "desk_rejected" in venueid_cf
    )
    submission_only = venue_cf.startswith("submitted to") or is_withdrawn_or_rejected
    route = (
        "dblp_via_openreview"
        if venueid.startswith("dblp.org")
        else f"openreview_{api_version}"
    )
    entry_type = "inproceedings" if (cleaned_venue and not submission_only) else "misc"
    raw_abstract = value("abstract")
    abstract = clean_text(raw_abstract) if isinstance(raw_abstract, str) else ""

    extra: dict[str, Any] = {
        "openreview_venue": raw_venue,
        "submission_only": submission_only,
        "openreview_api": api_version,
    }
    if is_withdrawn_or_rejected:
        extra["withdrawn"] = True
    if abstract:
        extra["abstract"] = abstract

    return SourceRecord(
        source="openreview_title",
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        venue=cleaned_venue,
        url=url,
        entry_type=entry_type,
        metadata_route=route,
        raw_id=forum_id,
        extra=extra,
    ).to_dict()


def _query_openreview_endpoint(
    endpoint: str,
    title: str,
    *,
    fetch_limit: int,
    api_version: str,
) -> list[dict[str, Any]]:
    data = http_get(
        endpoint,
        params={"term": title, "limit": fetch_limit, "source": "forum"},
        timeout=15.0,
    )
    if not isinstance(data, dict) or not isinstance(data.get("notes"), list):
        raise ApiRequestError(f"OpenReview {api_version} returned no usable search response")
    records = [
        _openreview_record(note, api_version=api_version)
        for note in data["notes"]
        if isinstance(note, dict)
    ]
    # Double-blind anonymous submissions cannot confirm or contradict authorship.
    return [
        rec
        for rec in records
        if rec["title"] and rec["authors"] and set(rec["authors"]) != {"Anonymous"}
    ]


def _query_is_recent_v2_only(title: str, year: str | int | None = None) -> bool:
    """Return True if the query clearly targets a >= 2024 paper (OpenReview v2 only)."""
    if year is not None:
        m = _YEAR_RE.search(str(year))
        if m and int(m.group(1)) >= 2024:
            return True
    years = [int(y) for y in _YEAR_RE.findall(title)]
    return bool(years) and min(years) >= 2024


def search_openreview(
    title: str,
    *,
    limit: int = 5,
    year: str | int | None = None,
) -> list[dict[str, Any]]:
    """Search OpenReview API v2 and selectively fall back to API v1 for pre-2024 venues."""
    cleaned = clean_text(title)
    if not cleaned:
        return []
    cap = max(1, min(int(limit), 20))
    fetch_limit = max(8, cap * 2)
    norm_q = normalize_title(cleaned)

    v2_records = _query_openreview_endpoint(
        OPENREVIEW_V2_SEARCH, cleaned, fetch_limit=fetch_limit, api_version="v2"
    )
    v1_records: list[dict[str, Any]] = []

    best_v2_score = max(
        (fuzz.token_sort_ratio(norm_q, normalize_title(rec["title"])) for rec in v2_records),
        default=0.0,
    )
    need_v1 = best_v2_score < 92.0 and not _query_is_recent_v2_only(cleaned, year=year)
    if need_v1:
        try:
            v1_records = _query_openreview_endpoint(
                OPENREVIEW_V1_SEARCH, cleaned, fetch_limit=fetch_limit, api_version="v1"
            )
        except ApiRequestError:
            v1_records = []

    merged: dict[str, dict[str, Any]] = {}
    for rec in [*v2_records, *v1_records]:
        dedupe_key = str(rec.get("raw_id") or "") or f"{normalize_title(rec['title'])}|{rec.get('year', '')}"
        existing = merged.get(dedupe_key)
        if existing is None:
            merged[dedupe_key] = rec
        elif existing.get("submission_only") and not rec.get("submission_only"):
            merged[dedupe_key] = rec

    ranked = sorted(
        merged.values(),
        key=lambda rec: (
            fuzz.token_sort_ratio(norm_q, normalize_title(rec["title"])),
            not bool(rec.get("submission_only")),
        ),
        reverse=True,
    )
    return ranked[:cap]


# ── ACL Anthology (local SQLite FTS5 index, zero silent network downloads) ───


def acl_index_path(index_path: Path | None = None) -> Path:
    """Resolve the local SQLite FTS5 path for the ACL Anthology index."""
    if index_path is not None:
        return Path(index_path)
    env_override = os.environ.get("CITESIEVE_ACL_INDEX", "").strip()
    if env_override:
        return Path(env_override)
    rt = current_runtime()
    if rt is not None and rt.cache_dir is not None:
        return rt.cache_dir / "acl_anthology.sqlite3"
    return Path.home() / ".cache" / "citesieve" / "acl_anthology.sqlite3"


def parse_anthology_bib(bib_text: str) -> list[dict[str, Any]]:
    """Parse ACL Anthology BibTeX entries into compact index rows."""
    records: list[dict[str, Any]] = []
    if not isinstance(bib_text, str) or not bib_text.strip():
        return records
    for block in re.split(r"(?:^|\n)(?=@)", bib_text):
        stripped = block.strip()
        if not stripped.startswith("@"):
            continue
        header = _ENTRY_HEADER_RE.match(stripped)
        if not header:
            continue
        entry_type = header.group(1).lower()
        cite_key = header.group(2).strip()
        if entry_type in {"proceedings", "string", "preamble", "comment"}:
            continue
        title = _bib_field(stripped, "title")
        if not title:
            continue
        norm_title = normalize_title(title)
        if not norm_title:
            continue
        year = _bib_field(stripped, "year")
        year = year if re.fullmatch(r"\d{4}", year) else ""
        authors = [_person(a) for a in split_authors(_bib_field(stripped, "author")) if clean_text(a)]
        venue = _bib_field(stripped, "booktitle") or _bib_field(stripped, "journal")
        doi = normalize_doi(_bib_field(stripped, "doi"))
        url = _bib_field(stripped, "url")
        pages = _bib_field(stripped, "pages")
        publisher = _bib_field(stripped, "publisher")
        records.append(
            {
                "cite_key": cite_key,
                "title": title,
                "norm_title": norm_title,
                "authors": authors,
                "year": year,
                "venue": venue,
                "doi": doi,
                "url": url,
                "entry_type": entry_type,
                "pages": pages,
                "publisher": publisher,
            }
        )
    return records


def _download_anthology_bib() -> str:
    raw, _final_url, _headers = fetch_bytes_with_meta(
        ACL_BIB_GZ,
        timeout=120.0,
        max_bytes=ACL_MAX_DOWNLOAD,
        retries=2,
    )
    try:
        return gzip.decompress(raw).decode("utf-8", errors="replace")
    except OSError as exc:
        raise ApiRequestError(f"Failed to decompress ACL Anthology archive: {exc}") from exc


def update_acl_index(
    index_path: Path | None = None,
    *,
    bib_text: str | None = None,
) -> dict[str, Any]:
    """Explicitly build or rebuild the local SQLite FTS5 ACL Anthology title index."""
    target = acl_index_path(index_path)
    source_desc = "inline" if bib_text is not None else ACL_BIB_GZ
    raw_bib = bib_text if bib_text is not None else _download_anthology_bib()
    records = parse_anthology_bib(raw_bib)
    built_at = time.time()

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=target.parent,
            delete=False,
            prefix=".tmp-acl-",
            suffix=".sqlite3",
        ) as handle:
            tmp_path = Path(handle.name)

        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute(
                """
                CREATE TABLE papers (
                    id INTEGER PRIMARY KEY,
                    cite_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    norm_title TEXT NOT NULL,
                    authors_json TEXT NOT NULL,
                    year TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    doi TEXT NOT NULL,
                    url TEXT NOT NULL,
                    entry_type TEXT NOT NULL,
                    pages TEXT NOT NULL,
                    publisher TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE papers_fts USING fts5(
                    norm_title,
                    title,
                    content='papers',
                    content_rowid='id',
                    tokenize='unicode61 remove_diacritics 2'
                )
                """
            )
            conn.executemany(
                """
                INSERT INTO papers (
                    cite_key, title, norm_title, authors_json, year,
                    venue, doi, url, entry_type, pages, publisher
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        rec["cite_key"],
                        rec["title"],
                        rec["norm_title"],
                        json.dumps(rec["authors"], ensure_ascii=False),
                        rec["year"],
                        rec["venue"],
                        rec["doi"],
                        rec["url"],
                        rec["entry_type"],
                        rec["pages"],
                        rec["publisher"],
                    )
                    for rec in records
                ],
            )
            conn.execute("INSERT INTO papers_fts(papers_fts) VALUES('rebuild')")
            conn.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                [
                    ("schema_version", "1"),
                    ("built_at", str(built_at)),
                    ("count", str(len(records))),
                    ("source", source_desc),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    return {
        "path": str(target),
        "count": len(records),
        "built_at": built_at,
        "source": source_desc,
    }


def _acl_ro_uri(target: Path) -> str:
    return f"{target.resolve().as_uri()}?mode=ro"


def inspect_acl_index(index_path: Path | None = None) -> dict[str, Any]:
    """Return readiness and record count for the local ACL Anthology index without network I/O."""
    target = acl_index_path(index_path)
    if not target.is_file():
        return {"ready": False, "path": str(target), "count": 0, "built_at": None}
    try:
        conn = sqlite3.connect(_acl_ro_uri(target), uri=True)
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            count = int(meta.get("count", 0))
            built_at = float(meta["built_at"]) if "built_at" in meta else None
            return {"ready": True, "path": str(target), "count": count, "built_at": built_at}
        finally:
            conn.close()
    except (sqlite3.Error, ValueError, OSError):
        return {"ready": False, "path": str(target), "count": 0, "built_at": None}


def search_acl_anthology(title: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Query the local SQLite FTS5 ACL Anthology index; return ``[]`` immediately if absent."""
    target = acl_index_path()
    if not target.is_file():
        return []

    norm_q = normalize_title(title)
    if not norm_q:
        return []

    raw_tokens = [tok for tok in norm_q.split() if len(tok) > 1 and tok not in _FTS_STOP_WORDS]
    if not raw_tokens:
        raw_tokens = [tok for tok in norm_q.split() if tok]
    tokens = list(dict.fromkeys(raw_tokens))[:12]
    if not tokens:
        return []

    fts_expr = " OR ".join('"' + tok.replace('"', "") + '"' for tok in tokens)
    cap = max(1, min(int(limit), 25))
    fetch_cap = max(30, cap * 6)

    try:
        conn = sqlite3.connect(_acl_ro_uri(target), uri=True)
        try:
            rows = conn.execute(
                """
                SELECT
                    p.cite_key, p.title, p.norm_title, p.authors_json,
                    p.year, p.venue, p.doi, p.url, p.entry_type, p.pages, p.publisher
                FROM papers_fts
                JOIN papers AS p ON p.id = papers_fts.rowid
                WHERE papers_fts MATCH ?
                ORDER BY bm25(papers_fts)
                LIMIT ?
                """,
                (fts_expr, fetch_cap),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise ApiRequestError(f"ACL Anthology SQLite index error: {exc}") from exc

    scored: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        cite_key, rec_title, rec_norm, authors_json, year, venue, doi, url, entry_type, pages, publisher = row
        score = float(fuzz.token_sort_ratio(norm_q, rec_norm or normalize_title(rec_title)))
        if score < 60.0:
            continue
        try:
            authors = json.loads(authors_json)
            if not isinstance(authors, list):
                authors = []
        except ValueError:
            authors = []
        record = SourceRecord(
            source="acl_anthology_title",
            title=rec_title,
            authors=[str(a) for a in authors if a],
            year=year,
            doi=doi,
            venue=venue,
            url=url,
            entry_type=entry_type,
            pages=pages,
            publisher=publisher,
            metadata_route="acl_anthology_fts5",
            raw_id=cite_key,
        ).to_dict()
        scored.append((score, record))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [record for _, record in scored[:cap]]


# ── DBLP ──────────────────────────────────────────────────────────────────────


def _dblp_record(info: dict[str, Any]) -> dict[str, Any]:
    raw_authors = (info.get("authors") or {}).get("author") if isinstance(info.get("authors"), dict) else []
    if isinstance(raw_authors, dict):
        raw_authors = [raw_authors]
    elif not isinstance(raw_authors, list):
        raw_authors = []

    authors: list[str] = []
    for item in raw_authors:
        name = item.get("text", "") if isinstance(item, dict) else str(item or "")
        normalized = _person(name)
        if normalized:
            authors.append(normalized)

    raw_year = str(info.get("year") or "").strip()
    year = raw_year if re.fullmatch(r"\d{4}", raw_year) else ""

    raw_venue = info.get("venue", "")
    if isinstance(raw_venue, list):
        venue = clean_text(" ".join(str(v) for v in raw_venue if v))
    else:
        venue = clean_text(str(raw_venue or ""))

    dblp_type = clean_text(str(info.get("type") or ""))
    entry_type = _DBLP_TYPE_MAP.get(dblp_type.casefold(), "")
    doi = normalize_doi(str(info.get("doi") or ""))
    raw_ee = info.get("ee")
    ee_url = ""
    if isinstance(raw_ee, list):
        for item in raw_ee:
            if isinstance(item, str) and clean_text(item):
                ee_url = clean_text(item)
                break
            if isinstance(item, dict) and clean_text(item.get("text")):
                ee_url = clean_text(item.get("text"))
                break
    elif isinstance(raw_ee, dict):
        ee_url = clean_text(raw_ee.get("text"))
    elif isinstance(raw_ee, str):
        ee_url = clean_text(raw_ee)
    url = clean_text(str(info.get("url") or "")) or ee_url

    return SourceRecord(
        source="dblp_title",
        title=clean_text(str(info.get("title") or "")).rstrip("."),
        authors=authors,
        year=year,
        doi=doi,
        venue=venue,
        url=url,
        entry_type=entry_type,
        volume=clean_text(str(info.get("volume") or "")),
        number=clean_text(str(info.get("number") or "")),
        pages=clean_text(str(info.get("pages") or "")),
        raw_id=clean_text(str(info.get("key") or "")),
        extra={"dblp_type": dblp_type} if dblp_type else {},
    ).to_dict()


def search_dblp(title: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Search DBLP publications JSON API with bot-challenge pause handling."""
    cleaned = clean_text(title)
    if not cleaned:
        return []
    cap = max(1, min(int(limit), 25))
    url = f"{DBLP_SEARCH}?{urllib.parse.urlencode({'q': cleaned, 'format': 'json', 'h': cap})}"
    cached, value = cache_get(url)
    if not cached:
        text, _final_url = fetch_text_with_url(url, timeout=12.0)
        if "not a bot" in text[:2000].casefold() or text.lstrip().startswith("<"):
            rt = current_runtime()
            if rt is not None:
                rt.pause_source("dblp.org", 3600.0, "DBLP returned an anti-bot challenge page")
            raise ApiRequestError("DBLP returned an anti-bot challenge page")
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise ApiRequestError("DBLP returned invalid JSON") from exc
        cache_set(url, value)

    if not isinstance(value, dict):
        raise ApiRequestError("DBLP returned malformed search response")
    hits_container = ((value.get("result") or {}).get("hits") or {})
    hits = hits_container.get("hit") or []
    if isinstance(hits, dict):
        hits = [hits]
    if not isinstance(hits, list):
        return []
    return [
        _dblp_record(hit.get("info") or {})
        for hit in hits[:cap]
        if isinstance(hit, dict) and isinstance(hit.get("info"), dict)
    ]


# ── Semantic Scholar ──────────────────────────────────────────────────────────


def _semantic_scholar_record(paper: dict[str, Any]) -> dict[str, Any]:
    ids = paper.get("externalIds") if isinstance(paper.get("externalIds"), dict) else {}
    arxiv_id = clean_text(str(ids.get("ArXiv") or ""))
    doi = normalize_doi(str(ids.get("DOI") or ""))
    raw_authors = paper.get("authors")
    authors = [
        clean_text(author.get("name"))
        for author in (raw_authors if isinstance(raw_authors, list) else [])
        if isinstance(author, dict) and clean_text(author.get("name"))
    ]
    raw_year = paper.get("year")
    year_str = str(raw_year).strip() if raw_year is not None else ""
    year = year_str if re.fullmatch(r"\d{4}", year_str) else ""

    pub_types = paper.get("publicationTypes")
    entry_type = ""
    if isinstance(pub_types, list):
        lowered = {str(p).casefold() for p in pub_types}
        if "conference" in lowered:
            entry_type = "inproceedings"
        elif "journalarticle" in lowered:
            entry_type = "article"

    url = f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else clean_text(str(paper.get("url") or ""))
    abstract = clean_text(paper.get("abstract"))
    extra: dict[str, Any] = {}
    if abstract:
        extra["abstract"] = abstract
    return SourceRecord(
        source="semantic_scholar_title",
        title=clean_text(str(paper.get("title") or "")),
        authors=authors,
        year=year,
        doi=doi,
        arxiv_id=arxiv_id,
        venue=clean_text(str(paper.get("venue") or "")),
        url=url,
        entry_type=entry_type,
        raw_id=clean_text(str(paper.get("paperId") or "")),
        extra=extra,
    ).to_dict()


def _semantic_scholar_headers() -> dict[str, str] | None:
    rt = current_runtime()
    api_key = (
        rt.credential_for("api.semanticscholar.org")
        if rt is not None
        else os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    )
    return {"x-api-key": api_key} if api_key else None


def fetch_semantic_scholar_paper(paper_id: str) -> dict[str, Any] | None:
    """Fetch a single Semantic Scholar paper by ID (e.g. ``DOI:...``, ``ARXIV:...``, ``PMID:...``)."""
    cleaned = clean_text(paper_id)
    if not cleaned:
        return None
    endpoint = f"{S2_PAPER}{urllib.parse.quote(cleaned, safe=':/')}"
    data = http_get(
        endpoint,
        params={"fields": S2_FIELDS},
        timeout=12.0,
        headers=_semantic_scholar_headers(),
    )
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ApiRequestError("Semantic Scholar returned malformed paper metadata")
    record = _semantic_scholar_record(data)
    record["source"] = "semantic_scholar"
    return record


def search_semantic_scholar(title: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Search Semantic Scholar Graph API using per-runtime credential isolation."""
    cleaned = clean_text(title)
    if not cleaned:
        return []
    cap = max(1, min(int(limit), 20))
    data = http_get(
        S2_SEARCH,
        params={
            "query": cleaned,
            "limit": cap,
            "fields": S2_FIELDS,
        },
        timeout=15.0,
        headers=_semantic_scholar_headers(),
    )
    if not isinstance(data, dict) or not isinstance(data.get("data", []), list):
        raise ApiRequestError("Semantic Scholar returned no usable search response")
    return [
        _semantic_scholar_record(paper)
        for paper in (data.get("data") or [])[:cap]
        if isinstance(paper, dict)
    ]
