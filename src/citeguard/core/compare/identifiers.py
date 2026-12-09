"""Identifier normalization for DOIs, arXiv IDs, and GitHub repositories."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

_MODERN_ARXIV = r"\d{4}\.\d{4,5}(?:v[1-9]\d*)?"
_LEGACY_ARXIV = r"[A-Za-z][A-Za-z0-9.-]*/\d{7}(?:v[1-9]\d*)?"
_ANY_ARXIV_RE = re.compile(rf"^(?:{_MODERN_ARXIV}|{_LEGACY_ARXIV})$")
_MODERN_ARXIV_RE = re.compile(rf"^{_MODERN_ARXIV}$")
_ARXIV_PREFIX_RE = re.compile(
    rf"\barxiv\s*:\s*({_MODERN_ARXIV}|{_LEGACY_ARXIV})\b",
    re.I,
)
_ARXIV_DOI_RE = re.compile(rf"^10\.48550/arxiv\.({_MODERN_ARXIV})$", re.I)
_ARXIV_HOSTS = frozenset({"arxiv.org", "www.arxiv.org", "export.arxiv.org"})


def normalize_doi(doi: str) -> str:
    """Accept bare DOIs, 'doi:' prefixes, and doi.org URLs without altering suffix case."""
    if not isinstance(doi, str):
        return ""
    cleaned = re.sub(r"^doi:\s*", "", doi.strip(), flags=re.I)
    if re.match(r"^https?://(?:dx\.)?doi\.org/", cleaned, re.I):
        path = urllib.parse.unquote(urllib.parse.urlsplit(cleaned).path)
        return path.lstrip("/").strip()
    return cleaned


def _extract_arxiv_from_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return ""
    if (parsed.hostname or "").casefold() not in _ARXIV_HOSTS:
        return ""
    match = re.fullmatch(r"/(?:abs|pdf|html)/(.+?)/?", parsed.path)
    if not match:
        return ""
    candidate = match.group(1).removesuffix(".pdf").strip()
    return candidate if _ANY_ARXIV_RE.fullmatch(candidate) else ""


def _extract_arxiv_from_doi(doi: str) -> str:
    norm = normalize_doi(doi)
    match = _ARXIV_DOI_RE.fullmatch(norm)
    return match.group(1) if match else ""


def _extract_arxiv_from_string(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        return ""
    if from_url := _extract_arxiv_from_url(cleaned):
        return from_url
    if from_doi := _extract_arxiv_from_doi(cleaned):
        return from_doi
    if prefix_match := _ARXIV_PREFIX_RE.search(cleaned):
        return prefix_match.group(1)
    if _ANY_ARXIV_RE.fullmatch(cleaned):
        return cleaned
    return ""


def extract_arxiv_id(value: str | dict[str, Any]) -> str:
    """Extract an arXiv identifier from either a string or a BibTeX/source record dict."""
    if isinstance(value, str):
        return _extract_arxiv_from_string(value)
    if not isinstance(value, dict):
        return ""

    direct = value.get("arxiv_id")
    if isinstance(direct, str) and direct.strip():
        extracted = _extract_arxiv_from_string(direct)
        if extracted:
            return extracted

    eprint = str(value.get("eprint") or "").strip()
    archive_prefix = str(
        value.get("archiveprefix") or value.get("archivePrefix") or ""
    ).strip().casefold()
    if eprint and archive_prefix == "arxiv":
        cleaned = re.sub(r"^arxiv\s*:\s*", "", eprint, flags=re.I)
        if _ANY_ARXIV_RE.fullmatch(cleaned):
            return cleaned

    if from_url := _extract_arxiv_from_url(str(value.get("url") or "")):
        return from_url

    if eprint and _MODERN_ARXIV_RE.fullmatch(eprint):
        return eprint

    if from_doi := _extract_arxiv_from_doi(str(value.get("doi") or "")):
        return from_doi

    for field in ("journal", "note", "booktitle", "howpublished"):
        text = value.get(field)
        if isinstance(text, str):
            if match := _ARXIV_PREFIX_RE.search(text):
                return match.group(1)
            if from_url := _extract_arxiv_from_url(text):
                return from_url
    return ""


def github_repository(url: str) -> str:
    """Recognize explicit GitHub repository roots ('owner/repo'), never issue/profile pages."""
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        if (
            parsed.scheme not in {"http", "https"}
            or (parsed.hostname or "").casefold() not in {"github.com", "www.github.com"}
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            return ""
        path = parsed.path.strip("/").removesuffix(".git")
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", path):
            return path.casefold()
    except (ValueError, TypeError):
        pass
    return ""


__all__ = [
    "extract_arxiv_id",
    "github_repository",
    "normalize_doi",
]
