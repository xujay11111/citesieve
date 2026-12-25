# CiteSieve Cross-Discipline Public Benchmarks

[Round four and five validation, targeted rechecks and unresolved cases](../docs/stage4-validation.md)

CiteSieve evaluates hallucination detection and false-positive control transparently across **both adversarial fabrications and uncurated real multi-discipline papers**, with **zero `OK`-prefilter circularity**.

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

3. **Expanded adversarial blind-spot suite (`benchmarks/adversarial_v2.jsonl`)**: Adds **30 labeled positive cases** targeting hard edge cases and noisy API conditions not covered by the original 100-case set:

| Category | Count | Target Failure Mode | Expected Minimum Risk |
| --- | ---: | --- | --- |
| `short_title_fabricated_authors` | 3 | Short titles (≤3 words) with 100% fabricated authors and no DOI | `medium` |
| `fabricated_proceedings_editors` | 3 | `@proceedings` with 100% fabricated `editor` lists (`EDITOR_MISMATCH`) | `medium` |
| `single_coauthor_swap_4` | 3 | 1-of-4 (25%) coauthor swaps with non-fuzzy fake surnames | `medium` |
| `hyphenated_prefix_corruption` | 4 | Hyphenated/prefix polarity flips (`Self-Supervised`↔`Supervised`, `Sub-Linear`↔`Linear`, `Unidirectional`↔`Bidirectional`, `Semi-Supervised`↔`Supervised`) | `medium` |
| `extreme_year_fabrication` | 3 | Verified articles/proceedings with extreme year errors (`abs(year_diff) >= 5`) | `medium` |
| `fabricated_book` | 3 | Fabricated `@book` entries checked and missing across Open Library and scholarly registries | `medium` |
| `dead_github_software_url` | 3 | Dead/404 GitHub software repository URLs | `medium` |
| `cjk_non_latin_corruption` | 4 | CJK title polarity/antonym flips, 100% fabricated CJK authors, and fabricated CJK papers | `medium` / `high` |
| `noisy_api_real_world` | 4 | Crossref titles containing `<i>`/`<sub>` HTML tags (with author swap, formula corruption, or retraction) + multi-DOI candidate ties hiding a coauthor swap | `medium` / `high` |

Run offline replay on `adversarial_v2.jsonl`:

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode offline \
  --dataset benchmarks/adversarial_v2.jsonl \
  --out-dir tmp/bench-adversarial-v2 \
  --strict
```

4. **Full-pipeline verification**: Offline replay runs the real `verify_reference` + `compare_entry` + `assess_risk` pipeline while mocking only external network adapters from each case's snapshot.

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

Use `--strict` for a nonempty run with all applicable checks passing. Absent categories are reported as untested. CI also uses `--release`, which requires the default 100 positive controls, a nonempty negative snapshot, unique IDs, complete replay and all four thresholds. Collection writes per-paper extraction and sampling counts to `paper_manifest.jsonl`, including empty bibliographies.

See the [stage four audit](../docs/stage4-audit.md) and [third holdout protocol](../docs/holdout-round3.md). Keep the 15 original records in `holdout_round3.jsonl` separate from the seven updated inputs in `round3_recheck.jsonl` and the ten targeted PDF records in `pdf_recheck.jsonl`.

To combine the 100 adversarial positives with the committed 50-case public-paper adapter recording (`benchmarks/real_public_recorded.jsonl`) for joint Recall + FPR + Triage Burden evaluation completely offline:

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode offline \
  --dataset benchmarks/adversarial_hallucinations.jsonl \
  --real-snapshot benchmarks/real_public_recorded.jsonl \
  --strict --release
```

The recording uses the same 50 references from `benchmarks/real_public_replay.jsonl`, including unsuccessful lookups, with normalized source responses and recorded source failures. It preserves explicit empty results and the OpenAlex circuit-breaker skip. Capture a new recording with:

```bash
PYTHONPATH=src python scripts/capture_public_replay.py \
  --input benchmarks/real_public_replay.jsonl \
  --output tmp/public-recorded.jsonl
```

The offline runner reports complete, partial and unreplayable rows. When an adapter requested by verification has no retained evidence, the row is partial and its triage outcome is provisional. A real snapshot without any usable source evidence is unreplayable. Strict mode requires all rows to be completely replayable in addition to meeting the risk thresholds. The original compact public snapshot and historical collection snapshots may have partial or unreplayable rows.

### 2. Collect Real Cross-Discipline Paper Benchmark (`--mode collect`)

Use the committed 10-paper 5-discipline public manifest [`benchmarks/papers_5disciplines.json`](papers_5disciplines.json) (CV/Multimodal, NLP/LLM, Robotics/Embodied, Systems/Security, and BioMed/Physics/Math):

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode collect \
  --papers-spec benchmarks/papers_5disciplines.json \
  --per-paper 25 \
  --workers 4 \
  --out-dir tmp/bench-collect
```

`--mode collect` saves `real_results.jsonl`, `real_snapshot.jsonl` (including retained `source_trace` and `api_errors` for replay of documented outcomes and failures), `metrics.json`, and `summary.md`.

### 3. Live Dataset Evaluation (`--mode live`)

```bash
PYTHONPATH=src python scripts/benchmark_runner.py \
  --mode live \
  --dataset my_labeled_refs.jsonl \
  --workers 4 \
  --out-dir tmp/bench-live
```

### Extended replay of 206 public references

The extended run adds 156 distinct inputs from the same ten-paper sample to the 50 used in CI. Each input retains its original bibliography fields and the observed first-pass adapter results, including failed and paused sources. Six resource entries were subsequently reclassified from high to unknown. Conference corroboration subsequently resolved eight low-risk ties. All eight retain their source links. Use the runner to compute current results. The recorded labels describe the capture run.

```bash
mkdir -p tmp
cat benchmarks/real_public_recorded.jsonl benchmarks/real_public_additional.jsonl > tmp/public-206.jsonl
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline \
  --real-snapshot tmp/public-206.jsonl --out-dir tmp/extended --strict
```

This run includes the 50 CI references. Both sets preserve the original PDF extraction defects. The older snapshot with missing evidence remains incomplete. See [validation notes](../docs/review-validation.md).

### Titleless journal regression

[locator_recheck.jsonl](locator_recheck.jsonl) contains four post-diagnosis public Crossref rechecks. Keep these separate from the original second holdout and the 206-reference fixed baseline. See the [inputs, evidence and replay command](../docs/holdout-round2.md#titleless-nuclear-physics-references).
