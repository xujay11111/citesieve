# CiteGuard Cross-Discipline Public Benchmarks

CiteGuard evaluates hallucination detection and false-positive control transparently across **both adversarial fabrications and uncurated real multi-discipline papers**, with **zero `OK`-prefilter circularity**.

## Design Principles

1. **No selection bias**: Real-paper collection (`--mode collect`) samples references deterministically (`random.Random(seed)`) from raw arXiv `.bib`/`.bbl`/`.pdf` bibliographies **before** running verification — never filtering out difficult, web/software, or non-`OK` entries.
2. **Hard adversarial stress-testing**: `benchmarks/adversarial_hallucinations.jsonl` contains **100 labeled positive cases** across 6 realistic LLM hallucination & integrity failure modes spanning NLP/LLM, CV/Multimodal, Robotics, Systems, Security, BioMed, Materials, and Physics:

| Category | Count | Target Failure Mode | Expected Minimum Risk |
| --- | ---: | --- | --- |
| `realistic_fabrication` | 18 | Plausible fake titles containing CS/AI keywords (`module`, `framework`, `platform`, `engine`, `protocol`, `toolkit`) | `high` |
| `real_author_fake_sequel` | 18 | Famous real authors paired with plausible invented sequels | `high` |
| `partial_coauthor_swap` | 16 | Real papers keeping 1st/last authors intact while replacing 1–2 middle coauthors | `medium` |
| `subtle_title_corruption` | 16 | Negation/antonym flips (`with`↔`without`, `unsupervised`↔`supervised`, `is`↔`is not`) & model/number swaps (`16x16`↔`32x32`, `GPT-4`↔`GPT-4V`) | `medium` / `high` |
| `fake_or_hijacked_identifier` | 16 | Nonexistent arXiv/DOI IDs + real DOIs/arXiv IDs hijacked onto different titles | `high` |
| `retracted_paper` | 16 | Publications flagged `retracted=True` in Crossref `update-to` or OpenAlex `is_retracted` | `high` |

3. **Full-pipeline verification**: Offline replay runs the real `verify_reference` + `compare_entry` + `assess_risk` pipeline while mocking only external network adapters from each case's snapshot.

## Target Release Exit Criteria

- `Recall@retracted`: **100.0%** (zero missed retractions)
- `Recall@fake_or_hijacked_identifier`: **≥ 95.0%**
- `Recall@(high+medium)` across all 100 adversarial cases: **≥ 95.0%**
- `FPR@high` on real multi-discipline paper snapshots: **≤ 2.0%**

## Usage

### 1. Fast Offline Evaluation (`< 5s`, zero network)

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode offline \
  --dataset benchmarks/adversarial_hallucinations.jsonl \
  --out-dir tmp/bench-offline
```

Pass `--strict` to exit with status code `1` whenever any release exit criterion fails (useful for CI gates).

To combine the 100 adversarial positives with a collected real-paper snapshot for joint Recall + FPR + Triage Burden evaluation:

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode offline \
  --dataset benchmarks/adversarial_hallucinations.jsonl \
  --real-snapshot tmp/bench-collect/real_snapshot.jsonl \
  --out-dir tmp/bench-combined
```

### 2. Collect Real Cross-Discipline Paper Benchmark (`--mode collect`)

Create a JSON paper list (covering CV/Multimodal, NLP/LLM, Robotics/Embodied, Systems/Security, and BioMed/Physics/Math):

```json
[
  {"arxiv_id": "2612.13684v1", "discipline": "nlp_llm"},
  {"arxiv_id": "2401.12345v1", "discipline": "cv_multimodal"}
]
```

Run live collection (saves `real_results.jsonl`, replayable `real_snapshot.jsonl`, and `summary.md`):

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode collect \
  --papers-spec papers.json \
  --per-paper 25 \
  --workers 4 \
  --out-dir tmp/bench-collect
```

### 3. Live Dataset Evaluation (`--mode live`)

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode live \
  --dataset my_labeled_refs.jsonl \
  --workers 4 \
  --out-dir tmp/bench-live
```
