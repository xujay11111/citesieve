"""Optional local SQLite index for the Crossref / Retraction Watch dataset."""

from __future__ import annotations

import csv
import io
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from citesieve.sources._text import clean_text, normalize_doi, normalize_title
from citesieve.sources.http import fetch_bytes_with_meta
from citesieve.sources.runtime import Runtime, current_runtime, use_runtime

DEFAULT_RETRACTION_WATCH_URL = (
    "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv"
)
RETRACTION_WATCH_MAX_DOWNLOAD = 128 * 1024 * 1024

_PLACEHOLDER_DOIS = frozenset({"", "unavailable", "n/a", "na", "none", "null", "0", "-"})
_VALID_PMID_RE = re.compile(r"^[1-9]\d{0,11}$")


def _normalize_rw_doi(raw: Any) -> str:
    """Normalize a Retraction Watch DOI, rejecting placeholders like 'unavailable'."""
    if not isinstance(raw, str):
        return ""
    cleaned = normalize_doi(raw).strip()
    if cleaned.casefold() in _PLACEHOLDER_DOIS:
        return ""
    if not cleaned.startswith("10."):
        return ""
    return cleaned


def _normalize_rw_pmid(raw: Any) -> str:
    """Normalize a PubMed ID, rejecting empty or zero placeholders."""
    if raw is None:
        return ""
    cleaned = re.sub(r"^pmid:\s*", "", str(raw).strip(), flags=re.I).strip()
    return cleaned if _VALID_PMID_RE.fullmatch(cleaned) else ""


def _clean_reason(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    parts = [clean_text(segment) for segment in raw.split(";")]
    return "; ".join(part for part in parts if part)


def _ro_uri(target: Path) -> str:
    return f"{target.resolve().as_uri()}?mode=ro"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def retraction_watch_index_path(runtime: Runtime | None = None) -> Path:
    """Resolve the local SQLite path for the optional Retraction Watch index."""
    env_override = os.environ.get("CITESIEVE_RETRACTION_WATCH_INDEX", "").strip()
    if env_override:
        return Path(env_override)
    rt = runtime if runtime is not None else current_runtime()
    if rt is not None and rt.cache_dir is not None:
        return rt.cache_dir / "retraction_watch.sqlite3"
    return Path.home() / ".cache" / "citesieve" / "retraction_watch.sqlite3"


def inspect_retraction_watch_index(runtime: Runtime | None = None) -> dict[str, Any]:
    """Return status, record count, timestamp, and file size for the local index without network I/O."""
    target = retraction_watch_index_path(runtime)
    if not target.is_file():
        return {
            "exists": False,
            "path": str(target),
            "records": 0,
            "updated_at": None,
            "size_bytes": 0,
        }
    try:
        size_bytes = target.stat().st_size
        conn = sqlite3.connect(_ro_uri(target), uri=True)
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            if "records" in meta:
                records = int(meta["records"])
            else:
                records = int(conn.execute("SELECT COUNT(*) FROM retractions").fetchone()[0])
            updated_at = meta.get("updated_at") or None
            return {
                "exists": True,
                "path": str(target),
                "records": records,
                "updated_at": updated_at,
                "size_bytes": size_bytes,
            }
        finally:
            conn.close()
    except (sqlite3.Error, ValueError, OSError):
        return {
            "exists": False,
            "path": str(target),
            "records": 0,
            "updated_at": None,
            "size_bytes": 0,
        }


def _row_field(row: dict[str, str | None], *names: str) -> str:
    for name in names:
        val = row.get(name)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def build_retraction_watch_index_from_csv(csv_text: str, target_path: Path) -> dict[str, Any]:
    """Parse Retraction Watch CSV text and atomically build a read-optimized SQLite index."""
    target = Path(target_path)
    updated_at = _utc_now_iso()

    parsed_rows: list[tuple[str, str, str, str, str, str, str, str, str, str]] = []
    cleaned_csv = (csv_text or "").lstrip("\ufeff")
    if cleaned_csv.strip():
        reader = csv.DictReader(io.StringIO(cleaned_csv))
        if reader.fieldnames:
            reader.fieldnames = [
                name.strip() if isinstance(name, str) else "" for name in reader.fieldnames
            ]
        for raw_row in reader:
            if not isinstance(raw_row, dict):
                continue
            record_id = clean_text(_row_field(raw_row, "Record ID", "RecordID"))
            title = clean_text(_row_field(raw_row, "Title"))
            norm_title = normalize_title(title)
            original_doi = _normalize_rw_doi(_row_field(raw_row, "OriginalPaperDOI"))
            norm_doi = original_doi.casefold()
            pmid = _normalize_rw_pmid(_row_field(raw_row, "OriginalPaperPubMedID"))
            retraction_doi = _normalize_rw_doi(_row_field(raw_row, "RetractionDOI"))
            retraction_date = clean_text(_row_field(raw_row, "RetractionDate"))
            retraction_nature = clean_text(_row_field(raw_row, "RetractionNature"))
            reason = _clean_reason(_row_field(raw_row, "Reason"))

            if not (record_id or norm_doi or pmid or norm_title):
                continue

            parsed_rows.append(
                (
                    record_id,
                    title,
                    norm_title,
                    original_doi,
                    norm_doi,
                    pmid,
                    retraction_doi,
                    retraction_date,
                    retraction_nature,
                    reason,
                )
            )

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=target.parent,
            delete=False,
            prefix=".tmp-rw-",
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
                CREATE TABLE retractions (
                    id INTEGER PRIMARY KEY,
                    record_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    norm_title TEXT NOT NULL,
                    original_doi TEXT NOT NULL,
                    norm_doi TEXT NOT NULL,
                    pmid TEXT NOT NULL,
                    retraction_doi TEXT NOT NULL,
                    retraction_date TEXT NOT NULL,
                    retraction_nature TEXT NOT NULL,
                    reason TEXT NOT NULL
                )
                """
            )
            conn.executemany(
                """
                INSERT INTO retractions (
                    record_id, title, norm_title, original_doi, norm_doi,
                    pmid, retraction_doi, retraction_date, retraction_nature, reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                parsed_rows,
            )
            conn.execute(
                "CREATE INDEX idx_retractions_doi ON retractions(norm_doi) WHERE norm_doi != ''"
            )
            conn.execute(
                "CREATE INDEX idx_retractions_pmid ON retractions(pmid) WHERE pmid != ''"
            )
            conn.execute(
                "CREATE INDEX idx_retractions_title ON retractions(norm_title) WHERE norm_title != ''"
            )
            conn.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                [
                    ("schema_version", "1"),
                    ("records", str(len(parsed_rows))),
                    ("updated_at", updated_at),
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
        "exists": True,
        "path": str(target),
        "records": len(parsed_rows),
        "updated_at": updated_at,
        "size_bytes": target.stat().st_size,
    }


def update_retraction_watch_index(
    runtime: Runtime | None = None,
    *,
    csv_url: str | None = None,
) -> dict[str, Any]:
    """Download the Retraction Watch CSV with SSRF/size guards and atomically rebuild the SQLite index."""
    url = (csv_url or "").strip() or DEFAULT_RETRACTION_WATCH_URL
    target = retraction_watch_index_path(runtime)

    def _download() -> tuple[bytes, dict[str, str]]:
        raw, _final_url, resp_headers = fetch_bytes_with_meta(
            url,
            timeout=120.0,
            max_bytes=RETRACTION_WATCH_MAX_DOWNLOAD,
            retries=2,
        )
        return raw, resp_headers

    if runtime is not None:
        with use_runtime(runtime):
            raw_bytes, resp_headers = _download()
    else:
        raw_bytes, resp_headers = _download()

    charset = resp_headers.get("_charset") or "utf-8"
    try:
        csv_text = raw_bytes.decode(charset, errors="replace")
    except LookupError:
        csv_text = raw_bytes.decode("utf-8", errors="replace")

    summary = build_retraction_watch_index_from_csv(csv_text, target)
    return {**summary, "source": url}


def _classify_nature(nature: str) -> tuple[bool, bool, int]:
    """Return ``(retracted, expression_of_concern, severity_rank)`` for ``RetractionNature``."""
    nature_cf = clean_text(nature).casefold()
    if nature_cf == "retraction":
        return True, False, 2
    if "expression of concern" in nature_cf:
        return False, True, 1
    return False, False, 0


def _format_retraction_notice(
    *,
    nature: str,
    retraction_date: str,
    retraction_doi: str,
    reason: str,
) -> str:
    label = nature or "Retraction notice"
    meta_parts: list[str] = []
    if retraction_date:
        meta_parts.append(retraction_date)
    if retraction_doi:
        meta_parts.append(f"DOI: {retraction_doi}")
    notice = f"{label} ({'; '.join(meta_parts)})" if meta_parts else label
    if reason:
        notice = f"{notice}: {reason}"
    return notice


def _row_to_result(row: tuple[str, str, str, str, str]) -> dict[str, Any]:
    record_id, retraction_doi, retraction_date, retraction_nature, reason = row
    retracted, expression_of_concern, _rank = _classify_nature(retraction_nature)
    notice = _format_retraction_notice(
        nature=retraction_nature,
        retraction_date=retraction_date,
        retraction_doi=retraction_doi,
        reason=reason,
    )
    return {
        "source": "retraction_watch",
        "retracted": retracted,
        "expression_of_concern": expression_of_concern,
        "retraction_nature": retraction_nature,
        "retraction_notice": notice,
        "retraction_doi": retraction_doi,
        "retraction_date": retraction_date,
        "retraction_reason": reason,
        "record_id": record_id,
    }


def _select_best_row(
    rows: list[tuple[str, str, str, str, str]],
) -> tuple[str, str, str, str, str]:
    return max(
        rows,
        key=lambda r: (_classify_nature(r[3])[2], r[2]),
    )


def lookup_retraction_watch(
    *,
    doi: str = "",
    pmid: str = "",
    title: str = "",
    runtime: Runtime | None = None,
) -> dict[str, Any] | None:
    """Perform an O(1) read-only local SQLite lookup by DOI, then PMID, then exact normalized title.

    Returns ``None`` silently if the local index database does not exist or has no match.
    """
    target = retraction_watch_index_path(runtime)
    if not target.is_file():
        return None

    norm_doi = _normalize_rw_doi(doi).casefold()
    norm_pmid = _normalize_rw_pmid(pmid)
    norm_title = normalize_title(title)
    if not (norm_doi or norm_pmid or norm_title):
        return None

    select_cols = (
        "SELECT record_id, retraction_doi, retraction_date, retraction_nature, reason "
        "FROM retractions"
    )
    try:
        conn = sqlite3.connect(_ro_uri(target), uri=True)
        try:
            if norm_doi:
                rows = conn.execute(
                    f"{select_cols} WHERE norm_doi = ?", (norm_doi,)
                ).fetchall()
                if rows:
                    return _row_to_result(_select_best_row(rows))
            if norm_pmid:
                rows = conn.execute(
                    f"{select_cols} WHERE pmid = ?", (norm_pmid,)
                ).fetchall()
                if rows:
                    return _row_to_result(_select_best_row(rows))
            if norm_title:
                rows = conn.execute(
                    f"{select_cols} WHERE norm_title = ?", (norm_title,)
                ).fetchall()
                if rows:
                    return _row_to_result(_select_best_row(rows))
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return None

    return None


__all__ = [
    "DEFAULT_RETRACTION_WATCH_URL",
    "RETRACTION_WATCH_MAX_DOWNLOAD",
    "build_retraction_watch_index_from_csv",
    "inspect_retraction_watch_index",
    "lookup_retraction_watch",
    "retraction_watch_index_path",
    "update_retraction_watch_index",
]
