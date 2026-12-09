"""Unified Rich CLI for CiteGuard: check, serve, mcp, doctor, and index update."""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape as rich_escape
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from citeguard import __version__, core, sources
from citeguard.i18n import normalize_lang, risk_label, status_label
from citeguard.models import ENTRY_STATUSES, RISK_LEVELS
from citeguard.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec
from citeguard.project.bib_patch import build_bib_patch
from citeguard.project.intake import preview_input
from citeguard.project.latex import collect_latex_project
from citeguard.workflow.followup import needs_follow_up, review_reference, unverified_follow_up
from citeguard.workflow.jobs import make_report, render_entries_bibtex
from citeguard.workflow.mcp_server import run_mcp_server
from citeguard.workflow.pipeline import verify_entries
from citeguard.workflow.report import report_html, report_json, report_markdown
from citeguard.workflow.server import create_server

_BIB_ENTRY_HEADER_RE = re.compile(r"^\s*@[A-Za-z][A-Za-z0-9_-]*\s*[{(]\s*([^,\s}]+)\s*,")
_DIFF_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _default_cache_dir() -> Path:
    return Path.home() / ".cache" / "citeguard" / "metadata"


def _default_state_dir() -> Path:
    return Path.home() / ".cache" / "citeguard" / "jobs"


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


def _git_changed_bib_keys(bib_paths: list[Path]) -> set[str]:
    """Identify BibTeX keys whose lines were added or modified in git working tree / index."""
    changed_keys: set[str] = set()
    for bib_path in bib_paths:
        resolved = bib_path.resolve()
        if not resolved.is_file():
            continue
        lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
        # Map 1-based line number to enclosing BibTeX entry key
        line_to_key: dict[int, str] = {}
        current_key = ""
        for idx, line in enumerate(lines, 1):
            m = _BIB_ENTRY_HEADER_RE.match(line)
            if m:
                current_key = m.group(1).strip()
            if current_key:
                line_to_key[idx] = current_key

        diff_lines: set[int] = set()
        for cmd in (
            ["git", "diff", "--unified=0", "--", str(resolved)],
            ["git", "diff", "--cached", "--unified=0", "--", str(resolved)],
        ):
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(resolved.parent),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            if proc.returncode != 0:
                continue
            for dline in proc.stdout.splitlines():
                hm = _DIFF_HUNK_RE.match(dline)
                if hm:
                    start = int(hm.group(1))
                    count = int(hm.group(2)) if hm.group(2) is not None else 1
                    for ln in range(start, start + max(1, count)):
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
) -> dict[str, Any]:
    """Load any supported input (arxiv:<id>, URL, .zip, .tex, dir, .bib, .bbl, .pdf, .txt)."""
    raw_arg = str(input_arg).strip()
    input_path = Path(raw_arg)

    if not input_path.exists() and parse_arxiv_spec(raw_arg) is not None:
        fetched = fetch_arxiv_paper(raw_arg)
        return {
            "filename": fetched["filename"],
            "source_kind": fetched.get("source_kind", "arxiv_pdf"),
            "entries": fetched["entries"],
            "diagnostics": fetched["diagnostics"],
            "raw_bib": fetched.get("raw_bib") or "",
            "bib_paths": [],
            "protected_inputs": [],
            "unused_entries": 0,
            "used_keys": None,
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
        }

    suffix = input_path.suffix.lower()
    if suffix in {".zip", ".pdf"}:
        b64 = base64.b64encode(input_path.read_bytes()).decode("ascii")
        prev = preview_input(
            {"filename": input_path.name, "content_base64": b64, "main_tex": main}
        )
    else:
        text = input_path.read_text(encoding="utf-8", errors="replace")
        prev = preview_input({"filename": input_path.name, "content": text})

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

    try:
        with sources.use_runtime(rt):
            loaded = _load_cli_input(args.path, main=args.main or "")
    except (OSError, ValueError, sources.ApiRequestError, sources.SourceNotFound) as exc:
        err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
        return 2

    protected = loaded["protected_inputs"]
    if args.output:
        try:
            _ensure_not_overwriting(Path(args.output), protected)
        except ValueError as exc:
            err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
            return 2
    if args.patch_out:
        try:
            _ensure_not_overwriting(Path(args.patch_out), protected)
        except ValueError as exc:
            err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
            return 2
    if args.bib_out:
        try:
            _ensure_not_overwriting(Path(args.bib_out), protected)
        except ValueError as exc:
            err_console.print(f"[red]Error:[/red] {rich_escape(str(exc))}")
            return 2

    entries: list[dict[str, Any]] = loaded["entries"]
    diagnostics: list[dict[str, Any]] = loaded["diagnostics"]

    if args.changed_only:
        changed_keys = _git_changed_bib_keys(loaded["bib_paths"])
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
        f"[bold]CiteGuard[/bold] v{__version__} · [cyan]{rich_escape(loaded['filename'])}[/cyan]"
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
                by_key = {e["ID"]: e for e in entries}
                targets = [i for i, r in enumerate(results) if needs_follow_up(r)]
                if targets:
                    total_fu = len(targets)
                    fu_workers = max(1, min(args.workers, total_fu))

                    def _run_fu_item(idx: int) -> tuple[int, dict[str, Any]]:
                        res = results[idx]
                        try:
                            updated = review_reference(by_key[res["key"]], res, lang=lang)
                        except Exception as exc:
                            updated = unverified_follow_up(res, exc, lang=lang)
                        return idx, updated

                    def _execute_followup(on_done: Any) -> None:
                        if fu_workers == 1:
                            for idx in targets:
                                slot, updated = _run_fu_item(idx)
                                results[slot] = updated
                                on_done()
                            return
                        with ThreadPoolExecutor(max_workers=fu_workers) as pool:
                            futures = [
                                sources.submit_in_context(pool, _run_fu_item, idx)
                                for idx in targets
                            ]
                            for fut in as_completed(futures):
                                slot, updated = fut.result()
                                results[slot] = updated
                                on_done()

                    if plain_progress:
                        fu_done = 0

                        def _on_plain_fu() -> None:
                            nonlocal fu_done
                            fu_done += 1
                            if fu_done % 10 == 0 or fu_done == total_fu:
                                msg = (
                                    f"[Follow-up] Reviewed {fu_done}/{total_fu} unresolved entries"
                                    if lang == "en"
                                    else f"[二轮补查] 已复核 {fu_done}/{total_fu} 条"
                                )
                                print(msg, flush=True)

                        _execute_followup(_on_plain_fu)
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
                            _execute_followup(lambda: progress.advance(fu_task, 1))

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
    server = create_server(
        host=args.host,
        port=args.port,
        cache_dir=cache_dir,
        state_dir=state_dir,
        allow_private_provider=bool(args.allow_private_provider),
    )
    console.print(
        f"[bold green]CiteGuard Workbench[/bold green] v{__version__} listening on "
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


def _cmd_doctor(args: argparse.Namespace) -> int:
    rt = sources.Runtime(cache_dir=_default_cache_dir())
    health = sources.check_sources_health(timeout=float(args.timeout), runtime=rt)
    if args.json:
        sys.stdout.write(json.dumps(health, ensure_ascii=False, indent=2) + "\n")
        return 0
    console = Console()
    table = Table(title=f"CiteGuard Doctor v{__version__}", show_header=True)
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


def _cmd_index_update(args: argparse.Namespace) -> int:
    console = Console()
    index_path = Path(args.index_path) if args.index_path else None
    try:
        result = sources.update_acl_index(index_path=index_path)
    except Exception as exc:
        Console(stderr=True).print(f"[red]Index update failed:[/red] {rich_escape(str(exc))}")
        return 2
    console.print(f"[green]ACL Anthology index updated:[/green] {rich_escape(json.dumps(result, ensure_ascii=False))}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="citeguard",
        description="CiteGuard — Evidence-linked citation verification and hallucination triage.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"citeguard {__version__}")
    sub = parser.add_subparsers(dest="command")

    # check
    p_check = sub.add_parser(
        "check",
        help="Audit citations in an arXiv ID/URL, .zip, .tex, dir, .bib, .bbl, .pdf, or .txt",
    )
    p_check.add_argument(
        "path",
        help="Path or arXiv ID/URL (e.g. arxiv:2612.13684, paper.zip, refs.bib, paper.bbl, paper.pdf)",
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
    p_check.add_argument(
        "--changed-only",
        action="store_true",
        help="Verify only BibTeX entries modified in git diff",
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
    p_serve = sub.add_parser("serve", help="Start local CiteGuard Web Workbench server")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default 8765)")
    p_serve.add_argument("--no-cache", action="store_true", help="Disable metadata disk cache")
    p_serve.add_argument("--no-history", action="store_true", help="Disable job snapshot persistence")
    p_serve.add_argument(
        "--allow-private-provider",
        action="store_true",
        help="Permit non-loopback private network LLM provider URLs",
    )
    p_serve.set_defaults(func=_cmd_serve)

    # mcp
    p_mcp = sub.add_parser("mcp", help="Start stdio MCP server for coding agents")
    p_mcp.set_defaults(func=_cmd_mcp)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check external source health, credentials, and cache")
    p_doc.add_argument("--timeout", type=float, default=5.0, help="Probe timeout in seconds")
    p_doc.add_argument("--json", action="store_true", help="Output health check as JSON")
    p_doc.set_defaults(func=_cmd_doctor)

    # index update
    p_idx = sub.add_parser("index", help="Manage local bibliographic search indices")
    idx_sub = p_idx.add_subparsers(dest="index_command")
    p_idx_upd = idx_sub.add_parser("update", help="Download and build local ACL Anthology SQLite FTS5 index")
    p_idx_upd.add_argument("--index-path", default="", help="Custom SQLite index path")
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
