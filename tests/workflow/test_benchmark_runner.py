"""Tests for Milestone 2 cross-discipline benchmark dataset and runner."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import benchmark_runner as br  # noqa: E402


def test_adversarial_dataset_schema_and_category_counts() -> None:
    dataset = br.DEFAULT_ADVERSARIAL_PATH
    assert dataset.is_file(), f"Missing dataset: {dataset}"

    cases = br.load_jsonl(dataset)
    assert len(cases) == 100

    ids = [c["id"] for c in cases]
    assert len(set(ids)) == 100

    counts = Counter(c["category"] for c in cases)
    assert counts == {
        "realistic_fabrication": 18,
        "real_author_fake_sequel": 18,
        "partial_coauthor_swap": 16,
        "subtle_title_corruption": 16,
        "fake_or_hijacked_identifier": 16,
        "retracted_paper": 16,
    }

    for case in cases:
        assert case["label"] == "positive"
        assert case["expected_min_risk"] in {"high", "medium"}
        assert isinstance(case["entry"], dict)
        assert isinstance(case["mock_sources"], dict)
        assert case["entry"].get("title")

    rf_titles = " ".join(
        c["entry"]["title"].lower() for c in cases if c["category"] == "realistic_fabrication"
    )
    for keyword in ("module", "framework", "platform", "engine", "protocol", "toolkit"):
        assert keyword in rf_titles


def test_offline_mode_executes_all_100_cases_and_writes_reports(tmp_path: Path) -> None:
    out_dir = tmp_path / "offline-out"
    res = br.run_offline_mode(br.DEFAULT_ADVERSARIAL_PATH, out_dir=out_dir)

    metrics = res["metrics"]
    rows = res["rows"]
    assert len(rows) == 100
    assert metrics["total_cases"] == 100
    assert metrics["positive_cases"] == 100
    assert metrics["real_negative_cases"] == 0

    # Strict invariants: 100% recall on retractions, fake/hijacked IDs, and fabrications
    assert metrics["recall_retracted"] == 1.0
    assert metrics["recall_fake_or_hijacked_identifier"] == 1.0
    assert metrics["by_category"]["realistic_fabrication"]["pass_rate"] == 1.0
    assert metrics["by_category"]["real_author_fake_sequel"]["pass_rate"] == 1.0
    assert metrics["by_category"]["retracted_paper"]["risk_counts"]["high"] == 16
    assert metrics["by_category"]["fake_or_hijacked_identifier"]["risk_counts"]["high"] == 16
    assert metrics["recall_high_medium"] >= 0.85
    assert metrics["latency_ms"]["total_s"] < 5.0
    assert isinstance(metrics["source_hit_share"], dict)
    assert isinstance(metrics["exit_criteria"], dict)

    # Output artifacts written and parseable
    results_file = out_dir / "offline_results.jsonl"
    metrics_file = out_dir / "metrics.json"
    summary_file = out_dir / "summary.md"
    assert results_file.is_file()
    assert metrics_file.is_file()
    assert summary_file.is_file()
    assert len(br.load_jsonl(results_file)) == 100
    loaded_metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
    assert loaded_metrics["total_cases"] == 100
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "# CiteSieve Benchmark Summary (`offline`)" in summary_text
    assert "`retracted_paper`" in summary_text
    assert "`realistic_fabrication`" in summary_text


def test_offline_mode_with_real_snapshot_computes_fpr_and_triage_burden(tmp_path: Path) -> None:
    # Subset of 2 positive adversarial cases + 2 benign real snapshot cases
    pos_cases = [
        c
        for c in br.load_jsonl(br.DEFAULT_ADVERSARIAL_PATH)
        if c["id"] in {"adv-rf-01", "adv-ret-01", "adv-id-01"}
    ]
    pos_path = tmp_path / "pos.jsonl"
    br.write_jsonl(pos_path, pos_cases)

    real_snaps = [
        {
            "id": "real-1",
            "discipline": "nlp_llm",
            "label": "negative",
            "entry": {
                "ID": "vaswani2017",
                "ENTRYTYPE": "inproceedings",
                "title": "Attention Is All You Need",
                "author": "Ashish Vaswani and Noam Shazeer",
                "booktitle": "NeurIPS",
                "year": "2017",
                "doi": "10.5555/3295222.3295349",
            },
            "source": "crossref",
            "api_data": {
                "source": "crossref",
                "title": "Attention Is All You Need",
                "authors": ["Ashish Vaswani", "Noam Shazeer"],
                "year": "2017",
                "venue": "Advances in Neural Information Processing Systems",
                "doi": "10.5555/3295222.3295349",
            },
        },
        {
            "id": "real-2",
            "discipline": "biomed",
            "label": "negative",
            "entry": {
                "ID": "jumper2021",
                "ENTRYTYPE": "article",
                "title": "Highly accurate protein structure prediction with AlphaFold",
                "author": "John Jumper and Richard Evans",
                "journal": "Nature",
                "year": "2021",
                "doi": "10.1038/s41586-021-03819-2",
            },
            "source": "crossref",
            "api_data": {
                "source": "crossref",
                "title": "Highly accurate protein structure prediction with AlphaFold",
                "authors": ["John Jumper", "Richard Evans"],
                "year": "2021",
                "venue": "Nature",
                "doi": "10.1038/s41586-021-03819-2",
            },
        },
    ]
    snap_path = tmp_path / "real_snapshot.jsonl"
    br.write_jsonl(snap_path, real_snaps)

    out = br.run_offline_mode(pos_path, real_snapshot_path=snap_path, out_dir=tmp_path / "out")
    m = out["metrics"]
    assert m["positive_cases"] == 3
    assert m["real_negative_cases"] == 2
    assert m["recall_high_medium"] == 1.0
    assert m["fpr_high"] == 0.0
    assert m["fpr_high_medium"] == 0.0
    assert m["triage_burden"] == 0.0
    assert m["all_exit_criteria_passed"] is True

    # CLI --strict exits 0 when criteria pass
    assert (
        br.main(
            [
                "--mode",
                "offline",
                "--dataset",
                str(pos_path),
                "--real-snapshot",
                str(snap_path),
                "--strict",
            ]
        )
        == 0
    )


def test_collect_mode_samples_deterministically_without_ok_prefiltering(tmp_path: Path) -> None:
    spec_path = tmp_path / "papers.json"
    spec_path.write_text(
        json.dumps([{"arxiv_id": "2501.00001v1", "discipline": "nlp_llm"}]),
        encoding="utf-8",
    )

    fake_entries = [
        {
            "ID": f"ref{i}",
            "ENTRYTYPE": "article",
            "title": f"Real Paper Title Number {i}",
            "author": f"Author {i}",
            "year": "2024",
            "_internal_drop": "ignore",
        }
        for i in range(6)
    ]

    def fake_fetch(_arxiv_id: str) -> dict[str, Any]:
        return {"entries": fake_entries, "source_kind": "arxiv_bbl"}

    def fake_verify_entries(entries: list[dict[str, Any]], **_kwargs: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        statuses = [("OK", "none"), ("WARNING", "low"), ("NOT_FOUND", "high"), ("OK", "none")]
        for idx, entry in enumerate(entries):
            st, risk = statuses[idx % len(statuses)]
            out.append(
                {
                    "key": entry["ID"],
                    "status": st,
                    "source": "crossref" if st != "NOT_FOUND" else None,
                    "api_data": {"title": entry["title"], "source": "crossref"}
                    if st != "NOT_FOUND"
                    else None,
                    "hallucination_risk": {"level": risk, "reasons": []},
                    "source_trace": [
                        {
                            "source": "crossref_title",
                            "outcome": "found" if st != "NOT_FOUND" else "failed",
                            "reason": "" if st != "NOT_FOUND" else "TimeoutError",
                            "elapsed_ms": 12.0,
                        }
                    ],
                }
            )
        return out

    with (
        patch.object(br, "fetch_arxiv_paper", side_effect=fake_fetch),
        patch.object(br, "verify_entries", side_effect=fake_verify_entries),
        patch.object(br, "needs_follow_up", return_value=False),
    ):
        run1 = br.run_collect_mode(
            spec_path, out_dir=tmp_path / "c1", per_paper=4, seed=42, use_cache=False
        )
        run2 = br.run_collect_mode(
            spec_path, out_dir=tmp_path / "c2", per_paper=4, seed=42, use_cache=False
        )

    ids1 = [r["id"] for r in run1["rows"]]
    ids2 = [r["id"] for r in run2["rows"]]
    assert len(ids1) == 4
    assert ids1 == ids2  # deterministic sampling under fixed seed

    # Must NOT pre-filter by OK: WARNING and NOT_FOUND rows are preserved
    statuses = {r["status"] for r in run1["rows"]}
    assert statuses == {"OK", "WARNING", "NOT_FOUND"}

    assert (tmp_path / "c1" / "real_results.jsonl").is_file()
    assert (tmp_path / "c1" / "real_snapshot.jsonl").is_file()
    assert (tmp_path / "c1" / "metrics.json").is_file()
    assert (tmp_path / "c1" / "summary.md").is_file()

    snaps = br.load_jsonl(tmp_path / "c1" / "real_snapshot.jsonl")
    assert len(snaps) == 4
    assert all("_internal_drop" not in s["entry"] for s in snaps)
    assert all("source_trace" in s and "api_errors" in s for s in snaps)
    failed_snaps = [s for s in snaps if s["api_errors"]]
    assert len(failed_snaps) == 1
    assert failed_snaps[0]["api_errors"]["crossref_title"] == "TimeoutError"


def test_offline_snapshot_replay_preserves_upstream_errors_as_unverified_unknown(
    tmp_path: Path,
) -> None:
    """Snapshots with Crossref/OpenAlex error traces replay as UNVERIFIED -> unknown (not high)."""
    pos_cases = [
        c for c in br.load_jsonl(br.DEFAULT_ADVERSARIAL_PATH) if c["id"] == "adv-ret-01"
    ]
    pos_path = tmp_path / "pos.jsonl"
    br.write_jsonl(pos_path, pos_cases)

    snaps = [
        {
            "id": "real-ransac-1981",
            "discipline": "cv_multimodal",
            "label": "negative",
            "entry": {
                "ID": "fischler1981ransac",
                "ENTRYTYPE": "article",
                "title": "Random sample consensus: a paradigm for model fitting with applications to image analysis and automated cartography",
                "author": "Martin A. Fischler and Robert C. Bolles",
                "journal": "Communications of the ACM",
                "year": "1981",
            },
            "source": None,
            "api_data": None,
            "source_trace": [
                {"source": "crossref_title", "outcome": "error", "reason": "TimeoutError"},
                {"source": "openalex_title", "outcome": "error", "reason": "HTTP 429"},
                {"source": "datacite_title", "outcome": "no_match", "reason": ""},
                {"source": "arxiv_title", "outcome": "no_match", "reason": ""},
                {"source": "openreview_title", "outcome": "no_match", "reason": ""},
            ],
            "api_errors": {
                "crossref_title": "TimeoutError",
                "openalex_title": "HTTP 429",
            },
        },
        {
            "id": "real-clear2026-doi-err",
            "discipline": "systems_security",
            "label": "negative",
            "entry": {
                "ID": "clear2026",
                "ENTRYTYPE": "inproceedings",
                "title": "CLEAR: Verified Memory Isolation for Serverless Functions",
                "author": "Alice Chen and Bob Kumar",
                "booktitle": "SOSP",
                "year": "2026",
                "doi": "10.1145/3600006.3613999",
            },
            "source": "datacite",
            "api_data": {
                "source": "datacite",
                "title": "CLEAR: Verified Memory Isolation for Serverless Functions",
                "authors": ["Alice Chen", "Bob Kumar"],
                "year": "2026",
                "doi": "10.48550/arxiv.2601.12345",
            },
            "source_trace": [
                {"source": "crossref", "outcome": "error", "reason": "TimeoutError"},
                {"source": "datacite", "outcome": "no_match", "reason": ""},
                {"source": "datacite_title", "outcome": "found", "reason": ""},
            ],
            "api_errors": {"crossref": "TimeoutError"},
        },
    ]
    snap_path = tmp_path / "real_snapshot.jsonl"
    br.write_jsonl(snap_path, snaps)

    out = br.run_offline_mode(pos_path, real_snapshot_path=snap_path)
    by_id = {r["id"]: r for r in out["rows"]}

    assert by_id["real-ransac-1981"]["status"] == "UNVERIFIED"
    assert by_id["real-ransac-1981"]["predicted_risk"] == "unknown"
    assert by_id["real-clear2026-doi-err"]["predicted_risk"] == "low"
    assert all(by_id[row["id"]]["replay_status"] == "partial" for row in snaps)
    assert out["metrics"]["fpr_high"] is None
    assert out["metrics"]["fpr_high_medium"] is None
    assert out["metrics"]["runnable_real_high"] == 0
    assert out["metrics"]["partial_replay_cases"] == 2
    assert not out["metrics"]["all_exit_criteria_passed"]


def test_live_mode_reports_metrics_and_strict_exit_code(tmp_path: Path) -> None:
    ds_path = tmp_path / "live_ds.jsonl"
    br.write_jsonl(
        ds_path,
        [
            {
                "id": "live-1",
                "category": "retracted_paper",
                "discipline": "biomed",
                "label": "positive",
                "expected_min_risk": "high",
                "entry": {"ID": "r1", "ENTRYTYPE": "article", "title": "Retracted Study"},
            }
        ],
    )

    def fake_verify_entries(entries: list[dict[str, Any]], **_kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "key": entries[0]["ID"],
                "status": "ERROR",
                "source": "crossref",
                "retracted": True,
                "hallucination_risk": {"level": "high", "reasons": ["retracted"]},
                "source_trace": [{"source": "crossref", "elapsed_ms": 42.5}],
            }
        ]

    with (
        patch.object(br, "verify_entries", side_effect=fake_verify_entries),
        patch.object(br, "needs_follow_up", return_value=False),
    ):
        res = br.run_live_mode(ds_path, out_dir=tmp_path / "live-out", use_cache=False)

    assert res["metrics"]["recall_retracted"] == 1.0
    assert res["metrics"]["source_hit_share"] == {"crossref": 1.0}
    assert res["metrics"]["latency_ms"]["median"] == 42.5
    assert (tmp_path / "live-out" / "live_results.jsonl").is_file()
    assert (tmp_path / "live-out" / "summary.md").is_file()

    # Verify CLI returns 0 without --strict even if criteria fail, and 1 with --strict
    assert br.main(["--mode", "offline", "--dataset", str(br.DEFAULT_ADVERSARIAL_PATH)]) == 0
    if not br.run_offline_mode(br.DEFAULT_ADVERSARIAL_PATH)["metrics"]["applicable_criteria_passed"]:
        assert (
            br.main(
                ["--mode", "offline", "--dataset", str(br.DEFAULT_ADVERSARIAL_PATH), "--strict"]
            )
            == 1
        )


@pytest.mark.parametrize("as_dataset", [True, False])
def test_offline_legacy_unverified_snapshot_without_evidence_is_unreplayable(
    tmp_path: Path, as_dataset: bool
) -> None:
    legacy = {
        "id": "missing-trace",
        "category": "real:cv",
        "discipline": "cv",
        "paper": "paper",
        "label": "negative",
        "entry": {"ID": "legacy", "title": "Historical citation"},
        "status": "UNVERIFIED",
        "predicted_risk": "unknown",
        "source": None,
        "api_data": None,
    }
    traces = [
        {**legacy, "id": "found-without-record", "source_trace": [
            {"source": "crossref_title", "outcome": "found"}
        ]},
        {**legacy, "id": "empty-fields", "source_trace": [], "api_errors": {}, "api_data": {}},
        {**legacy, "id": "explicit-failure", "api_errors": {"crossref_title": "timeout"}},
        {**legacy, "id": "explicit-no-match", "source_trace": [
            {"source": "crossref_title", "outcome": "no_match"}
        ]},
    ]
    input_path = tmp_path / "snapshot.jsonl"
    br.write_jsonl(input_path, [legacy, *traces])
    adversarial_path = tmp_path / "adversarial.jsonl"
    br.write_jsonl(adversarial_path, br.load_jsonl(br.DEFAULT_ADVERSARIAL_PATH)[:1])
    out_dir = tmp_path / "results"
    argv = ["--mode", "offline", "--out-dir", str(out_dir), "--strict"]
    if as_dataset:
        argv += ["--dataset", str(input_path)]
    else:
        argv += ["--dataset", str(adversarial_path), "--real-snapshot", str(input_path)]

    with patch.object(br, "verify_reference", wraps=br.verify_reference) as verify:
        assert br.main(argv) == 1
        assert verify.call_count == (2 if as_dataset else 3)

    results = br.load_jsonl(out_dir / "offline_results.jsonl")
    skipped = [row for row in results if row.get("replay_status") == "unreplayable"]
    assert [row["id"] for row in skipped] == ["missing-trace", "found-without-record", "empty-fields"]
    assert all(row["predicted_risk"] is None and row["pass"] is None for row in skipped)
    assert skipped[0]["snapshot"] == legacy
    metrics = json.loads((out_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["total_cases"] == len(results)
    partial = [row for row in results if row.get("replay_status") == "partial"]
    assert [row["id"] for row in partial] == ["explicit-failure", "explicit-no-match"]
    assert all(row["missing_adapters"] and row["pass"] is None for row in partial)
    assert metrics["evaluated_cases"] == len(results) - 5
    assert metrics["real_negative_cases"] == 0
    assert metrics["runnable_real_cases"] == 2
    assert metrics["partial_replay_cases"] == 2
    assert not metrics["exit_criteria"]["no_partial_replays"]
    assert metrics["unreplayable_by_reason"] == {"missing_source_evidence": 3}
    assert metrics["exit_criteria"]["all_cases_replayable"] is False
    assert "real:cv" not in metrics["by_category"]
    assert "| Unreplayable Cases | 3 |" in (out_dir / "summary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("skipped", [True, False])
def test_recorded_sources_only_replays_explicit_evidence(skipped: bool) -> None:
    record = {
        "source": "crossref",
        "title": "A study of historical citations",
        "authors": ["John Smith"],
        "year": "1999",
    }
    snapshot = {
        "label": "negative",
        "entry": {
            "ID": "study",
            "ENTRYTYPE": "article",
            "title": record["title"],
            "author": "John Smith",
            "year": "1999",
        },
        "recorded_sources": {
            "crossref_title": [record],
            "arxiv_title": [],
        },
        "api_errors": {"openreview_title": "HTTP 429"},
        "source_trace": [
            {"source": "openalex_title", "outcome": "skipped" if skipped else "no_match"},
        ],
    }
    replay = br._run_offline_single(snapshot)
    assert replay["replay_status"] == ("evaluated" if skipped else "partial")
    assert replay["missing_adapters"] == ([] if skipped else ["openalex_title"])
    assert replay["pass"] == (True if skipped else None)
    trace = {row["source"]: row["outcome"] for row in replay["source_trace"]}
    assert trace["crossref_title"] == "found"
    assert trace["arxiv_title"] == "no_match"
    assert trace["openreview_title"] == "failed"
    if skipped:
        assert trace["openalex_title"] == "skipped"


def test_recorded_sources_with_null_identifier_preserves_miss() -> None:
    snapshot = {
        "label": "negative",
        "entry": {"ID": "test", "ENTRYTYPE": "article", "doi": "10.1234/missing"},
        "recorded_sources": {"crossref_doi": None, "datacite_doi": None},
    }
    replay = br._run_offline_single(snapshot)
    assert replay["replay_status"] == "evaluated"
    assert replay["missing_adapters"] == []
    assert all(trace["outcome"] == "no_match" for trace in replay["source_trace"])



@pytest.mark.parametrize(
    "label,category,total,high,metric,criterion,rounded",
    [
        ("negative", "real:test", 499, 10, "fpr_high", "fpr_high_le_2pct", 0.02),
        ("positive", "fake_or_hijacked_identifier", 1999, 1899,
         "recall_fake_or_hijacked_identifier", "recall_fake_or_hijacked_id_ge_95", 0.95),
        ("positive", "retracted_paper", 20001, 20000,
         "recall_retracted", "recall_retracted_eq_100", 1.0),
        ("positive", "fabrication", 1999, 1899,
         "recall_high_medium", "recall_high_medium_ge_95", 0.95),
    ],
)
def test_release_thresholds_compare_unrounded_counts(
    label, category, total, high, metric, criterion, rounded
):
    rows = [
        {
            "category": category,
            "label": label,
            "predicted_risk": "high" if i < high else "none",
        }
        for i in range(total)
    ]
    metrics = br.compute_metrics(rows, total_seconds=0.0)
    assert metrics[metric] == rounded
    assert not metrics["exit_criteria"][criterion]


def test_uncovered_checks_and_review_workload_are_explicit(tmp_path):
    rows = [
        dict(category="real:test", label="negative", status="OK", predicted_risk="none", extraction_review=True),
        dict(category="real:test", label="negative", status="UNVERIFIED", predicted_risk="unknown",
             extraction_review=True, lookup_interrupted=True),
        dict(category="real:test", label="negative", status="OK", predicted_risk="none"),
    ]
    result = br.compute_metrics(rows, total_seconds=0)
    assert result["exit_criteria"]["recall_retracted_eq_100"] is None
    assert result["applicable_criteria_passed"] and not result["all_exit_criteria_passed"]
    assert result["real_review_count"] == 2
    assert result["real_interrupted"] == 1
    assert "Untested criteria" in br.render_summary_markdown(result, mode="offline")
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    assert br.main(["--dataset", str(empty), "--strict"]) == 1
    assert br.main(["--real-snapshot", str(empty), "--release"]) == 1


def test_release_requires_distinct_snapshot_rows(tmp_path):
    sample = br.DEFAULT_ADVERSARIAL_PATH.with_name("real_public_recorded.jsonl")
    row = sample.read_text().splitlines()[0]
    path = tmp_path / "duplicate.jsonl"
    path.write_text(row + "\n" + row + "\n")
    result = br.run_offline_mode(br.DEFAULT_ADVERSARIAL_PATH, real_snapshot_path=path)
    assert not result["metrics"]["release_gate_passed"]
    assert "Complete offline release gate | NOT PASSED" in result["summary_md"]


def test_collect_retains_papers_with_no_extracted_entries_and_manual_cases(tmp_path):
    spec = tmp_path / "papers.json"
    spec.write_text(json.dumps([{"arxiv_id": "2501.00001v1"}, {"arxiv_id": "2501.00002v1"}]))
    manual = {"ID": "unparsed", "title": "", "_unparsed_reference": True, "_extraction_review": True}
    with patch.object(br, "fetch_arxiv_paper", side_effect=[{"entries": []}, {"entries": [manual]}]):
        result = br.run_collect_mode(spec, out_dir=tmp_path, use_cache=False)
    assert result["metrics"]["papers_without_entries"] == 1
    assert result["metrics"]["real_review_count"] == 1
    assert result["metrics"]["real_interrupted"] == 0
    assert [p["sampled"] for p in br.load_jsonl(tmp_path / "paper_manifest.jsonl")] == [0, 1]
    assert result["snapshots"][0]["entry"] == manual
