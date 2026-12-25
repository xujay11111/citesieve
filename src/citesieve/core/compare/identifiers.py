"""Identifier normalization for DOIs, arXiv IDs, and GitHub repositories.

Re-exports canonical implementations from the Layer-0 ``citesieve.text`` module.
"""

from __future__ import annotations

from citesieve.text import (
    extract_arxiv_id,
    github_repository,
    normalize_doi,
)

__all__ = [
    "extract_arxiv_id",
    "github_repository",
    "normalize_doi",
]
