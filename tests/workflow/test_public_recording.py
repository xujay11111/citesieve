"""Regression coverage for the public bibliography recording and playback."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import benchmark_runner as runner  # noqa: E402
from scripts import capture_public_replay as capture  # noqa: E402

# Recorded rows whose outcomes improved after generalized corroboration and HTML-tag stripping.
_IMPROVED_RECORDED_OUTCOMES: dict[str, dict[str, str]] = {
    "2612.13701v1:peva": {"status": "OK", "predicted_risk": "none"},
    "2612.13701v1:diamond": {"status": "OK", "predicted_risk": "none"},
    "2612.13621v1:mao2022multiscan": {"status": "OK", "predicted_risk": "none"},
    "2612.13594v1:succi2002": {"status": "OK", "predicted_risk": "none"},
}

# Recorded holdout_round2 row whose outcome improved after acronym-digit normalization (icd9 vs ICD 9th).
_IMPROVED_ROUND2_OUTCOMES: dict[str, dict[str, str]] = {
    "1801.01204v1:icd9": {"status": "UNVERIFIED", "predicted_risk": "unknown"},
}


def test_recording_preserves_inputs_and_observed_queries():
    previous = runner.load_jsonl(ROOT / "benchmarks/real_public_replay.jsonl")
    current = runner.load_jsonl(ROOT / "benchmarks/real_public_recorded.jsonl")
    assert len(current) == 50
    for old, recorded in zip(previous, current, strict=True):
        for key in ("id", "entry", "paper", "discipline", "category", "label", "source_kind"):
            assert old[key] == recorded[key]
        replay = runner._run_offline_single(recorded)
        assert replay["replay_status"] == "evaluated", recorded["id"]
        overrides = _IMPROVED_RECORDED_OUTCOMES.get(recorded["id"], {})
        for key in ("status", "predicted_risk", "source"):
            expected_val = overrides.get(key, recorded[key])
            assert replay[key] == expected_val, recorded["id"]
        observed_trace = sorted((r["source"], r["outcome"]) for r in replay["source_trace"])
        if recorded["id"] == "2612.13594v1:succi2002":
            # HTML-tag stripping resolves succi2002 as OK in Tier 1, skipping Tier 2 fallback queries.
            assert observed_trace == [
                ("arxiv_title", "failed"),
                ("crossref_title", "found"),
                ("openalex_title", "skipped"),
                ("openreview_title", "found"),
            ]
        else:
            expected = sorted((r["source"], r["outcome"]) for r in recorded["source_trace"])
            assert observed_trace == expected


def test_compact_candidate_preserves_public_identity_without_request_secrets():
    candidate = {
        "title": "One Paper",
        "url": "https://openreview.net/forum?id=Ab_1-2&api_key=secret#note",
        "abstract": "unneeded",
        "metadata_url": "https://example.org?token=private",
    }
    assert capture.compact_record(candidate) == {
        "title": "One Paper", "url": "https://openreview.net/forum?id=Ab_1-2"
    }
    assert capture.compact_record({"title": "Two", "url": "https://example.org/?key=hidden"}) == {
        "title": "Two", "url": "https://example.org/"
    }


def test_recording_distinguishes_registry_error_from_an_explicit_miss(monkeypatch):
    def unavailable(doi):
        raise runner.sources.ApiRequestError("HTTP 503 private metadata")

    monkeypatch.setattr(runner.sources, "fetch_crossref_doi", unavailable)
    monkeypatch.setattr(runner.sources, "fetch_datacite_doi", lambda doi: None)
    row = capture.capture_case({
        "id": "public", "label": "negative", "entry": {"ID": "sample", "doi": "10.1234/missing"}
    })
    assert row["api_errors"] == {"crossref_doi": "HTTP 503"}
    assert row["recorded_sources"] == {"datacite_doi": None}
    assert runner._run_offline_single(row)["predicted_risk"] == row["predicted_risk"]


@pytest.mark.parametrize("outcome", ["found", "no_match", "failed"])
def test_locator_recording_replays_exact_article_number_without_network(monkeypatch, outcome):
    record = {
        "source": "crossref", "title": "Public paper", "year": "2020",
        "authors": ["Jane Doe"], "venue": "Physical Review C", "volume": "101",
        "doi": "10.1103/physrevc.101.012345", "pages": "012345-012350", "article_number": "012345",
        "crossref_type": "journal-article", "entry_type": "article", "retracted": False,
    }
    observed = []

    def lookup(query):
        observed.append(query)
        if outcome == "failed":
            raise runner.sources.ApiRequestError("HTTP 503")
        if outcome == "no_match":
            raise runner.sources.SourceNotFound("No candidate")
        return [record]

    monkeypatch.setattr(runner.sources, "search_crossref_locator", lookup)
    row = capture.capture_case({"id": "locator", "label": "negative", "entry": {
        "ID": "sample", "ENTRYTYPE": "article", "title": "", "author": "J. Doe",
        "journal": "Phys. Rev. C", "volume": "101", "pages": "012345", "year": "2020",
        "_extraction_review": True,
    }})
    assert observed == ["Physical Review C 101 012345 2020 Doe"]
    trace = [item for item in row["source_trace"] if item["source"] == "crossref_bibliographic"]
    assert len(trace) == 1 and trace[0]["outcome"] == outcome
    if outcome == "found":
        assert row["recorded_sources"]["crossref_bibliographic"][0]["article_number"] == "012345"
    elif outcome == "failed":
        assert row["api_errors"]["crossref_bibliographic"] == "HTTP 503"
    else:
        assert row["recorded_sources"]["crossref_bibliographic"] == []
    replay = runner._run_offline_single(row)
    assert replay["replay_status"] == "evaluated"
    assert replay["status"] == row["status"]
    assert replay["predicted_risk"] == row["predicted_risk"]
    assert capture.compact_locator_lookup(replay) == row["locator_lookup"]
    assert len(observed) == 1



def test_recording_and_replay_distinguish_arxiv_history_bases(monkeypatch):
    calls = ["2501.00001", "2501.00002", "2501.00003"]
    records = [{"source": "arxiv", "arxiv_id": "2501.00001v1", "title": "Paper A"}]
    observed = []

    def history(base, **kwargs):
        if base == calls[1]:
            raise runner.sources.ApiRequestError("HTTP 429")
        return records if base == calls[0] else []

    def verify(entry, **kwargs):
        for base in calls:
            try:
                observed.append(runner.sources.arxiv_history_metadata(base))
            except runner.sources.ApiRequestError as exc:
                observed.append(str(exc))
        return {"status": "OK", "hallucination_risk": {"level": "none"}}

    monkeypatch.setattr(runner.sources, "arxiv_history_metadata", history)
    monkeypatch.setattr(runner, "verify_reference", verify)
    row = capture.capture_case({"id": "public", "label": "negative", "entry": {"ID": "sample"}})
    assert row["recorded_sources"]["arxiv_history"]["by_base"] == {
        calls[0]: {"response": records},
        calls[1]: {"error": "HTTP 429"},
        calls[2]: {"response": []},
    }
    assert observed == [records, "HTTP 429", []]
    observed.clear()
    assert runner._run_offline_single(row)["replay_status"] == "evaluated"
    assert observed == [records, "HTTP 429", []]

    del row["recorded_sources"]["arxiv_history"]["by_base"][calls[2]]
    observed.clear()
    replay = runner._run_offline_single(row)
    assert replay["replay_status"] == "partial"
    assert replay["missing_adapters"] == ["arxiv_history"]
    assert replay["pass"] is None

    # Older records can supply one history response, but cannot supply
    # distinct responses for several requested works.
    row["recorded_sources"]["arxiv_history"] = records
    observed.clear()
    assert runner._run_offline_single(row)["replay_status"] == "partial"
    assert observed[0] == records


def test_standalone_url_in_candidate_title_drops_query_and_fragment():
    assert capture.compact_record({"title": "https://example.org/data?token=test#discard"}) == {
        "title": "https://example.org/data"
    }


def test_holdout_recordings_preserve_distinct_inputs_and_replay_outcomes():
    pilot = runner.load_jsonl(ROOT / "benchmarks/holdout_public.jsonl")
    corrected = runner.load_jsonl(ROOT / "benchmarks/physics_recheck.jsonl")
    assert len({row["id"] for row in pilot}) == len(pilot) == 15
    original = {row["id"]: row["entry"] for row in pilot if row["discipline"] == "physics"}
    assert len(corrected) == 5
    assert {row["id"] for row in corrected} == original.keys()
    for row in corrected:
        assert row["entry"]["author"]
        assert row["entry"]["title"] != original[row["id"]]["title"]
    for row in pilot + corrected:
        replay = runner._run_offline_single(row)
        assert replay["replay_status"] == "evaluated"
        for key in ("source", "status", "predicted_risk"):
            assert replay[key] == row[key], row["id"]


def test_second_pilot_keeps_year_only_baseline_and_separate_nlp_recheck():
    pilot = runner.load_jsonl(ROOT / "benchmarks/holdout_round2.jsonl")
    corrected = runner.load_jsonl(ROOT / "benchmarks/nlp_recheck.jsonl")
    assert len({r["id"] for r in pilot}) == len(pilot) == 11
    original = {r["id"] for r in pilot if r["entry"]["title"].isdigit()}
    assert len(corrected) == 3
    assert {r["id"] for r in corrected} == original
    assert all(not r["entry"]["title"].isdigit() for r in corrected)
    for row in pilot + corrected:
        replay = runner._run_offline_single(row)
        assert replay["replay_status"] == "evaluated"
        overrides = _IMPROVED_ROUND2_OUTCOMES.get(row["id"], {})
        for field in ("source", "status", "predicted_risk"):
            expected_val = overrides.get(field, row[field])
            assert replay[field] == expected_val, row["id"]


def test_deferred_lookup_distinct_from_new_http_error():
    from scripts.capture_public_replay import _failure_code

    assert _failure_code(Exception("HTTP 429 rate limited (source paused; cached results available)")) == "source_paused"
    assert _failure_code(Exception("HTTP 429 rate limited")) == "HTTP 429"


def test_fuzzy_figure_title_does_not_replace_paper_and_exact_components_remain_eligible():
    from scripts.replay_review_causes import replay_with_details

    from citesieve.workflow.pipeline import unrelated_component

    case = next(c for c in runner.load_jsonl(ROOT / "benchmarks/dated_bbl_recheck.jsonl")
                if c["entry"]["ID"] == "LSTM")
    row, (result,) = replay_with_details(case)
    assert row["replay_status"] == "evaluated"
    assert not result.get("api_data")
    assert any(c["selection"] == "rejected_component" for c in result["candidates"])
    component = {"title": "Figure 4: Long short-term memory.", "crossref_type": "component"}
    assert not unrelated_component(component["title"], component)
    assert not unrelated_component("Long short-term memory", dict(component, crossref_type="journal-article"))
