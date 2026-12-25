"""Unit tests for workflow/runner.py, decomposed pipeline/followup routing, and CLI index subcommands."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.workflow import cli, pipeline, runner

# ── workflow/runner.py tests ─────────────────────────────────────────────────


def test_resolve_remote_intake_dispatches_all_remote_kinds_and_skips_local(
    tmp_path: Path,
) -> None:
    local_bib = tmp_path / "refs.bib"
    local_bib.write_text("@article{k, title={Local}}\n", encoding="utf-8")
    assert runner.resolve_remote_intake(str(local_bib)) is None
    assert runner.resolve_remote_intake("not-a-remote-spec") is None

    calls: list[tuple[str, str, str]] = []

    def fake_arxiv(spec: str, *, grobid_url: str = "") -> dict[str, Any]:
        calls.append(("arxiv", spec, grobid_url))
        return {
            "filename": spec,
            "source_kind": "arxiv_bbl",
            "entries": [{"ID": "a1", "title": "Paper A"}],
            "diagnostics": [],
            "raw_bib": None,
            "citation_contexts": {"a1": [{"sentence": "see [1]"}]},
        }

    def fake_openreview(spec: str) -> dict[str, Any]:
        # Single-argument legacy mock without grobid_url parameter
        calls.append(("openreview", spec, ""))
        return {
            "filename": spec,
            "entries": [{"ID": "o1", "title": "Paper O"}],
            "diagnostics": [],
        }

    def fake_pdf(spec: str, *, grobid_url: str = "") -> dict[str, Any]:
        calls.append(("pdf_url", spec, grobid_url))
        return {
            "filename": "paper.pdf",
            "source_kind": "remote_pdf",
            "entries": [{"ID": "p1", "title": "Paper P"}],
            "diagnostics": [],
        }

    arx = runner.resolve_remote_intake(
        "arxiv:2401.12345",
        grobid_url="http://127.0.0.1:8070",
        arxiv_fetcher=fake_arxiv,
    )
    assert arx is not None
    assert arx["remote_kind"] == "arxiv"
    assert arx["source_kind"] == "arxiv_bbl"
    assert arx["raw_bib"] == ""
    assert arx["citation_contexts"] == {"a1": [{"sentence": "see [1]"}]}

    orv = runner.resolve_remote_intake(
        "openreview:AbCdEf1234",
        openreview_fetcher=fake_openreview,
    )
    assert orv is not None
    assert orv["remote_kind"] == "openreview"
    assert orv["source_kind"] == "openreview_pdf"
    assert orv["entries"][0]["ID"] == "o1"

    pdf = runner.resolve_remote_intake(
        "https://example.org/files/paper.pdf",
        grobid_url="http://127.0.0.1:8070",
        pdf_url_fetcher=fake_pdf,
    )
    assert pdf is not None
    assert pdf["remote_kind"] == "pdf_url"
    assert pdf["filename"] == "paper.pdf"

    assert calls == [
        ("arxiv", "arxiv:2401.12345", "http://127.0.0.1:8070"),
        ("openreview", "openreview:AbCdEf1234", ""),
        ("pdf_url", "https://example.org/files/paper.pdf", "http://127.0.0.1:8070"),
    ]


def test_run_parallel_followup_progress_errors_and_force_keys() -> None:
    entries = [
        {"ID": "ok1", "ENTRYTYPE": "article", "title": "Already OK"},
        {"ID": "w1", "ENTRYTYPE": "article", "title": "Warn 1"},
        {"ID": "w2", "ENTRYTYPE": "article", "title": "Warn 2"},
        {"ID": "man1", "ENTRYTYPE": "misc", "title": ""},
    ]
    results = [
        {"key": "ok1", "status": "OK", "issue_details": []},
        {"key": "w1", "status": "NOT_FOUND", "issue_details": []},
        {"key": "w2", "status": "ERROR", "issue_details": []},
        {"key": "man1", "status": "UNVERIFIED", "manual_only": True, "issue_details": []},
    ]

    progress_events: list[tuple[int, int]] = []
    seen_runtimes: list[Any] = []
    lock = threading.Lock()

    def fake_review(
        entry: dict[str, Any], res: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        with lock:
            seen_runtimes.append(sources.current_runtime())
        if entry["ID"] == "w2":
            raise RuntimeError("boom")
        return {
            **res,
            "follow_up": {
                "outcome": "SUPPORTED",
                "completed": True,
                "prefix": kwargs.get("evidence_prefix"),
            },
        }

    rt = sources.Runtime(cache_dir=None)
    with sources.use_runtime(rt):
        out = runner.run_parallel_followup(
            entries,
            results,
            max_workers=2,
            on_progress=lambda done, total: progress_events.append((done, total)),
            lang="en",
            evidence_prefix="job-9",
            review_fn=fake_review,
        )

    assert out is results
    assert "follow_up" not in results[0]
    assert results[1]["follow_up"]["outcome"] == "SUPPORTED"
    assert results[1]["follow_up"]["prefix"] == "job-9"
    assert results[2]["follow_up"]["outcome"] == "UNVERIFIED"
    assert "follow_up" not in results[3]
    assert sorted(progress_events) == [(1, 2), (2, 2)]
    assert len(seen_runtimes) == 2 and all(r is rt for r in seen_runtimes)

    # force_keys forces review of an OK entry while still skipping manual_only
    forced_seen: list[str] = []
    runner.run_parallel_followup(
        entries,
        results,
        max_workers=1,
        force_keys={"ok1", "man1"},
        lang="en",
        review_fn=lambda e, r, **_kw: (forced_seen.append(e["ID"]) or {**r, "forced": True}),
    )
    assert forced_seen == ["ok1"]
    assert results[0].get("forced") is True


def test_run_parallel_followup_respects_cancellation() -> None:
    entries = [{"ID": f"k{i}", "ENTRYTYPE": "article", "title": f"P{i}"} for i in range(4)]
    results = [{"key": f"k{i}", "status": "NOT_FOUND", "issue_details": []} for i in range(4)]

    # Pre-cancelled: zero reviews executed
    called: list[str] = []
    runner.run_parallel_followup(
        entries,
        results,
        max_workers=2,
        should_cancel=lambda: True,
        review_fn=lambda e, r, **_kw: (called.append(e["ID"]) or r),
    )
    assert called == []

    # Cancel mid-run in sequential mode after first entry
    cancelled_flag = False
    progress: list[tuple[int, int]] = []

    def review_and_cancel(entry: dict[str, Any], res: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        nonlocal cancelled_flag
        called.append(entry["ID"])
        cancelled_flag = True
        return {**res, "follow_up": {"outcome": "SUPPORTED", "completed": True}}

    runner.run_parallel_followup(
        entries,
        results,
        max_workers=1,
        should_cancel=lambda: cancelled_flag,
        on_progress=lambda done, total: progress.append((done, total)),
        review_fn=review_and_cancel,
    )
    assert called == ["k0"]
    assert progress == [(1, 4)]
    assert "follow_up" in results[0]
    assert "follow_up" not in results[1]


# ── Decomposed pipeline.py Retraction Watch & Physics/Math Tier-2 routing ────


def _patch_empty_registries(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "fetch_crossref_doi",
        "fetch_datacite_doi",
        "fetch_arxiv_metadata",
        "fetch_pmid",
        "webpage_metadata",
        "lookup_retraction_watch",
    ):
        monkeypatch.setattr(sources, name, lambda *_a, **_kw: None, raising=False)
    for name in (
        "search_crossref_title",
        "search_openalex_title",
        "search_arxiv_candidates",
        "search_openreview",
        "search_datacite_title",
        "search_acl_anthology",
        "search_dblp",
        "search_semantic_scholar",
        "search_europe_pmc",
        "search_openlibrary_books",
        "search_inspire_hep",
        "search_zbmath",
        "repository_records",
    ):
        monkeypatch.setattr(sources, name, lambda *_a, **_kw: [], raising=False)


def test_pipeline_retraction_watch_propagates_retracted_to_compare_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_empty_registries(monkeypatch)
    crossref_rec = {
        "source": "crossref",
        "title": "Fabricated Clinical Trial Outcomes",
        "authors": ["Alice Smith", "Bob Jones"],
        "year": "2022",
        "venue": "Journal of Medicine",
        "doi": "10.1000/fake-trial",
        "url": "https://doi.org/10.1000/fake-trial",
        "retracted": False,
    }
    monkeypatch.setattr(sources, "fetch_crossref_doi", lambda doi: crossref_rec)
    monkeypatch.setattr(
        sources,
        "lookup_retraction_watch",
        lambda *, doi="", pmid="", title="", runtime=None: {
            "source": "retraction_watch",
            "retracted": True,
            "expression_of_concern": False,
            "retraction_nature": "Retraction",
            "retraction_notice": "Retracted due to fabricated patient data",
            "retraction_doi": "10.1000/fake-trial-retract",
            "retraction_date": "2024-03-10",
            "retraction_reason": "Falsification/Fabrication of Data",
            "record_id": "RW-999",
        },
        raising=False,
    )

    entry = {
        "ID": "trial2022",
        "ENTRYTYPE": "article",
        "title": "Fabricated Clinical Trial Outcomes",
        "author": "Alice Smith and Bob Jones",
        "year": "2022",
        "doi": "10.1000/fake-trial",
    }
    res = pipeline.verify_reference(entry, lang="en")
    assert res["retracted"] is True
    assert res["status"] == "ERROR"
    assert any(d["code"] == "RETRACTED" for d in res["issue_details"])
    assert res["hallucination_risk"]["level"] == "high"
    assert "Retraction Watch" in res["api_data"]["retraction_notice"]
    assert any(t["source"] == "retraction_watch" and t["outcome"] == "found" for t in res["source_trace"])
    # Original cached dict must not be mutated in-place
    assert crossref_rec["retracted"] is False


def test_pipeline_retraction_watch_expression_of_concern_and_missing_db_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_empty_registries(monkeypatch)
    crossref_rec = {
        "source": "crossref",
        "title": "Clean Paper Under Review",
        "authors": ["Ada Lovelace"],
        "year": "2023",
        "doi": "10.1000/clean",
        "url": "https://doi.org/10.1000/clean",
        "retracted": False,
    }
    monkeypatch.setattr(sources, "fetch_crossref_doi", lambda doi: crossref_rec)
    entry = {
        "ID": "clean2023",
        "ENTRYTYPE": "article",
        "title": "Clean Paper Under Review",
        "author": "Ada Lovelace",
        "year": "2023",
        "doi": "10.1000/clean",
    }

    # 1. Absent DB -> silent None, no retraction_watch trace entry, status OK
    res_clean = pipeline.verify_reference(entry, lang="en")
    assert res_clean["status"] == "OK"
    assert res_clean["retracted"] is False
    assert all(t["source"] != "retraction_watch" for t in res_clean["source_trace"])

    # 2. Expression of concern -> annotated without marking retracted=True
    monkeypatch.setattr(
        sources,
        "lookup_retraction_watch",
        lambda **_kw: {
            "source": "retraction_watch",
            "retracted": False,
            "expression_of_concern": True,
            "retraction_nature": "Expression of concern",
            "retraction_notice": "Editorial expression of concern",
        },
        raising=False,
    )
    res_eoc = pipeline.verify_reference(entry, lang="en")
    assert res_eoc["retracted"] is False
    assert res_eoc["api_data"]["expression_of_concern"] is True


def test_pipeline_tier2_routes_inspire_hep_only_for_physics_hints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_empty_registries(monkeypatch)
    inspire_calls: list[dict[str, Any]] = []
    zbmath_calls: list[dict[str, Any]] = []

    def fake_inspire(title: str, *, author: str = "", year: str = "", rows: int = 5) -> list[dict[str, Any]]:
        inspire_calls.append({"title": title, "author": author, "year": year, "rows": rows})
        return [
            {
                "source": "inspire_hep",
                "title": "String Dualities in Four Dimensions",
                "authors": ["Edward Witten"],
                "year": "1995",
                "venue": "Phys. Rev. D",
                "url": "https://inspirehep.net/literature/394793",
            }
        ]

    def fake_zbmath(title: str, *, author: str = "", year: str = "", rows: int = 5) -> list[dict[str, Any]]:
        zbmath_calls.append({"title": title, "author": author, "year": year, "rows": rows})
        return []

    monkeypatch.setattr(sources, "search_inspire_hep", fake_inspire, raising=False)
    monkeypatch.setattr(sources, "search_zbmath", fake_zbmath, raising=False)

    # 1. Physics venue hint unresolved in Tier 1 -> routes to INSPIRE-HEP in Tier 2
    phys_entry = {
        "ID": "witten1995",
        "ENTRYTYPE": "article",
        "title": "String Dualities in Four Dimensions",
        "author": "Edward Witten",
        "year": "1995",
        "journal": "Phys. Rev. D",
    }
    res_phys = pipeline.verify_reference(phys_entry, lang="en")
    assert res_phys["status"] == "OK"
    assert res_phys["source"] == "inspire_hep"
    assert len(inspire_calls) == 1
    assert inspire_calls[0]["rows"] == 5
    assert zbmath_calls == []

    # 2. CS venue unresolved in Tier 1 -> neither INSPIRE-HEP nor zbMATH called
    inspire_calls.clear()
    cs_entry = {
        "ID": "cs2024",
        "ENTRYTYPE": "inproceedings",
        "title": "Unrelated Machine Learning Pretraining Paper",
        "author": "Jane Doe",
        "year": "2024",
        "booktitle": "NeurIPS",
    }
    pipeline.verify_reference(cs_entry, lang="en")
    assert inspire_calls == []
    assert zbmath_calls == []

    # 3. Physics entry already resolved OK in Tier 1 -> Tier 2 INSPIRE-HEP NOT called
    monkeypatch.setattr(
        sources,
        "search_crossref_title",
        lambda *_a, **_kw: [
            {
                "source": "crossref",
                "title": "String Dualities in Four Dimensions",
                "authors": ["Edward Witten"],
                "year": "1995",
                "venue": "Phys. Rev. D",
                "url": "https://doi.org/10.1103/physrevd.1",
            }
        ],
    )
    res_t1 = pipeline.verify_reference(phys_entry, lang="en")
    assert res_t1["status"] == "OK"
    assert res_t1["source"] == "crossref"
    assert inspire_calls == []


def test_pipeline_tier2_routes_zbmath_only_for_math_hints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_empty_registries(monkeypatch)
    zbmath_calls: list[dict[str, Any]] = []
    inspire_calls: list[dict[str, Any]] = []

    def fake_zbmath(title: str, *, author: str = "", year: str = "", rows: int = 5) -> list[dict[str, Any]]:
        zbmath_calls.append({"title": title, "author": author, "year": year, "rows": rows})
        return [
            {
                "source": "zbmath",
                "title": "Bounded Gaps Between Primes",
                "authors": ["Yitang Zhang"],
                "year": "2014",
                "venue": "Ann. Math.",
                "url": "https://zbmath.org/?q=an:1290.11128",
            }
        ]

    monkeypatch.setattr(sources, "search_zbmath", fake_zbmath, raising=False)
    monkeypatch.setattr(
        sources,
        "search_inspire_hep",
        lambda *a, **kw: (inspire_calls.append(kw) or []),
        raising=False,
    )

    math_entry = {
        "ID": "zhang2014",
        "ENTRYTYPE": "article",
        "title": "Bounded Gaps Between Primes",
        "author": "Yitang Zhang",
        "year": "2014",
        "journal": "Ann. Math.",
    }
    res = pipeline.verify_reference(math_entry, lang="en")
    assert res["status"] == "OK"
    assert res["source"] == "zbmath"
    assert len(zbmath_calls) == 1
    assert inspire_calls == []

    # Also match math.* arXiv category hint
    zbmath_calls.clear()
    math_arxiv_entry = {
        "ID": "math_ag",
        "ENTRYTYPE": "misc",
        "title": "Derived Algebraic Geometry Notes",
        "author": "Jacob Lurie",
        "year": "2011",
        "primaryclass": "math.AG",
    }
    pipeline.verify_reference(math_arxiv_entry, lang="en")
    assert len(zbmath_calls) == 1


# ── CLI `index status` and `index update` tests ──────────────────────────────


def test_cli_index_status_reports_acl_and_retraction_watch(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cli,
        "inspect_acl_index",
        lambda index_path=None: {
            "ready": True,
            "path": "/tmp/acl_anthology.sqlite3",
            "count": 95000,
            "built_at": 1700000000.0,
        },
    )
    monkeypatch.setattr(
        sources,
        "inspect_retraction_watch_index",
        lambda runtime=None: {
            "exists": True,
            "path": "/tmp/retraction_watch.sqlite3",
            "records": 52000,
            "updated_at": "2026-01-01T00:00:00Z",
            "size_bytes": 4_200_000,
        },
        raising=False,
    )

    rc_json = cli.main(["index", "status", "--json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["acl_anthology"]["ready"] is True
    assert payload["acl_anthology"]["records"] == 95000
    assert payload["retraction_watch"]["ready"] is True
    assert payload["retraction_watch"]["records"] == 52000

    rc_table = cli.main(["index", "status"])
    assert rc_table == 0
    table_out = capsys.readouterr().out
    assert "ACL Anthology" in table_out
    assert "Retraction Watch" in table_out
    assert "95000" in table_out
    assert "52000" in table_out


def test_cli_index_update_flags_preserve_default_and_support_retraction_watch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acl_calls: list[Any] = []
    rw_calls: list[dict[str, Any]] = []

    monkeypatch.setattr(
        sources,
        "update_acl_index",
        lambda index_path=None: (acl_calls.append(index_path) or {"count": 10}),
    )
    monkeypatch.setattr(
        sources,
        "update_retraction_watch_index",
        lambda runtime=None, csv_url=None: (
            rw_calls.append({"runtime": runtime, "csv_url": csv_url}) or {"records": 20}
        ),
        raising=False,
    )

    # 1. Default `citesieve index update` updates ONLY ACL Anthology (backward-compatible)
    with patch.object(cli, "_default_cache_dir", return_value=Path("/tmp/cs-cache")):
        assert cli.main(["index", "update"]) == 0
    assert len(acl_calls) == 1
    assert rw_calls == []

    # 2. `--retraction-watch` updates ONLY Retraction Watch
    acl_calls.clear()
    with patch.object(cli, "_default_cache_dir", return_value=Path("/tmp/cs-cache")):
        assert cli.main(["index", "update", "--retraction-watch"]) == 0
    assert acl_calls == []
    assert len(rw_calls) == 1

    # 3. `--all` updates BOTH ACL Anthology and Retraction Watch
    acl_calls.clear()
    rw_calls.clear()
    with patch.object(cli, "_default_cache_dir", return_value=Path("/tmp/cs-cache")):
        assert cli.main(["index", "update", "--all"]) == 0
    assert len(acl_calls) == 1
    assert len(rw_calls) == 1
