"""External metadata source adapters, runtime state, caching, and health checks."""

from __future__ import annotations

from citesieve.sources._text import sanitize_secrets, strip_api_key_from_url
from citesieve.sources.abstracts import fetch_abstract_for_result
from citesieve.sources.arxiv import (
    arxiv_history_metadata,
    fetch_arxiv_batch,
    fetch_arxiv_metadata,
    search_arxiv_candidates,
)
from citesieve.sources.biomed import fetch_europe_pmc_doi, fetch_pmid, search_europe_pmc
from citesieve.sources.books import search_openlibrary_books
from citesieve.sources.cs import (
    SUPPLEMENTARY_SOURCES,
    acl_index_path,
    fetch_semantic_scholar_paper,
    search_acl_anthology,
    search_dblp,
    search_openreview,
    search_semantic_scholar,
    update_acl_index,
)
from citesieve.sources.domain import (
    fetch_inspire_hep_doi,
    search_inspire_hep,
    search_zbmath,
)
from citesieve.sources.health import check_sources_health, summarize_source_failures
from citesieve.sources.http import (
    ApiRequestError,
    SourceNotFound,
    fetch_bytes,
    fetch_text,
    fetch_text_with_url,
    http_get,
    private_address_reason,
)
from citesieve.sources.registries import (
    fetch_crossref_doi,
    fetch_datacite_doi,
    fetch_openalex_doi,
    fetch_openalex_doi_batch,
    reconstruct_openalex_abstract,
    search_crossref_locator,
    search_crossref_title,
    search_datacite_title,
    search_openalex_title,
    strip_jats_xml,
)
from citesieve.sources.retractions import (
    build_retraction_watch_index_from_csv,
    inspect_retraction_watch_index,
    lookup_retraction_watch,
    retraction_watch_index_path,
    update_retraction_watch_index,
)
from citesieve.sources.runtime import (
    Runtime,
    SourceCoordinator,
    bind_context,
    cache_get,
    cache_get_entry,
    cache_key,
    cache_set,
    cache_set_not_found,
    current_runtime,
    run_in_context,
    source_slot,
    submit_in_context,
    use_runtime,
)
from citesieve.sources.software import repository_records, repository_records_with_trace
from citesieve.sources.web import (
    extract_page_records,
    fetch_pdf_front_matter,
    same_document_url,
    webpage_metadata,
)

__all__ = [
    "ApiRequestError",
    "Runtime",
    "SUPPLEMENTARY_SOURCES",
    "SourceCoordinator",
    "SourceNotFound",
    "acl_index_path",
    "arxiv_history_metadata",
    "bind_context",
    "build_retraction_watch_index_from_csv",
    "cache_get",
    "cache_get_entry",
    "cache_key",
    "cache_set",
    "cache_set_not_found",
    "check_sources_health",
    "current_runtime",
    "extract_page_records",
    "fetch_abstract_for_result",
    "fetch_arxiv_batch",
    "fetch_arxiv_metadata",
    "fetch_bytes",
    "fetch_crossref_doi",
    "fetch_datacite_doi",
    "fetch_europe_pmc_doi",
    "fetch_inspire_hep_doi",
    "fetch_openalex_doi",
    "fetch_openalex_doi_batch",
    "fetch_pdf_front_matter",
    "fetch_pmid",
    "fetch_semantic_scholar_paper",
    "fetch_text",
    "fetch_text_with_url",
    "http_get",
    "inspect_retraction_watch_index",
    "lookup_retraction_watch",
    "private_address_reason",
    "reconstruct_openalex_abstract",
    "repository_records",
    "repository_records_with_trace",
    "retraction_watch_index_path",
    "run_in_context",
    "same_document_url",
    "sanitize_secrets",
    "search_acl_anthology",
    "search_arxiv_candidates",
    "search_crossref_locator",
    "search_crossref_title",
    "search_datacite_title",
    "search_dblp",
    "search_europe_pmc",
    "search_inspire_hep",
    "search_openalex_title",
    "search_openlibrary_books",
    "search_openreview",
    "search_semantic_scholar",
    "search_zbmath",
    "source_slot",
    "strip_api_key_from_url",
    "strip_jats_xml",
    "submit_in_context",
    "summarize_source_failures",
    "update_acl_index",
    "update_retraction_watch_index",
    "use_runtime",
    "webpage_metadata",
]
