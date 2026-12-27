# Changelog

All notable changes to CiteSieve are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-12-27

### Added
- **Domain Registries & Local Retraction Watch Index**:
  - Added **INSPIRE-HEP** (physics/astrophysics) and **zbMATH Open** (mathematics) Tier-2 domain-routed adapters (`sources/domain.py`).
  - Added optional local **Retraction Watch** SQLite index (`sources/retractions.py`) with O(1) DOI/PMID/title lookups, distinguishing retractions from expressions of concern, manageable via `citesieve index status` and `citesieve index update --retraction-watch|--all`.
- **SQLite WAL Cache, Connection Pooling & Multi-DOI Batching**:
  - Upgraded disk caching to a thread-safe SQLite WAL store (50,000-row LRU, zlib-compressed payloads, explicit short-TTL negative 404 caching, and `Runtime.offline` mode).
  - Added per-`Runtime` persistent HTTP/HTTPS keep-alive connection pooling (`HTTPConnectionPool`) and `fetch_openalex_doi_batch()` pre-fetching in `pipeline.py`, alongside `fetch_pmid` Phase-1 routing and Crossref `select=` payload trimming.
- **Resumable Web Workbench Jobs & Enhanced Claim Checking**:
  - Added true partial-job resumption (`POST /api/jobs/<id>/resume`) verifying unchecked entries and unlocking exports on completion, `ETag` / `?since_version=` polling, determinate Phase-2 follow-up progress, and `base_fingerprint` optimistic locking.
  - Parallelized LLM claim checks with 429/5xx backoff, reasoning-model `temperature` compatibility (`o1`/`o3`/`o4`/`gpt-5`), manual citing-sentence input fallback in the Web UI, and expanded abstract aggregation (Semantic Scholar, OpenReview, DataCite, arXiv HTML).
- **Expanded MCP Server (`mcp` 1.x & 2.x) & Container Packaging**:
  - Added `enrich_bib`, `check_claims`, and `check_sources_health` MCP tools, `compact`/`include_ok`/`bib_files`/`path=` options, typed `BibFieldChange` schema (`typing_extensions.TypedDict` for Pydantic v2 on Python <3.12), and dual compatibility with `mcp 2.x` (`MCPServer`) and `mcp 1.x` (`FastMCP`).
  - Added `Dockerfile`, `docker-compose.yml` (with optional GROBID profile), `.github/dependabot.yml`, `mypy` strict CI checks on Layer-0 modules, Python 3.13 CI coverage, and `benchmarks/adversarial_v2.jsonl` (30 new cases covering CJK, `@book`/`@proceedings`, editor swaps, 1-of-4 coauthor swaps, hyphenated prefixes, and noisy HTML titles; 100% recall).

### Changed & Refactored
- **Layer-0 Normalization & Typed Contracts**: Consolidated duplicated `core/` and `sources/_text.py` normalization functions into pure-stdlib Layer-0 `citesieve.text`; added `TypedDict` contracts in `models.py` and locale-independent `reason_codes` in `assess_risk()`.
- **Workflow & Frontend Modularization**: Extracted shared `workflow/runner.py` across CLI/Batch/MCP/Jobs; decomposed `_verify_reference_impl` (880 → 66 lines, CC 266 → 13) and `followup.py`; split `web/app.js` into zero-build `web/i18n.js` (453/453 zh/en key parity) and `web/helpers.js` with incremental `data-key` DOM card reconciliation, full `data-i18n-aria`/`placeholder` coverage, and `prefers-reduced-motion` support.

### Fixed
- **Accuracy & Calibration**: Closed risk-triage false-negative bypasses (short-title 100% fabricated authors, `EDITOR_MISMATCH`, 1-of-4 coauthor swaps, hyphenated-prefix contrasts like `Self-Supervised`↔`Supervised`, explicit-404 `@book`/GitHub URLs, guarded extreme year diffs) paired with false-positive reductions (HTML/JATS stripping, book-vs-review guard, acronym-digit dedup, East Asian hyphenated given names, ordered initial subsequences, Workshop/Findings & journal-series guards, and generalized 6-source corroboration cutting public review burden).
- **Security & Parsing**: Hardened SSRF protection with IP-pinned HTTP(S) handlers, fail-closed DNS, per-hop `_GrobidRedirectHandler` blocking cloud metadata, secret scrubbing on traces, per-route server body limits, and archive member/extension bounds. Fixed `bib_patch.py` (`%` comments, `\"` escaping, `@string` preservation, CRLF), GROBID (`teiCoordinates=biblStruct`, titleless journals), Vancouver/CJK PDF parsing, LaTeX/BBL edge cases, Crossref `updated-by` vs `update-to` retraction direction, OpenReview `Withdrawn`/`Rejected` status, HTML report appendix filtering, `_cmd_enrich` Pass-2 parity, and `action.yml` `citesieve-version` precedence.

## [0.3.0b1] - 2026-12-20

### Added
- The local workbench supports batch intake, saved review progress, priority queues, PDF page navigation and a read-only example.
- Reviewers can inspect competing publication records, journal volume and page candidates, and explicitly submitted software and dataset links. Submitted links remain unverified.
- Offline evaluation separates untested criteria from passing checks and records review workload and source interruptions.

### Fixed
- Improved reference splitting for unnumbered PDFs, Chicago author–date citations, wrapped page ranges, and bibliographies with missing headings.
- Separated authors, titles, dates and identifiers in additional LaTeX formats. Preserved original note-only BibTeX declarations.
- Fixed rate-limit handling during redirects and concurrent lookups. Excluded fuzzy figure matches from paper selection.

### Validation
- Both fixed replay suites passed. Two independent samples exceeded the provisional 2% high-risk threshold before targeted extraction fixes. Human time savings and physical phone behavior remain unmeasured. See [validation details](docs/stage4-validation.md).

## [0.2.0] - 2026-12-09

### Added
- **Direct Remote Paper Intake & Native `.bbl` Parser**:
  - Native multi-dialect `.bbl` parser (`biblatex`, `natbib`, `plain`/`unsrt`/`abbrv`/`IEEEtran`/`ACM`) with automatic `.bbl` fallback in LaTeX projects lacking `.bib` files.
  - Direct `arxiv:<id>` / arXiv URL auto-fetching (`e-print` `.bib` → `.bbl` → `.tex` → PDF fallback) with streaming tar-bomb/tar-slip protection.
  - Direct `openreview:<id>` / OpenReview URL and public PDF URL intake, plus optional self-hosted **GROBID** TEI-XML PDF reference parser (`--grobid-url` / `CITESIEVE_GROBID_URL`) with seamless fallback to static PDF extraction.
- **Expanded Scholarly Sources & Abstract Aggregator**:
  - **Europe PMC / PubMed** adapter (`search_europe_pmc`, `fetch_pmid`) with biomedical retraction detection and abstracts.
  - **Open Library** books adapter (`search_openlibrary_books`) supporting ISBN and title/author book queries.
  - Authoritative abstract preservation and aggregation across arXiv, OpenAlex (`abstract_inverted_index`), Crossref (JATS-stripped), and Europe PMC (`fetch_abstract_for_result`).
- **CJK / Chinese Bibliography Support**:
  - Added Chinese/CJK author list delimiters (`、`, `，`, `；`), CJK compound surname handling (`欧阳`, `司马`, `上官`, `诸葛`, etc.), and whitespace-free Hanzi title normalization.
- **Duplicate Citation Detection & One-Click `.bib` Auto-Enrichment**:
  - Automatic duplicate entry grouping by DOI, versionless arXiv ID, or high-similarity title + year/first-author (`find_duplicate_entries`), surfaced across Markdown/HTML reports and the Web Workbench.
  - Safe additive `.bib` auto-enrichment (`citesieve enrich`, `POST /api/jobs/<id>/enrich`) backfilling missing DOI/arXiv/pages/volume/publisher and normalizing venue names (`preserve` / `short` / `full`) while preserving original comments and formatting.
- **Optional Grounded Claim-Consistency Check (`--check-claims`)**:
  - Extracts in-text `.tex` citation contexts (`extract_citation_contexts`) and compares claims against public abstracts via deterministic lexical/numeric overlap or optional quote-grounded HTTP LLM verification (downgrading ungrounded quotes to `UNVERIFIED` / `GROUNDING_FAILED`), without altering bibliography risk ratings.
- **Batch Auditing, Revision Convergence & Ecosystem**:
  - `citesieve batch` multi-paper leaderboard (sorted by retracted/high/medium counts; HTML/MD/CSV/JSON).
  - Revision convergence delta API (`GET /api/jobs/<parent>/compare/<child>`) and Workbench convergence summary.
  - Pre-commit hook configuration (`.pre-commit-hooks.yaml` — `citesieve-changed`).
  - Transparent 100-case adversarial benchmark (`benchmarks/adversarial_hallucinations.jsonl`), multi-discipline live collection runner (`scripts/benchmark_runner.py`), upstream head-to-head script (`scripts/compare_upstream.py`), and [docs/benchmark-report.md](docs/benchmark-report.md).
- **Web Workbench Wave 3 Upgrades**:
  - Unified Step 1 quick-import bar (arXiv / OpenReview / PDF URL) + `.bbl` upload + Step 2 `source_kind` badges.
  - Step 3 collapsible duplicate-citations pill, one-click **Enrich .bib** diff/download drawer, on-demand **Check Claim** side-by-side Claim vs. Abstract card, `v1 → v2` convergence summary, and Settings GROBID URL + Europe PMC / Open Library health checks.

### Improved & Fixed
- **5.4× Live Performance Speedup**: Single-request arXiv `id_list` batch pre-fetching (`fetch_arxiv_batch`), per-host `BoundedSemaphore` concurrency, parallelized CLI follow-up, non-paper URL fast path (skipping academic waterfalls), and immediate 429 fast-pause for unauthenticated key-gated hosts (`arXiv:2612.13684v1` 77-ref cold start reduced from `10m01s` to `1m52s`).
- **Hallucination Recall (90.0% → 100.0%) & Real-Paper Precision (`FPR@high = 0.49%`)**:
  - Scientific antonym & negation-prefix title mismatch detection (`un-`/`in-`/`non-`, `zero-shot`↔`few-shot`, `linear`↔`quadratic`).
  - Calibrated middle-coauthor swap escalation (`wrong / declared >= 0.30`).
  - Primary Registry Quorum Guard requiring Crossref or OpenAlex `no_match` before `UNVERIFIED` escalates to `high`.
  - Unicode NFKC ligature normalization (`ﬁ`, `ﬂ`, `ﬃ`, `ﬄ`), HTTP `308` redirect handling, OpenReview health probe alignment, `github_citation` and PDF glued-venue suffix precision, and localized retraction rows in the Web Workbench 4-column Field Diff table.

## [0.1.0] - 2026-12-09

Initial standalone open-source release of **CiteSieve**, re-architected from `bibtex-verifier` (`Altman-conquer/bibtex-verifier` commits `5b4961e` and `32df9cf`) into a zero-config, pure-Python, bilingual academic citation auditing suite.

### Architecture & Engine
- **Pure-Python Layered Architecture**: Strict acyclic layering across `models`, `i18n`, `core`, `sources`, `project`, `workflow`, and `web`. Removed the heavy Node.js / Pi RPC subprocess runtime so verification runs locally in pure Python with zero external runtime setup.
- **Tiered Concurrent Multi-Source Pipeline**: Replaced serial 8-source waterfalls with concurrent Tier 1 (`Crossref`, `OpenAlex`, `arXiv`, `OpenReview v2+v1`) + Tier 2 fallback (`DataCite`, local `ACL Anthology` SQLite FTS5, `DBLP`, `Semantic Scholar`) via `contextvars`-propagated `run_in_context`.
- **Canonical Venue Abbreviation Matching**: Added comprehensive CS/ML/NLP/CV/Robotics/Systems venue mapping (`NeurIPS`/`NIPS`, `ICLR`, `ICML`, `CVPR`, `ACL`, `EMNLP`, `AAAI`, etc.) for accurate early-stopping and fewer false `VENUE_DIFFERENCE` warnings.
- **Surgical Span-Based `.bib` Patcher**: Added `build_bib_patch` / `apply_bib_patch` to edit `.bib` files in place while preserving original comments, `@string` macros, entry order, indentation, and delimiter styles, plus standard unified `.patch` diffs.
- **Edition Patch Preservation**: `version_patch` now retains and backfills valid `journal` / `booktitle` and canonical `ENTRYTYPE` (`article`, `inproceedings`, `software`, `misc`) instead of blanking edition fields and downgrading to `@misc`.

### Hallucination Risk Triage & Accuracy Fixes
- **Retraction Detection**: Extracts retraction flags from Crossref (`update-to` / `relation`) and OpenAlex (`is_retracted`), surfacing `RETRACTED` entries at `high` hallucination risk.
- **Triage Precision Fixes**:
  - Removed overly broad keyword heuristics that misclassified academic papers without `journal` as non-paper resources; restricted downgrades to explicit `@software`/`@online`/`@webpage`/`@manual` or non-paper domains (`github.com`, `huggingface.co`, `docs.*`, `/blog/`).
  - Detect glued-word PDF extraction artifacts (`>= 22`-char unbroken runs) and classify them cleanly as `unknown` rather than false `high`.
  - Fixed `AUTHOR_MISMATCH` escalation so chimera entries remain `medium` even when `title.state == "needs_review"`.
  - Exempted accessible GitHub repository title fallbacks (`github_repository_title`) from false `medium` escalation.
  - Included `NOT_FOUND` and `UNVERIFIED` entries in `build_review_plan` sorted by risk priority.
- **Comparison & Name Normalization Fixes**:
  - Strip thousands-separator commas inside numbers (`1,000` ↔ `1000`) before punctuation stripping.
  - Added `Jr.`/`Sr.`/`II`/`III` suffix handling, compound surname recovery (`van`, `de la`, `Van Gool`), collective author protection (`{OpenAI}`), and East Asian 2-token order-swap detection (`Wei Li` ↔ `Li Wei` reported as `AUTHOR_ORDER_VARIANT` `needs_review`).
  - Formatted all user-facing similarity percentages cleanly to 1 decimal place (`93.3%`, eliminating raw 16-digit floats).
  - Annotated benign `±1` year preprint-vs-published drift cleanly.
  - Fixed OpenReview coverage to query both API v2 and API v1 (covering pre-2023 classics) and handled Crossref `"author": null` safely.

### Security & Stability Hardening
- **Environment Credential Fallback & Host Isolation**: Fixed `Runtime.credential_for(host)` so empty runtime strings properly fall back to `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, and `GITHUB_TOKEN`, with per-`(host, credential)` cooldown isolation and stripped `api_key` disk cache keys.
- **SSRF & Redirect Hardening**: Per-call `urllib` openers validating `http`/`https` schemes and blocking private/loopback/link-local (`169.254.0.0/16`) addresses on every request and redirect hop, with bounded chunked reads.
- **Streaming ZIP-Bomb Protection & Hardened LaTeX Collector**: 64 KB chunked decompression accounting actual extracted bytes, symlink/path-traversal rejection, explicit citation-command whitelist ignoring `\newcommand`/`\renewcommand`/`\Declare*`, and `encoding="utf-8", errors="replace"` reads.
- **Optional Local ACL Anthology Index**: Replaced silent startup downloads with an explicit `citesieve index update` SQLite FTS5 builder.

### Web Workbench, Reporting & Ecosystem
- **Deep Web Workbench Redesign**:
  - Replaced the 230px fixed sidebar and 10-layer banner wall with a 56px sticky topbar, clickable bidirectional 3-step stepper (`Import → Review → Triage`), auto-collapsing step panels putting the first reference card `< 320px` from top, bilingual `中 / EN` toggle, and source-health pill.
  - Single-axis 5-card hallucination triage bar (`high` / `medium` / `low` / `unknown` / `none`) with default risk-descending sort, multi-field search (title/key/authors/DOI/arXiv/year), benign `±1` year preprint drift toggle, manual review sign-off (`/ack`), 4-column structured Field Diff table, deduplicated release records, interactive `.zip` main-`.tex` selector, editable preview rows (add/delete/merge), live `.bib` patch diff preview, and full mobile vertical-card responsiveness.
  - Zero external CDN dependencies, CJK sans-serif font stack, and `X-CiteSieve-Token` session protection.
- **Bilingual Reports & Flat CSV**: Added self-contained single-file HTML report (zero CDN, print-ready), restructured Markdown report (single H1, executive summary on top, zero Python `repr()`), and formula-injection-safe flat CSV review plan.
- **Unified CLI, GitHub Action, MCP Server & Agent Skill**: Shipped `citesieve` Rich CLI (`check`, `serve`, `mcp`, `doctor`, `index update`, `--changed-only`), reusable `action.yml`, optional stdio MCP server (`citesieve mcp`), and thin standard Agent Skill (`skills/check-citations/SKILL.md`).
