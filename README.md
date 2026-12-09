# CiteGuard

**Evidence-linked citation verification, hallucination risk triage, and format-preserving BibTeX auditing for academic manuscripts.**

[中文文档 (README_zh.md)](README_zh.md) · [Benchmark Report](docs/benchmark-report.md) · [Architecture](docs/architecture.md) · [Deployment & API Keys](docs/deployment.md) · [Changelog](CHANGELOG.md)

CiteGuard verifies references in LaTeX projects (`.zip` / `.tex`), `.bib`, `.bbl`, PDFs, `arxiv:<id>`, `openreview:<id>`, and remote PDF URLs directly against authoritative scholarly registries — with **zero LLM required**, **zero external CDN dependencies**, and **surgical in-place BibTeX patching & enrichment** that preserves your comments, citation keys, and formatting.

---

## 30-Second Quickstart

Run directly without cloning or manual virtual environments via [`uvx`](https://docs.astral.sh/uv/):

```bash
# Audit an Overleaf export (.zip), .bib, .bbl, or directly by arXiv / OpenReview ID
uvx citeguard check paper.zip
uvx citeguard check arxiv:2612.13684v1
uvx citeguard check openreview:abc123

# Generate a self-contained HTML report, surgical .patch diff, and auto-enriched .bib
uvx citeguard check references.bib --format html -o audit-report.html --patch-out fixes.patch
uvx citeguard enrich references.bib -o references.enriched.bib --venue-style short

# Audit an entire conference batch or lab folder into a sorted leaderboard
uvx citeguard batch paper1.zip arxiv:2612.13684v1 refs.bib --format html -o leaderboard.html

# Launch the zero-config local Web Workbench
uvx --from "citeguard[web]" citeguard serve
```

Or install with `pip`:

```bash
pip install citeguard                 # Core CLI + direct multi-source engine
pip install "citeguard[web]"          # Adds pypdf for PDF extraction + Web Workbench
pip install "citeguard[mcp]"          # Adds stdio MCP server for coding agents
```

---

## Verified Benchmark Highlights

Evaluated transparently with **zero `OK`-prefilter circularity** — full methodology and reproduction commands in [docs/benchmark-report.md](docs/benchmark-report.md):

| Benchmark | Scope | Result |
| --- | --- | --- |
| **100-Case Adversarial Hallucinations** | 6 classes (fabrications, fake sequels, middle coauthor swaps, antonym/polarity flips, fake/hijacked IDs, retractions) | **100.0% Recall** (`100/100`), **100% Retraction Recall**, ~6 ms median offline |
| **10-Paper 5-Discipline Live arXiv** | Uncurated CV, NLP, Robotics, Systems/Security, BioMed/Physics/Math (206 sampled refs) | **0.49% `FPR@high`**, **0.97% `FPR@(high+medium)`** |
| **Live 77-Ref Cold-Start (`arXiv:2612.13684v1`)** | Zero API keys, `--no-cache`, direct `arxiv:` → `main.bbl` | **1m52s** (5.4× faster than `v0.1.0`), **0 high / 0 medium / 0 NOT_FOUND** |

---

## Web Workbench Preview

| Desktop Triage Workbench | Mobile Responsive View |
| :---: | :---: |
| ![CiteGuard Desktop Workbench](docs/assets/workbench-desktop.png) | ![CiteGuard Mobile Workbench](docs/assets/workbench-mobile.png) |

---

## Why CiteGuard?

LLM-assisted writing and rushed pre-submission edits regularly introduce subtle citation defects: fabricated papers, chimera entries combining real authors with nonexistent titles, invalid arXiv/DOI links, silently retracted works, duplicate `.bib` entries, and inconsistent venue names.

| Capability | CiteGuard | Legacy Single-Source Checkers |
| --- | --- | --- |
| **Zero-Config Local Engine** | Pure Python concurrent engine; no Node.js, no mandatory LLM API | Often requires external runtimes or paid API keys |
| **Multi-Source Coverage (11 Sources)** | Crossref, DataCite, OpenAlex, arXiv (batch `id_list` + v1–v5 history), OpenReview (v2 + v1), ACL Anthology (local SQLite FTS5), DBLP, Semantic Scholar, **Europe PMC** (BioMed), **Open Library** (Books), GitHub CFF/Releases | 1–3 registries, missing pre-2023 CS venues, biomedical retractions, books, or software repos |
| **Multi-Format Intake** | Overleaf `.zip`, `.tex`, `.bib`, native **`.bbl`** (`biblatex`/`natbib`/`plain`/`IEEE`/`ACM`), **`arxiv:<id>`**, **`openreview:<id>`**, direct PDF URLs, static PDF + optional **GROBID** TEI-XML | Single `.bib` file only |
| **Hallucination Risk Triage** | 5-tier triage (`high` fabrication/retracted → `medium` chimera → `low` bib slip → `unknown` → `none`), Primary Registry Quorum Guard, CJK/Chinese author & title matching | Flat pass/fail lists burying critical fabrications |
| **Duplicates, Enrich & Claim Checks** | Automatic duplicate-citation detection, one-click `.bib` auto-enrichment (`preserve`/`short`/`full` venues), optional grounded **in-text claim vs. abstract consistency check**, and `v1 → v2` convergence comparison | Read-only text reports |
| **Format-Preserving Patching** | Span-anchored `.bib` edits & unified `.patch` diffs preserving comments, `@string`, order, and braces | Re-serializes entire `.bib` or manual copy-paste |
| **Reports & Privacy** | Self-contained HTML (zero CDN), structured Markdown, flat formula-safe CSV, canonical JSON (v2); runs 100% locally | External CDN/ad scripts or raw JSON dumps |
| **Ecosystem Ready** | Rich CLI, Local Web Workbench, `batch` leaderboard, GitHub Action, **pre-commit hook**, MCP Server, Agent Skill (`SKILL.md`) | CLI only |

---

## Usage

### 1. Unified CLI (`citeguard`)

```bash
# Audit an Overleaf .zip, LaTeX dir, .tex, .bib, .bbl, .pdf, arXiv ID, OpenReview ID, or PDF URL
citeguard check paper.zip --lang en
citeguard check arxiv:2612.13684v1
citeguard check openreview:abc123 --grobid-url http://127.0.0.1:8070

# Export self-contained HTML or Markdown report
citeguard check references.bib --format html -o report.html
citeguard check references.bib --format md -o report.md

# Optional Phase-2 in-text claim vs. public abstract consistency check
citeguard check paper.zip --check-claims

# Safely auto-enrich missing DOI/pages/volume/venue into a format-preserving .bib & .patch
citeguard enrich references.bib -o references.enriched.bib --patch-out enrich.patch --venue-style short

# Batch-audit multiple papers into a sorted leaderboard (HTML / MD / CSV / JSON)
citeguard batch paper1.zip paper2.zip arxiv:2612.13684v1 --format html -o batch.html

# Check only BibTeX entries modified in your current git diff
citeguard check references.bib --changed-only

# Verify source reachability (incl. Europe PMC, Open Library, optional GROBID) and env keys
citeguard doctor

# Explicitly build/update the optional local ACL Anthology SQLite FTS5 index
citeguard index update
```

### 2. Local Web Workbench

```bash
citeguard serve --port 8765
```

Open `http://127.0.0.1:8765` in your browser:
1. **Import (`ZIP · BIB · BBL · PDF · arXiv · OpenReview`)**: Paste an arXiv ID, OpenReview URL, or PDF URL directly into the quick-fetch bar, upload an Overleaf `.zip`/`.bib`/`.bbl`/`.pdf`, or click **Try Sample** out-of-the-box.
2. **Review Extraction**: Inspect the source-type badge (`arXiv Source .bib/.bbl`, `OpenReview PDF`, `GROBID Parsed`), edit/add/delete/merge broken PDF rows with missing-field highlights before auditing.
3. **Hallucination Triage, Enrich & Claims**: Click any of the 5 risk triage cards, inspect the collapsible **duplicate citation groups** pill, run **Enrich .bib** (`preserve`/`short`/`full` venue normalization) or **Check Claim** (side-by-side manuscript sentence vs. public abstract evidence), track `v1 → v2` revision convergence, mark entries **Reviewed**, and export HTML, Markdown, `.bib`, `.patch`, CSV, or JSON.

### 3. Pre-commit Hook

Add to `.pre-commit-config.yaml` to audit modified BibTeX entries automatically before every commit:

```yaml
repos:
  - repo: https://github.com/XUJay111/citeguard
    rev: v0.2.0
    hooks:
      - id: citeguard-changed
```

### 4. GitHub Action (CI Paper Guard)

Add `.github/workflows/citeguard.yml` to audit citations on every PR and post a Markdown triage summary to `$GITHUB_STEP_SUMMARY`:

```yaml
name: Citation Audit
on: [pull_request]

jobs:
  citeguard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: XUJay111/citeguard@v0.1.0
        with:
          path: main.tex
          lang: en
          fail-on: high
          openalex-api-key: ${{ secrets.OPENALEX_API_KEY }}
          semantic-scholar-api-key: ${{ secrets.SEMANTIC_SCHOLAR_API_KEY }}
```

### 5. MCP Server & Coding Agent Skill

CiteGuard ships both a lightweight stdio **MCP server** and a standard **Agent Skill** (`skills/check-citations/SKILL.md`) for Claude Code, Codex, and Antigravity:

```bash
# Start MCP server over stdio
citeguard mcp
```

Exposed MCP tools:
- `audit_latex_project` — audit a `.tex` project directory or `.zip` archive
- `verify_bib` — verify a `.bib` file and return risk-triaged results
- `check_citation` — verify a single citation entry on demand
- `export_bib_patch` — generate a format-preserving `.bib` patch and unified diff

---

## Architecture Overview

CiteGuard enforces strict acyclic layering (see [docs/architecture.md](docs/architecture.md) for full cross-module contracts and JSON schemas):

```text
Layer 0 (stdlib)    citeguard.models, citeguard.i18n
Layer 1 (pure)      citeguard.core     — BibTeX span loader, CJK & western names, title/venue comparison, risk triage, duplicates, enrich planner, review plan
Layer 2 (I/O)       citeguard.sources  — Thread-safe Runtime, SSRF-hardened HTTP, 11 scholarly/biomed/book/software/web & abstract adapters
                    citeguard.project  — Streaming ZIP/tar extractors, LaTeX & .bbl parsers, arXiv/OpenReview/PDF URL fetchers, GROBID client, citation context extractor, surgical .bib patcher
Layer 3 (workflow)  citeguard.workflow — Layered concurrent pipeline, follow-up review, claim consistency check, batch leaderboard, reports, CLI, HTTP & MCP servers
Layer 4 (UI)        citeguard.web      — Zero-CDN vanilla HTML/CSS/JS bilingual workbench
```

> **Scope Disclaimer**: Core verification compares bibliographic metadata against external registries and detects retractions and identifier/metadata mismatches. Optional claim consistency checks compare manuscript sentences strictly against publicly available abstracts and do not constitute full-text verification. Risk levels prioritize manual review and are not determinations of academic misconduct.

---

## Configuration & Deployment

CiteGuard works out of the box with public quotas. For higher throughput on large manuscripts, shared lab servers, or optional self-hosted GROBID PDF parsing, configure environment variables (`OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `GITHUB_TOKEN`, `CITEGUARD_EMAIL`, `CITEGUARD_GROBID_URL`) — see [docs/deployment.md](docs/deployment.md).

---

## License & Attribution

Licensed under the [MIT License](LICENSE).

CiteGuard was originally derived from [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier) (MIT License, Copyright (c) 2025 BibTeX Verifier Contributors, commits `5b4961e` and `32df9cf`). Subsequent architecture refactoring, layered concurrency, hallucination risk triage, format-preserving BibTeX patching, bilingual reporting, local web workbench, and MCP integration were developed independently. See [NOTICE](NOTICE) for details.
