"""Remote paper intake for OpenReview submissions and direct public PDF URLs."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from citesieve.project.intake import MAX_PROJECT_BYTES, preview_input
from citesieve.sources.http import ApiRequestError, validate_http_url

_OPENREVIEW_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{4,80}$")
_OPENREVIEW_HOSTS: frozenset[str] = frozenset({"openreview.net", "www.openreview.net"})
_HTML_PAYWALL_HINTS_RE = re.compile(
    r"\b(?:captcha|cloudflare|turnstile|verify you are human|sign in|log in|login|"
    r"subscribe|subscription|purchase|institutional access|access denied|paywall|forbidden|robot)\b",
    re.I,
)


def parse_openreview_spec(value: str) -> str | None:
    """Parse `openreview:<id>` or an OpenReview forum/pdf URL into a submission ID."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None

    if raw.lower().startswith("openreview:"):
        candidate = raw.split(":", 1)[1].strip()
        return candidate if _OPENREVIEW_ID_RE.fullmatch(candidate) else None

    if raw.lower().startswith(("http://", "https://")):
        try:
            parsed = urlsplit(raw)
        except ValueError:
            return None
        if (parsed.hostname or "").lower() not in _OPENREVIEW_HOSTS:
            return None
        if (parsed.path or "").rstrip("/").lower() not in {"/forum", "/pdf", "/attachment"}:
            return None
        ids = parse_qs(parsed.query).get("id") or []
        candidate = ids[0].strip() if ids else ""
        return candidate if _OPENREVIEW_ID_RE.fullmatch(candidate) else None

    return None


def is_pdf_url(value: str) -> bool:
    """Return True if value looks like a public HTTP(S) direct PDF URL."""
    if not isinstance(value, str):
        return False
    raw = value.strip()
    if not raw.lower().startswith(("http://", "https://")):
        return False
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    if not parsed.hostname:
        return False
    path = (parsed.path or "").lower()
    if path.endswith(".pdf"):
        return True
    return "/pdf/" in path or path.endswith("/pdf")


def _validate_pdf_url(url: str) -> str:
    raw = str(url or "").strip()
    try:
        validate_http_url(raw, allow_private=False, context_label="PDF URL")
    except ApiRequestError as exc:
        msg = str(exc)
        if "non-public" in msg.lower() or "local or internal" in msg.lower():
            raise ValueError(f"Blocked non-public PDF URL: {msg}") from exc
        raise ValueError(msg) from exc
    return raw


def _preview_remote_pdf_bytes(
    data: bytes,
    *,
    filename: str,
    grobid_url: str = "",
    content_type: str = "",
    allow_private_provider: bool | None = None,
) -> dict[str, Any]:
    pdf_idx = data[:1024].find(b"%PDF-") if data else -1
    if pdf_idx < 0:
        ctype_lower = (content_type or "").lower()
        sniff = (data or b"").lstrip()[:256].lower()
        is_html = "text/html" in ctype_lower or sniff.startswith((b"<!doctype html", b"<html", b"<head"))
        if is_html:
            snippet = (data or b"")[:4096].decode("utf-8", errors="replace")
            if _HTML_PAYWALL_HINTS_RE.search(snippet):
                raise ValueError(
                    "Remote URL returned an HTML page (possible paywall, login gate, or anti-bot challenge) "
                    "instead of a PDF document"
                )
            raise ValueError(
                "Remote URL returned HTML (text/html) instead of a PDF document; "
                "verify the direct PDF link or download the PDF manually"
            )
        raise ValueError("Remote URL did not return a valid PDF document")
    pdf_bytes = data[pdf_idx:] if pdf_idx > 0 else data
    b64 = base64.b64encode(pdf_bytes).decode("ascii")
    payload: dict[str, Any] = {
        "filename": filename,
        "content_base64": b64,
        "format": "pdf",
    }
    if grobid_url:
        payload["grobid_url"] = grobid_url
    if allow_private_provider is not None:
        payload["allow_private_provider"] = allow_private_provider
    return preview_input(payload)


def fetch_openreview_paper(
    spec: str,
    *,
    timeout: float = 45.0,
    max_bytes: int = MAX_PROJECT_BYTES,
    grobid_url: str = "",
    allow_private_provider: bool | None = None,
) -> dict[str, Any]:
    """Download an OpenReview submission PDF safely and extract its bibliography."""
    oid = parse_openreview_spec(spec)
    if not oid:
        raise ValueError(f"Invalid OpenReview specifier: {spec!r}")

    from citesieve import sources

    pdf_url = f"https://openreview.net/pdf?id={oid}"
    try:
        fetched = sources.fetch_bytes(
            pdf_url,
            timeout=timeout,
            max_bytes=max_bytes,
        )
        if isinstance(fetched, tuple):
            data, content_type = fetched[0], str(fetched[1] or "")
        else:
            data, content_type = fetched, ""
    except Exception as exc:
        raise RuntimeError(f"Failed to download OpenReview PDF for '{oid}': {exc}") from exc

    prev = _preview_remote_pdf_bytes(
        data,
        filename=f"openreview-{oid}.pdf",
        grobid_url=grobid_url,
        content_type=content_type,
        allow_private_provider=allow_private_provider,
    )
    prev["filename"] = f"openreview:{oid}"
    prev["source_kind"] = "openreview_pdf"
    prev["openreview_id"] = oid
    return prev


def fetch_pdf_url_paper(
    url: str,
    *,
    timeout: float = 45.0,
    max_bytes: int = MAX_PROJECT_BYTES,
    grobid_url: str = "",
    allow_private_provider: bool | None = None,
) -> dict[str, Any]:
    """Download a public HTTP(S) PDF URL safely and extract its bibliography."""
    clean_url = _validate_pdf_url(url)

    from citesieve import sources

    try:
        fetched = sources.fetch_bytes(
            clean_url,
            timeout=timeout,
            max_bytes=max_bytes,
        )
        if isinstance(fetched, tuple):
            data, content_type = fetched[0], str(fetched[1] or "")
        else:
            data, content_type = fetched, ""
    except Exception as exc:
        raise RuntimeError(f"Failed to download remote PDF '{clean_url}': {exc}") from exc

    parsed = urlsplit(clean_url)
    leaf = Path(parsed.path or "paper.pdf").name or "paper.pdf"
    if not leaf.lower().endswith(".pdf"):
        leaf = f"{leaf}.pdf"

    prev = _preview_remote_pdf_bytes(
        data,
        filename=leaf,
        grobid_url=grobid_url,
        content_type=content_type,
        allow_private_provider=allow_private_provider,
    )
    prev["filename"] = leaf
    prev["source_kind"] = "remote_pdf"
    prev["pdf_url"] = clean_url
    return prev


__all__ = [
    "fetch_openreview_paper",
    "fetch_pdf_url_paper",
    "is_pdf_url",
    "parse_openreview_spec",
]
