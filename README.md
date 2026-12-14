# CiteSieve

**Evidence-linked citation verification, hallucination risk triage, and format-preserving BibTeX auditing for academic manuscripts.**

[中文文档 (README_zh.md)](README_zh.md) · [Benchmark Report](docs/benchmark-report.md) · [Architecture](docs/architecture.md) · [Deployment & API Keys](docs/deployment.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

CiteSieve verifies references in LaTeX projects (`.zip` / `.tex`), `.bib`, `.bbl`, PDFs, `arxiv:<id>`, `openreview:<id>`, and remote PDF URLs directly against **11 authoritative scholarly registries** — with **zero LLM required**, **zero external CDN dependencies**, and **surgical in-place BibTeX patching & enrichment** that preserves your comments, citation keys, and formatting.

---

## 10-Second Demo

Try CiteSieve immediately on our bundled miniature paper (`examples/demo_paper/demo_paper.zip`), which includes a verified classic, a fabricated DOI, a subtle antonym title corruption, a middle-coauthor swap, a duplicate citation key, an enrichable conference entry, and an uncited distractor:

```bash
# Install (or run directly via uvx)
pip install "citesieve[web]"

# Audit the bundled demo paper and generate a self-contained HTML report
citesieve check examples/demo_paper/demo_paper.zip --lang en --format html -o demo.html

# Or inspect interactively in the local zero-CDN Web Workbench
citesieve serve
```

> Or run without installing via [`uvx`](https://docs.astral.sh/uv/): `uvx citesieve check paper.zip`

---

## 30-Second Quickstart by Persona

| Who You Are | Recommended Entry | What It Gives You |
| --- | --- | --- |
| **Paper Authors** | `citesieve check paper.zip --lang en --format html -o report.html`<br>`citesieve enrich refs.bib -o fixed.bib --venue-style short`<br>`citesieve serve` | Cited-only coverage from Overleaf `.zip`, 5-tier hallucination triage, duplicate detection, safe DOI/pages/venue auto-enrichment, and format-preserving `.bib`/`.patch` exports |
| **Reviewers & Area Chairs** | `citesieve check arxiv:2612.13684v1`<br>`citesieve check openreview:<id>`<br>`citesieve batch p1.zip arxiv:2612.13684v1 -o board.html`<br>`citesieve check paper.zip --check-claims` | Direct arXiv (`.bib`/`.bbl`/PDF) & OpenReview intake, multi-paper risk-ranked HTML/CSV leaderboards, and optional grounded in-text claim vs. public abstract checks |
| **Coding Agents & CI Users** | GitHub Action (`action.yml`, `fail-on: high`)<br>Pre-commit hook (`citesieve-changed`)<br>`citesieve mcp` · `skills/check-citations/SKILL.md` | Automated PR citation gates (`$GITHUB_STEP_SUMMARY`), git-diff incremental commit checks (`--changed-only`), stdio MCP tools, and Agent Skill integration |

---

## Verified Benchmark & Head-to-Head Highlights

Evaluated transparently with **zero `OK`-prefilter circularity** — full methodology, datasets, and reproduction commands live in [docs/benchmark-report.md](docs/benchmark-report.md):

### Head-to-Head vs. Upstream `bibtex-verifier` (100 Adversarial Cases)

Reproducible offline in ~1 second via `PYTHONPATH=src python scripts/compare_upstream.py`:

| Metric | CiteSieve (`v0.2.0`) | Upstream `bibtex-verifier` |
| --- | ---: | ---: |
| **Overall Adversarial Detection (100 cases)** | **100.0% (100/100)** | 69.0% (69/100) |
| **Retracted Publications (16 cases)** | **100.0% (16/16)** | 0.0% (0/16) |
| **Subtle Title / Antonym Corruption (16 cases)** | **100.0% (16/16)** | 6.2% (1/16) |
| **Fake / Hijacked Identifiers (16 cases)** | **100.0% (16/16)** | 100.0% (16/16) |

### Multi-Discipline Real Papers & Live Stress Tests

| Evaluation | Scope | Verified Result |
| --- | --- | --- |
| **10-Paper 5-Discipline Live arXiv** | Uncurated CV, NLP, Robotics, Systems/Security, BioMed/Physics/Math (206 sampled refs) | **0.49% `FPR@high`**, **0.97% `FPR@(high+medium)`** |
| **Live 77-Ref Cold-Start (`arXiv:2612.13684v1`)** | Zero API keys, `--no-cache`, direct `arxiv:` → `main.bbl` | **1m52s** (**5.4× faster** than `v0.1.0`), **0 high / 0 medium / 0 NOT_FOUND** |
| **Live Grounded LLM Claim-Checking** | `DeepSeek-V4.1-Flash` against fetched public abstracts (`--check-claims`) | **100% quote grounding** verified verbatim/≥88% against source abstracts (ungrounded LLM quotes auto-downgraded to `UNVERIFIED` / `GROUNDING_FAILED`) |

---

## Web Workbench Preview

| Desktop Triage Workbench | Mobile Responsive View |
| :---: | :---: |
| ![CiteSieve Desktop Workbench](docs/assets/workbench-desktop.png) | ![CiteSieve Mobile Workbench](docs/assets/workbench-mobile.png) |

---

## Key Capabilities

| Capability | CiteSieve (`v0.2.0`) |
| --- | --- |
| **Zero-Config Local Engine** | Pure Python concurrent engine; no Node.js, no mandatory LLM API, zero telemetry |
| **11 Authoritative Sources** | Crossref, DataCite, OpenAlex, arXiv (`id_list` batch + v1–v5 history), OpenReview (v2 + v1), ACL Anthology (optional local SQLite FTS5), DBLP, Semantic Scholar, **Europe PMC** (BioMed + retractions), **Open Library** (Books), GitHub CFF/Releases |
| **Multi-Format Intake** | Overleaf `.zip`, `.tex`, `.bib`, native **`.bbl`** (`biblatex`/`natbib`/`plain`/`IEEE`/`ACM`), **`arxiv:<id>`**, **`openreview:<id>`**, direct PDF URLs, static PDF + optional **GROBID** TEI-XML |
| **Hallucination Risk Triage** | 5-tier triage (`high` fabrication/retracted → `medium` chimera → `low` bib slip → `unknown` → `none`), Primary Registry Quorum Guard, CJK/Chinese author & title matching |
| **Duplicates, Enrich & Claims** | Automatic duplicate-citation grouping (DOI/arXiv/title+author), one-click `.bib` auto-enrichment (`preserve`/`short`/`full` venues), optional grounded **in-text claim vs. abstract check**, and `v1 → v2` convergence delta |
| **Format-Preserving Patching** | Span-anchored `.bib` edits & unified `.patch` diffs preserving comments, `@string`, order, and braces |
| **Reports & Privacy** | Self-contained HTML (zero CDN), structured Markdown, flat formula-safe CSV, canonical JSON (`schema_version: 2`) |

---

## Usage Reference

### 1. Unified CLI (`citesieve`)

```bash
# Audit Overleaf .zip, LaTeX dir, .tex, .bib, .bbl, .pdf, arXiv ID, OpenReview ID, or PDF URL
citesieve check paper.zip --lang en
citesieve check arxiv:2612.13684v1
citesieve check openreview:abc123 --grobid-url http://127.0.0.1:8070

# Optional Phase-2 in-text claim vs. public abstract consistency check (zero-LLM or HTTP LLM)
citesieve check paper.zip --check-claims
citesieve check paper.zip --check-claims --llm-base-url https://api.openai.com/v1 --llm-model gpt-4o-mini

# Safely auto-enrich missing DOI/pages/volume/venue into a format-preserving .bib & .patch
citesieve enrich references.bib -o references.enriched.bib --patch-out enrich.patch --venue-style short

# Batch-audit multiple papers into a sorted leaderboard (HTML / MD / CSV / JSON)
citesieve batch paper1.zip paper2.zip arxiv:2612.13684v1 --format html -o batch.html

# Check only BibTeX entries modified in your current git diff
citesieve check references.bib --changed-only

# Verify source reachability (11 sources + optional GROBID) and environment keys
citesieve doctor

# Explicitly build/update the optional local ACL Anthology SQLite FTS5 index
citesieve index update
```

### 2. Local Web Workbench

```bash
citesieve serve --port 8765
```

Open `http://127.0.0.1:8765`:
1. **Import (`ZIP · BIB · BBL · PDF · arXiv · OpenReview`)**: Paste an arXiv ID, OpenReview URL, or PDF URL directly into the quick-fetch bar, upload an Overleaf `.zip`/`.bib`/`.bbl`/`.pdf`, or click **Try Sample**.
2. **Review Extraction**: Inspect the source-type badge (`arXiv Source .bib/.bbl`, `OpenReview PDF`, `GROBID Parsed`), edit/add/delete/merge broken PDF rows before auditing.
3. **Hallucination Triage, Enrich & Claims**: Filter by the 5 risk triage cards, inspect the collapsible **duplicate citation groups** pill, run **Enrich .bib** (`preserve`/`short`/`full`) or **Check Claim** (side-by-side manuscript claim vs. public abstract), view `v1 → v2` revision convergence, mark entries **Reviewed**, and export HTML, Markdown, `.bib`, `.patch`, CSV, or JSON.

### 3. Pre-commit Hook

Add to `.pre-commit-config.yaml` to audit modified BibTeX entries automatically before every commit:

```yaml
repos:
  - repo: https://github.com/XUJay111/citesieve
    rev: v0.2.0
    hooks:
      - id: citesieve-changed
```

### 4. GitHub Action (CI Paper Guard)

```yaml
name: Citation Audit
on: [pull_request]

jobs:
  citesieve:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: XUJay111/citesieve@v0.2.0
        with:
          path: main.tex
          lang: en
          fail-on: high
          openalex-api-key: ${{ secrets.OPENALEX_API_KEY }}
          semantic-scholar-api-key: ${{ secrets.SEMANTIC_SCHOLAR_API_KEY }}
```

### 5. MCP Server & Coding Agent Skill

CiteSieve ships both a lightweight stdio **MCP server** (`citesieve mcp`) and a standard **Agent Skill** (`skills/check-citations/SKILL.md`) for Claude Code, Codex, and Antigravity, exposing `audit_latex_project`, `verify_bib`, `check_citation`, and `export_bib_patch`.

---

## Security, Privacy & Contributing

- **Privacy & Security**: CiteSieve is 100% local-first with zero telemetry, strict CSP, loopback-only token authentication, SSRF/redirect guards, and streaming archive-bomb protection. See [SECURITY.md](SECURITY.md) and [docs/deployment.md](docs/deployment.md).
- **Scope Disclaimer**: Core verification compares bibliographic metadata against external registries and detects retractions and identifier/metadata mismatches. Optional claim consistency checks compare manuscript sentences strictly against publicly available abstracts and do not constitute full-text verification. Risk levels prioritize manual review and are not determinations of academic misconduct.
- **Contributing**: Contributions, new source adapters, and adversarial edge-case reports are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/architecture.md](docs/architecture.md).

---

## License & Attribution

Licensed under the [MIT License](LICENSE).

CiteSieve was originally derived from [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier) (MIT License, Copyright (c) 2025 BibTeX Verifier Contributors, commits `5b4961e` and `32df9cf`). Subsequent architecture refactoring, layered concurrency, hallucination risk triage, format-preserving BibTeX patching, bilingual reporting, local web workbench, and MCP integration were developed independently. See [NOTICE](NOTICE) for details.
