"""Regression checks using the separately recaptured public journal references."""

import json
from pathlib import Path

import pytest

from citesieve import sources
from citesieve.workflow.followup import needs_follow_up, review_reference
from citesieve.workflow.jobs import _review_evidence, validate_entries
from citesieve.workflow.pipeline import verify_reference

CASES = [json.loads(s) for s in (
    Path(__file__).resolve().parents[2] / "benchmarks/locator_recheck.jsonl"
).read_text().splitlines()]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["entry"]["ID"])
def test_journal_candidate_is_never_a_verified_record(case, monkeypatch):
    entry = validate_entries([case["entry"]])[0]
    hits = case["recorded_sources"]["crossref_bibliographic"]
    monkeypatch.setattr(sources, "search_crossref_locator", lambda query: hits + hits)
    result = verify_reference(entry)
    assert not needs_follow_up(result)
    assert result["status"] == "UNVERIFIED"
    assert result["hallucination_risk"]["level"] == "unknown"
    assert result["api_data"] is result["source"] is None
    assert result["original_fields"]["title"] == ""
    assert not result["bib_doi"]
    lookup = result["locator_lookup"]
    assert lookup["state"] == case["locator_lookup"]["state"]
    record, = lookup["records"]
    expected, = case["locator_lookup"]["records"]
    assert record["doi"] == expected["doi"]
    assert record["conflicts"] == expected.get("conflicts", [])
    assert result["checks"]["pages"]["input_value"] == entry["pages"]


def test_ambiguous_and_retry_do_not_silently_change_evidence(monkeypatch):
    case = CASES[-1]
    entry = case["entry"]
    hit = case["recorded_sources"]["crossref_bibliographic"][0]
    other = dict(hit, doi="10.1234/example", raw_id="10.1234/example",
                 url="https://doi.org/10.1234/example", retracted=True)
    monkeypatch.setattr(sources, "search_crossref_locator", lambda query: [hit, other])
    result = verify_reference(entry)
    lookup = result["locator_lookup"]
    assert lookup["state"] == "ambiguous"
    assert not result.get("retracted")
    assert "retracted" in lookup["records"][1]["conflicts"]
    evidence = _review_evidence(result)
    lookup["records"].reverse()
    assert evidence == _review_evidence(result)

    def fail(query):
        raise sources.ApiRequestError("timeout")

    monkeypatch.setattr(sources, "search_crossref_locator", fail)
    result["raw_reference"] = "sample"
    retry = review_reference(entry, result)
    assert retry["locator_lookup"] == dict(lookup, state="failed")
    assert retry["raw_reference"] == "sample"
    assert retry["source_trace"][-1]["outcome"] == "failed"
    assert _review_evidence(retry) != evidence
    monkeypatch.setattr(sources, "search_crossref_locator", lambda query: [dict(hit, volume="53")])
    assert review_reference(entry, retry)["locator_lookup"] == {"state": "empty", "records": []}
    with pytest.raises(ValueError):
        validate_entries([dict(entry, pages="")])


def test_truncated_author_locator_uses_only_exact_manual_candidate(monkeypatch):
    from citesieve.workflow.locator import candidate_records

    case = CASES[-1]
    entry = dict(case["entry"], author="R.B. Wiringa and others", _authors_truncated=True)
    hit = case["recorded_sources"]["crossref_bibliographic"][0]
    assert candidate_records(entry, [hit])[0]["conflicts"] == ["author"]
    monkeypatch.setattr(sources, "search_crossref_locator", lambda query: [hit])
    result = verify_reference(entry)
    assert result["status"] == "UNVERIFIED"
    assert result["api_data"] is result["source"] is None
    assert result["locator_lookup"]["state"] == "conflict"
    assert result["locator_lookup"]["records"][0]["conflicts"] == ["author"]

    assert not candidate_records(entry, [dict(hit, pages="1011")])
    assert not candidate_records(entry, [dict(hit, year="1989")])
    assert not candidate_records(entry, [dict(hit, volume="39")])
    assert not candidate_records(entry, [dict(hit, venue="Physical Review B")])
    assert not candidate_records(entry, [dict(hit, retracted=True)])
    assert not candidate_records(entry, [dict(hit, authors=["R. B. Wiringa"], author_names=None)])
    assert not candidate_records(entry, [dict(hit, authors=["J. R. Wiringa", "V. Fiks", "A. Fabrocini"],
                                             author_names=None)])


def test_candidate_filter_rejects_missing_conflicting_locators_and_unrelated_authors():
    from citesieve.workflow.locator import candidate_records

    case = CASES[-1]
    entry = case["entry"]
    hit = case["recorded_sources"]["crossref_bibliographic"][0]
    assert candidate_records(entry, [hit])
    missing_page = dict(
        hit, doi="10.1234/no-page", raw_id="10.1234/no-page", url="https://doi.org/10.1234/no-page",
        pages=None, article_number=None,
    )
    assert not candidate_records(entry, [missing_page])
    for changes in (
        {"article_number": "1011"},
        {"pages": "1011"},
        {"url": "https://doi.org/10.1234/mismatch"},
        {"year": None},
        {"retracted": None},
        {"authors": []},
        {"authors": ["R. B. Unknown", "V. Fiks", "A. Fabrocini"], "author_names": None},
        {"authors": ["R. C. Wiringa", "V. Fiks", "A. Fabrocini"], "author_names": None},
    ):
        assert not candidate_records(entry, [dict(hit, **changes)])

    complete_entry = dict(entry, author="Robert Bruce Wiringa and V. Fiks and A. Fabrocini")
    differing_given = dict(hit, authors=["Richard Bruce Wiringa", "V. Fiks", "A. Fabrocini"],
                           author_names=None)
    assert not candidate_records(complete_entry, [differing_given])
