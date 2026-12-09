"""Internal text, identifier, and URL normalization helpers for citesieve.sources.

Kept self-contained so ``citesieve.sources`` has zero dependency on ``citesieve.core``.
"""

from __future__ import annotations

import re
import unicodedata
import urllib.parse
from typing import Any

_LATEX_ACCENTS: dict[str, str] = {
    '"': "\u0308",
    "'": "\u0301",
    "`": "\u0300",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    ".": "\u0307",
    "u": "\u0306",
    "v": "\u030c",
    "H": "\u030b",
    "c": "\u0327",
    "k": "\u0328",
    "r": "\u030a",
}

_LATEX_SPECIALS: dict[str, str] = {
    r"\ss": "ss",
    r"\ae": "ae",
    r"\AE": "AE",
    r"\oe": "oe",
    r"\OE": "OE",
    r"\aa": "a",
    r"\AA": "A",
    r"\o": "o",
    r"\O": "O",
    r"\l": "l",
    r"\L": "L",
    r"\i": "i",
    r"\j": "j",
    r"\&": "&",
    r"\%": "%",
    r"\_": "_",
    r"\#": "#",
    r"\$": "$",
}

_ACCENT_RE = re.compile(r"\\([\"'`^~=.])\{?([A-Za-z])\}?")
_LETTER_ACCENT_RE = re.compile(r"\\([uvHckr])\{([A-Za-z])\}")
_CMD_WITH_ARG_RE = re.compile(r"\\[a-zA-Z]+\*?\{([^{}]*)\}")
_ARXIV_ID_RE = re.compile(
    r"(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z0-9.-]*/\d{7})(?:v[1-9]\d*)?"
)
_STRIP_QUERY_KEYS = frozenset({"api_key", "apikey"})


def clean_text(value: Any) -> str:
    """Collapse internal whitespace for a string value, returning '' for non-strings."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def expand_latex_commands(text: str) -> str:
    """Convert common LaTeX accents and formatting macros to plain Unicode text."""
    if not text:
        return ""
    out = text
    for cmd, replacement in _LATEX_SPECIALS.items():
        if cmd[-1].isalpha():
            out = re.sub(re.escape(cmd) + r"(?![A-Za-z])", replacement, out)
        else:
            out = out.replace(cmd, replacement)

    def _combine(match: re.Match[str]) -> str:
        accent = _LATEX_ACCENTS.get(match.group(1), "")
        return unicodedata.normalize("NFC", match.group(2) + accent)

    out = _ACCENT_RE.sub(_combine, out)
    out = _LETTER_ACCENT_RE.sub(_combine, out)
    for _ in range(4):
        updated = _CMD_WITH_ARG_RE.sub(r"\1", out)
        if updated == out:
            break
        out = updated
    return out


def normalize_title(title: str) -> str:
    """Normalize a title for search queries and similarity scoring."""
    if not isinstance(title, str) or not title:
        return ""
    out = unicodedata.normalize("NFKC", title)
    # Rejoin PDF line-wrap hyphens (e.g. "trans-\nformer" -> "transformer").
    out = re.sub(r"(?<=\w)-\s+(?=\w)", "", out)
    # Strip thousands-separator commas inside numbers ("1,000" -> "1000").
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", out)
    out = expand_latex_commands(out)
    for _ in range(4):
        updated = re.sub(r"\{([^{}]*)\}", r"\1", out)
        if updated == out:
            break
        out = updated
    out = re.sub(r"\\[a-zA-Z]+\s*", " ", out)
    out = re.sub(r"[^\w\s]|_", " ", out)
    return re.sub(r"\s+", " ", out).strip().lower()


def normalize_doi(doi: str) -> str:
    """Accept bare DOIs and common resolver URLs without altering the suffix."""
    if not isinstance(doi, str):
        return ""
    cleaned = re.sub(r"^doi:\s*", "", doi.strip(), flags=re.I)
    if re.match(r"^https?://(?:dx\.)?doi\.org/", cleaned, re.I):
        return urllib.parse.unquote(urllib.parse.urlsplit(cleaned).path.lstrip("/")).strip()
    return cleaned


def split_authors(author_field: str) -> list[str]:
    """Split a BibTeX author field on top-level 'and' respecting brace nesting."""
    if not isinstance(author_field, str) or not author_field.strip():
        return []
    parts: list[str] = []
    depth = 0
    start = 0
    length = len(author_field)
    i = 0
    while i < length:
        ch = author_field[i]
        if ch == "{":
            depth += 1
            i += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            i += 1
        elif depth == 0:
            match = re.match(r"\s+and\s+", author_field[i:], flags=re.I)
            if match:
                segment = author_field[start:i].strip()
                if segment:
                    parts.append(segment)
                i += match.end()
                start = i
                continue
            i += 1
        else:
            i += 1
    tail = author_field[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def first_author_surname(author_field: str) -> str:
    """Return a clean surname token for the first author (used in arXiv au: queries)."""
    people = split_authors(author_field)
    if not people:
        return ""
    first = expand_latex_commands(people[0])
    first = re.sub(r"[{}]", "", first).strip()
    if not first or first.casefold() in {"others", "et al", "et al."}:
        return ""
    if "," in first:
        surname = first.split(",", 1)[0].strip()
    else:
        tokens = first.split()
        surname = tokens[-1] if tokens else ""
    surname = unicodedata.normalize("NFKD", surname)
    surname = "".join(ch for ch in surname if unicodedata.category(ch) != "Mn")
    return re.sub(r'["\\]', "", surname).strip()


def extract_arxiv_id(value: str | dict[str, Any]) -> str:
    """Extract an arXiv identifier from a raw string, URL, DOI, or BibTeX entry dict."""
    if isinstance(value, dict):
        prefix = str(value.get("archiveprefix") or value.get("archivePrefix") or "").strip().lower()
        eprint = str(value.get("eprint") or "").strip()
        if eprint and prefix == "arxiv":
            extracted = extract_arxiv_id(eprint)
            if extracted:
                return extracted
        url = str(value.get("url") or "").strip()
        if url:
            extracted = extract_arxiv_id(url)
            if extracted:
                return extracted
        doi = str(value.get("doi") or "").strip()
        if doi:
            extracted = extract_arxiv_id(doi)
            if extracted:
                return extracted
        if eprint and re.fullmatch(r"\d{4}\.\d{4,5}(?:v[1-9]\d*)?", eprint):
            return eprint
        return ""

    if not isinstance(value, str):
        return ""
    raw = value.strip()
    if not raw:
        return ""

    # Bare "arXiv:2301.00001v2" or plain ID
    stripped = re.sub(r"^arxiv:\s*", "", raw, flags=re.I)
    if _ARXIV_ID_RE.fullmatch(stripped):
        return stripped

    # DataCite arXiv DOI: 10.48550/arxiv.2301.00001
    norm_doi = normalize_doi(raw)
    doi_match = re.fullmatch(r"10\.48550/arxiv\.(\d{4}\.\d{4,5}(?:v[1-9]\d*)?)", norm_doi, re.I)
    if doi_match:
        return doi_match.group(1)

    # arXiv URL: https://arxiv.org/abs/... or /pdf/...
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if (parsed.hostname or "").casefold() in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        match = re.fullmatch(r"/(?:abs|pdf)/(.+?)/?", parsed.path)
        if match:
            candidate = match.group(1).removesuffix(".pdf")
            if _ARXIV_ID_RE.fullmatch(candidate):
                return candidate
    return ""


def github_repository(url: str) -> str:
    """Recognize only explicit GitHub repository roots, never issue/profile pages."""
    if not isinstance(url, str):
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
        return ""
    return ""


def strip_api_key_from_url(url: str) -> str:
    """Remove api_key query parameters from a URL so secrets never enter cache keys."""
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
