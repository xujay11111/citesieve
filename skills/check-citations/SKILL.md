---
name: check-citations
description: Audit academic paper citations (LaTeX .zip/.tex, .bib, PDF, or plain reference lists) with CiteGuard to catch fabricated/retracted references, verify metadata against Crossref/OpenAlex/arXiv/OpenReview/DBLP/ACL, and apply surgical format-preserving .bib patches.
---

# Check Citations with CiteGuard

Use this skill whenever the user asks to check, audit, verify, or clean up references in an academic manuscript, LaTeX repository, or `.bib` file.

## Rules of Engagement

1. **Never verify citations from LLM memory alone.** Always execute CiteGuard's deterministic registry lookups via CLI (`uvx citeguard`) or MCP tools (`audit_latex_project`, `verify_bib`, `check_citation`, `export_bib_patch`).
2. **Never fabricate or guess replacements.** Only propose or apply BibTeX edits backed by explicit evidence IDs and authoritative URLs returned by CiteGuard.
3. **Never silently downgrade venues or drop comments.** Use `citeguard`'s surgical span-based `.bib` patcher (`export_bib_patch` or `--patch-out` / `--bib-out`) to preserve original comments, `@string` macros, key order, and delimiter style.
4. **Distinguish metadata verification from claim verification.** CiteGuard audits bibliographic existence, retraction status, and metadata accuracy — not whether a cited paper supports a specific sentence in the prose.

## Quick Workflow

### Option A: CLI (Zero Install via `uvx`)

```bash
# Audit an entire LaTeX project directory, Overleaf .zip, or .bib file
uvx citeguard check path/to/paper --lang en --format md -o citation-audit.md --json > citation-audit.json

# Incremental check for PRs / edits (only changed BibTeX entries in git diff)
uvx citeguard check references.bib --changed-only --fail-on high

# Generate a surgical unified diff (.patch) for safe format/year recommendations
uvx citeguard check references.bib --patch-out references.patch
```

### Option B: MCP Tools (when `citeguard mcp` is configured)

1. Run `audit_latex_project(path=...)` or `verify_bib(path=...)` to obtain the structured report JSON.
2. For individual suspicious citations, inspect with `check_citation(title=..., author=..., year=..., doi=...)`.
3. Once the user confirms specific field fixes, generate a format-preserving diff with `export_bib_patch(raw_bib=..., changes=...)`.

## Triage & Reporting Checklist

Present findings ordered by risk level:

1. **High Risk / Retracted (`high` / `retracted=true`)**: Flag prominently with exact reason (`RETRACTED`, `ARXIV_NOT_FOUND`, `ARXIV_MISMATCH`, absent DOI, or multi-registry `NOT_FOUND`). Do **not** auto-replace fabricated citations; ask the author to locate the real source or remove the citation.
2. **Medium Risk (`medium`)**: Highlight title/author conflicts or suspected chimera metadata. Show the 4-column diff (`Field | Submitted | Source | Status`) and source URL.
3. **Low Risk (`low`)**: Summarize minor bibliographic defects (e.g., ±1 year preprint vs. published drift, venue abbreviation, given-name spacing). Offer a clean `.patch` diff.
4. **Unknown (`unknown`)**: Explain why verification was inconclusive (rate-limited source, non-paper software/web link, or PDF glued-word extraction artifact) and recommend manual verification.

## Troubleshooting

- Run `uvx citeguard doctor` to check API reachability and environment keys (`OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `GITHUB_TOKEN`, `CROSSREF_MAILTO`).
- For NLP papers in ACL Anthology, build the optional local SQLite FTS5 index explicitly with `uvx citeguard index update`.
