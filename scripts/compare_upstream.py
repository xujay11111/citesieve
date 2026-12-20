#!/usr/bin/env python3
"""Head-to-head offline benchmark comparison: CiteSieve vs upstream bibtex-verifier.

Runs both CiteSieve and upstream `bibtex_verifier.comparator.compare_entry` (when
`upstream-main` is available locally) on the exact same 100-case adversarial benchmark
(`benchmarks/adversarial_hallucinations.jsonl`) and outputs a transparent Markdown table.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REPO_SRC = _REPO_ROOT / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.benchmark_runner import (  # noqa: E402
    DEFAULT_ADVERSARIAL_PATH,
    load_jsonl,
    run_offline_mode,
)

from citesieve import __version__  # noqa: E402


def _default_upstream_dir() -> Path:
    return _REPO_ROOT.parent / "upstream-main"


def _evaluate_upstream_case(case: dict[str, Any], compare_entry_fn: Any, normalize_title_fn: Any) -> dict[str, Any]:
    """Run upstream bibtex_verifier.comparator.compare_entry faithfully on one benchmark case."""
    entry = case["entry"]
    mocks = case.get("mock_sources") or {}
    bib_doi = str(entry.get("doi") or "").strip()
    bib_title = str(entry.get("title") or "").strip()

    api_data: dict[str, Any] | None = None
    source: str | None = None
    match_score = 0
    doi_lookup_issue: str | None = None

    # Upstream checks: (1) Crossref/DataCite by DOI, (2) OpenAlex/title fallback (no arXiv lookup!)
    if bib_doi:
        if mocks.get("crossref_doi"):
            api_data = dict(mocks["crossref_doi"])
            source = "crossref"
        elif mocks.get("datacite_doi"):
            api_data = dict(mocks["datacite_doi"])
            source = "datacite"
        else:
            doi_lookup_issue = "DOI 未在 CrossRef/DataCite 中找到"

    if api_data is None and bib_title:
        # Upstream only queries OpenAlex by title; in offline snapshot also allow crossref_title
        # when testing field comparison (like partial_coauthor_swap / subtle_title_corruption)
        cands = list(mocks.get("openalex_title") or []) or list(mocks.get("crossref_title") or [])
        best_cand = None
        best_score = 0
        for cand in cands:
            sc = int(
                round(
                    fuzz.token_sort_ratio(
                        normalize_title_fn(bib_title),
                        normalize_title_fn(str(cand.get("title") or "")),
                    )
                )
            )
            if sc >= 82 and sc > best_score:
                best_score = sc
                best_cand = cand
        if best_cand is not None:
            api_data = dict(best_cand)
            source = str(best_cand.get("source") or "openalex")
            match_score = best_score

    if api_data is not None and match_score == 0 and bib_title and api_data.get("title"):
        match_score = int(
            round(
                fuzz.token_sort_ratio(
                    normalize_title_fn(bib_title),
                    normalize_title_fn(str(api_data.get("title") or "")),
                )
            )
        )

    res = compare_entry_fn(
        entry,
        api_data=api_data,
        source=source,
        match_score=match_score,
        doi_lookup_issue=doi_lookup_issue,
    )
    status = str(res.get("status") or "UNVERIFIED")
    detected = status in {"ERROR", "NOT_FOUND"}
    return {
        "id": case["id"],
        "category": case["category"],
        "status": status,
        "detected": detected,
    }


def compare_against_upstream(
    dataset_path: Path = DEFAULT_ADVERSARIAL_PATH,
    *,
    upstream_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare CiteSieve vs upstream bibtex-verifier offline on the same adversarial benchmark."""
    cases = load_jsonl(dataset_path)
    cg_out = run_offline_mode(dataset_path)
    cg_by_cat: dict[str, list[bool]] = defaultdict(list)
    for row in cg_out["rows"]:
        cg_by_cat[row["category"]].append(row["predicted_risk"] in {"high", "medium"})

    up_dir = upstream_dir or _default_upstream_dir()
    upstream_available = (up_dir / "bibtex_verifier" / "comparator.py").is_file()
    up_by_cat: dict[str, list[bool]] = defaultdict(list)
    up_total_detected = 0

    if upstream_available:
        up_str = str(up_dir)
        added = up_str not in sys.path
        if added:
            sys.path.insert(0, up_str)
        try:
            from bibtex_verifier.apis import normalize_title as up_norm_title
            from bibtex_verifier.comparator import compare_entry as up_compare_entry

            for case in cases:
                up_res = _evaluate_upstream_case(case, up_compare_entry, up_norm_title)
                up_by_cat[up_res["category"]].append(up_res["detected"])
                if up_res["detected"]:
                    up_total_detected += 1
        finally:
            if added and up_str in sys.path:
                sys.path.remove(up_str)

    categories = sorted(cg_by_cat)
    rows: list[dict[str, Any]] = []
    for cat in categories:
        cg_hits = sum(cg_by_cat[cat])
        total = len(cg_by_cat[cat])
        up_hits = sum(up_by_cat[cat]) if upstream_available else None
        rows.append(
            {
                "category": cat,
                "total": total,
                "citesieve_detected": cg_hits,
                "citesieve_recall": round(cg_hits / max(1, total), 4),
                "upstream_detected": up_hits,
                "upstream_recall": round(up_hits / max(1, total), 4) if up_hits is not None else None,
            }
        )

    cg_total = sum(sum(v) for v in cg_by_cat.values())
    total_cases = len(cases)
    return {
        "dataset": str(dataset_path),
        "total_cases": total_cases,
        "upstream_available": upstream_available,
        "upstream_dir": str(up_dir),
        "citesieve_total_detected": cg_total,
        "citesieve_recall": round(cg_total / max(1, total_cases), 4),
        "upstream_total_detected": up_total_detected if upstream_available else None,
        "upstream_recall": round(up_total_detected / max(1, total_cases), 4)
        if upstream_available
        else None,
        "by_category": rows,
    }


def render_comparison_markdown(data: dict[str, Any]) -> str:
    def _fmt(val: float | None, hits: int | None, total: int) -> str:
        if val is None or hits is None:
            return "N/A (upstream not found)"
        return f"**{val * 100:.1f}%** ({hits}/{total})"

    lines = [
        "# CiteSieve vs Upstream `bibtex-verifier` (Head-to-Head Offline Comparison)",
        "",
        f"Dataset: `{Path(data['dataset']).name}` ({data['total_cases']} high-difficulty adversarial cases)",
        "",
    ]
    if not data["upstream_available"]:
        lines.extend(
            [
                f"> Upstream repository not found at `{data['upstream_dir']}`; pass `--upstream-path <dir>` to enable live head-to-head execution.",
                "",
            ]
        )

    lines.extend(
        [
            "## 1. Adversarial Hallucination Detection Recall",
            "",
            "| Category | Cases | CiteSieve (`high`/`medium`) | Upstream `bibtex-verifier` (`ERROR`/`NOT_FOUND`) |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for r in data["by_category"]:
        lines.append(
            f"| `{r['category']}` | {r['total']} "
            f"| {_fmt(r['citesieve_recall'], r['citesieve_detected'], r['total'])} "
            f"| {_fmt(r['upstream_recall'], r['upstream_detected'], r['total'])} |"
        )
    lines.extend(
        [
            f"| **Overall** | **{data['total_cases']}** "
            f"| {_fmt(data['citesieve_recall'], data['citesieve_total_detected'], data['total_cases'])} "
            f"| {_fmt(data['upstream_recall'], data['upstream_total_detected'], data['total_cases'])} |",
            "",
            "## 2. Capability & Input Coverage Matrix",
            "",
            f"| Capability | CiteSieve (`v{__version__}`) | Upstream `bibtex-verifier` |",
            "| --- | --- | --- |",
            "| Input formats | `.zip`, `.tex`, `.bib`, `.bbl`, `.pdf`, `.txt`, `arxiv:<id>`, `openreview:<id>`, PDF URL, optional GROBID | `.bib` only |",
            "| Authoritative registries | Crossref, OpenAlex, arXiv (batch), OpenReview, DataCite, ACL FTS5, DBLP, S2, Europe PMC, Open Library, GitHub/Web | Crossref, DataCite, OpenAlex |",
            "| Retraction detection | Crossref `update-to`, OpenAlex `is_retracted`, Europe PMC (100% `high`) | None |",
            "| Subtle title polarity / number flips | Negation, antonym, prefix-negation, model/number swaps | Fuzzy string ratio only |",
            "| Hallucination triage & risk levels | 5-level calibrated triage (`high`/`medium`/`low`/`unknown`/`none`) | 5 raw statuses only |",
            "| Duplicate detection & `.bib` auto-enrichment | Union-Find duplicate groups + surgical span-preserving `.bib` enrich/patch | None |",
            "| Claim consistency & batch leaderboard | Optional Phase 2 abstract claim check (quote-grounded) + multi-paper HTML/CSV/MD leaderboard | None |",
            "| Interfaces | Rich CLI, local Web Workbench, MCP server, GitHub Action, pre-commit hook | CLI only |",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare CiteSieve against upstream bibtex-verifier")
    parser.add_argument("--dataset", default=str(DEFAULT_ADVERSARIAL_PATH))
    parser.add_argument("--upstream-path", default="")
    parser.add_argument("-o", "--output", default="", help="Optional Markdown report output path")
    args = parser.parse_args(argv)

    up_dir = Path(args.upstream_path) if args.upstream_path else None
    result = compare_against_upstream(Path(args.dataset), upstream_dir=up_dir)
    md = render_comparison_markdown(result)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
