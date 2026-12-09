"""Workflow orchestration: pipeline, follow-up, revisions, claims, batch, jobs, reporters, server, CLI, MCP."""

from __future__ import annotations

from citesieve.workflow.batch import (
    batch_summary_csv,
    batch_summary_html,
    batch_summary_markdown,
    run_batch_audit,
)
from citesieve.workflow.claims import check_claims
from citesieve.workflow.followup import needs_follow_up, review_reference
from citesieve.workflow.jobs import AuditJobs, make_report
from citesieve.workflow.pipeline import verify_entries, verify_reference
from citesieve.workflow.report import report_html, report_json, report_markdown
from citesieve.workflow.revisions import build_revision_changes, version_patch
from citesieve.workflow.server import WorkbenchServer, create_server

__all__ = [
    "AuditJobs",
    "WorkbenchServer",
    "batch_summary_csv",
    "batch_summary_html",
    "batch_summary_markdown",
    "build_revision_changes",
    "check_claims",
    "create_server",
    "make_report",
    "needs_follow_up",
    "report_html",
    "report_json",
    "report_markdown",
    "review_reference",
    "run_batch_audit",
    "verify_entries",
    "verify_reference",
    "version_patch",
]
