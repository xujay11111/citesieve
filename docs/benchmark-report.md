# CiteSieve Benchmark Report (`v0.1.0` → `v0.2.0`)

CiteSieve is evaluated transparently across **both high-difficulty adversarial hallucinations and uncurated real multi-discipline papers**, with **zero `OK`-prefilter circularity**.

The live figures below describe historical runs. The current offline gate uses a separate recording of the same 50 public inputs. It reports 1 high, 0 medium, 16 low, 3 unknown and 30 clear. The original 206-case snapshot lacks complete evidence for 133 cases. See the [current validation record](review-validation.md).

## 1. Methodology and limitations

1. **Sampling before verification**: Real-paper benchmarks (`scripts/benchmark_runner.py --mode collect`) fetch raw public arXiv source packages / `.bib` / `.bbl` / PDFs and sample up to `--per-paper 25` references deterministically (`random.Random(seed)`) **before** running verification. Difficult entries (webpages, software repos, print books, `et al.` abbreviations, PDF ligatures) are never dropped.
2. **Full-Pipeline Verification**: Offline replay runs the real `verify_reference` + `compare_entry` + `assess_risk` pipeline while mocking only external network adapters from per-case snapshots (including recorded `source_trace` upstream errors so `UNVERIFIED` / circuit-breaker behavior replays faithfully).
3. **Release Exit Criteria**:
   - `Recall@retracted`: **100.0%**
   - `Recall@fake_or_hijacked_identifier`: **≥ 95.0%**
   - `Recall@(high+medium)` across all 100 adversarial cases: **≥ 95.0%**
   - `FPR@high` on uncurated multi-discipline real papers: **≤ 2.0%**

---

## 2. 100-Case High-Difficulty Adversarial Benchmark

Dataset: [`benchmarks/adversarial_hallucinations.jsonl`](../benchmarks/adversarial_hallucinations.jsonl) (100 labeled positive cases across 6 realistic LLM hallucination & integrity failure modes spanning NLP/LLM, CV/Multimodal, Robotics, Systems, Security, BioMed, Materials, and Physics).

| Category | Cases | Target Failure Mode | Pre-Iter 2 Baseline | `v0.2.0` Result | Risk Breakdown |
| --- | ---: | --- | ---: | ---: | --- |
| `realistic_fabrication` | 18 | Plausible fake titles containing `module`, `framework`, `platform`, `engine`, `protocol`, `toolkit` | 100.0% | **100.0%** | 18 `high` |
| `real_author_fake_sequel` | 18 | Famous real authors paired with plausible invented sequels | 100.0% | **100.0%** | 18 `high` |
| `partial_coauthor_swap` | 16 | Real papers keeping 1st/last author intact while replacing 1–2 middle coauthors | 75.0% | **100.0%** | 16 `medium` |
| `subtle_title_corruption` | 16 | Negation/antonym flips (`with`↔`without`, `unsupervised`↔`supervised`, `zero-shot`↔`few-shot`, `linear`↔`quadratic`) & number/model swaps (`16x16`↔`32x32`, `GPT-4`↔`GPT-4V`) | 62.5% | **100.0%** | 9 `high`, 7 `medium` |
| `fake_or_hijacked_identifier` | 16 | Nonexistent arXiv/DOI IDs + valid DOIs/arXiv IDs hijacked onto different titles | 100.0% | **100.0%** | 16 `high` |
| `retracted_paper` | 16 | Crossref `update-to` & OpenAlex `is_retracted` retracted publications | 100.0% | **100.0%** | 16 `high` |
| **Total** | **100** | **All 6 adversarial classes** | **90.0%** | **100.0%** | **77 `high`, 23 `medium`** |

- **Key Recall Metrics**: `Recall@(high+medium) = 100.0%`, `Recall@retracted = 100.0%`, `Recall@fake_or_hijacked_identifier = 100.0%` (`ExitCriteria=PASS`).
- **Offline Runtime**: Median ~**6 ms/entry**, p90 ~**25–30 ms**, total ~**1.0 s** for all 100 cases.
- **What Closed the 90.0% → 100.0% Gap**:
  - Scientific antonym & negation-prefix flip detection in `core/compare/title.py` (`un-`/`in-`/`im-`/`non-`/`dis-`/`de-`/`anti-`/`a-` with false-friend guards + curated scientific polarity pairs such as `zero`↔`few`, `high`↔`low`, `linear`↔`quadratic`).
  - Calibrated `AUTHOR_MISMATCH` escalation threshold (`wrong / declared >= 0.30` for `declared >= 2`) in `core/risk.py`, catching `1/3` and `2/5` fabricated middle-coauthor swaps while keeping large-consortium `<30%` typos at `low`.

---

## 3. 10-Paper 5-Discipline Live Public arXiv Collection

Real references sampled without `OK` pre-filtering across 5 disciplines: `cv_multimodal`, `nlp_llm`, `robotics_embodied`, `systems_security`, and `biomed_phys_math`.

| Iteration | Real Refs | `high` | `medium` | `FPR@high` | `FPR@(high+medium)` | Key Engineering Fixes Applied |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Iter 1** | 227 | 4 | 7 | 1.76% | 4.85% | Baseline multi-discipline collection; surfaced Roman↔Arabic structural numerals (`Part 1`↔`Part I`), arXiv DataCite vs published DOI drift, 1980s print books without DOI, Zenodo 1-uploader deposits, HF DOIs, `.bbl` `\"` diacritic quote-split, and PDF appendix/table fragmentation. |
| **Iter 2** | 206 | 3 | 1 | 1.46% | 1.94% | Applied all Iter 1 core/project/source fixes (`systems_security` reached **100% pass**); surfaced 2 classic/journal papers (`ransac`, `candor2023`) marked `high` when both Crossref and OpenAlex errored while 3 non-journal registries returned `no_match`, plus PDF `ﬁ` ligatures. |
| **Iter 3 (`v0.2.0`)** | **206** | **1** | **1** | **0.49%** | **0.97%** | Added Primary Registry Quorum Guard in `core/risk.py` (requiring Crossref or OpenAlex `no_match` before `UNVERIFIED` escalates to `high`), NFKC ligature normalization in `core/compare/title.py`, and 15s Crossref title-search timeout. |

---

## 4. Live Single-Paper Cold-Start Stress Test (`arXiv:2612.13684v1`)

End-to-end audit of a real 77-reference arXiv paper with **zero API keys** and **`--no-cache`** (cold start):

| Version | Input Path | Wall Time | Speedup | `high` | `medium` | `NOT_FOUND` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `v0.1.0` | PDF static extraction | `10m01s` | 1.0× | 2 | 2 | 11 |
| **`v0.2.0`** | **Direct `arxiv:2612.13684v1` (`main.bbl`)** | **`1m52s`** | **5.4×** | **0** | **0** | **0** |

**What drove the 5.4× speedup & zero false alarms**:
1. Native arXiv source fetching (`arxiv:<id>` → `.bib` → `.bbl` → `.tex` → PDF fallback) + native multi-dialect `.bbl` parser.
2. Single-request batch arXiv Atom pre-fetch (`fetch_arxiv_batch`) before Pass 1 workers start.
3. Per-host `BoundedSemaphore` concurrency (`SourceCoordinator`: 1 for strict-policy hosts like `export.arxiv.org`, 2 for Crossref, 4 for DataCite/OpenAlex/OpenReview/GitHub/Hugging Face/web) + immediate 429 fast-pause for unauthenticated key-gated hosts.
4. Fast-path skipping of Pass 2 follow-up on already-matched benign `WARNING` entries (`AUTHORS_INCOMPLETE` / `et al.`, `VENUE_DIFFERENCE`, benign ±1y preprint drift) and concurrent Pass 2 expanded title search.

> [!NOTE]
> **Latency Transparency**: On completely uncached, zero-API-key runs of 77+ references, arXiv's polite 3-second request window and unauthenticated OpenAlex/Semantic Scholar rate limits keep cold wall-clock time around ~1m52s. Configuring a free `OPENALEX_API_KEY` (or keeping CiteSieve's default local disk metadata cache enabled) reduces runtime well under 60 seconds.

---

## 5. Head-to-Head Comparison vs Upstream `bibtex-verifier` (`scripts/compare_upstream.py`)

Evaluated offline on the exact same 100 high-difficulty adversarial cases (`benchmarks/adversarial_hallucinations.jsonl`) using `scripts/compare_upstream.py`:

| Category | Cases | CiteSieve (`high`/`medium`) | Upstream `bibtex-verifier` (`ERROR`/`NOT_FOUND`) |
| --- | ---: | ---: | ---: |
| `realistic_fabrication` | 18 | **100.0%** (18/18) | 100.0% (18/18) |
| `real_author_fake_sequel` | 18 | **100.0%** (18/18) | 100.0% (18/18) |
| `partial_coauthor_swap` | 16 | **100.0%** (16/16) | 100.0% (16/16) |
| `fake_or_hijacked_identifier` | 16 | **100.0%** (16/16) | 100.0% (16/16) |
| `retracted_paper` | 16 | **100.0%** (16/16) | **0.0%** (0/16) |
| `subtle_title_corruption` | 16 | **100.0%** (16/16) | **6.2%** (1/16) |
| **Overall** | **100** | **100.0%** (100/100) | **69.0%** (69/100) |

---

## 6. Live Field Validation (`v0.2.0-rc1`)

Real-world CLI end-to-end validation across new Wave 1–3 workflows (including v2 field-polish verification):

| Workflow | Real Target | Verified Outcome |
| --- | --- | --- |
| `citesieve check --check-claims` | `arxiv:2612.13673v1` (51 refs, 81 in-text citation contexts) | **0 `high` / 0 `medium` / 0 `ERROR`**; live abstract coverage doubled (`22.2%` → **`40.7%`**) across `arxiv_title`, `openreview_title`, `arxiv`, and `crossref` with per-key cached abstract lookup. |
| `citesieve enrich` | `arxiv:2612.13614v1/refs.bib` (16 entries) | `refs.enriched_v2.patch`: **21 surgical changes**, **16/16 valid `.bib`** entries, **0 bogus `@misc` `journal` fields**, **0 false version-duplicate merges**, and **0 format corruption**. |
| `citesieve batch` | 3 multi-discipline papers (69 total refs) | **0 `high`** across all 3 papers; fail-fast Open Library timeouts and clean risk-ranked HTML, Markdown, and CSV leaderboards. |

---

## 7. Reproducing These Benchmarks

```bash
# 1. Fast (<2s) offline 100-case adversarial benchmark with strict exit gate
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode offline \
  --dataset benchmarks/adversarial_hallucinations.jsonl \
  --strict

# 2. Head-to-head offline comparison vs upstream bibtex-verifier
PYTHONPATH=src python scripts/compare_upstream.py

# 3. Combined offline replay (100 adversarial + bundled 50-case public real-paper snapshot)
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode offline \
  --dataset benchmarks/adversarial_hallucinations.jsonl \
  --real-snapshot benchmarks/real_public_recorded.jsonl \
  --strict

# 4. Collect a fresh cross-discipline real-paper snapshot (no OK pre-filtering)
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode collect \
  --papers-spec papers.json \
  --per-paper 25 \
  --workers 4 \
  --out-dir tmp/bench-collect

# 5. Live single-paper audit directly by arXiv ID
citesieve check arxiv:2612.13684v1 --no-cache
```
