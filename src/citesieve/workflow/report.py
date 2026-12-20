"""Bilingual Markdown, self-contained HTML, and canonical JSON reporters."""

from __future__ import annotations

import html
import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

from citesieve.core.submitted_links import visible_submitted_links
from citesieve.i18n import normalize_lang, risk_label, status_label, t
from citesieve.models import ENTRY_STATUSES, RISK_LEVELS, RISK_ORDER
from citesieve.workflow.html_report import (
    is_original_visible,
    locator_fields,
    locator_state_label,
    matching_source_label,
    rejected_candidate_text,
    rejected_candidates,
    render_html_report,
    submitted_resource_review,
)


def _clean_md_value(value: Any, lang: str) -> str:
    """Format any value cleanly for Markdown tables/bullets — never raw None or dict repr."""
    empty = "未提供" if lang == "zh" else "—"
    if value is None:
        return empty
    if isinstance(value, bool):
        return ("是" if value else "否") if lang == "zh" else ("Yes" if value else "No")
    if isinstance(value, float):
        return f"{value:.1f}"
    if isinstance(value, list):
        items = [str(item).strip() for item in value if item is not None and str(item).strip()]
        if not items:
            return empty
        shown = "; ".join(items[:5])
        if len(items) > 5:
            shown += f" …（共 {len(items)} 项）" if lang == "zh" else f" … ({len(items)} total)"
        return shown.replace("|", "\\|").replace("\n", " ")
    if isinstance(value, dict):
        pairs = [
            f"{k}: {_clean_md_value(v, lang)}"
            for k, v in value.items()
            if v is not None and str(v).strip()
        ]
        return ("; ".join(pairs) if pairs else empty).replace("|", "\\|").replace("\n", " ")
    text = str(value).strip()
    if not text or text == "None":
        return empty
    return text.replace("|", "\\|").replace("\n", " ")


def _safe_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.hostname and not (parsed.username or parsed.password):
        return raw
    return ""


def _risk_level(ref: dict[str, Any]) -> str:
    risk = ref.get("hallucination_risk") or {}
    lvl = str(risk.get("level") or "")
    if lvl in RISK_ORDER:
        return lvl
    if ref.get("retracted"):
        return "high"
    status = ref.get("status")
    if status == "OK":
        return "none"
    if status in {"NOT_FOUND", "ERROR"}:
        return "high"
    if status == "UNVERIFIED":
        return "unknown"
    return "low"


def _matching_md_text(value: Any) -> str:
    text = html.escape(str(value).replace("\n", " ").replace("\r", " "), quote=False)
    return re.sub(r"([\\`*_\[\]{}()!|#~])", r"\\\1", text)


def _render_matching_records_md(ref: dict[str, Any], lang: str, *, include_key: bool = False) -> list[str]:
    records = ref.get("corroborating_records") or []
    if not records:
        return []
    title = "多来源一致" if lang == "zh" else "Matching records"
    heading = f"**{title}**"
    if include_key:
        heading += f" — {_matching_md_text(ref.get('key') or '')}"
    lines = [heading, ""]
    for record in records:
        source = _matching_md_text(matching_source_label(record, lang))
        parts = [_matching_md_text(record.get("title") or ("未提供" if lang == "zh" else "—"))]
        for field in ("year", "venue"):
            if record.get(field):
                parts.append(_matching_md_text(record[field]))
        if record.get("doi"):
            doi = str(record["doi"])
            parts.append(f"DOI: [{_matching_md_text(doi)}](https://doi.org/{quote(doi, safe='/')})")
        if record.get("arxiv_id"):
            parts.append(f"arXiv: {_matching_md_text(record['arxiv_id'])}")
        url = _safe_url(record.get("url"))
        if url:
            label = "来源链接" if lang == "zh" else "Source Link"
            escaped_url = html.escape(quote(url, safe=":/?@&=+$,;#%~[]!-.*'"), quote=False)
            parts.append(f"[{label}](<{escaped_url}>)")
        lines.append(f"- **{source}** — {' · '.join(parts)}")
    lines.append("")
    return lines


def _render_manual_evidence_md(ref: dict[str, Any], lang: str, *, include_key: bool = False) -> list[str]:
    lines: list[str] = []
    suffix = f" — {_matching_md_text(ref.get('key') or '')}" if include_key else ""
    if ref.get("manual_only"):
        instruction = "此条目需人工核实。" if lang == "zh" else "This entry requires manual verification."
        lines.extend([instruction + suffix, ""])
    if is_original_visible(ref):
        heading = "原始引用" if lang == "zh" else "Original reference"
        lines.extend([f"**{heading}**{suffix}", "", _matching_md_text(ref["raw_reference"]), ""])
    records = rejected_candidates(ref)
    if records:
        heading = "已排除候选（待人工核实）" if lang == "zh" else "Rejected candidates (manual verification required)"
        lines.extend([f"**{heading}**{suffix}", ""])
        for record in records:
            lines.append("- " + " · ".join(_matching_md_text(part) for part in rejected_candidate_text(record, lang)))
        lines.append("")
    return lines


def _render_locator_lookup_md(ref: dict[str, Any], lang: str, *, include_key: bool = False) -> list[str]:
    lookup = ref.get("locator_lookup")
    if not isinstance(lookup, dict):
        return []
    title = "卷页定位候选" if lang == "zh" else "Volume and page lookup candidates"
    heading = f"**{title}** — {locator_state_label(lookup.get('state'), lang)}"
    if include_key:
        heading += f" — {_matching_md_text(ref.get('key') or '')}"
    instruction = "原始引用缺少题名，请根据卷页等信息人工确认候选。" if lang == "zh" else "The submitted citation lacks a title. Compare candidates manually using the volume and page details."
    if lookup.get("state") == "failed" and lookup.get("records"):
        instruction = "本次检索失败，以下为上次的候选。" if lang == "zh" else "Lookup failed. Showing previous candidates."
    input_label = "原始引用" if lang == "zh" else "Submitted citation"
    original = " · ".join(f"{label}: {_matching_md_text(value)}" for label, value in locator_fields(ref.get("original_fields") or {}, lang))
    lines = [heading, "", instruction, "", f"**{input_label}**: {original}", ""]
    for record in lookup.get("records") or []:
        parts = [f"{label}: {_matching_md_text(value)}" for label, value in locator_fields(record, lang)]
        url = _safe_url(record.get("url"))
        if url:
            label = "来源链接" if lang == "zh" else "Source Link"
            escaped_url = html.escape(quote(url, safe=":/?@&=+$,;#%~[]!-.*'"), quote=False)
            parts.append(f"[{label}](<{escaped_url}>)")
        lines.append(f"- {' · '.join(parts)}")
    lines.append("")
    return lines


def _field_diff_md(ref: dict, orig: dict, api: dict, checks: dict, lang: str) -> list[str]:
    lines = []
    # 4-column Field Diff table
    lines.append(
        f"| {t('report.field', lang=lang)} | {t('report.input_value', lang=lang)} "
        f"| {t('report.source_value', lang=lang)} | {t('report.state', lang=lang)} |"
    )
    lines.append("| --- | --- | --- | --- |")

    field_rows: list[tuple[str, Any, Any, str]] = [
        (
            "title",
            checks.get("title", {}).get("input_value", ref.get("bib_title") or orig.get("title")),
            checks.get("title", {}).get("source_value", api.get("title")),
            checks.get("title", {}).get("state", "unverified"),
        ),
        (
            "authors",
            checks.get("authors", {}).get("input_value", ref.get("bib_authors") or orig.get("author")),
            checks.get("authors", {}).get("source_value", api.get("authors")),
            checks.get("authors", {}).get("state", "unverified"),
        ),
        (
            "year",
            checks.get("year", {}).get("input_value", ref.get("bib_year") or orig.get("year")),
            checks.get("year", {}).get("source_value", api.get("year")),
            checks.get("year", {}).get("state", "unverified"),
        ),
    ]
    if "venue" in checks or orig.get("journal") or orig.get("booktitle") or api.get("venue"):
        field_rows.append(
            (
                "venue",
                checks.get("venue", {}).get(
                    "input_value", orig.get("journal") or orig.get("booktitle")
                ),
                checks.get("venue", {}).get("source_value", api.get("venue")),
                checks.get("venue", {}).get("state", "not_provided"),
            )
        )
    doi_chk = checks.get("doi") or checks.get("identifier") or {}
    if doi_chk or ref.get("bib_doi") or api.get("doi"):
        field_rows.append(
            (
                "doi",
                doi_chk.get("input_value", ref.get("bib_doi") or orig.get("doi")),
                doi_chk.get("source_value", api.get("doi")),
                doi_chk.get("state", "not_provided"),
            )
        )
    if "arxiv" in checks:
        field_rows.append(
            (
                "arxiv",
                checks["arxiv"].get("input_value"),
                checks["arxiv"].get("source_value"),
                checks["arxiv"].get("state", "not_provided"),
            )
        )

    for fld, in_val, src_val, state in field_rows:
        lines.append(
            f"| {fld} | {_clean_md_value(in_val, lang)} "
            f"| {_clean_md_value(src_val, lang)} | {t(f'check.{state}', lang=lang)} |"
        )
    lines.append("")
    return lines


def _render_submitted_links_md(
    ref: dict[str, Any], lang: str, *, include_key: bool = False,
) -> list[str]:
    links = visible_submitted_links(ref)
    if not links:
        return []
    title = "原文声明链接（未核实）" if lang == "zh" else "Submitted links (unverified)"
    heading = f"**{title}**"
    if include_key:
        heading += f" — {_matching_md_text(ref.get('key') or '')}"
    lines = [heading, ""]
    for link in links:
        field = link["field"]
        url = link["url"]
        destination = html.escape(quote(url, safe=":/?#@!$&*+,;=%-._~"), quote=False)
        lines.append(f"- {field}: [{_matching_md_text(url)}]({destination})")
        if link.get("resource"):
            fields, guidance = submitted_resource_review(link["resource"], lang)
            lines.append("  - " + " · ".join(
                f"{_matching_md_text(label)}: {_matching_md_text(value)}" for label, value in fields
            ))
            lines.append(f"  - {_matching_md_text(guidance)}")
    lines.append("")
    return lines


def _render_entry_detail_md(ref: dict[str, Any], lang: str) -> list[str]:
    lvl = _risk_level(ref)
    status = str(ref.get("status") or "UNVERIFIED")
    key = str(ref.get("key") or "unknown")
    orig = ref.get("original_fields") or {}
    api = ref.get("api_data") or {}
    checks = ref.get("checks") or {}

    lines: list[str] = [
        f"### `{key}` — {risk_label(lvl, lang)} ({status_label(status, lang)})",
        "",
    ]
    if ref.get("retracted"):
        lines.append(f"> **{t('report.retracted_warning', lang=lang)}**")
        lines.append("")

    meta_parts: list[str] = []
    if ref.get("source"):
        score = ref.get("match_score")
        score_str = f"{float(score):.1f}%" if score is not None else "—"
        if lang == "zh":
            meta_parts.append(f"验证来源：`{ref['source']}`（相似度 {score_str}）")
        else:
            meta_parts.append(f"Source: `{ref['source']}` (similarity {score_str})")
    ev_url = _safe_url(ref.get("evidence_url") or api.get("url"))
    if ev_url:
        link_text = "来源链接" if lang == "zh" else "Source Link"
        meta_parts.append(f"[{link_text}]({ev_url})")
    api_doi = str(api.get("doi") or "").strip()
    if api_doi:
        meta_parts.append(f"DOI: [{api_doi}](https://doi.org/{quote(api_doi, safe='/')})")
    if ref.get("acknowledged"):
        meta_parts.append("已人工确认" if lang == "zh" else "Acknowledged")
    if meta_parts:
        lines.append(" · ".join(meta_parts))
        lines.append("")

    if not (ref.get("locator_lookup") or {}).get("records"):
        lines.extend(_field_diff_md(ref, orig, api, checks, lang))

    lines.extend(_render_matching_records_md(ref, lang))
    lines.extend(_render_locator_lookup_md(ref, lang))
    lines.extend(_render_submitted_links_md(ref, lang))
    lines.extend(_render_manual_evidence_md(ref, lang))

    reasons = list((ref.get("hallucination_risk") or {}).get("reasons") or [])
    if reasons:
        lines.append(f"**{t('report.reasons', lang=lang)}**:")
        for r in reasons:
            lines.append(f"- {_clean_md_value(r, lang)}")
        lines.append("")

    issues = list(ref.get("issues") or [])
    if ref.get("locator_lookup"):
        issues = [issue for issue in issues if issue not in reasons]
    if issues:
        issue_hdr = "问题明细" if lang == "zh" else "Issues"
        lines.append(f"**{issue_hdr}**:")
        for item in issues:
            lines.append(f"- {_clean_md_value(item, lang)}")
        lines.append("")

    follow_up = ref.get("follow_up")
    if isinstance(follow_up, dict) and follow_up.get("explanation"):
        fu_out = t(f"followup.{follow_up.get('outcome', 'NEEDS_REVIEW')}", lang=lang)
        lines.append(
            f"**{t('report.follow_up', lang=lang)}** ({fu_out}): "
            f"{_clean_md_value(follow_up['explanation'], lang)}"
        )
        lines.append("")

    return lines


def report_markdown(report: dict[str, Any], *, lang: str = "zh") -> str:
    """Render a structured bilingual Markdown verification report.

    Invariants:
      - Strictly single H1 heading at line 1.
      - Executive Summary & Risk+Status table within the first 30 lines.
      - Zero Python repr() dicts or raw None values.
    """
    lang = normalize_lang(lang or report.get("lang"))
    run = report.get("run") or {}
    coverage = report.get("coverage") or {}
    references = list(report.get("references") or [])
    diagnostics = list(report.get("diagnostics") or [])
    raw_sf = report.get("source_failures")
    source_failures = (
        list(raw_sf.get("items") or [])
        if isinstance(raw_sf, dict)
        else list(raw_sf or [])
    )

    risk_counts: dict[str, int] = {lvl: 0 for lvl in RISK_LEVELS}
    status_counts: dict[str, int] = {st: 0 for st in ENTRY_STATUSES}
    for ref in references:
        risk_counts[_risk_level(ref)] = risk_counts.get(_risk_level(ref), 0) + 1
        st = str(ref.get("status") or "UNVERIFIED")
        status_counts[st] = status_counts.get(st, 0) + 1

    checked_n = coverage.get("checked_entries", len(references))
    total_n = coverage.get("bibliography_entries", len(references))
    selected_input = _clean_md_value(run.get("selected_input") or "references", lang)
    checked_at = _clean_md_value(run.get("checked_at") or "", lang)
    tool_version = _clean_md_value(run.get("tool_version") or "—", lang)

    # Lines 1-28: Single H1 + Metadata + Executive Risk & Status Summary Table
    lines: list[str] = [
        f"# {t('report.title', lang=lang)}",
        "",
        (
            f"> **{t('report.selected_input', lang=lang)}**: `{selected_input}` · "
            f"**{t('report.coverage', lang=lang)}**: {checked_n}/{total_n} · "
            f"**{t('report.checked_at', lang=lang)}**: {checked_at} · "
            f"**{t('report.tool_version', lang=lang)}**: {tool_version}"
        ),
        "",
        f"## {t('report.summary', lang=lang)}",
        "",
    ]

    if lang == "zh":
        lines.extend(
            [
                "| 复核等级 | 数量 | 核验状态 | 数量 |",
                "| --- | ---: | --- | ---: |",
            ]
        )
    else:
        lines.extend(
            [
                "| Review Level | Count | Verification Status | Count |",
                "| --- | ---: | --- | ---: |",
            ]
        )

    for lvl, st in zip(RISK_LEVELS, ENTRY_STATUSES, strict=True):
        lines.append(
            f"| {risk_label(lvl, lang)} (`{lvl}`) | {risk_counts.get(lvl, 0)} "
            f"| {status_label(st, lang)} (`{st}`) | {status_counts.get(st, 0)} |"
        )
    lines.extend(["", f"> {t('report.disclaimer', lang=lang)}", ""])

    sorted_refs = sorted(
        references,
        key=lambda r: (
            0 if r.get("retracted") else 1,
            RISK_ORDER.get(_risk_level(r), 9),
            str(r.get("key") or "").lower(),
        ),
    )

    high_med = [r for r in sorted_refs if _risk_level(r) in {"high", "medium"} or r.get("retracted")]
    low_unk = [
        r
        for r in sorted_refs
        if not r.get("retracted") and _risk_level(r) in {"low", "unknown"}
    ]
    clean = [r for r in sorted_refs if not r.get("retracted") and _risk_level(r) == "none"]

    s1_title = (
        f"## 1. 高优先级复核、重点复核与撤稿预警（共 {len(high_med)} 条）"
        if lang == "zh"
        else f"## 1. High priority, Needs review, and retractions ({len(high_med)})"
    )
    lines.extend([s1_title, ""])
    if not high_med:
        lines.extend([
            "暂无此类条目。" if lang == "zh" else "No entries in this section.",
            "",
        ])
    else:
        for ref in high_med:
            lines.extend(_render_entry_detail_md(ref, lang))

    s2_title = (
        f"## 2. 书目瑕疵与无法判断（共 {len(low_unk)} 条）"
        if lang == "zh"
        else f"## 2. Minor issues and Inconclusive ({len(low_unk)})"
    )
    lines.extend([s2_title, ""])
    if not low_unk:
        lines.extend([
            "暂无此类条目。" if lang == "zh" else "No entries in this section.",
            "",
        ])
    else:
        for ref in low_unk:
            lines.extend(_render_entry_detail_md(ref, lang))

    # Section 3: Verified References (compact table)
    s3_title = (
        f"## 3. 已通过核验条目（共 {len(clean)} 条）"
        if lang == "zh"
        else f"## 3. Verified References ({len(clean)})"
    )
    lines.extend([s3_title, ""])
    if not clean:
        lines.extend(["暂无完全通过条目。" if lang == "zh" else "No clean verified entries.", ""])
    else:
        if lang == "zh":
            lines.extend(["| 引用键 | 题名 | 年份 | 来源 | 匹配度 |", "| --- | --- | --- | --- | ---: |"])
        else:
            lines.extend(["| Key | Title | Year | Source | Match |", "| --- | --- | --- | --- | ---: |"])
        for ref in clean:
            title = _clean_md_value(ref.get("bib_title"), lang)
            year = _clean_md_value(ref.get("bib_year"), lang)
            src = _clean_md_value(ref.get("source"), lang)
            score = f"{float(ref.get('match_score') or 0):.1f}%"
            lines.append(f"| `{ref.get('key', '')}` | {title} | {year} | {src} | {score} |")
        lines.append("")
        for ref in clean:
            lines.extend(_render_matching_records_md(ref, lang, include_key=True))
            lines.extend(_render_locator_lookup_md(ref, lang, include_key=True))
            lines.extend(_render_submitted_links_md(ref, lang, include_key=True))
            lines.extend(_render_manual_evidence_md(ref, lang, include_key=True))

    # Optional section: Duplicate citations
    duplicates = list(report.get("duplicates") or [])
    if duplicates:
        dup_title = (
            f"## 重复引用提示（共 {len(duplicates)} 组）"
            if lang == "zh"
            else f"## Duplicate Citations ({len(duplicates)} Group(s))"
        )
        lines.extend([dup_title, ""])
        for grp in duplicates:
            keys_str = ", ".join(f"`{k}`" for k in (grp.get("keys") or []))
            canon = _clean_md_value(grp.get("canonical_key"), lang)
            basis = _clean_md_value(grp.get("match_basis"), lang)
            reason = _clean_md_value(grp.get("reason"), lang)
            if lang == "zh":
                lines.append(f"- {keys_str}（匹配依据：`{basis}`；建议保留：`{canon}`）— {reason}")
            else:
                lines.append(f"- {keys_str} (basis: `{basis}`; suggested canonical: `{canon}`) — {reason}")
        lines.append("")

    # Optional section: Phase 2 Claim-Consistency Checks
    claim_checks = report.get("claim_checks")
    if isinstance(claim_checks, dict) and claim_checks.get("items"):
        cc_items = claim_checks["items"]
        cc_title = (
            f"## 正文论断一致性核查（共 {len(cc_items)} 处）"
            if lang == "zh"
            else f"## Claim Consistency Checks ({len(cc_items)} Item(s))"
        )
        lines.extend([cc_title, ""])
        if claim_checks.get("disclaimer"):
            lines.extend([f"> {_clean_md_value(claim_checks['disclaimer'], lang)}", ""])
        if lang == "zh":
            lines.extend(["| 引用键 | 结论 | 正文句 | 摘要证据 | 说明 |", "| --- | --- | --- | --- | --- |"])
        else:
            lines.extend(["| Key | Verdict | Claim Sentence | Abstract Evidence | Rationale |", "| --- | --- | --- | --- | --- |"])
        for item in cc_items:
            lines.append(
                f"| `{_clean_md_value(item.get('key'), lang)}` "
                f"| `{_clean_md_value(item.get('verdict'), lang)}` "
                f"| {_clean_md_value(item.get('claim_quote') or item.get('claim_sentence'), lang)} "
                f"| {_clean_md_value(item.get('abstract_quote'), lang)} "
                f"| {_clean_md_value(item.get('rationale'), lang)} |"
            )
        lines.append("")

    # Appendix: Diagnostics & Trace
    app_title = (
        "## 附录：诊断与查询轨迹" if lang == "zh" else "## Appendix: Diagnostics & Trace"
    )
    lines.extend([app_title, ""])

    if diagnostics:
        lines.append(f"### {t('report.diagnostics', lang=lang)}")
        lines.append("")
        for diag in diagnostics:
            lines.append(
                f"- `{diag.get('code', 'INFO')}` ({diag.get('severity', 'warning')}): "
                f"{_clean_md_value(diag.get('message'), lang)}"
            )
        lines.append("")

    if source_failures:
        lines.append(f"### {t('report.source_failures', lang=lang)}")
        lines.append("")
        for fail in source_failures:
            if isinstance(fail, dict):
                src = _clean_md_value(fail.get("source"), lang)
                key_tag = f" ({_clean_md_value(fail['key'], lang)})" if fail.get("key") else ""
                cnt_tag = f" ×{fail['count']}" if fail.get("count") else ""
                reason = _clean_md_value(
                    fail.get("reason") or fail.get("sample_reason") or fail.get("kind"),
                    lang,
                )
                lines.append(f"- `{src}`{key_tag}{cnt_tag}: {reason}")
            else:
                lines.append(f"- {_clean_md_value(fail, lang)}")
        lines.append("")

    trace_hdr = "逐条查询轨迹" if lang == "zh" else "Per-Entry Source Trace"
    lines.extend([f"### {trace_hdr}", ""])
    if not sorted_refs:
        lines.append("无。" if lang == "zh" else "None.")
    else:
        for ref in sorted_refs:
            traces = ref.get("source_trace") or []
            if not traces:
                trace_summary = "无外部查询记录" if lang == "zh" else "No external queries recorded"
            else:
                parts = []
                for tr in traces:
                    if not isinstance(tr, dict):
                        continue
                    src = str(tr.get("source") or "source")
                    outcome = str(tr.get("outcome") or "unknown")
                    tag = f"{src}:{outcome}"
                    if tr.get("cached"):
                        tag += "(cached)"
                    parts.append(tag)
                trace_summary = ", ".join(parts)
            lines.append(f"- `{ref.get('key', '')}`: {trace_summary}")
    lines.append("")

    return "\n".join(lines)


def report_html(report: dict[str, Any], *, lang: str = "zh") -> str:
    """Render a self-contained single-file HTML verification report."""
    return render_html_report(report, lang=lang)


def report_json(report: dict[str, Any]) -> str:
    """Serialize the canonical report dict as formatted UTF-8 JSON."""
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"


__all__ = ["report_html", "report_json", "report_markdown"]
