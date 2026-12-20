"""Validate raw-only entries and preserve manual review behavior across job retries."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.workflow import jobs
from citesieve.workflow.pipeline import verify_reference


@pytest.mark.parametrize("raw", [None, "", "  ", 123, {}])
def test_flagged_unparsed_entry_requires_actual_raw_text(raw) -> None:
    with pytest.raises(ValueError, match="_raw_reference"):
        jobs.validate_entries([{"ID": "raw", "_unparsed_reference": True, "_raw_reference": raw}])


def test_only_explicit_unparsed_flag_accepts_raw_only_entry() -> None:
    raw_only = {"ID": "raw", "_raw_reference": "A. Author (unpublished)"}
    with pytest.raises(ValueError, match="lacks"):
        jobs.validate_entries([raw_only])
    with pytest.raises(ValueError, match="flag"):
        jobs.validate_entries([{**raw_only, "_unparsed_reference": "true"}])
    valid = {**raw_only, "_unparsed_reference": True}
    assert jobs.validate_entries([valid]) == [valid]


def test_job_manual_only_reference_is_not_retried(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    raw = "A. Author, private communication."
    entry = {
        "ID": "manual", "ENTRYTYPE": "misc", "_raw_reference": raw,
        "_unparsed_reference": True, "_extraction_review": True,
    }

    def unexpected(*args, **kwargs):
        raise AssertionError("Manual-only references never need external lookups or follow-up")

    monkeypatch.setattr(jobs, "review_reference", unexpected)
    monkeypatch.setattr(sources, "search_crossref_title", unexpected)
    monkeypatch.setattr(sources, "search_crossref_locator", unexpected)
    monkeypatch.setattr(sources, "webpage_metadata", unexpected)
    with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")):
        manager = jobs.AuditJobs(state_dir=tmp_path)
        try:
            job_id = manager.start({
                "entries": [entry],
                "settings": {"follow_up": True, "cache": False},
            })
            deadline = time.monotonic() + 5
            while manager.get(job_id)["status"] in manager.ACTIVE:
                if time.monotonic() >= deadline:
                    pytest.fail("Manual-only job did not complete")
                time.sleep(0.01)
            snapshot = manager.get(job_id)
            assert snapshot["status"] == "completed"
            ref, = snapshot["report"]["references"]
            assert ref["manual_only"] is True
            assert ref["status"] == "UNVERIFIED"
            assert ref["hallucination_risk"]["level"] == "unknown"
            assert ref["raw_reference"] == raw
            assert ref["source_trace"] == []
            assert not any(ref.get("follow_up") or [])
            for payload in (None, {"keys": ["manual"]}):
                assert manager.continue_followup(job_id, payload)["target_keys"] == []
            assert manager.get(job_id)["status"] == "completed"
        finally:
            manager.close()


def test_titleless_url_only_reference_checks_the_declared_url_without_academic_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "https://example.org/resource"
    entry = jobs.validate_entries([{
        "ID": "web", "ENTRYTYPE": "misc", "title": "", "url": url,
        "_raw_reference": url, "_extraction_review": True,
    }])[0]

    def unexpected(*args, **kwargs):
        raise AssertionError("URL-only reference must not launch academic title searches")

    for name in ("search_crossref_title", "search_openalex_title", "search_arxiv_candidates",
                 "search_openreview", "search_crossref_locator", "repository_records"):
        monkeypatch.setattr(sources, name, unexpected)

    def webpage(candidate):
        assert candidate == url
        return {"source": "webpage", "url": url, "title": "Example Resource"}

    monkeypatch.setattr(sources, "webpage_metadata", webpage)
    with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")):
        ref = verify_reference(entry, lang="en")
    assert not ref.get("manual_only")
    assert ref["source"] == "webpage"
    assert ref["api_data"]["title"] == "Example Resource"
    assert ref["evidence_url"] == url
    assert any(item["source"] == "webpage" and item["outcome"] == "found" for item in ref["source_trace"])
