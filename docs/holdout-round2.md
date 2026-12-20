# Second independent public-paper holdout pilot

## Protocol and frozen algorithm

On 2026-12-19 at 16:01:28 UTC, the then-current source and scripts were copied to an isolated temporary directory before sampling or verification. The aggregate SHA-256 of the sorted per-file SHA-256 list of `src/citesieve` and `scripts` Python files in that copy was `5b1682ec07d193a31fd76cd02c1e3529b8287c8d2f7a78438831ea1da5721056`. This snapshot predates the conference corroboration rule. The parser and first-pass verifier were frozen together. All live captures and baseline offline equality checks used that snapshot. The recording includes normalized responses from the public sources.

Three more version-pinned arXiv papers were chosen by convenience without overlap in paper IDs with the original 206-reference dataset or the first holdout. These are distinct public papers across three fields. One discipline label was corrected after locking the inputs when the public title was checked: 1811.04354v1 is NLP, initially provisionally labelled chemistry. No sample was replaced or changed as a result.

| Paper | Discipline | Extractor | Bibliography entries | Sampled IDs | Duplicates removed |
| --- | --- | --- | ---: | --- | ---: |
| [1801.01204v1, Predicting Chronic Disease Hospitalizations from Electronic Health Records: An Interpretable Classification Approach](https://arxiv.org/abs/1801.01204v1) | Biomedical informatics | arxiv_bbl | 55 | bishop2006pattern, MassHealthCost, yach2004global, icd9 | 0 |
| [1801.01213v1, Nucleon Effective Masses in Neutron-Rich Matter](https://arxiv.org/abs/1801.01213v1) | Nuclear physics | arxiv_bbl | 426 | ZhangZ16b, DBHF, grange:1989, Wir88 | 0 |
| [1811.04354v1, Multi-labeled Relation Extraction with Attentive Capsule Network](https://arxiv.org/abs/1811.04354v1) | NLP | arxiv_bbl | 35 | lin2016neural, zhu2017relation, kingma2014adam, xu2016improved | 1 |

Use one `random.Random(42)` instance and `rng.sample(entries, min(4, len(entries)))` over the ordered `fetch_arxiv_paper(id)['entries']` lists in table order. After sampling, remove entries with exact NFKC/casefold titles (non-word characters stripped) or casefolded DOI or version-stripped arXiv identifier matching a reference already in `real_public_recorded.jsonl`, `real_public_additional.jsonl`, `holdout_public.jsonl`, or an earlier retained sample. Do not replace duplicates. The NLP entry `xu2016improved` was removed by this mechanical check, leaving 11 references. This method can miss variant citations and may falsely equate malformed extracted titles. The SHA-256 of the locked pre-verification JSONL input was `eb72e953900d312f5051c857b5651fc7c852d84426ff9dc645b10894df1f1b13` (uses initial discipline label; fields unchanged apart from its subsequent correction).

Retained fields are `ID`, `ENTRYTYPE`, `title`, `author`, `year`, `booktitle`, `journal`, `publisher`, `doi`, `eprint`, `archiveprefix`, `primaryclass`, `arxiv`, `url`, `volume`, `number`, `pages`, `isbn`, `edition`, `editor`, `_extraction_review`. URL queries and fragments were removed, and credentialed URLs excluded. No body text, abstracts or raw response bodies are retained. Parsed errors are retained, even when bibliographic fields clearly contain truncated titles or year-only titles. The original citations were not manually corrected before verification.

To reproduce capture with an equivalent public source tree, split the locked input by paper in the manifest order. Each capture process runs separately, sharing only a public metadata cache and having its own source coordinator. Verify the snapshot equality of source, status and risk during capture before joining rows.

```bash
python - <<'PYTHON'
import json
from pathlib import Path
rows = [json.loads(line) for line in Path("benchmarks/holdout_round2.jsonl").read_text().splitlines()]
fields = ("id", "paper", "discipline", "category", "source_kind", "label", "entry")
for i, paper in enumerate(dict.fromkeys(row["paper"] for row in rows)):
    with Path(f"paper{i}.jsonl").open("w", encoding="utf-8") as out:
        for row in rows:
            if row["paper"] == paper:
                print(json.dumps({k: row[k] for k in fields}, ensure_ascii=False), file=out)
PYTHON
for i in 0 1 2; do
  PYTHONPATH=src python scripts/capture_public_replay.py \
    --input "paper${i}.jsonl" --output "recorded${i}.jsonl" \
    --cache-dir /tmp/citesieve-holdout-round2-cache &
done
wait
cat recorded0.jsonl recorded1.jsonl recorded2.jsonl > holdout_round2.jsonl
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset holdout_round2.jsonl --out-dir /tmp/citesieve-holdout-round2-offline
```

The reference labels are provisionally negative by provenance. The small convenience sample has only three source papers, all published to arXiv in 2018. The pilot records operational review burden and extraction failures, and cannot establish population false-positive rates or independently adjudicate every citation. Recorded source availability and extraction artifacts influence these outcomes.

## Baseline observations

The full 11-reference capture is in `benchmarks/holdout_round2.jsonl`. All rows were evaluated by offline replay of the frozen baseline with matching source, status and risk; zero partial or unreplayable rows. The final dataset also contains the corrected NLP discipline label. The three live capture shards finished before 16:02:38 UTC. To rerun on the current code, use:

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/holdout_round2.jsonl --out-dir /tmp/citesieve-holdout-round2-offline
```

| Discipline | None | Low | Medium | High | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Biomedical informatics | 1 | 1 | 1 | 0 | 1 |
| Nuclear physics | 0 | 0 | 0 | 0 | 4 |
| NLP | 0 | 0 | 0 | 0 | 3 |
| Total | 1 | 1 | 1 | 0 | 8 |

First-pass status counts are OK 1, WARNING 1, ERROR 1, NOT_FOUND 5 and UNVERIFIED 3. The high-warning count is 0/11, high-or-medium count 1/11 (9.1%), and unknown count 8/11 (72.7%). Adapter errors were HTTP 429 (14), source_paused (8), upstream_error (3) and timeout (3). The one medium-risk input is the ICD-9 reference; a Crossref candidate has a similar title and a different year (1992 compared with the citation's 1999), so this match requires human adjudication.

Five input records have `_extraction_review=true`. One is the biomedical bibliography key `bishop2006pattern`, for which the extracted title is `Springer`; the other four are from the nuclear physics paper and have journal/locator strings in the title field. The three NLP entries have year-only titles and `_extraction_review=false`. These extraction artifacts contribute to the 8 unknown results and expose cases where the extraction flag may be incomplete. They were retained throughout the capture. The pilot has limited coverage of the planned multi-source conference matching rule because those three NLP references already have malformed extracted titles.


## Targeted re-extraction

The original 11 rows remain unchanged. The NLP bibliography separates authors, year, title and venue with LaTeX `\newblock` commands. After fixing this layout, a new public lookup for the same three keys matched two references without warnings and left a venue difference for `zhu2017relation`. These three checks used a shared metadata cache and were performed after diagnosis. They are regression tests. The four nuclear physics source citations omit the article titles, so a lookup using journal, volume and page would require separate validation.

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/nlp_recheck.jsonl --out-dir tmp/nlp-recheck
```

## Titleless nuclear physics references

A targeted recheck on 2026-12-20 used the same four keys from [arXiv 1801.01213v1](https://arxiv.org/abs/1801.01213v1). The original holdout remains frozen. The new parser keeps an empty title and separates journal, volume, first page or article number, year and authors. The separate recording in `benchmarks/locator_recheck.jsonl` uses public Crossref metadata and a shared cache. These four cases were used to develop the rule and cannot estimate out-of-sample accuracy.

| Reference | Submitted | Crossref candidate | Manual check |
| --- | --- | --- | --- |
| Wir88 | 38, 1010 | [1010–1037](https://doi.org/10.1103/physrevc.38.1010) | Confirm title |
| grange:1989 | 40, 1040 | [1040–1060](https://doi.org/10.1103/physrevc.40.1040) | Confirm title |
| ZhangZ16b | 94, 034326 | [064326](https://doi.org/10.1103/physrevc.94.064326) | Different article number |
| DBHF | 26, 173001 | [1730001](https://doi.org/10.1142/s0218301317300016) | Different number and uncertain author expansion for Z.Y. Ma vs Zhongyu Ma |

All four retain `UNVERIFIED` status and unknown risk. Candidate metadata stays separate from verified fields and automatic changes. The full paper passed local input validation with 426 entries, 215 eligible for locator search and 425 flagged for extraction review. Four repeated keys generated warnings. Ambiguous keys remain disconnected from claim contexts. The online recheck covered only the four rows above.

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/locator_recheck.jsonl --out-dir tmp/locator-recheck
```
