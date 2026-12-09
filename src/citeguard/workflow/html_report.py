"""Self-contained single-file HTML report renderer (zero external CDN dependencies)."""

from __future__ import annotations

import html
from typing import Any
from urllib.parse import quote, urlsplit

from citeguard.i18n import normalize_lang, risk_label, status_label, t
from citeguard.models import ENTRY_STATUSES, RISK_LEVELS, RISK_ORDER


def _safe_http_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    raw = value.strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.hostname:
        return raw
    return ""


def _fmt_cell(value: Any, lang: str) -> str:
    empty = "未提供" if lang == "zh" else "—"
    if value is None:
        return empty
    if isinstance(value, bool):
        return ("是" if value else "否") if lang == "zh" else ("Yes" if value else "No")
    if isinstance(value, float):
        return f"{value:.1f}"
    if isinstance(value, list):
        items = [str(v).strip() for v in value if v is not None and str(v).strip()]
        if not items:
            return empty
        shown = "; ".join(items[:6])
        if len(items) > 6:
            suffix = f" …（共 {len(items)} 项）" if lang == "zh" else f" … ({len(items)} total)"
            shown += suffix
        return shown
    if isinstance(value, dict):
        pairs = [f"{k}: {v}" for k, v in value.items() if v is not None and str(v).strip()]
        return "; ".join(pairs) if pairs else empty
    text = str(value).strip()
    return text if text else empty


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _check_state_label(state: str, lang: str) -> str:
    return t(f"check.{state}", lang=lang)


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


def _sorted_references(references: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        references,
        key=lambda r: (
            0 if r.get("retracted") else 1,
            RISK_ORDER.get(_risk_level(r), 9),
            str(r.get("key") or "").lower(),
        ),
    )


_CSS = """
:root {
  --bg: #f7f8f4;
  --surface: #ffffff;
  --surface-alt: #f0f3ec;
  --ink: #21372e;
  --ink-muted: #52675e;
  --accent: #2b604b;
  --border: #d8dfd6;
  --high: #c62828;
  --high-bg: #fdecec;
  --medium: #c25e00;
  --medium-bg: #fff3e6;
  --low: #9a6700;
  --low-bg: #fef8e4;
  --unknown: #475569;
  --unknown-bg: #eef2f6;
  --none: #1f6f54;
  --none-bg: #e7f4ee;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Source Han Sans SC",
               "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  font-size: 14px;
  line-height: 1.6;
}
.container {
  max-width: 1080px;
  margin: 0 auto;
  padding: 28px 20px 60px;
}
header.report-header {
  background: var(--surface);
  border: 1px solid var(--border);
  border-top: 4px solid var(--accent);
  border-radius: 10px;
  padding: 22px 24px;
  margin-bottom: 18px;
}
header.report-header h1 {
  margin: 0 0 8px;
  font-size: 22px;
  color: var(--ink);
  letter-spacing: -0.01em;
}
.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 13px;
  color: var(--ink-muted);
}
.disclaimer {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--surface-alt);
  font-size: 12.5px;
  color: var(--ink-muted);
}
.triage-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}
.filter-pill {
  appearance: none;
  cursor: pointer;
  text-align: left;
  background: var(--surface);
  border: 1.5px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  color: var(--ink);
  transition: transform 0.12s ease, border-color 0.12s ease, box-shadow 0.12s ease;
}
.filter-pill:hover { transform: translateY(-1px); border-color: var(--accent); }
.filter-pill.active {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px rgba(43, 96, 75, 0.16);
}
.filter-pill .pill-count {
  display: block;
  font-size: 24px;
  font-weight: 700;
  line-height: 1.15;
}
.filter-pill .pill-label {
  display: block;
  font-size: 12.5px;
  margin-top: 2px;
  color: var(--ink-muted);
}
.filter-pill[data-risk="high"] .pill-count { color: var(--high); }
.filter-pill[data-risk="medium"] .pill-count { color: var(--medium); }
.filter-pill[data-risk="low"] .pill-count { color: var(--low); }
.filter-pill[data-risk="unknown"] .pill-count { color: var(--unknown); }
.filter-pill[data-risk="none"] .pill-count { color: var(--none); }

.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 16px;
}
.toolbar input[type="search"] {
  flex: 1 1 260px;
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink);
  font-size: 14px;
}
.toolbar button {
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink);
  cursor: pointer;
  font-size: 13px;
  white-space: nowrap;
}
.toolbar button:hover { border-color: var(--accent); color: var(--accent); }

.summary-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
  font-size: 12.5px;
}
.stat-chip {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 3px 10px;
  color: var(--ink-muted);
}

.ref-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 4px solid var(--border);
  border-radius: 10px;
  margin-bottom: 12px;
  overflow: hidden;
}
.ref-card[data-risk="high"] { border-left-color: var(--high); }
.ref-card[data-risk="medium"] { border-left-color: var(--medium); }
.ref-card[data-risk="low"] { border-left-color: var(--low); }
.ref-card[data-risk="unknown"] { border-left-color: var(--unknown); }
.ref-card[data-risk="none"] { border-left-color: var(--none); }

.ref-card > summary {
  list-style: none;
  cursor: pointer;
  padding: 14px 18px;
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: baseline;
}
.ref-card > summary::-webkit-details-marker { display: none; }
.ref-key {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-weight: 600;
  font-size: 13.5px;
  color: var(--accent);
}
.ref-title {
  font-weight: 600;
  font-size: 15px;
  flex: 1 1 280px;
  color: var(--ink);
}
.badge {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.badge-high { background: var(--high-bg); color: var(--high); }
.badge-medium { background: var(--medium-bg); color: var(--medium); }
.badge-low { background: var(--low-bg); color: var(--low); }
.badge-unknown { background: var(--unknown-bg); color: var(--unknown); }
.badge-none { background: var(--none-bg); color: var(--none); }
.badge-retracted { background: var(--high); color: #fff; }
.badge-ack { background: #e2ede8; color: var(--accent); }
.badge-status { background: var(--surface-alt); color: var(--ink-muted); font-weight: 500; }

.card-body {
  padding: 0 18px 16px;
  border-top: 1px solid var(--surface-alt);
}
.retracted-alert {
  margin: 12px 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--high-bg);
  color: var(--high);
  font-weight: 600;
}
.meta-links {
  margin: 10px 0;
  font-size: 13px;
  color: var(--ink-muted);
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}
.meta-links a { color: var(--accent); text-decoration: none; }
.meta-links a:hover { text-decoration: underline; }

table.diff-table {
  width: 100%;
  border-collapse: collapse;
  margin: 10px 0;
  font-size: 13px;
}
table.diff-table th, table.diff-table td {
  border: 1px solid var(--border);
  padding: 7px 10px;
  text-align: left;
  vertical-align: top;
}
table.diff-table th:first-child, table.diff-table td:first-child {
  white-space: nowrap;
  width: 1%;
}
table.diff-table th:last-child, table.diff-table td:last-child {
  white-space: nowrap;
  width: 1%;
}
table.diff-table td:nth-child(2), table.diff-table td:nth-child(3) {
  overflow-wrap: anywhere;
  word-break: break-word;
}
table.diff-table th {
  background: var(--surface-alt);
  font-weight: 600;
  color: var(--ink);
}
tr.state-mismatch td { background: var(--high-bg); }
tr.state-needs_review td { background: var(--low-bg); }

.issues-list, .reasons-list {
  margin: 8px 0;
  padding-left: 20px;
  font-size: 13px;
}
.diag-section {
  margin-top: 24px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 20px;
}
.diag-section h2 {
  margin: 0 0 10px;
  font-size: 16px;
}
.hidden { display: none !important; }

@media print {
  body { background: #fff; color: #000; font-size: 11pt; }
  .container { max-width: none; padding: 0; }
  .toolbar, .triage-grid { display: none !important; }
  .ref-card { break-inside: avoid; border: 1px solid #999; box-shadow: none; }
  .ref-card[data-risk] > summary { padding: 8px 12px; }
  .card-body { padding: 0 12px 10px; }
  a { color: #000; text-decoration: underline; }
}
"""

_SCRIPT = """
(function () {
  var activeRisk = "all";
  var pills = Array.prototype.slice.call(document.querySelectorAll(".filter-pill"));
  var cards = Array.prototype.slice.call(document.querySelectorAll(".ref-card"));
  var search = document.getElementById("cg-search");
  var toggleBtn = document.getElementById("cg-toggle-all");
  var allOpen = false;

  function applyFilters() {
    var q = (search ? search.value : "").trim().toLowerCase();
    cards.forEach(function (card) {
      var risk = card.getAttribute("data-risk") || "none";
      var hay = (card.getAttribute("data-search") || "").toLowerCase();
      var riskOk = activeRisk === "all" || risk === activeRisk;
      var queryOk = !q || hay.indexOf(q) !== -1;
      card.classList.toggle("hidden", !(riskOk && queryOk));
    });
  }

  pills.forEach(function (pill) {
    pill.addEventListener("click", function () {
      activeRisk = pill.getAttribute("data-risk") || "all";
      pills.forEach(function (p) { p.classList.toggle("active", p === pill); });
      applyFilters();
    });
  });

  if (search) {
    search.addEventListener("input", applyFilters);
  }
  if (toggleBtn) {
    toggleBtn.addEventListener("click", function () {
      allOpen = !allOpen;
      cards.forEach(function (card) {
        if (!card.classList.contains("hidden")) {
          card.open = allOpen;
        }
      });
    });
  }
})();
"""


def _render_diff_table(ref: dict[str, Any], lang: str) -> str:
    checks = ref.get("checks") or {}
    orig = ref.get("original_fields") or {}
    api = ref.get("api_data") or {}

    rows: list[tuple[str, Any, Any, str]] = [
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
        rows.append(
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
        rows.append(
            (
                "doi",
                doi_chk.get("input_value", ref.get("bib_doi") or orig.get("doi")),
                doi_chk.get("source_value", api.get("doi")),
                doi_chk.get("state", "not_provided"),
            )
        )
    if "arxiv" in checks:
        rows.append(
            (
                "arxiv",
                checks["arxiv"].get("input_value"),
                checks["arxiv"].get("source_value"),
                checks["arxiv"].get("state", "not_provided"),
            )
        )

    th_field = _esc(t("report.field", lang=lang))
    th_in = _esc(t("report.input_value", lang=lang))
    th_src = _esc(t("report.source_value", lang=lang))
    th_st = _esc(t("report.state", lang=lang))

    field_labels = (
        {
            "title": "题名",
            "authors": "作者",
            "year": "年份",
            "venue": "发表场所",
            "doi": "DOI",
            "arxiv": "arXiv",
        }
        if lang == "zh"
        else {
            "title": "Title",
            "authors": "Authors",
            "year": "Year",
            "venue": "Venue",
            "doi": "DOI",
            "arxiv": "arXiv",
        }
    )

    body_rows = []
    for fld, in_val, src_val, state in rows:
        state_cls = f"state-{_esc(state)}"
        label = field_labels.get(fld, fld)
        body_rows.append(
            f'<tr class="{state_cls}">'
            f"<td><strong>{_esc(label)}</strong></td>"
            f"<td>{_esc(_fmt_cell(in_val, lang))}</td>"
            f"<td>{_esc(_fmt_cell(src_val, lang))}</td>"
            f"<td>{_esc(_check_state_label(state, lang))}</td>"
            "</tr>"
        )

    return (
        '<table class="diff-table">'
        f"<thead><tr><th>{th_field}</th><th>{th_in}</th><th>{th_src}</th><th>{th_st}</th></tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table>"
    )


def render_html_report(report: dict[str, Any], *, lang: str = "zh") -> str:
    """Render a complete, self-contained single-file HTML report."""
    lang = normalize_lang(lang or report.get("lang"))
    run = report.get("run") or {}
    coverage = report.get("coverage") or {}
    references = _sorted_references(list(report.get("references") or []))
    diagnostics = list(report.get("diagnostics") or [])
    raw_sf = report.get("source_failures")
    source_failures = (
        list(raw_sf.get("items") or [])
        if isinstance(raw_sf, dict)
        else list(raw_sf or [])
    )

    risk_counts: dict[str, int] = {lvl: 0 for lvl in RISK_LEVELS}
    for ref in references:
        risk_counts[_risk_level(ref)] = risk_counts.get(_risk_level(ref), 0) + 1

    status_counts: dict[str, int] = {st: 0 for st in ENTRY_STATUSES}
    for ref in references:
        st = str(ref.get("status") or "UNVERIFIED")
        status_counts[st] = status_counts.get(st, 0) + 1

    title_text = t("report.title", lang=lang)
    all_label = "全部条目" if lang == "zh" else "All Entries"
    search_ph = (
        "按引用键、题名、作者、DOI 或年份筛选…"
        if lang == "zh"
        else "Filter by key, title, author, DOI, or year…"
    )
    toggle_label = "展开 / 折叠全部" if lang == "zh" else "Expand / Collapse All"

    # Risk filter pills
    pills_html = [
        f'<button type="button" class="filter-pill active" data-risk="all">'
        f'<span class="pill-count">{len(references)}</span>'
        f'<span class="pill-label">{_esc(all_label)}</span>'
        "</button>"
    ]
    for lvl in RISK_LEVELS:
        pills_html.append(
            f'<button type="button" class="filter-pill" data-risk="{_esc(lvl)}">'
            f'<span class="pill-count">{risk_counts.get(lvl, 0)}</span>'
            f'<span class="pill-label">{_esc(risk_label(lvl, lang))}</span>'
            "</button>"
        )

    # Status summary strip
    status_chips = [
        f'<span class="stat-chip">{_esc(status_label(st, lang))}: <strong>{status_counts.get(st, 0)}</strong></span>'
        for st in ENTRY_STATUSES
    ]

    # Reference cards
    cards_html: list[str] = []
    for ref in references:
        lvl = _risk_level(ref)
        status = str(ref.get("status") or "UNVERIFIED")
        key = str(ref.get("key") or "")
        bib_title = str(ref.get("bib_title") or (ref.get("original_fields") or {}).get("title") or "")
        bib_authors = str(ref.get("bib_authors") or (ref.get("original_fields") or {}).get("author") or "")
        bib_year = str(ref.get("bib_year") or (ref.get("original_fields") or {}).get("year") or "")
        bib_doi = str(ref.get("bib_doi") or (ref.get("original_fields") or {}).get("doi") or "")
        search_blob = " ".join(part for part in (key, bib_title, bib_authors, bib_year, bib_doi) if part)

        open_attr = " open" if lvl in {"high", "medium"} or ref.get("retracted") else ""
        badges = [
            f'<span class="badge badge-{_esc(lvl)}">{_esc(risk_label(lvl, lang))}</span>',
            f'<span class="badge badge-status">{_esc(status_label(status, lang))}</span>',
        ]
        if ref.get("retracted"):
            retract_tag = "已撤稿" if lang == "zh" else "RETRACTED"
            badges.insert(0, f'<span class="badge badge-retracted">{_esc(retract_tag)}</span>')
        if ref.get("acknowledged"):
            ack_tag = "已人工确认" if lang == "zh" else "Reviewed"
            badges.append(f'<span class="badge badge-ack">{_esc(ack_tag)}</span>')

        body_parts: list[str] = []
        if ref.get("retracted"):
            body_parts.append(
                f'<div class="retracted-alert">{_esc(t("report.retracted_warning", lang=lang))}</div>'
            )

        meta_items: list[str] = []
        src_name = ref.get("source")
        score = ref.get("match_score")
        if src_name:
            score_txt = f"{float(score):.1f}%" if score is not None else "—"
            src_lbl = "来源" if lang == "zh" else "Source"
            match_lbl = "匹配度" if lang == "zh" else "Match"
            meta_items.append(
                f"<span>{_esc(src_lbl)}: <strong>{_esc(src_name)}</strong> ({_esc(match_lbl)} {_esc(score_txt)})</span>"
            )
        ev_url = _safe_http_url(ref.get("evidence_url") or (ref.get("api_data") or {}).get("url"))
        if ev_url:
            link_lbl = "查看来源记录" if lang == "zh" else "Open Source Record"
            meta_items.append(
                f'<a href="{_esc(ev_url)}" target="_blank" rel="noopener noreferrer">{_esc(link_lbl)}</a>'
            )
        api_doi = str((ref.get("api_data") or {}).get("doi") or "").strip()
        if api_doi:
            doi_url = f"https://doi.org/{quote(api_doi, safe='/')}"
            meta_items.append(
                f'<a href="{_esc(doi_url)}" target="_blank" rel="noopener noreferrer">DOI: {_esc(api_doi)}</a>'
            )
        if meta_items:
            body_parts.append(f'<div class="meta-links">{"".join(meta_items)}</div>')

        body_parts.append(_render_diff_table(ref, lang))

        reasons = list((ref.get("hallucination_risk") or {}).get("reasons") or [])
        if reasons:
            r_title = _esc(t("report.reasons", lang=lang))
            r_items = "".join(f"<li>{_esc(r)}</li>" for r in reasons)
            body_parts.append(f"<div><strong>{r_title}:</strong><ul class='reasons-list'>{r_items}</ul></div>")

        issues = list(ref.get("issues") or [])
        if issues:
            i_title = "问题明细" if lang == "zh" else "Issues"
            i_items = "".join(f"<li>{_esc(i)}</li>" for i in issues)
            body_parts.append(f"<div><strong>{_esc(i_title)}:</strong><ul class='issues-list'>{i_items}</ul></div>")

        follow_up = ref.get("follow_up")
        if isinstance(follow_up, dict) and follow_up.get("explanation"):
            fu_lbl = t("report.follow_up", lang=lang)
            fu_out = t(f"followup.{follow_up.get('outcome', 'NEEDS_REVIEW')}", lang=lang)
            body_parts.append(
                f"<p><strong>{_esc(fu_lbl)} ({_esc(fu_out)}):</strong> {_esc(follow_up['explanation'])}</p>"
            )

        cards_html.append(
            f'<details class="ref-card" data-risk="{_esc(lvl)}" data-status="{_esc(status)}" '
            f'data-search="{_esc(search_blob)}"{open_attr}>'
            "<summary>"
            f'<span class="ref-key">{_esc(key)}</span>'
            f'<span class="ref-title">{_esc(bib_title or _fmt_cell(None, lang))}</span>'
            f"{''.join(badges)}"
            "</summary>"
            f'<div class="card-body">{"".join(body_parts)}</div>'
            "</details>"
        )

    if not cards_html:
        cards_html.append(f"<p>{_esc(t('report.no_issues', lang=lang))}</p>")

    dup_html = ""
    duplicates = list(report.get("duplicates") or [])
    if duplicates:
        dup_heading = (
            f"重复引用提示（{len(duplicates)} 组）"
            if lang == "zh"
            else f"Duplicate Citations ({len(duplicates)} group(s))"
        )
        dup_items = []
        for grp in duplicates:
            keys_html = ", ".join(f"<code>{_esc(k)}</code>" for k in (grp.get("keys") or []))
            canon_esc = _esc(grp.get("canonical_key") or "")
            basis_esc = _esc(grp.get("match_basis") or "")
            reason_esc = _esc(grp.get("reason") or "")
            canon_lbl = "建议保留" if lang == "zh" else "Canonical"
            dup_items.append(
                f"<li>{keys_html} <span class=\"badge badge-status\">{basis_esc}</span> "
                f"({canon_lbl}: <code>{canon_esc}</code>) — {reason_esc}</li>"
            )
        dup_html = (
            '<details class="ref-card" data-risk="low">'
            f"<summary><span class=\"ref-title\">{_esc(dup_heading)}</span></summary>"
            f'<div class="card-body"><ul>{"".join(dup_items)}</ul></div>'
            "</details>"
        )

    claim_html = ""
    claim_checks = report.get("claim_checks")
    if isinstance(claim_checks, dict) and claim_checks.get("items"):
        cc_items = claim_checks["items"]
        cc_heading = (
            f"正文论断一致性核查（{len(cc_items)} 处）"
            if lang == "zh"
            else f"Claim Consistency Checks ({len(cc_items)} item(s))"
        )
        cc_disc = _esc(claim_checks.get("disclaimer") or "")
        cc_rows = []
        for item in cc_items:
            cc_rows.append(
                "<tr>"
                f"<td><code>{_esc(item.get('key', ''))}</code></td>"
                f"<td><span class=\"badge badge-status\">{_esc(item.get('verdict', ''))}</span></td>"
                f"<td>{_esc(item.get('claim_quote') or item.get('claim_sentence') or '')}</td>"
                f"<td>{_esc(item.get('abstract_quote') or '')}</td>"
                f"<td>{_esc(item.get('rationale') or '')}</td>"
                "</tr>"
            )
        h_cols = (
            ["引用键", "结论", "正文句", "摘要证据", "说明"]
            if lang == "zh"
            else ["Key", "Verdict", "Claim", "Abstract Evidence", "Rationale"]
        )
        th_cells = "".join(f"<th>{_esc(c)}</th>" for c in h_cols)
        claim_html = (
            '<details class="ref-card" data-risk="low" open>'
            f"<summary><span class=\"ref-title\">{_esc(cc_heading)}</span></summary>"
            '<div class="card-body">'
            f'<div class="disclaimer">{cc_disc}</div>'
            f'<table class="diff-table"><thead><tr>{th_cells}</tr></thead><tbody>{"".join(cc_rows)}</tbody></table>'
            "</div>"
            "</details>"
        )

    diag_html = ""
    if diagnostics or source_failures:
        items = []
        for diag in diagnostics:
            items.append(
                f"<li><code>{_esc(diag.get('code', 'INFO'))}</code>: {_esc(diag.get('message', ''))}</li>"
            )
        for fail in source_failures:
            if isinstance(fail, dict):
                src = fail.get("source") or "source"
                key_tag = f" ({fail['key']})" if fail.get("key") else ""
                cnt_tag = f" ×{fail['count']}" if fail.get("count") else ""
                reason = fail.get("reason") or fail.get("sample_reason") or fail.get("kind") or ""
                items.append(f"<li><code>{_esc(src)}</code>{_esc(key_tag)}{_esc(cnt_tag)}: {_esc(reason)}</li>")
            else:
                items.append(f"<li>{_esc(fail)}</li>")
        diag_html = (
            '<section class="diag-section">'
            f"<h2>{_esc(t('report.diagnostics', lang=lang))}</h2>"
            f"<ul>{''.join(items)}</ul>"
            "</section>"
        )

    checked_n = coverage.get("checked_entries", len(references))
    total_n = coverage.get("bibliography_entries", len(references))
    html_lang = "zh-CN" if lang == "zh" else "en"

    return (
        "<!DOCTYPE html>\n"
        f'<html lang="{html_lang}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(title_text)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<main class="container">\n'
        '<header class="report-header">\n'
        f"  <h1>{_esc(title_text)}</h1>\n"
        '  <div class="meta-row">\n'
        f"    <span>{_esc(t('report.selected_input', lang=lang))}: <strong>{_esc(run.get('selected_input', 'references'))}</strong></span>\n"
        f"    <span>{_esc(t('report.checked_at', lang=lang))}: {_esc(run.get('checked_at', ''))}</span>\n"
        f"    <span>{_esc(t('report.coverage', lang=lang))}: {checked_n} / {total_n}</span>\n"
        f"    <span>{_esc(t('report.tool_version', lang=lang))}: {_esc(run.get('tool_version', '0.1.0'))}</span>\n"
        "  </div>\n"
        f'  <div class="disclaimer">{_esc(t("report.disclaimer", lang=lang))}</div>\n'
        "</header>\n"
        f'<section class="triage-grid" aria-label="{_esc(t("report.risk_overview", lang=lang))}">\n'
        f"  {''.join(pills_html)}\n"
        "</section>\n"
        f'<div class="summary-strip">{"".join(status_chips)}</div>\n'
        '<div class="toolbar">\n'
        f'  <input id="cg-search" type="search" placeholder="{_esc(search_ph)}" aria-label="{_esc(search_ph)}">\n'
        f'  <button id="cg-toggle-all" type="button">{_esc(toggle_label)}</button>\n'
        "</div>\n"
        '<section id="cg-cards">\n'
        f"  {''.join(cards_html)}\n"
        "</section>\n"
        f"{dup_html}\n"
        f"{claim_html}\n"
        f"{diag_html}\n"
        "</main>\n"
        f"<script>{_SCRIPT}</script>\n"
        "</body>\n"
        "</html>\n"
    )


__all__ = ["render_html_report"]
