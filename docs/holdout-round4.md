# Fourth independent public-paper holdout pilot

## Pre-registration and frozen implementation

On 2026-12-20 at 09:04:53 UTC, the previously built stage-four audit wheel and the then-current benchmark scripts were copied to `/tmp/cs11hold` before paper selection and citation verification. The wheel SHA-256 is `87e6ca3ae65949ad03ba93586d016d02ddf86c38b3d45e781231beaa0ebae0bd`. The aggregate SHA-256 of the sorted per-file Python SHA-256 list of the extracted `src/citesieve` package and `scripts` is `61357dbe3ca145a014f9727401eb4a2b24ed2523f7d3ae31691794b112cf9b70`. The frozen package was used for both extraction and verification. The live captures and offline checks use normalized public source records. Optional API-key and contact-email environment variables were unset. Capture processes shared the public metadata cache from round three and used the normal source coordinator and adapter timeouts.

Paper selection was determined by taking the first `Abstract` link in each of six public arXiv category listings for January 2024 (`https://arxiv.org/list/CATEGORY/2024-01?skip=0&show=25`) and pinning version 1. The six categories were chosen for disciplinary coverage and the paper IDs were written to the manifest before extraction. None overlaps a paper in the earlier public bibliography benchmarks.

| Paper and category | Extractor | Bibliography entries | Sampled IDs |
| --- | --- | ---: | --- |
| [2401.00095v1, Automatic Essay Scoring in a Brazilian Scenario](https://arxiv.org/abs/2401.00095v1), cs.CL | arxiv_bib | 10 | ke2019automated, marinho-et-al-21, amorim-veloso-2017-multi, hinton2012improving, tashu2022deep |
| [2401.00181v1, On the existence of Minkowski units](https://arxiv.org/abs/2401.00181v1), math.NT | arxiv_bbl | 19 | GrasMunnier2, Yakovlev1, Gras, BouzzaouiLim, Movahhedi |
| [2401.00204v1, Electromagnetic Radiation from Binary Stars Mediated by Ultralight Scalar](https://arxiv.org/abs/2401.00204v1), astro-ph.CO | arxiv_bib | 20 | Weisberg_2016, PhysRevD.108.083018, PhysRevD.53.5723, PhysRevD.102.023005, Huang:2018pbu |
| [2401.00097v1, Recursive identification with regularization and on-line hyperparameters estimation](https://arxiv.org/abs/2401.00097v1), stat.ME | arxiv_bbl | 17 | Carli17, Chen12, Romeres16, Ljung83, LandauSpringer11 |
| [2401.02789v1, Large Language Models in Plant Biology](https://arxiv.org/abs/2401.02789v1), q-bio.GN | arxiv_pdf | 59 | ref-002, ref-041, ref-057, ref-026, ref-033 |
| [2401.03393v1, Modelling and Predicting the Conditional Variance of Bitcoin Daily Returns: Comparsion of Markov Switching GARCH and SV Models](https://arxiv.org/abs/2401.03393v1), q-fin.ST | arxiv_pdf | 2 | ref-002, ref-001 |

Use a single `random.Random(20261221)` instance and `rng.sample(entries, min(5, len(entries)))` over the ordered extracted bibliography lists in table order. A mechanical duplicate check compares NFKC-normalized casefolded titles with non-word characters removed, casefolded DOI, and version-stripped arXiv identifiers against the existing public benchmarks and earlier retained references. No sampled references were removed by that check. The finance PDF extractor returned two entries, so the locked input contains 27 references from six papers and no additional references were sampled. The SHA-256 of the locked pre-verification input JSONL is `a157a3136a12c109edff9dd384dc9351797457fec93167fd7b18220f042f6fc1`.

Retained entry fields follow round three: `ID`, `ENTRYTYPE`, `title`, `author`, `year`, `booktitle`, `journal`, `publisher`, `doi`, `eprint`, `archiveprefix`, `primaryclass`, `arxiv`, `url`, `volume`, `number`, `pages`, `isbn`, `edition`, `editor`, `_extraction_review` and `_locator_ready`, when present. Credentialed URLs were excluded and URL queries/fragments removed. Body text and raw response bodies were excluded. The extracted bibliography fields were preserved without manual correction and the sample was fixed before citation lookups.

The recording runs paper shards in manifest order, at most three separate processes concurrently. Each completed row is immediately written and compared to offline replay. A public capture error or replay mismatch is retained with its recorded input for diagnosis. To repeat the recording on an equivalent frozen tree, split the locked input into its six paper shards and run `scripts/capture_public_replay.py --input PAPER.jsonl --output RECORDED.jsonl --cache-dir CACHE_DIR` for each; join recordings in manifest order. Adapter availability, source data and timing can differ in a new live run. The public-provenance labels are provisional negatives. This convenience cohort measures extraction and operational review burden across the selected papers. It contains no independently adjudicated positive cases.

## Frozen baseline results

The recorded dataset `benchmarks/holdout_round4.jsonl` contains 27 captures completed between 09:06:44 and 09:08:43 UTC on 2026-12-20. Its SHA-256 is `9592c7023f4aa265ec5fd9079d8ec0980a1367bf3343f507e390219ee43c24e6`. Each row replayed from its recorded sources using the frozen implementation, with matching status, risk, source and locator evidence when present. There were 27 evaluated rows, zero partial or unreplayable rows, and zero capture/replay mismatches.

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/holdout_round4.jsonl --out-dir /tmp/citesieve-holdout-round4-offline
```

| Discipline | None | Low | Medium | High | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Natural language processing | 4 | 0 | 0 | 0 | 1 |
| Number theory | 0 | 3 | 2 | 0 | 0 |
| Cosmology | 4 | 1 | 0 | 0 | 0 |
| Statistics | 2 | 0 | 1 | 0 | 2 |
| Genomics | 1 | 4 | 0 | 0 | 0 |
| Quantitative finance | 0 | 1 | 0 | 1 | 0 |
| Total | 11 | 9 | 3 | 1 | 3 |

The first-pass status counts were OK 11, WARNING 9, UNVERIFIED 3, NOT_FOUND 2 and ERROR 2. High-risk items were 1/27 (3.7%), high-or-medium items 4/27 (14.8%), unknown items 3/27 (11.1%), and the runner reported 17/27 (63.0%) references requiring review. Seven entries were flagged for extraction review, all sampled from the two PDF inputs. Source adapter errors were HTTP 429 (15), HTTP 503 (12), source_paused (7), upstream_error (5), and timeout (1). The offline run took 0.52 seconds (median 16.77 ms and p90 34.57 ms per reference).

The stage-four high-risk threshold for provisional-negative labels is at most 2%. This sample yielded 3.7%, so the applicable release gate did not pass. The sample contains no positive labels and its recall criteria remain untested. The four elevated results are preserved for further diagnosis and human adjudication:

| Reference | Risk and observed evidence |
| --- | --- |
| `2401.03393v1:ref-001` | High. The extraction supplied the title `IGARCH models and structural breaks` with DOI `10.2139/ssrn.2832099`. Crossref returns [A First Econometric Analysis of the CRIX Family](https://doi.org/10.2139/ssrn.2832099), with four authors and publication year 2016. Inspection of the original version-pinned PDF and its frozen extracted block confirmed that page 30 contains the Caporale et al. (2003) title, the Casals et al. (2018) book and the separate Chen et al. (2016) CRIX reference with the SSRN DOI. The extractor merged these into one block. This high-risk result is an extraction error. |
| `2401.00097v1:Ljung83` | Medium. The extracted citation specifies Ljung and Söderström, 1983, MIT Press. A Crossref candidate with the same title lists F.A.G. Dumortier, 1985 ([DOI 10.1016/0005-1098(85)90088-3](https://doi.org/10.1016/0005-1098(85)90088-3)). It may be a review of the book. |
| `2401.00181v1:Yakovlev1` | Medium. The cited work has a nearly identical title in search results with embedded HTML formatting around the letter p. The author match is uncertain. |
| `2401.00181v1:Movahhedi` | Medium. A nearly identical French title appears in search results with embedded HTML formatting around the letter p. The author match is uncertain. |

The genomics PDF also supplied several titles with the venue and locator text appended. The finance extraction produced two blocks spanning many citations on pages 30 and 31, and the blocks were retained. This fourth-round recording establishes the observed independent baseline before any investigation-driven fixes to the parser or matching rules.
