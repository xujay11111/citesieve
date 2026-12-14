"""Multi-paper batch audit orchestration and leaderboard reporting (MD, CSV, single-file HTML)."""

from __future__ import annotations

import base64
import csv
import html
import io
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from citesieve import project, sources
from citesieve.i18n import normalize_lang
from citesieve.workflow.followup import needs_follow_up, review_reference, unverified_follow_up
from citesieve.workflow.jobs import make_report
from citesieve.workflow.pipeline import verify_entries


def _load_batch_target(raw_target: str | Path, *, grobid_url: str = "") -> dict[str, Any]:
    """Load entries and metadata for one batch input (local path, arxiv:, openreview:, or PDF URL)."""
    spec = str(raw_target).strip()
    if project.parse_arxiv_spec(spec):
        return project.fetch_arxiv_paper(spec, grobid_url=grobid_url)
    if project.parse_openreview_spec(spec):
        return project.fetch_openreview_paper(spec, grobid_url=grobid_url)
    if project.is_pdf_url(spec):
        return project.fetch_pdf_url_paper(spec, grobid_url=grobid_url)

    p = Path(spec)
    if not p.exists():
        raise FileNotFoundError(f"Input not found: {spec}")
    if p.is_dir():
        collected = project.collect_latex_project(p, upload_root=p)
        return {
            "filename": p.name,
            "format": collected.get("source_format", "bib"),
            "source_kind": f"dir_{collected.get('source_format', 'bib')}",
            "entries": collected.get("entries", []),
            "diagnostics": collected.get("diagnostics", []),
        }
    suffix = p.suffix.lower()
    if suffix in {".zip", ".pdf"}:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        payload: dict[str, Any] = {
            "filename": p.name,
            "content_base64": b64,
            "format": suffix.lstrip("."),
        }
        if grobid_url:
            payload["grobid_url"] = grobid_url
        return project.preview_input(payload)
    text = p.read_text(encoding="utf-8", errors="replace")
    return project.preview_input({"filename": p.name, "content": text})


def _audit_one_paper(
    raw_target: str | Path,
    *,
    workers: int,
    follow_up: bool,
    grobid_url: str,
    lang: str,
) -> dict[str, Any]:
    t0 = time.monotonic()
    label = str(raw_target)
    try:
        loaded = _load_batch_target(raw_target, grobid_url=grobid_url)
        entries = list(loaded.get("entries") or [])
        results = verify_entries(entries, max_workers=max(1, workers), lang=lang)
        if follow_up and results:
            by_key = {str(e.get("ID") or ""): e for e in entries}
            targets = [i for i, r in enumerate(results) if needs_follow_up(r)]
            if targets:
                fu_workers = max(1, min(workers, len(targets)))

                def _fu(slot: int) -> tuple[int, dict[str, Any]]:
                    res = results[slot]
                    entry = by_key.get(str(res.get("key") or ""), res.get("original_fields") or {})
                    try:
                        return slot, review_reference(entry, res, lang=lang)
                    except Exception as exc:
                        return slot, unverified_follow_up(res, exc, lang=lang)

                with ThreadPoolExecutor(max_workers=fu_workers) as pool:
                    futs = [sources.submit_in_context(pool, _fu, slot) for slot in targets]
                    for fut in as_completed(futs):
                        slot, updated = fut.result()
                        results[slot] = updated

        rt = sources.current_runtime()
        report = make_report(
            entries,
            results,
            loaded.get("diagnostics") or [],
            complete=True,
            cache_hits=rt.cache_hits if rt else 0,
            filename=loaded.get("filename") or label,
            lang=lang,
            follow_up_enabled=follow_up,
            source_kind=str(loaded.get("source_kind") or "") or None,
        )
        summary = report.get("summary") or {}
        rc = summary.get("risk_counts") or {}
        retracted_count = sum(1 for r in results if r.get("retracted"))
        return {
            "input": label,
            "label": str(loaded.get("filename") or label),
            "source_kind": str(loaded.get("source_kind") or loaded.get("format") or ""),
            "total": len(results),
            "retracted_count": retracted_count,
            "high_count": int(rc.get("high", 0)),
            "medium_count": int(rc.get("medium", 0)),
            "low_count": int(rc.get("low", 0)),
            "unknown_count": int(rc.get("unknown", 0)),
            "none_count": int(rc.get("none", 0)),
            "duplicate_groups": len(report.get("duplicates") or []),
            "elapsed_s": round(time.monotonic() - t0, 2),
            "error": "",
            "report": report,
        }
    except Exception as exc:
        return {
            "input": label,
            "label": label,
            "source_kind": "error",
            "total": 0,
            "retracted_count": 0,
            "high_count": 0,
            "medium_count": 0,
            "low_count": 0,
            "unknown_count": 0,
            "none_count": 0,
            "duplicate_groups": 0,
            "elapsed_s": round(time.monotonic() - t0, 2),
            "error": str(exc),
            "report": None,
        }


def run_batch_audit(
    inputs: list[str | Path],
    *,
    workers: int = 4,
    follow_up: bool = True,
    use_cache: bool = True,
    email: str = "",
    grobid_url: str = "",
    lang: str = "zh",
) -> dict[str, Any]:
    """Audit multiple papers/bibliographies and return a risk-sorted leaderboard report."""
    resolved_lang = normalize_lang(lang)
    t0 = time.monotonic()
    cache_dir = (Path.home() / ".cache" / "citesieve" / "metadata") if use_cache else None

    if sources.current_runtime() is None:
        with sources.use_runtime(sources.Runtime(email=email, cache_dir=cache_dir)):
            papers = [
                _audit_one_paper(
                    item,
                    workers=workers,
                    follow_up=follow_up,
                    grobid_url=grobid_url,
                    lang=resolved_lang,
                )
                for item in inputs
            ]
    else:
        papers = [
            _audit_one_paper(
                item,
                workers=workers,
                follow_up=follow_up,
                grobid_url=grobid_url,
                lang=resolved_lang,
            )
            for item in inputs
        ]

    # Sort descending by (retracted, high, medium, unknown, total)
    papers.sort(
        key=lambda p: (
            p["retracted_count"],
            p["high_count"],
            p["medium_count"],
            p["unknown_count"],
            p["total"],
        ),
        reverse=True,
    )

    totals = {
        "papers": len(papers),
        "failed_papers": sum(1 for p in papers if p["error"]),
        "references": sum(p["total"] for p in papers),
        "retracted": sum(p["retracted_count"] for p in papers),
        "high": sum(p["high_count"] for p in papers),
        "medium": sum(p["medium_count"] for p in papers),
        "low": sum(p["low_count"] for p in papers),
        "unknown": sum(p["unknown_count"] for p in papers),
        "none": sum(p["none_count"] for p in papers),
        "duplicate_groups": sum(p["duplicate_groups"] for p in papers),
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    return {
        "lang": resolved_lang,
        "totals": totals,
        "papers": papers,
    }


def batch_summary_markdown(batch_report: dict[str, Any], *, lang: str = "zh") -> str:
    resolved_lang = normalize_lang(lang or batch_report.get("lang") or "zh")
    totals = batch_report.get("totals") or {}
    papers = batch_report.get("papers") or []
    title = (
        "# CiteSieve 批量文献核查排行榜"
        if resolved_lang == "zh"
        else "# CiteSieve Batch Citation Audit Leaderboard"
    )
    if resolved_lang == "zh":
        header = "| 排名 | 论文 / 输入 | 来源 | 文献数 | 已撤稿 | 高危 | 中危 | 未知 | 低危 | 通过 | 重复组 | 耗时(s) |"
        summary_line = (
            f"共核查 **{totals.get('papers', 0)}** 篇文档 / **{totals.get('references', 0)}** 条引用："
            f"已撤稿 **{totals.get('retracted', 0)}** · 高危 **{totals.get('high', 0)}** · "
            f"中危 **{totals.get('medium', 0)}** · 未知 **{totals.get('unknown', 0)}** · "
            f"低危 **{totals.get('low', 0)}** · 通过 **{totals.get('none', 0)}**"
        )
    else:
        header = "| Rank | Paper / Input | Source | Refs | Retracted | High | Medium | Unknown | Low | OK | Dup Groups | Time(s) |"
        summary_line = (
            f"Audited **{totals.get('papers', 0)}** papers / **{totals.get('references', 0)}** references: "
            f"Retracted **{totals.get('retracted', 0)}** · High **{totals.get('high', 0)}** · "
            f"Medium **{totals.get('medium', 0)}** · Unknown **{totals.get('unknown', 0)}** · "
            f"Low **{totals.get('low', 0)}** · Verified **{totals.get('none', 0)}**"
        )

    lines = [
        title,
        "",
        summary_line,
        "",
        header,
        "| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for rank, p in enumerate(papers, 1):
        name = str(p.get("label") or p.get("input") or "").replace("|", "\\|")
        src = str(p.get("source_kind") or "")
        if p.get("error"):
            err = str(p["error"]).replace("|", "\\|")[:80]
            name = f"{name} *(ERROR: {err})*"
        lines.append(
            f"| {rank} | {name} | `{src}` | {p.get('total', 0)} | {p.get('retracted_count', 0)} | "
            f"{p.get('high_count', 0)} | {p.get('medium_count', 0)} | {p.get('unknown_count', 0)} | "
            f"{p.get('low_count', 0)} | {p.get('none_count', 0)} | {p.get('duplicate_groups', 0)} | "
            f"{p.get('elapsed_s', 0.0):.2f} |"
        )
    lines.append("")
    return "\n".join(lines)


def _safe_csv_cell(value: Any) -> Any:
    """Protect against spreadsheet CSV formula injection (=, +, -, @, tab, CR, LF)."""
    if not isinstance(value, str) or not value:
        return value
    if value[0] in ("=", "+", "-", "@", "\t", "\r", "\n") or value.lstrip().startswith(
        ("=", "+", "-", "@")
    ):
        return "'" + value
    return value


def batch_summary_csv(batch_report: dict[str, Any]) -> str:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "rank",
            "input",
            "label",
            "source_kind",
            "total",
            "retracted",
            "high",
            "medium",
            "unknown",
            "low",
            "none",
            "duplicate_groups",
            "elapsed_s",
            "error",
        ]
    )
    for rank, p in enumerate(batch_report.get("papers") or [], 1):
        writer.writerow(
            [
                rank,
                _safe_csv_cell(str(p.get("input", ""))),
                _safe_csv_cell(str(p.get("label", ""))),
                _safe_csv_cell(str(p.get("source_kind", ""))),
                p.get("total", 0),
                p.get("retracted_count", 0),
                p.get("high_count", 0),
                p.get("medium_count", 0),
                p.get("unknown_count", 0),
                p.get("low_count", 0),
                p.get("none_count", 0),
                p.get("duplicate_groups", 0),
                p.get("elapsed_s", 0.0),
                _safe_csv_cell(str(p.get("error", ""))),
            ]
        )
    return buf.getvalue()


def batch_summary_html(batch_report: dict[str, Any], *, lang: str = "zh") -> str:
    """Render a self-contained single-file HTML leaderboard (zero CDN, XSS-safe)."""
    resolved_lang = normalize_lang(lang or batch_report.get("lang") or "zh")
    totals = batch_report.get("totals") or {}
    papers = batch_report.get("papers") or []
    is_zh = resolved_lang == "zh"

    heading = "CiteSieve 批量文献核查排行榜" if is_zh else "CiteSieve Batch Citation Audit Leaderboard"
    cols = (
        ["排名", "论文 / 输入", "来源", "引用数", "已撤稿", "高危", "中危", "未知", "低危", "通过", "重复组", "耗时(s)"]
        if is_zh
        else ["Rank", "Paper / Input", "Source", "Refs", "Retracted", "High", "Medium", "Unknown", "Low", "Verified", "Duplicates", "Time(s)"]
    )
    rows_html: list[str] = []
    for rank, p in enumerate(papers, 1):
        label_esc = html.escape(str(p.get("label") or p.get("input") or ""))
        err_html = (
            f'<div class="err">{html.escape(str(p["error"])[:160])}</div>' if p.get("error") else ""
        )
        src_esc = html.escape(str(p.get("source_kind") or ""))
        high_cls = " class=\"num high\"" if p.get("high_count", 0) or p.get("retracted_count", 0) else " class=\"num\""
        med_cls = " class=\"num med\"" if p.get("medium_count", 0) else " class=\"num\""
        rows_html.append(
            "<tr>"
            f'<td class="num">{rank}</td>'
            f"<td><strong>{label_esc}</strong>{err_html}</td>"
            f'<td><span class="tag">{src_esc}</span></td>'
            f'<td class="num">{int(p.get("total", 0))}</td>'
            f'<td{high_cls}>{int(p.get("retracted_count", 0))}</td>'
            f'<td{high_cls}>{int(p.get("high_count", 0))}</td>'
            f'<td{med_cls}>{int(p.get("medium_count", 0))}</td>'
            f'<td class="num">{int(p.get("unknown_count", 0))}</td>'
            f'<td class="num">{int(p.get("low_count", 0))}</td>'
            f'<td class="num ok">{int(p.get("none_count", 0))}</td>'
            f'<td class="num">{int(p.get("duplicate_groups", 0))}</td>'
            f'<td class="num">{float(p.get("elapsed_s", 0.0)):.2f}</td>'
            "</tr>"
        )

    th_html = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
    kpi_cards = [
        ("论文数" if is_zh else "Papers", totals.get("papers", 0), ""),
        ("引用总数" if is_zh else "References", totals.get("references", 0), ""),
        ("已撤稿" if is_zh else "Retracted", totals.get("retracted", 0), "high"),
        ("高危" if is_zh else "High Risk", totals.get("high", 0), "high"),
        ("中危" if is_zh else "Medium Risk", totals.get("medium", 0), "med"),
        ("重复组" if is_zh else "Duplicate Groups", totals.get("duplicate_groups", 0), ""),
    ]
    kpis_html = "".join(
        f'<div class="kpi {cls}"><div class="kpi-val">{int(val)}</div><div class="kpi-lbl">{html.escape(lbl)}</div></div>'
        for lbl, val, cls in kpi_cards
    )

    return f"""<!DOCTYPE html>
<html lang="{html.escape(resolved_lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(heading)}</title>
<style>
:root {{ --bg:#f7f8f4; --card:#ffffff; --ink:#21372e; --muted:#5b6b63; --line:#dce2dc; --high:#b42318; --med:#b54708; --ok:#067647; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:28px 20px; background:var(--bg); color:var(--ink); font-family:"PingFang SC","Noto Sans SC",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
.wrap {{ max-width:1200px; margin:0 auto; }}
h1 {{ margin:0 0 16px; font-size:24px; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:12px; margin-bottom:20px; }}
.kpi {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }}
.kpi-val {{ font-size:24px; font-weight:700; }}
.kpi.high .kpi-val {{ color:var(--high); }}
.kpi.med .kpi-val {{ color:var(--med); }}
.kpi-lbl {{ font-size:12px; color:var(--muted); margin-top:4px; }}
.table-wrap {{ background:var(--card); border:1px solid var(--line); border-radius:10px; overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; }}
th, td {{ padding:10px 12px; border-bottom:1px solid var(--line); text-align:left; }}
th {{ background:#eef2ee; font-weight:600; white-space:nowrap; }}
td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
td.high {{ color:var(--high); font-weight:700; }}
td.med {{ color:var(--med); font-weight:700; }}
td.ok {{ color:var(--ok); }}
.tag {{ display:inline-block; background:#eef2ee; padding:2px 8px; border-radius:999px; font-size:11px; color:var(--muted); }}
.err {{ color:var(--high); font-size:12px; margin-top:4px; }}
</style>
</head>
<body>
<div class="wrap">
<h1>{html.escape(heading)}</h1>
<div class="kpis">{kpis_html}</div>
<div class="table-wrap">
<table>
<thead><tr>{th_html}</tr></thead>
<tbody>{''.join(rows_html)}</tbody>
</table>
</div>
</div>
</body>
</html>
"""


__all__ = [
    "batch_summary_csv",
    "batch_summary_html",
    "batch_summary_markdown",
    "run_batch_audit",
]
