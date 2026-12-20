# Independent public-paper holdout pilot (2026-12-19)

## Sampling

Three older, version-pinned arXiv papers outside `benchmarks/papers_5disciplines.json` were selected by convenience, spanning machine learning, computational wave physics and systems security. An initial choice, [Observation of Gravitational Waves from a Binary Black Hole Merger](https://arxiv.org/abs/1602.03837v1), yielded zero entries through the PDF extractor. Before any reference verification, that paper was dropped, the subject of 1801.01206v1 was corrected from the original tentative systems-security label, and Spectre was added. The table lists the final papers in sampling order.

| arXiv paper | Discipline | Source | Extracted | Sampled | Duplicates removed |
| --- | --- | --- | ---: | ---: | ---: |
| [1806.07366v1, Neural Ordinary Differential Equations](https://arxiv.org/abs/1806.07366v1) | math_ml | arxiv_bbl | 50 | 5 | 0 |
| [1801.01206v1, Radial basis function collocation method for decoupled fractional Laplacian wave equations](https://arxiv.org/abs/1801.01206v1) | physics | arxiv_bbl | 27 | 5 | 0 |
| [1801.01203v1, Spectre Attacks: Exploiting Speculative Execution](https://arxiv.org/abs/1801.01203v1) | systems_security | arxiv_bbl | 38 | 5 | 0 |

One `random.Random(42)` instance sampled five from each `fetch_arxiv_paper(id)['entries']` list in the table's order, without filtering by verification results. Duplicate detection used exact NFKC/casefold titles with non-word characters removed, casefolded DOIs and version-stripped `entry_arxiv_id`, against the 206 entries of `real_public_recorded.jsonl` plus `real_public_additional.jsonl` and earlier sampled references. No duplicates matched. This detects exact keys and identifiers but may miss variant citations or extraction defects. The input was locked before capture with SHA-256 `9fe7cc9038954f22d4c1cfefa86a2a9fc3fd706613739445afa7a47c843e6189` (JSONL serialized with `benchmark_runner.write_jsonl`).

The retained bibliography fields were `ID`, `ENTRYTYPE`, `title`, `author`, `year`, `booktitle`, `journal`, `publisher`, `doi`, `eprint`, `archiveprefix`, `primaryclass`, `arxiv`, `url`, `volume`, `number`, `pages`, `isbn`, `edition`, `editor`, `_extraction_review`. URL queries, fragments and credentials were stripped. Public reference titles and author names are retained as bibliographic evidence. No paper body or abstracts are included. Extraction defects were retained even when clearly visible, including references in which an entire citation has landed in the title field.

## Capture and interpretation

The pilot uses first-pass verification and the adapter recorder's replay equality check (source, status and risk). Paper membership is fixed before recording. All reference labels are provisionally negative because they came from public papers, with no independent adjudication of citation validity. Consequently warning rates estimate triage burden on the sampled inputs. The tiny, convenience-selected sample, failed initial extraction, reference-level clustering and snapshot of source availability limit generalization. This experiment is unsuitable for estimating population false-positive rates or making release claims.

The original serial capture was stopped for elapsed time after two completed checks. Three processes were then started, one per paper, with the same locked inputs and metadata cache, so existing metadata successes can be reused. Each process has its own source coordinator and can observe different source pauses. The sampled identifiers are fixed across both attempts.

To reproduce the online capture from the locked input, run the following from the project root (substitute the actual Python executable for `python`). `paper0.jsonl` through `paper2.jsonl` are the three slices of the locked input, ordered as above.

```bash
python - <<'PYTHON'
import json
from pathlib import Path
rows = [json.loads(s) for s in Path("benchmarks/holdout_public.jsonl").read_text().splitlines()]
keys = ("id", "paper", "discipline", "category", "source_kind", "label", "entry")
for i in range(3):
    with Path(f"paper{i}.jsonl").open("w", encoding="utf-8") as f:
        for row in rows[i*5:i*5+5]:
            print(json.dumps({k: row[k] for k in keys}, ensure_ascii=False), file=f)
PYTHON
for i in 0 1 2; do
  PYTHONPATH=src python scripts/capture_public_replay.py \
    --input "paper${i}.jsonl" --output "recorded${i}.jsonl" \
    --cache-dir /tmp/citesieve-holdout-cache &
done
wait
cat recorded0.jsonl recorded1.jsonl recorded2.jsonl > holdout_public.jsonl
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset holdout_public.jsonl --out-dir /tmp/citesieve-holdout-offline
```

Capture files must exist for all three papers, with the original 15 IDs present exactly once and successful adapter replay equality checks. The 1/15 high-risk result exceeds the 2% threshold. The original pilot fails the strict gate.

## Observations

The full 15-row adapter recording is in `benchmarks/holdout_public.jsonl`. The capture equality checks succeeded for all rows, and a second offline replay confirmed all 15 as evaluated with matching source, status and risk. Run the bundled snapshot offline with the following command.

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/holdout_public.jsonl --out-dir /tmp/citesieve-holdout-offline
```

| Discipline | None | Low | Medium | High | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Machine learning | 3 | 0 | 0 | 0 | 2 |
| Wave physics | 0 | 0 | 0 | 1 | 4 |
| Systems security | 0 | 2 | 0 | 0 | 3 |
| Total | 3 | 2 | 0 | 1 | 9 |

There were 3 OK, 2 WARNING, 1 ERROR, 3 NOT_FOUND and 6 UNVERIFIED statuses. The high/medium first-pass warning rate is 1/15 (6.7%) and the unknown rate is 9/15 (60%). The recorded adapter errors total 13 HTTP 429, 8 source-paused, 3 upstream-error and 2 timeout events. The capture reflects source availability at recording time.

The high-risk item, `1801.01206v1:dipierro2014nonlocal`, contains author names and the arXiv identifier embedded in the extracted title, with `_extraction_review=false`. The captured arXiv record for [1407.3313](https://arxiv.org/abs/1407.3313) and its three versions match the intended work's title and authors. All five records from the wave-equations paper exhibit the same broad extraction issue of entire references in the title field. This case demonstrates a false alarm caused by malformed extracted bibliography fields. No algorithm or prior benchmark data was changed for this pilot.


## Follow-up after the pilot

The original 15 inputs and their observed outcomes remain frozen. A discarded Crossref candidate used a bare URL as its title. The query string was removed and all 15 outcomes were checked again.

The Elsevier numeric bibliography parser was updated after observing the wave physics failures. The same public source archive yielded 27 entries. Three uncertain extractions were marked for review. A separate capture of the five previously sampled keys now matches four journal articles through Crossref. The arXiv preprint matches the intended work and carries a low-risk warning because its submitted reference lacks a year. These five targeted checks include cache reuse and new source calls. They are regression cases and cannot provide an independent accuracy estimate.

```bash
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --dataset benchmarks/physics_recheck.jsonl --out-dir tmp/physics-recheck
```
