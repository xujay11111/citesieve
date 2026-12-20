# Fifth independent public-paper holdout pilot

## Pre-registration and frozen implementation

On 2026-12-20 at 09:13:50 UTC, the repaired source and current scripts were copied to `/tmp/cs12hold` before any new papers were selected. The aggregate SHA-256 of the sorted per-file Python SHA-256 list under `src/citesieve` and `scripts` is `53c8c56ce8705e0db9fc3dbf19538ccf0f54c33ec48d36d7c3ad4721dcdaa7b6`. The frozen package, including the revised PDF intake parser, was used for extraction, live verification and offline comparison. The recording uses normalized public source records. Optional API-key and contact-email environment variables were unset. Three capture processes at most ran concurrently and shared the public metadata cache from earlier rounds, using normal source coordinators and adapter timeout settings.

Paper selection follows round four, moving the directory month to February 2024. The first `Abstract` link in each of the six public arXiv category listings (`https://arxiv.org/list/CATEGORY/2024-02?skip=0&show=25`) was pinned to version 1. The six paper IDs were written to a manifest before bibliography extraction and all were absent from prior public benchmark paper IDs.

| Paper and category | Extractor | Bibliography entries | Sampled IDs | Mechanical duplicates removed |
| --- | --- | ---: | --- | --- |
| [2402.00075v1, D-Nikud: Enhancing Hebrew Diacritization with LSTM and Pretrained Models](https://arxiv.org/abs/2402.00075v1), cs.CL | arxiv_bbl | 5 | LSTM, Nakdan, Nakdimon, TavBERT, MRLs | — |
| [2402.00057v1, On the restricted $k$-multipartition function](https://arxiv.org/abs/2402.00057v1), math.NT | arxiv_bbl | 14 | graj, sylv, bell, spreafico, remarks | — |
| [2402.00107v1, Microlensing signatures of extended dark objects using machine learning](https://arxiv.org/abs/2402.00107v1), astro-ph.CO | arxiv_bib | 41 | godines2019machine, Barenboim:2013gya, Montero-Camacho:2019jte, shvartzvald2017ukirt, Niikura:2017zjd | — |
| [2402.00154v1, Penalized G-estimation for effect modifier selection in the structural nested mean models for repeated outcomes](https://arxiv.org/abs/2402.00154v1), stat.ME | arxiv_bib | 45 | chakraborty2013statistical, he2015structural, chapdelaine2015optimization, jones2022valid, tsiatis2006semiparametric | — |
| [2402.00054v1, Predicting loss-of-function impact of genetic mutations: a machine learning approach](https://arxiv.org/abs/2402.00054v1), q-bio.GN | arxiv_bib | 28 | keene1995log, sorzano2014survey, tripathi2020genetic, bmj2020correlation, scikit-learn-feature-selection | scikit-learn-feature-selection |
| [2402.03353v1, Tweet Influence on Market Trends: Analyzing the Impact of Social Media Sentiment on Biotech Stocks](https://arxiv.org/abs/2402.03353v1), q-fin.ST | arxiv_pdf | 3 | ref-001, ref-003, ref-002 | — |

Sampling used one `random.Random(20261222)` instance and `rng.sample(entries, min(5, len(entries)))` over ordered extracted bibliography lists in table order. The duplicate test compares NFKC-normalized casefolded titles with non-word characters removed, casefolded DOI, and version-stripped arXiv identifiers against existing public benchmark citations and earlier retained references. The genomics sample `scikit-learn-feature-selection` was removed by the mechanical duplicate check. The finance PDF returned three bibliography entries. No duplicate or unavailable slots were replaced. The locked cohort contains 27 entries from six papers and its pre-verification input JSONL SHA-256 is `f75258edfd950e92f014edd5baa19657c6efcde22cce5866610348b8e53f1983`.

Retained fields follow earlier holdouts: `ID`, `ENTRYTYPE`, `title`, `author`, `year`, `booktitle`, `journal`, `publisher`, `doi`, `eprint`, `archiveprefix`, `primaryclass`, `arxiv`, `url`, `volume`, `number`, `pages`, `isbn`, `edition`, `editor`, `_extraction_review`, and `_locator_ready` when present. Credentialed URLs are excluded and URL queries and fragments removed. The dataset excludes body text and raw source responses. Extracted bibliographic artifacts were kept without manual correction. The input cohort was locked before citation lookup.

To reproduce live capture using an equivalent frozen tree, split the locked input by paper in manifest order and run `scripts/capture_public_replay.py --input PAPER.jsonl --output RECORDED.jsonl --cache-dir CACHE_DIR` per shard, then join the recordings in manifest order. The actual pilot wrote each completed capture immediately and checked its offline replay. Capture failures and mismatches were retained in the recording if any occurred. New live retrieval may differ with source availability. Provisional negative labels reflect the provenance of the citations. The small convenience sample measures extraction and operational review burden across these papers; recall criteria cannot be assessed without independently adjudicated positive samples.

## Frozen baseline results

The recorded dataset `benchmarks/holdout_round5.jsonl` contains all 27 selected items from captures between 09:14:36 and 09:16:45 UTC on 2026-12-20. Its SHA-256 is `2eab9fbae584675cb1ffcd9a7aa620a795b47be070ef7c2b80b2fac7cdb9d540`. The independent frozen offline run evaluated 26 items with matching status, risk and source, with zero partial rows. One item was unreplayable due to missing source evidence and remains in the dataset with its observed live result and the replay failure recorded.

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/holdout_round5.jsonl --out-dir /tmp/citesieve-holdout-round5-offline
```

| Discipline | None | Low | Medium | High | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Natural language processing | 0 | 1 | 0 | 3 | 1 |
| Number theory | 0 | 1 | 0 | 0 | 4 |
| Cosmology | 2 | 3 | 0 | 0 | 0 |
| Statistics | 1 | 2 | 1 | 0 | 1 |
| Genomics | 1 | 0 | 2 | 0 | 1 |
| Quantitative finance | 0 | 1 | 0 | 2 | 0 |
| Total (all 27 live observations) | 4 | 8 | 3 | 5 | 7 |

The first-pass live status counts were OK 4, WARNING 6, ERROR 9, UNVERIFIED 4 and NOT_FOUND 4. Of the 26 evaluable rows, high-risk items were 5/26 (19.2%), high-or-medium items 8/26 (30.8%), and unknown items 6/26 (23.1%). The runner reports 22/26 (84.6%) requiring review. Twelve of the 27 inputs were flagged for extraction review. Source adapter errors were HTTP 429 (17), HTTP 503 (11), source_paused (7), upstream_error (6) and timeout (2). The offline run took 0.55 seconds (median 9.49 ms and p90 35.66 ms per evaluated reference).

The provisional-negative high-risk threshold is at most 2%. The evaluable cohort returned 19.2%, and one selected case lacks replayable evidence, so the applicable release checks did not pass. The dataset contains no positive labels and recall criteria remain untested.

The five high-risk observations were examined against public original source artifacts without modifying the locked inputs:

| Reference | Observed evidence |
| --- | --- |
| `2402.00075v1:Nakdan` | The inline bibliography explicitly supplies authors, an emphasized title `Nakdan: Professional Hebrew Diacritizer`, emphasized year 2020, month and an arXiv PDF link. The extractor placed the author list, title, year, month and link into the title field, leading to a title conflict with the correct arXiv record [2005.03312](https://arxiv.org/abs/2005.03312). |
| `2402.00075v1:Nakdimon` | The same inline bibliography pattern produced a title containing authors, date and arXiv URL. The document identifier [2105.05209](https://arxiv.org/abs/2105.05209) leads to the actual cited title `Restoring Hebrew Diacritics Without a Dictionary`. |
| `2402.00075v1:TavBERT` | The explicit title `Breaking Character: Are Subwords Good Enough for MRLs After All?` appeared partly in the extracted author field, and date/link text remained in the extracted title. Its cited identifier [2204.04748](https://arxiv.org/abs/2204.04748) resolves to the actual title. |
| `2402.03353v1:ref-001` | The extracted PDF block on page 54 starts with Ante (2023), `How Elon Musk’s Twitter Activity Moves Cryptocurrency Markets`, and continues through multiple subsequent references, including Dixon et al. (2016) with arXiv [1603.08604](https://arxiv.org/abs/1603.08604). The combined entry uses the first title and the later arXiv identifier. |
| `2402.03353v1:ref-002` | The PDF block starts with `Implications of ‘Short Squeezes’ on Financial Market Efficiency` and continues through later citations, including Katsafados et al. (2023), `Twitter sentiment and stock market: a COVID-19 analysis`, DOI [10.1108/jes-09-2022-0486](https://doi.org/10.1108/jes-09-2022-0486). The combined fields produced the identifier-title conflict. |

The unreplayable genomics item `sorzano2014survey` comes from a BibTeX `@misc` entry in `references.bib`, lines 13–15. Its sole bibliographic field is `note`, containing the authors, title `A survey of dimensionality reduction techniques`, March 2014 and [arXiv:1403.2877](https://arxiv.org/abs/1403.2877). The frozen parser preserves the note but does not extract its fields, and the pilot's entry-field allowlist omits notes. Consequently the locked row contains only `ID` and `ENTRYTYPE`, no lookup was attempted, and offline replay reported `missing_source_evidence`. The full original source archive confirms no cross-reference or inherited fields for this entry. The original locked sample was retained.

Three medium-risk items also require review. For `tsiatis2006semiparametric`, a same-title Crossref candidate lists Konstantinos Fokianos (2007) and may be a book review. `tripathi2020genetic` returned a source with substantially different authorship. `bmj2020correlation` had a similar title but uncertain author identity. These are independent observations, with no targeted reruns or changes to the recorded sample.
