#!/usr/bin/env python3
"""Summarize review workload recorded in a real-paper JSONL snapshot."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

RISK_LEVELS = ("high", "medium", "low", "unknown", "none")
DEFAULT_SNAPSHOT = Path(__file__).resolve().parents[1] / "benchmarks" / "real_public_replay.jsonl"


@dataclass
class Workload:
    references: int = 0
    risks: Counter = field(default_factory=Counter)
    unverified: int = 0
    metadata: int = 0
    source_failures: int = 0
    review: int = 0

    def add(self, row: dict) -> None:
        level = row.get("predicted_risk")
        if level not in RISK_LEVELS:
            level = "unknown"
        unverified = row.get("status") in (None, "", "UNVERIFIED")
        self.references += 1
        self.risks[level] += 1
        self.unverified += unverified
        self.metadata += bool(row.get("api_data") or (row.get("recorded_sources") and row.get("source")))
        self.source_failures += has_source_failure(row)
        self.review += level != "none" or unverified or bool((row.get("entry") or {}).get("_extraction_review"))


def has_source_failure(row: dict) -> bool:
    """Count affected references once, even if several sources failed."""
    return bool(row.get("api_errors")) or any(
        attempt.get("outcome") in {"failed", "error"}
        or (attempt.get("outcome") == "skipped" and attempt.get("reason") == "source_paused")
        for attempt in (row.get("source_trace") or [])
    )


@dataclass
class SnapshotSummary:
    total: Workload = field(default_factory=Workload)
    disciplines: dict[str, Workload] = field(default_factory=lambda: defaultdict(Workload))
    papers: dict[tuple[str, str], Workload] = field(default_factory=lambda: defaultdict(Workload))
    source_kinds: Counter = field(default_factory=Counter)

    def add(self, row: dict) -> None:
        discipline = str(row.get("discipline") or "Unspecified")
        paper = str(row.get("paper") or "Unspecified")
        for workload in (self.total, self.disciplines[discipline], self.papers[discipline, paper]):
            workload.add(row)
        self.source_kinds[str(row.get("source_kind") or "Unspecified")] += 1


def summarize(path: Path) -> SnapshotSummary:
    summary = SnapshotSummary()
    with path.open(encoding="utf-8") as stream:
        for index, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path}:{index}: {error.msg}") from error
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{index}: expected a JSON object")
            summary.add(row)
    if not summary.total.references:
        raise ValueError(f"{path}: no snapshot references")
    return summary


def markdown_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(summary: SnapshotSummary) -> str:
    columns = [
        "Refs", "High priority", "Needs review", "Minor issues", "Inconclusive",
        "No issues found", "Unverified", "Metadata retained", "Source failure", "Review workload",
    ]

    def line(*cells: str) -> str:
        return "| " + " | ".join(markdown_cell(cell) for cell in cells) + " |"

    def row(workload: Workload, *labels: str) -> str:
        total = workload.references

        def rate(count: int) -> str:
            return f"{count} ({count / total:.1%})"

        return line(
            *labels, str(total), str(workload.risks["high"]), str(workload.risks["medium"]),
            rate(workload.risks["low"]), rate(workload.risks["unknown"]), str(workload.risks["none"]),
            rate(workload.unverified), rate(workload.metadata), rate(workload.source_failures),
            rate(workload.review),
        )

    return "\n".join([
        "# Recorded real-paper snapshot review workload",
        "",
        "Each row uses sampled references as its denominator. Discipline and overall rates pool references.",
        "",
        "- **Inconclusive** counts recorded `unknown` labels and missing or unfamiliar labels. "
        "**Unverified** counts `UNVERIFIED` and missing statuses, including when the recorded risk is high.",
        "- **Metadata retained** counts references with a primary record or a selected source in an adapter recording. "
        "**Source failure** counts references with at least one recorded failed, errored, or paused source.",
        "- **Review workload** counts the union of non-`none` labels, unverified statuses, and "
        "entries marked for extraction review. Each reference counts once.",
        "",
        "## By discipline",
        "",
        line("Discipline", *columns),
        line("---", *(["---:"] * len(columns))),
        *(row(workload, discipline) for discipline, workload in sorted(summary.disciplines.items())),
        row(summary.total, "**Overall**"),
        "",
        "## By paper",
        "",
        line("Discipline", "Paper", *columns),
        line("---", "---", *(["---:"] * len(columns))),
        *(row(workload, discipline, paper) for (discipline, paper), workload in sorted(summary.papers.items())),
        "",
        "## Input paths",
        "",
        *(f"- `{kind}` — {count} references" for kind, count in sorted(summary.source_kinds.items())),
        "",
        "Rates describe workload and available evidence in the recorded snapshot. "
        "The snapshot has no independently adjudicated correctness labels.",
        "",
    ])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", nargs="?", type=Path, default=DEFAULT_SNAPSHOT)
    args = parser.parse_args()
    try:
        print(render_markdown(summarize(args.snapshot)), end="")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
