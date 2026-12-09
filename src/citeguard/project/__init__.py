"""Project layer: LaTeX/.bbl collection, remote arXiv/OpenReview/PDF/GROBID intake, claims, and .bib patching."""

from __future__ import annotations

from citeguard.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec
from citeguard.project.bbl import inspect_bbl, parse_bbl
from citeguard.project.bib_patch import apply_bib_patch, build_bib_patch
from citeguard.project.claims import extract_citation_contexts, extract_citation_contexts_from_tex
from citeguard.project.grobid import extract_references_grobid
from citeguard.project.intake import (
    MAX_PROJECT_BYTES,
    MAX_REQUEST_BYTES,
    extract_project_zip,
    llm_extract_references,
    preview_input,
)
from citeguard.project.latex import (
    active_tex,
    collect_latex_project,
    extract_cited_keys,
    list_tex_candidates,
)
from citeguard.project.remote_sources import (
    fetch_openreview_paper,
    fetch_pdf_url_paper,
    is_pdf_url,
    parse_openreview_spec,
)

__all__ = [
    "MAX_PROJECT_BYTES",
    "MAX_REQUEST_BYTES",
    "active_tex",
    "apply_bib_patch",
    "build_bib_patch",
    "collect_latex_project",
    "extract_citation_contexts",
    "extract_citation_contexts_from_tex",
    "extract_cited_keys",
    "extract_project_zip",
    "extract_references_grobid",
    "fetch_arxiv_paper",
    "fetch_openreview_paper",
    "fetch_pdf_url_paper",
    "inspect_bbl",
    "is_pdf_url",
    "list_tex_candidates",
    "llm_extract_references",
    "parse_arxiv_spec",
    "parse_bbl",
    "parse_openreview_spec",
    "preview_input",
]
