# Recorded real-paper snapshot review workload

Each row uses sampled references as its denominator. Discipline and overall rates pool references.

- **Inconclusive** counts recorded `unknown` labels and missing or unfamiliar labels. **Unverified** counts `UNVERIFIED` and missing statuses, including when the recorded risk is high.
- **Metadata retained** counts references with a non-empty primary source record. **Source failure** counts references with at least one recorded failed, errored, or paused source.
- **Review workload** counts the union of non-`none` labels, unverified statuses, and entries marked for extraction review. Each reference counts once.

## By discipline

| Discipline | Refs | High priority | Needs review | Minor issues | Inconclusive | No issues found | Unverified | Metadata retained | Source failure | Review workload |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| biomed_phys_math | 10 | 0 | 0 | 7 (70.0%) | 3 (30.0%) | 0 | 3 (30.0%) | 7 (70.0%) | 3 (30.0%) | 10 (100.0%) |
| cv_multimodal | 10 | 1 | 0 | 4 (40.0%) | 0 (0.0%) | 5 | 1 (10.0%) | 9 (90.0%) | 1 (10.0%) | 5 (50.0%) |
| nlp_llm | 10 | 0 | 0 | 3 (30.0%) | 2 (20.0%) | 5 | 2 (20.0%) | 8 (80.0%) | 2 (20.0%) | 5 (50.0%) |
| robotics_embodied | 10 | 0 | 0 | 3 (30.0%) | 2 (20.0%) | 5 | 2 (20.0%) | 8 (80.0%) | 2 (20.0%) | 5 (50.0%) |
| systems_security | 10 | 0 | 0 | 3 (30.0%) | 2 (20.0%) | 5 | 2 (20.0%) | 9 (90.0%) | 3 (30.0%) | 5 (50.0%) |
| **Overall** | 50 | 1 | 0 | 20 (40.0%) | 9 (18.0%) | 20 | 10 (20.0%) | 41 (82.0%) | 11 (22.0%) | 30 (60.0%) |

## By paper

| Discipline | Paper | Refs | High priority | Needs review | Minor issues | Inconclusive | No issues found | Unverified | Metadata retained | Source failure | Review workload |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| biomed_phys_math | 2612.13594v1 | 7 | 0 | 0 | 7 (100.0%) | 0 (0.0%) | 0 | 0 (0.0%) | 7 (100.0%) | 0 (0.0%) | 7 (100.0%) |
| biomed_phys_math | 2612.13658v1 | 3 | 0 | 0 | 0 (0.0%) | 3 (100.0%) | 0 | 3 (100.0%) | 0 (0.0%) | 3 (100.0%) | 3 (100.0%) |
| cv_multimodal | 2612.13701v1 | 10 | 1 | 0 | 4 (40.0%) | 0 (0.0%) | 5 | 1 (10.0%) | 9 (90.0%) | 1 (10.0%) | 5 (50.0%) |
| nlp_llm | 2612.13684v1 | 10 | 0 | 0 | 3 (30.0%) | 2 (20.0%) | 5 | 2 (20.0%) | 8 (80.0%) | 2 (20.0%) | 5 (50.0%) |
| robotics_embodied | 2612.13621v1 | 2 | 0 | 0 | 0 (0.0%) | 2 (100.0%) | 0 | 2 (100.0%) | 0 (0.0%) | 2 (100.0%) | 2 (100.0%) |
| robotics_embodied | 2612.13645v1 | 8 | 0 | 0 | 3 (37.5%) | 0 (0.0%) | 5 | 0 (0.0%) | 8 (100.0%) | 0 (0.0%) | 3 (37.5%) |
| systems_security | 2612.13651v1 | 10 | 0 | 0 | 3 (30.0%) | 2 (20.0%) | 5 | 2 (20.0%) | 9 (90.0%) | 3 (30.0%) | 5 (50.0%) |

## Input paths

- `arxiv_bbl` — 37 references
- `arxiv_bib` — 10 references
- `arxiv_pdf` — 3 references

Rates describe workload and available evidence in the recorded snapshot. The snapshot has no independently adjudicated correctness labels.

## Interpreting this snapshot

The 50 saved references yielded 30 review items. Minor issues accounted for 20 items (40% of all sampled references). Nine were inconclusive (18%). Ten were unverified (20%), including the one high-priority item, `ransac`, whose Crossref title query timed out and whose OpenAlex title query returned HTTP 429. Zero inconclusive labels in CV/Multimodal therefore coexist with incomplete verification. The recorded label predates any subsequent pipeline changes.

41 references retained primary source metadata. One of those references was still unverified. 11 references had a recorded source failure, including some with metadata from another route. Nine rows reported both a Crossref title-query timeout and an OpenAlex title-query 429. The sample therefore reflects source availability at collection time as well as reference characteristics.

- The five discipline buckets each contribute ten references, drawn from seven of the ten arXiv papers in the [collection manifest](../benchmarks/papers_5disciplines.json). The snapshot omits `2612.13700v1`, `2612.13673v1`, and `2612.13614v1`. Three discipline buckets consist of a single paper, and the other two split unevenly (8/2 and 7/3).
- Only one paper contributes PDF-derived references (three). All three were unverified and recorded source failures, so extraction route, paper, and source availability are confounded. The `biomed_phys_math` bucket combines several fields and contains two papers. Its 100% workload combines seven minor issues from one paper with three inconclusive references from the other.
- The available corpus is restricted to public arXiv papers and predominantly structured bibliographies (47 of 50 references). The snapshot contains designated bench negatives, without per-reference independent adjudication or a known population sampling frame. The tables measure observed workload and evidence. Estimating accuracy, false-positive rates, or field-wide generalization would require a different sample and independently adjudicated outcomes.

## Reproduce

Run from the repository root. The report uses the saved outcome and trace fields, without replaying the verifier or making source requests.

```sh
python scripts/snapshot_review_burden.py benchmarks/real_public_replay.jsonl
```
