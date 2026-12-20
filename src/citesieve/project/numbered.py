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
_BOOK = re.compile(
    rf"(?P<title>.+?)\.\s+(?:In\.,\s*vol\.\s*(?P<volume>\d+)\.\s+)?"
    rf"(?P<address>[A-Z][^:;.\d]+):\s*(?P<publisher>[^:;.]+);\s*(?P<year>{_YEAR})"
    rf"(?::\s*(?P<pages>{_PAGES}))?\.?$"
)
_JOURNAL_WORD = re.compile(r"[A-Z][^\W\d_]*(?:[-’'][^\W\d_]+)*\.?")
_JOURNAL_PARTICLES = {"of", "the", "and", "in", "for", "on", "de", "&"}


def parse_numbered_biomed(raw: str) -> dict[str, str] | None:
    """Read a single delimited biomedical citation, preserving the supplied metadata."""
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
    if not separator or not author_text or not body.strip():
        return None
    truncated = re.search(r"(?:,?\s+)et\s+al\.?$", author_text)
    if truncated:
        author_text = author_text[:truncated.start()].rstrip(", ")
    authors = []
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
    result = {"author": " and ".join(authors)}
    body = body.strip()

    article = _ARTICLE.search(body)
    if article:
        before_year = body[:article.start()].rstrip()
        # A complete article locator earlier in the citation indicates that
        # the input may contain two references. Never merge their fields.
        if re.search(rf"{_YEAR},\s*\d+(?:\([^)]*\))?:\s*{_PAGE}", before_year):
            return None
        for boundary in re.finditer(r"[.?!]\s+", before_year):
            journal = before_year[boundary.end():]
            words = journal.split()
            if not words or len(words) > 12 or not _JOURNAL_WORD.fullmatch(words[0]):
                continue
            if any(word not in _JOURNAL_PARTICLES and not _JOURNAL_WORD.fullmatch(word) for word in words):
                continue
            title = before_year[:boundary.start() + 1].rstrip(".").strip()
            if not title:
                return None
            result.update(ENTRYTYPE="article", title=title, journal=journal)
            result.update({key: value for key, value in article.groupdict().items() if value})
            return result
        return None

    book = _BOOK.fullmatch(body)
    if book:
        if re.search(rf"(?:{_YEAR},\s*\d+(?:\([^)]*\))?:\s*{_PAGE}|;\s*{_YEAR})", book["title"]):
            return None
        result.update(ENTRYTYPE="book")
        result.update({key: value.strip() for key, value in book.groupdict().items() if value})
        return result
    return None
