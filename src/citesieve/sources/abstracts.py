"""Authoritative abstract aggregation across arXiv, Europe PMC, OpenAlex, and Crossref."""

from __future__ import annotations

from typing import Any

from rapidfuzz import fuzz

from citesieve.sources._text import clean_text, extract_arxiv_id, normalize_doi, normalize_title
from citesieve.sources.arxiv import fetch_arxiv_metadata, search_arxiv_candidates
from citesieve.sources.biomed import fetch_europe_pmc_doi, fetch_pmid, search_europe_pmc
from citesieve.sources.http import ApiRequestError
from citesieve.sources.registries import (
    fetch_crossref_doi,
    fetch_openalex_doi,
    search_openalex_title,
)

_TITLE_MATCH_MIN_SCORE = 88.0
_ARXIV_TITLE_MATCH_MIN_SCORE = 92.0


def _read_embedded_abstract(record: dict[str, Any] | None) -> str:
    if not isinstance(record, dict):
        return ""
    direct = clean_text(record.get("abstract"))
    if direct:
        return direct
    extra = record.get("extra")
    if isinstance(extra, dict):
        nested = clean_text(extra.get("abstract"))
        if nested:
            return nested
    return ""


def _best_title_abstract(
    target_title: str,
    candidates: list[dict[str, Any]],
    *,
    min_score: float = _TITLE_MATCH_MIN_SCORE,
) -> tuple[str, dict[str, Any]] | None:
    norm_target = normalize_title(target_title)
    if not norm_target:
        return None
    best_score = 0.0
    best_pair: tuple[str, dict[str, Any]] | None = None
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        abstract = _read_embedded_abstract(cand)
        if not abstract:
            continue
        cand_title = clean_text(cand.get("title"))
        if not cand_title:
            continue
        score = float(fuzz.token_sort_ratio(norm_target, normalize_title(cand_title)))
        if score >= min_score and score > best_score:
            best_score = score
            best_pair = (abstract, cand)
    return best_pair


def fetch_abstract_for_result(result: dict[str, Any]) -> dict[str, Any]:
    """Retrieve an authoritative abstract for a verification result dict.

    Cascade:
    1. Embedded ``api_data["abstract"]`` or ``api_data["extra"]["abstract"]``
    2. arXiv Atom API (when an arXiv ID is present)
    3. Europe PMC by PMID (when a PMID is present)
    4. Europe PMC / OpenAlex / Crossref by DOI (when a DOI is present)
    5. Europe PMC / OpenAlex by high-similarity title match (``>= 88``)

    Always returns ``{"abstract": str, "source": str, "url": str, "available": bool}``.
    """
    if not isinstance(result, dict):
        return {"abstract": "", "source": "", "url": "", "available": False}

    api_data = result.get("api_data") if isinstance(result.get("api_data"), dict) else {}
    orig = result.get("original_fields") if isinstance(result.get("original_fields"), dict) else {}

    embedded = _read_embedded_abstract(api_data)
    if embedded:
        return {
            "abstract": embedded,
            "source": str(api_data.get("source") or result.get("source") or "api_data"),
            "url": str(api_data.get("url") or ""),
            "available": True,
        }

    arxiv_id = (
        extract_arxiv_id(str(api_data.get("arxiv_id") or ""))
        or extract_arxiv_id(api_data)
        or extract_arxiv_id(orig)
        or extract_arxiv_id(str(result.get("bib_doi") or ""))
    )
    if arxiv_id:
        try:
            arxiv_rec = fetch_arxiv_metadata(arxiv_id)
            abstract = _read_embedded_abstract(arxiv_rec)
            if abstract and arxiv_rec is not None:
                return {
                    "abstract": abstract,
                    "source": str(arxiv_rec.get("source") or "arxiv"),
                    "url": str(arxiv_rec.get("url") or ""),
                    "available": True,
                }
        except ApiRequestError:
            pass

    pmid = clean_text(str(api_data.get("pmid") or orig.get("pmid") or ""))
    if pmid:
        try:
            pmid_rec = fetch_pmid(pmid)
            abstract = _read_embedded_abstract(pmid_rec)
            if abstract and pmid_rec is not None:
                return {
                    "abstract": abstract,
                    "source": str(pmid_rec.get("source") or "europe_pmc"),
                    "url": str(pmid_rec.get("url") or ""),
                    "available": True,
                }
        except ApiRequestError:
            pass

    doi = (
        normalize_doi(str(api_data.get("doi") or ""))
        or normalize_doi(str(result.get("bib_doi") or ""))
        or normalize_doi(str(orig.get("doi") or ""))
    )
    if doi:
        for fetcher in (fetch_europe_pmc_doi, fetch_openalex_doi, fetch_crossref_doi):
            try:
                rec = fetcher(doi)
                abstract = _read_embedded_abstract(rec)
                if abstract and rec is not None:
                    return {
                        "abstract": abstract,
                        "source": str(rec.get("source") or ""),
                        "url": str(rec.get("url") or ""),
                        "available": True,
                    }
            except ApiRequestError:
                continue

    title = (
        clean_text(api_data.get("title"))
        or clean_text(result.get("bib_title"))
        or clean_text(orig.get("title"))
    )
    if title:
        for search_fn, min_score in (
            (lambda q: search_europe_pmc(q, limit=3), _TITLE_MATCH_MIN_SCORE),
            (lambda q: search_openalex_title(q, rows=3), _TITLE_MATCH_MIN_SCORE),
            (lambda q: search_arxiv_candidates(q, max_results=3), _ARXIV_TITLE_MATCH_MIN_SCORE),
        ):
            try:
                candidates = search_fn(title)
            except ApiRequestError:
                continue
            matched = _best_title_abstract(title, candidates, min_score=min_score)
            if matched is not None:
                abstract, rec = matched
                return {
                    "abstract": abstract,
                    "source": str(rec.get("source") or ""),
                    "url": str(rec.get("url") or ""),
                    "available": True,
                }

    return {"abstract": "", "source": "", "url": "", "available": False}
