"""Lightweight optional MCP stdio server exposing CiteSieve verification, enrichment, and claim tools."""

from __future__ import annotations

import base64
import copy
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, TypedDict

from citesieve import core, sources
from citesieve.i18n import normalize_lang
from citesieve.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec
from citesieve.project.bib_patch import build_bib_patch
from citesieve.project.intake import MAX_PROJECT_BYTES, preview_input
from citesieve.project.latex import collect_latex_project
from citesieve.project.remote_sources import (
    fetch_openreview_paper,
    fetch_pdf_url_paper,
    is_pdf_url,
    parse_openreview_spec,
)
from citesieve.workflow.claims import check_claims as run_claim_checks
from citesieve.workflow.followup import needs_follow_up, review_reference, unverified_follow_up
from citesieve.workflow.jobs import make_report, render_entries_bibtex
from citesieve.workflow.pipeline import verify_entries, verify_reference


class _BibFieldChangeRequired(TypedDict):
    key: str
    field: str
    to: str


class BibFieldChange(_BibFieldChangeRequired, total=False):
    """Typed surgical BibTeX field edit specification for export_bib_patch."""

    reason: str
    evidence_ids: list[str]
    source_urls: list[str]


def _read_bounded_bytes(target: Path, max_bytes: int | None = None) -> bytes:
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {target}")
    limit = MAX_PROJECT_BYTES if max_bytes is None else max_bytes
    size = target.stat().st_size
    if size > limit:
        raise ValueError(f"File exceeds maximum allowed size ({limit} bytes): {target.name}")
    return target.read_bytes()


def _read_bounded_text(target: Path, max_bytes: int | None = None) -> str:
    return _read_bounded_bytes(target, max_bytes=max_bytes).decode("utf-8", errors="replace")


def _compact_reference(ref: dict[str, Any]) -> dict[str, Any]:
    """Strip bulky trace/candidate/abstract fields from a reference for token-efficient MCP responses."""
    slim: dict[str, Any] = {
        "key": ref.get("key"),
        "status": ref.get("status"),
        "hallucination_risk": ref.get("hallucination_risk"),
        "retracted": bool(ref.get("retracted", False)),
        "source": ref.get("source"),
        "match_score": ref.get("match_score"),
        "evidence_url": ref.get("evidence_url"),
        "bib_title": ref.get("bib_title"),
        "bib_authors": ref.get("bib_authors"),
        "bib_year": ref.get("bib_year"),
        "bib_doi": ref.get("bib_doi"),
        "issues": list(ref.get("issues") or []),
        "issue_details": list(ref.get("issue_details") or []),
        "checks": ref.get("checks") or {},
    }
    api = ref.get("api_data")
    if isinstance(api, dict):
        slim["api_data"] = {
            k: v
            for k, v in api.items()
            if k not in {"abstract", "extra", "raw"} and v not in (None, "", [], {})
        }
    fu = ref.get("follow_up")
    if isinstance(fu, dict):
        slim["follow_up"] = {
            k: v for k, v in fu.items() if k not in {"evidence", "source_trace"}
        }
    if ref.get("tied_candidates"):
        slim["tied_candidates"] = ref["tied_candidates"]
    if ref.get("corroborating_records"):
        slim["corroborating_records"] = ref["corroborating_records"]
    if ref.get("manuscript_locations"):
        slim["manuscript_locations"] = ref["manuscript_locations"]
    return slim


def _compact_report(
    report: dict[str, Any],
    *,
    include_ok: bool,
    lang: str,
) -> dict[str, Any]:
    """Produce a compact report preserving summary, diagnostics, duplicates, and review_plan."""
    out = {k: copy.deepcopy(v) for k, v in report.items() if k != "references"}
    refs = list(report.get("references") or [])
    if not include_ok:
        refs = [r for r in refs if r.get("status") != "OK" or r.get("retracted")]
    out["references"] = [_compact_reference(r) for r in refs]
    out["compact"] = True
    out["include_ok"] = include_ok
    try:
        plan = core.build_review_plan(report, lang=lang)
        plan_recs = []
        for item in list(plan.get("items") or []) + list(plan.get("partial_appendix") or []):
            recs = list(item.get("recommendations") or [])
            if recs:
                plan_recs.append(
                    {
                        "key": item.get("key"),
                        "risk_level": item.get("risk_level"),
                        "recommendations": recs,
                    }
                )
        out["review_plan"] = {
            "summary": plan.get("summary") or {},
            "recommended_edits": plan_recs,
        }
    except Exception:
        pass
    return out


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


def _load_project_input(
    raw_spec: str,
    *,
    main: str = "",
) -> dict[str, Any]:
    target = Path(raw_spec)
    bib_files: list[str] = []
    citation_contexts: dict[str, list[dict[str, Any]]] = {}
    unused_count = 0
    used_keys: int | None = None

    if not target.exists() and parse_arxiv_spec(raw_spec) is not None:
        fetched = fetch_arxiv_paper(raw_spec)
        entries = fetched["entries"]
        diagnostics = fetched["diagnostics"]
        raw_bib = fetched.get("raw_bib") or ""
        selected_name = fetched["filename"]
        source_kind = fetched.get("source_kind")
        citation_contexts = dict(fetched.get("citation_contexts") or {})
    elif not target.exists() and parse_openreview_spec(raw_spec) is not None:
        fetched = fetch_openreview_paper(raw_spec)
        entries = fetched["entries"]
        diagnostics = fetched["diagnostics"]
        raw_bib = fetched.get("raw_bib") or ""
        selected_name = fetched["filename"]
        source_kind = fetched.get("source_kind")
        citation_contexts = dict(fetched.get("citation_contexts") or {})
    elif not target.exists() and is_pdf_url(raw_spec):
        fetched = fetch_pdf_url_paper(raw_spec)
        entries = fetched["entries"]
        diagnostics = fetched["diagnostics"]
        raw_bib = fetched.get("raw_bib") or ""
        selected_name = fetched["filename"]
        source_kind = fetched.get("source_kind")
        citation_contexts = dict(fetched.get("citation_contexts") or {})
    elif target.suffix.lower() in {".zip", ".pdf"}:
        raw_bytes = _read_bounded_bytes(target)
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        preview = preview_input(
            {"filename": target.name, "content_base64": b64, "main_tex": main}
        )
        entries = preview["entries"]
        diagnostics = preview["diagnostics"]
        raw_bib = preview.get("raw_bib") or ""
        selected_name = preview.get("selected_main") or target.name
        source_kind = preview.get("source_kind") or preview.get("format")
        citation_contexts = dict(preview.get("citation_contexts") or {})
    else:
        if target.is_file():
            # Enforce 50 MiB limit on single local input files before collect_latex_project
            _read_bounded_bytes(target)
        project = collect_latex_project(target, main=main)
        entries = project["entries"]
        diagnostics = project["diagnostics"]
        raw_bib = project["raw_bib"]
        selected_name = project["main_tex"] or str(target)
        source_kind = project.get("source_format")
        unused_count = len(project["uncited_keys"])
        used_keys = len(project["cited_keys"]) if project["main_tex"] else None
        bib_files = list(project.get("bib_files") or [])
        if not bib_files and target.is_file() and target.suffix.lower() == ".bib":
            bib_files = [str(target.resolve())]
        citation_contexts = dict(project.get("citation_contexts") or {})

    return {
        "entries": entries,
        "diagnostics": diagnostics,
        "raw_bib": raw_bib,
        "selected_name": selected_name,
        "source_kind": source_kind,
        "unused_count": unused_count,
        "used_keys": used_keys,
        "bib_files": bib_files,
        "citation_contexts": citation_contexts,
    }


def tool_audit_latex_project(
    path: str,
    *,
    main: str = "",
    lang: str = "en",
    follow_up: bool = True,
    use_cache: bool = True,
    compact: bool = False,
    include_ok: bool = True,
) -> dict[str, Any]:
    """Audit a LaTeX project dir, .tex/.zip/.bib/.bbl/.pdf, arxiv:<id>, openreview:<id>, or PDF URL."""
    raw_spec = str(path or "").strip()
    lang_norm = normalize_lang(lang)
    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))

    with sources.use_runtime(rt):
        loaded = _load_project_input(raw_spec, main=main)
        entries = loaded["entries"]
        results = verify_entries(entries, lang=lang_norm)
        if follow_up:
            results = _run_parallel_followup(entries, results, lang=lang_norm)

    report = make_report(
        entries,
        results,
        loaded["diagnostics"],
        complete=True,
        cache_hits=rt.cache_hits,
        filename=loaded["selected_name"],
        lang=lang_norm,
        follow_up_enabled=follow_up,
        unused_entries=loaded["unused_count"],
        used_keys=loaded["used_keys"],
        source_kind=loaded["source_kind"],
    )
    if compact:
        report = _compact_report(report, include_ok=include_ok, lang=lang_norm)
    elif not include_ok:
        report["references"] = [
            r for r in report["references"] if r.get("status") != "OK" or r.get("retracted")
        ]
    return {
        "report": report,
        "has_raw_bib": bool(loaded["raw_bib"]),
        "bib_files": loaded["bib_files"],
    }


def tool_verify_bib(
    bib_content: str = "",
    *,
    path: str = "",
    lang: str = "en",
    follow_up: bool = True,
    use_cache: bool = True,
    compact: bool = False,
    include_ok: bool = True,
) -> dict[str, Any]:
    """Verify BibTeX content passed directly or from a local .bib file path."""
    lang_norm = normalize_lang(lang)
    if path and not bib_content:
        p = Path(path)
        bib_content = _read_bounded_text(p)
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

    report = make_report(
        entries,
        results,
        diagnostics,
        complete=True,
        cache_hits=rt.cache_hits,
        filename=filename,
        lang=lang_norm,
        follow_up_enabled=follow_up,
    )
    if compact:
        return _compact_report(report, include_ok=include_ok, lang=lang_norm)
    if not include_ok:
        report["references"] = [
            r for r in report["references"] if r.get("status") != "OK" or r.get("retracted")
        ]
    return report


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
    raw_bib: str = "",
    changes: list[BibFieldChange] | list[dict[str, Any]] | None = None,
    *,
    path: str = "",
    filename: str = "references.bib",
) -> dict[str, Any]:
    """Generate a format-preserving .bib patch and unified diff from field changes.

    Accepts either raw ``raw_bib`` text or a local ``path`` to a ``.bib`` file.
    """
    resolved_bib = raw_bib
    resolved_filename = filename
    if path and not resolved_bib:
        target = Path(path)
        resolved_bib = _read_bounded_text(target)
        if filename == "references.bib":
            resolved_filename = target.name
    if not resolved_bib:
        raise ValueError("Either raw_bib or path must be provided")
    change_list = [dict(c) for c in (changes or [])]
    return build_bib_patch(resolved_bib, change_list, filename=resolved_filename)


def tool_enrich_bib(
    bib_content: str = "",
    *,
    path: str = "",
    venue_style: str = "preserve",
    lang: str = "en",
    follow_up: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Verify and plan safe additive .bib metadata enrichment (DOI, pages, volume, venue)."""
    style = str(venue_style or "preserve").strip().lower()
    if style not in {"preserve", "short", "full"}:
        raise ValueError("venue_style must be 'preserve', 'short', or 'full'")
    lang_norm = normalize_lang(lang)
    if path and not bib_content:
        p = Path(path)
        bib_content = _read_bounded_text(p)
        filename = p.name
    else:
        filename = "references.bib"
    if not bib_content:
        raise ValueError("Either bib_content or path must be provided")

    preview = preview_input({"filename": filename, "content": bib_content, "format": "bib"})
    entries = preview["entries"]
    raw_bib = preview.get("raw_bib") or render_entries_bibtex(entries)

    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))
    with sources.use_runtime(rt):
        results = verify_entries(entries, lang=lang_norm)
        if follow_up:
            results = _run_parallel_followup(entries, results, lang=lang_norm)
        core.annotate_results(results, lang=lang_norm)
        changes = core.plan_enrichment_changes(
            entries, results, venue_style=style, lang=lang_norm
        )

    bib_patch = build_bib_patch(raw_bib, changes, filename=filename)
    return {
        "filename": filename,
        "venue_style": style,
        "changes": changes,
        "bib_patch": bib_patch,
    }


def tool_check_claims(
    path: str = "",
    *,
    bib_content: str = "",
    contexts: dict[str, list[dict[str, Any]]] | None = None,
    keys: list[str] | None = None,
    main: str = "",
    lang: str = "en",
    follow_up: bool = False,
    use_cache: bool = True,
    llm_base_url: str = "",
    llm_model: str = "",
    llm_api_key: str = "",
    allow_private_provider: bool = False,
) -> dict[str, Any]:
    """Check citing manuscript claims against publicly fetched abstracts."""
    lang_norm = normalize_lang(lang)
    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))
    merged_contexts: dict[str, list[dict[str, Any]]] = {}

    with sources.use_runtime(rt):
        if path:
            loaded = _load_project_input(str(path).strip(), main=main)
            entries = loaded["entries"]
            merged_contexts.update(loaded["citation_contexts"])
        elif bib_content:
            preview = preview_input(
                {"filename": "references.bib", "content": bib_content, "format": "bib"}
            )
            entries = preview["entries"]
        else:
            raise ValueError("Either path or bib_content must be provided")

        if isinstance(contexts, dict):
            for k, v in contexts.items():
                if isinstance(v, list):
                    merged_contexts[str(k)] = list(v)

        target_entries = (
            [e for e in entries if e["ID"] in set(keys)]
            if keys is not None
            else [e for e in entries if merged_contexts.get(e["ID"])] or entries
        )
        results = verify_entries(target_entries, lang=lang_norm)
        if follow_up:
            results = _run_parallel_followup(target_entries, results, lang=lang_norm)

        provider: dict[str, Any] | None = None
        if llm_base_url and llm_model:
            provider = {
                "base_url": llm_base_url,
                "model": llm_model,
                "api_key": (
                    llm_api_key
                    or os.environ.get("CITESIEVE_LLM_API_KEY")
                    or os.environ.get("OPENAI_API_KEY", "")
                ),
            }

        return run_claim_checks(
            merged_contexts,
            results,
            provider=provider,
            keys=keys,
            allow_private_provider=allow_private_provider,
            lang=lang_norm,
        )


def tool_check_sources_health(
    *,
    timeout: float = 5.0,
    grobid_url: str = "",
    use_cache: bool = True,
) -> dict[str, Any]:
    """Probe external registry reachability, credentials, ACL index, and optional GROBID."""
    bounded_timeout = max(1.0, min(float(timeout), 30.0))
    resolved_grobid = str(grobid_url or os.environ.get("CITESIEVE_GROBID_URL") or "").strip()
    rt = sources.Runtime(cache_dir=_default_cache_dir(use_cache))
    return sources.check_sources_health(
        timeout=bounded_timeout,
        runtime=rt,
        grobid_url=resolved_grobid,
    )


def create_mcp_server() -> Any:
    """Create a FastMCP stdio server registering CiteSieve's verification, enrichment, and claim tools."""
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
        compact: bool = True,
        include_ok: bool = True,
    ) -> dict[str, Any]:
        """Audit references in a LaTeX project dir, .tex/.zip/.bib/.bbl/.pdf, arxiv:<id>, openreview:<id>, or PDF URL."""
        return tool_audit_latex_project(
            path,
            main=main,
            lang=lang,
            follow_up=follow_up,
            use_cache=use_cache,
            compact=compact,
            include_ok=include_ok,
        )

    @server.tool()
    def verify_bib(
        bib_content: str = "",
        path: str = "",
        lang: str = "en",
        follow_up: bool = True,
        use_cache: bool = True,
        compact: bool = True,
        include_ok: bool = True,
    ) -> dict[str, Any]:
        """Verify BibTeX entries from raw content or a local .bib file."""
        return tool_verify_bib(
            bib_content,
            path=path,
            lang=lang,
            follow_up=follow_up,
            use_cache=use_cache,
            compact=compact,
            include_ok=include_ok,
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
        use_cache: bool = True,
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
            use_cache=use_cache,
        )

    @server.tool()
    def export_bib_patch(
        changes: list[BibFieldChange],
        raw_bib: str = "",
        path: str = "",
        filename: str = "references.bib",
    ) -> dict[str, Any]:
        """Produce a surgical span-based .bib patch and unified diff preserving formatting.

        Supply either a local .bib file ``path`` (preferred) or ``raw_bib`` string, plus ``changes``
        items containing ``key``, ``field``, and ``to``.
        """
        return tool_export_bib_patch(
            raw_bib=raw_bib, changes=changes, path=path, filename=filename
        )

    @server.tool()
    def enrich_bib(
        bib_content: str = "",
        path: str = "",
        venue_style: str = "preserve",
        lang: str = "en",
        follow_up: bool = True,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Verify and safely backfill missing DOI, pages, volume, and canonical venue names in a .bib file."""
        return tool_enrich_bib(
            bib_content,
            path=path,
            venue_style=venue_style,
            lang=lang,
            follow_up=follow_up,
            use_cache=use_cache,
        )

    @server.tool()
    def check_claims(
        path: str = "",
        bib_content: str = "",
        contexts: dict[str, list[dict[str, Any]]] | None = None,
        keys: list[str] | None = None,
        main: str = "",
        lang: str = "en",
        follow_up: bool = False,
        use_cache: bool = True,
        llm_base_url: str = "",
        llm_model: str = "",
        llm_api_key: str = "",
        allow_private_provider: bool = False,
    ) -> dict[str, Any]:
        """Check manuscript citing sentences against publicly fetched abstracts (lexical or optional LLM)."""
        return tool_check_claims(
            path,
            bib_content=bib_content,
            contexts=contexts,
            keys=keys,
            main=main,
            lang=lang,
            follow_up=follow_up,
            use_cache=use_cache,
            llm_base_url=llm_base_url,
            llm_model=llm_model,
            llm_api_key=llm_api_key,
            allow_private_provider=allow_private_provider,
        )

    @server.tool()
    def check_sources_health(
        timeout: float = 5.0,
        grobid_url: str = "",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Check reachability and credentials for CiteSieve's upstream scholarly registries."""
        return tool_check_sources_health(
            timeout=timeout, grobid_url=grobid_url, use_cache=use_cache
        )

    return server


def run_mcp_server() -> None:
    """Start the CiteSieve MCP stdio server."""
    server = create_mcp_server()
    server.run()


__all__ = [
    "BibFieldChange",
    "create_mcp_server",
    "run_mcp_server",
    "tool_audit_latex_project",
    "tool_check_citation",
    "tool_check_claims",
    "tool_check_sources_health",
    "tool_enrich_bib",
    "tool_export_bib_patch",
    "tool_verify_bib",
]
