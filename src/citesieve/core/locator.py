"""Strict locator matching for journal citations with no declared title or identifier."""

from __future__ import annotations

import re
from typing import Any

from bibtexparser.customization import splitname
from bibtexparser.latexenc import latex_to_unicode

from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi
from citesieve.core.names import ParsedAuthor, normalize_name, parse_author, split_authors

# Only explicit journal aliases are expanded. Never infer identity from a
# substring or similarity of a journal name.
_JOURNAL_ALIASES = {
    "phys rev": "Physical Review",
    "phys rev lett": "Physical Review Letters",
    "phys rep": "Physics Reports",
    "phys lett": "Physics Letters",
    "nucl phys": "Nuclear Physics",
    "at data nucl data tables": "Atomic Data and Nuclear Data Tables",
    "annu rev nucl part sci": "Annual Review of Nuclear and Particle Science",
    "astrophys j": "The Astrophysical Journal",
    "the astrophys j": "The Astrophysical Journal",
    "astrophysical journal": "The Astrophysical Journal",
    "j of phys g": "Journal of Physics G: Nuclear and Particle Physics",
    "new j phys": "New Journal of Physics",
    "nat phys": "Nature Physics",
    "eur phys lett": "Europhysics Letters",
    "epl (europhysics letters)": "Europhysics Letters",
    "acta phys pol b": "Acta Physica Polonica B",
    "acta phys polon b": "Acta Physica Polonica B",
    "ann phys (n y)": "Annals of Physics",
    "ann phys (ny)": "Annals of Physics",
    "physica scripta": "Physica Scripta",
    "science": "Science",
    "classical quantum gravity": "Classical and Quantum Gravity",
    "gen relativ gravit": "General Relativity and Gravitation",
    "nature (london)": "Nature",
    "appl opt": "Applied Optics",
    "opt express": "Optics Express",
    "rev sci instrum": "Review of Scientific Instruments",
    "living rev relativity": "Living Reviews in Relativity",
    "space sci rev": "Space Science Reviews",
    "ann appl stat": "The Annals of Applied Statistics",
    "mon not r astron soc": "Monthly Notices of the Royal Astronomical Society",
    "astrophys j lett": "The Astrophysical Journal Letters",
    "annu rev astron astrophys": "Annual Review of Astronomy and Astrophysics",
    "living reviews in relativity": "Living Reviews in Relativity",
    "rev mod phys": "Reviews of Modern Physics",
    "ann rev nucl part sci": "Annual Review of Nuclear and Particle Science",
    "prog part nucl phys": "Progress in Particle and Nuclear Physics",
    "nucl sci tech": "Nuclear Science and Techniques",
    "sov phys jetp": "Soviet Physics JETP",
    "j phys b": "Journal of Physics B: Atomic, Molecular and Optical Physics",
    "journal of physics b": "Journal of Physics B: Atomic, Molecular and Optical Physics",
    "j phys g": "Journal of Physics G: Nuclear and Particle Physics",
    "journal of physics g": "Journal of Physics G: Nuclear and Particle Physics",
}
for _series_letters, _short, _full in (
    ("ABCDE", "phys rev", "Physical Review"),
    ("ABCDE", "int j mod phys", "International Journal of Modern Physics"),
    ("AB", "nucl phys", "Nuclear Physics"),
    ("ABCDE", "eur phys j", "European Physical Journal"),
    ("ABCDE", "euro phys j", "European Physical Journal"),
    ("ABCDE", "eur phys", "European Physical Journal"),
    ("AB", "phys lett", "Physics Letters"),
    ("AB", "mod phys lett", "Modern Physics Letters"),
):
    for _series in _series_letters:
        _JOURNAL_ALIASES[f"{_short} {_series.lower()}"] = f"{_full} {_series}"

# The explicit full names themselves resolve to the same canonical name.
_JOURNAL_ALIASES.update({name.lower(): name for name in tuple(_JOURNAL_ALIASES.values())})

_VOLUME_RE = re.compile(r"[1-9]\d*")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_PAGE_RE = re.compile(
    r"([A-Za-z]?\d+[A-Za-z]?)(?:\s*(\(R\)))?(?:\s*(?:--?|–|—)\s*[A-Za-z]?\d+[A-Za-z]?)?",
    re.I,
)
_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s<>]+")
_APS_DOI_RE = re.compile(r"10\.1103/physrev([a-e])\.(\d+)\.(\d+)")


def _text(value: Any) -> str:
    return str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def locator_journal(value: Any) -> str:
    """Return the full journal name for an explicit known alias or exact full name."""
    text = " ".join(_text(value).split())
    abbreviated = text.lower().replace(".", "")
    key = " ".join(abbreviated.split())
    if key in _JOURNAL_ALIASES:
        return _JOURNAL_ALIASES[key]
    # An exact full name can also establish identity. Unknown punctuated
    # abbreviations are not expanded or treated as a known full journal.
    if "." in text or not re.fullmatch(r"[^\W\d_][\w\s&'’:-]*", text):
        return ""
    return text if any(character.isalpha() for character in text) and len(text) >= 3 else ""


def _page(value: Any) -> str:
    match = _PAGE_RE.fullmatch(_text(value))
    return (match[1] + (match[2] or "")).upper() if match else ""


def _author(value: str) -> ParsedAuthor:
    # Physical sciences citations frequently concatenate dotted initials and
    # the surname, e.g. J.-F.Mathiot. Also support LWC-style initials when
    # explicitly uppercase and separated from the family name.
    text = latex_to_unicode(value)
    text = re.sub(r"(?<=[A-Za-z]\.)(?=[A-Z][^\W\d_A-Z])", " ", text)
    text = re.sub(r"(?<!\w)([A-Z]{2,4})(?=\s+[A-Z][^\W\d_A-Z])", lambda m: " ".join(m[1]), text)
    text = re.sub(r"(?<=, )([A-Z]{2,4})$", lambda m: " ".join(m[1]), text)
    # Initial-first citations explicitly mark the family-name boundary after
    # the last dotted initial, including compound family names.
    initial_first = re.fullmatch(
        r"((?:[A-Z][a-z]?\s*\.\s*(?:-\s*)?)+)([^\s].*)",
        text,
    )
    if initial_first and "," not in text:
        text = f"{initial_first[2].strip()}, {initial_first[1].strip()}"
    return parse_author(text)


def _valid_author(author: ParsedAuthor) -> bool:
    return bool(
        author.family and author.given and not author.is_collective
        and author.family not in {"others", "anonymous", "unknown", "al", "et al"}
        and all(token.isalpha() for token in author.given)
        and all(token.isalpha() for token in author.family.split())
    )


def _entry_authors(entry: dict) -> list[ParsedAuthor]:
    raw = entry.get("author")
    if not isinstance(raw, str):
        return []
    names = split_authors(raw)
    if entry.get("_authors_truncated") is True:
        if not names or names[-1].strip().casefold() != "others":
            return []
        names = names[:-1]
    authors = [_author(name) for name in names]
    return authors if authors and all(map(_valid_author, authors)) else []


def _record_authors(record: dict) -> list[ParsedAuthor]:
    raw = record.get("authors")
    if not isinstance(raw, list) or not all(isinstance(name, str) for name in raw):
        return []
    authors = [_author(name) for name in raw]
    if not authors or not all(map(_valid_author, authors)):
        return []
    structured = record.get("author_names")
    if structured is not None:
        if not isinstance(structured, list) or len(structured) != len(authors):
            return []
        for index, (parsed, name) in enumerate(zip(authors, structured, strict=True)):
            if not isinstance(name, dict) or not name.get("given") or not name.get("family"):
                return []
            source_name = _author(f"{name['family']}, {name['given']}")
            flat_name = normalize_name(raw[index])
            declared_name = normalize_name(f"{name['given']} {name['family']}")
            if not _valid_author(source_name) or (
                flat_name != declared_name and not _matching_author(parsed, source_name)
            ):
                return []
            authors[index] = source_name
    return authors


def _matching_author(left: ParsedAuthor, right: ParsedAuthor) -> bool:
    # Matching a surname alone or dropping an unmatched initial is insufficient.
    if (
        not _valid_author(left) or not _valid_author(right)
        or left.family != right.family
        or left.suffix != right.suffix
        or len(left.given) != len(right.given)
    ):
        return False
    return all(
        first == second or (
            min(len(first), len(second)) == 1 and first[0] == second[0]
        )
        for first, second in zip(left.given, right.given, strict=True)
    )


def _has_identifier(entry: dict) -> bool:
    return any(entry.get(key) for key in ("doi", "url", "eprint", "arxiv_id", "pmid", "pmcid", "isbn")) or bool(
        extract_arxiv_id(entry)
    )


def locator_query(entry: dict) -> str:
    """Construct a bibliographic search only for a fully specified titleless citation."""
    if _text(entry.get("title")) or _has_identifier(entry):
        return ""
    if entry.get("ENTRYTYPE") not in (None, "", "article"):
        return ""
    journal = locator_journal(entry.get("journal"))
    volume = _text(entry.get("volume"))
    page = _page(entry.get("pages"))
    year = _text(entry.get("year"))
    authors = _entry_authors(entry)
    if not journal or not _VOLUME_RE.fullmatch(volume) or not page or not _YEAR_RE.fullmatch(year) or not authors:
        return ""
    first = authors[0]
    name_parts = splitname(first.raw, strict_mode=False)
    family = " ".join(name_parts.get("von", []) + name_parts.get("last", []))
    # The search query keeps the submitted spelling (including accents).
    # Comparison still uses the normalized family name.
    if normalize_name(family) != first.family:
        family = first.family.title()
    return " ".join((journal, volume, page, year, family))


def locator_page(record: dict) -> str:
    """Read the first page or article number, with an exact APS DOI fallback."""
    pages = []
    for key in ("pages", "article_number"):
        raw = record.get(key)
        if raw:
            page = _page(raw)
            if not page:
                return ""
            pages.append(page)

    doi = normalize_doi(record.get("doi", "")).lower()
    aps = _APS_DOI_RE.fullmatch(doi)
    if aps:
        journal = locator_journal(record.get("venue") or record.get("journal"))
        if journal.lower() != f"physical review {aps[1]}" or _text(record.get("volume")) != aps[2]:
            return ""
        pages.append(aps[3])
    if not pages or len({page.removesuffix("(R)") for page in pages}) != 1:
        return ""
    # A rapid-communication designation may be supplied by the record while
    # its DOI encodes only the article number. Retain the designation.
    return next((page for page in pages if page.endswith("(R)")), pages[0])


def _complete_source_authors(record: dict) -> bool:
    return not (
        any(record.get(key) for key in (
            "authors_incomplete", "authors_truncated", "author_list_truncated", "_authors_truncated",
        ))
        or record.get("authors_complete") is False
        or record.get("authors_complete_in_record") is False
    )


def _matching_leading_author(left: ParsedAuthor, right: ParsedAuthor) -> bool:
    if _matching_author(left, right):
        return True
    if left.family != right.family or left.suffix != right.suffix:
        return False
    if left.given[0][0] != right.given[0][0] or len(left.given) == len(right.given):
        return False
    # An explicitly abbreviated name can have multiple initials for a single
    # written-out given name (Z. Y. versus Zhongyu). Accept this only as a
    # manual lead, and reject contradictory initials or full-name variants.
    if all(len(token) == 1 for token in left.given):
        initials, full_tokens = left.given, right.given
    elif all(len(token) == 1 for token in right.given):
        initials, full_tokens = right.given, left.given
    else:
        return False
    if len(full_tokens) >= len(initials) or all(len(token) == 1 for token in full_tokens):
        return False
    letters = iter("".join(full_tokens))
    return all(initial in letters for initial in initials)


def locator_author_lead(entry: dict, record: dict) -> bool:
    """Check ordered authors for a manual lead, allowing compacted given names."""
    authors = _entry_authors(entry)
    source_authors = _record_authors(record)
    return bool(
        entry.get("_authors_truncated") is not True
        and authors
        and len(authors) == len(source_authors)
        and _complete_source_authors(record)
        and all(_matching_leading_author(left, right) for left, right in zip(authors, source_authors, strict=True))
    )


def locator_author_prefix(entry: dict, record: dict) -> bool:
    """Require exact ordered declared authors for explicitly truncated citations."""
    if entry.get("_authors_truncated") is not True:
        return False
    authors = _entry_authors(entry)
    source_authors = _record_authors(record)
    return bool(
        authors
        and len(authors) < len(source_authors)
        and _complete_source_authors(record)
        and all(_matching_author(left, right) for left, right in zip(authors, source_authors[:len(authors)], strict=True))
    )


def locator_conflicts(entry: dict, record: dict) -> list[str]:
    """Report every unsupported or conflicting field in a prospective locator match."""
    conflicts = []
    journal = locator_journal(entry.get("journal"))
    source_journal = locator_journal(record.get("venue") or record.get("journal"))
    if not journal or journal.lower() != source_journal.lower():
        conflicts.append("journal")
    volume = _text(entry.get("volume"))
    if not _VOLUME_RE.fullmatch(volume) or volume != _text(record.get("volume")):
        conflicts.append("volume")
    page = _page(entry.get("pages"))
    if not page or page != locator_page(record):
        conflicts.append("pages")
    year = _text(entry.get("year"))
    if not _YEAR_RE.fullmatch(year) or year != _text(record.get("year")):
        conflicts.append("year")

    authors = _entry_authors(entry)
    source_authors = _record_authors(record)
    if (
        entry.get("_authors_truncated") is True
        or not authors or len(authors) != len(source_authors)
        or not all(_matching_author(left, right) for left, right in zip(authors, source_authors, strict=True))
        or not _complete_source_authors(record)
    ):
        conflicts.append("author")
    doi = normalize_doi(record.get("doi", "")).lower()
    if (
        _has_identifier(entry) or not _DOI_RE.fullmatch(doi) or extract_arxiv_id(record)
        or any(record.get(key) for key in ("arxiv_id", "eprint"))
        or any(record.get(key) and normalize_doi(record[key]).lower() != doi for key in ("raw_id", "linked_registry_doi"))
        or (
            re.match(r"^https?://(?:dx\.)?doi\.org/", _text(record.get("url")), re.I)
            and normalize_doi(record["url"]).lower() != doi
        )
    ):
        conflicts.append("doi")
    if _text(entry.get("title")) or not isinstance(record.get("title"), str) or not record["title"].strip():
        conflicts.append("title")
    if record.get("retracted") is not False or record.get("retraction_notice"):
        conflicts.append("retracted")
    if record.get("source") not in {"crossref", "crossref_bibliographic"}:
        conflicts.append("source")
    if record.get("crossref_type") != "journal-article" or record.get("entry_type") not in (None, "", "article"):
        conflicts.append("type")
    if any(record.get(key) for key in ("metadata_conflicts", "identifier_conflicts", "version_conflicts")):
        conflicts.append("metadata")
    return conflicts
