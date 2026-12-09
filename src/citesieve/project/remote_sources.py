"""Remote paper intake for OpenReview submissions and direct public PDF URLs."""

from __future__ import annotations

import base64
import ipaddress
import re
import socket
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from citesieve.project.intake import MAX_PROJECT_BYTES, preview_input

_OPENREVIEW_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{4,80}$")
_OPENREVIEW_HOSTS: frozenset[str] = frozenset({"openreview.net", "www.openreview.net"})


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


def _validate_public_pdf_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("PDF URL must be a valid http:// or https:// URL")
    if parsed.username or parsed.password:
        raise ValueError("PDF URL must not embed credentials")
    host = parsed.hostname.strip("[]")
    if host.lower() in {"localhost", "metadata.google.internal", "metadata"}:
        raise ValueError(f"Blocked non-public PDF host: {host}")

    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        addresses.append(ipaddress.ip_address(host))
    except ValueError:
        try:
            infos = socket.getaddrinfo(
                host,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            for info in infos:
                addr_str = info[4][0].split("%")[0]
                addresses.append(ipaddress.ip_address(addr_str))
        except OSError:
            return raw

    for addr in addresses:
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        if (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_unspecified
            or addr.is_multicast
            or addr.is_reserved
        ):
            raise ValueError(f"Blocked non-public PDF URL address: {addr}")
    return raw


def _preview_remote_pdf_bytes(
    data: bytes,
    *,
    filename: str,
    grobid_url: str = "",
) -> dict[str, Any]:
    if not data or not data.startswith(b"%PDF-"):
        raise ValueError("Remote URL did not return a valid PDF document")
    b64 = base64.b64encode(data).decode("ascii")
    payload: dict[str, Any] = {
        "filename": filename,
        "content_base64": b64,
        "format": "pdf",
    }
    if grobid_url:
        payload["grobid_url"] = grobid_url
    return preview_input(payload)


def fetch_openreview_paper(
    spec: str,
    *,
    timeout: float = 45.0,
    max_bytes: int = MAX_PROJECT_BYTES,
    grobid_url: str = "",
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
        data = fetched[0] if isinstance(fetched, tuple) else fetched
    except Exception as exc:
        raise RuntimeError(f"Failed to download OpenReview PDF for '{oid}': {exc}") from exc

    prev = _preview_remote_pdf_bytes(
        data,
        filename=f"openreview-{oid}.pdf",
        grobid_url=grobid_url,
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
) -> dict[str, Any]:
    """Download a public HTTP(S) PDF URL safely and extract its bibliography."""
    clean_url = _validate_public_pdf_url(url)

    from citesieve import sources

    try:
        fetched = sources.fetch_bytes(
            clean_url,
            timeout=timeout,
            max_bytes=max_bytes,
        )
        data = fetched[0] if isinstance(fetched, tuple) else fetched
    except Exception as exc:
        raise RuntimeError(f"Failed to download remote PDF '{clean_url}': {exc}") from exc

    parsed = urlsplit(clean_url)
    leaf = Path(parsed.path or "paper.pdf").name or "paper.pdf"
    if not leaf.lower().endswith(".pdf"):
        leaf = f"{leaf}.pdf"

    prev = _preview_remote_pdf_bytes(data, filename=leaf, grobid_url=grobid_url)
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
