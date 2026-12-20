# Contributing to CiteSieve

Thank you for your interest in contributing to **CiteSieve**! Whether you are fixing a citation-parsing edge case, adding a new academic source adapter, expanding our adversarial benchmark, or polishing the Web Workbench, this guide will get you up and running quickly.

---

## 1. Local Development Setup

CiteSieve requires **Python 3.10+** (and **Node.js 20+** if running the frontend unit test suite).

```bash
git clone https://github.com/xujay11111/citesieve.git
cd citesieve

python -m venv .venv
source .venv/bin/activate

# Install CiteSieve with PDF/Web and developer tools (pytest, ruff)
pip install -e ".[web,dev]"
```

Verify your environment immediately:

```bash
# 1. Python unit & integration tests (100% offline, ~10s)
pytest -v

# 2. Linter & style checks
ruff check src tests scripts

# 3. Frontend unit & structural tests (zero npm dependencies, ~120ms)
node --test tests/web/workbench.test.cjs

# 4. Offline 100-case adversarial hallucination benchmark (~1s)
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --strict
```

> **Note**: All automated tests in `tests/` MUST run 100% offline (mock external HTTP openers/adapters cleanly rather than hitting live internet APIs).

---

## 2. Architectural Layering Rules

Before making changes, read [docs/architecture.md](docs/architecture.md). CiteSieve enforces strict acyclic layering:

```text
Layer 0 (stdlib)    citesieve.models, citesieve.i18n
Layer 1 (pure)      citesieve.core     — MUST NOT import sources, project, or workflow
Layer 2 (I/O)       citesieve.sources  — MUST NOT import core, project, or workflow
                    citesieve.project  — May import models, i18n, core, sources
Layer 3 (workflow)  citesieve.workflow — Orchestration, reports, CLI, HTTP & MCP servers
Layer 4 (browser)   citesieve.web      — Zero-CDN vanilla HTML/CSS/JS consuming /api/*
```

Key global invariants:
- **Pure Python runtime**: No Node.js subprocesses or mandatory LLM dependencies in the core verification pipeline.
- **Thread-safe `Runtime` propagation**: Any worker thread touching `sources` MUST execute via `citesieve.sources.run_in_context` / `submit_in_context`.
- **Bilingual by default**: Keep machine issue/diagnostic codes stable ASCII (`TITLE_MISMATCH`, `RETRACTED`), and localize human-facing messages for both `zh` and `en`.
- **Clean numeric formatting**: Format all user-facing similarity percentages to 1 decimal place (`{score:.1f}%`).
- **UTF-8 everywhere**: Explicitly pass `encoding="utf-8"` on all text file reads and writes.

---

## 3. Adding a New Source Adapter (`src/citesieve/sources/`)

To integrate a new scholarly registry or metadata provider:

1. **Respect Layer 2 Isolation**: Keep your new module inside `src/citesieve/sources/` and import ONLY stdlib, optional dependencies, `citesieve.models`, `citesieve.i18n`, and other `citesieve.sources.*` helpers (never import `citesieve.core`).
2. **Use Safe HTTP & Per-Host Controls**:
   - Perform all HTTP calls through `citesieve.sources.http.http_get`, `fetch_text`, or `fetch_bytes`. Never call `urllib.request.install_opener(...)` globally or bypass SSRF/redirect/size checks.
   - Register host concurrency and credential isolation in `citesieve.sources.runtime` (`SourceCoordinator` and `Runtime.credential_for(host)`), ensuring disk cache keys strip API secrets.
3. **Return Canonical `SourceRecord` Dicts**:
   - Return `SourceRecord(...).to_dict()` with clean author lists (safely handling `null` or collective authors), retraction flags (`retracted`, `retraction_notice`) when exposed by the upstream API, and `extra={"abstract": ...}` when abstracts are available.
4. **Wire Health & Exports**:
   - Add a lightweight reachability probe in `src/citesieve/sources/health.py`.
   - Re-export public functions in `src/citesieve/sources/__init__.py`.
   - Wire into `src/citesieve/workflow/pipeline.py` (Tier 1 or Tier 2) with graceful error handling.
5. **Write Offline Tests**:
   - Add mocked offline tests in `tests/sources/` covering normal hits, missing/null fields, rate-limit `429` handling, and retraction/abstract extraction.

---

## 4. Adding Adversarial or Real-Paper Benchmark Cases

Our benchmark suite lives in `benchmarks/` and is documented in [docs/benchmark-report.md](docs/benchmark-report.md).

- **Adversarial cases (`benchmarks/adversarial_hallucinations.jsonl`)**: Each JSONL line specifies a realistic BibTeX entry, mocked per-source response snapshot, `category`, and expected risk tier (`high` or `medium`). Run:
  ```bash
  PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --strict
  ```
- **Real-paper edge cases**: Never cherry-pick `OK`-only references. When adding real-paper regression fixtures or snapshots, preserve `source_trace` outcomes faithfully so upstream errors replay as `UNVERIFIED` rather than fake `no_match`.
- **Head-to-head check**: Verify your change maintains or improves results on:
  ```bash
  PYTHONPATH=src python scripts/compare_upstream.py
  ```

---

## 5. Web Workbench Guidelines (`src/citesieve/web/`)

- **Zero external CDNs**: No remote CSS, JS, or web fonts.
- **Strict CSP compliance**: Never add inline `style="..."` or inline event handler attributes (`onclick="..."`) in `index.html`; keep `style-src 'self'; script-src 'self'` completely error-free.
- **Mobile & accessibility**: Verify zero horizontal overflow at `390x844` and preserve keyboard navigation, ARIA labels, and `X-CiteSieve-Token` header attachment on all mutating and job-scoped API calls.
- **Testable logic**: Export pure JS helpers via the CommonJS guard at the bottom of `app.js` and cover them in `tests/web/workbench.test.cjs`.

---

## 6. Pull Request Checklist

Before opening a pull request:
- [ ] All tests pass: `pytest -v` and `node --test tests/web/workbench.test.cjs`
- [ ] Linter passes with zero warnings: `ruff check src tests scripts`
- [ ] Offline benchmark gate passes: `PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --strict`
- [ ] Regression tests added for every bug fix, parser edge case, or new feature
- [ ] Documentation updated (`README.md`, `README_zh.md`, `docs/architecture.md`, or `CHANGELOG.md`) if user-facing behavior or contracts changed
- [ ] No real API keys, private manuscript PDFs, or cache artifacts committed
