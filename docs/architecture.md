# CiteGuard Architecture & Cross-Module Contracts

This document is the authoritative contract between CiteGuard's five subsystems:
`core`, `sources`, `project`, `workflow`, and `web`. Every parallel implementation
MUST adhere to the module boundaries, function signatures, and JSON schemas below.

---

## 1. Layering & Acyclic Dependency Graph

```text
Layer 0 (stdlib only):
  citeguard.models   — shared constants, dataclasses, TypedDicts
  citeguard.i18n     — zh/en catalog and t(key, lang="zh", **kwargs)

Layer 1 (stdlib + bibtexparser + rapidfuzz):
  citeguard.core     — BibTeX loader, author/title/venue normalizers, field comparison,
                       hallucination risk triage, review plan & CSV/MD generation
                       (MUST NOT import sources, project, or workflow)

Layer 2 (Layer 0 + pure helpers from core):
  citeguard.sources  — Runtime, SourceCoordinator, safe HTTP/SSRF guard, registry/CS/
                       software/web/PDF metadata adapters, source health checks
  citeguard.project  — LaTeX project collector, safe streaming ZIP extractor,
                       multi-format preview intake, span-based .bib patcher

Layer 3 (orchestration):
  citeguard.workflow — tiered concurrent verify_reference, follow-up review_reference,
                       AuditJobs, Markdown/HTML reporters, CLI, HTTP server, MCP server

Layer 4 (browser UI):
  citeguard.web      — zero-dependency vanilla HTML/CSS/JS workbench consuming /api/*
```

### Global Invariants

1. **No Pi RPC / No Node Subprocess**: Verification, follow-up, and workbench jobs run purely in Python.
2. **Thread-Safe Context Propagation**: Any `ThreadPoolExecutor` worker touching `sources` MUST execute via `citeguard.sources.run_in_context(...)` (`contextvars.copy_context()`).
3. **Bilingual by Default**: Machine issue/diagnostic codes stay stable ASCII (`TITLE_MISMATCH`, `RETRACTED`, etc.); rendered labels/messages accept `lang: str = "zh"` (`"zh"` or `"en"`) via `citeguard.i18n.t(...)`.
4. **Clean Numeric Formatting**: Similarity percentages in user-facing messages and reports MUST be formatted to at most 1 decimal place (`{score:.1f}%`), never raw Python floats.
5. **UTF-8 Everywhere**: All text file reads/writes explicitly pass `encoding="utf-8"` (with `errors="replace"` for untrusted LaTeX/user text where appropriate).

---

## 2. Shared Models (`citeguard.models`) & Localization (`citeguard.i18n`)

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
- Localization helper: `t(key: str, lang: str = "zh", **kwargs) -> str`, `risk_label(level, lang)`, `status_label(status, lang)`, `category_label(category, lang)`, `normalize_lang(lang)`.

---

## 3. Core Contract (`citeguard.core`)

Recommended internal layout:
- `core/loader.py`: `BibInput`, `load_bib`, `inspect_bib`, `resolve_inheritance`, `mask_bib_comments`
- `core/names.py`: `ParsedAuthor`, `parse_author`, `author_checks`, `normalize_name`, `split_authors`, `same_person`, `unicode_entry`, `expand_latex_commands`
- `core/compare/title.py`: `normalize_title`, `title_word_difference`, `is_pdf_glued_title`
- `core/compare/identifiers.py`: `normalize_doi`, `extract_arxiv_id`, `github_repository`
- `core/compare/venues.py`: `normalize_venue`, `canonical_venue_match`
- `core/compare/entry.py`: `compare_entry`
- `core/risk.py`: `assess_risk`, `annotate_results`, `resource_reasons`
- `core/review_plan.py`: `review_section`, `build_review_plan`, `review_plan_markdown`, `review_plan_csv`
- `core/__init__.py` MUST re-export all public functions listed below.

### Locked Signatures

```python
@dataclass
class BibInput:
    entries: list[dict[str, Any]]
    diagnostics: list[dict[str, Any]]
    raw_text: str = ""

def inspect_bib(
    path: Path | str,
    *,
    resolve_inherited_fields: bool = True,
) -> BibInput: ...

def load_bib(
    path: Path | str,
    *,
    resolve_inherited_fields: bool = True,
) -> list[dict[str, Any]]: ...

def resolve_inheritance(
    entries: list[dict[str, Any]],
    *,
    diagnostics: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]: ...
```
- Each entry dict from `inspect_bib` MUST retain metadata keys: `_source_file`, `_start_offset`, `_end_offset`, `_line_start`, `_line_end`, `_declared_fields`, `_inherited_fields`.

```python
@dataclass(frozen=True)
class ParsedAuthor:
    raw: str
    family: str
    given: list[str]
    suffix: str = ""
    is_collective: bool = False

def parse_author(value: str) -> ParsedAuthor: ...

def author_checks(
    bib_authors: str,
    source_authors: list[str],
    *,
    threshold: int = 72,
    lang: str = "zh",
) -> dict[str, Any]:
    """Return {
        'state': CheckState,
        'issues': list[IssueDetailDict],
        'matched_count': int,
        'expected_count': int,
        'source_count': int,
    }."""
```
- `parse_author` / `author_checks` MUST handle `Jr.` / `Sr.` / `II` / `III` suffixes, compound surname particles (`van`, `von`, `de`, `de la`, `Van Gool`, etc.), brace-protected collective authors (`{OpenAI}`), greedy order-preserving `same_person` matching, and East Asian 2-token order swap (`Wei Li` ↔ `Li Wei`) downgraded to `needs_review` with code `AUTHOR_ORDER_VARIANT` instead of `AUTHOR_MISMATCH`.

```python
def normalize_title(title: str) -> str: ...
```
- `normalize_title` MUST strip thousands-separator commas inside numbers (`(?<=\d),(?=\d{3}\b)`) before punctuation stripping so `"1,000"` matches `"1000"`.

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
```
- Returns a `VerificationResult`-compatible dict containing `key`, `status`, `bib_title`, `bib_authors`, `bib_year`, `bib_doi`, `source`, `match_score`, `api_data`, `checks`, `issues`, `issue_details`, `original_fields`, `retracted`.
- When `api_data` has `retracted=True`, emits an `error` issue with `code="RETRACTED"` and sets `result["retracted"] = True`.
- Uses `canonical_venue_match` so standard venue abbreviations (`NeurIPS`/`NIPS`, `ICLR`, `ICML`, `CVPR`, `ACL`, `EMNLP`, `AAAI`, etc.) match their full conference names cleanly.

```python
def assess_risk(result: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]:
    """Return {'level': RiskLevel, 'label': str, 'reasons': list[str]}."""

def annotate_results(
    results: list[dict[str, Any]],
    *,
    lang: str = "zh",
) -> dict[str, int]:
    """Attach result['hallucination_risk'] to each result; return counts per risk level."""
```
- Mandatory P0 triage rules in `assess_risk`:
  1. `RETRACTED` → `high`.
  2. `ARXIV_NOT_FOUND`, `ARXIV_MISMATCH`, DOI confirmed absent in both Crossref & DataCite, or identifier-routed `TITLE_MISMATCH` → `high`.
  3. `NOT_FOUND` / `UNVERIFIED` with `>= 3` title sources returning `no_match` → `high`, EXCEPT:
     - **Strong non-paper resource signals ONLY** (explicit `@software`/`@online`/`@webpage`/`@manual`, or non-paper URL domain `github.com`, `huggingface.co`, `*.github.io`, `docs.*`, `/blog/`) → `unknown`. Do **NOT** downgrade academic papers without `journal` via broad title keywords (`module`, `framework`, `platform`, etc.).
     - **PDF glued-word extraction artifact** (e.g., unbroken alphabetic/alphanumeric run `>= 22` characters in title with no spaces) → `unknown` with an extraction-artifact reason.
  4. `title.state in {"matched", "needs_review"}` with `AUTHOR_MISMATCH` → `medium` (must NOT be skipped when `title.state == "needs_review"`).
  5. Accessible GitHub repo fallback (`metadata_route == "github_repository_title"`) is exempt from escalating short-repo-name `TITLE_MISMATCH` to `medium`.
  6. Missing `_declared_fields` falls back to `original_fields` instead of emitting false `medium` mismatches.

```python
def build_review_plan(report: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]: ...

def review_plan_csv(plan: dict[str, Any], *, lang: str = "zh") -> str: ...
```
- `build_review_plan` MUST include `NOT_FOUND` and `UNVERIFIED` entries (categorized as `high_risk` / `source_required`) in `plan["items"]`, sorted by `RISK_ORDER[level]` then entry `key`.
- `review_plan_csv` MUST emit flat human-readable columns (key, risk_level, status, category, summary, suggested_fields, evidence_urls) — NO raw JSON strings embedded in CSV cells.

---

## 4. Sources Contract (`citeguard.sources`)

Recommended internal layout:
- `sources/runtime.py`: `Runtime`, `SourceCoordinator`, `use_runtime`, `current_runtime`, `run_in_context`, cache helpers
- `sources/http.py`: `ApiRequestError`, `SourceNotFound`, `private_address_reason`, `http_get`, `fetch_text`
- `sources/registries.py`: `fetch_crossref_doi`, `search_crossref_title`, `fetch_datacite_doi`, `search_datacite_title`, `search_openalex_title`
- `sources/arxiv.py`: `fetch_arxiv_metadata`, `search_arxiv_candidates`, `arxiv_history_metadata`
- `sources/cs.py`: `search_openreview`, `search_acl_anthology`, `update_acl_index`, `search_dblp`, `search_semantic_scholar`
- `sources/software.py`: `repository_records`
- `sources/web.py`: `webpage_metadata`, `fetch_pdf_front_matter`
- `sources/health.py`: `check_sources_health`, `summarize_source_failures`
- `sources/__init__.py` MUST re-export all public classes and functions below.

### Locked Signatures

```python
class SourceCoordinator:
    def slot(self, host: str) -> threading.RLock: ...
    def paused(self, host: str, key: str) -> tuple[float, str] | None: ...
    def pause(self, host: str, key: str, value: tuple[float, str]) -> None: ...

@dataclass
class Runtime:
    openalex_key: str = ""
    semantic_scholar_key: str = ""
    github_token: str = ""
    email: str = ""
    cache_dir: Path | None = None
    cache_ttl: int = 86400
    cache_hits: int = 0
    rate_limit: float = 0.0
    source_pauses: dict[str, tuple[float, str]] = field(default_factory=dict)
    source_coordinator: SourceCoordinator | None = None
    source_failures: dict[str, int] = field(default_factory=dict)

    def credential_for(self, host: str) -> str: ...
    def paused_source(self, host: str) -> tuple[float, str] | None: ...
    def source_succeeded(self, host: str) -> None: ...
    def source_failed(self, host: str, reason: str) -> None: ...
    def pause_source(self, host: str, seconds: float, reason: str) -> None: ...

@contextmanager
def use_runtime(runtime: Runtime) -> Iterator[Runtime]: ...

def current_runtime() -> Runtime | None: ...

def run_in_context(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T: ...
```
- `Runtime.credential_for(host)` MUST isolate credentials per host (`api.openalex.org` → `openalex_key` or `OPENALEX_API_KEY`; `api.semanticscholar.org` → `semantic_scholar_key` or `SEMANTIC_SCHOLAR_API_KEY`; `api.github.com` / `raw.githubusercontent.com` → `github_token` or `GITHUB_TOKEN`; all others → `""`). Empty string on `Runtime` MUST fall back to environment variables rather than shadowing them.
- All mutable state on `Runtime` (`source_pauses`, `source_failures`, `cache_hits`) MUST be guarded by an internal `threading.RLock`.

```python
def private_address_reason(host: str) -> str | None: ...

def http_get(
    url: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 8.0,
    retries: int = 3,
    headers: dict[str, str] | None = None,
    max_bytes: int = 5 * 1024 * 1024,
    cache_url: str | None = None,
    allow_private: bool = False,
) -> Any: ...

def fetch_text(
    url: str,
    *,
    timeout: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    headers: dict[str, str] | None = None,
) -> str: ...
```
- `http_get` and `fetch_text` MUST use a per-call `urllib.request.build_opener(...)` (NEVER global `install_opener`), validate `scheme in {"http", "https"}` and `private_address_reason(host)` on every request AND redirect hop, read responses in bounded chunks up to `max_bytes`, and strip `api_key` query parameters from disk cache keys.

```python
# Registry & CS adapters (all return SourceRecord.to_dict() shape or list thereof)
def fetch_crossref_doi(doi: str) -> dict[str, Any] | None: ...
def search_crossref_title(title: str, *, rows: int = 5) -> list[dict[str, Any]]: ...
def fetch_datacite_doi(doi: str) -> dict[str, Any] | None: ...
def search_datacite_title(title: str, *, rows: int = 5) -> list[dict[str, Any]]: ...
def search_openalex_title(title: str, *, rows: int = 5) -> list[dict[str, Any]]: ...
def fetch_arxiv_metadata(arxiv_id: str) -> dict[str, Any] | None: ...
def search_arxiv_candidates(title: str, *, author: str = "", max_results: int = 5) -> list[dict[str, Any]]: ...
def arxiv_history_metadata(
    arxiv_id: str,
    *,
    initial: dict[str, Any] | None = None,
    max_versions: int = 5,
    accept: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]: ...
def search_openreview(title: str, *, limit: int = 5) -> list[dict[str, Any]]: ...
def search_acl_anthology(title: str, *, limit: int = 5) -> list[dict[str, Any]]: ...
def update_acl_index(index_path: Path | None = None, *, bib_text: str | None = None) -> dict[str, Any]: ...
def search_dblp(title: str, *, limit: int = 5) -> list[dict[str, Any]]: ...
def search_semantic_scholar(title: str, *, limit: int = 5) -> list[dict[str, Any]]: ...
def repository_records(url: str, *, cancelled: Callable[[], bool] | None = None, version: str = "") -> list[dict[str, Any]]: ...
def webpage_metadata(url: str) -> dict[str, Any] | None: ...
def fetch_pdf_front_matter(
    url: str,
    *,
    timeout: float = 20.0,
    max_bytes: int = 10 * 1024 * 1024,
    max_pages: int = 2,
) -> dict[str, Any] | None: ...
def check_sources_health(
    *,
    timeout: float = 5.0,
    runtime: Runtime | None = None,
) -> dict[str, Any]: ...
```
- Crossref extraction MUST safely handle `"author": null` and collective authors (`{"name": "..."}`) without raising `TypeError` or producing empty strings.
- Crossref and OpenAlex extractors MUST populate `retracted: bool` and `retraction_notice: str` (Crossref `update-to` with retraction type or `relation` retraction; OpenAlex `is_retracted`).
- `search_openreview` queries API v2 and falls back/merges API v1 so pre-2023 venues (ICLR/NeurIPS) are covered.
- `search_acl_anthology` queries a local SQLite FTS5 index when present and returns `[]` cleanly without triggering network downloads during normal verification.

---

## 5. Project Contract (`citeguard.project`)

Recommended internal layout:
- `project/latex.py`: `collect_latex_project`, `active_tex`, `extract_cited_keys`
- `project/intake.py`: `extract_project_zip`, `preview_input`, `MAX_PROJECT_BYTES`, `MAX_REQUEST_BYTES`
- `project/bib_patch.py`: `build_bib_patch`, `apply_bib_patch`
- `project/__init__.py` MUST re-export all public functions below.

### Locked Signatures

```python
def collect_latex_project(
    path: Path | str,
    *,
    main: str = "",
    upload_root: Path | None = None,
) -> dict[str, Any]:
    """Return {
        'main_tex': str,
        'tex_files': list[str],
        'bib_files': list[str],
        'cited_keys': list[str],
        'uncited_keys': list[str],
        'missing_keys': list[str],
        'entries': list[dict[str, Any]],
        'diagnostics': list[dict[str, Any]],
        'raw_bib': str,
    }."""

def extract_project_zip(
    data: bytes,
    target_dir: Path,
    *,
    max_bytes: int = 50 * 1024 * 1024,
    max_files: int = 500,
) -> Path: ...

def preview_input(payload: dict[str, Any]) -> dict[str, Any]:
    """Return {
        'filename': str,
        'format': str,  # 'bib' | 'zip' | 'pdf' | 'txt' | 'tex'
        'entries': list[dict[str, Any]],
        'diagnostics': list[dict[str, Any]],
        'tex_files': list[str],
        'selected_main': str,
        'extraction_review_required': bool,
        'raw_bib': str | None,
    }."""

def build_bib_patch(
    raw_bib: str,
    changes: list[dict[str, Any]],
    *,
    filename: str = "references.bib",
) -> dict[str, Any]:
    """Return {
        'hunks': list[dict[str, Any]],  # PatchHunk.to_dict() items
        'patched_bib': str,
        'unified_diff': str,
        'skipped': list[dict[str, Any]],
    }."""

def apply_bib_patch(
    raw_bib: str,
    hunks: list[PatchHunk | dict[str, Any]],
) -> str: ...
```
- `collect_latex_project` MUST use an explicit citation-command whitelist (including `\cite`, `\citep`, `\citet`, `\citealt`, `\citealp`, `\citeauthor`, `\citeyear`, `\autocite`, `\parencite`, `\textcite`, `\footcite`, `\citenum`, `\citetitle`, `\fullcite`, `\nocite`), ignore `\newcommand`/`\renewcommand`/`\Declare*` definitions, support `\input`/`\include`/`\subfile`/`\import`, read with `encoding="utf-8", errors="replace"`, and enforce `upload_root` containment.
- `extract_project_zip` MUST stream decompressed bytes chunk-by-chunk, abort and clean up immediately if actual extracted bytes exceed `max_bytes`, and reject symlinks or path traversal (`..` / absolute paths).
- `build_bib_patch` / `apply_bib_patch` MUST perform span-based in-place edits preserving original comments, citation keys, entry order, indentation, and delimiter style.

---

## 6. Workflow Contract (`citeguard.workflow`)

Recommended internal layout:
- `workflow/pipeline.py`: `verify_reference`, `verify_entries`
- `workflow/followup.py`: `review_reference`, `needs_follow_up`
- `workflow/revisions.py`: `build_revision_changes`, `version_patch`
- `workflow/jobs.py`: `AuditJobs`, `make_report`
- `workflow/report.py`: `report_markdown`, `report_html`, `report_json`
- `workflow/server.py`: `WorkbenchServer`, `create_server`
- `workflow/cli.py`: `main`
- `workflow/mcp_server.py`: optional MCP stdio server (`create_mcp_server`, `run_mcp_server`)
- `workflow/__init__.py` MUST re-export `verify_reference`, `review_reference`, `AuditJobs`, `report_markdown`, `report_html`, `create_server`.

### Locked Signatures

```python
def verify_reference(
    entry: dict[str, Any],
    *,
    title_threshold: int = 82,
    author_threshold: int = 72,
    cancelled: Callable[[], bool] | None = None,
    lang: str = "zh",
) -> dict[str, Any]: ...

def review_reference(
    entry: dict[str, Any],
    initial: dict[str, Any],
    *,
    cancelled: Callable[[], bool] | None = None,
    evidence_prefix: str | None = None,
    lang: str = "zh",
) -> dict[str, Any]: ...

class AuditJobs:
    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        state_dir: Path | None = None,
        source_coordinator: SourceCoordinator | None = None,
        max_workers: int = 4,
    ) -> None: ...
    def start(self, payload: dict[str, Any]) -> str: ...
    def get(self, job_id: str) -> dict[str, Any]: ...
    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]: ...
    def cancel(self, job_id: str) -> dict[str, Any]: ...
    def continue_followup(self, job_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]: ...
    def revise(self, job_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def acknowledge(self, job_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def export(self, job_id: str, fmt: str, *, lang: str = "zh") -> tuple[bytes, str, str]: ...
    def close(self) -> None: ...

def report_markdown(report: dict[str, Any], *, lang: str = "zh") -> str: ...

def report_html(report: dict[str, Any], *, lang: str = "zh") -> str: ...

def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    cache_dir: Path | None = None,
    state_dir: Path | None = None,
    allow_private_provider: bool = False,
) -> ThreadingHTTPServer: ...
```

### Canonical Report JSON Schema (`report`)

```json
{
  "schema_version": 2,
  "lang": "zh",
  "run": {
    "checked_at": "2026-12-09T04:00:00+00:00",
    "tool_version": "0.1.0",
    "selected_input": "references.bib",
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
  "references": [ /* VerificationResult.to_dict() entries */ ]
}
```

### Revision & Edition Patch Preservation Rule

When revising an entry from an evidence edition (`version_patch`), retain and backfill valid `venue` (`journal` / `booktitle`) and `ENTRYTYPE` (`article` / `inproceedings` / `software` / `misc`) from the source record instead of blanking edition fields and downgrading everything to `@misc`.

---

## 7. Web Workbench REST API Contract (`citeguard.web` ↔ `workflow.server`)

### Security & Transport Rules

- Localhost binding only by default (`127.0.0.1`).
- `local_request()` checks `Host` in `{"127.0.0.1", "localhost", "::1"}` and `Origin` (if present) matches `http://<Host>`, executed inside `try/except` with `BrokenPipeError` suppressed cleanly.
- All mutating endpoints (`POST`) and job-scoped `GET` endpoints require header `X-CiteGuard-Token: <token>` from `GET /api/bootstrap`.
- Static assets: `GET /` (`index.html`), `GET /app.js`, `GET /style.css` served from `src/citeguard/web/`.

### Locked Endpoints

| Method & Path | Status | Request / Query | Response JSON / Payload |
| --- | --- | --- | --- |
| `GET /api/bootstrap` | `200` | — | `{"token": str, "version": str, "lang": "zh"\|"en", "supported_langs": ["zh", "en"], "capabilities": {"pdf": bool, "mcp": bool, "assist": bool}, "recent_jobs": [...]}` |
| `POST /api/preview` | `200` | `{"filename": str, "content"?: str, "content_base64"?: str, "main_tex"?: str, "format"?: str}` | `preview_input(...)` dict |
| `POST /api/jobs` | `202` | `{"filename": str, "entries": [...], "diagnostics"?: [...], "raw_bib"?: str, "settings"?: {...}}` | `{"id": str, "status": "queued"\|"running", "job": <JobSnapshot>}` |
| `GET /api/jobs/<id>` | `200` | — | `<JobSnapshot>`: `{"id", "status", "filename", "created_at", "updated_at", "progress": {"checked", "total", "phase"}, "report", "review_plan", "acknowledgements", "error"}` |
| `POST /api/jobs/<id>/cancel` | `200` | `{}` | `{"id": str, "cancelled": true, "status": str}` |
| `POST /api/jobs/<id>/continue` | `202` | `{"keys"?: list[str]}` | `{"id": str, "status": "running", "target_keys": list[str]}` |
| `POST /api/jobs/<id>/revise` | `200` / `202` | `{"mode": "preview"\|"apply", "selections": [...], "rerun"?: bool}` | `{"id": str, "mode": str, "changes": [...], "bib_patch": {"hunks", "patched_bib", "unified_diff", "skipped"}, "child_job_id": str\|null}` |
| `POST /api/jobs/<id>/ack` | `200` | `{"key": str, "acknowledged": bool, "note"?: str}` | `{"id": str, "key": str, "acknowledged": bool, "note": str, "acknowledgements": {...}}` |
| `GET /api/jobs/<id>/export/<fmt>` | `200` | `<fmt>` ∈ `md\|html\|json\|csv\|bib\|patch`; `?lang=zh\|en` | Attachment bytes with appropriate `Content-Type` and `Content-Disposition` |
| `POST /api/sources/health` | `200` | `{"timeout"?: float, "settings"?: {...}}` | `check_sources_health(...)` dict |
| `POST /api/assist/investigate` | `200` | `{"job_id"?: str, "key"?: str, "entry"?: dict, "result"?: dict, "lang"?: str, "provider"?: dict}` | `{"key": str, "mode": "deterministic"\|"llm", "summary": str, "evidence_links": [...], "next_steps": [...], "suggested_queries": [...]}` |

### Error Response Convention

All 4xx/5xx API responses return JSON `{"error": str, "code"?: str}` with clean UTF-8 encoding and never drop the socket silently.
