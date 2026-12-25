"""Internal text, identifier, and URL normalization helpers for citesieve.sources.

Kept self-contained so ``citesieve.sources`` has zero dependency on ``citesieve.core``.
"""

from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse
from collections.abc import Iterable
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
_MODERN_ARXIV = r"\d{4}\.\d{4,5}(?:v[1-9]\d*)?"
_LEGACY_ARXIV = r"[A-Za-z][A-Za-z0-9.-]*/\d{7}(?:v[1-9]\d*)?"
_ARXIV_ID_RE = re.compile(rf"(?:{_MODERN_ARXIV}|{_LEGACY_ARXIV})")
_MODERN_ARXIV_RE = re.compile(rf"^{_MODERN_ARXIV}$")
_ARXIV_PREFIX_RE = re.compile(
    rf"\barxiv\s*:\s*({_MODERN_ARXIV}|{_LEGACY_ARXIV})\b",
    re.I,
)
_ARXIV_EMBEDDED_URL_RE = re.compile(
    rf"https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/({_MODERN_ARXIV}|{_LEGACY_ARXIV})(?:\.pdf)?(?:/|\b|$)",
    re.I,
)
_ARXIV_HOSTS = frozenset({"arxiv.org", "www.arxiv.org", "export.arxiv.org"})
_CJK_INTER_SPACE_RE = re.compile(
    r"(?<=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])\s+(?=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])"
)
_PURE_CJK_NAME_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff·•\s]+$")
_AUTHOR_SPLIT_RE = re.compile(r"\s+and\s+|[、；;，]", re.I)
_HTML_JATS_TAG_RE = re.compile(r"</?(?:[A-Za-z][A-Za-z0-9:_-]*)(?:\s[^>]*)?/?>")
_STRIP_QUERY_KEYS = frozenset({"api_key", "apikey", "token", "access_token", "key"})
_SECRET_QUERY_RE = re.compile(
    r"([?&](?:api_key|apikey|token|access_token)=)([^&\s'\"<>]+)",
    re.I,
)
_SECRET_HEADER_RE = re.compile(
    r"((?:authorization\s*[:=]\s*bearer|bearer|x-api-key\s*[:=])\s+)([^\s,'\";<>]+)",
    re.I,
)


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
    while True:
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
    # Strip HTML/JATS inline markup and unescape entities (e.g. <i>BERT</i> &amp; GPT).
    if "<" in out:
        out = _HTML_JATS_TAG_RE.sub(" ", out)
    if "&" in out:
        out = html.unescape(out)
    # Rejoin PDF line-wrap hyphens (e.g. "trans-\nformer" -> "transformer").
    out = re.sub(r"(?<=\w)-\s+(?=\w)", "", out)
    # Strip thousands-separator commas inside numbers ("1,000" -> "1000").
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", out)
    out = expand_latex_commands(out)
    while True:
        updated = re.sub(r"\{([^{}]*)\}", r"\1", out)
        if updated == out:
            break
        out = updated
    out = re.sub(r"\\[a-zA-Z]+\s*", " ", out)
    out = re.sub(r"[^\w\s]|_", " ", out)
    # Collapse PDF/punctuation-induced spaces between adjacent CJK ideographs.
    out = _CJK_INTER_SPACE_RE.sub("", out)
    return re.sub(r"\s+", " ", out).strip().lower()


def normalize_doi(doi: str) -> str:
    """Accept bare DOIs and common resolver URLs without altering the suffix."""
    if not isinstance(doi, str):
        return ""
    cleaned = re.sub(r"^doi:\s*", "", doi.strip(), flags=re.I)
    if re.match(r"^https?://(?:dx\.)?doi\.org/", cleaned, re.I):
        return urllib.parse.unquote(urllib.parse.urlsplit(cleaned).path.lstrip("/")).strip()
    return cleaned


def _split_top_level(value: str, pattern: re.Pattern[str]) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    scanned = 0
    for match in pattern.finditer(value):
        for ch in value[scanned : match.start()]:
            depth += (ch == "{") - (ch == "}")
        if depth == 0:
            segment = value[start : match.start()].strip()
            if segment:
                parts.append(segment)
            start = match.end()
        scanned = match.end()
    tail = value[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _is_outer_braced(text: str) -> bool:
    if not (text.startswith("{") and text.endswith("}")):
        return False
    depth = 0
    for idx, ch in enumerate(text):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and idx < len(text) - 1:
                return False
    return depth == 0


def _is_pure_cjk_personal(text: str) -> bool:
    compact = re.sub(r"\s+", "", text)
    return bool(compact) and len(compact) >= 2 and bool(_PURE_CJK_NAME_RE.fullmatch(compact))


def split_authors(author_field: str) -> list[str]:
    """Split author list on top-level 'and', ';', and CJK delimiters ('、'/'，'/'；').

    Preserves brace-protected institution groups and Western 'Last, First' comma syntax.
    """
    if not isinstance(author_field, str) or not author_field.strip():
        return []
    raw_parts = _split_top_level(author_field, _AUTHOR_SPLIT_RE)
    expanded: list[str] = []
    for part in raw_parts:
        if "," in part and not _is_outer_braced(part):
            comma_pieces = _split_top_level(part, re.compile(r","))
            if len(comma_pieces) >= 2 and all(
                _is_pure_cjk_personal(p) or p.strip() == "等" for p in comma_pieces
            ):
                expanded.extend(comma_pieces)
                continue
        expanded.append(part)
    return expanded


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
    return candidate if _ARXIV_ID_RE.fullmatch(candidate) else ""


def _extract_arxiv_from_doi(doi: str) -> str:
    norm_doi = normalize_doi(doi)
    doi_match = re.fullmatch(
        rf"10\.48550/arxiv\.({_MODERN_ARXIV})",
        norm_doi,
        re.I,
    )
    return doi_match.group(1) if doi_match else ""


def _extract_arxiv_from_string(text: str) -> str:
    raw = text.strip()
    if not raw:
        return ""
    if from_url := _extract_arxiv_from_url(raw):
        return from_url
    if from_doi := _extract_arxiv_from_doi(raw):
        return from_doi
    if prefix_match := _ARXIV_PREFIX_RE.search(raw):
        return prefix_match.group(1)
    if _ARXIV_ID_RE.fullmatch(raw):
        return raw
    return ""


def extract_arxiv_id(value: str | dict[str, Any]) -> str:
    """Extract an arXiv identifier from a raw string, URL, DOI, or BibTeX/source dict."""
    if isinstance(value, str):
        return _extract_arxiv_from_string(value)
    if not isinstance(value, dict):
        return ""

    direct = value.get("arxiv_id")
    if isinstance(direct, str) and direct.strip():
        extracted = _extract_arxiv_from_string(direct)
        if extracted:
            return extracted

    prefix = str(value.get("archiveprefix") or value.get("archivePrefix") or "").strip().casefold()
    eprint = str(value.get("eprint") or "").strip()
    if eprint and prefix == "arxiv":
        cleaned = re.sub(r"^arxiv\s*:\s*", "", eprint, flags=re.I)
        if _ARXIV_ID_RE.fullmatch(cleaned):
            return cleaned

    if from_url := _extract_arxiv_from_url(str(value.get("url") or "")):
        return from_url

    if eprint and _MODERN_ARXIV_RE.fullmatch(eprint):
        return eprint

    if from_doi := _extract_arxiv_from_doi(str(value.get("doi") or "")):
        return from_doi

    for field_name in ("journal", "note", "booktitle", "howpublished"):
        field_val = value.get(field_name)
        if isinstance(field_val, str):
            if match := _ARXIV_PREFIX_RE.search(field_val):
                return match.group(1)
            if from_url := _extract_arxiv_from_url(field_val):
                return from_url
            if url_match := _ARXIV_EMBEDDED_URL_RE.search(field_val):
                return url_match.group(1)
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
