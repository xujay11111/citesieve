"""Parse numbered biomedical references with explicit author and publication delimiters."""

from __future__ import annotations

import re

# In this citation style, a complete author list precedes the first colon.
_AUTHOR = re.compile(r"(?P<family>[^\W\d_]+(?:[-’'][^\W\d_]+)*(?: [^\W\d_]+(?:[-’'][^\W\d_]+)*)*) (?P<initials>[A-Z]{1,4})")
_YEAR = r"(?:18|19|20)\d{2}"
_PAGE = r"[A-Za-z]*\d+(?:\s*[-–—]\s*[A-Za-z]*\d+)?"
_PAGES = rf"{_PAGE}(?:\s*,\s*{_PAGE})*"
_ARTICLE = re.compile(
    rf"(?P<year>{_YEAR}),\s*(?P<volume>\d+)(?:\((?P<number>\d+[A-Za-z]?)\))?:\s*(?P<pages>{_PAGES})\.?$"
)
_VANCOUVER_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_VANCOUVER_ARTICLE = re.compile(
    rf"(?P<year>{_YEAR})(?:\s+{_VANCOUVER_MONTH}\.?(?:\s+\d{{1,2}}(?:-\d{{1,2}})?)?)?"
    rf"\s*;\s*(?P<volume>\d+)(?:\((?P<number>\d+[A-Za-z0-9-]*)\))?\s*:\s*(?P<pages>{_PAGES})\.?$",
    re.I,
)
_VANCOUVER_LOCATOR_RE = re.compile(
    rf"{_YEAR}(?:\s+{_VANCOUVER_MONTH}\.?(?:\s+\d{{1,2}})?)?\s*;\s*\d+(?:\([^)]*\))?\s*:\s*{_PAGE}",
    re.I,
)
_TRAILING_DOI_RE = re.compile(
    r"\s+(?:(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)(10\.\d{4,9}/[^\s<>\"{}]+))\.?$",
    re.I,
)
_BOOK = re.compile(
    rf"(?P<title>.+?)\.\s+(?:In\.,\s*vol\.\s*(?P<volume>\d+)\.\s+)?"
    rf"(?P<address>[A-Z][^:;.\d]+):\s*(?P<publisher>[^:;.]+);\s*(?P<year>{_YEAR})"
    rf"(?::\s*(?P<pages>{_PAGES}))?\.?$"
)
_JOURNAL_WORD = re.compile(r"[A-Z][^\W\d_]*(?:[-’'][^\W\d_]+)*\.?")
_JOURNAL_PARTICLES = {"of", "the", "and", "in", "for", "on", "de", "&"}


def _parse_author_list(author_text: str) -> str | None:
    truncated = re.search(r"(?:,?\s+)et\s+al\.?$", author_text)
    if truncated:
        author_text = author_text[: truncated.start()].rstrip(", ")
    authors: list[str] = []
    for author in author_text.split(","):
        match = _AUTHOR.fullmatch(author.strip())
        if not match or not match["family"][0].isupper():
            return None
        initials = " ".join(letter + "." for letter in match["initials"])
        authors.append(f"{match['family']}, {initials}")
    if not authors:
        return None
    if truncated:
        authors.append("others")
    return " and ".join(authors)


def _split_title_and_journal(before_year: str) -> tuple[str, str] | None:
    for boundary in re.finditer(r"[.?!]\s+", before_year):
        journal_raw = before_year[boundary.end() :].strip()
        if not journal_raw:
            continue
        # Strip trailing separator dot on unabbreviated single-dot journals (e.g. "Nature.")
        # while keeping abbreviation dots (e.g. "J. Biol. Chem.").
        journal_clean = (
            journal_raw[:-1]
            if journal_raw.endswith(".") and "." not in journal_raw[:-1]
            else journal_raw
        )
        words = journal_clean.split()
        if not words or len(words) > 12 or not _JOURNAL_WORD.fullmatch(words[0]):
            continue
        if any(word not in _JOURNAL_PARTICLES and not _JOURNAL_WORD.fullmatch(word) for word in words):
            continue
        title = before_year[: boundary.start() + 1].rstrip(".").strip()
        if not title:
            return None
        return title, journal_clean
    return None


def _parse_vancouver(text: str) -> dict[str, str] | None:
    """Parse standard Vancouver/ICMJE numbered references:
    ``Authors. Title. Journal. YYYY;Vol(Issue):Pages.``
    """
    doi = ""
    doi_m = _TRAILING_DOI_RE.search(text)
    if doi_m:
        doi = doi_m.group(1).rstrip(".,;:")
        text = text[: doi_m.start()].rstrip()

    author_text, separator, body = text.partition(". ")
    if not separator or not author_text or not body.strip():
        return None
    authors = _parse_author_list(author_text)
    if not authors:
        return None
    body = body.strip()

    article = _VANCOUVER_ARTICLE.search(body)
    if not article:
        return None
    before_year = body[: article.start()].rstrip()
    # Reject compound references containing an earlier Vancouver or biomed locator.
    if _VANCOUVER_LOCATOR_RE.search(before_year) or re.search(
        rf"{_YEAR},\s*\d+(?:\([^)]*\))?:\s*{_PAGE}", before_year
    ):
        return None
    split = _split_title_and_journal(before_year)
    if not split:
        return None
    title, journal = split
    result: dict[str, str] = {
        "author": authors,
        "ENTRYTYPE": "article",
        "title": title,
        "journal": journal,
    }
    result.update({key: value for key, value in article.groupdict().items() if value})
    if doi:
        result["doi"] = doi
    return result


def parse_numbered_biomed(raw: str) -> dict[str, str] | None:
    """Read a single delimited biomedical citation (colon-delimited or Vancouver/ICMJE)."""
    if not isinstance(raw, str):
        return None
    text = re.sub(r"^\s*\d+\.\s+", "", raw.strip(), count=1)
    # A hyphen immediately followed by a line break may divide a page range or
    # a compound word. Keep the printed hyphen and join the next line.
    text = re.sub(r"(?<=-)\s*\n\s*(?=\w)", "", text)
    if re.search(r"(?m)^[ \t]*\d+\.[ \t]+\S", text):
        return None
    text = " ".join(text.split())

    author_text, separator, body = text.partition(":")
    if separator and author_text and body.strip():
        authors = _parse_author_list(author_text)
        if authors:
            result = {"author": authors}
            body = body.strip()

            article = _ARTICLE.search(body)
            if article:
                before_year = body[: article.start()].rstrip()
                # A complete article locator earlier in the citation indicates that
                # the input may contain two references. Never merge their fields.
                if re.search(rf"{_YEAR},\s*\d+(?:\([^)]*\))?:\s*{_PAGE}", before_year):
                    return None
                split = _split_title_and_journal(before_year)
                if split is None:
                    return None
                title, journal = split
                result.update(ENTRYTYPE="article", title=title, journal=journal)
                result.update({key: value for key, value in article.groupdict().items() if value})
                return result

            book = _BOOK.fullmatch(body)
            if book:
                if re.search(rf"(?:{_YEAR},\s*\d+(?:\([^)]*\))?:\s*{_PAGE}|;\s*{_YEAR})", book["title"]):
                    return None
                result.update(ENTRYTYPE="book")
                result.update({key: value.strip() for key, value in book.groupdict().items() if value})
                return result
            return None

    return _parse_vancouver(text)
