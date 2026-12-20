"""Exercise review confirmations against changing job evidence and restored reports."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from citesieve.workflow import jobs


def _wait(manager: jobs.AuditJobs, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        snap = manager.get(job_id)
        if snap["status"] not in manager.ACTIVE:
            return snap
        time.sleep(0.01)
    pytest.fail("Audit job did not settle")


def _verify(entries: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    return [
        {
            "key": entry["ID"],
            "status": "WARNING",
            "source": "crossref",
            "api_data": {
                "title": entry["title"], "authors": ["Jane Doe"], "year": "2026",
                "doi": "10.1000/original",
            },
            "issue_details": [],
            "checks": {},
            "corroborating_records": [
                {"source": "crossref", "title": entry["title"], "year": "2026",
                 "doi": "10.1000/original", "url": "https://doi.org/10.1000/original"},
                {"source": "openreview", "title": entry["title"], "year": "2026",
                 "url": "https://openreview.net/forum?id=original"},
            ],
            "source_trace": [
                {"source": "search", "outcome": "found", "elapsed_ms": 50},
                {"source": "lookup", "outcome": "found", "elapsed_ms": 100},
            ],
            "follow_up": {
                "outcome": "NEEDS_REVIEW",
                "completed": True,
                "evidence": [
                    {"evidence_id": "1", "record": {"title": "A Paper"}},
                    {"evidence_id": "2", "record": {"title": "Another Paper"}},
                ],
            },
        }
        for entry in entries
    ]


_PAYLOAD = {
    "entries": [{"ID": "first", "title": "A Paper"}, {"ID": "second", "title": "Another Paper"}],
    "settings": {"follow_up": False, "cache": False},
}


@pytest.mark.parametrize("change", ["metadata", "publication_dates", "evidence", "risk", "status", "issues", "outcome", "corroborating_records", "telemetry"])
def test_followup_rechecks_confirmation_on_published_evidence(
    change: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reviewing = threading.Event()
    finish_review = threading.Event()

    def review(entry: dict[str, Any], ref: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        reviewing.set()
        if not finish_review.wait(5):
            raise RuntimeError("test did not unblock follow-up")
        if change == "metadata":
            ref["api_data"]["title"] = "Different Paper"
            ref["api_data"]["authors"] = ["John Doe"]
            ref["api_data"]["year"] = "2024"
            ref["api_data"]["doi"] = "10.1000/changed"
        elif change == "publication_dates":
            ref["api_data"]["publication_dates"] = {"print": "2024"}
        elif change == "evidence":
            ref["follow_up"]["evidence"][0]["record"]["retraction_notice"] = "Retracted by publisher"
        elif change == "risk":
            ref["retracted"] = True
        elif change == "status":
            ref["status"] = "ERROR"
        elif change == "issues":
            ref["issue_details"] = [
                {"code": "YEAR_MISMATCH", "field": "year", "severity": "warning", "message": "Year differs"}
            ]
        elif change == "outcome":
            ref["follow_up"]["outcome"] = "UNVERIFIED"
        elif change == "corroborating_records":
            ref["corroborating_records"][1]["url"] = "https://openreview.net/forum?id=changed"
        else:
            ref["source_trace"].reverse()
            ref["source_trace"][0].update(cached=True, elapsed_ms=1)
            ref["follow_up"]["checked_at"] = "2026-12-20T08:00:00+00:00"
            ref["follow_up"]["evidence"].reverse()
            ref["corroborating_records"].reverse()
            ref["corroborating_records"][0].update(cached=True, elapsed_ms=1)
        return ref

    monkeypatch.setattr(jobs, "verify_entries", _verify)
    monkeypatch.setattr(jobs, "review_reference", review)
    manager = jobs.AuditJobs(state_dir=tmp_path)
    try:
        job_id = manager.start(_PAYLOAD)
        assert _wait(manager, job_id)["status"] == "completed"
        manager.acknowledge(job_id, {"key": "second", "acknowledged": True})

        manager.continue_followup(job_id, {"keys": ["first"]})
        assert reviewing.wait(5)
        with pytest.raises(ValueError, match="already running"):
            manager.continue_followup(job_id, {"keys": ["second"]})
        with pytest.raises(jobs.JobNotCompletedError):
            manager.export(job_id, "json")
        manager.acknowledge(job_id, {"key": "first", "acknowledged": True, "note": "Checked print edition"})
        finish_review.set()
        snap = _wait(manager, job_id)
        assert snap["status"] == "completed"
        assert snap["acknowledgements"]["first"]["acknowledged"] is (change == "telemetry")
        assert snap["acknowledgements"]["first"]["note"] == "Checked print edition"
        assert snap["acknowledgements"]["second"]["acknowledged"] is True
        exported = json.loads(manager.export(job_id, "json")[0])
        assert bool(exported["references"][0].get("acknowledged")) is (change == "telemetry")
        assert exported["references"][1]["acknowledged"] is True
    finally:
        finish_review.set()
        manager.close()

    restored = jobs.AuditJobs(state_dir=tmp_path)
    try:
        assert restored.get(job_id)["acknowledgements"] == snap["acknowledgements"]
        assert bool(restored.get(job_id)["report"]["references"][0].get("acknowledged")) is (
            change == "telemetry"
        )
    finally:
        restored.close()


def test_restore_legacy_completed_snapshot_with_partial_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "verify_entries", _verify)
    monkeypatch.setattr(jobs, "review_reference", lambda entry, ref, **kwargs: ref)
    manager = jobs.AuditJobs(state_dir=tmp_path)
    try:
        job_id = manager.start(_PAYLOAD)
        assert _wait(manager, job_id)["status"] == "completed"
        manager.acknowledge(job_id, {"key": "first", "acknowledged": True})
    finally:
        manager.close()

    path = tmp_path / f"job-{job_id}.json"
    record = json.loads(path.read_text())
    record.pop("initial_audit_completed")
    record["report"]["references"].pop()
    path.write_text(json.dumps(record))
    restored = jobs.AuditJobs(state_dir=tmp_path)
    try:
        assert restored.get(job_id)["status"] == "cancelled"
        assert restored.get(job_id)["acknowledgements"]["first"]["acknowledged"] is True
        restored.continue_followup(job_id, {"keys": ["first"]})
        snap = _wait(restored, job_id)
        assert snap["status"] == "cancelled"
        assert snap["report"]["run"]["completed"] is False
        assert snap["report"]["references"][0]["acknowledged"] is True
        with pytest.raises(jobs.JobNotCompletedError):
            restored.export(job_id, "json")
    finally:
        restored.close()


def test_cancelled_queued_audit_stays_cancelled_when_worker_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = jobs.AuditJobs(state_dir=tmp_path)
    queued = []
    monkeypatch.setattr(manager.pool, "submit", lambda fn, *args: queued.append((fn, args)))
    monkeypatch.setattr(jobs, "verify_entries", _verify)
    try:
        job_id = manager.start(_PAYLOAD)
        assert manager.cancel(job_id)["status"] == "cancelled"
        assert manager.continue_followup(job_id)["target_keys"] == []
        (worker, args), = queued
        worker(*args)
        snap = manager.get(job_id)
        assert snap["status"] == "cancelled"
        assert snap["report"]["run"]["execution_status"] == "cancelled"
        assert snap["report"]["references"] == []
        with pytest.raises(jobs.JobNotCompletedError):
            manager.export(job_id, "json")
    finally:
        manager.close()

    restored = jobs.AuditJobs(state_dir=tmp_path)
    try:
        assert restored.get(job_id)["report"] == snap["report"]
    finally:
        restored.close()


def test_delayed_confirmation_snapshot_cannot_restore_stale_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def review(entry: dict[str, Any], ref: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        ref["api_data"]["doi"] = "10.1000/corrected"
        return ref

    pending_write = threading.Event()
    release_write = threading.Event()
    monkeypatch.setattr(jobs, "verify_entries", _verify)
    monkeypatch.setattr(jobs, "review_reference", review)
    manager = jobs.AuditJobs(state_dir=tmp_path)
    original_write = manager._write_snapshot

    def delay_confirmation(job_id: str, version: int, encoded: str) -> None:
        record = json.loads(encoded)
        if record["acknowledgements"].get("first", {}).get("acknowledged") and not pending_write.is_set():
            pending_write.set()
            assert release_write.wait(5)
        original_write(job_id, version, encoded)

    monkeypatch.setattr(manager, "_write_snapshot", delay_confirmation)
    ack_thread = None
    try:
        job_id = manager.start(_PAYLOAD)
        assert _wait(manager, job_id)["status"] == "completed"
        ack_thread = threading.Thread(
            target=manager.acknowledge,
            args=(job_id, {"key": "first", "acknowledged": True, "note": "Checked original"}),
        )
        ack_thread.start()
        assert pending_write.wait(5)
        manager.continue_followup(job_id, {"keys": ["first"]})
        snap = _wait(manager, job_id)
        assert snap["status"] == "completed"
        assert snap["acknowledgements"]["first"]["acknowledged"] is False
    finally:
        release_write.set()
        if ack_thread is not None:
            ack_thread.join(timeout=5)
            assert not ack_thread.is_alive()
        manager.close()

    restored = jobs.AuditJobs(state_dir=tmp_path)
    try:
        assert restored.get(job_id)["acknowledgements"] == snap["acknowledgements"]
        first = restored.get(job_id)["report"]["references"][0]
        assert first["api_data"]["doi"] == "10.1000/corrected"
        assert not first.get("acknowledged")
    finally:
        restored.close()


def test_tied_records_change_evidence_only_when_the_candidates_change() -> None:
    a, b = {"doi": "10.1234/a"}, {"doi": "10.1234/b"}
    original = jobs._review_evidence({"tied_candidates": [a, b]})
    assert jobs._review_evidence({"tied_candidates": [b, a]}) == original
    assert jobs._review_evidence({"tied_candidates": [a, {"doi": "10.1234/c"}]}) != original
    assert jobs._review_evidence({}) != original


@pytest.mark.parametrize("field", ["source", "title", "year", "venue", "doi", "url", "arxiv_id", "metadata_route"])
def test_corroborating_record_fields_change_review_evidence(field: str) -> None:
    record = {"source": "crossref", "title": "A paper", "year": "2026", "venue": "Conference",
              "doi": "10.1234/a", "url": "https://doi.org/10.1234/a", "arxiv_id": None}
    original = jobs._review_evidence({"corroborating_records": [record]})
    assert jobs._review_evidence({"corroborating_records": [{**record, field: "changed"}]}) != original
    assert jobs._review_evidence({}) != original


def test_manual_link_and_near_title_evidence_changes_are_relevant() -> None:
    a = {
        "source": "crossref",
        "selection": "rejected_identity",
        "title_similarity": 94,
        "title": "A near-title record",
        "authors": ["Jane Doe", "Alex Lee"],
        "doi": "10.1000/a",
        "url": "https://doi.org/10.1000/a",
    }
    b = {**a, "doi": "10.1000/b", "url": "https://doi.org/10.1000/b"}
    links = [
        {"field": "note", "url": "https://example.com/manual"},
        {"field": "howpublished", "url": "https://example.org/reference"},
    ]
    ref = {"status": "UNVERIFIED", "candidates": [a, b], "submitted_links": links}
    original = jobs._review_evidence(ref)
    assert jobs._review_evidence({
        **ref, "submitted_links": list(reversed(links)),
        "candidates": [dict(b, elapsed_ms=5), a, dict(a, title_similarity=89, title="Irrelevant")],
    }) == original
    assert jobs._review_evidence({**ref, "submitted_links": links[:1]}) != original
    assert jobs._review_evidence({**ref, "candidates": [dict(a, authors=["Other Person"]), b]}) != original
    assert jobs._review_evidence({**ref, "candidates": [dict(a, title_similarity=89), b]}) != original
    assert jobs._review_evidence({**ref, "candidates": [dict(a, url="https://example.com/new"), b]}) != original

    resolved = {**ref, "api_data": {"title": "Confirmed work"}}
    assert jobs._review_evidence(resolved) == jobs._review_evidence({
        **resolved, "submitted_links": [], "candidates": [],
    })
    year_conflict = dict(a, selection="rejected_year_author_conflict")
    assert jobs._review_evidence({**resolved, "candidates": [year_conflict]}) != jobs._review_evidence(resolved)


def test_article_number_is_review_evidence() -> None:
    ref = {"api_data": {"title": "A study", "article_number": "012345"}}
    assert jobs._review_evidence(ref) != jobs._review_evidence({
        "api_data": {"title": "A study", "article_number": "012346"},
    })


@pytest.mark.parametrize("change", ["submitted_links", "rejected_identity"])
def test_unresolved_review_evidence_invalidates_acknowledgement(
    change: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    def verify(entries, **kwargs):
        return [{
            "key": entries[0]["ID"], "status": "UNVERIFIED", "api_data": None,
            "checks": {}, "issue_details": [], "issues": [],
            "submitted_links": [{"field": "note", "url": "https://example.com/old"}],
            "candidates": [{
                "selection": "rejected_identity", "source": "crossref",
                "title": "Near title", "title_similarity": 95, "authors": ["First Author"],
            }],
        }]

    def review(entry, ref, **kwargs):
        if change == "submitted_links":
            ref["submitted_links"][0]["url"] = "https://example.com/new"
        else:
            ref["candidates"][0]["authors"] = ["Different Author"]
        return ref

    monkeypatch.setattr(jobs, "verify_entries", verify)
    monkeypatch.setattr(jobs, "review_reference", review)
    manager = jobs.AuditJobs(state_dir=tmp_path)
    try:
        job_id = manager.start({
            "entries": [{"ID": "first", "title": "A reference"}],
            "settings": {"follow_up": False, "cache": False},
        })
        assert _wait(manager, job_id)["status"] == "completed"
        manager.acknowledge(job_id, {"key": "first", "acknowledged": True})
        manager.continue_followup(job_id, {"keys": ["first"]})
        snap = _wait(manager, job_id)
        assert snap["status"] == "completed"
        assert snap["acknowledgements"]["first"]["acknowledged"] is False
        assert not snap["report"]["references"][0].get("acknowledged")
    finally:
        manager.close()


def test_resource_review_version_changes_confirmation_evidence() -> None:
    link = {
        "field": "note", "url": "https://github.com/example/project",
        "resource": {"kind": "github_repository", "identifier": "untrusted/injected"},
    }
    ref = {
        "status": "UNVERIFIED", "original_fields": {"version": "1.0"},
        "submitted_links": [link],
    }
    original = jobs._review_evidence(ref)
    assert original != jobs._review_evidence({**ref, "original_fields": {"version": "2.0"}})
    assert original == jobs._review_evidence({
        **ref, "submitted_links": [{**link, "resource": {"kind": "nvd_cve", "identifier": "Injected"}}],
    })
