# CiteSieve · 引筛

[![CI](https://github.com/xujay11111/citesieve/actions/workflows/ci.yml/badge.svg)](https://github.com/xujay11111/citesieve/actions/workflows/ci.yml)　[中文文档](README_zh.md) · [Validation](docs/stage4-validation.md) · [Privacy](SECURITY.md) · [Report a citation issue](https://github.com/xujay11111/citesieve/issues/new?template=citation_edge_case.md)

**A DOI can resolve even when the paper title is wrong.** CiteSieve compares references in BibTeX, LaTeX, Overleaf ZIPs and PDFs with scholarly records. Review differences in titles, authors, years and identifiers, and check retraction notices before submission.

![A deliberately altered demo citation has the right DOI but two extra words in its title](docs/assets/demo-en.png)

## Try the local workbench · 0.3.0

With Python 3.10+ and Git installed, run these commands in a virtual environment.

```bash
python -m pip install "citesieve[web] @ git+https://github.com/xujay11111/citesieve.git@main"
citesieve serve
```

Open the local address printed in the terminal. Choose **View full sample → Review** and select `he2016unsupervised`. Compare the added words *without Supervision* with the [Crossref record](https://doi.org/10.1109/CVPR.2016.90). The bundled example contains deliberately altered references. You can open it without sending any queries.

Live checks send bibliographic queries to external services. The default workflow requires no LLM. Check the extracted text against the original, especially with PDFs. A flag calls for review and does not establish misconduct.

[Changelog](CHANGELOG.md) · [Benchmarks](docs/benchmark-report.md) · [Deployment](docs/deployment.md) · [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md)

<details>
<summary>Watch the sample workflow and try the CLI</summary>

![Sample workflow with deliberately altered references and Chinese captions](docs/assets/review.gif)

From a local checkout, generate a self-contained HTML report with a live lookup.

```bash
citesieve check examples/demo_paper/demo_paper.zip --lang en --format html -o demo.html
```

</details>

## 30-Second Quickstart by Persona

| Who You Are | Recommended Entry | What It Gives You |
| --- | --- | --- |
| **Paper Authors** | `citesieve check paper.zip --lang en --format html -o report.html`<br>`citesieve enrich refs.bib -o fixed.bib --venue-style short`<br>`citesieve serve` | Cited-only coverage from Overleaf `.zip`, 5-tier hallucination triage, duplicate detection, safe DOI/pages/venue auto-enrichment, and format-preserving `.bib`/`.patch` exports |
| **Reviewers & Area Chairs** | `citesieve check arxiv:2612.13684v1`<br>`citesieve check openreview:<id>`<br>`citesieve batch p1.zip arxiv:2612.13684v1 -o board.html`<br>`citesieve check paper.zip --check-claims` | Direct arXiv (`.bib`/`.bbl`/PDF) & OpenReview intake, multi-paper risk-ranked HTML/CSV leaderboards, and optional grounded in-text claim vs. public abstract checks |
| **Coding Agents & CI Users** | GitHub Action (`action.yml`, `fail-on: high`)<br>Pre-commit hook (`citesieve-changed`)<br>`citesieve mcp` · `skills/check-citations/SKILL.md` | Automated PR citation gates (`$GITHUB_STEP_SUMMARY`), git-diff incremental commit checks (`--changed-only`), stdio MCP tools, and Agent Skill integration |

---

## Validation and limits

Two independent pilots exceeded our 2% high-risk threshold on presumed genuine references. We traced six high-risk alerts to parsing errors. A targeted recheck after fixes found no high-risk cases among 23 references, with five still unresolved. [Read the failure cases and methodology](docs/stage4-validation.md).

### Earlier comparisons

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
| **Current fixed replay** | 100 adversarial cases and 50 public references | All 100 adversarial cases flagged high or medium. The public set yielded 1 high, 16 low and 3 unknown, including a historical PDF extraction error. [Validation notes](docs/review-validation.md) |
| **Historical 10-Paper 5-Discipline Live arXiv** | Uncurated CV, NLP, Robotics, Systems/Security, BioMed/Physics/Math (206 sampled refs) | **0.49% `FPR@high`**, **0.97% `FPR@(high+medium)`** |
| **Live 77-Ref Cold-Start (`arXiv:2612.13684v1`)** | Zero API keys, `--no-cache`, direct `arxiv:` → `main.bbl` | **1m52s** (**5.4× faster** than `v0.1.0`), **0 high / 0 medium / 0 NOT_FOUND** |
| **Live Grounded LLM Claim-Checking** | `DeepSeek-V4.1-Flash` against fetched public abstracts (`--check-claims`) | **100% quote grounding** verified verbatim/≥88% against source abstracts (ungrounded LLM quotes auto-downgraded to `UNVERIFIED` / `GROUNDING_FAILED`) |

---

## Web Workbench Preview

Open **Review** after a check to inspect disputed fields and tied records. Choose Priority, Unresolved or Minor to focus on one group. Jump between items in the desktop queue or use the mobile navigation buttons. **Confirm & continue** saves progress. If a retry changes the evidence, the item returns for review with its notes intact.

| Desktop Triage Workbench | Mobile Responsive View |
| :---: | :---: |
| ![CiteSieve Desktop Workbench](docs/assets/workbench-desktop.png) | ![CiteSieve Mobile Workbench](docs/assets/workbench-mobile.png) |

---

The extraction preview shows up to 25 entries per page. Use **Check first** for uncertain fields and **Journal lookup** to compare titleless citations against the original text. Confirm individual entries or the visible page. Edits reset confirmation for the edited entry. Starting an audit includes all retained entries, even when filtered. Journal lookup candidates always require manual verification. See the [public extraction check](docs/extraction-preview.md).

## Key Capabilities

| Capability | CiteSieve (`v0.3.0`) |
| --- | --- |
| **Zero-Config Local Engine** | Pure Python concurrent engine; no Node.js, no mandatory LLM API, zero telemetry |
| **11 Authoritative Sources** | Crossref, DataCite, OpenAlex, arXiv (`id_list` batch + v1–v5 history), OpenReview (v2 + v1), ACL Anthology (optional local SQLite FTS5), DBLP, Semantic Scholar, **Europe PMC** (BioMed + retractions), **Open Library** (Books), GitHub CFF/Releases |
| **Multi-Format Intake** | Overleaf `.zip`, `.tex`, `.bib`, native **`.bbl`** (`biblatex`/`natbib`/`plain`/`IEEE`/`ACM`), **`arxiv:<id>`**, **`openreview:<id>`**, direct PDF URLs, static PDF + optional **GROBID** TEI-XML |
| **Hallucination Risk Triage** | Five risk levels (`high`, `medium`, `unknown`, `low`, `none`), with evidence for retractions, metadata discrepancies, and incomplete source coverage. Risk labels prioritize review. Source quorum checks and CJK author and title matching are supported. |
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
1. **Import (`ZIP · BIB · BBL · PDF · arXiv · OpenReview`)**: Paste an arXiv ID, OpenReview URL, or PDF URL directly into the quick-fetch bar, upload an Overleaf `.zip`/`.bib`/`.bbl`/`.pdf`, or click **Load sample entries**.
2. **Review Extraction**: Inspect the source-type badge (`arXiv Source .bib/.bbl`, `OpenReview PDF`, `GROBID Parsed`), edit/add/delete/merge broken PDF rows before auditing.
3. **Hallucination Triage, Enrich & Claims**: Filter by the 5 risk triage cards, inspect the collapsible **duplicate citation groups** pill, run **Enrich .bib** (`preserve`/`short`/`full`) or **Check Claim** (side-by-side manuscript claim vs. public abstract), view `v1 → v2` revision convergence, mark entries **Reviewed**, and export HTML, Markdown, `.bib`, `.patch`, CSV, or JSON after completion. Incomplete jobs retain partial evidence. Use **Retry affected references** to repeat lookups for entries with unresolved source failures.

#### PDF comparison, batch audits and history

Click a page number in a local PDF report to compare the reference with the page. The viewer highlights a unique normalized text match. After reloading the tab, history retains excerpts and page numbers without storing the full PDF in job snapshots.

Batch audit runs files sequentially. Review flagged extractions and ambiguous LaTeX projects separately. Leave the tab open to preserve the queue. History supports filename search, status filters and confirmed removal of finished jobs. The workbench retains at most 50 jobs and prunes older records after 24 hours on job creation or restart.

### 3. Pre-commit Hook

Add to `.pre-commit-config.yaml` to audit modified BibTeX entries automatically before every commit:

```yaml
repos:
  - repo: https://github.com/xujay11111/citesieve
    rev: v0.3.0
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
        with:
          fetch-depth: 0  # Required when changed-only: true diffs against GITHUB_BASE_REF
      - uses: xujay11111/citesieve@v0.3.0
        with:
          path: main.tex
          lang: en
          fail-on: high
          # changed-only: "true"  # Requires fetch-depth: 0 above
          openalex-api-key: ${{ secrets.OPENALEX_API_KEY }}
          semantic-scholar-api-key: ${{ secrets.SEMANTIC_SCHOLAR_API_KEY }}
```

### 5. MCP Server & Coding Agent Skill

CiteSieve ships both a lightweight stdio **MCP server** (`citesieve mcp`, compatible with `mcp` 1.x and 2.x) and a standard **Agent Skill** (`skills/check-citations/SKILL.md`) for Claude Code, Codex, and Antigravity, exposing `audit_latex_project`, `verify_bib`, `check_citation`, `export_bib_patch`, `enrich_bib`, `check_claims`, and `check_sources_health`.

---

## Security, Privacy & Contributing

- **Privacy & Security**: CiteSieve is 100% local-first with zero telemetry, strict CSP, loopback-only token authentication, SSRF/redirect guards, and streaming archive-bomb protection. See [SECURITY.md](SECURITY.md) and [docs/deployment.md](docs/deployment.md).
- **Scope Disclaimer**: Core verification compares bibliographic metadata against external registries and detects retractions and identifier/metadata mismatches. Optional claim consistency checks compare manuscript sentences strictly against publicly available abstracts and do not constitute full-text verification. Risk levels prioritize manual review and are not determinations of academic misconduct.
- **Contributing**: Contributions, new source adapters, and adversarial edge-case reports are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/architecture.md](docs/architecture.md).

---

## License & Attribution

Licensed under the [MIT License](LICENSE).

CiteSieve was originally derived from [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier) (MIT License, Copyright (c) 2025 BibTeX Verifier Contributors, commits `5b4961e` and `32df9cf`). Subsequent architecture refactoring, layered concurrency, hallucination risk triage, format-preserving BibTeX patching, bilingual reporting, local web workbench, and MCP integration were developed independently. See [NOTICE](NOTICE) for details.
