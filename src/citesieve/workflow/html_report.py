"""Self-contained single-file HTML report renderer (zero external CDN dependencies)."""

from __future__ import annotations

import html
from typing import Any
from urllib.parse import quote, urlsplit

from citesieve import core
from citesieve.core.submitted_links import visible_submitted_links
from citesieve.i18n import normalize_lang, risk_label, status_label, t
from citesieve.models import ENTRY_STATUSES, RISK_LEVELS, RISK_ORDER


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
    if parsed.scheme in {"http", "https"} and parsed.hostname and not (parsed.username or parsed.password):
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

.ref-card, .appendix-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 4px solid var(--border);
  border-radius: 10px;
  margin-bottom: 12px;
  overflow: hidden;
}
.appendix-card { border-left-color: var(--accent); }
.ref-card[data-risk="high"] { border-left-color: var(--high); }
.ref-card[data-risk="medium"] { border-left-color: var(--medium); }
.ref-card[data-risk="low"] { border-left-color: var(--low); }
.ref-card[data-risk="unknown"] { border-left-color: var(--unknown); }
.ref-card[data-risk="none"] { border-left-color: var(--none); }

.ref-card > summary, .appendix-card > summary {
  list-style: none;
  cursor: pointer;
  padding: 14px 18px;
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: baseline;
}
.ref-card > summary::-webkit-details-marker,
.appendix-card > summary::-webkit-details-marker { display: none; }
.patch-snippet-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin: 12px 0 6px;
}
.copy-bib-btn {
  padding: 5px 10px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  color: var(--ink);
  cursor: pointer;
  font-size: 12.5px;
  white-space: nowrap;
}
.copy-bib-btn:hover { border-color: var(--accent); color: var(--accent); }
pre.patch-snippet {
  margin: 0;
  padding: 12px 14px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.5;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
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
.locator-evidence { overflow-wrap: anywhere; }
.locator-evidence ul { list-style: none; padding: 0; }
.locator-evidence li { padding: 12px; background: var(--surface-alt); border-radius: 8px; }
.locator-evidence a { color: var(--accent); }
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

  Array.prototype.slice.call(document.querySelectorAll(".copy-bib-btn")).forEach(function (btn) {
    btn.addEventListener("click", function () {
      var targetId = btn.getAttribute("data-copy-target");
      var el = targetId ? document.getElementById(targetId) : null;
      if (!el) return;
      var orig = btn.textContent;
      var copied = btn.getAttribute("data-copied-label") || "Copied";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(el.textContent || "").then(function () {
          btn.textContent = copied;
          setTimeout(function () { btn.textContent = orig; }, 1500);
        });
      }
    });
  });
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


def matching_source_label(record: dict[str, Any], lang: str) -> str:
    if record.get("metadata_route") == "dblp_via_openreview":
        return "DBLP（经 OpenReview）" if lang == "zh" else "DBLP via OpenReview"
    source = str(record.get("source") or "")
    return {
        "crossref": "Crossref", "openreview": "OpenReview", "openreview_title": "OpenReview", "dblp": "DBLP",
    }.get(source, source)


def rejected_candidates(ref: dict[str, Any]) -> list[dict[str, Any]]:
    unresolved = not ref.get("api_data") and ref.get("status") in {"UNVERIFIED", "NOT_FOUND"}
    return [
        item for item in ref.get("candidates") or []
        if isinstance(item, dict) and (
            item.get("selection") == "rejected_year_author_conflict"
            or (
                unresolved and item.get("selection") == "rejected_identity"
                and isinstance(item.get("title_similarity"), (int, float))
                and item["title_similarity"] >= 90
            )
        )
    ]


def rejected_candidate_text(record: dict[str, Any], lang: str) -> list[str]:
    authors = record.get("authors") or []
    return [
        str(value) for value in (
            matching_source_label(record, lang), record.get("title"), record.get("year"),
            ", ".join(map(str, authors)) if isinstance(authors, list) else authors,
            f"DOI: {record['doi']}" if record.get("doi") else "",
        ) if value
    ]


def is_original_visible(ref: dict[str, Any]) -> bool:
    return bool(ref.get("raw_reference") and (
        ref.get("manual_only") or ref.get("extraction_review_required") or ref.get("locator_lookup")
    ))


def _render_rejected_candidates(ref: dict[str, Any], lang: str) -> str:
    records = rejected_candidates(ref)
    if not records:
        return ""
    heading = "已排除候选（待人工核实）" if lang == "zh" else "Rejected candidates (manual verification required)"
    rows = "".join(
        f"<li>{' · '.join(_esc(part) for part in rejected_candidate_text(record, lang))}</li>"
        for record in records
    )
    return f"<div><strong>{heading}</strong><ul>{rows}</ul></div>"


def _render_matching_records(ref: dict[str, Any], lang: str) -> str:
    records = ref.get("corroborating_records") or []
    if not records:
        return ""
    rows: list[str] = []
    for record in records:
        source = matching_source_label(record, lang)
        parts = [_esc(_fmt_cell(record.get("title"), lang))]
        for field in ("year", "venue"):
            if record.get(field):
                parts.append(_esc(record[field]))
        if record.get("doi"):
            doi = str(record["doi"])
            doi_url = f"https://doi.org/{quote(doi, safe='/')}"
            parts.append(f'<a href="{_esc(doi_url)}" target="_blank" rel="noopener noreferrer">DOI: {_esc(doi)}</a>')
        if record.get("arxiv_id"):
            parts.append(f"arXiv: {_esc(record['arxiv_id'])}")
        url = _safe_http_url(record.get("url"))
        if url:
            label = "查看来源记录" if lang == "zh" else "Open Source Record"
            parts.append(f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{_esc(label)}</a>')
        rows.append(f"<li><strong>{_esc(source)}</strong> — {' · '.join(parts)}</li>")
    title = "多来源一致" if lang == "zh" else "Matching records"
    return f"<div><strong>{title}</strong><ul>{''.join(rows)}</ul></div>"


def locator_state_label(state: Any, lang: str) -> str:
    labels = {
        "candidate": ("待确认候选", "Candidate for review"),
        "conflict": ("候选存在冲突", "Conflicting candidate"),
        "ambiguous": ("存在多个候选", "Multiple candidates"),
        "empty": ("未找到候选", "No candidates found"),
        "failed": ("查询失败", "Lookup failed"),
    }
    return labels.get(state, ("待人工确认", "Manual review required"))[0 if lang == "zh" else 1]


def locator_fields(record: dict[str, Any], lang: str) -> list[tuple[str, str]]:
    labels = {
        "title": ("题名", "Title"), "authors": ("作者", "Authors"),
        "venue": ("期刊", "Journal"), "volume": ("卷号", "Volume"),
        "pages": ("页码", "Pages"), "article_number": ("文章号", "Article number"),
        "first_page": ("首页", "First page"), "year": ("年份", "Year"),
        "doi": ("DOI", "DOI"), "conflicts": ("冲突项", "Conflicts"),
        "retracted": ("撤稿", "Retraction"),
    }
    idx = 0 if lang == "zh" else 1
    values = dict(record)
    values["venue"] = record.get("venue") or record.get("journal") or record.get("booktitle")
    values["authors"] = record.get("authors") or record.get("author")
    if values.get("first_page") in (values.get("pages"), values.get("article_number")):
        values.pop("first_page", None)
    if record.get("conflicts"):
        conflict_labels = {
            **labels, "journal": labels["venue"], "author": labels["authors"],
            "source": ("来源", "Source"), "type": ("文献类型", "Record type"),
            "metadata": ("元数据", "Metadata"),
        }
        values["conflicts"] = ", ".join(
            conflict_labels[code][idx] if code in conflict_labels else str(code) for code in record["conflicts"]
        )
    if record.get("retracted"):
        values["retracted"] = "已撤稿" if lang == "zh" else "Retracted"
    fields = []
    for field, label in labels.items():
        value = values.get(field)
        if value:
            if isinstance(value, list):
                value = ", ".join(str(item) for item in value)
            fields.append((label[idx], str(value)))
    return fields


def _render_locator_lookup(ref: dict[str, Any], lang: str) -> str:
    lookup = ref.get("locator_lookup")
    if not isinstance(lookup, dict):
        return ""
    heading = "卷页定位候选" if lang == "zh" else "Volume and page lookup candidates"
    instruction = "原始引用缺少题名，请根据卷页等信息人工确认候选。" if lang == "zh" else "The submitted citation lacks a title. Compare candidates manually using the volume and page details."
    if lookup.get("state") == "failed" and lookup.get("records"):
        instruction = "本次检索失败，以下为上次的候选。" if lang == "zh" else "Lookup failed. Showing previous candidates."
    input_label = "原始引用" if lang == "zh" else "Submitted citation"
    original = " · ".join(f"{_esc(label)}: {_esc(value)}" for label, value in locator_fields(ref.get("original_fields") or {}, lang))
    rows = []
    for record in lookup.get("records") or []:
        parts = [f"{_esc(label)}: {_esc(value)}" for label, value in locator_fields(record, lang)]
        url = _safe_http_url(record.get("url"))
        if url:
            link_label = "查看来源记录" if lang == "zh" else "Open Source Record"
            parts.append(f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{link_label}</a>')
        rows.append(f"<li>{' · '.join(parts)}</li>")
    record_list = f"<ul>{''.join(rows)}</ul>" if rows else ""
    return (f'<div class="locator-evidence"><strong>{heading}</strong> — {_esc(locator_state_label(lookup.get("state"), lang))}'
            f"<p>{instruction}</p><p><strong>{input_label}:</strong> {original}</p>{record_list}</div>")


def submitted_resource_review(resource: dict[str, Any], lang: str) -> tuple[list[tuple[str, str]], str]:
    """Describe declared resource identifiers and manual review steps in both locales."""
    labels = {
        "github_repository": ("仓库标识", "Repository identifier"),
        "huggingface_model": ("模型标识", "Model identifier"),
        "huggingface_dataset": ("数据集标识", "Dataset identifier"),
        "nvd_cve": ("CVE 编号", "CVE identifier"),
    }
    instructions = {
        "github_repository": (
            "打开仓库核对 Releases、Tags 或提交记录中的所引版本，并检查 CITATION.cff 或 README 中的推荐引用。",
            "Check the cited release, tag or commit in the repository and compare the recommended citation in CITATION.cff or README.",
        ),
        "huggingface_model": (
            "打开模型卡核对所有者、模型名称、具体修订版本、许可证和推荐引用。",
            "Check the model card for its owner, model name, specific revision, license and recommended citation.",
        ),
        "huggingface_dataset": (
            "打开数据集卡核对所有者、数据集名称、具体修订版本、许可证和推荐引用。",
            "Check the dataset card for its owner, dataset name, specific revision, license and recommended citation.",
        ),
        "nvd_cve": (
            "核对 NVD 中的 CVE 编号、公开日期、记录状态以及受影响产品及版本。",
            "Compare the CVE identifier, publication date, record status and affected products and versions in NVD.",
        ),
    }
    revision_labels = {
        "tag": ("原文链接中的标签", "Tag in submitted URL"),
        "commit": ("原文链接中的提交", "Commit in submitted URL"),
        "ref": ("原文链接中的修订引用", "Revision ref in submitted URL"),
    }
    idx = 0 if lang == "zh" else 1
    kind = resource["kind"]
    fields = [(labels[kind][idx], resource["identifier"])]
    if resource.get("revision"):
        fields.append((revision_labels[resource["revision_kind"]][idx], resource["revision"]))
    if resource.get("declared_version"):
        fields.append((("原文声明版本", "Declared version")[idx], resource["declared_version"]))
    if kind != "nvd_cve" and not (resource.get("revision") or resource.get("declared_version")):
        fields.append((("版本", "Version")[idx], ("原文未明确声明", "Not explicitly declared")[idx]))
    return fields, instructions[kind][idx]


def _render_submitted_links(ref: dict[str, Any], lang: str) -> str:
    links = visible_submitted_links(ref)
    if not links:
        return ""
    heading = "原文声明链接（未核实）" if lang == "zh" else "Submitted links (unverified)"
    rows = []
    for link in links:
        field = _esc(link["field"])
        url = _esc(link["url"])
        parts = [f'{field}: <a href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>']
        if link.get("resource"):
            fields, guidance = submitted_resource_review(link["resource"], lang)
            parts.append("<div>" + " · ".join(f"{_esc(label)}: {_esc(value)}" for label, value in fields) + "</div>")
            parts.append(f"<p>{_esc(guidance)}</p>")
        rows.append(f"<li>{''.join(parts)}</li>")
    return f"<div><strong>{heading}</strong><ul>{''.join(rows)}</ul></div>"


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
        lookup = ref.get("locator_lookup") or {}
        fields = ref.get("resolved_fields") or ref.get("original_fields") or {}
        if lookup and not bib_title:
            bib_title = " · ".join(str(fields[k]) for k in ("journal", "volume", "pages") if fields.get(k))
        bib_authors = str(ref.get("bib_authors") or (ref.get("original_fields") or {}).get("author") or "")
        bib_year = str(ref.get("bib_year") or (ref.get("original_fields") or {}).get("year") or "")
        bib_doi = str(ref.get("bib_doi") or (ref.get("original_fields") or {}).get("doi") or "")
        search_blob = " ".join(part for part in (key, bib_title, bib_authors, bib_year, bib_doi) if part)

        for candidate in lookup.get("records", []):
            search_blob += " " + " ".join(str(candidate.get(k) or "") for k in ("title", "doi", "first_page"))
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
        if ref.get("manual_only"):
            instruction = "此条目需人工核实。" if lang == "zh" else "This entry requires manual verification."
            body_parts.append(f"<p>{instruction}</p>")
        if is_original_visible(ref):
            label = "原始引用" if lang == "zh" else "Original reference"
            body_parts.append(f"<div><strong>{label}</strong><p>{_esc(ref['raw_reference'])}</p></div>")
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

        if not lookup.get("records"):
            body_parts.append(_render_diff_table(ref, lang))
        matching = _render_matching_records(ref, lang)
        if matching:
            body_parts.append(matching)
        locator = _render_locator_lookup(ref, lang)
        if locator:
            body_parts.append(locator)
        submitted = _render_submitted_links(ref, lang)
        if submitted:
            body_parts.append(submitted)
        rejected = _render_rejected_candidates(ref, lang)
        if rejected:
            body_parts.append(rejected)

        reasons = list((ref.get("hallucination_risk") or {}).get("reasons") or [])
        if reasons:
            r_title = _esc(t("report.reasons", lang=lang))
            r_items = "".join(f"<li>{_esc(r)}</li>" for r in reasons)
            body_parts.append(f"<div><strong>{r_title}:</strong><ul class='reasons-list'>{r_items}</ul></div>")

        issues = list(ref.get("issues") or [])
        if ref.get("locator_lookup"):
            issues = [issue for issue in issues if issue not in reasons]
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
            '<details class="appendix-card">'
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
            '<details class="appendix-card" open>'
            f"<summary><span class=\"ref-title\">{_esc(cc_heading)}</span></summary>"
            '<div class="card-body">'
            f'<div class="disclaimer">{cc_disc}</div>'
            f'<table class="diff-table"><thead><tr>{th_cells}</tr></thead><tbody>{"".join(cc_rows)}</tbody></table>'
            "</div>"
            "</details>"
        )

    fixes_html = ""
    try:
        plan = core.build_review_plan(report, lang=lang)
    except Exception:
        plan = {}
    rec_rows: list[tuple[str, str, str, str, str]] = []
    recs_by_key: dict[str, dict[str, str]] = {}
    for item in list(plan.get("items") or []) + list(plan.get("partial_appendix") or []):
        item_key = str(item.get("key") or "")
        if not item_key:
            continue
        item_recs = list(item.get("recommendations") or [])
        if item_recs:
            for rec in item_recs:
                fld = str(rec.get("field") or "").strip()
                to_val = str(rec.get("to") or "").strip()
                if not fld or not to_val:
                    continue
                from_val = str(rec.get("from") or "")
                reason = str(rec.get("reason") or "")
                rec_rows.append((item_key, fld, from_val, to_val, reason))
                recs_by_key.setdefault(item_key, {})[fld] = to_val
        else:
            usable_opts = [
                opt for opt in (item.get("options") or [])
                if isinstance(opt, dict) and not opt.get("blocked_reasons")
            ]
            if len(usable_opts) == 1:
                opt = usable_opts[0]
                opt_fields = opt.get("fields") or {}
                orig_f = item.get("original_fields") or {}
                label = str(opt.get("label") or opt.get("source") or "")
                for fld in ("year", "doi", "eprint", "title", "author"):
                    to_val = str(opt_fields.get(fld) or "").strip()
                    from_val = str(orig_f.get(fld) or "").strip()
                    if to_val and to_val != from_val:
                        rec_rows.append((item_key, fld, from_val, to_val, label))
                        recs_by_key.setdefault(item_key, {})[fld] = to_val
    if rec_rows:
        ref_by_key = {str(r.get("key") or ""): r for r in references}
        bib_blocks: list[str] = []
        for item_key, field_updates in recs_by_key.items():
            ref_obj = ref_by_key.get(item_key) or {}
            orig_fields = dict(ref_obj.get("original_fields") or {})
            merged = {
                k: str(v).strip()
                for k, v in orig_fields.items()
                if not str(k).startswith("_") and str(k) not in {"ID", "ENTRYTYPE"} and str(v or "").strip()
            }
            merged.update(field_updates)
            etype = str(
                field_updates.get("ENTRYTYPE") or orig_fields.get("ENTRYTYPE") or "misc"
            ).strip() or "misc"
            merged.pop("ENTRYTYPE", None)
            lines = [f"  {k} = {{{v}}}," for k, v in merged.items() if v]
            block = f"@{etype}{{{item_key},\n" + "\n".join(lines) + "\n}"
            bib_blocks.append(block)
        bib_snippet = "\n\n".join(bib_blocks)
        fix_heading = (
            f"建议修订与 BibTeX 片段（{len(rec_rows)} 处修改）"
            if lang == "zh"
            else f"Suggested Fixes & BibTeX Snippet ({len(rec_rows)} edit(s))"
        )
        copy_lbl = "复制 BibTeX" if lang == "zh" else "Copy BibTeX"
        copied_lbl = "已复制" if lang == "zh" else "Copied"
        snip_lbl = "修订后 BibTeX 预览" if lang == "zh" else "Suggested BibTeX Snippet"
        fix_cols = (
            ["引用键", "字段", "原值", "建议值", "说明"]
            if lang == "zh"
            else ["Key", "Field", "Current", "Suggested", "Reason"]
        )
        fix_th = "".join(f"<th>{_esc(c)}</th>" for c in fix_cols)
        fix_trs = "".join(
            "<tr>"
            f"<td><code>{_esc(k)}</code></td>"
            f"<td><strong>{_esc(f)}</strong></td>"
            f"<td>{_esc(_fmt_cell(frm, lang))}</td>"
            f"<td>{_esc(to)}</td>"
            f"<td>{_esc(rsn)}</td>"
            "</tr>"
            for k, f, frm, to, rsn in rec_rows
        )
        fixes_html = (
            '<details class="appendix-card">'
            f"<summary><span class=\"ref-title\">{_esc(fix_heading)}</span></summary>"
            '<div class="card-body">'
            f'<table class="diff-table"><thead><tr>{fix_th}</tr></thead><tbody>{fix_trs}</tbody></table>'
            '<div class="patch-snippet-head">'
            f"<strong>{_esc(snip_lbl)}</strong>"
            f'<button type="button" class="copy-bib-btn" data-copy-target="cg-suggested-bib" '
            f'data-copied-label="{_esc(copied_lbl)}">{_esc(copy_lbl)}</button>'
            "</div>"
            f'<pre class="patch-snippet" id="cg-suggested-bib">{_esc(bib_snippet)}</pre>'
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
        f"    <span>{_esc(t('report.tool_version', lang=lang))}: {_esc(run.get('tool_version') or '—')}</span>\n"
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
        f"{fixes_html}\n"
        f"{diag_html}\n"
        "</main>\n"
        f"<script>{_SCRIPT}</script>\n"
        "</body>\n"
        "</html>\n"
    )


__all__ = ["render_html_report"]
