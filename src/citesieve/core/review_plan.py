"""Evidence-linked review plan, Markdown checklist, and safe flat CSV export."""

from __future__ import annotations

import copy
import csv
import html
import io
import json
import re
from collections import Counter
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from rapidfuzz import fuzz

from citesieve.core.compare.entry import compare_entry
from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi
from citesieve.core.compare.title import extract_title_numbers, normalize_title
from citesieve.core.names import name_parts, normalize_name, same_person, split_authors
from citesieve.core.risk import assess_risk
from citesieve.i18n import category_label, normalize_lang, risk_label, status_label
from citesieve.models import RISK_ORDER, SCHEMA_VERSION

PUBLICATION_KINDS: frozenset[str] = frozenset(
    {
        "published-print",
        "published-online",
        "published",
        "issued",
        "released",
        "citation_publication_date",
        "citation_date",
        "datePublished",
        "bibtex_year",
    }
)
VERSION_CODES: frozenset[str] = frozenset(
    {
        "ARXIV_VERSION_VARIANT",
        "ARXIV_VERSION_CHOICE",
        "ARXIV_METADATA_CONFLICT",
        "ARXIV_UNVERIFIED",
        "YEAR_DIFFERENCE",
        "CANDIDATE_AMBIGUOUS",
        "INPUT_IDENTIFIER_AMBIGUOUS",
        "SOFTWARE_VERSION_UNSPECIFIED",
        "SOFTWARE_VERSION_MISMATCH",
        "SOFTWARE_CITATION_TARGET_CHOICE",
    }
)
NAME_CODES: frozenset[str] = frozenset(
    {
        "AUTHOR_MISMATCH",
        "AUTHOR_GIVEN_NAME_VARIANT",
        "AUTHOR_ORDER_VARIANT",
        "AUTHOR_SPELLING_VARIANT",
        "AUTHOR_GROUP_UNVERIFIED",
        "AUTHORS_INCOMPLETE",
        "AUTHOR_GIVEN_NAME_MISSING",
        "SOURCE_AUTHOR_ENTRY_MISSING",
        "AUTHOR_ORDER",
    }
)
_COMPANION_TITLE_RE = re.compile(r"^(?:code|data|dataset|supplementary materials?) for\b", re.I)

_ACTIONS: dict[str, dict[str, str]] = {
    "zh": {
        "high_risk": "请优先人工核查原始出处、标识符及撤稿状态；未确认来源前请勿直接替换。",
        "source_required": "补充可定位的官方文献/项目页面或标识符，核对原文提取；现有记录不足以直接替换字段。",
        "source_partial": "来源只支持部分字段；需核查明确署名或出版日期，勿将更新日期当作出版年。",
        "author_review": "对照实际引用版本的完整署名；缩写、名序差异、团队署名或同姓需人工确认。",
        "version_choice": "先确认实际引用的预印本/正式版及具体版本，再统一题名、作者、年份和场所。",
        "missing_year": "审核下列有来源依据的缺失年份建议，确认后补入并重新核查。",
        "format": "审核下列格式规范建议；仅修改列出的字段，其他字段保持原样。",
        "field_review": "对照所列证据逐字段确认；当前不足以自动生成直接替换。",
        "coverage_note": "未提取的场所、页码及版本信息须对照原文；书目匹配不证明正文论断支持。",
        "opt_condition": "需对照实际引用版本确认；未自动应用",
        "opt_formal_condition": "若改引正式版，须先确认并统一 DOI、年份、署名与场所；不能保留未经核实的 arXiv 版本关系",
        "rec_title_spacing": "同一来源的字符和数字序列一致，仅规范空格、词边界及显示大小写",
        "rec_author_spacing": "仅调整已匹配姓氏的空格，保留原作者顺序、缩写和其他姓名",
        "rec_year": "标题与署名匹配的明确来源给出一致出版年，建议补入；仍须对照实际引用版本",
        "blk_unrelated": "只有同名或近似题名，尚不能证明是所指文献",
        "blk_companion": "来源题名标为配套代码、数据或补充材料，不能作为论文版本替换",
        "blk_conflict": "来源元数据自身存在冲突或页面归属不明",
        "blk_software_role": "软件与项目推荐的关联作品需要分别确认，不能直接替换",
        "blk_software_ver": "来源针对不同或未选择的软件版本",
        "blk_doc_ver": "PDF 地址、版本头或指定版本不一致，不能提供替换",
        "blk_no_eid": "缺少逐条证据 ID，不能提供可追溯替换",
        "blk_doi_diff": "候选 DOI 与提交 DOI 不同，不能替换原标识符",
        "blk_arxiv_ver": "已指定具体 arXiv 版本，其他版本不能作为替换",
        "blk_arxiv_diff": "候选与提交 arXiv 编号不同",
    },
    "en": {
        "high_risk": "Manually verify the original source, identifiers, and retraction status before citing or replacing.",
        "source_required": "Locate an authoritative publication/project URL or identifier and check original text; current evidence cannot support replacement.",
        "source_partial": "Source supports only partial fields; confirm explicit authorship or publication year.",
        "author_review": "Verify full authorship against the cited edition; initials, name-order variants, or group credits require confirmation.",
        "version_choice": "Select the cited preprint vs. published edition first, then align title, authors, year, and venue.",
        "missing_year": "Review the evidence-backed year suggestion below before applying and re-checking.",
        "format": "Review the formatting normalization suggestion below; only listed fields change.",
        "field_review": "Compare listed evidence field-by-field; insufficient basis for automatic replacement.",
        "coverage_note": "Unextracted venue, pages, and edition details must be checked against the source; metadata match does not verify claim support.",
        "opt_condition": "Confirm against the cited edition; not auto-applied",
        "opt_formal_condition": "If switching to the published edition, align DOI, year, authors, and venue together.",
        "rec_title_spacing": "Character and numeric sequences match; normalizes whitespace/word boundaries only",
        "rec_author_spacing": "Adjusts matched compound surname spacing while preserving author order and other names",
        "rec_year": "Authoritative source matching title and authors reports a single consistent year",
        "blk_unrelated": "Title similarity alone does not prove identity",
        "blk_companion": "Source appears to be companion code, dataset, or supplementary material",
        "blk_conflict": "Source metadata contains internal conflicts",
        "blk_software_role": "Software and its recommended citation work must be chosen explicitly",
        "blk_software_ver": "Source targets a different or unspecified software version",
        "blk_doc_ver": "PDF URL, version header, and declared arXiv version conflict",
        "blk_no_eid": "Missing per-item evidence ID for traceable amendment",
        "blk_doi_diff": "Candidate DOI differs from submitted DOI",
        "blk_arxiv_ver": "Explicit arXiv version declared; other versions cannot substitute",
        "blk_arxiv_diff": "Candidate arXiv ID differs from submitted arXiv ID",
    },
}


def _act(key: str, lang: str) -> str:
    resolved = normalize_lang(lang)
    return _ACTIONS.get(resolved, _ACTIONS["zh"]).get(key, key)


def review_section(row: dict[str, Any], *, lang: str = "zh") -> str | None:
    """Classify a verification result into 'primary', 'partial', or None (excluded)."""
    codes = {
        str(item.get("code"))
        for item in (row.get("issue_details") or [])
        if isinstance(item, dict) and item.get("code")
    }
    if bool(row.get("retracted")) or "RETRACTED" in codes:
        return "primary"

    follow = row.get("follow_up") or {}
    if follow.get("completed"):
        outcome = str(follow.get("outcome") or "")
        if outcome in {"NEEDS_REVIEW", "UNVERIFIED"}:
            return "primary"
        if outcome == "PARTIALLY_SUPPORTED":
            return "partial"
        risk = row.get("hallucination_risk") or assess_risk(row, lang=lang)
        return "primary" if risk.get("level") in {"high", "medium"} else None

    status = str(row.get("status") or "")
    return "primary" if status in {"ERROR", "NOT_FOUND", "UNVERIFIED", "WARNING"} else None


def _http_url(value: Any) -> str:
    try:
        parsed = urlsplit(str(value or "").strip())
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and not parsed.username
            and not parsed.password
        ):
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
    except (TypeError, ValueError):
        pass
    return ""


def _valid_year(value: Any) -> str:
    text = str(value or "").strip()
    return text if re.fullmatch(r"[1-9]\d{3}", text) else ""


def _record_identity(record: dict[str, Any]) -> str:
    arxiv_id = extract_arxiv_id(record)
    if arxiv_id:
        return "arxiv:" + arxiv_id
    doi = normalize_doi(str(record.get("doi") or record.get("linked_registry_doi") or "")).casefold()
    return "doi:" + doi if doi else "url:" + _http_url(record.get("url"))


def _format_author_field(authors: list[str]) -> str:
    def _wrap(name: str) -> str:
        if re.search(r"\b(team|consortium|collaboration|organization|corporation)\b", name, re.I):
            return "{" + name.strip("{}") + "}"
        return name

    return " and ".join(_wrap(name) for name in authors)


def _document_version_conflict(record: dict[str, Any], declared_id: str) -> bool:
    if record.get("source") not in {"document_pdf", "arxiv_document_cover"}:
        return False
    url_id = extract_arxiv_id({"url": record.get("url", "")})
    header_id = extract_arxiv_id(
        {
            "eprint": record.get("eprint", ""),
            "archiveprefix": record.get("archiveprefix", ""),
        }
    )
    if not url_id or not header_id:
        return False
    return (
        re.sub(r"v\d+$", "", url_id) != re.sub(r"v\d+$", "", header_id)
        or bool(re.search(r"v\d+$", url_id) and url_id != header_id)
        or bool(re.search(r"v\d+$", declared_id) and declared_id != header_id)
    )


def _compare_option(
    entry: dict[str, Any],
    record: dict[str, Any],
    lang: str,
) -> tuple[dict[str, Any], list[str]]:
    data = {**record, "doi": record.get("doi") or record.get("linked_registry_doi") or ""}
    result = compare_entry(
        entry, api_data=data, source=record.get("source"), match_score=100, lang=lang
    )
    pub_dates = record.get("publication_dates") or {}
    matching_dates = [
        kind
        for kind, value in pub_dates.items()
        if kind in PUBLICATION_KINDS
        and _valid_year(str(value)[:4]) == str(entry.get("year") or "").strip()
        and re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", str(value))
    ]
    if matching_dates and result["checks"]["year"]["state"] == "needs_review":
        result = compare_entry(
            entry,
            api_data={**data, "year": entry["year"]},
            source=record.get("source"),
            match_score=100,
            lang=lang,
        )
    return result, matching_dates


def _gather_evidence_items(row: dict[str, Any]) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    if row.get("api_data"):
        evidence.append(
            {
                "record": {
                    **row["api_data"],
                    "source": row.get("source") or row["api_data"].get("source"),
                },
                "evidence_id": row.get("evidence_id", ""),
                "kind": "initial",
            }
        )
    evidence.extend(
        {**item, "kind": "follow_up"} for item in (row.get("follow_up") or {}).get("evidence", [])
    )
    evidence.extend(
        {**item, "evidence_id": row.get("evidence_id", ""), "kind": "arxiv_version"}
        for item in (row.get("arxiv_version_evidence") or [])
    )
    return evidence


def _is_related_record(
    entry: dict[str, Any],
    record: dict[str, Any],
    *,
    authors: list[str],
    valid_authors: bool,
    declared_id: str,
    actual_id: str,
    declared_doi: str,
    actual_doi: str,
) -> bool:
    if declared_id and actual_id:
        if re.sub(r"v\d+$", "", declared_id) == re.sub(r"v\d+$", "", actual_id):
            return True
    if declared_doi and actual_doi == declared_doi:
        return True
    submitted_url = _http_url(entry.get("url"))
    if submitted_url and _http_url(record.get("submitted_url")) == submitted_url:
        return True
    if not valid_authors:
        return False
    shared_author = any(
        same_person(left, right)
        for left in split_authors(str(entry.get("author") or ""))
        for right in authors
    )
    if not shared_author:
        return False
    norm_entry = normalize_title(str(entry.get("title") or ""))
    norm_rec = normalize_title(str(record.get("title") or ""))
    if not norm_entry or not norm_rec:
        return False
    return (
        norm_entry == norm_rec
        or fuzz.token_sort_ratio(norm_entry, norm_rec) >= 94
        or norm_entry.replace(" ", "") == norm_rec.replace(" ", "")
    )


def _option_blocked_reasons(
    entry: dict[str, Any],
    record: dict[str, Any],
    item: dict[str, Any],
    *,
    declared_id: str,
    actual_id: str,
    declared_doi: str,
    actual_doi: str,
    related: bool,
    lang: str,
) -> list[str]:
    blocked: list[str] = []
    if not related:
        blocked.append(_act("blk_unrelated", lang))
    entry_type = str(entry.get("ENTRYTYPE") or "article").casefold()
    if (
        entry_type in {"article", "inproceedings", "misc"}
        and _COMPANION_TITLE_RE.match(str(record.get("title") or ""))
        and not _COMPANION_TITLE_RE.match(str(entry.get("title") or ""))
    ):
        blocked.append(_act("blk_companion", lang))
    if record.get("metadata_conflicts"):
        blocked.append(_act("blk_conflict", lang))
    if record.get("citation_role") in {"preferred_work", "recommended_work", "related_work"}:
        blocked.append(_act("blk_software_role", lang))
    if record.get("software_version") and str(entry.get("version") or "").lstrip("vV") != str(
        record["software_version"]
    ).lstrip("vV"):
        blocked.append(_act("blk_software_ver", lang))
    if _document_version_conflict(record, declared_id):
        blocked.append(_act("blk_doc_ver", lang))
    if not item.get("evidence_id"):
        blocked.append(_act("blk_no_eid", lang))
    if declared_doi and actual_doi and actual_doi != declared_doi:
        blocked.append(_act("blk_doi_diff", lang))
    if declared_id and re.search(r"v\d+$", declared_id) and actual_id != declared_id:
        blocked.append(_act("blk_arxiv_ver", lang))
    if (
        declared_id
        and actual_id
        and re.sub(r"v\d+$", "", declared_id) != re.sub(r"v\d+$", "", actual_id)
    ):
        blocked.append(_act("blk_arxiv_diff", lang))
    return blocked


def _build_option_changes(
    entry: dict[str, Any],
    fields: dict[str, str],
    comparison: dict[str, Any],
    issue_codes: list[str],
    *,
    declared_id: str,
    actual_id: str,
    blocked: list[str],
    lang: str,
) -> tuple[list[dict[str, Any]], str]:
    condition = _act("opt_condition", lang)
    if declared_id and not actual_id:
        return [], _act("opt_formal_condition", lang)
    if blocked:
        return [], condition

    changes: list[dict[str, Any]] = []
    skip_author_codes = {
        "AUTHOR_GIVEN_NAME_VARIANT",
        "AUTHOR_ORDER_VARIANT",
        "AUTHOR_GROUP_UNVERIFIED",
        "SOURCE_AUTHOR_ENTRY_MISSING",
    }
    for field, check_field in (("title", "title"), ("author", "authors"), ("year", "year")):
        value = fields[field]
        state = comparison["checks"][check_field]["state"]
        if not value or state not in {"mismatch", "needs_review", "not_provided"}:
            continue
        if field == "author" and any(code in issue_codes for code in skip_author_codes):
            continue
        changes.append({"field": field, "from": entry.get(field), "to": value})
    if (
        actual_id
        and (not declared_id or not re.search(r"v\d+$", declared_id))
        and re.search(r"v\d+$", actual_id)
    ):
        changes.extend(
            [
                {"field": "eprint", "from": entry.get("eprint"), "to": actual_id},
                {"field": "archiveprefix", "from": entry.get("archiveprefix"), "to": "arXiv"},
            ]
        )
    return changes, condition


def _collect_options(
    row: dict[str, Any],
    entry: dict[str, Any],
    lang: str,
) -> list[dict[str, Any]]:
    options: dict[tuple[Any, ...], dict[str, Any]] = {}
    declared_id = extract_arxiv_id(entry)
    declared_doi = normalize_doi(str(entry.get("doi") or "")).casefold()

    for item in _gather_evidence_items(row):
        record = item.get("record") or {}
        if not isinstance(record.get("title"), str) or not record["title"]:
            continue
        record = {
            **record,
            "source": record.get("source") or row.get("source") or "retained_evidence",
        }
        actual_id = extract_arxiv_id(record)
        actual_doi = normalize_doi(
            str(record.get("doi") or record.get("linked_registry_doi") or "")
        ).casefold()
        authors = record.get("authors") or []
        valid_authors = isinstance(authors, list) and all(
            isinstance(a, str) and normalize_name(a) for a in authors
        )
        related = _is_related_record(
            entry,
            record,
            authors=authors if valid_authors else [],
            valid_authors=valid_authors,
            declared_id=declared_id,
            actual_id=actual_id,
            declared_doi=declared_doi,
            actual_doi=actual_doi,
        )
        comparison, matching_dates = _compare_option(entry, record, lang)
        blocked = _option_blocked_reasons(
            entry,
            record,
            item,
            declared_id=declared_id,
            actual_id=actual_id,
            declared_doi=declared_doi,
            actual_doi=actual_doi,
            related=related,
            lang=lang,
        )
        source_url = _http_url(record.get("url")) or (
            f"https://doi.org/{actual_doi}" if actual_doi else ""
        )
        dedup_key = (
            _record_identity(record),
            normalize_title(record["title"]),
            _valid_year(record.get("year")),
            tuple((name_parts(a)[0], tuple(name_parts(a)[1])) for a in authors)
            if valid_authors
            else json.dumps(authors, ensure_ascii=False, sort_keys=True),
        )
        if dedup_key in options:
            existing = options[dedup_key]
            eid = item.get("evidence_id", "")
            if eid and eid not in existing["evidence_ids"]:
                existing["evidence_ids"].append(eid)
            if source_url and source_url not in existing["source_urls"]:
                existing["source_urls"].append(source_url)
            existing["blocked_reasons"] = list(dict.fromkeys(existing["blocked_reasons"] + blocked))
            if existing["blocked_reasons"]:
                existing["changes"] = []
            existing["publication_date_evidence"].append(
                {"evidence_id": eid, "dates": copy.deepcopy(record.get("publication_dates", {}))}
            )
            continue

        label = (
            f"arXiv {actual_id}"
            if actual_id
            else f"DOI {actual_doi}"
            if actual_doi
            else str(record.get("source") or "source")
        )
        fields = {
            "title": record["title"],
            "author": _format_author_field(authors) if valid_authors else "",
            "year": _valid_year(record.get("year")),
            "doi": actual_doi,
            "eprint": actual_id,
            "venue": str(record.get("venue") or ""),
        }
        issue_codes = [issue["code"] for issue in comparison["issue_details"]]
        changes, condition = _build_option_changes(
            entry,
            fields,
            comparison,
            issue_codes,
            declared_id=declared_id,
            actual_id=actual_id,
            blocked=blocked,
            lang=lang,
        )
        options[dedup_key] = {
            "option_id": f"option-{len(options) + 1}",
            "identity": _record_identity(record),
            "label": label,
            "fields": fields,
            "authors": copy.deepcopy(authors),
            "authors_complete_in_record": bool(valid_authors and authors),
            "evidence_ids": [item["evidence_id"]] if item.get("evidence_id") else [],
            "source_urls": [source_url] if source_url else [],
            "comparison_status": comparison["status"],
            "checks": comparison["checks"],
            "issue_codes": issue_codes,
            "publication_dates": copy.deepcopy(record.get("publication_dates", {})),
            "publication_date_evidence": [
                {
                    "evidence_id": item.get("evidence_id", ""),
                    "dates": copy.deepcopy(record.get("publication_dates", {})),
                }
            ],
            "matching_publication_dates": matching_dates,
            "blocked_reasons": blocked,
            "changes": changes,
            "condition": condition,
        }
    return list(options.values())


def _spacing_author_suggestions(
    entry: dict[str, Any],
    options: list[dict[str, Any]],
) -> dict[str, list[str]]:
    suggestions: dict[str, list[str]] = {}
    for option in options:
        if option["blocked_reasons"] or "AUTHOR_SPACING_VARIANT" not in option["issue_codes"]:
            continue
        declared_names = split_authors(str(entry.get("author") or ""))
        changed = False
        for index, declared in enumerate(declared_names):
            corrected = declared
            family = name_parts(declared)[0]
            for actual in option["authors"]:
                if not same_person(declared, actual):
                    continue
                words = actual.split()
                for start in range(len(words)):
                    for end in range(start + 2, len(words) + 1):
                        shown = " ".join(words[start:end]).strip(",{}")
                        if (
                            normalize_name(shown).replace(" ", "") == family.replace(" ", "")
                            and normalize_name(shown) != family
                        ):
                            for word in declared.split():
                                raw = word.strip(",{}")
                                if normalize_name(raw) == family:
                                    corrected = re.sub(
                                        r"(?<!\w)" + re.escape(raw) + r"(?!\w)",
                                        lambda _, s=shown: s,
                                        corrected,
                                    )
            declared_names[index] = corrected
            changed |= corrected != declared
        if changed:
            value = " and ".join(declared_names)
            suggestions.setdefault(value, []).extend(option["evidence_ids"])
    return suggestions


def _build_recommendations(
    entry: dict[str, Any],
    usable: list[dict[str, Any]],
    codes: set[str],
    lang: str,
) -> list[dict[str, Any]]:
    recommendations: list[dict[str, Any]] = []

    def add_rec(field: str, value: str, reason: str, selected: list[dict[str, Any]]) -> None:
        recommendations.append(
            {
                "field": field,
                "from": entry.get(field),
                "to": value,
                "reason": reason,
                "evidence_ids": list(
                    dict.fromkeys(eid for opt in selected for eid in opt["evidence_ids"] if eid)
                ),
                "source_urls": list(
                    dict.fromkeys(url for opt in selected for url in opt["source_urls"])
                ),
                "requires_review": True,
                "applied": False,
            }
        )

    protected = bool(
        codes
        & (
            VERSION_CODES
            | NAME_CODES
            | {"DOI_MISMATCH", "RETRACTED", "SOURCE_METADATA_CONFLICT", "SOURCE_VERSION_CONFLICT"}
        )
    )
    if "TITLE_SPACING_VARIANT" in codes and not protected:
        variants: dict[str, list[dict[str, Any]]] = {}
        entry_title = str(entry.get("title") or "")
        for opt in usable:
            value = opt["fields"]["title"]
            if (
                opt["checks"]["authors"]["state"] == "matched"
                and opt["checks"]["year"]["state"] == "matched"
                and normalize_title(value).replace(" ", "")
                == normalize_title(entry_title).replace(" ", "")
                and extract_title_numbers(value) == extract_title_numbers(entry_title)
            ):
                variants.setdefault(normalize_title(value), []).append(opt)
        if len(variants) == 1:
            selected = next(iter(variants.values()))
            add_rec("title", selected[0]["fields"]["title"], _act("rec_title_spacing", lang), selected)

    if "AUTHOR_SPACING_VARIANT" in codes and not protected:
        author_variants = _spacing_author_suggestions(entry, usable)
        if len(author_variants) == 1:
            value = next(iter(author_variants))
            add_rec(
                "author",
                value,
                _act("rec_author_spacing", lang),
                [o for o in usable if "AUTHOR_SPACING_VARIANT" in o["issue_codes"]],
            )

    if "INPUT_YEAR_MISSING" in codes and not (codes & (VERSION_CODES | NAME_CODES)):
        reliable = [
            o
            for o in usable
            if o["checks"]["title"]["state"] == "matched"
            and o["checks"]["authors"]["state"] == "matched"
            and o["fields"]["year"]
        ]
        years = {o["fields"]["year"] for o in reliable}
        if len(years) == 1:
            add_rec("year", next(iter(years)), _act("rec_year", lang), reliable)
    return recommendations


def _classify_item_category(
    risk_level: str,
    usable: list[dict[str, Any]],
    codes: set[str],
    recommendations: list[dict[str, Any]],
    lang: str,
) -> tuple[str, str]:
    if risk_level == "high":
        return "high_risk", _act("high_risk", lang)
    if not usable:
        return "source_required", _act("source_required", lang)
    if codes & NAME_CODES:
        return "author_review", _act("author_review", lang)
    if codes & VERSION_CODES:
        return "version_choice", _act("version_choice", lang)
    if recommendations and all(change["field"] == "year" for change in recommendations):
        return "missing_year", _act("missing_year", lang)
    if recommendations:
        return "format", _act("format", lang)
    if codes & {"SOURCE_AUTHORS_MISSING", "SOURCE_YEAR_MISSING", "SOURCE_AUTHOR_ENTRY_MISSING"}:
        return "source_required", _act("source_partial", lang)
    return "field_review", _act("field_review", lang)


def _make_plan_item(
    row: dict[str, Any],
    paper: str,
    section: str,
    lang: str,
) -> dict[str, Any]:
    original = copy.deepcopy(row.get("original_fields") or {})
    entry = copy.deepcopy(row.get("resolved_fields") or original) or {
        "ID": row.get("key", "unknown"),
        "title": row.get("bib_title", ""),
        "author": row.get("bib_authors", ""),
        "year": row.get("bib_year", ""),
        "doi": row.get("bib_doi", ""),
    }
    entry.setdefault("ID", row.get("key", "unknown"))

    risk = row.get("hallucination_risk") or assess_risk(row, lang=lang)
    risk_level = str(risk.get("level") or "unknown")
    follow = row.get("follow_up") or {}
    initial_codes = {
        str(issue["code"])
        for issue in (row.get("issue_details") or [])
        if isinstance(issue, dict) and issue.get("code")
    }
    codes = set(follow.get("remaining_issue_codes", [])) | initial_codes
    options = _collect_options(row, entry, lang)
    usable = [option for option in options if not option["blocked_reasons"]]
    recommendations = _build_recommendations(entry, usable, codes, lang)
    category, action = _classify_item_category(risk_level, usable, codes, recommendations, lang)

    return {
        "key": str(row.get("key") or "unknown"),
        "paper": paper,
        "section": section,
        "title": str(entry.get("title") or row.get("bib_title") or ""),
        "risk_level": risk_level,
        "risk_label": risk_label(risk_level, lang),
        "risk_reasons": list(risk.get("reasons") or []),
        "initial_status": str(row.get("status") or ""),
        "follow_up_status": follow.get("outcome"),
        "original_fields": original,
        "effective_fields": entry,
        "raw_reference": str(row.get("raw_reference") or ""),
        "source_page": row.get("source_page"),
        "source_file": row.get("source_file"),
        "category": category,
        "category_label": category_label(category, lang=lang),
        "action": action,
        "issue_codes": sorted(codes),
        "initial_issue_codes": sorted(initial_codes),
        "remaining_issue_codes": sorted(set(follow.get("remaining_issue_codes", []))),
        "recommendations": recommendations,
        "options": options,
        "requires_review": True,
        "applied": False,
        "coverage_note": _act("coverage_note", lang),
    }


def _plan_sort_key(item: dict[str, Any]) -> tuple[int, str]:
    return (RISK_ORDER.get(str(item.get("risk_level") or ""), 99), str(item.get("key") or ""))


def build_review_plan(report: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]:
    """Build a risk-sorted, evidence-linked review plan including NOT_FOUND & UNVERIFIED entries."""
    resolved_lang = normalize_lang(lang)
    primary: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    paper = str((report.get("run") or {}).get("selected_input") or "references")
    references = report.get("references") or []

    for row in references:
        section = review_section(row, lang=resolved_lang)
        if section == "primary":
            primary.append(_make_plan_item(row, paper, section, resolved_lang))
        elif section == "partial":
            partial.append(_make_plan_item(row, paper, section, resolved_lang))

    primary.sort(key=_plan_sort_key)
    partial.sort(key=_plan_sort_key)

    return {
        "schema_version": SCHEMA_VERSION,
        "lang": resolved_lang,
        "paper": paper,
        "scope": "bibliography_metadata_amendment_drafts",
        "source_checked_at": (report.get("run") or {}).get("checked_at"),
        "input_complete": bool((report.get("coverage") or {}).get("input_complete", False)),
        "source_run_completed": bool((report.get("run") or {}).get("completed", False)),
        "claim_support_checked": False,
        "input_changed": False,
        "applied": False,
        "summary": {
            "primary": len(primary),
            "partial_appendix": len(partial),
            "recommended_fields": sum(len(item["recommendations"]) for item in primary + partial),
            "categories": dict(Counter(item["category"] for item in primary)),
            "risk_counts": dict(Counter(item["risk_level"] for item in primary)),
            "excluded": len(references) - len(primary) - len(partial),
        },
        "items": primary,
        "partial_appendix": partial,
    }


def _md_escape(value: Any, empty_label: str) -> str:
    text = empty_label if value is None or value == "" else str(value)
    return html.escape(text, quote=False).replace("|", "\\|").replace("\n", " ")


def _render_md_item(item: dict[str, Any], *, is_en: bool, resolved_lang: str, empty: str) -> list[str]:
    key = _md_escape(item.get("key"), empty)
    title = _md_escape(item.get("title"), empty)
    risk_lbl = _md_escape(risk_label(item.get("risk_level") or "unknown", resolved_lang), empty)
    cat_lbl = _md_escape(item.get("category_label") or item.get("category"), empty)
    st_lbl = status_label(str(item.get("initial_status") or ""), lang=resolved_lang)
    lines = [f"### `{key}` · {title}", ""]
    if is_en:
        lines.append(f"- **Risk**: {risk_lbl} | **Status**: {st_lbl} | **Category**: {cat_lbl}")
    else:
        lines.append(f"- **风险**：{risk_lbl} | **状态**：{st_lbl} | **分类**：{cat_lbl}")
    if item.get("risk_reasons"):
        sep = "; " if is_en else "；"
        prefix = "- **Reasons**: " if is_en else "- **判定依据**："
        lines.append(prefix + _md_escape(sep.join(item["risk_reasons"]), empty))
    lines += ["", str(item.get("action") or ""), ""]

    eff = item.get("effective_fields") or {}
    lines += ["| Field | Current Value |" if is_en else "| 字段 | 当前值 |", "| --- | --- |"]
    for field in ("title", "author", "year", "doi", "eprint", "url", "journal", "booktitle"):
        val = eff.get(field)
        if val or field in {"title", "author", "year"}:
            lines.append(f"| {field} | {_md_escape(val, empty)} |")
    lines.append("")

    for rec in item.get("recommendations") or []:
        arrow = f"{_md_escape(rec.get('from'), empty)} -> **{_md_escape(rec.get('to'), empty)}**"
        label = f"Suggested `{rec['field']}`: " if is_en else f"建议修改 `{rec['field']}`："
        lines += [label + arrow, "", str(rec.get("reason") or ""), ""]
    for opt in item.get("options") or []:
        opt_title = _md_escape((opt.get("fields") or {}).get("title"), empty)
        opt_year = _md_escape((opt.get("fields") or {}).get("year"), empty)
        urls = "; ".join(opt.get("source_urls") or [])
        lines.append(f"- {_md_escape(opt.get('label'), empty)} ({opt_year}): {opt_title}")
        if urls:
            lines.append(("  - Source: " if is_en else "  - 来源：") + _md_escape(urls, empty))
    lines += ["", str(item.get("coverage_note") or ""), ""]
    return lines


def review_plan_markdown(plan: dict[str, Any], *, lang: str = "zh") -> str:
    """Render a review plan as bilingual Markdown."""
    resolved_lang = normalize_lang(lang or plan.get("lang"))
    is_en = resolved_lang == "en"
    empty = "Not provided" if is_en else "未提供"
    summary = plan.get("summary") or {}

    if is_en:
        lines = [
            "# CiteSieve Review Plan & Amendment Drafts",
            "",
            f"Input: {_md_escape(plan.get('paper'), empty)}",
            "",
            (
                f"Primary items: {summary.get('primary', 0)} | "
                f"Partially supported appendix: {summary.get('partial_appendix', 0)} | "
                f"Field suggestions: {summary.get('recommended_fields', 0)}"
            ),
            "",
            "All suggestions below are review drafts derived exclusively from retained evidence; none have been auto-applied.",
            "",
        ]
        sections = [
            ("Items Requiring Review", plan.get("items") or []),
            ("Appendix: Partially Supported", plan.get("partial_appendix") or []),
        ]
    else:
        lines = [
            "# 待确认引用修正清单",
            "",
            f"输入：{_md_escape(plan.get('paper'), empty)}",
            "",
            (
                f"待确认 {summary.get('primary', 0)} 条；另附部分支持 {summary.get('partial_appendix', 0)} 条；"
                f"字段建议 {summary.get('recommended_fields', 0)} 项。"
            ),
            "",
            "以下均为基于已保留工具证据生成的待审核草案，未自动应用修改。",
            "",
        ]
        sections = [
            ("待确认条目", plan.get("items") or []),
            ("附录：部分支持但仍需处理", plan.get("partial_appendix") or []),
        ]

    for heading, items in sections:
        lines += [f"## {heading}", ""]
        if not items:
            lines += ["None." if is_en else "无。", ""]
            continue
        for item in items:
            lines.extend(_render_md_item(item, is_en=is_en, resolved_lang=resolved_lang, empty=empty))
    return "\n".join(lines)


def _safe_csv_cell(value: Any) -> str:
    """Protect against spreadsheet CSV formula injection (=, +, -, @, tab, CR, LF)."""
    text = "" if value is None else str(value)
    if not text:
        return ""
    if text[0] in ("=", "+", "-", "@", "\t", "\r", "\n") or text.lstrip().startswith(
        ("=", "+", "-", "@")
    ):
        return "'" + text
    return text


def _format_suggested_fields(item: dict[str, Any], lang: str) -> str:
    missing_lbl = "(missing)" if lang == "en" else "(缺失)"
    parts: list[str] = []
    for rec in item.get("recommendations") or []:
        old_val = rec.get("from")
        old_str = missing_lbl if old_val in (None, "") else str(old_val)
        parts.append(f"{rec.get('field')}: {old_str} -> {rec.get('to')}")
    return "; ".join(parts)


def _format_evidence_urls(item: dict[str, Any]) -> str:
    urls: list[str] = []
    for rec in item.get("recommendations") or []:
        for url in rec.get("source_urls") or []:
            if url and url not in urls:
                urls.append(url)
    for opt in item.get("options") or []:
        for url in opt.get("source_urls") or []:
            if url and url not in urls:
                urls.append(url)
    return "; ".join(urls)


def _format_summary(item: dict[str, Any], lang: str) -> str:
    sep = "; " if lang == "en" else "；"
    reasons = [str(r) for r in (item.get("risk_reasons") or []) if r]
    action = str(item.get("action") or "").strip()
    if reasons and action:
        return f"{sep.join(reasons)} | {action}"
    return sep.join(reasons) or action


def review_plan_csv(plan: dict[str, Any], *, lang: str = "zh") -> str:
    """Emit a flat, human-readable CSV with formula-injection protection and zero raw JSON blobs."""
    resolved_lang = normalize_lang(lang or plan.get("lang"))
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    if resolved_lang == "en":
        headers = [
            "key",
            "risk_level",
            "status",
            "category",
            "title",
            "year",
            "summary",
            "suggested_fields",
            "evidence_urls",
        ]
    else:
        headers = [
            "引用键",
            "风险等级",
            "核验状态",
            "分类",
            "题名",
            "年份",
            "摘要与建议",
            "建议修改字段",
            "证据链接",
        ]
    writer.writerow(headers)

    for item in list(plan.get("items") or []) + list(plan.get("partial_appendix") or []):
        eff = item.get("effective_fields") or {}
        row = [
            item.get("key", ""),
            item.get("risk_level", "")
            if resolved_lang == "en"
            else risk_label(item.get("risk_level") or "unknown", resolved_lang),
            item.get("initial_status", ""),
            item.get("category", "")
            if resolved_lang == "en"
            else (item.get("category_label") or item.get("category", "")),
            item.get("title") or eff.get("title") or "",
            eff.get("year") or "",
            _format_summary(item, resolved_lang),
            _format_suggested_fields(item, resolved_lang),
            _format_evidence_urls(item),
        ]
        writer.writerow([_safe_csv_cell(cell) for cell in row])
    return stream.getvalue()


__all__ = [
    "NAME_CODES",
    "PUBLICATION_KINDS",
    "VERSION_CODES",
    "build_review_plan",
    "review_plan_csv",
    "review_plan_markdown",
    "review_section",
]
