"""Title normalization, word-level diffing, and PDF glued-word detection."""

from __future__ import annotations

import re
import unicodedata

from citeguard.core.names import expand_latex_commands

# A fuzzy score alone cannot see that "is not all you need" reverses a title.
_NEGATIONS = frozenset({"not", "no", "non", "without", "never", "cannot", "nor"})
_TITLE_FILLER = frozenset({"a", "an", "the"})

# Strip thousands-separator commas inside numbers (e.g. "1,000" -> "1000", "1,000,000" -> "1000000").
_THOUSANDS_COMMA = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_NUMBER_TOKEN = re.compile(r"\d+(?:\.\d+)*")

# Strip URLs, DOIs, and emails before checking for PDF glued-word extraction artifacts.
_URL_PATTERN = re.compile(r"(?:https?://|www\.)\S+", re.I)
_DOI_PATTERN = re.compile(r"(?:doi:\s*)?10\.\d{4,9}/\S+", re.I)
_EMAIL_PATTERN = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_GLUED_RUN_PATTERN = re.compile(r"[A-Za-z0-9]{22,}")


def strip_thousands_commas(text: str) -> str:
    """Remove thousands-separator commas inside numbers while preserving other commas."""
    if not isinstance(text, str):
        return ""
    return _THOUSANDS_COMMA.sub("", text)


def extract_title_numbers(title: str) -> list[str]:
    """Extract numeric tokens after normalizing thousands separators (e.g. '1,000' -> '1000')."""
    if not isinstance(title, str):
        return []
    cleaned = strip_thousands_commas(unicodedata.normalize("NFKC", title))
    return _NUMBER_TOKEN.findall(cleaned)


def normalize_title(title: str) -> str:
    """Normalize title text: NFKC, join PDF line-wrap hyphens, expand LaTeX,
    strip thousands commas inside numbers, drop punctuation, and lowercase.
    """
    if not isinstance(title, str) or not title:
        return ""
    text = unicodedata.normalize("NFKC", title)
    # PDF line wraps can split a word before whitespace; keep original field intact.
    text = re.sub(r"(?<=\w)-\s+(?=\w)", "", text)
    text = expand_latex_commands(text)
    while True:
        unbraced = re.sub(r"\{([^{}]*)\}", r"\1", text)
        if unbraced == text:
            break
        text = unbraced
    text = re.sub(r"\\[a-zA-Z]+\s*", " ", text)
    # Strip thousands commas BEFORE punctuation replacement so "1,000" matches "1000".
    text = strip_thousands_commas(text)
    text = re.sub(r"[^\w\s]|_", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def title_spacing_variant(left: str, right: str) -> bool:
    """Detect lost word boundaries without collapsing distinct numeric tokens."""
    given = normalize_title(left)
    actual = normalize_title(right)
    return (
        bool(given)
        and given != actual
        and given.replace(" ", "") == actual.replace(" ", "")
        and extract_title_numbers(left) == extract_title_numbers(right)
    )


def _title_token(word: str) -> str:
    """Fold plurals, British/American doubled 'l', and degree suffixes."""
    word = re.sub(r"(?<=\d)(?:degrees?|deg)$", "", word.replace("ll", "l"))
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _unmatched_words(words: list[str], other: list[str]) -> list[str]:
    """Words absent from `other`, counting PDF-joined pairs ('collision free' vs 'collisionfree')."""
    folded = [_title_token(w) for w in other]
    joined = {_title_token(a + b) for a, b in zip(other, other[1:], strict=False)}
    remaining = list(folded)
    missing: list[str] = []
    for index, word in enumerate(words):
        token = _title_token(word)
        pair = _title_token(word + words[index + 1]) if index + 1 < len(words) else None
        if token in remaining:
            remaining.remove(token)
        elif (
            token not in joined
            and not (pair and pair in folded)
            and not (index and _title_token(words[index - 1] + word) in folded)
        ):
            missing.append(token)
    return missing


def title_word_difference(left: str, right: str) -> tuple[str, list[str]]:
    """Classify word-level differences between two normalized titles.

    Returns ("same" | "minor" | "critical", differing_words).
    "critical" indicates a differing negation word or digit-bearing token (model/version number).
    """
    given = [w for w in left.split() if w not in _TITLE_FILLER]
    actual = [w for w in right.split() if w not in _TITLE_FILLER]
    if "".join(map(_title_token, given)) == "".join(map(_title_token, actual)):
        return "same", []
    differing = _unmatched_words(given, actual) + _unmatched_words(actual, given)
    if not differing:
        return "same", []
    critical = [w for w in differing if w in _NEGATIONS or re.search(r"\d", w)]
    return ("critical", critical) if critical else ("minor", differing)


def is_pdf_glued_title(title: str) -> bool:
    """Detect unbroken ASCII alphabetic/alphanumeric runs >= 22 chars with no spaces.

    Ignores URLs, DOIs, emails, and non-Latin scripts (e.g. CJK titles).
    Example: 'Compositional3dassetscreationusing' -> True.
    """
    if not isinstance(title, str) or not title.strip():
        return False
    cleaned = unicodedata.normalize("NFKC", title)
    cleaned = _URL_PATTERN.sub(" ", cleaned)
    cleaned = _DOI_PATTERN.sub(" ", cleaned)
    cleaned = _EMAIL_PATTERN.sub(" ", cleaned)
    cleaned = expand_latex_commands(cleaned)
    cleaned = re.sub(r"\\[a-zA-Z]+\*?", " ", cleaned)
    cleaned = cleaned.replace("{", "").replace("}", "")
    for match in _GLUED_RUN_PATTERN.finditer(cleaned):
        token = match.group(0)
        if re.search(r"[A-Za-z]", token):
            return True
    return False


__all__ = [
    "extract_title_numbers",
    "is_pdf_glued_title",
    "normalize_title",
    "strip_thousands_commas",
    "title_spacing_variant",
    "title_word_difference",
]
