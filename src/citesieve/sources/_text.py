"""Internal text, identifier, and URL-sanitization helpers for citesieve.sources.

Text and identifier normalization functions are re-exported directly from the
Layer-0 pure-stdlib module ``citesieve.text`` so ``citesieve.sources`` maintains
zero dependency on ``citesieve.core`` while sharing a single source of truth.
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Iterable

from citesieve.text import (
    clean_text,
    expand_latex_commands,
    extract_arxiv_id,
    first_author_surname,
    github_repository,
    normalize_doi,
    normalize_title,
    split_authors,
    strip_html_tags,
    strip_thousands_commas,
)

_STRIP_QUERY_KEYS = frozenset({"api_key", "apikey", "token", "access_token", "key"})
_SECRET_QUERY_RE = re.compile(
    r"([?&](?:api_key|apikey|token|access_token)=)([^&\s'\"<>]+)",
    re.I,
)
_SECRET_HEADER_RE = re.compile(
    r"((?:authorization\s*[:=]\s*bearer|bearer|x-api-key\s*[:=])\s+)([^\s,'\";<>]+)",
    re.I,
)


def strip_api_key_from_url(url: str) -> str:
    """Remove sensitive query parameters from a URL so secrets never enter cache keys or logs."""
    if not isinstance(url, str) or "?" not in url:
        return str(url)
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    if not parsed.query:
        return url
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    filtered = [(k, v) for k, v in pairs if k.casefold() not in _STRIP_QUERY_KEYS]
    if len(filtered) == len(pairs):
        return url
    new_query = urllib.parse.urlencode(filtered)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment)
    )


def sanitize_secrets(text: str, *, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub API keys, tokens, bearer headers, and active credential values from text."""
    if not isinstance(text, str) or not text:
        return ""
    cleaned = _SECRET_QUERY_RE.sub(r"\1[REDACTED]", text)
    cleaned = _SECRET_HEADER_RE.sub(r"\1[REDACTED]", cleaned)
    for secret in extra_secrets:
        if isinstance(secret, str):
            trimmed = secret.strip()
            if len(trimmed) >= 4 and trimmed in cleaned:
                cleaned = cleaned.replace(trimmed, "[REDACTED]")
    return cleaned


__all__ = [
    "clean_text",
    "expand_latex_commands",
    "extract_arxiv_id",
    "first_author_surname",
    "github_repository",
    "normalize_doi",
    "normalize_title",
    "sanitize_secrets",
    "split_authors",
    "strip_api_key_from_url",
    "strip_html_tags",
    "strip_thousands_commas",
]
