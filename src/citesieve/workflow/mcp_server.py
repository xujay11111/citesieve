"""Lightweight optional MCP stdio server exposing 4 CiteSieve tools."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from citesieve import sources
from citesieve.i18n import normalize_lang
from citesieve.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec
from citesieve.project.bib_patch import build_bib_patch
from citesieve.project.intake import preview_input
from citesieve.project.latex import collect_latex_project
from citesieve.project.remote_sources import (
    fetch_openreview_paper,
    fetch_pdf_url_paper,
    is_pdf_url,
    parse_openreview_spec,
)
from citesieve.workflow.followup import needs_follow_up, review_reference, unverified_follow_up
from citesieve.workflow.jobs import make_report
from citesieve.workflow.pipeline import verify_entries, verify_reference


def _run_parallel_followup(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    lang: str,
    max_workers: int = 4,
) -> list[dict[str, Any]]:
    by_key = {str(e.get("ID") or ""): e for e in entries}
    targets = [i for i, r in enumerate(results) if needs_follow_up(r)]
    if not targets:
        return results

    def _run_one(slot: int) -> tuple[int, dict[str, Any]]:
        res = results[slot]
        entry = by_key.get(str(res.get("key") or ""), res.get("original_fields") or {})
        try:
            return slot, review_reference(entry, res, lang=lang)
        except Exception as exc:
            return slot, unverified_follow_up(res, exc, lang=lang)

    workers = max(1, min(max_workers, len(targets)))
    if workers == 1:
        for slot in targets:
            idx, updated = _run_one(slot)
            results[idx] = updated
        return results

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [sources.submit_in_context(pool, _run_one, slot) for slot in targets]
        for fut in as_completed(futs):
            idx, updated = fut.result()
            results[idx] = updated
    return results


def _default_cache_dir(use_cache: bool) -> Path | None:
    if not use_cache:
        return None
    return Path.home() / ".cache" / "citesieve" / "metadata"


def tool_audit_latex_project(
    path: str,
    *,
    main: str = "",
    lang: str = "en",
    follow_up: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Audit a LaTeX project dir, .tex/.zip/.bib/.bbl/.pdf, arxiv:<id>, openreview:<id>, or PDF URL."""
    raw_spec = str(path or "").strip()
    target = Path(raw_spec)
    lang_norm = normalize_lang(lang)
    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))
    source_kind: str | None = None

    with sources.use_runtime(rt):
        if not target.exists() and parse_arxiv_spec(raw_spec) is not None:
            fetched = fetch_arxiv_paper(raw_spec)
            entries = fetched["entries"]
            diagnostics = fetched["diagnostics"]
            raw_bib = fetched.get("raw_bib") or ""
            selected_name = fetched["filename"]
            source_kind = fetched.get("source_kind")
            unused_count = 0
            used_keys = None
        elif not target.exists() and parse_openreview_spec(raw_spec) is not None:
            fetched = fetch_openreview_paper(raw_spec)
            entries = fetched["entries"]
            diagnostics = fetched["diagnostics"]
            raw_bib = fetched.get("raw_bib") or ""
            selected_name = fetched["filename"]
            source_kind = fetched.get("source_kind")
            unused_count = 0
            used_keys = None
        elif not target.exists() and is_pdf_url(raw_spec):
            fetched = fetch_pdf_url_paper(raw_spec)
            entries = fetched["entries"]
            diagnostics = fetched["diagnostics"]
            raw_bib = fetched.get("raw_bib") or ""
            selected_name = fetched["filename"]
            source_kind = fetched.get("source_kind")
            unused_count = 0
            used_keys = None
        elif target.suffix.lower() in {".zip", ".pdf"}:
            b64 = base64.b64encode(target.read_bytes()).decode("ascii")
            preview = preview_input(
                {"filename": target.name, "content_base64": b64, "main_tex": main}
            )
            entries = preview["entries"]
            diagnostics = preview["diagnostics"]
            raw_bib = preview.get("raw_bib") or ""
            selected_name = preview.get("selected_main") or target.name
            source_kind = preview.get("source_kind") or preview.get("format")
            unused_count = 0
            used_keys = None
        else:
            project = collect_latex_project(target, main=main)
            entries = project["entries"]
            diagnostics = project["diagnostics"]
            raw_bib = project["raw_bib"]
            selected_name = project["main_tex"] or str(target)
            source_kind = project.get("source_format")
            unused_count = len(project["uncited_keys"])
            used_keys = len(project["cited_keys"]) if project["main_tex"] else None

        results = verify_entries(entries, lang=lang_norm)
        if follow_up:
            results = _run_parallel_followup(entries, results, lang=lang_norm)

    report = make_report(
        entries,
        results,
        diagnostics,
        complete=True,
        cache_hits=rt.cache_hits,
        filename=selected_name,
        lang=lang_norm,
        follow_up_enabled=follow_up,
        unused_entries=unused_count,
        used_keys=used_keys,
        source_kind=source_kind,
    )
    return {
        "report": report,
        "has_raw_bib": bool(raw_bib),
    }


def tool_verify_bib(
    bib_content: str = "",
    *,
    path: str = "",
    lang: str = "en",
    follow_up: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Verify BibTeX content passed directly or from a local .bib file path."""
    lang_norm = normalize_lang(lang)
    if path and not bib_content:
        p = Path(path)
        bib_content = p.read_text(encoding="utf-8", errors="replace")
        filename = p.name
    else:
        filename = "references.bib"

    preview = preview_input({"filename": filename, "content": bib_content, "format": "bib"})
    entries = preview["entries"]
    diagnostics = preview["diagnostics"]

    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))
    with sources.use_runtime(rt):
        results = verify_entries(entries, lang=lang_norm)
        if follow_up:
            results = _run_parallel_followup(entries, results, lang=lang_norm)

    return make_report(
        entries,
        results,
        diagnostics,
        complete=True,
        cache_hits=rt.cache_hits,
        filename=filename,
        lang=lang_norm,
        follow_up_enabled=follow_up,
    )


def tool_check_citation(
    title: str = "",
    *,
    author: str = "",
    year: str = "",
    doi: str = "",
    eprint: str = "",
    url: str = "",
    venue: str = "",
    entry_type: str = "article",
    lang: str = "en",
    follow_up: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Verify a single citation by title/author/year/DOI/arXiv/URL."""
    lang_norm = normalize_lang(lang)
    entry: dict[str, Any] = {
        "ID": "citation-1",
        "ENTRYTYPE": entry_type or "article",
    }
    if title:
        entry["title"] = title
    if author:
        entry["author"] = author
    if year:
        entry["year"] = str(year)
    if doi:
        entry["doi"] = doi
    if eprint:
        entry["eprint"] = eprint
        entry["archiveprefix"] = "arXiv"
    if url:
        entry["url"] = url
    if venue:
        if entry["ENTRYTYPE"] == "inproceedings":
            entry["booktitle"] = venue
        else:
            entry["journal"] = venue
    entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}

    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))
    with sources.use_runtime(rt):
        result = verify_reference(entry, lang=lang_norm)
        if follow_up and needs_follow_up(result):
            try:
                result = review_reference(entry, result, lang=lang_norm)
            except Exception as exc:
                result = unverified_follow_up(result, exc, lang=lang_norm)
    return result


def tool_export_bib_patch(
    raw_bib: str,
    changes: list[dict[str, Any]],
    *,
    filename: str = "references.bib",
) -> dict[str, Any]:
    """Generate a format-preserving .bib patch and unified diff from field changes."""
    return build_bib_patch(raw_bib, changes, filename=filename)


def create_mcp_server() -> Any:
    """Create a FastMCP stdio server registering CiteSieve's 4 tools."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "Optional MCP dependency is not installed. Install it with: "
            "pip install 'citesieve[mcp]' (or run via uvx --with mcp citesieve mcp)"
        ) from exc

    server = FastMCP("citesieve")

    @server.tool()
    def audit_latex_project(
        path: str,
        main: str = "",
        lang: str = "en",
        follow_up: bool = True,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Audit references in a LaTeX project dir, .tex/.zip/.bib/.bbl/.pdf, arxiv:<id>, openreview:<id>, or PDF URL."""
        return tool_audit_latex_project(
            path, main=main, lang=lang, follow_up=follow_up, use_cache=use_cache
        )

    @server.tool()
    def verify_bib(
        bib_content: str = "",
        path: str = "",
        lang: str = "en",
        follow_up: bool = True,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Verify BibTeX entries from raw content or a local .bib file."""
        return tool_verify_bib(
            bib_content, path=path, lang=lang, follow_up=follow_up, use_cache=use_cache
        )

    @server.tool()
    def check_citation(
        title: str = "",
        author: str = "",
        year: str = "",
        doi: str = "",
        eprint: str = "",
        url: str = "",
        venue: str = "",
        entry_type: str = "article",
        lang: str = "en",
        follow_up: bool = True,
    ) -> dict[str, Any]:
        """Check a single academic citation against Crossref, OpenAlex, arXiv, OpenReview, DBLP, etc."""
        return tool_check_citation(
            title,
            author=author,
            year=year,
            doi=doi,
            eprint=eprint,
            url=url,
            venue=venue,
            entry_type=entry_type,
            lang=lang,
            follow_up=follow_up,
        )

    @server.tool()
    def export_bib_patch(
        raw_bib: str,
        changes: list[dict[str, Any]],
        filename: str = "references.bib",
    ) -> dict[str, Any]:
        """Produce a surgical span-based .bib patch and unified diff preserving formatting."""
        return tool_export_bib_patch(raw_bib, changes, filename=filename)

    return server


def run_mcp_server() -> None:
    """Start the CiteSieve MCP stdio server."""
    server = create_mcp_server()
    server.run()


__all__ = [
    "create_mcp_server",
    "run_mcp_server",
    "tool_audit_latex_project",
    "tool_check_citation",
    "tool_export_bib_patch",
    "tool_verify_bib",
]
