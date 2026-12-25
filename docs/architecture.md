# CiteSieve Architecture & Cross-Module Contracts (`v0.3.0b1`)

This document is the authoritative contract between CiteSieve's five subsystems:
`core`, `sources`, `project`, `workflow`, and `web`. Every implementation and
external contribution MUST adhere to the module boundaries, function signatures,
and JSON schemas below.

---

## 1. Layering & Acyclic Dependency Graph

```text
Layer 0 (stdlib only):
  citesieve.models   — shared constants, dataclasses, TypedDicts
  citesieve.i18n     — zh/en catalog and t(key, lang="zh", **kwargs)

Layer 1 (stdlib + bibtexparser + rapidfuzz):
  citesieve.core     — BibTeX span loader, CJK & western author/title/venue normalizers,
                       field comparison, hallucination risk triage, duplicate detector,
                       auto-enrichment planner, review plan & flat CSV/MD generation
                       (MUST NOT import sources, project, or workflow)

Layer 2 (Layer 0 + isolated I/O):
  citesieve.sources  — Thread-safe Runtime, SourceCoordinator (BoundedSemaphore),
                       SSRF/HTTP-308 hardened HTTP, 11 scholarly/biomed/book/software/
                       web adapters, abstract aggregator, source health checks
                       (MUST NOT import core, project, or workflow)
  citesieve.project  — LaTeX project collector, native .bbl parser, safe streaming ZIP/tar
                       extractors, arXiv/OpenReview/PDF URL fetchers, optional GROBID
                       TEI-XML client, citation context extractor, span-based .bib patcher

Layer 3 (orchestration):
  citesieve.workflow — Tiered concurrent verify_reference/verify_entries (with batch arXiv
                       pre-fetch), parallel follow-up review_reference, grounded Phase-2
                       claim checker, batch leaderboard, AuditJobs, Markdown/HTML/JSON
                       reporters, Rich CLI, local HTTP workbench server, stdio MCP server

Layer 4 (browser UI):
  citesieve.web      — Zero-CDN, strict-CSP vanilla HTML/CSS/JS bilingual workbench
                       consuming /api/*
```

### Global Invariants

1. **No Pi RPC / No Node Subprocess**: Verification, follow-up, claim checking, batch auditing, and workbench jobs run purely in Python.
2. **Thread-Safe Context Propagation**: Any `ThreadPoolExecutor` worker touching `sources` MUST execute via `citesieve.sources.run_in_context(...)` / `submit_in_context(...)` (`contextvars.copy_context()`).
3. **Bilingual by Default**: Machine issue/diagnostic codes stay stable ASCII (`TITLE_MISMATCH`, `RETRACTED`, `PRIMARY_REGISTRY_UNAVAILABLE`, `GROUNDING_FAILED`, etc.); rendered labels/messages accept `lang: str = "zh"` (`"zh"` or `"en"`) via `citesieve.i18n.t(...)`.
4. **Clean Numeric Formatting**: Similarity percentages in user-facing messages and reports MUST be formatted to at most 1 decimal place (`{score:.1f}%`), never raw Python floats.
5. **UTF-8 Everywhere**: All text file reads/writes explicitly pass `encoding="utf-8"` (with `errors="replace"` for untrusted LaTeX/user text where appropriate).

---

## 2. Shared Models (`citesieve.models`) & Localization (`citesieve.i18n`)

- `SCHEMA_VERSION = 2`
- `ENTRY_STATUSES = ("OK", "WARNING", "ERROR", "NOT_FOUND", "UNVERIFIED")`
- `STATUS_ORDER = {"ERROR": 0, "NOT_FOUND": 1, "UNVERIFIED": 2, "WARNING": 3, "OK": 4}`
- `RISK_LEVELS = ("high", "medium", "low", "unknown", "none")`
- `RISK_ORDER = {"high": 0, "medium": 1, "low": 2, "unknown": 3, "none": 4}`
- `CHECK_STATES = ("matched", "needs_review", "mismatch", "not_provided", "source_missing", "unverified")`
- `FOLLOW_UP_OUTCOMES = ("SUPPORTED", "PARTIALLY_SUPPORTED", "NEEDS_REVIEW", "UNVERIFIED")`
- Dataclasses with `.to_dict()` / `.from_dict()`:
  - `CheckResult(state, input_value=None, source_value=None)`
  - `SourceRecord(source, title="", authors=[], editors=[], year="", doi="", arxiv_id="", venue="", url="", entry_type="", volume="", number="", pages="", publisher="", software_version="", metadata_route="", publication_dates={}, linked_registry_doi="", retracted=False, retraction_notice="", raw_id="", extra={})`
  - `VerificationResult(key, status, ..., retracted=False, acknowledged=False, extra={})`
  - `PatchHunk(key, field, old_value, new_value, start_offset, end_offset, line_start=0, line_end=0, reason="", evidence_ids=[], source_urls=[])`
- Localization helpers: `t(key, lang="zh", **kwargs)`, `risk_label(level, lang)`, `status_label(status, lang)`, `category_label(category, lang)`, `normalize_lang(lang)`.

---

## 3. Core Contract (`citesieve.core`)

Internal layout:
- `core/loader.py`: `BibInput`, `load_bib`, `inspect_bib`, `resolve_inheritance`, `mask_bib_comments`
- `core/names.py`: `ParsedAuthor`, `parse_author`, `author_checks`, `normalize_name`, `split_authors`, `same_person`, `unicode_entry`, `expand_latex_commands`, `east_asian_order_swap`, `given_name_variant`, `surname_spacing_variant`, `umlaut_name_variant`
- `core/compare/title.py`: `normalize_title`, `extract_title_numbers`, `strip_thousands_commas`, `title_word_difference`, `title_spacing_variant`, `is_pdf_glued_title`, `is_title_with_glued_suffix`
- `core/compare/identifiers.py`: `normalize_doi`, `extract_arxiv_id`, `github_repository`
- `core/compare/venues.py`: `normalize_venue`, `canonical_venue_match`, `canonical_venue_display`, `is_known_academic_venue`
- `core/compare/entry.py`: `compare_entry`
- `core/risk.py`: `assess_risk`, `annotate_results`, `resource_reasons`
- `core/duplicates.py`: `find_duplicate_entries`
- `core/enrich.py`: `plan_enrichment_changes`
- `core/review_plan.py`: `review_section`, `build_review_plan`, `review_plan_markdown`, `review_plan_csv`
- `core/__init__.py` re-exports all public symbols below.

### Locked Signatures & Rules

```python
@dataclass
class BibInput:
    entries: list[dict[str, Any]]
    diagnostics: list[dict[str, Any]]
    raw_text: str = ""

def inspect_bib(path: Path | str, *, resolve_inherited_fields: bool = True) -> BibInput: ...
def load_bib(path: Path | str, *, resolve_inherited_fields: bool = True) -> list[dict[str, Any]]: ...
def resolve_inheritance(entries: list[dict[str, Any]], *, diagnostics: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]: ...
```
- Each entry dict retains metadata spans: `_source_file`, `_start_offset`, `_end_offset`, `_line_start`, `_line_end`, `_declared_fields`, `_inherited_fields`.

```python
@dataclass(frozen=True)
class ParsedAuthor:
    raw: str
    family: str
    given: list[str]
    suffix: str = ""
    is_collective: bool = False

def parse_author(value: str) -> ParsedAuthor: ...
def split_authors(raw: str) -> list[str]: ...
def author_checks(bib_authors: str, source_authors: list[str], *, threshold: int = 72, lang: str = "zh") -> dict[str, Any]: ...
```
- Handles `Jr.`/`Sr.`/`II`/`III`/`IV` suffixes, compound surname particles (`van`, `von`, `de`, `de la`, `Van Gool`), brace-protected collectives (`{OpenAI}`), greedy order-preserving `same_person` matching, East Asian 2-token order swap (`Wei Li` ↔ `Li Wei` → `needs_review` `AUTHOR_ORDER_VARIANT`), and **CJK/Chinese names & delimiters** (`、` / `，` / `；`, compound surnames `欧阳`/`司马`/`上官`/`诸葛`/etc., `等` abbreviation).

```python
def normalize_title(title: str) -> str: ...
def title_word_difference(bib_title: str, api_title: str) -> dict[str, Any] | None: ...
def is_pdf_glued_title(title: str) -> bool: ...
def is_title_with_glued_suffix(bib_title: str, api_title: str) -> bool: ...
def canonical_venue_match(left: str, right: str) -> bool: ...
def canonical_venue_display(venue: str, *, style: str = "preserve") -> str: ...
```
- `normalize_title` applies Unicode `NFKC` normalization (expanding ligatures `ﬁ`, `ﬂ`, `ﬀ`, `ﬃ`, `ﬄ`), strips thousands commas inside numbers (`1,000` ↔ `1000`), and preserves CJK ideographs cleanly.
- `title_word_difference` detects scientific antonym/negation polarity flips (`with`↔`without`, `unsupervised`↔`supervised`, `zero-shot`↔`few-shot`, `linear`↔`quadratic`, `无监督`↔`有监督`) and version/model number swaps (`16x16`↔`32x32`, `GPT-4`↔`GPT-4V`) while normalizing equivalent Roman↔Arabic structural numerals (`Part I`↔`Part 1`).
- `is_title_with_glued_suffix` identifies trailing PDF-merged venue suffixes (`PDF_TITLE_SUFFIX_GLUED`, `needs_review`) without weakening detection of mid-title corruptions or fake sequels.

```python
def compare_entry(
    entry: dict[str, Any],
    *,
    api_data: dict[str, Any] | None,
    source: str | None,
    match_score: int,
    title_threshold: int = 82,
    author_threshold: int = 72,
    api_errors: list[str] | None = None,
    doi_lookup_issue: str | None = None,
    identifier_issue_code: str = "IDENTIFIER_UNVERIFIED",
    identifier_issue_severity: str = "warning",
    lang: str = "zh",
) -> dict[str, Any]: ...

def assess_risk(result: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]: ...
def annotate_results(results: list[dict[str, Any]], *, lang: str = "zh") -> dict[str, int]: ...
```
- Mandatory triage rules in `assess_risk`:
  1. `RETRACTED` → `high`.
  2. `ARXIV_NOT_FOUND`, `ARXIV_MISMATCH`, DOI confirmed absent in Crossref & DataCite, or identifier-routed `TITLE_MISMATCH` → `high`.
  3. `NOT_FOUND` / `UNVERIFIED` with `>= 3` title sources `no_match` → `high`, EXCEPT:
     - **Primary Registry Quorum Guard**: when `status == "UNVERIFIED"`, requires at least one primary general registry (`crossref`/`crossref_title`/`openalex`/`openalex_title`) to have completed `no_match` before escalating to `high`; otherwise `unknown` (`PRIMARY_REGISTRY_UNAVAILABLE`).
     - **Strong non-paper resource signals ONLY** (`@software`/`@online`/`@webpage`/`@manual`, or non-paper URL domains `github.com`, `huggingface.co`, `*.github.io`, `docs.*`, `/blog/`) → `unknown`.
     - **PDF glued-word extraction artifact** (`is_pdf_glued_title`) → `unknown`.
  4. `title.state in {"matched", "needs_review"}` with `AUTHOR_MISMATCH` (`wrong / declared >= 0.30` for `declared >= 2`) → `medium`.
  5. Accessible GitHub repo fallback (`github_repository_title`) and `github_citation` recommended-paper entries do not falsely escalate short-name/repo-vs-paper title differences to `medium`.
  6. Missing `_declared_fields` falls back cleanly to `original_fields`.

```python
def find_duplicate_entries(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]] | None = None,
    *,
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Group duplicate entries by normalized DOI, versionless arXiv ID, or >=94% title
    similarity (+ matching year or overlapping first author), guarded against distinct
    version/number tokens (e.g. v1 vs v3, Part 1 vs Part 2)."""

def plan_enrichment_changes(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    venue_style: str = "preserve",  # 'preserve' | 'short' | 'full'
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Plan safe additive metadata enrichments (DOI, versionless arXiv eprint +
    archiveprefix, pages, volume, number, publisher, canonical venue) for high-confidence
    verified entries only, skipping preprint/hosting platforms as journal on @misc/@software."""

def build_review_plan(report: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]: ...
def review_plan_csv(plan: dict[str, Any], *, lang: str = "zh") -> str: ...
```

---

## 4. Sources Contract (`citesieve.sources`)

Internal layout (strictly independent of `citesieve.core`):
- `sources/runtime.py`: `Runtime`, `SourceCoordinator`, `use_runtime`, `current_runtime`, `run_in_context`, `bind_context`, `submit_in_context`, `source_slot`, UTF-8 atomic disk cache (`cache_get`, `cache_set`, `cache_key` stripping `api_key`)
- `sources/http.py`: `ApiRequestError`, `SourceNotFound`, `private_address_reason`, `http_get`, `fetch_text`, `fetch_text_with_url`, `fetch_bytes`
- `sources/registries.py`: `fetch_crossref_doi`, `search_crossref_title`, `fetch_datacite_doi`, `search_datacite_title`, `fetch_openalex_doi`, `search_openalex_title`, `reconstruct_openalex_abstract`, `strip_jats_xml`
- `sources/arxiv.py`: `fetch_arxiv_metadata`, `fetch_arxiv_batch`, `search_arxiv_candidates`, `arxiv_history_metadata`
- `sources/cs.py`: `search_openreview` (v2 + v1 fallback/merge), `search_acl_anthology` (local SQLite FTS5, zero silent network download), `update_acl_index`, `search_dblp`, `search_semantic_scholar`
- `sources/biomed.py`: `search_europe_pmc`, `fetch_pmid`, `fetch_europe_pmc_doi` (retraction + abstract extraction)
- `sources/books.py`: `search_openlibrary_books` (ISBN & title+author book lookup)
- `sources/software.py`: `repository_records`, `repository_records_with_trace` (hardened `_CffLoader`, Git blob SHA-1 verification, `GITHUB_TOKEN` Bearer auth)
- `sources/web.py`: `webpage_metadata`, `extract_page_records`, `same_document_url`, `fetch_pdf_front_matter`
- `sources/abstracts.py`: `fetch_abstract_for_result` (cascading abstract aggregator: `api_data` → arXiv → Europe PMC → OpenAlex → Crossref → high-similarity title match)
- `sources/health.py`: `check_sources_health(*, timeout=5.0, runtime=None, grobid_url="")`, `summarize_source_failures`

### Key Security & Concurrency Rules
- `SourceCoordinator` uses per-host `BoundedSemaphore` (1 for strict-policy hosts like `export.arxiv.org`, 2 for Crossref, 4 for DataCite/OpenAlex/OpenReview/Europe PMC/Open Library/GitHub/web) and `(host, credential)`-scoped rate-limit cooldowns.
- `Runtime.credential_for(host)` isolates credentials per host and falls back to `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, and `GITHUB_TOKEN` when runtime strings are empty.
- `http_get`, `fetch_text`, and `fetch_bytes` build per-call openers (`urllib.request.build_opener`, never global `install_opener`), handle HTTP `301`/`302`/`303`/`307`/`308` redirects through `http`/`https` + SSRF checks on every hop, strip auth headers cross-host, and enforce bounded chunked `max_bytes` reads.

---

## 5. Project Contract (`citesieve.project`)

Internal layout:
- `project/latex.py`: `collect_latex_project` (with automatic `.bbl` fallback when no `.bib` exists), `active_tex`, `extract_cited_keys`, `list_tex_candidates`
- `project/bbl.py`: `parse_bbl`, `inspect_bbl` (`biblatex`, `natbib`, `plain`/`unsrt`/`abbrv`/`IEEEtran`/`ACM` native `.bbl` parser)
- `project/arxiv_source.py`: `parse_arxiv_spec`, `fetch_arxiv_paper` (safe streaming tar/gzip extraction with tar-bomb & symlink/traversal rejection; priority `.bib` → `.bbl` → single `.tex` → PDF fallback)
- `project/remote_sources.py`: `parse_openreview_spec`, `fetch_openreview_paper`, `is_pdf_url`, `fetch_pdf_url_paper`
- `project/grobid.py`: `extract_references_grobid` (XXE-safe TEI-XML parser blocking `169.254.0.0/16` metadata; seamless static PDF fallback on error)
- `project/claims.py`: `extract_citation_contexts`, `extract_citation_contexts_from_tex` (recursive `.tex` traversal capturing `file`, `line`, `section`, `sentence`, ±1 sentence `context`, `co_cited_keys`)
- `project/intake.py`: `extract_project_zip`, `preview_input`, `llm_extract_references`, `MAX_PROJECT_BYTES` (50 MB), `MAX_REQUEST_BYTES` (50 MiB). Only `/api/preview` allows extra space for base64 encoding and bounded JSON metadata. The decoded file limit remains 50 MiB.
- `project/bib_patch.py`: `build_bib_patch`, `apply_bib_patch` (span-anchored format-preserving edits + `unified_diff`)

### `preview_input(payload)` Contract

Accepts `.zip`, `.bib`, `.bbl`, `.tex`, `.pdf`, `.txt` (via `content` / `content_base64`), OR remote specs `arxiv_id`, `openreview_id`, `pdf_url`, plus optional `main_tex`, `grobid_url`, `provider`, and `allow_private_provider`.

Returns:
```json
{
  "filename": "string",
  "format": "bib | bbl | zip | pdf | txt | tex",
  "source_kind": "arxiv_bib | arxiv_bbl | arxiv_pdf | openreview_pdf | remote_pdf | grobid | bbl | bib | ...",
  "arxiv_id": "string | null",
  "entries": [ /* BibTeX-compatible entry dicts */ ],
  "diagnostics": [ /* DiagnosticDict */ ],
  "tex_files": [ /* candidate root .tex paths */ ],
  "selected_main": "string",
  "extraction_review_required": false,
  "raw_bib": "string | null",
  "citation_contexts": { "cite_key": [ /* context dicts */ ] }
}
```

---

## 6. Workflow Contract (`citesieve.workflow`)

Internal layout:
- `workflow/pipeline.py`: `verify_reference`, `verify_entries` (single-call `fetch_arxiv_batch` pre-fetch, non-paper URL fast path, Open Library book routing, Tier 1 concurrent + Tier 2 fallback incl. Europe PMC)
- `workflow/followup.py`: `review_reference`, `needs_follow_up` (parallelized follow-up skipping already-matched benign warnings & non-paper academic waterfalls)
- `workflow/revisions.py`: `build_revision_changes`, `version_patch`, `revision_draft` (retains/backfills canonical `ENTRYTYPE` and `journal`/`booktitle`)
- `workflow/claims.py`: `check_claims` (independent optional Phase 2; deterministic lexical/numeric overlap + optional SSRF-guarded HTTP LLM mode with mandatory verbatim/≥88% fuzzy `abstract_quote` grounding check; NEVER mutates bibliography `status` or `hallucination_risk`)
- `workflow/batch.py`: `run_batch_audit`, `batch_summary_markdown`, `batch_summary_csv`, `batch_summary_html`
- `workflow/jobs.py`: `AuditJobs` (`start`, `get`, `list_recent`, `cancel`, `continue_followup`, `revise`, `acknowledge`, `enrich`, `check_claims`, `compare_jobs`, `export`, `close`), `make_report`
- `workflow/report.py` & `workflow/html_report.py`: `report_markdown`, `report_html`, `report_json`
- `workflow/server.py`: `WorkbenchServer`, `create_server`
- `workflow/cli.py`: Unified Rich CLI (`check`, `batch`, `enrich`, `serve`, `mcp`, `doctor`, `index update`)
- `workflow/mcp_server.py`: Optional stdio MCP server (`audit_latex_project`, `verify_bib`, `check_citation`, `export_bib_patch`)

### Canonical Report JSON Schema (`report`, `schema_version: 2`)

```json
{
  "schema_version": 2,
  "lang": "zh",
  "run": {
    "checked_at": "2026-12-09T18:00:00+00:00",
    "tool_version": "0.3.0b1",
    "selected_input": "references.bib",
    "source_kind": "arxiv_bbl",
    "input_files": ["references.bib"],
    "scope": "bibliography_metadata",
    "claim_support_checked": false,
    "completed": true,
    "cache_hits": 0,
    "execution_status": "completed"
  },
  "coverage": {
    "input_complete": true,
    "bibliography_entries": 10,
    "checked_entries": 10,
    "unverified_entries": 0,
    "extraction_review_required": false,
    "unused_entries": 0,
    "used_keys": null
  },
  "summary": {
    "counts": {"OK": 8, "WARNING": 1, "ERROR": 1, "NOT_FOUND": 0, "UNVERIFIED": 0},
    "risk_counts": {"high": 1, "medium": 0, "low": 1, "unknown": 0, "none": 8},
    "needs_review": true
  },
  "diagnostics": [],
  "source_failures": [],
  "duplicates": [ /* find_duplicate_entries(...) groups */ ],
  "claim_checks": null,
  "references": [ /* VerificationResult.to_dict() entries */ ]
}
```

---

## 7. Web Workbench REST API Contract (`citesieve.web` ↔ `workflow.server`)

### Security & Transport Rules

- Localhost binding only by default (`127.0.0.1`).
- `local_request()` validates `Host ∈ {"127.0.0.1", "localhost", "::1"}` and `Origin` (if present) equals `http://<Host>`, executed inside `try/except` with `BrokenPipeError` suppressed cleanly.
- All mutating endpoints (`POST`) and job-scoped / health `GET` endpoints require header `X-CiteSieve-Token: <token>` from `GET /api/bootstrap`.
- Strict CSP (`default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'`), `Cache-Control: no-store`, and `X-Content-Type-Options: nosniff`.
- Static assets are allowlisted under `src/citesieve/web/`. The demo, batch runner, PDF viewer, PDF.js renderer and worker are all served locally.

### Workbench endpoints

| Method & Path | Status | Request / Query | Response JSON / Payload |
| --- | --- | --- | --- |
| `GET /api/bootstrap` | `200` | — | `{"token", "version", "lang", "supported_langs", "capabilities": {"pdf", "mcp", "assist"}, "recent_jobs": [...]}` |
| `POST /api/preview` | `200` | `{"filename"?, "content"?, "content_base64"?, "main_tex"?, "format"?, "arxiv_id"?, "openreview_id"?, "pdf_url"?, "grobid_url"?, "provider"?}` | `preview_input(...)` dict (incl. `source_kind`, `citation_contexts`, `tex_files`) |
| `POST /api/jobs` | `202` | `{"filename", "entries", "diagnostics"?, "raw_bib"?, "citation_contexts"?, "source_kind"?, "settings"?}` | `{"id", "status": "queued"\|"running", "job": <JobSnapshot>}` |
| `GET /api/jobs` | `200` | — | `{"jobs": [...]}` with filename, timestamps, status, progress and risk counts, newest first |
| `POST /api/jobs/<id>/delete` | `200` / `409` | `{}` | `{"id", "deleted": true}` or `JOB_ACTIVE` |
| `GET /api/jobs/<id>` | `200` | — | `<JobSnapshot>`: `{"id", "status", "filename", "parent_job_id", "created_at", "updated_at", "progress", "report", "review_plan", "acknowledgements", "error"}` |
| `POST /api/jobs/<id>/cancel` | `200` | `{}` | `{"id", "cancelled": true, "status"}` |
| `POST /api/jobs/<id>/continue` | `202` | `{"keys"?: list[str]}` | `{"id", "status": "running", "target_keys": list[str]}` |
| `POST /api/jobs/<id>/revise` | `200` / `202` | `{"mode": "preview"\|"apply", "selections": [...], "rerun"?: bool}` | `{"id", "mode", "changes", "bib_patch": {"hunks", "patched_bib", "unified_diff", "skipped"}, "child_job_id"}` |
| `POST /api/jobs/<id>/ack` | `200` | `{"key", "acknowledged": bool, "note"?: str}` | `{"id", "key", "acknowledged", "note", "acknowledgements"}` |
| `POST /api/jobs/<id>/enrich` | `200` | `{"venue_style"?: "preserve"\|"short"\|"full", "keys"?: list[str], "lang"?: str}` | `{"id", "venue_style", "changes", "bib_patch": {"hunks", "patched_bib", "unified_diff", "skipped"}}` |
| `POST /api/jobs/<id>/claims` | `200` | `{"keys"?: list[str], "contexts"?: dict, "provider"?: dict, "lang"?: str}` | `check_claims(...)` dict (merged into persisted job claim checks) |
| `GET /api/jobs/<id>/compare/<other_id>` | `200` | — | Convergence delta (`changes` by key with nullable `before` and `after`, `before_risk_counts`, `after_risk_counts`, `delta_risk_counts`, `resolved_keys`, `remaining_risk_keys`, `new_risk_keys`, `summary`) |
| `GET /api/jobs/<id>/export/<fmt>` | `200` | `<fmt>` ∈ `md\|html\|json\|csv\|bib\|patch`; `?lang=zh\|en` | Attachment bytes with appropriate `Content-Type` and `Content-Disposition` |
| `GET` / `POST /api/sources/health` | `200` | Query or JSON `{"timeout"?, "grobid_url"?, "settings"?}` | `check_sources_health(...)` dict (incl. `europe_pmc`, `openlibrary`, optional `grobid`) |
| `POST /api/assist/investigate` | `200` | `{"job_id"?, "key"?, "entry"?, "result"?, "lang"?, "provider"?}` | `{"key", "mode": "deterministic"\|"llm", "summary", "evidence_links", "next_steps", "suggested_queries"}` |

The batch queue runs in the current tab and uses the single-paper endpoints in order. A file requiring extraction review is set aside for the user. The tab holds local PDF file handles for comparison. Snapshots keep reference excerpts and page numbers, without the complete PDF. The renderer highlights text only when the normalized reference matches uniquely on the recorded page.

### Error Response Convention

Export, enrichment and revision require a completed job. Other execution states return HTTP 409 with code `JOB_NOT_COMPLETED`.

All 4xx/5xx API responses return JSON `{"error": str, "code"?: str}` with clean UTF-8 encoding and never drop the socket silently.
