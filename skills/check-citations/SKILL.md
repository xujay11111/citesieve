---
name: check-citations
description: Audit academic paper citations (LaTeX .zip/.tex, .bib, .bbl, PDF, arxiv:<id>, openreview:<id>, or plain reference lists) with CiteSieve to catch fabricated/retracted references, verify metadata across 11 registries, check optional abstract claim support, and apply surgical format-preserving .bib patches or auto-enrichment.
---

# Check Citations with CiteSieve

Use this skill whenever the user asks to check, audit, verify, or clean up references in an academic manuscript, LaTeX repository, or `.bib` file.

## Rules of Engagement

1. **Never verify citations from LLM memory alone.** Always execute CiteSieve's deterministic registry lookups via CLI (`uvx citesieve`) or MCP tools (`audit_latex_project`, `verify_bib`, `check_citation`, `export_bib_patch`, `enrich_bib`, `check_claims`, `check_sources_health`).
2. **Never fabricate or guess replacements.** Only propose or apply BibTeX edits backed by explicit evidence IDs and authoritative URLs returned by CiteSieve.
3. **Never silently downgrade venues or drop comments.** Use `citesieve`'s surgical span-based `.bib` patcher (`export_bib_patch` or `--patch-out` / `--bib-out`) to preserve original comments, `@string` macros, key order, and delimiter style.
4. **Distinguish metadata verification from claim verification.** Core CiteSieve verification audits bibliographic existence, retraction status, and metadata accuracy. Optional Phase-2 claim checks (`--check-claims` or MCP `check_claims`) compare citing sentences strictly against publicly fetched abstracts (never full text) and never mutate bibliography risk levels.

## Quick Workflow

### Option A: CLI (Zero Install via `uvx`)

```bash
# Audit an entire LaTeX project directory, Overleaf .zip, .bib/.bbl/.pdf, or arXiv/OpenReview paper
uvx citesieve check path/to/paper --lang en --format md -o citation-audit.md --json > citation-audit.json
uvx citesieve check arxiv:2612.13684v1 --lang en --format html -o arxiv-audit.html

# Optional Phase-2 claim consistency check (deterministic lexical mode by default)
uvx citesieve check path/to/paper.zip --lang en --check-claims

# Optional LLM-assisted claim consistency check (auto-handles reasoning models & retries)
uvx citesieve check path/to/paper.zip --lang en --check-claims \
  --llm-base-url https://api.openai.com/v1 --llm-model gpt-4o-mini

# Incremental check for PRs / edits (only changed BibTeX entries in git diff or PR base)
uvx citesieve check references.bib --changed-only --fail-on high

# Safely enrich missing DOI/pages/volume/venue (runs Pass-2 follow-up by default; pass --no-followup to skip)
uvx citesieve enrich references.bib -o references.enriched.bib --patch-out enrich.patch --venue-style short
uvx citesieve check references.bib --patch-out references.patch

# Multi-paper batch audit leaderboard
uvx citesieve batch paper1.zip arxiv:2612.13684v1 --lang en --format html -o leaderboard.html
```

### Option B: MCP Tools (when `citesieve mcp` is configured)

1. **Run a compact audit first** to keep the agent context small:
   - `audit_latex_project(path="path/to/paper", compact=True, include_ok=False)` returns a compact report with `summary`, `review_plan.recommended_edits`, and `bib_files` paths (stripping bulky traces and clean `OK` entries).
   - Or call `verify_bib(path="references.bib", compact=True, include_ok=False)` directly on a `.bib` file.
2. **Inspect single citations** with `check_citation(title=..., author=..., year=..., doi=..., use_cache=True)`.
3. **Generate surgical `.bib` patches** by passing the local `.bib` `path` (from `bib_files`) and typed `changes`:
   ```json
   {
     "path": "path/to/paper/references.bib",
     "changes": [
       {
         "key": "he2016resnet",
         "field": "year",
         "to": "2016",
         "reason": "Published in CVPR 2016 (was preprint year 2015)",
         "source_urls": ["https://doi.org/10.1109/cvpr.2016.90"]
       },
       {
         "key": "he2016resnet",
         "field": "doi",
         "to": "10.1109/cvpr.2016.90"
       }
     ]
   }
   ```
   Required keys per change object: `key` (BibTeX cite key), `field` (target field or `ENTRYTYPE`), and `to` (replacement string). Optional keys: `reason`, `evidence_ids`, `source_urls`.
   You may also pass `raw_bib="..."` instead of `path` when patching in-memory BibTeX.
4. **Auto-enrich verified entries** with `enrich_bib(path="references.bib", venue_style="short")` to get `changes` + `bib_patch` without manual field assembly.
5. **Check citing claims against abstracts** with `check_claims(path="path/to/paper", keys=["he2016resnet"])` (deterministic lexical mode by default; pass `llm_base_url` + `llm_model` for LLM-assisted quote-grounded checks, or pass manual `contexts={"he2016resnet": [{"sentence": "..."}]}` when no `.tex` file is present).
6. **Diagnose upstream sources** with `check_sources_health(timeout=5.0)` if rate limits or network errors occur.

## Triage & Reporting Checklist

Present findings ordered by risk level:

1. **High Risk / Retracted (`high` / `retracted=true`)**: Flag prominently with exact reason (`RETRACTED`, `ARXIV_NOT_FOUND`, `ARXIV_MISMATCH`, absent DOI, or multi-registry `NOT_FOUND`). Do **not** auto-replace fabricated citations; ask the author to locate the real source or remove the citation.
2. **Medium Risk (`medium`)**: Highlight title/author conflicts or suspected chimera metadata. Show the 4-column diff (`Field | Submitted | Source | Status`) and source URL.
3. **Low Risk (`low`)**: Summarize minor bibliographic defects (e.g., ±1 year preprint vs. published drift, venue abbreviation, given-name spacing). Offer a clean `.patch` diff.
4. **Unknown (`unknown`)**: Explain why verification was inconclusive (rate-limited source, non-paper software/web link, or PDF glued-word extraction artifact) and recommend manual verification.

## Troubleshooting

- Run `uvx citesieve doctor` (or MCP `check_sources_health`) to check API reachability and environment keys (`OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `GITHUB_TOKEN`, `CROSSREF_MAILTO`).
- For NLP papers in ACL Anthology, build the optional local SQLite FTS5 index explicitly with `uvx citesieve index update`.
