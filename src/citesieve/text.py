"""Layer-0 pure-stdlib text, identifier, and author-splitting primitives for CiteSieve.

This module MUST ONLY import from the Python standard library so both
``citesieve.core`` and ``citesieve.sources`` can depend on it without
creating cross-layer imports.
"""

from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse
from collections.abc import Mapping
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

_TEX_LOGOS: re.Pattern[str] = re.compile(r"\\(LaTeX|TeX|BibTeX)\b(?:\{\})?")
_BRACED_ACCENT_RE: re.Pattern[str] = re.compile(r"\{\\([\"'`^~=.])\{?([A-Za-z])\}?\}")
_BRACED_LETTER_ACCENT_RE: re.Pattern[str] = re.compile(r"\{\\([uvHckr])\{([A-Za-z])\}\}")
_ACCENT_RE: re.Pattern[str] = re.compile(r"\\([\"'`^~=.])\{?([A-Za-z])\}?")
_LETTER_ACCENT_RE: re.Pattern[str] = re.compile(r"\\([uvHckr])\{([A-Za-z])\}")
_FORMATTING_CMD_RE: re.Pattern[str] = re.compile(r"\\(?:[a-zA-Z]{2,})\*?\s*\{([^{}]*)\}")

_HTML_TAG_RE: re.Pattern[str] = re.compile(
    r"</?(?:"
    r"i|b|u|em|strong|sub|sup|inf|scp|small|span|italic|bold|underline|monospace|"
    r"roman|sans-serif|sc|tt|code|kbd|var|math|p|br|a|title|subtitle|xref|"
    r"[a-zA-Z]+:[a-zA-Z0-9_-]+"
    r")(?:\s+(?:[a-zA-Z_:][a-zA-Z0-9_.:-]*(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?\s*)*)?/?>",
    re.I,
)
_THOUSANDS_COMMA_RE: re.Pattern[str] = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_CJK_INTER_SPACE_RE: re.Pattern[str] = re.compile(
    r"(?<=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])\s+(?=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])"
)
_PURE_CJK_NAME_RE: re.Pattern[str] = re.compile(
    r"^[\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff·•\s]+$"
)
_AUTHOR_SPLIT_RE: re.Pattern[str] = re.compile(r"\s+and\s+|[、；;，]", re.I)
_COMMA_RE: re.Pattern[str] = re.compile(r",")
_NAME_SUFFIXES: frozenset[str] = frozenset({"jr", "sr", "ii", "iii", "iv"})
_INITIAL_SURNAME_RE: re.Pattern[str] = re.compile(
    r"^(?:[A-Z]\.(?:\s*-\s*[A-Z]\.)*\s*)+"
    r"(?:(?:al|ben|bin|da|das|de|del|della|den|der|des|di|do|dos|du|el|ibn|la|las|le|los|st\.?|te|ten|ter|van|von)\s+)*"
    r"[A-ZÀ-ÖØ-Þ][^\W\d_]+(?:[-'’\s][^\W\d_]{2,})*$",
    re.UNICODE,
)

_MODERN_ARXIV: str = r"\d{4}\.\d{4,5}(?:v[1-9]\d*)?"
_LEGACY_ARXIV: str = r"[A-Za-z][A-Za-z0-9.-]*/\d{7}(?:v[1-9]\d*)?"
_ARXIV_ID_RE: re.Pattern[str] = re.compile(rf"(?:{_MODERN_ARXIV}|{_LEGACY_ARXIV})")
_MODERN_ARXIV_RE: re.Pattern[str] = re.compile(rf"^{_MODERN_ARXIV}$")
_ARXIV_PREFIX_RE: re.Pattern[str] = re.compile(
    rf"\barxiv\s*:\s*({_MODERN_ARXIV}|{_LEGACY_ARXIV})\b",
    re.I,
)
_ARXIV_DOI_RE: re.Pattern[str] = re.compile(rf"^10\.48550/arxiv\.({_MODERN_ARXIV})$", re.I)
_ARXIV_EMBEDDED_URL_RE: re.Pattern[str] = re.compile(
    rf"https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/({_MODERN_ARXIV}|{_LEGACY_ARXIV})(?:\.pdf)?(?:/|\b|$)",
    re.I,
)
_ARXIV_HOSTS: frozenset[str] = frozenset({"arxiv.org", "www.arxiv.org", "export.arxiv.org"})


def clean_text(value: Any) -> str:
    """Collapse internal whitespace for a string value, returning '' for non-strings."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def expand_latex_commands(text: str) -> str:
    """Convert common LaTeX accents, TeX logos, and nested formatting macros to plain Unicode."""
    if not isinstance(text, str) or not text:
        return ""
    out = _TEX_LOGOS.sub(r"\1", text)
    for cmd, replacement in _LATEX_SPECIALS.items():
        if cmd[-1].isalpha():
            out = re.sub(re.escape(cmd) + r"(?![A-Za-z])", replacement, out)
        else:
            out = out.replace(cmd, replacement)

    def _combine(match: re.Match[str]) -> str:
        accent = _LATEX_ACCENTS.get(match.group(1), "")
        return unicodedata.normalize("NFC", match.group(2) + accent)

    out = _BRACED_ACCENT_RE.sub(_combine, out)
    out = _BRACED_LETTER_ACCENT_RE.sub(_combine, out)
    out = _ACCENT_RE.sub(_combine, out)
    out = _LETTER_ACCENT_RE.sub(_combine, out)
    while True:
        updated = _FORMATTING_CMD_RE.sub(r"\1", out)
        if updated == out:
            break
        out = updated
    return out


def strip_html_tags(text: str) -> str:
    """Strip inline HTML/JATS tags and decode HTML character entities."""
    if not isinstance(text, str) or not text:
        return ""
    return html.unescape(_HTML_TAG_RE.sub("", text))


def strip_thousands_commas(text: str) -> str:
    """Remove thousands-separator commas inside numbers while preserving other commas."""
    if not isinstance(text, str):
        return ""
    return _THOUSANDS_COMMA_RE.sub("", text)


def normalize_title(title: str) -> str:
    """Normalize title text for search queries and similarity scoring.

    Strips HTML/JATS inline markup and entities, applies NFKC normalization,
    rejoins PDF line-wrap hyphens, expands LaTeX commands, strips arbitrarily
    nested braces, removes thousands commas inside numbers, drops punctuation,
    collapses inter-ideograph CJK spaces, and lowercases.
    """
    if not isinstance(title, str) or not title:
        return ""
    out = unicodedata.normalize("NFKC", strip_html_tags(title))
    # Rejoin PDF line-wrap hyphens (e.g. "trans-\nformer" -> "transformer").
    out = re.sub(r"(?<=\w)-\s+(?=\w)", "", out)
    out = expand_latex_commands(out)
    while True:
        updated = re.sub(r"\{([^{}]*)\}", r"\1", out)
        if updated == out:
            break
        out = updated
    out = re.sub(r"\\[a-zA-Z]+\s*", " ", out)
    # Strip thousands commas BEFORE punctuation replacement so "1,000" matches "1000".
    out = strip_thousands_commas(out)
    out = re.sub(r"[^\w\s]|_", " ", out)
    # Collapse PDF/punctuation-induced spaces between adjacent CJK ideographs.
    out = _CJK_INTER_SPACE_RE.sub("", out)
    return re.sub(r"\s+", " ", out).strip().lower()


def normalize_doi(doi: str) -> str:
    """Accept bare DOIs, 'doi:' prefixes, and doi.org URLs without altering suffix case."""
    if not isinstance(doi, str):
        return ""
    cleaned = re.sub(r"^doi:\s*", "", doi.strip(), flags=re.I)
    if re.match(r"^https?://(?:dx\.)?doi\.org/", cleaned, re.I):
        return urllib.parse.unquote(urllib.parse.urlsplit(cleaned).path.lstrip("/")).strip()
    return cleaned


def _fold_name_token(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold().replace("ß", "ss"))
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s]", " ", stripped).split())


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


def is_outer_braced(text: str) -> bool:
    """Return True only when one pair of outer braces encloses the entire string."""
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


def _is_initial_surname_item(text: str) -> bool:
    stripped = text.strip()
    if not stripped or _fold_name_token(stripped) in _NAME_SUFFIXES:
        return False
    return bool(_INITIAL_SURNAME_RE.fullmatch(stripped))


def split_authors(author_field: str) -> list[str]:
    """Split author list on top-level 'and', ';', and CJK delimiters ('、'/'，'/'；').

    Preserves brace-protected institution groups and Western 'Last, First' comma syntax,
    while splitting unambiguous comma-separated pure CJK or 'Initial. Surname' lists.
    """
    if not isinstance(author_field, str) or not author_field.strip():
        return []
    raw_parts = _split_top_level(author_field, _AUTHOR_SPLIT_RE)
    expanded: list[str] = []
    for part in raw_parts:
        if "," in part and not is_outer_braced(part):
            comma_pieces = _split_top_level(part, _COMMA_RE)
            if len(comma_pieces) >= 2 and all(
                _is_pure_cjk_personal(p) or p.strip() == "等" for p in comma_pieces
            ):
                expanded.extend(comma_pieces)
                continue
            if len(comma_pieces) >= 2:
                trailing_etc = _fold_name_token(comma_pieces[-1]) in {"others", "et al"}
                author_pieces = comma_pieces[:-1] if trailing_etc else comma_pieces
                if author_pieces and all(_is_initial_surname_item(p) for p in author_pieces):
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
    doi_match = _ARXIV_DOI_RE.fullmatch(norm_doi)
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


def extract_arxiv_id(value: str | Mapping[str, Any]) -> str:
    """Extract an arXiv identifier from a raw string, URL, DOI, or BibTeX/source mapping."""
    if isinstance(value, str):
        return _extract_arxiv_from_string(value)
    if not isinstance(value, Mapping):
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
    """Recognize only explicit GitHub repository roots ('owner/repo'), never issue/profile pages."""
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
        return ""
    return ""


__all__ = [
    "clean_text",
    "expand_latex_commands",
    "extract_arxiv_id",
    "first_author_surname",
    "github_repository",
    "is_outer_braced",
    "normalize_doi",
    "normalize_title",
    "split_authors",
    "strip_html_tags",
    "strip_thousands_commas",
]
