# Third independent public-paper holdout pilot

## Protocol and frozen algorithm

The source and scripts were copied to `/tmp/cs10hold` on 2026-12-20 at 08:39:37 UTC, before paper selection and lookup. The aggregate SHA-256 of the sorted per-file Python SHA-256 list under `src/citesieve` and `scripts` is `2cd2bc1911547a811f6312ca10cadc9a643a72a81405907349bc21a07e19847d`. All 63 packaged files in the frozen `src/citesieve` tree were byte-identical to the previously installed preview wheel in `/tmp/csaudit`; the only additional source-tree file was `web/.gitkeep`. The parser and first-pass verifier used this frozen code. All 15 live results were checked immediately against offline replay of the same source responses. API credentials and optional contact-email environment variables were unset. Public source lookups used their normal timeout and source-coordinator settings. Two separate processes captured the first two nonempty shards concurrently, followed by the final shard, sharing a metadata cache.

Five version-pinned arXiv papers were fixed before any bibliography was extracted. Their paper IDs do not overlap any of the earlier public benchmark inputs. The initial discipline for 2003.06961v1 was provisionally public health, then corrected to statistics after the public abstract page title was checked. Its bibliography selection and fields were retained.

| Paper | Discipline | Extractor | Extracted references | Sampled IDs |
| --- | --- | --- | ---: | --- |
| [1706.03762v1, Attention Is All You Need](https://arxiv.org/abs/1706.03762v1) | Machine learning | arxiv_bbl | 36 | xception2016, DBLP:journals/corr/ZhouCWLX16, gruEval14, Kuchaiev2017Factorization, decomposableAttnModel |
| [1602.03837v1, Observation of Gravitational Waves from a Binary Black Hole Merger](https://arxiv.org/abs/1602.03837v1) | Astrophysics | arxiv_pdf | 0 | Extraction produced no bibliography entries |
| [math/0404188v1, The primes contain arbitrarily long arithmetic progressions](https://arxiv.org/abs/math/0404188v1) | Mathematics | arxiv_bbl | 38 | van-der-corput, green-reg, gowers-4, varnavides, heath-brown2 |
| [2003.06961v1, Online detection of local abrupt changes in high-dimensional Gaussian graphical models](https://arxiv.org/abs/2003.06961v1) | Statistics | arxiv_bbl | 37 | atchade2017scalable, galambos1972distribution, stock2006forecasting, avanesov2018change, keshavarz2018sequential |
| [q-bio/0506021v1, Evidence for abundant transcription of non-coding regions in the Saccharomyces cerevisiae genome](https://arxiv.org/abs/q-bio/0506021v1) | Quantitative biology | arxiv_pdf | 0 | Extraction produced no bibliography entries |

Both unsuccessful extraction attempts returned PDF bytes from the e-print endpoint. The matching version-pinned PDF downloads had identical hashes to their respective e-print responses. LIGO returned a 16-page PDF and the biology paper a 19-page PDF. Those papers remain in the manifest with zero extracted references, and no substitute papers were sampled.

Sampling uses one `random.Random(20261220)` instance and `rng.sample(entries, min(5, len(entries)))` over the ordered extracted bibliographies in table order. A mechanical duplicate check compares NFKC-normalized casefolded titles with non-word characters removed, casefolded DOI, and version-stripped arXiv identifiers against the existing public benchmark entries and earlier retained references. No sampled references were removed by that check. The planned cohort of up to 25 references yielded 15 from three papers. The locked pre-verification JSONL SHA-256 was `80064d131c80886b0e8b7a82f757008595f3a7547c800c50e02adaad5496bf01`, including the initial discipline label. The final recorded dataset SHA-256 is `a631294d5aab73b31d4c26fb7ebf8f0c064ce18b51ef7419e06464056bd1a4f1`.

Retained fields are `ID`, `ENTRYTYPE`, `title`, `author`, `year`, `booktitle`, `journal`, `publisher`, `doi`, `eprint`, `archiveprefix`, `primaryclass`, `arxiv`, `url`, `volume`, `number`, `pages`, `isbn`, `edition`, `editor`, `_extraction_review`, and `_locator_ready`, when present. Credentialed URLs were excluded, and URL queries and fragments removed. The snapshot contains public bibliographic metadata and normalized lookup candidates. Original extracted fields and failed lookups remain in the dataset.

To reproduce a live recording with an equivalent frozen source tree, split the locked input by paper in manifest order. Capture each nonempty shard using `scripts/capture_public_replay.py --input PAPER.jsonl --output RECORDED.jsonl --cache-dir CACHE_DIR`, then combine recordings in manifest order. This pilot also wrote each completed row immediately and checked its offline replay before continuing, so capture failures could have been retained. All captures completed successfully. The provisional negative labels reflect citation provenance. The sample supports an operational review-burden assessment. It has no independently adjudicated positive cases, and the failed PDF extractions limit discipline coverage.

## Baseline observations

`benchmarks/holdout_round3.jsonl` contains the 15 completed captures from 08:41:04 to 08:42:24 UTC on 2026-12-20. The frozen baseline offline pass evaluated all 15 rows with matching source, status and risk, with zero partial or unreplayable rows. For the offline pass, use:

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/holdout_round3.jsonl --out-dir /tmp/citesieve-holdout-round3-offline
```

| Discipline | None | Low | Medium | High | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Machine learning | 2 | 2 | 0 | 0 | 1 |
| Mathematics | 0 | 1 | 0 | 0 | 4 |
| Statistics | 3 | 0 | 1 | 0 | 1 |
| Total | 5 | 3 | 1 | 0 | 6 |

First-pass status counts were OK 5, WARNING 3, ERROR 1, NOT_FOUND 4 and UNVERIFIED 2. High-priority results were 0/15, high-or-medium results 1/15 (6.7%), and unknown results 6/15 (40.0%). Source adapter errors consisted of HTTP 429 (11), HTTP 503 (8), source_paused (5), and upstream_error (3). The replay took 0.24 seconds in the observed environment (median 8.73 ms per reference, p90 42.01 ms). These are offline timings using captured metadata.

The four extracted references flagged `_extraction_review=true` were all from the mathematics paper. The extracted titles for `van-der-corput`, `green-reg`, `gowers-4`, and `heath-brown2` include fragments of the journal, author or full citation, and all four returned unknown risk. This identifies additional extraction layouts for future study. The only medium-risk result was `avanesov2018change` from the statistics paper, where the selected Crossref candidate had an author mismatch. The recorded input author string is `V. Avanesov, N. Buzun and others`, and the public candidate for the exact title lists Valeriy Avanesov and Nazar Buzun ([Crossref DOI 10.1214/18-ejs1484](https://doi.org/10.1214/18-ejs1484)). This suggests a name-list interpretation issue requiring human confirmation. No references were manually corrected in this pilot.
