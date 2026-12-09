"""Core BibTeX loading, normalization, comparison, risk triage, and review planning."""

from __future__ import annotations

from citeguard.core.compare.entry import (
    DEFAULT_AUTHOR_THRESHOLD,
    DEFAULT_TITLE_THRESHOLD,
    compare_entry,
)
from citeguard.core.compare.identifiers import (
    extract_arxiv_id,
    github_repository,
    normalize_doi,
)
from citeguard.core.compare.title import (
    extract_title_numbers,
    is_pdf_glued_title,
    is_title_with_glued_suffix,
    normalize_title,
    strip_thousands_commas,
    title_spacing_variant,
    title_word_difference,
)
from citeguard.core.compare.venues import (
    canonical_venue_display,
    canonical_venue_match,
    is_known_academic_venue,
    normalize_venue,
)
from citeguard.core.duplicates import find_duplicate_entries
from citeguard.core.enrich import plan_enrichment_changes
from citeguard.core.loader import (
    BibInput,
    inspect_bib,
    load_bib,
    mask_bib_comments,
    resolve_inheritance,
)
from citeguard.core.names import (
    ParsedAuthor,
    author_checks,
    east_asian_order_swap,
    expand_latex_commands,
    given_name_variant,
    name_parts,
    normalize_name,
    parse_author,
    same_person,
    split_authors,
    surname_spacing_variant,
    umlaut_name_variant,
    unicode_entry,
)
from citeguard.core.review_plan import (
    build_review_plan,
    review_plan_csv,
    review_plan_markdown,
    review_section,
)
from citeguard.core.risk import (
    annotate_results,
    assess_risk,
    resource_reasons,
)

__all__ = [
    "BibInput",
    "DEFAULT_AUTHOR_THRESHOLD",
    "DEFAULT_TITLE_THRESHOLD",
    "ParsedAuthor",
    "annotate_results",
    "assess_risk",
    "author_checks",
    "build_review_plan",
    "canonical_venue_display",
    "canonical_venue_match",
    "compare_entry",
    "east_asian_order_swap",
    "expand_latex_commands",
    "extract_arxiv_id",
    "extract_title_numbers",
    "find_duplicate_entries",
    "github_repository",
    "given_name_variant",
    "inspect_bib",
    "is_known_academic_venue",
    "is_pdf_glued_title",
    "is_title_with_glued_suffix",
    "load_bib",
    "mask_bib_comments",
    "name_parts",
    "normalize_doi",
    "normalize_name",
    "normalize_title",
    "normalize_venue",
    "parse_author",
    "plan_enrichment_changes",
    "resolve_inheritance",
    "resource_reasons",
    "review_plan_csv",
    "review_plan_markdown",
    "review_section",
    "same_person",
    "split_authors",
    "strip_thousands_commas",
    "surname_spacing_variant",
    "title_spacing_variant",
    "title_word_difference",
    "umlaut_name_variant",
    "unicode_entry",
]
