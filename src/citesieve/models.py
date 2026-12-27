"""Shared data models, status/risk constants, and schema conventions for CiteSieve."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any, Literal, TypedDict

SCHEMA_VERSION: int = 2

ENTRY_STATUSES: tuple[str, ...] = (
    "OK",
    "WARNING",
    "ERROR",
    "NOT_FOUND",
    "UNVERIFIED",
)

STATUS_ORDER: dict[str, int] = {
    "ERROR": 0,
    "NOT_FOUND": 1,
    "UNVERIFIED": 2,
    "WARNING": 3,
    "OK": 4,
}

RISK_LEVELS: tuple[str, ...] = (
    "high",
    "medium",
    "low",
    "unknown",
    "none",
)

RISK_ORDER: dict[str, int] = {
    "high": 0,
    "medium": 1,
    "low": 2,
    "unknown": 3,
    "none": 4,
}

CHECK_STATES: tuple[str, ...] = (
    "matched",
    "needs_review",
    "mismatch",
    "not_provided",
    "source_missing",
    "unverified",
)

FOLLOW_UP_OUTCOMES: tuple[str, ...] = (
    "SUPPORTED",
    "PARTIALLY_SUPPORTED",
    "NEEDS_REVIEW",
    "UNVERIFIED",
)

EntryStatus = Literal["OK", "WARNING", "ERROR", "NOT_FOUND", "UNVERIFIED"]
RiskLevel = Literal["high", "medium", "low", "unknown", "none"]
CheckState = Literal[
    "matched",
    "needs_review",
    "mismatch",
    "not_provided",
    "source_missing",
    "unverified",
]
FollowUpOutcome = Literal["SUPPORTED", "PARTIALLY_SUPPORTED", "NEEDS_REVIEW", "UNVERIFIED"]


class DiagnosticDict(TypedDict, total=False):
    code: str
    message: str
    severity: str
    file: str
    key: str
    line: int


class IssueDetailDict(TypedDict, total=False):
    code: str
    field: str
    severity: str
    input_value: Any
    source_value: Any
    message: str


class SourceTraceDict(TypedDict, total=False):
    source: str
    query: str
    outcome: str
    reason: str
    elapsed_ms: int
    cached: bool


class RiskDict(TypedDict, total=False):
    level: str
    code: str
    label: str
    summary: str
    reasons: list[str]
    reason_codes: list[str]
    recommendation: str


class BibEntryDict(TypedDict, total=False):
    ID: str
    ENTRYTYPE: str
    title: str
    author: str
    editor: str
    year: str
    doi: str
    url: str
    journal: str
    booktitle: str
    publisher: str
    volume: str
    number: str
    pages: str
    eprint: str
    archiveprefix: str
    archivePrefix: str
    arxiv_id: str
    isbn: str
    issn: str
    pmid: str
    pmcid: str
    note: str
    howpublished: str
    raw_reference: str
    _extraction_review: bool


class CheckResultDict(TypedDict, total=False):
    state: str
    input_value: Any
    source_value: Any


class SourceRecordDict(TypedDict, total=False):
    source: str
    title: str
    authors: list[str]
    editors: list[str]
    year: str
    doi: str
    arxiv_id: str
    venue: str
    url: str
    entry_type: str
    volume: str
    number: str
    pages: str
    publisher: str
    software_version: str
    metadata_route: str
    publication_dates: dict[str, str]
    linked_registry_doi: str
    retracted: bool
    retraction_notice: str
    raw_id: str
    crossref_type: str
    author_names: list[dict[str, str]]
    citation_role: str
    abstract: str


class VerificationResultDict(TypedDict, total=False):
    key: str
    status: str
    bib_title: str
    bib_authors: str
    bib_year: str
    bib_doi: str
    source: str | None
    match_score: int
    api_data: SourceRecordDict | dict[str, Any] | None
    checks: dict[str, CheckResultDict | dict[str, Any]]
    issues: list[str]
    issue_details: list[IssueDetailDict]
    source_trace: list[SourceTraceDict]
    candidates: list[dict[str, Any]]
    original_fields: BibEntryDict | dict[str, Any]
    hallucination_risk: RiskDict | None
    follow_up: dict[str, Any] | None
    follow_up_constraints: dict[str, Any] | None
    evidence_id: str
    arxiv_comparison: dict[str, Any] | None
    arxiv_version_evidence: list[dict[str, Any]]
    corroborating_records: list[SourceRecordDict]
    retracted: bool
    acknowledged: bool
    manual_only: bool
    raw_reference: str
    locator_lookup: dict[str, Any]


class ReportDict(TypedDict, total=False):
    schema_version: int
    lang: str
    run: dict[str, Any]
    coverage: dict[str, Any]
    summary: dict[str, Any]
    diagnostics: list[DiagnosticDict]
    source_failures: list[dict[str, Any]]
    duplicates: list[dict[str, Any]]
    references: list[VerificationResultDict]
    follow_up: dict[str, Any]
    claim_checks: dict[str, Any]


@dataclass
class CheckResult:
    """Field-level verification check outcome."""

    state: str
    input_value: Any = None
    source_value: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "input_value": self.input_value,
            "source_value": self.source_value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CheckResult:
        return cls(
            state=str(data.get("state", "unverified")),
            input_value=data.get("input_value"),
            source_value=data.get("source_value"),
        )


@dataclass
class SourceRecord:
    """Normalized bibliographic metadata returned by any external source adapter."""

    source: str
    title: str = ""
    authors: list[str] = dataclass_field(default_factory=list)
    editors: list[str] = dataclass_field(default_factory=list)
    year: str = ""
    doi: str = ""
    arxiv_id: str = ""
    venue: str = ""
    url: str = ""
    entry_type: str = ""
    volume: str = ""
    number: str = ""
    pages: str = ""
    publisher: str = ""
    software_version: str = ""
    metadata_route: str = ""
    publication_dates: dict[str, str] = dataclass_field(default_factory=dict)
    linked_registry_doi: str = ""
    retracted: bool = False
    retraction_notice: str = ""
    raw_id: str = ""
    extra: dict[str, Any] = dataclass_field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "source": self.source,
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "doi": self.doi,
            "venue": self.venue,
            "url": self.url,
            "retracted": self.retracted,
        }
        if self.editors:
            result["editors"] = list(self.editors)
        if self.arxiv_id:
            result["arxiv_id"] = self.arxiv_id
        if self.entry_type:
            result["entry_type"] = self.entry_type
        if self.volume:
            result["volume"] = self.volume
        if self.number:
            result["number"] = self.number
        if self.pages:
            result["pages"] = self.pages
        if self.publisher:
            result["publisher"] = self.publisher
        if self.software_version:
            result["software_version"] = self.software_version
        if self.metadata_route:
            result["metadata_route"] = self.metadata_route
        if self.publication_dates:
            result["publication_dates"] = dict(self.publication_dates)
        if self.linked_registry_doi:
            result["linked_registry_doi"] = self.linked_registry_doi
        if self.retraction_notice:
            result["retraction_notice"] = self.retraction_notice
        if self.raw_id:
            result["raw_id"] = self.raw_id
        for key, value in self.extra.items():
            if key not in result:
                result[key] = value
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SourceRecord:
        known = {
            "source",
            "title",
            "authors",
            "editors",
            "year",
            "doi",
            "arxiv_id",
            "venue",
            "url",
            "entry_type",
            "volume",
            "number",
            "pages",
            "publisher",
            "software_version",
            "metadata_route",
            "publication_dates",
            "linked_registry_doi",
            "retracted",
            "retraction_notice",
            "raw_id",
        }
        extra = {k: v for k, v in data.items() if k not in known}
        return cls(
            source=str(data.get("source", "")),
            title=str(data.get("title") or ""),
            authors=[str(a) for a in (data.get("authors") or []) if a is not None],
            editors=[str(e) for e in (data.get("editors") or []) if e is not None],
            year=str(data.get("year") or ""),
            doi=str(data.get("doi") or ""),
            arxiv_id=str(data.get("arxiv_id") or ""),
            venue=str(data.get("venue") or ""),
            url=str(data.get("url") or ""),
            entry_type=str(data.get("entry_type") or ""),
            volume=str(data.get("volume") or ""),
            number=str(data.get("number") or ""),
            pages=str(data.get("pages") or ""),
            publisher=str(data.get("publisher") or ""),
            software_version=str(data.get("software_version") or ""),
            metadata_route=str(data.get("metadata_route") or ""),
            publication_dates=dict(data.get("publication_dates") or {}),
            linked_registry_doi=str(data.get("linked_registry_doi") or ""),
            retracted=bool(data.get("retracted", False)),
            retraction_notice=str(data.get("retraction_notice") or ""),
            raw_id=str(data.get("raw_id") or ""),
            extra=extra,
        )


@dataclass
class VerificationResult:
    """Canonical per-entry verification result produced by core/workflow."""

    key: str
    status: str
    bib_title: str = ""
    bib_authors: str = ""
    bib_year: str = ""
    bib_doi: str = ""
    source: str | None = None
    match_score: int = 0
    api_data: dict[str, Any] | None = None
    checks: dict[str, dict[str, Any]] = dataclass_field(default_factory=dict)
    issues: list[str] = dataclass_field(default_factory=list)
    issue_details: list[dict[str, Any]] = dataclass_field(default_factory=list)
    source_trace: list[dict[str, Any]] = dataclass_field(default_factory=list)
    candidates: list[dict[str, Any]] = dataclass_field(default_factory=list)
    original_fields: dict[str, Any] = dataclass_field(default_factory=dict)
    hallucination_risk: dict[str, Any] | None = None
    follow_up: dict[str, Any] | None = None
    follow_up_constraints: dict[str, Any] | None = None
    evidence_id: str = ""
    arxiv_comparison: dict[str, Any] | None = None
    arxiv_version_evidence: list[dict[str, Any]] = dataclass_field(default_factory=list)
    retracted: bool = False
    acknowledged: bool = False
    extra: dict[str, Any] = dataclass_field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "key": self.key,
            "status": self.status,
            "bib_title": self.bib_title,
            "bib_authors": self.bib_authors,
            "bib_year": self.bib_year,
            "bib_doi": self.bib_doi,
            "source": self.source,
            "match_score": self.match_score,
            "api_data": self.api_data,
            "checks": dict(self.checks),
            "issues": list(self.issues),
            "issue_details": list(self.issue_details),
            "source_trace": list(self.source_trace),
            "candidates": list(self.candidates),
            "original_fields": dict(self.original_fields),
            "retracted": self.retracted,
        }
        if self.hallucination_risk is not None:
            result["hallucination_risk"] = self.hallucination_risk
        if self.follow_up is not None:
            result["follow_up"] = self.follow_up
        if self.follow_up_constraints is not None:
            result["follow_up_constraints"] = self.follow_up_constraints
        if self.evidence_id:
            result["evidence_id"] = self.evidence_id
        if self.arxiv_comparison is not None:
            result["arxiv_comparison"] = self.arxiv_comparison
        if self.arxiv_version_evidence:
            result["arxiv_version_evidence"] = list(self.arxiv_version_evidence)
        if self.acknowledged:
            result["acknowledged"] = True
        for key, value in self.extra.items():
            if key not in result:
                result[key] = value
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VerificationResult:
        known = {
            "key",
            "status",
            "bib_title",
            "bib_authors",
            "bib_year",
            "bib_doi",
            "source",
            "match_score",
            "api_data",
            "checks",
            "issues",
            "issue_details",
            "source_trace",
            "candidates",
            "original_fields",
            "hallucination_risk",
            "follow_up",
            "follow_up_constraints",
            "evidence_id",
            "arxiv_comparison",
            "arxiv_version_evidence",
            "retracted",
            "acknowledged",
        }
        extra = {k: v for k, v in data.items() if k not in known}
        return cls(
            key=str(data.get("key", "")),
            status=str(data.get("status", "UNVERIFIED")),
            bib_title=str(data.get("bib_title") or ""),
            bib_authors=str(data.get("bib_authors") or ""),
            bib_year=str(data.get("bib_year") or ""),
            bib_doi=str(data.get("bib_doi") or ""),
            source=data.get("source"),
            match_score=int(data.get("match_score") or 0),
            api_data=data.get("api_data"),
            checks=dict(data.get("checks") or {}),
            issues=list(data.get("issues") or []),
            issue_details=list(data.get("issue_details") or []),
            source_trace=list(data.get("source_trace") or []),
            candidates=list(data.get("candidates") or []),
            original_fields=dict(data.get("original_fields") or {}),
            hallucination_risk=data.get("hallucination_risk"),
            follow_up=data.get("follow_up"),
            follow_up_constraints=data.get("follow_up_constraints"),
            evidence_id=str(data.get("evidence_id") or ""),
            arxiv_comparison=data.get("arxiv_comparison"),
            arxiv_version_evidence=list(data.get("arxiv_version_evidence") or []),
            retracted=bool(data.get("retracted", False)),
            acknowledged=bool(data.get("acknowledged", False)),
            extra=extra,
        )


@dataclass
class PatchHunk:
    """A span-anchored, format-preserving replacement inside a .bib file."""

    key: str
    field: str
    old_value: str
    new_value: str
    start_offset: int
    end_offset: int
    line_start: int = 0
    line_end: int = 0
    reason: str = ""
    evidence_ids: list[str] = dataclass_field(default_factory=list)
    source_urls: list[str] = dataclass_field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "field": self.field,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "reason": self.reason,
            "evidence_ids": list(self.evidence_ids),
            "source_urls": list(self.source_urls),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PatchHunk:
        return cls(
            key=str(data["key"]),
            field=str(data["field"]),
            old_value=str(data.get("old_value", "")),
            new_value=str(data.get("new_value", "")),
            start_offset=int(data["start_offset"]),
            end_offset=int(data["end_offset"]),
            line_start=int(data.get("line_start", 0)),
            line_end=int(data.get("line_end", 0)),
            reason=str(data.get("reason", "")),
            evidence_ids=list(data.get("evidence_ids") or []),
            source_urls=list(data.get("source_urls") or []),
        )


__all__ = [
    "BibEntryDict",
    "CHECK_STATES",
    "CheckResult",
    "CheckResultDict",
    "CheckState",
    "DiagnosticDict",
    "ENTRY_STATUSES",
    "EntryStatus",
    "FOLLOW_UP_OUTCOMES",
    "FollowUpOutcome",
    "IssueDetailDict",
    "PatchHunk",
    "RISK_LEVELS",
    "RISK_ORDER",
    "ReportDict",
    "RiskDict",
    "RiskLevel",
    "SCHEMA_VERSION",
    "STATUS_ORDER",
    "SourceRecord",
    "SourceRecordDict",
    "SourceTraceDict",
    "VerificationResult",
    "VerificationResultDict",
]
