"""Comparison primitives for titles, identifiers, venues, and BibTeX entries."""

from __future__ import annotations

from citesieve.core.compare.entry import (
    DEFAULT_AUTHOR_THRESHOLD,
    DEFAULT_TITLE_THRESHOLD,
    compare_entry,
)
from citesieve.core.compare.identifiers import (
    extract_arxiv_id,
    github_repository,
    normalize_doi,
)
from citesieve.core.compare.title import (
    extract_title_numbers,
    is_pdf_glued_title,
    is_title_with_glued_suffix,
    normalize_title,
    strip_thousands_commas,
    title_spacing_variant,
    title_word_difference,
)
from citesieve.core.compare.venues import (
    canonical_venue_display,
    canonical_venue_match,
    is_known_academic_venue,
    normalize_venue,
)

__all__ = [
    "DEFAULT_AUTHOR_THRESHOLD",
    "DEFAULT_TITLE_THRESHOLD",
    "canonical_venue_display",
    "canonical_venue_match",
    "compare_entry",
    "extract_arxiv_id",
    "extract_title_numbers",
    "github_repository",
    "is_known_academic_venue",
    "is_pdf_glued_title",
    "is_title_with_glued_suffix",
    "normalize_doi",
    "normalize_title",
    "normalize_venue",
    "strip_thousands_commas",
    "title_spacing_variant",
    "title_word_difference",
]
