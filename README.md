# CiteGuard

**Evidence-linked citation verification, hallucination risk triage, and format-preserving BibTeX auditing for academic manuscripts.**

[中文文档 (README_zh.md)](README_zh.md) · [Architecture](docs/architecture.md) · [Deployment & API Keys](docs/deployment.md) · [Changelog](CHANGELOG.md)

CiteGuard verifies references in LaTeX projects (`.zip` / `.tex`), `.bib` files, PDFs, and plain-text bibliographies directly against authoritative scholarly registries — with **zero LLM required**, **zero external CDN dependencies**, and **surgical in-place BibTeX patching** that preserves your comments, citation keys, and formatting.

---

## 30-Second Quickstart

Run directly without cloning or manual virtual environments via [`uvx`](https://docs.astral.sh/uv/):

```bash
# Audit an Overleaf export (.zip) or a .bib file
uvx citeguard check paper.zip

# Generate a self-contained HTML report and a surgical .patch diff
uvx citeguard check references.bib --format html -o audit-report.html --patch-out fixes.patch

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

## Web Workbench Preview

| Desktop Triage Workbench | Mobile Responsive View |
| :---: | :---: |
| ![CiteGuard Desktop Workbench](docs/assets/workbench-desktop.png) | ![CiteGuard Mobile Workbench](docs/assets/workbench-mobile.png) |

---

## Why CiteGuard?

LLM-assisted writing and rushed pre-submission edits regularly introduce subtle citation defects: fabricated papers, chimera entries combining real authors with nonexistent titles, invalid arXiv/DOI links, silently retracted works, and BibTeX drift.

| Capability | CiteGuard | Legacy Single-Source Checkers |
| --- | --- | --- |
| **Zero-Config Local Engine** | Pure Python concurrent engine; no Node.js, no mandatory LLM API | Often requires external runtimes or paid API keys |
| **Multi-Source Coverage** | Crossref, DataCite, OpenAlex, arXiv (incl. v1–v5 history), OpenReview (v2 + v1), ACL Anthology (local SQLite FTS5), DBLP, Semantic Scholar, GitHub CFF/Releases | 1–3 registries, missing pre-2023 CS venues or software repos |
| **Hallucination Risk Triage** | 5-tier triage (`high` fabrication/retracted → `medium` chimera → `low` bib slip → `unknown` → `none`), sorted high-risk first | Flat pass/fail lists burying critical fabrications |
| **Retraction Detection** | Flags retracted publications from Crossref & OpenAlex at `high` priority | Usually absent |
| **LaTeX Project Awareness** | Safe streaming `.zip` intake, `\input`/`\include`/`\subfile`/`\import` traversal, cited-only coverage, `crossref`/`xdata` inheritance | Single `.bib` file only |
| **Format-Preserving Patching** | Span-anchored `.bib` edits & unified `.patch` diffs preserving comments, `@string`, order, and braces | Re-serializes entire `.bib` or read-only text reports |
| **Reports & Privacy** | Self-contained HTML (zero CDN), structured Markdown, flat formula-safe CSV, canonical JSON (v2); runs 100% locally | External CDN/ad scripts or raw JSON dumps |
| **Ecosystem Ready** | Rich CLI, Local Web Workbench, GitHub Action, MCP Server, Agent Skill (`SKILL.md`) | CLI only |

---

## Usage

### 1. Unified CLI (`citeguard`)

```bash
# Audit an Overleaf .zip, LaTeX directory, .tex, .bib, .pdf, or .txt
citeguard check paper.zip --lang en

# Export self-contained HTML or Markdown report
citeguard check references.bib --format html -o report.html
citeguard check references.bib --format md -o report.md

# Check only BibTeX entries modified in your current git diff
citeguard check references.bib --changed-only

# Output machine-readable canonical JSON (schema v2) for scripts/CI
citeguard check references.bib --json -o report.json

# Verify source reachability and environment variable configuration
citeguard doctor

# Explicitly build/update the optional local ACL Anthology SQLite FTS5 index
citeguard index update
```

### 2. Local Web Workbench

```bash
citeguard serve --port 8765
```

Open `http://127.0.0.1:8765` in your browser:
1. **Import (`ZIP · BIB · PDF · TXT`)**: Upload an Overleaf `.zip` (with interactive main `.tex` selector when multiple `.tex` files exist), `.bib`, `.pdf`, paste references, or click **Try Sample** out-of-the-box.
2. **Review Extraction**: Edit, add, delete, or merge broken PDF rows with missing-field highlights before auditing.
3. **Hallucination Triage & Patch**: Click any of the 5 risk triage cards, search across title/key/authors/DOI/arXiv/year, collapse benign `±1` year preprint drift, inspect the 4-column structured Field Diff table, mark entries **Reviewed**, preview live `.bib` unified diffs, and export HTML, Markdown, `.bib`, `.patch`, CSV, or JSON.

### 3. GitHub Action (CI Paper Guard)

Add `.github/workflows/citeguard.yml` to your manuscript repository to audit citations on every PR and post a Markdown triage summary to `$GITHUB_STEP_SUMMARY`:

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

### 4. MCP Server & Coding Agent Skill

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
Layer 1 (pure)      citeguard.core     — BibTeX span loader, author/title/venue comparison, risk triage, review plan
Layer 2 (I/O)       citeguard.sources  — Thread-safe Runtime, SSRF-hardened HTTP, 9 scholarly/software/web adapters
                    citeguard.project  — Streaming ZIP extractor, LaTeX citation collector, surgical .bib patcher
Layer 3 (workflow)  citeguard.workflow — Layered concurrent pipeline, follow-up review, reports, CLI, HTTP & MCP servers
Layer 4 (UI)        citeguard.web      — Zero-CDN vanilla HTML/CSS/JS bilingual workbench
```

> **Scope Disclaimer**: CiteGuard verifies bibliographic metadata against external registries and detects retractions and identifier/metadata mismatches. It does **not** verify whether an in-text scientific claim is supported by the cited paper. Risk levels prioritize manual review and are not determinations of academic misconduct.

---

## Configuration & Deployment

CiteGuard works out of the box with public quotas. For higher throughput on large manuscripts or shared lab servers, configure optional environment variables (`OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `GITHUB_TOKEN`, `CITEGUARD_EMAIL`) — see [docs/deployment.md](docs/deployment.md).

---

## License & Attribution

Licensed under the [MIT License](LICENSE).

CiteGuard was originally derived from [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier) (MIT License, Copyright (c) 2025 BibTeX Verifier Contributors, commits `5b4961e` and `32df9cf`). Subsequent architecture refactoring, layered concurrency, hallucination risk triage, format-preserving BibTeX patching, bilingual reporting, local web workbench, and MCP integration were developed independently. See [NOTICE](NOTICE) for details.
