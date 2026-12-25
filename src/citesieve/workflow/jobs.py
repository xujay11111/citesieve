"""Pure-Python concurrent AuditJobs manager with atomic UTF-8 snapshots and 6-format export."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from citesieve import __version__, core, sources
from citesieve.core.locator import locator_query
from citesieve.core.submitted_links import visible_submitted_links
from citesieve.i18n import normalize_lang, risk_label
from citesieve.models import ENTRY_STATUSES, RISK_LEVELS, SCHEMA_VERSION
from citesieve.project.bib_patch import build_bib_patch
from citesieve.workflow.claims import check_claims as run_claim_checks
from citesieve.workflow.followup import (
    follow_up_constraints,
    needs_follow_up,
    review_reference,
    unverified_follow_up,
)
from citesieve.workflow.pipeline import unverified_reference, verify_entries
from citesieve.workflow.report import report_html, report_json, report_markdown
from citesieve.workflow.revisions import build_revision_changes, fingerprint, revision_draft


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(minimum, int(raw.strip()))
    except ValueError:
        return default


JOB_RETENTION_SECONDS: int = _env_int("CITESIEVE_JOB_RETENTION_SECONDS", 86_400, minimum=60)
MAX_JOBS: int = _env_int("CITESIEVE_MAX_JOBS", 200, minimum=1)
MAX_ACTIVE_JOBS: int = 4
SNAPSHOT_INTERVAL: float = 2.0
PROGRESS_INTERVAL: float = 0.4

_PERSISTED_SETTING_KEYS: frozenset[str] = frozenset(
    {"email", "cache", "cache_enabled", "grobid_url", "follow_up", "lang"}
)


class JobNotCompletedError(ValueError):
    """Results cannot be exported while the audit is incomplete."""

    def __init__(self, status: str) -> None:
        super().__init__(f"Audit job status is '{status}'. Export requires a completed audit.")


class JobActiveError(ValueError):
    """Queued and running jobs cannot be deleted."""


class RevisionConflictError(ValueError):
    """Revision base_fingerprint does not match the current parent report."""


_KNOWN_EXPORT_EXTS: frozenset[str] = frozenset(
    {".bib", ".bbl", ".tex", ".zip", ".pdf", ".txt", ".json", ".md", ".html", ".csv", ".patch", ".tar", ".gz"}
)


def _safe_export_stem(filename: str) -> str:
    """Build a clean, cross-platform export stem preserving arXiv IDs and UTF-8 names safely."""
    raw = str(filename or "").strip()
    if not raw:
        return "citesieve"
    leaf = raw.replace("\\", "/").rsplit("/", 1)[-1]
    lower = leaf.lower()
    if lower.endswith(".tar.gz"):
        stem = leaf[:-7]
    else:
        p = Path(leaf)
        stem = p.stem if p.suffix.lower() in _KNOWN_EXPORT_EXTS else leaf
    stem = re.sub(r'[:*?"<>|\r\n\x00/\\]+', "-", stem)
    stem = re.sub(r"\s+", "-", stem)
    stem = re.sub(r"-{2,}", "-", stem).strip(".-")
    return stem[:120] or "citesieve"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _review_record(record: dict[str, Any]) -> dict[str, Any]:
    return {
        field: record.get(field)
        for field in (
            "source", "title", "authors", "editors", "year", "doi", "arxiv_id", "venue", "url",
            "entry_type", "volume", "number", "pages", "article_number", "publisher", "software_version",
            "publication_dates", "linked_registry_doi", "retracted", "retraction_notice",
            "metadata_conflicts", "metadata_route",
        )
    }


def _review_checks(ref: dict[str, Any]) -> dict[str, Any]:
    return {
        field: (check.get("state"), check.get("source_value"))
        for field, check in (ref.get("checks") or {}).items()
    }


def _review_issues(ref: dict[str, Any]) -> list[str]:
    return sorted({
        json.dumps(
            {field: issue.get(field) for field in ("code", "field", "severity", "source_value")},
            sort_keys=True,
        )
        for issue in ref.get("issue_details") or []
    })


def _review_candidate_evidence(ref: dict[str, Any]) -> set[str]:
    """Compare the rejected candidate records exposed for human review."""
    unresolved = not ref.get("api_data") and ref.get("status") in {"NOT_FOUND", "UNVERIFIED"}
    return {
        json.dumps(
            {
                "record": _review_record(candidate),
                "selection": candidate.get("selection"),
                "title_similarity": candidate.get("title_similarity"),
                "status": candidate.get("status"),
                "issues": sorted(set(candidate.get("issue_codes") or [])),
            },
            sort_keys=True,
        )
        for candidate in ref.get("candidates") or []
        if isinstance(candidate, dict)
        and (
            candidate.get("selection") == "rejected_year_author_conflict"
            or (
                unresolved and candidate.get("selection") == "rejected_identity"
                and isinstance(candidate.get("title_similarity"), (int, float))
                and candidate["title_similarity"] >= 90
            )
        )
    }


def _review_evidence(ref: dict[str, Any]) -> tuple[Any, ...]:
    """Compare evidence users can act on without considering lookup telemetry."""
    follow_up = ref.get("follow_up") or {}
    records = {
        json.dumps(
            {
                "record": _review_record(item.get("record") or {}),
                "status": item.get("comparison_status"),
                "issues": sorted(set(item.get("issue_codes") or [])),
                "issue_details": _review_issues(item),
                "checks": _review_checks(item),
                "selection": item.get("selection"),
                "matching_publication_dates": sorted(set(item.get("matching_publication_dates") or [])),
                "full_names_supported": item.get("full_names_supported"),
                "retained_initial_evidence": bool((item.get("record") or {}).get("retained_initial_evidence")),
            },
            sort_keys=True,
        )
        for item in follow_up.get("evidence") or []
    }
    return (
        ref.get("status"),
        (ref.get("hallucination_risk") or {}).get("level"),
        set((ref.get("hallucination_risk") or {}).get("reasons") or []),
        ref.get("source"),
        bool(ref.get("retracted")),
        _review_record(ref.get("api_data") or {}),
        {json.dumps(_review_record(c), sort_keys=True) for c in ref.get("tied_candidates") or []},
        {json.dumps(_review_record(c), sort_keys=True) for c in ref.get("corroborating_records") or []},
        _review_checks(ref),
        _review_issues(ref),
        follow_up.get("outcome"),
        bool(follow_up.get("completed")),
        tuple(
            set(follow_up.get(field) or [])
            for field in ("new_issue_codes", "resolved_issue_codes", "remaining_issue_codes")
        ),
        records,
        (ref.get("locator_lookup") or {}).get("state"),
        {json.dumps(item, sort_keys=True) for item in (ref.get("locator_lookup") or {}).get("records", [])},
        {json.dumps(link, sort_keys=True) for link in visible_submitted_links(ref)},
        _review_candidate_evidence(ref),
        bool(ref.get("manual_only")),
        ref.get("raw_reference") if ref.get("manual_only") else None,
    )


def _covers_all_entries(entries: list[dict[str, Any]], results: list[dict[str, Any]]) -> bool:
    return len(results) == len(entries) and {r.get("key") for r in results} == {e["ID"] for e in entries}


def validate_entries(entries: Any) -> list[dict[str, Any]]:
    if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
        raise ValueError("entries must be a list of 1 to 500 bibliography objects")
    keys: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or any(not isinstance(k, str) for k in entry):
            raise ValueError("Each entry must be a JSON object with string keys")
        for k, v in entry.items():
            if not k.startswith("_") and not isinstance(v, str):
                raise ValueError(f"Entry field '{k}' must be a string")
        key = str(entry.get("ID") or "").strip()
        if not key or key in keys:
            raise ValueError(f"Each entry requires a unique non-empty ID (invalid: {key!r})")
        keys.add(key)
        identifiable = any(str(entry.get(f) or "").strip() for f in ("title", "doi", "url", "eprint"))
        if "_unparsed_reference" in entry and not isinstance(entry["_unparsed_reference"], bool):
            raise ValueError(f"Entry '{key}' has an invalid _unparsed_reference flag")
        manual = entry.get("_unparsed_reference") is True
        if manual and (
            not isinstance(entry.get("_raw_reference"), str) or not entry["_raw_reference"].strip()
        ):
            raise ValueError(f"Entry '{key}' requires non-empty _raw_reference text")
        if not identifiable and not manual and not locator_query(entry):
            raise ValueError(f"Entry '{key}' lacks a verifiable title, DOI, arXiv eprint, URL or complete journal citation")
    return copy.deepcopy(entries)


def validate_diagnostics(diagnostics: Any) -> list[dict[str, Any]]:
    if diagnostics is None:
        return []
    if not isinstance(diagnostics, list) or any(
        not isinstance(item, dict)
        or not isinstance(item.get("code"), str)
        or not isinstance(item.get("message"), str)
        for item in diagnostics
    ):
        raise ValueError("diagnostics must be a list of {code, message, severity} objects")
    return copy.deepcopy(diagnostics)


def render_entries_bibtex(entries: list[dict[str, Any]]) -> str:
    """Synthesize clean BibTeX from entry dicts when original raw_bib was not supplied."""
    blocks: list[str] = []
    skip_fields = {"ID", "ENTRYTYPE"}
    for entry in entries:
        etype = str(entry.get("ENTRYTYPE") or "misc").strip() or "misc"
        key = str(entry.get("ID") or "ref").strip()
        field_lines = []
        for k, v in entry.items():
            if k.startswith("_") or k in skip_fields:
                continue
            val = str(v or "").strip()
            if val:
                field_lines.append(f"  {k} = {{{val}}},")
        body = "\n".join(field_lines)
        blocks.append(f"@{etype}{{{key},\n{body}\n}}" if body else f"@{etype}{{{key},\n}}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def make_report(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]],
    diagnostics: list[dict[str, Any]],
    *,
    complete: bool,
    cache_hits: int,
    filename: str,
    lang: str = "zh",
    execution_status: str = "completed",
    follow_up_enabled: bool = False,
    revision: dict[str, Any] | None = None,
    input_files: list[str] | None = None,
    unused_entries: int = 0,
    used_keys: int | None = None,
    source_kind: str | None = None,
    claim_checks: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct the canonical Report JSON schema defined in docs/architecture.md Section 6."""
    lang = normalize_lang(lang)
    has_errors = any(d.get("severity") == "error" for d in diagnostics)
    pending_extraction = {e["ID"] for e in entries if e.get("_extraction_review")}
    extraction_review = bool(pending_extraction)
    for result in results:
        if result.get("key") in pending_extraction:
            result["extraction_review_required"] = True
    input_complete = bool(complete and not has_errors and not extraction_review)

    raw_counts = Counter(str(r.get("status") or "UNVERIFIED") for r in results)
    counts = {st: int(raw_counts.get(st, 0)) for st in ENTRY_STATUSES}

    annotated = core.annotate_results(results, lang=lang)
    risk_counts = {lvl: int(annotated.get(lvl, 0)) for lvl in RISK_LEVELS}

    raw_failures = sources.summarize_source_failures(results, lang=lang)
    failure_items = (
        list(raw_failures.get("items") or [])
        if isinstance(raw_failures, dict)
        else list(raw_failures or [])
    )

    duplicates = core.find_duplicate_entries(entries, results, lang=lang)

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "lang": lang,
        "run": {
            "checked_at": _utc_now(),
            "tool_version": __version__,
            "selected_input": filename,
            "input_files": list(input_files) if input_files is not None else [filename],
            "scope": "bibliography_metadata",
            "claim_support_checked": bool(claim_checks and claim_checks.get("checked_count")),
            "completed": bool(complete),
            "cache_hits": int(cache_hits),
            "execution_status": execution_status,
        },
        "coverage": {
            "input_complete": input_complete,
            "bibliography_entries": len(entries),
            "checked_entries": len(results),
            "unverified_entries": counts.get("UNVERIFIED", 0),
            "extraction_review_required": extraction_review,
            "unused_entries": int(unused_entries),
            "used_keys": used_keys,
        },
        "summary": {
            "counts": counts,
            "risk_counts": risk_counts,
            "duplicate_groups": len(duplicates),
            "needs_review": bool(
                not input_complete
                or any(r.get("status") != "OK" or r.get("retracted") for r in results)
            ),
        },
        "diagnostics": diagnostics,
        "source_failures": failure_items,
        "duplicates": duplicates,
        "references": results,
    }
    if claim_checks is not None:
        report["claim_checks"] = copy.deepcopy(claim_checks)
    if source_kind:
        report["run"]["source_kind"] = source_kind
    if revision:
        report["run"]["revision"] = copy.deepcopy(revision)
    if follow_up_enabled:
        targets = [r for r in results if r.get("status") != "OK"]
        checked = [r for r in targets if (r.get("follow_up") or {}).get("completed")]
        fu_counts = dict(Counter(r["follow_up"]["outcome"] for r in checked))
        report["follow_up"] = {
            "enabled": True,
            "target_entries": len(targets),
            "checked_entries": len(checked),
            "counts": fu_counts,
            "remaining_entries": len(targets) - len(checked),
            "completed": bool(complete and len(checked) == len(targets)),
        }
    return report


class JobSnapshots:
    """Atomic, owner-only (0o700) UTF-8 JSON snapshots that never regress versions."""

    def __init__(self, state_dir: Path | None, prefix: str = "job-") -> None:
        self.state_dir = Path(state_dir) if state_dir is not None else None
        self.prefix = prefix
        self._lock = threading.Lock()
        self._job_locks: dict[str, threading.Lock] = {}
        self._deleted: set[str] = set()
        self._written: dict[str, tuple[int, float]] = {}

    def _get_job_lock(self, job_id: str) -> threading.Lock:
        with self._lock:
            lock = self._job_locks.get(job_id)
            if lock is None:
                lock = threading.Lock()
                self._job_locks[job_id] = lock
            return lock

    def mark_deleted(self, job_id: str) -> None:
        with self._lock:
            self._deleted.add(job_id)

    def is_deleted(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._deleted

    def path(self, job_id: str) -> Path:
        assert self.state_dir is not None
        name = job_id if job_id.startswith(self.prefix) else self.prefix + job_id
        return self.state_dir / f"{name}.json"

    def due(self, job_id: str, *, force: bool = False) -> bool:
        if self.state_dir is None:
            return False
        with self._lock:
            last = self._written.get(job_id)
        return force or last is None or (time.monotonic() - last[1]) >= SNAPSHOT_INTERVAL

    def write(self, job_id: str, version: int, encoded: str) -> None:
        if self.state_dir is None:
            return
        job_lock = self._get_job_lock(job_id)
        with job_lock:
            with self._lock:
                if job_id in self._deleted:
                    return
                if self._written.get(job_id, (-1, 0.0))[0] >= version:
                    return
            temp_path: Path | None = None
            try:
                self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                try:
                    self.state_dir.chmod(0o700)
                except OSError:
                    pass
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    dir=self.state_dir,
                    delete=False,
                    encoding="utf-8",
                    prefix=".tmp-job-",
                    suffix=".json",
                ) as handle:
                    temp_path = Path(handle.name)
                    handle.write(encoded)
                with self._lock:
                    if job_id in self._deleted:
                        temp_path.unlink(missing_ok=True)
                        return
                temp_path.replace(self.path(job_id))
                with self._lock:
                    self._written[job_id] = (version, time.monotonic())
            except OSError:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
                raise

    def delete(self, job_id: str) -> bool:
        with self._lock:
            self._deleted.add(job_id)
        job_lock = self._get_job_lock(job_id)
        with job_lock:
            if self.state_dir is not None:
                try:
                    self.path(job_id).unlink(missing_ok=True)
                except OSError:
                    return False
            with self._lock:
                self._written.pop(job_id, None)
            return True

    def load(self) -> list[tuple[Path, dict[str, Any]]]:
        if self.state_dir is None or not self.state_dir.is_dir():
            return []
        files = sorted(
            self.state_dir.glob(f"{self.prefix}*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        loaded: list[tuple[Path, dict[str, Any]]] = []
        for p in files:
            try:
                loaded.append((p, json.loads(p.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                continue
        return loaded


def _persisted_settings(settings: Any) -> dict[str, Any]:
    if not isinstance(settings, dict):
        return {}
    return {
        k: copy.deepcopy(v)
        for k, v in settings.items()
        if k in _PERSISTED_SETTING_KEYS
    }


def _is_failed_placeholder(ref: dict[str, Any]) -> bool:
    if ref.get("status") != "UNVERIFIED":
        return False
    codes = {str(d.get("code") or "") for d in (ref.get("issue_details") or []) if isinstance(d, dict)}
    return "VERIFICATION_FAILED" in codes


def _build_runtime(
    settings: dict[str, Any] | None,
    *,
    cache_dir: Path | None,
    source_coordinator: sources.SourceCoordinator | None,
) -> tuple[sources.Runtime, bool, str]:
    cfg = settings if isinstance(settings, dict) else {}
    for key in ("email", "openalex_key", "semantic_scholar_key", "github_token"):
        if key in cfg and not isinstance(cfg[key], str):
            raise ValueError(f"Setting '{key}' must be a string")
    follow_up = cfg.get("follow_up", True)
    if not isinstance(follow_up, bool):
        raise ValueError("Setting 'follow_up' must be a boolean")
    use_cache = cfg.get("cache", cfg.get("cache_enabled", True))
    if not isinstance(use_cache, bool):
        raise ValueError("Setting 'cache' must be a boolean")
    lang = normalize_lang(cfg.get("lang"))
    rt = sources.Runtime(
        openalex_key=str(cfg.get("openalex_key") or ""),
        semantic_scholar_key=str(cfg.get("semantic_scholar_key") or ""),
        github_token=str(cfg.get("github_token") or ""),
        email=str(cfg.get("email") or ""),
        cache_dir=cache_dir if use_cache else None,
        source_coordinator=source_coordinator,
    )
    return rt, follow_up, lang


class AuditJobs:
    """Pure-Python concurrent audit job manager with atomic snapshots and 6-format exports."""

    ACTIVE: frozenset[str] = frozenset({"queued", "running"})

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        state_dir: Path | None = None,
        source_coordinator: sources.SourceCoordinator | None = None,
        max_workers: int = 4,
    ) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self.max_workers = max(1, int(max_workers))
        self.pool = ThreadPoolExecutor(
            max_workers=max(2, MAX_ACTIVE_JOBS),
            thread_name_prefix="citesieve-job",
        )
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.source_coordinator = source_coordinator or sources.SourceCoordinator()
        self.snapshots = JobSnapshots(state_dir, "job-")
        self._restore()

    def _max_jobs(self) -> int:
        return _env_int("CITESIEVE_MAX_JOBS", MAX_JOBS, minimum=1)

    def _retention_seconds(self) -> int:
        return _env_int("CITESIEVE_JOB_RETENTION_SECONDS", JOB_RETENTION_SECONDS, minimum=60)

    def _bump_version_locked(self, job: dict[str, Any]) -> int:
        job["version"] += 1
        job["_plan_cache"] = None
        return job["version"]

    def _serialize_snapshot_locked(self, job: dict[str, Any]) -> tuple[int, str]:
        version = self._bump_version_locked(job)
        record = {
            "id": job["id"],
            "status": job["status"],
            "filename": job["filename"],
            "source_kind": job.get("source_kind"),
            "lang": job["lang"],
            "created": job["created"],
            "created_at": job["created_at"],
            "updated_at": job["updated_at"],
            "progress": dict(job["progress"]),
            "entries": job["entries"],
            "raw_bib": job["raw_bib"],
            "patched_bib": job.get("patched_bib"),
            "latest_diff": job.get("latest_diff", ""),
            "follow_up_enabled": job["follow_up_enabled"],
            "initial_audit_completed": job.get("initial_audit_completed", False),
            "pinned": bool(job.get("pinned", False)),
            "settings": _persisted_settings(job.get("settings")),
            "citation_contexts": job.get("citation_contexts") or {},
            "acknowledgements": job["acknowledgements"],
            "report": job["report"],
            "error": job.get("error"),
        }
        return version, json.dumps(record, ensure_ascii=False)

    def _write_snapshot(self, job_id: str, version: int, encoded: str) -> None:
        # Perform disk I/O outside self._lock; JobSnapshots serializes per-job
        # writes and checks the deleted tombstone set to prevent resurrection.
        if self.snapshots.is_deleted(job_id):
            return
        try:
            self.snapshots.write(job_id, version, encoded)
        except OSError:
            pass

    def _apply_acknowledgements(
        self, job: dict[str, Any], previous_report: dict[str, Any] | None = None
    ) -> None:
        acks = job["acknowledgements"]
        previous_refs = {
            ref["key"]: ref for ref in (previous_report or {}).get("references", [])
            if (acks.get(ref["key"]) or {}).get("acknowledged")
        }
        for ref in job["report"].get("references", []):
            key = ref.get("key")
            ack_info = acks.get(key) if isinstance(key, str) else None
            if ack_info and ack_info.get("acknowledged") and previous_report is not None:
                previous = previous_refs.get(key)
                if previous is None or _review_evidence(previous) != _review_evidence(ref):
                    ack_info["acknowledged"] = False
                    ack_info["updated_at"] = job["updated_at"]
            if ack_info and ack_info.get("acknowledged"):
                ref["acknowledged"] = True
            else:
                ref.pop("acknowledged", None)

    def _publish(
        self,
        job: dict[str, Any],
        results: list[dict[str, Any]],
        diagnostics: list[dict[str, Any]],
        *,
        complete: bool,
        cache_hits: int,
        phase: str,
        force: bool = False,
        final_status: str | None = None,
        initial_audit_completed: bool | None = None,
        follow_up_done: int | None = None,
        follow_up_total: int | None = None,
    ) -> None:
        write_payload: tuple[int, str] | None = None
        with self._lock:
            if not force and (time.monotonic() - job["published"]) < PROGRESS_INTERVAL:
                return
            if final_status == "completed" and job["cancel"].is_set():
                final_status = phase = "cancelled"
                complete = False
                if initial_audit_completed:
                    initial_audit_completed = False
            job["updated_at"] = _utc_now()
            progress: dict[str, Any] = {
                "checked": len(results),
                "total": len(job["entries"]),
                "phase": phase,
            }
            if phase == "follow_up" and follow_up_total is not None:
                progress["follow_up_done"] = int(follow_up_done or 0)
                progress["follow_up_total"] = int(follow_up_total)
            job["progress"] = progress
            previous_report = job["report"]
            job["report"] = make_report(
                job["entries"],
                copy.deepcopy(results),
                copy.deepcopy(diagnostics),
                complete=complete,
                cache_hits=cache_hits,
                filename=job["filename"],
                lang=job["lang"],
                execution_status=final_status or job["status"],
                follow_up_enabled=job["follow_up_enabled"],
                revision=job.get("revision_context"),
                source_kind=job.get("source_kind"),
                claim_checks=job.get("claim_checks"),
            )
            if final_status is not None:
                job["status"] = final_status
            if initial_audit_completed is not None:
                job["initial_audit_completed"] = initial_audit_completed
            self._apply_acknowledgements(job, previous_report)
            job["published"] = time.monotonic()
            if self.snapshots.due(job["id"], force=force or job["status"] not in self.ACTIVE):
                write_payload = self._serialize_snapshot_locked(job)
            else:
                self._bump_version_locked(job)
        if write_payload is not None:
            self._write_snapshot(job["id"], write_payload[0], write_payload[1])

    def start(self, payload: dict[str, Any]) -> str:
        """Start a new background audit job and return its job_id."""
        if not isinstance(payload, dict):
            raise ValueError("Job payload must be a JSON object")
        entries = validate_entries(payload.get("entries"))
        diagnostics = validate_diagnostics(payload.get("diagnostics", []))
        settings = payload.get("settings") or {}
        rt, follow_up_enabled, lang = _build_runtime(
            settings,
            cache_dir=self.cache_dir,
            source_coordinator=self.source_coordinator,
        )
        if payload.get("lang"):
            lang = normalize_lang(str(payload["lang"]))
        filename = str(payload.get("filename") or "references.bib")[:200]
        raw_bib = payload.get("raw_bib")
        if raw_bib is not None and not isinstance(raw_bib, str):
            raise ValueError("raw_bib must be a string or null")
        revision_context = copy.deepcopy(payload.get("revision_context"))

        evicted_ids: list[str] = []
        max_jobs = self._max_jobs()
        retention_seconds = self._retention_seconds()
        with self._lock:
            # Evict expired non-active, non-pinned jobs
            now = time.time()
            for key in list(self.jobs):
                item = self.jobs[key]
                if (
                    item["status"] not in self.ACTIVE
                    and not item.get("pinned")
                    and (now - item["created"]) > retention_seconds
                ):
                    del self.jobs[key]
                    self.snapshots.mark_deleted(key)
                    evicted_ids.append(key)
            while len(self.jobs) >= max_jobs:
                removable = [
                    j
                    for j in self.jobs.values()
                    if j["status"] not in self.ACTIVE and not j.get("pinned")
                ]
                if not removable:
                    break
                oldest_id = min(removable, key=lambda j: j["created"])["id"]
                del self.jobs[oldest_id]
                self.snapshots.mark_deleted(oldest_id)
                evicted_ids.append(oldest_id)
            active_count = sum(1 for j in self.jobs.values() if j["status"] in self.ACTIVE)
            if active_count >= MAX_ACTIVE_JOBS or len(self.jobs) >= max_jobs:
                raise ValueError("Maximum concurrent audit jobs reached; wait or cancel an active job")

            job_id = uuid.uuid4().hex
            now_iso = _utc_now()
            job: dict[str, Any] = {
                "id": job_id,
                "status": "queued",
                "filename": filename,
                "source_kind": str(payload.get("source_kind") or "") or None,
                "lang": lang,
                "created": now,
                "created_at": now_iso,
                "updated_at": now_iso,
                "entries": entries,
                "diagnostics": diagnostics,
                "raw_bib": raw_bib,
                "patched_bib": None,
                "latest_diff": "",
                "follow_up_enabled": follow_up_enabled,
                "initial_audit_completed": False,
                "pinned": bool(payload.get("pinned", False)),
                "revision_context": revision_context,
                "citation_contexts": copy.deepcopy(payload.get("citation_contexts") or {}),
                "claim_checks": None,
                "settings": copy.deepcopy(settings) if isinstance(settings, dict) else {},
                "acknowledgements": {},
                "progress": {"checked": 0, "total": len(entries), "phase": "queued"},
                "report": {},
                "error": None,
                "version": 0,
                "_plan_cache": None,
                "published": 0.0,
                "cancel": threading.Event(),
            }
            self.jobs[job_id] = job

        self._publish(
            job,
            [],
            diagnostics,
            complete=False,
            cache_hits=0,
            phase="queued",
            force=True,
        )

        for evicted in evicted_ids:
            self.snapshots.delete(evicted)

        self.pool.submit(self._run_audit, job_id, rt)
        return job_id

    def _run_audit(self, job_id: str, rt: sources.Runtime) -> None:
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job["status"] != "queued":
                return
            job["status"] = "running"
            entries = copy.deepcopy(job["entries"])
            diagnostics = copy.deepcopy(job["diagnostics"])
            lang = job["lang"]
            follow_up_enabled = job["follow_up_enabled"]
            cancel_event = job["cancel"]

        by_entry = {e["ID"]: e for e in entries}

        def attach_source(res: dict[str, Any]) -> None:
            if not res.get("evidence_id"):
                res["evidence_id"] = f"{job_id}:{res['key']}"
            src_entry = by_entry.get(res["key"], {})
            res.setdefault("source_page", src_entry.get("_source_page"))
            res.setdefault("raw_reference", src_entry.get("_raw_reference", ""))
            res.setdefault("manuscript_locations", list(src_entry.get("_citation_locations") or []))

        results_lock = threading.Lock()
        partial_results: list[dict[str, Any]] = []
        final_status = "failed"
        error_msg: str | None = None

        try:
            with sources.use_runtime(rt):
                def _on_result(res: dict[str, Any]) -> None:
                    attach_source(res)
                    with results_lock:
                        partial_results.append(res)
                        self._publish(
                            job,
                            partial_results,
                            diagnostics,
                            complete=False,
                            cache_hits=rt.cache_hits,
                            phase="verifying",
                        )

                results = verify_entries(
                    entries,
                    max_workers=self.max_workers,
                    cancelled=cancel_event.is_set,
                    on_result=_on_result,
                    lang=lang,
                )
                for res in results:
                    attach_source(res)

                if follow_up_enabled and not cancel_event.is_set() and len(results) == len(entries):
                    fu_targets = [i for i, r in enumerate(results) if needs_follow_up(r)]
                    fu_total = len(fu_targets)
                    fu_done = 0
                    self._publish(
                        job,
                        results,
                        diagnostics,
                        complete=False,
                        cache_hits=rt.cache_hits,
                        phase="follow_up",
                        force=True,
                        follow_up_done=0,
                        follow_up_total=fu_total,
                    )
                    if fu_targets:
                        fu_workers = max(1, min(self.max_workers, len(fu_targets)))

                        def _run_fu_slot(slot: int, res_snap: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                            if cancel_event.is_set():
                                return slot, res_snap
                            try:
                                updated = review_reference(
                                    by_entry[res_snap["key"]],
                                    res_snap,
                                    cancelled=cancel_event.is_set,
                                    evidence_prefix=job_id,
                                    lang=lang,
                                )
                            except Exception as exc:
                                updated = unverified_follow_up(res_snap, exc, lang=lang)
                            return slot, updated

                        if fu_workers == 1:
                            for idx in fu_targets:
                                if cancel_event.is_set():
                                    break
                                slot, updated = _run_fu_slot(idx, results[idx])
                                results[slot] = updated
                                fu_done += 1
                                self._publish(
                                    job,
                                    results,
                                    diagnostics,
                                    complete=False,
                                    cache_hits=rt.cache_hits,
                                    phase="follow_up",
                                    follow_up_done=fu_done,
                                    follow_up_total=fu_total,
                                )
                        else:
                            with ThreadPoolExecutor(max_workers=fu_workers) as fu_pool:
                                futs = [
                                    sources.submit_in_context(fu_pool, _run_fu_slot, idx, results[idx])
                                    for idx in fu_targets
                                ]
                                for fut in as_completed(futs):
                                    slot, updated = fut.result()
                                    results[slot] = updated
                                    fu_done += 1
                                    self._publish(
                                        job,
                                        results,
                                        diagnostics,
                                        complete=False,
                                        cache_hits=rt.cache_hits,
                                        phase="follow_up",
                                        follow_up_done=fu_done,
                                        follow_up_total=fu_total,
                                    )

                complete = _covers_all_entries(entries, results) and not cancel_event.is_set()
                final_status = "completed" if complete else "cancelled"
                if not complete:
                    diagnostics.append(
                        {
                            "code": "RUN_INTERRUPTED",
                            "severity": "warning",
                            "message": "Audit stopped before completion; partial evidence retained.",
                        }
                    )
        except Exception as exc:
            error_msg = str(exc)
            results = list(partial_results)
            for entry in entries:
                if not any(r["key"] == entry["ID"] for r in results):
                    failed_ref = unverified_reference(entry, exc, lang=lang)
                    attach_source(failed_ref)
                    results.append(failed_ref)
            diagnostics.append(
                {
                    "code": "RUN_FAILED",
                    "severity": "error",
                    "message": f"Audit interrupted by unexpected error: {type(exc).__name__}",
                }
            )
            final_status = "failed"
        finally:
            with self._lock:
                job["error"] = error_msg
                job["diagnostics"] = diagnostics
            self._publish(
                job,
                results,
                diagnostics,
                complete=(final_status == "completed"),
                cache_hits=rt.cache_hits,
                phase=final_status,
                force=True,
                final_status=final_status,
                initial_audit_completed=(final_status == "completed"),
            )

    def _run_followup_job(
        self,
        job_id: str,
        target_keys: list[str],
        rt: sources.Runtime,
    ) -> None:
        with self._lock:
            job = self.jobs[job_id]
            entries = copy.deepcopy(job["entries"])
            results = copy.deepcopy(job["report"].get("references") or [])
            diagnostics = copy.deepcopy(job["diagnostics"])
            lang = job["lang"]
            cancel_event = job["cancel"]
            initial_audit_completed = job["initial_audit_completed"]

        by_entry = {e["ID"]: e for e in entries}
        target_set = set(target_keys)
        final_status = "completed"
        try:
            with sources.use_runtime(rt):
                fu_slots: list[int] = []
                for idx, res in enumerate(results):
                    if res["key"] not in target_set or res.get("manual_only"):
                        continue
                    constraints = follow_up_constraints(res)
                    if constraints:
                        res["follow_up_constraints"] = constraints
                    prev_fu = res.get("follow_up")
                    if prev_fu:
                        res["follow_up_history"] = (
                            list(res.get("follow_up_history") or []) + [prev_fu]
                        )[-3:]
                    fu_slots.append(idx)

                fu_total = len(fu_slots)
                fu_done = 0
                fu_workers = max(1, min(self.max_workers, len(fu_slots))) if fu_slots else 1
                self._publish(
                    job,
                    results,
                    diagnostics,
                    complete=False,
                    cache_hits=rt.cache_hits,
                    phase="follow_up",
                    force=True,
                    follow_up_done=0,
                    follow_up_total=fu_total,
                )

                def _run_continue_slot(slot: int, res_snap: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                    if cancel_event.is_set():
                        return slot, res_snap
                    try:
                        updated = review_reference(
                            by_entry[res_snap["key"]],
                            res_snap,
                            cancelled=cancel_event.is_set,
                            evidence_prefix=job_id,
                            lang=lang,
                        )
                    except Exception as exc:
                        updated = unverified_follow_up(res_snap, exc, lang=lang)
                    return slot, updated

                if fu_workers == 1:
                    for idx in fu_slots:
                        if cancel_event.is_set():
                            final_status = "cancelled"
                            break
                        slot, updated = _run_continue_slot(idx, results[idx])
                        results[slot] = updated
                        fu_done += 1
                        self._publish(
                            job,
                            results,
                            diagnostics,
                            complete=False,
                            cache_hits=rt.cache_hits,
                            phase="follow_up",
                            follow_up_done=fu_done,
                            follow_up_total=fu_total,
                        )
                else:
                    with ThreadPoolExecutor(max_workers=fu_workers) as fu_pool:
                        futs = [
                            sources.submit_in_context(fu_pool, _run_continue_slot, idx, results[idx])
                            for idx in fu_slots
                        ]
                        for fut in as_completed(futs):
                            slot, updated = fut.result()
                            results[slot] = updated
                            fu_done += 1
                            self._publish(
                                job,
                                results,
                                diagnostics,
                                complete=False,
                                cache_hits=rt.cache_hits,
                                phase="follow_up",
                                follow_up_done=fu_done,
                                follow_up_total=fu_total,
                            )
                if cancel_event.is_set():
                    final_status = "cancelled"
                elif not initial_audit_completed or not _covers_all_entries(entries, results):
                    # Follow-up only updates existing references, including any failure placeholders.
                    final_status = (
                        "failed" if any(d.get("code") == "RUN_FAILED" for d in diagnostics)
                        else "cancelled"
                    )
        except Exception as exc:
            with self._lock:
                job["error"] = str(exc)
            final_status = "failed"
        finally:
            with self._lock:
                job["follow_up_enabled"] = True
                if final_status == "completed":
                    job["error"] = None
            self._publish(
                job,
                results,
                diagnostics,
                complete=(final_status == "completed"),
                cache_hits=rt.cache_hits,
                phase=final_status,
                force=True,
                final_status=final_status,
            )

    def _run_resume_job(
        self,
        job_id: str,
        missing_entries: list[dict[str, Any]],
        existing_by_key: dict[str, dict[str, Any]],
        rt: sources.Runtime,
        run_followup: bool = True,
    ) -> None:
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                return
            entries = copy.deepcopy(job["entries"])
            diagnostics = [
                copy.deepcopy(d)
                for d in job["diagnostics"]
                if d.get("code") not in {"RUN_INTERRUPTED", "RUN_FAILED"}
            ]
            lang = job["lang"]
            cancel_event = job["cancel"]

        by_entry = {e["ID"]: e for e in entries}

        def attach_source(res: dict[str, Any]) -> None:
            if not res.get("evidence_id"):
                res["evidence_id"] = f"{job_id}:{res['key']}"
            src_entry = by_entry.get(res["key"], {})
            res.setdefault("source_page", src_entry.get("_source_page"))
            res.setdefault("raw_reference", src_entry.get("_raw_reference", ""))
            res.setdefault("manuscript_locations", list(src_entry.get("_citation_locations") or []))

        merged_by_key: dict[str, dict[str, Any]] = copy.deepcopy(existing_by_key)
        for res in merged_by_key.values():
            attach_source(res)

        def ordered_results() -> list[dict[str, Any]]:
            return [merged_by_key[e["ID"]] for e in entries if e["ID"] in merged_by_key]

        results_lock = threading.Lock()
        final_status = "failed"
        error_msg: str | None = None
        results: list[dict[str, Any]] = ordered_results()

        try:
            with sources.use_runtime(rt):
                if missing_entries and not cancel_event.is_set():
                    def _on_resume_result(res: dict[str, Any]) -> None:
                        attach_source(res)
                        with results_lock:
                            merged_by_key[res["key"]] = res
                            self._publish(
                                job,
                                ordered_results(),
                                diagnostics,
                                complete=False,
                                cache_hits=rt.cache_hits,
                                phase="verifying",
                            )

                    verified_missing = verify_entries(
                        missing_entries,
                        max_workers=self.max_workers,
                        cancelled=cancel_event.is_set,
                        on_result=_on_resume_result,
                        lang=lang,
                    )
                    for res in verified_missing:
                        attach_source(res)
                        merged_by_key[res["key"]] = res

                results = ordered_results()
                if (
                    run_followup
                    and not cancel_event.is_set()
                    and _covers_all_entries(entries, results)
                ):
                    fu_targets = [
                        i
                        for i, r in enumerate(results)
                        if not r.get("manual_only") and needs_follow_up(r)
                    ]
                    fu_total = len(fu_targets)
                    fu_done = 0
                    self._publish(
                        job,
                        results,
                        diagnostics,
                        complete=False,
                        cache_hits=rt.cache_hits,
                        phase="follow_up",
                        force=True,
                        follow_up_done=0,
                        follow_up_total=fu_total,
                    )
                    if fu_targets:
                        fu_workers = max(1, min(self.max_workers, len(fu_targets)))

                        def _run_fu_slot(slot: int, res_snap: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                            if cancel_event.is_set():
                                return slot, res_snap
                            try:
                                updated = review_reference(
                                    by_entry[res_snap["key"]],
                                    res_snap,
                                    cancelled=cancel_event.is_set,
                                    evidence_prefix=job_id,
                                    lang=lang,
                                )
                            except Exception as exc:
                                updated = unverified_follow_up(res_snap, exc, lang=lang)
                            return slot, updated

                        if fu_workers == 1:
                            for idx in fu_targets:
                                if cancel_event.is_set():
                                    break
                                slot, updated = _run_fu_slot(idx, results[idx])
                                results[slot] = updated
                                fu_done += 1
                                self._publish(
                                    job,
                                    results,
                                    diagnostics,
                                    complete=False,
                                    cache_hits=rt.cache_hits,
                                    phase="follow_up",
                                    follow_up_done=fu_done,
                                    follow_up_total=fu_total,
                                )
                        else:
                            with ThreadPoolExecutor(max_workers=fu_workers) as fu_pool:
                                futs = [
                                    sources.submit_in_context(fu_pool, _run_fu_slot, idx, results[idx])
                                    for idx in fu_targets
                                ]
                                for fut in as_completed(futs):
                                    slot, updated = fut.result()
                                    results[slot] = updated
                                    fu_done += 1
                                    self._publish(
                                        job,
                                        results,
                                        diagnostics,
                                        complete=False,
                                        cache_hits=rt.cache_hits,
                                        phase="follow_up",
                                        follow_up_done=fu_done,
                                        follow_up_total=fu_total,
                                    )

                complete = _covers_all_entries(entries, results) and not cancel_event.is_set()
                final_status = "completed" if complete else "cancelled"
                if not complete:
                    diagnostics.append(
                        {
                            "code": "RUN_INTERRUPTED",
                            "severity": "warning",
                            "message": "Audit stopped before completion; partial evidence retained.",
                        }
                    )
        except Exception as exc:
            error_msg = str(exc)
            results = ordered_results()
            for entry in entries:
                if not any(r["key"] == entry["ID"] for r in results):
                    failed_ref = unverified_reference(entry, exc, lang=lang)
                    attach_source(failed_ref)
                    results.append(failed_ref)
            diagnostics.append(
                {
                    "code": "RUN_FAILED",
                    "severity": "error",
                    "message": f"Audit interrupted by unexpected error: {type(exc).__name__}",
                }
            )
            final_status = "failed"
        finally:
            with self._lock:
                job["error"] = error_msg
                job["diagnostics"] = diagnostics
            self._publish(
                job,
                results,
                diagnostics,
                complete=(final_status == "completed"),
                cache_hits=rt.cache_hits,
                phase=final_status,
                force=True,
                final_status=final_status,
                initial_audit_completed=(final_status == "completed"),
            )

    def get_version(self, job_id: str) -> int:
        """Return the current monotonic version integer for a job without copying its report."""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            return int(job["version"])

    def _get_review_plan_locked(self, job: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        """Lazily compute and cache review_plan + base_fingerprint only for completed jobs."""
        if job["status"] != "completed" or not job["report"]:
            return {}, None
        cached = job.get("_plan_cache")
        if cached is not None and cached[0] == job["version"]:
            return copy.deepcopy(cached[1]), cached[2]
        draft = revision_draft(job["id"], job["entries"], job["report"], lang=job["lang"])
        plan = draft["plan"]
        base_fp = draft["base_fingerprint"]
        job["_plan_cache"] = (job["version"], plan, base_fp)
        return copy.deepcopy(plan), base_fp

    def get(self, job_id: str) -> dict[str, Any]:
        """Return the locked JobSnapshot dict for job_id."""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            report = copy.deepcopy(job["report"])
            plan, base_fp = self._get_review_plan_locked(job)
            rev_ctx = job.get("revision_context") or {}
            parent_job_id = str(rev_ctx.get("parent_id") or "") or None
            ctx_counts = {
                k: len(v)
                for k, v in (job.get("citation_contexts") or {}).items()
                if isinstance(v, list) and v
            }
            return {
                "id": job["id"],
                "version": int(job["version"]),
                "parent_job_id": parent_job_id,
                "status": job["status"],
                "filename": job["filename"],
                "created_at": job["created_at"],
                "updated_at": job["updated_at"],
                "progress": dict(job["progress"]),
                "report": report,
                "review_plan": plan,
                "base_fingerprint": base_fp,
                "citation_context_counts": ctx_counts,
                "acknowledgements": copy.deepcopy(job["acknowledgements"]),
                "error": job.get("error"),
            }

    def list_recent(self, limit: int | None = 20) -> list[dict[str, Any]]:
        """List retained audit jobs newest first, with an optional limit."""
        with self._lock:
            ordered = sorted(
                self.jobs.values(),
                key=lambda item: item["created"],
                reverse=True,
            )
            if limit is not None:
                ordered = ordered[: max(1, int(limit))]
            return [
                {
                    "id": j["id"],
                    "status": j["status"],
                    "filename": j["filename"],
                    "created_at": j["created_at"],
                    "updated_at": j["updated_at"],
                    "progress": dict(j["progress"]),
                    "risk_counts": {
                        **dict.fromkeys(RISK_LEVELS, 0),
                        **(j["report"].get("summary", {}).get("risk_counts") or {}),
                    },
                }
                for j in ordered
            ]

    def delete(self, job_id: str) -> dict[str, Any]:
        """Remove a terminal job and its stored snapshot."""
        with self._lock:
            job = self.jobs[job_id]
            if job["status"] in self.ACTIVE:
                raise JobActiveError("Queued or running audit jobs cannot be deleted.")
            self.snapshots.mark_deleted(job_id)
            del self.jobs[job_id]
        if not self.snapshots.delete(job_id):
            raise OSError("Could not delete the audit snapshot")
        return {"id": job_id, "deleted": True}

    def cancel(self, job_id: str) -> dict[str, Any]:
        """Request cancellation of a job."""
        publish_queued: tuple[dict[str, Any], list[dict[str, Any]]] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            job["cancel"].set()
            if job["status"] == "queued":
                publish_queued = (job, copy.deepcopy(job["diagnostics"]))
            status = job["status"]
        if publish_queued is not None:
            self._publish(
                publish_queued[0], [], publish_queued[1], complete=False, cache_hits=0,
                phase="cancelled", force=True, final_status="cancelled",
            )
            status = "cancelled"
        return {"id": job_id, "cancelled": True, "status": status}

    def resume(
        self,
        job_id: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resume an interrupted/failed job by verifying missing entries and running follow-up."""
        req = payload if isinstance(payload, dict) else {}
        write_payload: tuple[int, str] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            if job["status"] in self.ACTIVE:
                raise JobActiveError("Job is already running")
            merged_settings = dict(job.get("settings") or {})
            if isinstance(req.get("settings"), dict):
                merged_settings.update(req["settings"])
            rt, follow_up_enabled, _ = _build_runtime(
                merged_settings,
                cache_dir=self.cache_dir,
                source_coordinator=self.source_coordinator,
            )
            run_followup = bool(req.get("follow_up", job.get("follow_up_enabled", follow_up_enabled)))
            entries = copy.deepcopy(job["entries"])
            refs = copy.deepcopy(job["report"].get("references") or [])
            initial_completed = bool(job.get("initial_audit_completed", False))

            existing_valid: dict[str, dict[str, Any]] = {}
            for ref in refs:
                key = str(ref.get("key") or "")
                if not key:
                    continue
                if not initial_completed and _is_failed_placeholder(ref):
                    continue
                existing_valid[key] = ref

            missing_entries = [e for e in entries if e["ID"] not in existing_valid]
            missing_keys = [e["ID"] for e in missing_entries]

            job["settings"] = merged_settings
            job["follow_up_enabled"] = run_followup
            job["cancel"].clear()
            job["status"] = "running"
            job["error"] = None
            job["updated_at"] = _utc_now()
            job["progress"] = {
                "checked": len(existing_valid),
                "total": len(entries),
                "phase": "verifying" if missing_entries else "follow_up",
            }
            if isinstance(job.get("report"), dict) and job["report"]:
                job["report"].setdefault("run", {}).update(execution_status="running", completed=False)
                job["report"].setdefault("coverage", {})["input_complete"] = False
            if self.snapshots.state_dir is not None:
                write_payload = self._serialize_snapshot_locked(job)
            else:
                self._bump_version_locked(job)

        if write_payload is not None:
            self._write_snapshot(job_id, write_payload[0], write_payload[1])

        self.pool.submit(
            self._run_resume_job,
            job_id,
            missing_entries,
            existing_valid,
            rt,
            run_followup,
        )
        return {
            "id": job_id,
            "status": "running",
            "missing_keys": missing_keys,
        }

    def continue_followup(
        self,
        job_id: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Trigger follow-up verification for unresolved or explicitly targeted keys.

        When called with ``resume=True``, delegates to :meth:`resume` to verify any
        missing entries first so an interrupted job can reach ``completed`` status.
        """
        req = payload if isinstance(payload, dict) else {}
        if req.get("resume") is True:
            resumed = self.resume(job_id, req)
            return {
                "id": job_id,
                "status": resumed["status"],
                "target_keys": resumed["missing_keys"],
                "resumed": True,
            }

        requested_keys = req.get("keys")
        write_payload: tuple[int, str] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            if job["status"] in self.ACTIVE:
                raise ValueError("Job is already running")
            refs = [
                ref for ref in job["report"].get("references") or []
                if not ref.get("manual_only")
            ]
            if requested_keys is not None:
                if not isinstance(requested_keys, list) or not all(
                    isinstance(k, str) for k in requested_keys
                ):
                    raise ValueError("keys must be a list of strings")
                known_keys = {r["key"] for r in refs}
                target_keys = [k for k in requested_keys if k in known_keys]
            else:
                target_keys = [r["key"] for r in refs if r.get("status") != "OK"]

            if not target_keys:
                return {"id": job_id, "status": job["status"], "target_keys": []}

            rt, _, _ = _build_runtime(
                job.get("settings"),
                cache_dir=self.cache_dir,
                source_coordinator=self.source_coordinator,
            )
            job["cancel"].clear()
            job["status"] = "running"
            job["updated_at"] = _utc_now()
            job["progress"] = {
                "checked": len(job["report"].get("references") or []),
                "total": len(job["entries"]),
                "phase": "follow_up",
                "follow_up_done": 0,
                "follow_up_total": len(target_keys),
            }
            job["report"]["run"].update(execution_status="running", completed=False)
            job["report"]["coverage"]["input_complete"] = False
            if self.snapshots.state_dir is not None:
                write_payload = self._serialize_snapshot_locked(job)
            else:
                self._bump_version_locked(job)

        if write_payload is not None:
            self._write_snapshot(job_id, write_payload[0], write_payload[1])

        self.pool.submit(self._run_followup_job, job_id, target_keys, rt)
        return {"id": job_id, "status": "running", "target_keys": target_keys}

    def _completed_job_locked(self, job_id: str) -> dict[str, Any]:
        job = self.jobs[job_id]
        if job["status"] != "completed":
            raise JobNotCompletedError(job["status"])
        return job

    def revise(self, job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Preview or apply surgical .bib revisions, optionally launching a child audit job."""
        if not isinstance(payload, dict):
            raise ValueError("Revision payload must be a JSON object")
        mode = str(payload.get("mode") or "preview").strip().lower()
        if mode not in {"preview", "apply"}:
            raise ValueError("mode must be 'preview' or 'apply'")
        selections = payload.get("selections") or []
        rerun = bool(payload.get("rerun", False))
        supplied_fp = payload.get("base_fingerprint")
        if supplied_fp is not None and not isinstance(supplied_fp, str):
            raise ValueError("base_fingerprint must be a string")

        with self._lock:
            job = self._completed_job_locked(job_id)
            entries = copy.deepcopy(job["entries"])
            report = copy.deepcopy(job["report"])
            lang = job["lang"]
            filename = job["filename"]
            raw_bib = job["raw_bib"] or render_entries_bibtex(entries)
            settings = copy.deepcopy(job.get("settings") or {})
            if supplied_fp:
                cached = job.get("_plan_cache")
                expected_fp = (
                    cached[2]
                    if cached is not None and cached[0] == job["version"]
                    else fingerprint(entries, report)
                )
                if supplied_fp != expected_fp:
                    raise RevisionConflictError(
                        "Parent report changed since revision preview opened; refresh and retry"
                    )

        revised_entries, changes = build_revision_changes(
            entries, report, selections, lang=lang
        )
        bib_patch = build_bib_patch(raw_bib, changes, filename=filename)

        child_job_id: str | None = None
        if mode == "apply":
            write_payload: tuple[int, str] | None = None
            with self._lock:
                job = self._completed_job_locked(job_id)
                if supplied_fp:
                    current_fp = fingerprint(job["entries"], job["report"])
                    if supplied_fp != current_fp:
                        raise RevisionConflictError(
                            "Parent report changed since revision preview opened; refresh and retry"
                        )
                job["patched_bib"] = bib_patch["patched_bib"]
                job["latest_diff"] = bib_patch["unified_diff"]
                job["updated_at"] = _utc_now()
                if self.snapshots.state_dir is not None:
                    write_payload = self._serialize_snapshot_locked(job)
                else:
                    self._bump_version_locked(job)
            if write_payload is not None:
                self._write_snapshot(job_id, write_payload[0], write_payload[1])

            if rerun:
                with self._lock:
                    parent_job = self.jobs[job_id]
                    parent_contexts = copy.deepcopy(parent_job.get("citation_contexts") or {})
                    parent_source_kind = parent_job.get("source_kind")
                child_payload = {
                    "filename": filename,
                    "source_kind": parent_source_kind,
                    "entries": revised_entries,
                    "diagnostics": [
                        copy.deepcopy(d)
                        for d in (report.get("diagnostics") or [])
                        if d.get("code") != "RUN_INTERRUPTED"
                    ],
                    "raw_bib": bib_patch["patched_bib"],
                    "citation_contexts": parent_contexts,
                    "settings": settings,
                    "lang": lang,
                    "revision_context": {
                        "parent_id": job_id,
                        "changes": changes,
                        "changed_entries": len({c["key"] for c in changes}),
                        "parent_statuses": {
                            r["key"]: r.get("status")
                            for r in (report.get("references") or [])
                        },
                    },
                }
                child_job_id = self.start(child_payload)

        return {
            "id": job_id,
            "mode": mode,
            "changes": changes,
            "bib_patch": bib_patch,
            "child_job_id": child_job_id,
        }

    def acknowledge(self, job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist a human review confirmation mark for a citation key."""
        if not isinstance(payload, dict):
            raise ValueError("Acknowledge payload must be a JSON object")
        key = str(payload.get("key") or "").strip()
        if not key:
            raise ValueError("key is required")
        acknowledged = payload.get("acknowledged")
        if not isinstance(acknowledged, bool):
            raise ValueError("acknowledged must be a boolean")
        note = str(payload.get("note") or "")[:1000]

        write_payload: tuple[int, str] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            known_keys = {e["ID"] for e in job["entries"]}
            if key not in known_keys:
                raise KeyError(key)
            now_iso = _utc_now()
            job["acknowledgements"][key] = {
                "acknowledged": acknowledged,
                "note": note,
                "updated_at": now_iso,
            }
            job["updated_at"] = now_iso
            self._apply_acknowledgements(job)
            acks_copy = copy.deepcopy(job["acknowledgements"])
            if self.snapshots.state_dir is not None:
                write_payload = self._serialize_snapshot_locked(job)
            else:
                self._bump_version_locked(job)

        if write_payload is not None:
            self._write_snapshot(job_id, write_payload[0], write_payload[1])

        return {
            "id": job_id,
            "key": key,
            "acknowledged": acknowledged,
            "note": note,
            "acknowledgements": acks_copy,
        }

    def enrich(self, job_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Plan safe additive .bib enrichment and return surgical changes + bib_patch."""
        req = payload if isinstance(payload, dict) else {}
        venue_style = str(req.get("venue_style") or "preserve").strip().lower()
        if venue_style not in {"preserve", "short", "full"}:
            raise ValueError("venue_style must be 'preserve', 'short', or 'full'")
        requested_keys = req.get("keys")
        if requested_keys is not None and (
            not isinstance(requested_keys, list)
            or not all(isinstance(k, str) for k in requested_keys)
        ):
            raise ValueError("keys must be a list of strings")

        with self._lock:
            job = self._completed_job_locked(job_id)
            entries = copy.deepcopy(job["entries"])
            results = copy.deepcopy(job["report"].get("references") or [])
            lang = normalize_lang(req.get("lang") or job["lang"])
            filename = job["filename"]
            raw_bib = job["raw_bib"] or render_entries_bibtex(entries)

        if requested_keys is not None:
            key_set = set(requested_keys)
            target_entries = [e for e in entries if e.get("ID") in key_set]
            target_results = [r for r in results if r.get("key") in key_set]
        else:
            target_entries = entries
            target_results = results

        changes = core.plan_enrichment_changes(
            target_entries,
            target_results,
            venue_style=venue_style,
            lang=lang,
        )
        bib_patch = build_bib_patch(raw_bib, changes, filename=filename)
        return {
            "id": job_id,
            "venue_style": venue_style,
            "changes": changes,
            "bib_patch": bib_patch,
        }

    def check_claims(
        self,
        job_id: str,
        payload: dict[str, Any] | None = None,
        *,
        allow_private_provider: bool = False,
    ) -> dict[str, Any]:
        """Run optional Phase 2 citation-claim consistency checks on a job's references."""
        req = payload if isinstance(payload, dict) else {}
        requested_keys = req.get("keys")
        if requested_keys is not None and (
            not isinstance(requested_keys, list)
            or not all(isinstance(k, str) for k in requested_keys)
        ):
            raise ValueError("keys must be a list of strings")
        extra_contexts = req.get("contexts")
        if extra_contexts is not None and not isinstance(extra_contexts, dict):
            raise ValueError("contexts must be an object mapping citation keys to context lists")
        provider = req.get("provider")
        if provider is not None and not isinstance(provider, dict):
            raise ValueError("provider must be a JSON object")

        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            results = copy.deepcopy(job["report"].get("references") or [])
            stored_contexts = copy.deepcopy(job.get("citation_contexts") or {})
            lang = normalize_lang(req.get("lang") or job["lang"])
            settings = copy.deepcopy(job.get("settings") or {})

        merged_contexts: dict[str, list[dict[str, Any]]] = dict(stored_contexts)
        if isinstance(extra_contexts, dict):
            for k, v in extra_contexts.items():
                if isinstance(v, list):
                    merged_contexts[str(k)] = list(v)

        rt, _, _ = _build_runtime(
            settings,
            cache_dir=self.cache_dir,
            source_coordinator=self.source_coordinator,
        )
        with sources.use_runtime(rt):
            outcome = run_claim_checks(
                merged_contexts,
                results,
                provider=provider,
                keys=requested_keys,
                allow_private_provider=allow_private_provider,
                lang=lang,
            )

        write_payload: tuple[int, str] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                return outcome
            existing = job.get("claim_checks")
            if (
                requested_keys is not None
                and isinstance(existing, dict)
                and isinstance(existing.get("items"), list)
            ):
                replaced_set = set(requested_keys)
                kept_items = [
                    copy.deepcopy(it)
                    for it in existing["items"]
                    if isinstance(it, dict) and str(it.get("key") or "") not in replaced_set
                ]
                merged_items = kept_items + copy.deepcopy(outcome.get("items") or [])
                merged_checks = {
                    **copy.deepcopy(outcome),
                    "checked_count": len(merged_items),
                    "verdict_counts": dict(
                        Counter(str(it.get("verdict") or "UNVERIFIED") for it in merged_items)
                    ),
                    "items": merged_items,
                }
            else:
                merged_checks = copy.deepcopy(outcome)

            job["claim_checks"] = merged_checks
            if isinstance(job.get("report"), dict) and job["report"]:
                job["report"]["claim_checks"] = copy.deepcopy(merged_checks)
                job["report"].setdefault("run", {})["claim_support_checked"] = bool(
                    merged_checks.get("checked_count")
                )
            job["updated_at"] = _utc_now()
            if self.snapshots.state_dir is not None:
                write_payload = self._serialize_snapshot_locked(job)
            else:
                self._bump_version_locked(job)
        if write_payload is not None:
            self._write_snapshot(job_id, write_payload[0], write_payload[1])
        return outcome

    def compare_jobs(self, parent_id: str, child_id: str) -> dict[str, Any]:
        """Compare risk convergence between a parent audit job and a revised child audit job."""
        with self._lock:
            parent = self.jobs.get(parent_id)
            if parent is None:
                raise KeyError(parent_id)
            child = self.jobs.get(child_id)
            if child is None:
                raise KeyError(child_id)
            p_report = copy.deepcopy(parent["report"])
            c_report = copy.deepcopy(child["report"])
            lang = child["lang"]

        p_refs = {str(r.get("key") or ""): r for r in (p_report.get("references") or [])}
        c_refs = {str(r.get("key") or ""): r for r in (c_report.get("references") or [])}

        def _lvl(ref: dict[str, Any] | None) -> str:
            if not ref:
                return "none"
            if ref.get("retracted"):
                return "high"
            return str((ref.get("hallucination_risk") or {}).get("level") or "unknown")

        before_counts = {lvl: 0 for lvl in RISK_LEVELS}
        after_counts = {lvl: 0 for lvl in RISK_LEVELS}
        for ref in p_refs.values():
            lvl = _lvl(ref)
            before_counts[lvl] = before_counts.get(lvl, 0) + 1
        for ref in c_refs.values():
            lvl = _lvl(ref)
            after_counts[lvl] = after_counts.get(lvl, 0) + 1

        delta_counts = {lvl: after_counts[lvl] - before_counts[lvl] for lvl in RISK_LEVELS}

        risky = {"high", "medium", "unknown"}
        severe = {"high", "medium"}
        clean = {"none", "low"}

        resolved_keys: list[str] = []
        remaining_risk_keys: list[str] = []
        new_risk_keys: list[str] = []

        changes: list[dict[str, str | None]] = []
        for key in sorted(set(p_refs) | set(c_refs)):
            p_lvl = _lvl(p_refs.get(key)) if key in p_refs else None
            c_lvl = _lvl(c_refs.get(key)) if key in c_refs else None
            if p_lvl != c_lvl:
                changes.append({"key": key, "before": p_lvl, "after": c_lvl})
            if p_lvl in risky and c_lvl in clean:
                resolved_keys.append(key)
            if c_lvl in severe:
                remaining_risk_keys.append(key)
                if p_lvl not in severe:
                    new_risk_keys.append(key)

        high = f"{risk_label('high', lang)} {before_counts['high']}→{after_counts['high']}"
        medium = f"{risk_label('medium', lang)} {before_counts['medium']}→{after_counts['medium']}"
        summary = (
            f"较上一轮：{high} · {medium} · 已解决 {len(resolved_keys)} 条"
            if lang == "zh"
            else f"Delta vs parent: {high} · {medium} · Resolved {len(resolved_keys)}"
        )

        return {
            "parent_job_id": parent_id,
            "child_job_id": child_id,
            "before_total": len(p_refs),
            "after_total": len(c_refs),
            "before_risk_counts": before_counts,
            "after_risk_counts": after_counts,
            "delta_risk_counts": delta_counts,
            "changes": changes,
            "resolved_keys": resolved_keys,
            "remaining_risk_keys": remaining_risk_keys,
            "new_risk_keys": new_risk_keys,
            "summary": summary,
        }

    def export(
        self,
        job_id: str,
        fmt: str,
        *,
        lang: str = "zh",
    ) -> tuple[bytes, str, str]:
        """Export job results in any of the 6 formats: md, html, json, csv, bib, patch."""
        fmt_norm = fmt.strip().lower()
        lang_norm = normalize_lang(lang)
        with self._lock:
            job = self._completed_job_locked(job_id)
            report = copy.deepcopy(job["report"])
            report["run"]["execution_status"] = job["status"]
            entries = copy.deepcopy(job["entries"])
            raw_bib = job["raw_bib"] or render_entries_bibtex(entries)
            patched_bib = job.get("patched_bib")
            latest_diff = job.get("latest_diff", "")
            filename = job["filename"]

        stem = _safe_export_stem(filename)

        if fmt_norm == "md":
            content = report_markdown(report, lang=lang_norm).encode("utf-8")
            return content, "text/markdown; charset=utf-8", f"{stem}-report.md"
        if fmt_norm == "html":
            content = report_html(report, lang=lang_norm).encode("utf-8")
            return content, "text/html; charset=utf-8", f"{stem}-report.html"
        if fmt_norm == "json":
            content = report_json(report).encode("utf-8")
            return content, "application/json; charset=utf-8", f"{stem}-report.json"
        if fmt_norm == "csv":
            plan = core.build_review_plan(report, lang=lang_norm)
            content = core.review_plan_csv(plan, lang=lang_norm).encode("utf-8")
            return content, "text/csv; charset=utf-8", f"{stem}-review.csv"
        if fmt_norm == "bib":
            bib_text = patched_bib if patched_bib is not None else raw_bib
            return bib_text.encode("utf-8"), "application/x-bibtex; charset=utf-8", f"{stem}-revised.bib"
        if fmt_norm == "patch":
            diff_text = latest_diff
            if not diff_text and patched_bib is None:
                # Auto-generate preview diff from safe recommendations if user hasn't revised yet
                plan = core.build_review_plan(report, lang=lang_norm)
                auto_changes = []
                for item in list(plan.get("items") or []) + list(plan.get("partial_appendix") or []):
                    for rec in item.get("recommendations") or []:
                        auto_changes.append(
                            {
                                "key": item["key"],
                                "field": rec["field"],
                                "from": rec.get("from", ""),
                                "to": rec["to"],
                                "reason": rec.get("reason", ""),
                                "evidence_ids": rec.get("evidence_ids", []),
                                "source_urls": rec.get("source_urls", []),
                            }
                        )
                if auto_changes:
                    diff_text = build_bib_patch(raw_bib, auto_changes, filename=filename)["unified_diff"]
            return diff_text.encode("utf-8"), "text/x-diff; charset=utf-8", f"{stem}.patch"

        raise ValueError(f"Unsupported export format: {fmt!r} (expected md|html|json|csv|bib|patch)")

    def _restore(self) -> None:
        now = time.time()
        max_jobs = self._max_jobs()
        retention_seconds = self._retention_seconds()
        for path, record in self.snapshots.load():
            try:
                job_id = str(record["id"])
                if path != self.snapshots.path(job_id):
                    continue
                pinned = bool(record.get("pinned", False))
                if not pinned and (
                    len(self.jobs) >= max_jobs
                    or (now - float(record["created"])) > retention_seconds
                ):
                    self.snapshots.delete(job_id)
                    continue
                entries = validate_entries(record["entries"])
                report = record["report"]
                if (
                    not isinstance(report, dict)
                    or not isinstance(report.get("references"), list)
                    or any(not isinstance(ref, dict) for ref in report["references"])
                ):
                    continue
                # Preserve historical evidence while applying today's display labels.
                lang = normalize_lang(record.get("lang"))
                for ref in report["references"]:
                    risk = ref.get("hallucination_risk") if isinstance(ref, dict) else None
                    if isinstance(risk, dict) and isinstance(risk.get("level"), str):
                        risk["label"] = risk_label(risk["level"], lang)
                status = str(record["status"])
                diagnostics = list(report.get("diagnostics") or [])
                diagnostic_codes = {d.get("code") for d in diagnostics}
                covers_all = _covers_all_entries(entries, report["references"])
                initial_audit_completed = record.get(
                    "initial_audit_completed",
                    status == "completed"
                    and (report.get("run") or {}).get("completed") is True
                    and not diagnostic_codes.intersection({"RUN_INTERRUPTED", "RUN_FAILED"}),
                ) is True
                initial_audit_completed = initial_audit_completed and covers_all
                if status in self.ACTIVE or (status == "completed" and not initial_audit_completed):
                    status = "failed" if "RUN_FAILED" in diagnostic_codes else "cancelled"
                    record.setdefault("progress", {})["phase"] = status
                    report.setdefault("run", {})["completed"] = False
                    report["run"]["execution_status"] = status
                    report.setdefault("coverage", {})["input_complete"] = False
                    report.setdefault("summary", {})["needs_review"] = True
                    report.setdefault("diagnostics", []).append(
                        {
                            "code": "RUN_INTERRUPTED",
                            "severity": "warning",
                            "message": "The stored audit was incomplete; available evidence was retained.",
                        }
                    )
                elif status not in {"completed", "cancelled", "failed"}:
                    continue
                self.jobs[job_id] = {
                    "id": job_id,
                    "status": status,
                    "filename": str(record.get("filename") or "references.bib"),
                    "source_kind": record.get("source_kind") or (report.get("run") or {}).get("source_kind"),
                    "lang": lang,
                    "created": float(record["created"]),
                    "created_at": str(record.get("created_at") or _utc_now()),
                    "updated_at": str(record.get("updated_at") or _utc_now()),
                    "entries": entries,
                    "diagnostics": list(report.get("diagnostics") or []),
                    "raw_bib": record.get("raw_bib"),
                    "patched_bib": record.get("patched_bib"),
                    "latest_diff": str(record.get("latest_diff") or ""),
                    "follow_up_enabled": bool(record.get("follow_up_enabled", True)),
                    "initial_audit_completed": initial_audit_completed,
                    "pinned": pinned,
                    "revision_context": copy.deepcopy(report.get("run", {}).get("revision")),
                    "citation_contexts": copy.deepcopy(record.get("citation_contexts") or {}),
                    "claim_checks": copy.deepcopy(report.get("claim_checks")),
                    "settings": _persisted_settings(record.get("settings")),
                    "acknowledgements": dict(record.get("acknowledgements") or {}),
                    "progress": dict(
                        record.get("progress")
                        or {
                            "checked": len(report.get("references") or []),
                            "total": len(entries),
                            "phase": status,
                        }
                    ),
                    "report": report,
                    "error": record.get("error"),
                    "version": 0,
                    "_plan_cache": None,
                    "published": 0.0,
                    "cancel": threading.Event(),
                }
                self._apply_acknowledgements(self.jobs[job_id])
            except (ValueError, KeyError, TypeError):
                continue

    def close(self) -> None:
        with self._lock:
            for job in self.jobs.values():
                job["cancel"].set()
        self.pool.shutdown(wait=True)


__all__ = [
    "AuditJobs",
    "JOB_RETENTION_SECONDS",
    "JobActiveError",
    "JobNotCompletedError",
    "JobSnapshots",
    "MAX_ACTIVE_JOBS",
    "MAX_JOBS",
    "RevisionConflictError",
    "make_report",
    "render_entries_bibtex",
    "validate_diagnostics",
    "validate_entries",
]
