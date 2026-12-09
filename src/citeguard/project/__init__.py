"""Project layer: LaTeX/.bbl collection, arXiv auto-fetch, safe ZIP/PDF/text intake, and surgical .bib patching."""

from __future__ import annotations

from citeguard.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec
from citeguard.project.bbl import inspect_bbl, parse_bbl
from citeguard.project.bib_patch import apply_bib_patch, build_bib_patch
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

__all__ = [
    "MAX_PROJECT_BYTES",
    "MAX_REQUEST_BYTES",
    "active_tex",
    "apply_bib_patch",
    "build_bib_patch",
    "collect_latex_project",
    "extract_cited_keys",
    "extract_project_zip",
    "fetch_arxiv_paper",
    "inspect_bbl",
    "list_tex_candidates",
    "llm_extract_references",
    "parse_arxiv_spec",
    "parse_bbl",
    "preview_input",
]
