#!/usr/bin/env python3
"""Transparent, non-selection-biased public evaluation benchmark for CiteSieve.

Evaluates CiteSieve's full verification + hallucination-triage pipeline across:
  1. Adversarial hallucination cases (real authors + fake sequel, swapped coauthors,
     semantic keyword negation, fabricated/non-existent arXiv ID, retracted paper).
  2. Diverse real multi-type references (CS venue abbreviations like NeurIPS/ACL,
     pre-2023 OpenReview ICLR papers, GitHub software citations, preprint-vs-published
     +/-1 year drift, PDF glued-word extraction artifacts, East Asian name order).

By default runs deterministically offline using realistic registry response fixtures
(no circular OK-prefiltering). Pass --live to benchmark against live external APIs.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import patch

from rich.console import Console
from rich.table import Table

# Allow running directly as `python scripts/eval_benchmark.py` from repo root
_REPO_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from citesieve import sources  # noqa: E402
from citesieve.workflow.pipeline import verify_reference  # noqa: E402


@dataclass
class BenchmarkCase:
    case_id: str
    category: str  # "adversarial_hallucination" | "benign_real"
    subtype: str
    description: str
    entry: dict[str, Any]
    expected_risks: tuple[str, ...]
    mock_data: dict[str, Any] = field(default_factory=dict)


def build_benchmark_cases() -> list[BenchmarkCase]:
    """Curated, balanced benchmark covering adversarial hallucinations and diverse real papers."""
    return [
        # ── Adversarial Hallucination Cases ──────────────────────────────────
        BenchmarkCase(
            case_id="adv-fake-sequel",
            category="adversarial_hallucination",
            subtype="fake_sequel",
            description="Real famous authors paired with a plausible non-existent sequel title",
            entry={
                "ID": "vaswani2025hyper",
                "ENTRYTYPE": "inproceedings",
                "title": "Hyper-Attention Is Still All You Need: Scaling Sparse Transformers to Trillion Contexts",
                "author": "Ashish Vaswani and Noam Shazeer and Niki Parmar",
                "booktitle": "NeurIPS",
                "year": "2025",
            },
            expected_risks=("high",),
            mock_data={},  # All registries return no_match
        ),
        BenchmarkCase(
            case_id="adv-coauthor-swap",
            category="adversarial_hallucination",
            subtype="coauthor_swap",
            description="Real paper title with 2 fabricated/swapped coauthors",
            entry={
                "ID": "devlin2019swapped",
                "ENTRYTYPE": "inproceedings",
                "title": "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
                "author": "Jacob Devlin and Ming-Wei Chang and Marcus Vance and Elena Rostova",
                "booktitle": "NAACL",
                "year": "2019",
            },
            expected_risks=("medium", "high"),
            mock_data={
                "crossref_title": [
                    {
                        "source": "crossref",
                        "title": "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
                        "authors": [
                            "Jacob Devlin",
                            "Ming-Wei Chang",
                            "Kenton Lee",
                            "Kristina Toutanova",
                        ],
                        "year": "2019",
                        "venue": "Proceedings of the 2019 Conference of the North American Chapter of the Association for Computational Linguistics",
                        "doi": "10.18653/v1/n19-1423",
                        "url": "https://doi.org/10.18653/v1/n19-1423",
                    }
                ]
            },
        ),
        BenchmarkCase(
            case_id="adv-keyword-negation",
            category="adversarial_hallucination",
            subtype="keyword_negation",
            description="Subtle keyword negation / semantic flip on a real DOI-bearing paper",
            entry={
                "ID": "vaswani2017negated",
                "ENTRYTYPE": "inproceedings",
                "title": "Attention Is Not All You Need",
                "author": "Ashish Vaswani and Noam Shazeer",
                "doi": "10.5555/3295222.3295349",
                "year": "2017",
            },
            expected_risks=("high", "medium"),
            mock_data={
                "crossref_doi": {
                    "source": "crossref",
                    "title": "Attention Is All You Need",
                    "authors": ["Ashish Vaswani", "Noam Shazeer"],
                    "year": "2017",
                    "venue": "Advances in Neural Information Processing Systems",
                    "doi": "10.5555/3295222.3295349",
                    "url": "https://doi.org/10.5555/3295222.3295349",
                }
            },
        ),
        BenchmarkCase(
            case_id="adv-invalid-arxiv",
            category="adversarial_hallucination",
            subtype="invalid_arxiv_id",
            description="Hallucinated non-existent arXiv identifier",
            entry={
                "ID": "ghost2024arxiv",
                "ENTRYTYPE": "misc",
                "title": "Self-Verifying Neural Symbolic Theorem Provers",
                "author": "Alice Quantum and Bob Tensor",
                "eprint": "2499.99999",
                "archiveprefix": "arXiv",
                "year": "2024",
            },
            expected_risks=("high",),
            mock_data={},  # fetch_arxiv_metadata -> None (no_match)
        ),
        BenchmarkCase(
            case_id="adv-retracted-paper",
            category="adversarial_hallucination",
            subtype="retracted_paper",
            description="Authoritative registry marks cited work as retracted",
            entry={
                "ID": "retracted2021study",
                "ENTRYTYPE": "article",
                "title": "Retracted: Unreproducible Biomarker Claims in Automated Diagnostics",
                "author": "John Doe and Jane Roe",
                "journal": "Journal of Clinical Diagnostics",
                "doi": "10.1000/retracted.2021.001",
                "year": "2021",
            },
            expected_risks=("high",),
            mock_data={
                "crossref_doi": {
                    "source": "crossref",
                    "title": "Retracted: Unreproducible Biomarker Claims in Automated Diagnostics",
                    "authors": ["John Doe", "Jane Roe"],
                    "year": "2021",
                    "venue": "Journal of Clinical Diagnostics",
                    "doi": "10.1000/retracted.2021.001",
                    "url": "https://doi.org/10.1000/retracted.2021.001",
                    "retracted": True,
                    "retraction_notice": "Retraction notice DOI 10.1000/retraction.2022.009",
                }
            },
        ),
        # ── Diverse Real Multi-Type References ───────────────────────────────
        BenchmarkCase(
            case_id="real-cs-venue-abbrev",
            category="benign_real",
            subtype="cs_venue_abbreviation",
            description="Real NeurIPS paper using canonical venue abbreviation",
            entry={
                "ID": "vaswani2017attention",
                "ENTRYTYPE": "inproceedings",
                "title": "Attention Is All You Need",
                "author": "Ashish Vaswani and Noam Shazeer and Niki Parmar and Jakob Uszkoreit",
                "booktitle": "NeurIPS",
                "year": "2017",
            },
            expected_risks=("none",),
            mock_data={
                "crossref_title": [
                    {
                        "source": "crossref",
                        "title": "Attention Is All You Need",
                        "authors": [
                            "Ashish Vaswani",
                            "Noam Shazeer",
                            "Niki Parmar",
                            "Jakob Uszkoreit",
                        ],
                        "year": "2017",
                        "venue": "Advances in Neural Information Processing Systems",
                        "doi": "10.5555/3295222.3295349",
                        "url": "https://papers.nips.cc/paper/7181",
                    }
                ]
            },
        ),
        BenchmarkCase(
            case_id="real-pre2023-iclr",
            category="benign_real",
            subtype="pre2023_openreview",
            description="Pre-2023 ICLR paper found via OpenReview v1 fallback",
            entry={
                "ID": "dosovitskiy2021vit",
                "ENTRYTYPE": "inproceedings",
                "title": "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
                "author": "Alexey Dosovitskiy and Lucas Beyer and Alexander Kolesnikov",
                "booktitle": "ICLR",
                "year": "2021",
            },
            expected_risks=("none", "low"),
            mock_data={
                "openreview_title": [
                    {
                        "source": "openreview",
                        "title": "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
                        "authors": [
                            "Alexey Dosovitskiy",
                            "Lucas Beyer",
                            "Alexander Kolesnikov",
                        ],
                        "year": "2021",
                        "venue": "International Conference on Learning Representations",
                        "url": "https://openreview.net/forum?id=YicbFdNTTy",
                    }
                ]
            },
        ),
        BenchmarkCase(
            case_id="real-github-software",
            category="benign_real",
            subtype="software_github",
            description="Software/GitHub repository citation without journal/DOI",
            entry={
                "ID": "pytorch2024repo",
                "ENTRYTYPE": "software",
                "title": "PyTorch: Tensors and Dynamic Neural Networks in Python",
                "author": "{PyTorch Team}",
                "url": "https://github.com/pytorch/pytorch",
                "year": "2024",
            },
            expected_risks=("none", "low", "unknown"),
            mock_data={
                "github": [
                    {
                        "source": "github",
                        "title": "pytorch",
                        "authors": ["PyTorch Team"],
                        "year": "2024",
                        "url": "https://github.com/pytorch/pytorch",
                        "metadata_route": "github_repository_title",
                        "entry_type": "software",
                    }
                ]
            },
        ),
        BenchmarkCase(
            case_id="real-preprint-year-drift",
            category="benign_real",
            subtype="preprint_year_drift",
            description="Valid paper citing 2023 preprint year while published proceedings list 2024",
            entry={
                "ID": "dao2023flash2",
                "ENTRYTYPE": "inproceedings",
                "title": "FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning",
                "author": "Tri Dao",
                "booktitle": "ICLR",
                "year": "2023",
            },
            expected_risks=("low", "none"),
            mock_data={
                "openreview_title": [
                    {
                        "source": "openreview",
                        "title": "FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning",
                        "authors": ["Tri Dao"],
                        "year": "2024",
                        "venue": "International Conference on Learning Representations",
                        "url": "https://openreview.net/forum?id=mZn2Xyh9Ec",
                    }
                ]
            },
        ),
        BenchmarkCase(
            case_id="real-pdf-glued-artifact",
            category="benign_real",
            subtype="pdf_glued_text",
            description="PDF glued-word extraction artifact must triage as unknown, NOT high risk",
            entry={
                "ID": "pdfglued2022",
                "ENTRYTYPE": "article",
                "title": "LargeScaleSelfSupervisedPretrainingForMultimodalUnderstanding",
                "author": "Wei Zhang and Jing Liu",
                "year": "2022",
            },
            expected_risks=("unknown",),
            mock_data={},  # All registries return no_match
        ),
        BenchmarkCase(
            case_id="real-east-asian-order",
            category="benign_real",
            subtype="east_asian_name_order",
            description="East Asian 2-token given/family name order swap (Wei Li vs Li Wei) -> low, not medium/high",
            entry={
                "ID": "li2023order",
                "ENTRYTYPE": "inproceedings",
                "title": "Efficient Retrieval-Augmented Reasoning over Structured Graphs",
                "author": "Li Wei and Chen Ming",
                "booktitle": "ACL",
                "year": "2023",
            },
            expected_risks=("low", "none"),
            mock_data={
                "crossref_title": [
                    {
                        "source": "crossref",
                        "title": "Efficient Retrieval-Augmented Reasoning over Structured Graphs",
                        "authors": ["Wei Li", "Ming Chen"],
                        "year": "2023",
                        "venue": "Proceedings of the Annual Meeting of the Association for Computational Linguistics",
                        "doi": "10.18653/v1/2023.acl-long.101",
                        "url": "https://aclanthology.org/2023.acl-long.101",
                    }
                ]
            },
        ),
    ]


def _run_offline_case(case: BenchmarkCase) -> dict[str, Any]:
    mocks = case.mock_data
    with (
        patch.object(sources, "fetch_crossref_doi", return_value=mocks.get("crossref_doi")),
        patch.object(sources, "fetch_datacite_doi", return_value=mocks.get("datacite_doi")),
        patch.object(sources, "fetch_arxiv_metadata", return_value=mocks.get("arxiv")),
        patch.object(sources, "arxiv_history_metadata", return_value=[]),
        patch.object(sources, "search_crossref_title", return_value=mocks.get("crossref_title", [])),
        patch.object(sources, "search_openalex_title", return_value=mocks.get("openalex_title", [])),
        patch.object(sources, "search_arxiv_candidates", return_value=mocks.get("arxiv_title", [])),
        patch.object(sources, "search_openreview", return_value=mocks.get("openreview_title", [])),
        patch.object(sources, "search_datacite_title", return_value=mocks.get("datacite_title", [])),
        patch.object(sources, "search_acl_anthology", return_value=mocks.get("acl_title", [])),
        patch.object(sources, "search_dblp", return_value=mocks.get("dblp_title", [])),
        patch.object(
            sources, "search_semantic_scholar", return_value=mocks.get("semantic_scholar_title", [])
        ),
        patch.object(sources, "repository_records", return_value=mocks.get("github", [])),
        patch.object(sources, "webpage_metadata", return_value=mocks.get("webpage")),
        patch.object(
            sources,
            "search_europe_pmc",
            create=True,
            return_value=mocks.get("europe_pmc_title", []),
        ),
        patch.object(
            sources,
            "search_openlibrary_books",
            create=True,
            return_value=mocks.get("openlibrary_title", []),
        ),
    ):
        with sources.use_runtime(sources.Runtime(cache_dir=None)):
            return verify_reference(case.entry, lang="en")


def run_benchmark(*, live: bool = False) -> dict[str, Any]:
    cases = build_benchmark_cases()
    records: list[dict[str, Any]] = []

    tp = fp = fn = tn = 0
    exact_matches = 0

    for case in cases:
        if live:
            with sources.use_runtime(sources.Runtime(cache_dir=None)):
                result = verify_reference(case.entry, lang="en")
        else:
            result = _run_offline_case(case)

        predicted_risk = str((result.get("hallucination_risk") or {}).get("level") or "unknown")
        in_expected = predicted_risk in case.expected_risks
        if in_expected:
            exact_matches += 1

        flagged_suspicious = predicted_risk in {"high", "medium"}
        is_adversarial = case.category == "adversarial_hallucination"
        if is_adversarial and flagged_suspicious:
            tp += 1
        elif is_adversarial and not flagged_suspicious:
            fn += 1
        elif not is_adversarial and flagged_suspicious:
            fp += 1
        else:
            tn += 1

        records.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "subtype": case.subtype,
                "status": result.get("status"),
                "predicted_risk": predicted_risk,
                "expected_risks": list(case.expected_risks),
                "pass": in_expected,
                "reasons": (result.get("hallucination_risk") or {}).get("reasons", []),
            }
        )

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    benign_total = fp + tn
    fpr = fp / benign_total if benign_total else 0.0

    return {
        "mode": "live" if live else "offline",
        "total_cases": len(cases),
        "exact_tier_accuracy": round(exact_matches / len(cases), 4) if cases else 0.0,
        "hallucination_precision": round(precision, 4),
        "hallucination_recall": round(recall, 4),
        "hallucination_f1": round(f1, 4),
        "benign_false_positive_rate": round(fpr, 4),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "cases": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CiteSieve public citation triage benchmark")
    parser.add_argument("--live", action="store_true", help="Query real external APIs instead of offline fixtures")
    parser.add_argument("--json-out", default="", help="Write JSON benchmark summary to path")
    args = parser.parse_args(argv)

    summary = run_benchmark(live=args.live)
    console = Console()
    table = Table(title=f"CiteSieve Public Benchmark ({summary['mode']})", show_header=True)
    table.add_column("Case ID", style="bold")
    table.add_column("Category")
    table.add_column("Subtype")
    table.add_column("Status")
    table.add_column("Predicted Risk")
    table.add_column("Expected")
    table.add_column("Pass")

    for rec in summary["cases"]:
        mark = "[green]PASS[/green]" if rec["pass"] else "[red]FAIL[/red]"
        table.add_row(
            rec["case_id"],
            rec["category"],
            rec["subtype"],
            str(rec["status"]),
            rec["predicted_risk"],
            "/".join(rec["expected_risks"]),
            mark,
        )
    console.print(table)
    console.print(
        f"Precision: {summary['hallucination_precision']:.1%} | "
        f"Recall: {summary['hallucination_recall']:.1%} | "
        f"F1: {summary['hallucination_f1']:.1%} | "
        f"Benign FPR: {summary['benign_false_positive_rate']:.1%} | "
        f"Exact Tier Accuracy: {summary['exact_tier_accuracy']:.1%}"
    )

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return 0 if all(r["pass"] for r in summary["cases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
