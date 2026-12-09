# CiteSieve 10-Second Showcase Demo (`examples/demo_paper`)

This mini LaTeX manuscript (`main.tex` + `refs.bib`, pre-packaged as `demo_paper.zip`) exercises CiteSieve's core hallucination triage, duplicate detection, auto-enrichment, claim consistency, and cited-only filtering in one command.

## What's Inside

| BibTeX Key | Cited in `main.tex`? | Capability Demonstrated | Expected Finding |
| --- | :---: | --- | --- |
| `vaswani2017attention` | Yes | Clean verified classic + claim context | `none` (`OK`) |
| `mehra2020retracted` | Yes | Retraction detection (`Crossref` / `OpenAlex`) | `high` (`RETRACTED`) |
| `fake2025doi` | Yes | Fabricated nonexistent DOI | `high` (`DOI_ABSENT` / `NOT_FOUND`) |
| `he2016unsupervised` | Yes | Subtle title negation corruption on real DOI (`without Supervision`) | `high` (`TITLE_MISMATCH`) |
| `devlin2019bert` | Yes | Partial coauthor swap (1st & last intact, 2 middle fabricated) | `medium` (`AUTHOR_MISMATCH`) |
| `vaswani2017dup` | Yes | Duplicate citation of `vaswani2017attention` (same arXiv ID) | Flagged in `duplicates` group |
| `lison2021acl` | Yes | Verified ACL entry missing `doi` & `pages` | `none` / enrichable via `citesieve enrich` |
| `uncited2020distractor` | **No** | Cited-only filtering from `main.tex` | Skipped (`unused_entries = 1`) |

## Try It in 10 Seconds

```bash
# 1. Generate a self-contained interactive HTML audit report
citesieve check examples/demo_paper/demo_paper.zip --format html -o /tmp/demo-report.html

# 2. Run with in-text claim-consistency checks against public abstracts
citesieve check examples/demo_paper/demo_paper.zip --check-claims --format md -o /tmp/demo-report.md

# 3. Auto-enrich missing DOI/pages and normalize conference names to short abbreviations
citesieve enrich examples/demo_paper/refs.bib -o /tmp/refs-enriched.bib --patch-out /tmp/refs.patch --venue-style short

# 4. Or upload examples/demo_paper/demo_paper.zip in the local Web Workbench
citesieve serve
```
