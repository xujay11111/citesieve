"""Unified Rich CLI for CiteSieve: check, serve, mcp, doctor, and index update."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape as rich_escape
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from citesieve import __version__, core, sources
from citesieve.i18n import normalize_lang, risk_label, status_label
from citesieve.models import ENTRY_STATUSES, RISK_LEVELS
from citesieve.project.arxiv_source import fetch_arxiv_paper
from citesieve.project.bbl import omit_ambiguous_bbl_contexts
from citesieve.project.bib_patch import build_bib_patch
from citesieve.project.claims import extract_citation_contexts
from citesieve.project.intake import preview_input
from citesieve.project.latex import collect_latex_project
from citesieve.project.remote_sources import (
    fetch_openreview_paper,
    fetch_pdf_url_paper,
)
from citesieve.sources.cs import inspect_acl_index
from citesieve.workflow.batch import (
    batch_summary_csv,
    batch_summary_html,
    batch_summary_markdown,
    run_batch_audit,
)
from citesieve.workflow.claims import check_claims
from citesieve.workflow.followup import needs_follow_up, review_reference, unverified_follow_up
from citesieve.workflow.jobs import make_report, render_entries_bibtex
from citesieve.workflow.mcp_server import run_mcp_server
from citesieve.workflow.pipeline import verify_entries
from citesieve.workflow.report import report_html, report_json, report_markdown
from citesieve.workflow.runner import (
    followup_target_indices,
    resolve_remote_intake,
    run_parallel_followup,
)
from citesieve.workflow.server import create_server

_BIB_ENTRY_HEADER_RE = re.compile(r"^\s*@[A-Za-z][A-Za-z0-9_-]*\s*[{(]\s*([^,\s}]+)\s*,")
_DIFF_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _default_cache_dir() -> Path:
    return Path.home() / ".cache" / "citesieve" / "metadata"


def _default_state_dir() -> Path:
    return Path.home() / ".cache" / "citesieve" / "jobs"


def _ensure_not_overwriting(output_path: Path, protected_inputs: list[Path]) -> None:
    resolved_out = output_path.resolve()
    for inp in protected_inputs:
        resolved_inp = inp.resolve()
        if resolved_out == resolved_inp or (
            resolved_out.exists()
            and resolved_inp.exists()
            and resolved_out.samefile(resolved_inp)
        ):
            raise ValueError(
                f"Output path '{output_path}' must not overwrite input file '{inp}'"
            )


def _git_changed_bib_keys(bib_paths: list[Path], *, diff_base: str = "") -> set[str]:
    """Identify BibTeX keys added or modified in git working tree, index, PR base, or new files."""
    changed_keys: set[str] = set()
    explicit_base = (diff_base or "").strip()
    gh_base = os.environ.get("GITHUB_BASE_REF", "").strip() if not explicit_base else ""

    def _run_git(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str] | None:
        try:
            return subprocess.run(
                cmd,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None

    for bib_path in bib_paths:
        resolved = bib_path.resolve()
        if not resolved.is_file():
            continue
        lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
        # Map 1-based line number to enclosing BibTeX entry key (excluding blank/comment gaps between entries)
        line_to_key: dict[int, str] = {}
        current_key = ""
        open_delim = "{"
        close_delim = "}"
        depth = 0
        for idx, line in enumerate(lines, 1):
            m = _BIB_ENTRY_HEADER_RE.match(line)
            if m:
                current_key = m.group(1).strip()
                header_prefix = line[: m.end()]
                open_delim = "(" if "(" in header_prefix and "{" not in header_prefix else "{"
                close_delim = ")" if open_delim == "(" else "}"
                depth = 0
            if current_key:
                if line.strip():
                    line_to_key[idx] = current_key
                escaped = False
                for ch in line:
                    if escaped:
                        escaped = False
                        continue
                    if ch == "\\":
                        escaped = True
                        continue
                    if ch == open_delim:
                        depth += 1
                    elif ch == close_delim:
                        depth -= 1
                if depth <= 0:
                    current_key = ""

        repo_dir = resolved.parent
        # Untracked new .bib file inside a git repo: treat every entry in the file as changed
        wt = _run_git(["git", "rev-parse", "--is-inside-work-tree"], repo_dir)
        if wt is not None and wt.returncode == 0 and wt.stdout.strip() == "true":
            tracked = _run_git(["git", "ls-files", "--error-unmatch", "--", str(resolved)], repo_dir)
            if tracked is not None and tracked.returncode != 0:
                changed_keys.update(line_to_key.values())
                continue

        diff_cmds: list[list[str]] = [
            ["git", "diff", "--unified=0", "--", str(resolved)],
            ["git", "diff", "--cached", "--unified=0", "--", str(resolved)],
        ]
        if explicit_base:
            base_probe = _run_git(["git", "diff", "--unified=0", f"{explicit_base}...HEAD", "--", str(resolved)], repo_dir)
            if base_probe is not None and base_probe.returncode == 0:
                diff_cmds.append(["git", "diff", "--unified=0", f"{explicit_base}...HEAD", "--", str(resolved)])
            else:
                diff_cmds.append(["git", "diff", "--unified=0", explicit_base, "--", str(resolved)])
        elif gh_base:
            for candidate in (f"origin/{gh_base}...HEAD", f"{gh_base}...HEAD"):
                probe = _run_git(["git", "diff", "--unified=0", candidate, "--", str(resolved)], repo_dir)
                if probe is not None and probe.returncode == 0:
                    diff_cmds.append(["git", "diff", "--unified=0", candidate, "--", str(resolved)])
                    break

        diff_lines: set[int] = set()
        for cmd in diff_cmds:
            proc = _run_git(cmd, repo_dir)
            if proc is None or proc.returncode != 0:
                continue
            for dline in proc.stdout.splitlines():
                hm = _DIFF_HUNK_RE.match(dline)
                if hm:
                    start = int(hm.group(1))
                    count = int(hm.group(2)) if hm.group(2) is not None else 1
                    if count == 0:
                        continue
                    for ln in range(start, start + count):
                        diff_lines.add(ln)

        for ln in diff_lines:
            key = line_to_key.get(ln)
            if key:
                changed_keys.add(key)
    return changed_keys


def _load_cli_input(
    input_arg: str | Path,
    *,
    main: str = "",
    grobid_url: str = "",
    allow_private_provider: bool = False,
) -> dict[str, Any]:
    """Load any supported input (arxiv:<id>, openreview:<id>, PDF URL, .zip, .tex, dir, .bib, .bbl, .pdf, .txt)."""
    raw_arg = str(input_arg).strip()
    input_path = Path(raw_arg)

    remote = resolve_remote_intake(
        raw_arg,
        grobid_url=grobid_url,
        allow_private_provider=allow_private_provider,
        arxiv_fetcher=fetch_arxiv_paper,
        openreview_fetcher=fetch_openreview_paper,
        pdf_url_fetcher=fetch_pdf_url_paper,
    )
    if remote is not None:
        return {
            "filename": remote["filename"],
            "source_kind": remote["source_kind"],
            "entries": remote["entries"],
            "diagnostics": remote["diagnostics"],
            "raw_bib": remote.get("raw_bib") or "",
            "bib_paths": [],
            "protected_inputs": [],
            "unused_entries": 0,
            "used_keys": None,
            "citation_contexts": remote.get("citation_contexts") or {},
        }

    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")

    if input_path.is_dir() or input_path.suffix.lower() in {".tex", ".bib", ".bbl"}:
        proj = collect_latex_project(input_path, main=main)
        bib_paths = [Path(p) for p in proj["bib_files"]]
        input_files = [Path(p) for p in proj["tex_files"]] + bib_paths + [
            Path(p) for p in proj.get("bbl_files", [])
        ]
        if input_path.is_file() and input_path not in input_files:
            input_files.append(input_path)
        contexts: dict[str, list[dict[str, Any]]] = {}
        if proj.get("main_tex"):
            try:
                contexts = extract_citation_contexts(
                    input_path if input_path.is_dir() else Path(proj["main_tex"]),
                    main=main,
                )
            except Exception:
                contexts = {}
        return {
            "filename": input_path.name,
            "source_kind": proj.get("source_format", "bib"),
            "entries": proj["entries"],
            "diagnostics": proj["diagnostics"],
            "raw_bib": proj["raw_bib"],
            "bib_paths": bib_paths,
            "protected_inputs": input_files,
            "unused_entries": len(proj["uncited_keys"]),
            "used_keys": len(proj["cited_keys"]) if proj["main_tex"] else None,
            "citation_contexts": omit_ambiguous_bbl_contexts(proj["entries"], contexts),
        }

    suffix = input_path.suffix.lower()
    if suffix in {".zip", ".pdf"}:
        b64 = base64.b64encode(input_path.read_bytes()).decode("ascii")
        prev_payload: dict[str, Any] = {
            "filename": input_path.name,
            "content_base64": b64,
            "main_tex": main,
            "allow_private_provider": allow_private_provider,
        }
        if grobid_url:
            prev_payload["grobid_url"] = grobid_url
        prev = preview_input(prev_payload)
    else:
        text = input_path.read_text(encoding="utf-8", errors="replace")
        prev = preview_input(
            {
                "filename": input_path.name,
                "content": text,
                "allow_private_provider": allow_private_provider,
            }
        )

    return {
        "filename": input_path.name,
        "source_kind": prev.get("source_kind") or prev.get("format") or "txt",
        "entries": prev["entries"],
        "diagnostics": prev["diagnostics"],
        "raw_bib": prev.get("raw_bib") or "",
        "bib_paths": [input_path] if suffix == ".bib" else [],
        "protected_inputs": [input_path],
        "unused_entries": 0,
        "used_keys": None,
        "citation_contexts": prev.get("citation_contexts") or {},
    }


def _load_cli_inputs(
    input_args: str | Path | list[str | Path],
    *,
    main: str = "",
    grobid_url: str = "",
    allow_private_provider: bool = False,
) -> dict[str, Any]:
    """Load one or more CLI targets, merging multiple inputs cleanly (e.g. pre-commit multi-.bib)."""
    raw_list = [input_args] if isinstance(input_args, (str, Path)) else list(input_args)
    if len(raw_list) == 1:
        return _load_cli_input(
            raw_list[0],
            main=main,
            grobid_url=grobid_url,
            allow_private_provider=allow_private_provider,
        )

    merged_entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    merged_diags: list[dict[str, Any]] = []
    raw_bib_parts: list[str] = []
    bib_paths: list[Path] = []
    protected_inputs: list[Path] = []
    unused_entries = 0
    citation_contexts: dict[str, list[dict[str, Any]]] = {}
    filenames: list[str] = []
    source_kinds: set[str] = set()

    for target in raw_list:
        part = _load_cli_input(
            target,
            main=main,
            grobid_url=grobid_url,
            allow_private_provider=allow_private_provider,
        )
        filenames.append(str(part["filename"]))
        if part.get("source_kind"):
            source_kinds.add(str(part["source_kind"]))
        for entry in part["entries"]:
            eid = str(entry.get("ID") or "")
            if eid and eid in seen_ids:
                continue
            if eid:
                seen_ids.add(eid)
            merged_entries.append(entry)
        merged_diags.extend(part["diagnostics"])
        if part.get("raw_bib"):
            raw_bib_parts.append(str(part["raw_bib"]))
        for bp in part["bib_paths"]:
            if bp not in bib_paths:
                bib_paths.append(bp)
        for pi in part["protected_inputs"]:
            if pi not in protected_inputs:
                protected_inputs.append(pi)
        unused_entries += int(part.get("unused_entries") or 0)
        for ck, ctx_list in (part.get("citation_contexts") or {}).items():
            citation_contexts.setdefault(ck, []).extend(ctx_list)

    label = ", ".join(filenames[:3]) + (f" (+{len(filenames) - 3})" if len(filenames) > 3 else "")
    return {
        "filename": label,
        "source_kind": next(iter(source_kinds)) if len(source_kinds) == 1 else "multi",
        "entries": merged_entries,
        "diagnostics": merged_diags,
        "raw_bib": "\n\n".join(raw_bib_parts),
        "bib_paths": bib_paths,
        "protected_inputs": protected_inputs,
        "unused_entries": unused_entries,
        "used_keys": None,
        "citation_contexts": citation_contexts,
    }


def _collect_safe_changes(report: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    plan = core.build_review_plan(report, lang=lang)
    changes: list[dict[str, Any]] = []
    for item in list(plan.get("items") or []) + list(plan.get("partial_appendix") or []):
        for rec in item.get("recommendations") or []:
            changes.append(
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
    return changes


def _should_fail(report: dict[str, Any], fail_on: str) -> bool:
    if fail_on == "none":
        return False
    risk_counts = (report.get("summary") or {}).get("risk_counts") or {}
    has_retracted = any(r.get("retracted") for r in (report.get("references") or []))
    if fail_on == "high":
        return bool(risk_counts.get("high", 0) > 0 or has_retracted)
    if fail_on == "medium":
        return bool(
            risk_counts.get("high", 0) > 0
            or risk_counts.get("medium", 0) > 0
            or has_retracted
        )
    return bool((report.get("summary") or {}).get("needs_review", False))


def _cmd_check(args: argparse.Namespace) -> int:
    lang = normalize_lang(args.lang)
    json_stdout = bool(args.json)
    console = Console(stderr=json_stdout)
    err_console = Console(stderr=True)

    cache_dir = None if args.no_cache else _default_cache_dir()
    rt = sources.Runtime(
        email=args.email or "",
        cache_dir=cache_dir,
    )

    grobid_url = str(getattr(args, "grobid_url", "") or os.environ.get("CITESIEVE_GROBID_URL") or "").strip()

    try:
        with sources.use_runtime(rt):
            loaded = _load_cli_inputs(
                args.path,
                main=args.main or "",
                grobid_url=grobid_url,
                allow_private_provider=bool(getattr(args, "allow_private_provider", False)),
            )
    except (OSError, ValueError, RuntimeError, sources.ApiRequestError, sources.SourceNotFound) as exc:
        err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
        return 2

    protected = loaded["protected_inputs"]
    for out_arg in (args.output, args.patch_out, args.bib_out, getattr(args, "enrich_bib", "")):
        if out_arg:
            try:
                _ensure_not_overwriting(Path(out_arg), protected)
            except ValueError as exc:
                err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
                return 2

    entries: list[dict[str, Any]] = loaded["entries"]
    diagnostics: list[dict[str, Any]] = loaded["diagnostics"]

    if args.changed_only:
        changed_keys = _git_changed_bib_keys(
            loaded["bib_paths"],
            diff_base=str(getattr(args, "diff_base", "") or ""),
        )
        if changed_keys:
            entries = [e for e in entries if e.get("ID") in changed_keys]
        else:
            entries = []
            diagnostics.append(
                {
                    "code": "NO_CHANGED_ENTRIES",
                    "severity": "warning",
                    "message": (
                        "No modified BibTeX keys detected in git diff."
                        if lang == "en"
                        else "git diff 中未检测到改动的 BibTeX 引用键。"
                    ),
                }
            )

    source_kind = loaded.get("source_kind") or ""
    kind_tag = f" [dim]({rich_escape(source_kind)})[/dim]" if source_kind else ""
    console.print(
        f"[bold]CiteSieve[/bold] v{__version__} · [cyan]{rich_escape(loaded['filename'])}[/cyan]"
        f"{kind_tag} ({len(entries)} {'entries' if lang == 'en' else '条引用'})"
    )

    results: list[dict[str, Any]] = []
    plain_progress = (not console.is_terminal) and (not json_stdout)
    with sources.use_runtime(rt):
        if entries:
            total_entries = len(entries)
            if plain_progress:
                done_lock = threading.Lock()
                done_count = 0

                def _on_plain_result(_r: dict[str, Any]) -> None:
                    nonlocal done_count
                    with done_lock:
                        done_count += 1
                        cur = done_count
                    if cur % 10 == 0 or cur == total_entries:
                        msg = (
                            f"[Pass 1] Verified {cur}/{total_entries} entries"
                            if lang == "en"
                            else f"[初检] 已核验 {cur}/{total_entries} 条"
                        )
                        print(msg, flush=True)

                results = verify_entries(
                    entries,
                    title_threshold=args.title_threshold,
                    author_threshold=args.author_threshold,
                    max_workers=max(1, args.workers),
                    on_result=_on_plain_result,
                    lang=lang,
                )
            else:
                with Progress(
                    SpinnerColumn(),
                    TextColumn("[progress.description]{task.description}"),
                    BarColumn(),
                    TaskProgressColumn(),
                    console=console,
                    transient=True,
                ) as progress:
                    task_id = progress.add_task(
                        "Verifying..." if lang == "en" else "核验中...",
                        total=total_entries,
                    )
                    results = verify_entries(
                        entries,
                        title_threshold=args.title_threshold,
                        author_threshold=args.author_threshold,
                        max_workers=max(1, args.workers),
                        on_result=lambda _r: progress.advance(task_id, 1),
                        lang=lang,
                    )

            if not args.no_followup:
                targets = followup_target_indices(results, needs_followup_fn=needs_follow_up)
                if targets:
                    total_fu = len(targets)
                    if plain_progress:
                        def _on_plain_fu(done: int, total: int) -> None:
                            if done % 10 == 0 or done == total:
                                msg = (
                                    f"[Follow-up] Reviewed {done}/{total} unresolved entries"
                                    if lang == "en"
                                    else f"[二轮补查] 已复核 {done}/{total} 条"
                                )
                                print(msg, flush=True)

                        run_parallel_followup(
                            entries,
                            results,
                            max_workers=max(1, args.workers),
                            on_progress=_on_plain_fu,
                            lang=lang,
                            review_fn=review_reference,
                            needs_followup_fn=needs_follow_up,
                            unverified_fn=unverified_follow_up,
                        )
                    else:
                        with Progress(
                            SpinnerColumn(),
                            TextColumn("[progress.description]{task.description}"),
                            BarColumn(),
                            TaskProgressColumn(),
                            console=console,
                            transient=True,
                        ) as progress:
                            fu_task = progress.add_task(
                                "Follow-up..." if lang == "en" else "二轮补查中...",
                                total=total_fu,
                            )
                            run_parallel_followup(
                                entries,
                                results,
                                max_workers=max(1, args.workers),
                                on_progress=lambda _done, _total: progress.advance(fu_task, 1),
                                lang=lang,
                                review_fn=review_reference,
                                needs_followup_fn=needs_follow_up,
                                unverified_fn=unverified_follow_up,
                            )

    claim_checks: dict[str, Any] | None = None
    if getattr(args, "check_claims", False) and results:
        provider: dict[str, Any] | None = None
        if getattr(args, "llm_base_url", "") and getattr(args, "llm_model", ""):
            provider = {
                "base_url": args.llm_base_url,
                "model": args.llm_model,
                "api_key": (
                    getattr(args, "llm_api_key", "")
                    or os.environ.get("CITESIEVE_LLM_API_KEY")
                    or os.environ.get("OPENAI_API_KEY", "")
                ),
            }
        with sources.use_runtime(rt):
            claim_checks = check_claims(
                loaded.get("citation_contexts") or {},
                results,
                provider=provider,
                allow_private_provider=bool(getattr(args, "allow_private_provider", False)),
                lang=lang,
            )

    report = make_report(
        entries,
        results,
        diagnostics,
        complete=True,
        cache_hits=rt.cache_hits,
        filename=loaded["filename"],
        lang=lang,
        follow_up_enabled=not args.no_followup,
        unused_entries=loaded["unused_entries"],
        used_keys=loaded["used_keys"],
        source_kind=source_kind or None,
        claim_checks=claim_checks,
    )

    # Render selected format
    fmt = args.format.lower()
    if fmt == "md":
        rendered = report_markdown(report, lang=lang)
    elif fmt == "html":
        rendered = report_html(report, lang=lang)
    elif fmt == "json":
        rendered = report_json(report)
    elif fmt == "csv":
        plan = core.build_review_plan(report, lang=lang)
        rendered = core.review_plan_csv(plan, lang=lang)
    else:
        console.print(f"[red]Unsupported format:[/red] {fmt}")
        return 2

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        console.print(f"[green]Report written:[/green] {out_path}")

    if getattr(args, "enrich_bib", ""):
        raw_bib = loaded["raw_bib"] or render_entries_bibtex(entries)
        enrich_changes = core.plan_enrichment_changes(
            entries,
            results,
            venue_style=getattr(args, "venue_style", "preserve"),
            lang=lang,
        )
        enrich_patch = build_bib_patch(raw_bib, enrich_changes, filename=loaded["filename"])
        e_out = Path(args.enrich_bib)
        e_out.parent.mkdir(parents=True, exist_ok=True)
        e_out.write_text(enrich_patch["patched_bib"], encoding="utf-8")
        console.print(
            f"[green]Enriched .bib written:[/green] {e_out} ({len(enrich_changes)} changes)"
        )

    if args.patch_out or args.bib_out:
        raw_bib = loaded["raw_bib"] or render_entries_bibtex(entries)
        changes = _collect_safe_changes(report, lang)
        patch_res = build_bib_patch(raw_bib, changes, filename=loaded["filename"])
        if args.patch_out:
            p_out = Path(args.patch_out)
            p_out.parent.mkdir(parents=True, exist_ok=True)
            p_out.write_text(patch_res["unified_diff"], encoding="utf-8")
            console.print(f"[green]Patch written:[/green] {p_out}")
        if args.bib_out:
            b_out = Path(args.bib_out)
            b_out.parent.mkdir(parents=True, exist_ok=True)
            b_out.write_text(patch_res["patched_bib"], encoding="utf-8")
            console.print(f"[green]Revised .bib written:[/green] {b_out}")

    if json_stdout:
        sys.stdout.write(report_json(report))
        sys.stdout.flush()
    else:
        table = Table(
            title="Citation Verification Summary" if lang == "en" else "引用核验汇总",
            show_header=True,
        )
        table.add_column("Risk Level" if lang == "en" else "风险等级", style="bold")
        table.add_column("Count" if lang == "en" else "数量", justify="right")
        table.add_column("Status" if lang == "en" else "核验状态", style="bold")
        table.add_column("Count" if lang == "en" else "数量", justify="right")
        risk_counts = report["summary"]["risk_counts"]
        status_counts = report["summary"]["counts"]
        for lvl, st in zip(RISK_LEVELS, ENTRY_STATUSES, strict=True):
            table.add_row(
                f"{risk_label(lvl, lang)} ({lvl})",
                str(risk_counts.get(lvl, 0)),
                f"{status_label(st, lang)} ({st})",
                str(status_counts.get(st, 0)),
            )
        console.print(table)

    return 1 if _should_fail(report, args.fail_on) else 0


def _cmd_serve(args: argparse.Namespace) -> int:
    console = Console()
    cache_dir = None if args.no_cache else _default_cache_dir()
    state_dir = None if args.no_history else _default_state_dir()
    raw_origins = str(getattr(args, "allowed_origins", "") or "")
    allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    norm_host = str(args.host or "127.0.0.1").strip("[]").casefold()
    if norm_host not in {"127.0.0.1", "localhost", "::1"}:
        console.print(
            "[bold yellow]Warning:[/bold yellow] Binding CiteSieve Workbench to non-loopback host "
            f"[yellow]{rich_escape(str(args.host))}[/yellow]. Ensure network access is trusted or behind authenticated reverse proxy."
        )
    server = create_server(
        host=args.host,
        port=args.port,
        cache_dir=cache_dir,
        state_dir=state_dir,
        allow_private_provider=bool(args.allow_private_provider),
        allowed_origins=allowed_origins or None,
    )
    console.print(
        f"[bold green]CiteSieve Workbench[/bold green] v{__version__} listening on "
        f"[cyan]http://{args.host}:{server.server_port}[/cyan]"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _cmd_mcp(_args: argparse.Namespace) -> int:
    try:
        run_mcp_server()
    except RuntimeError as exc:
        Console(stderr=True).print(f"[red]Error:[/red] {rich_escape(str(exc))}")
        return 2
    return 0


def _format_doctor_row(info: dict[str, Any]) -> tuple[str, str]:
    ok = bool(
        info.get(
            "ok",
            info.get("reachable", info.get("status") in {"ok", "ready"}),
        )
    )
    st_text = "[green]OK[/green]" if ok else "[yellow]WARN[/yellow]"
    parts: list[str] = []
    if info.get("status"):
        parts.append(str(info["status"]))
    if info.get("latency_ms") is not None:
        parts.append(f"{info['latency_ms']}ms")
    if info.get("record_count"):
        parts.append(f"{info['record_count']} records")
    for extra_key in ("detail", "reason", "error", "pause_reason"):
        val = str(info.get(extra_key) or "").strip()
        if val and val not in parts:
            parts.append(val)
    return st_text, " · ".join(parts)


def _batch_should_fail(batch_report: dict[str, Any], fail_on: str) -> bool:
    if fail_on == "none":
        return False
    totals = batch_report.get("totals") or {}
    retracted = int(totals.get("retracted", 0))
    high = int(totals.get("high", 0))
    medium = int(totals.get("medium", 0))
    if fail_on == "high":
        return bool(high > 0 or retracted > 0)
    if fail_on == "medium":
        return bool(high > 0 or medium > 0 or retracted > 0)
    return bool(
        high > 0
        or medium > 0
        or retracted > 0
        or int(totals.get("unknown", 0)) > 0
        or int(totals.get("low", 0)) > 0
        or int(totals.get("failed_papers", 0)) > 0
    )


def _cmd_batch(args: argparse.Namespace) -> int:
    lang = normalize_lang(args.lang)
    console = Console()
    grobid_url = str(args.grobid_url or os.environ.get("CITESIEVE_GROBID_URL") or "").strip()
    batch_report = run_batch_audit(
        list(args.paths),
        workers=max(1, args.workers),
        follow_up=not args.no_followup,
        use_cache=not args.no_cache,
        email=str(getattr(args, "email", "") or ""),
        grobid_url=grobid_url,
        lang=lang,
    )
    fmt = args.format.lower()
    if fmt == "html":
        rendered = batch_summary_html(batch_report, lang=lang)
    elif fmt == "md":
        rendered = batch_summary_markdown(batch_report, lang=lang)
    elif fmt == "csv":
        rendered = batch_summary_csv(batch_report)
    elif fmt == "json":
        rendered = json.dumps(batch_report, ensure_ascii=False, indent=2) + "\n"
    else:
        Console(stderr=True).print(f"[red]Unsupported batch format:[/red] {fmt}")
        return 2

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        console.print(f"[green]Batch leaderboard written:[/green] {out_path}")

    table = Table(
        title="CiteSieve Batch Leaderboard" if lang == "en" else "CiteSieve 批量核查排行榜",
        show_header=True,
    )
    table.add_column("#", justify="right")
    table.add_column("Paper" if lang == "en" else "论文 / 输入", style="bold")
    table.add_column("Refs" if lang == "en" else "引用", justify="right")
    table.add_column("Retracted" if lang == "en" else "撤稿", justify="right")
    table.add_column(risk_label("high", lang), justify="right")
    table.add_column(risk_label("medium", lang), justify="right")
    table.add_column("Dup" if lang == "en" else "重复", justify="right")
    for rank, p in enumerate(batch_report["papers"], 1):
        table.add_row(
            str(rank),
            rich_escape(str(p.get("label") or p.get("input") or "")),
            str(p.get("total", 0)),
            str(p.get("retracted_count", 0)),
            str(p.get("high_count", 0)),
            str(p.get("medium_count", 0)),
            str(p.get("duplicate_groups", 0)),
        )
    console.print(table)
    totals = batch_report.get("totals") or {}
    if totals.get("papers", 0) > 0 and totals.get("failed_papers", 0) == totals.get("papers", 0):
        return 2
    return 1 if _batch_should_fail(batch_report, getattr(args, "fail_on", "none")) else 0


def _cmd_enrich(args: argparse.Namespace) -> int:
    lang = normalize_lang(args.lang)
    console = Console()
    err_console = Console(stderr=True)
    bib_path = Path(args.bib_path)
    out_path = Path(args.output)
    if not bib_path.is_file():
        err_console.print(f"[red]Error:[/red] Input file does not exist: {rich_escape(str(bib_path))}")
        return 2
    try:
        _ensure_not_overwriting(out_path, [bib_path])
        if args.patch_out:
            _ensure_not_overwriting(Path(args.patch_out), [bib_path])
    except ValueError as exc:
        err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
        return 2

    cache_dir = None if args.no_cache else _default_cache_dir()
    rt = sources.Runtime(email=args.email or "", cache_dir=cache_dir)
    loaded = _load_cli_input(bib_path)
    entries = loaded["entries"]
    raw_bib = loaded["raw_bib"] or render_entries_bibtex(entries)

    with sources.use_runtime(rt):
        results = verify_entries(entries, max_workers=max(1, args.workers), lang=lang)
        if not getattr(args, "no_followup", False):
            run_parallel_followup(
                entries,
                results,
                max_workers=max(1, args.workers),
                lang=lang,
                review_fn=review_reference,
                needs_followup_fn=needs_follow_up,
                unverified_fn=unverified_follow_up,
            )
        core.annotate_results(results, lang=lang)
        changes = core.plan_enrichment_changes(
            entries,
            results,
            venue_style=args.venue_style,
            lang=lang,
        )

    patch_res = build_bib_patch(raw_bib, changes, filename=bib_path.name)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(patch_res["patched_bib"], encoding="utf-8")
    console.print(
        f"[green]Enriched .bib written:[/green] {out_path} ({len(changes)} changes, venue_style={args.venue_style})"
    )
    if args.patch_out:
        p_out = Path(args.patch_out)
        p_out.parent.mkdir(parents=True, exist_ok=True)
        p_out.write_text(patch_res["unified_diff"], encoding="utf-8")
        console.print(f"[green]Patch written:[/green] {p_out}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    rt = sources.Runtime(cache_dir=_default_cache_dir())
    grobid_url = str(getattr(args, "grobid_url", "") or os.environ.get("CITESIEVE_GROBID_URL") or "").strip()
    health = sources.check_sources_health(
        timeout=float(args.timeout), runtime=rt, grobid_url=grobid_url
    )
    if args.json:
        sys.stdout.write(json.dumps(health, ensure_ascii=False, indent=2) + "\n")
        return 0
    console = Console()
    table = Table(title=f"CiteSieve Doctor v{__version__}", show_header=True)
    table.add_column("Source", style="bold")
    table.add_column("Status")
    table.add_column("Details")
    items = health.get("sources") if isinstance(health, dict) else None
    if isinstance(items, dict):
        for name, info in items.items():
            if isinstance(info, dict):
                st_text, detail = _format_doctor_row(info)
                table.add_row(name, st_text, rich_escape(detail))
            else:
                table.add_row(name, rich_escape(str(info)), "")
    elif isinstance(items, list):
        for info in items:
            if isinstance(info, dict):
                name = str(info.get("source") or info.get("name") or "source")
                st_text, detail = _format_doctor_row(info)
                table.add_row(name, st_text, rich_escape(detail))
    else:
        table.add_row("overall", "[green]OK[/green]", rich_escape(json.dumps(health, ensure_ascii=False)))
    console.print(table)
    return 0


def _cmd_index_status(args: argparse.Namespace) -> int:
    rt = sources.Runtime(cache_dir=_default_cache_dir())
    index_path = Path(args.index_path) if getattr(args, "index_path", "") else None
    with sources.use_runtime(rt):
        inspect_acl = getattr(sources, "inspect_acl_index", inspect_acl_index)
        acl_raw = inspect_acl(index_path=index_path)
        acl_info = {
            "ready": bool(acl_raw.get("ready", acl_raw.get("exists", False))),
            "path": str(acl_raw.get("path") or ""),
            "records": int(acl_raw.get("count", acl_raw.get("records", 0)) or 0),
            "updated_at": acl_raw.get("built_at", acl_raw.get("updated_at")),
        }

        inspect_rw = getattr(sources, "inspect_retraction_watch_index", None)
        if callable(inspect_rw):
            rw_raw = inspect_rw(runtime=rt)
            rw_info = {
                "ready": bool(rw_raw.get("exists", rw_raw.get("ready", False))),
                "path": str(rw_raw.get("path") or ""),
                "records": int(rw_raw.get("records", rw_raw.get("count", 0)) or 0),
                "updated_at": rw_raw.get("updated_at"),
                "size_bytes": int(rw_raw.get("size_bytes", 0) or 0),
            }
        else:
            rw_info = {
                "ready": False,
                "path": str(_default_cache_dir() / "retraction_watch.sqlite3"),
                "records": 0,
                "updated_at": None,
                "size_bytes": 0,
            }

    payload = {
        "acl_anthology": acl_info,
        "retraction_watch": rw_info,
    }
    if getattr(args, "json", False):
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    console = Console()
    table = Table(title="CiteSieve Local Indices", show_header=True)
    table.add_column("Index", style="bold")
    table.add_column("Status")
    table.add_column("Records", justify="right")
    table.add_column("Path")
    for label, info in (("ACL Anthology", acl_info), ("Retraction Watch", rw_info)):
        status_cell = "[green]READY[/green]" if info["ready"] else "[yellow]NOT BUILT[/yellow]"
        table.add_row(
            label,
            status_cell,
            str(info["records"]),
            rich_escape(str(info["path"])),
        )
    console.print(table)
    return 0


def _cmd_index_update(args: argparse.Namespace) -> int:
    console = Console()
    err_console = Console(stderr=True)
    index_path = Path(args.index_path) if args.index_path else None
    update_all = bool(getattr(args, "all", False))
    want_rw = bool(getattr(args, "retraction_watch", False))
    update_acl = update_all or not want_rw
    update_rw = update_all or want_rw
    csv_url = str(getattr(args, "retraction_watch_url", "") or "").strip() or None

    rt = sources.Runtime(cache_dir=_default_cache_dir())
    with sources.use_runtime(rt):
        if update_acl:
            try:
                result = sources.update_acl_index(index_path=index_path)
            except Exception as exc:
                err_console.print(f"[red]Index update failed:[/red] {rich_escape(str(exc))}")
                return 2
            console.print(
                f"[green]ACL Anthology index updated:[/green] "
                f"{rich_escape(json.dumps(result, ensure_ascii=False))}"
            )
        if update_rw:
            update_rw_fn = getattr(sources, "update_retraction_watch_index", None)
            if not callable(update_rw_fn):
                err_console.print(
                    "[red]Index update failed:[/red] Retraction Watch index support is unavailable."
                )
                return 2
            try:
                rw_result = (
                    update_rw_fn(runtime=rt, csv_url=csv_url)
                    if csv_url is not None
                    else update_rw_fn(runtime=rt)
                )
            except Exception as exc:
                err_console.print(
                    f"[red]Retraction Watch index update failed:[/red] {rich_escape(str(exc))}"
                )
                return 2
            console.print(
                f"[green]Retraction Watch index updated:[/green] "
                f"{rich_escape(json.dumps(rw_result, ensure_ascii=False))}"
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="citesieve",
        description="CiteSieve — Evidence-linked citation verification and review prioritization.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"citesieve {__version__}")
    sub = parser.add_subparsers(dest="command")

    # check
    p_check = sub.add_parser(
        "check",
        help="Audit citations in an arXiv/OpenReview ID, PDF URL, .zip, .tex, dir, .bib, .bbl, .pdf, or .txt",
    )
    p_check.add_argument(
        "path",
        nargs="+",
        help="One or more paths or remote specs (arxiv:<id>, openreview:<id>, https://.../paper.pdf, paper.zip, refs.bib, paper.bbl, paper.pdf)",
    )
    p_check.add_argument("--main", default="", help="Main .tex file for multi-file projects")
    p_check.add_argument("--lang", default="zh", choices=["zh", "en"], help="Report language (zh|en)")
    p_check.add_argument(
        "--format",
        default="md",
        choices=["md", "html", "json", "csv"],
        help="Output report format",
    )
    p_check.add_argument("-o", "--output", default="", help="Write formatted report to file")
    p_check.add_argument("--patch-out", default="", help="Write unified .patch diff of safe fixes")
    p_check.add_argument("--bib-out", default="", help="Write surgically patched .bib file")
    p_check.add_argument("--enrich-bib", default="", help="Write auto-enriched .bib file for verified entries")
    p_check.add_argument(
        "--venue-style",
        default="preserve",
        choices=["preserve", "short", "full"],
        help="Venue normalization style for --enrich-bib (preserve|short|full)",
    )
    p_check.add_argument("--grobid-url", default="", help="Optional GROBID server URL for PDF reference parsing")
    p_check.add_argument(
        "--check-claims",
        action="store_true",
        help="Run optional Phase 2 claim-consistency checks against fetched abstracts",
    )
    p_check.add_argument("--llm-base-url", default="", help="Optional OpenAI-compatible base URL for claim checks")
    p_check.add_argument("--llm-model", default="", help="Optional LLM model name for claim checks")
    p_check.add_argument(
        "--llm-api-key",
        default="",
        help="Optional LLM API key (defaults to CITESIEVE_LLM_API_KEY or OPENAI_API_KEY)",
    )
    p_check.add_argument(
        "--allow-private-provider",
        action="store_true",
        help="Permit non-loopback private network LLM provider URLs",
    )
    p_check.add_argument(
        "--changed-only",
        action="store_true",
        help="Verify only BibTeX entries modified in git diff (or PR base / untracked files)",
    )
    p_check.add_argument(
        "--diff-base",
        default="",
        help="Optional git base ref for --changed-only (e.g. origin/main; auto-detects GITHUB_BASE_REF in CI)",
    )
    p_check.add_argument("--no-cache", action="store_true", help="Disable metadata disk cache")
    p_check.add_argument("--no-followup", action="store_true", help="Skip second-pass follow-up")
    p_check.add_argument("--json", action="store_true", help="Emit canonical report JSON to stdout")
    p_check.add_argument("--workers", type=int, default=4, help="Concurrent verification workers")
    p_check.add_argument("--email", default="", help="Polite contact email for Crossref API")
    p_check.add_argument("--title-threshold", type=int, default=82, help="Title similarity threshold")
    p_check.add_argument("--author-threshold", type=int, default=72, help="Author similarity threshold")
    p_check.add_argument(
        "--fail-on",
        default="any",
        choices=["high", "medium", "any", "none"],
        help="Exit with code 1 on matching risk/review findings",
    )
    p_check.set_defaults(func=_cmd_check)

    # serve
    p_serve = sub.add_parser("serve", help="Start local CiteSieve Web Workbench server")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default 8765)")
    p_serve.add_argument("--no-cache", action="store_true", help="Disable metadata disk cache")
    p_serve.add_argument("--no-history", action="store_true", help="Disable job snapshot persistence")
    p_serve.add_argument(
        "--allow-private-provider",
        action="store_true",
        help="Permit non-loopback private network LLM provider URLs",
    )
    p_serve.add_argument(
        "--allowed-origins",
        default="",
        help="Comma-separated allowed Origin URLs when exposing Workbench beyond loopback (e.g. https://citesieve.example)",
    )
    p_serve.set_defaults(func=_cmd_serve)

    # mcp
    p_mcp = sub.add_parser("mcp", help="Start stdio MCP server for coding agents")
    p_mcp.set_defaults(func=_cmd_mcp)

    # batch
    p_batch = sub.add_parser(
        "batch",
        help="Audit multiple papers/bibliographies and produce a risk-ranked leaderboard",
    )
    p_batch.add_argument("paths", nargs="+", help="One or more paths, arXiv IDs, OpenReview IDs, or PDF URLs")
    p_batch.add_argument("-o", "--output", default="", help="Write leaderboard to file")
    p_batch.add_argument(
        "--format",
        default="html",
        choices=["html", "md", "csv", "json"],
        help="Leaderboard output format (html|md|csv|json)",
    )
    p_batch.add_argument("--lang", default="zh", choices=["zh", "en"], help="Report language (zh|en)")
    p_batch.add_argument("--workers", type=int, default=4, help="Concurrent workers per paper")
    p_batch.add_argument("--no-cache", action="store_true", help="Disable metadata disk cache")
    p_batch.add_argument("--no-followup", action="store_true", help="Skip second-pass follow-up")
    p_batch.add_argument("--email", default="", help="Polite contact email for Crossref API")
    p_batch.add_argument("--grobid-url", default="", help="Optional GROBID server URL for PDF parsing")
    p_batch.add_argument(
        "--fail-on",
        default="none",
        choices=["high", "medium", "any", "none"],
        help="Exit with code 1 when batch totals match threshold (default: none)",
    )
    p_batch.set_defaults(func=_cmd_batch)

    # enrich
    p_enrich = sub.add_parser(
        "enrich",
        help="Verify and surgically auto-enrich missing BibTeX fields (DOI, pages, volume, venue)",
    )
    p_enrich.add_argument("bib_path", help="Input .bib file")
    p_enrich.add_argument("-o", "--output", required=True, help="Output enriched .bib file")
    p_enrich.add_argument("--patch-out", default="", help="Optional unified .patch output path")
    p_enrich.add_argument(
        "--venue-style",
        default="preserve",
        choices=["preserve", "short", "full"],
        help="Venue display style (preserve|short|full)",
    )
    p_enrich.add_argument("--lang", default="zh", choices=["zh", "en"], help="Language (zh|en)")
    p_enrich.add_argument("--workers", type=int, default=4, help="Concurrent verification workers")
    p_enrich.add_argument("--no-cache", action="store_true", help="Disable metadata disk cache")
    p_enrich.add_argument("--no-followup", action="store_true", help="Skip second-pass follow-up")
    p_enrich.add_argument("--email", default="", help="Polite contact email for Crossref API")
    p_enrich.set_defaults(func=_cmd_enrich)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check external source health, credentials, and cache")
    p_doc.add_argument("--timeout", type=float, default=5.0, help="Probe timeout in seconds")
    p_doc.add_argument("--grobid-url", default="", help="Optional GROBID server URL to probe")
    p_doc.add_argument("--json", action="store_true", help="Output health check as JSON")
    p_doc.set_defaults(func=_cmd_doctor)

    # index status / update
    p_idx = sub.add_parser("index", help="Manage local bibliographic search indices")
    idx_sub = p_idx.add_subparsers(dest="index_command")
    p_idx_status = idx_sub.add_parser(
        "status", help="Show readiness and record counts for local ACL Anthology and Retraction Watch indices"
    )
    p_idx_status.add_argument("--index-path", default="", help="Custom ACL Anthology SQLite index path")
    p_idx_status.add_argument("--json", action="store_true", help="Output index status as JSON")
    p_idx_status.set_defaults(func=_cmd_index_status)

    p_idx_upd = idx_sub.add_parser("update", help="Download and build local bibliographic SQLite indices")
    p_idx_upd.add_argument("--index-path", default="", help="Custom ACL Anthology SQLite index path")
    p_idx_upd.add_argument(
        "--retraction-watch",
        action="store_true",
        help="Download and build the local Retraction Watch SQLite index",
    )
    p_idx_upd.add_argument(
        "--all",
        action="store_true",
        help="Update all local indices (ACL Anthology and Retraction Watch)",
    )
    p_idx_upd.add_argument(
        "--retraction-watch-url",
        default="",
        help="Optional custom Retraction Watch CSV URL",
    )
    p_idx_upd.set_defaults(func=_cmd_index_update)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
