"""Bilingual (zh/en) message catalog and formatting helpers for CiteGuard."""

from __future__ import annotations

from typing import Any

SUPPORTED_LANGS: tuple[str, ...] = ("zh", "en")
DEFAULT_LANG: str = "zh"

_CATALOG: dict[str, dict[str, str]] = {
    "zh": {
        # Risk levels
        "risk.high": "疑似捏造",
        "risk.medium": "疑似拼接或篡改",
        "risk.low": "书目瑕疵",
        "risk.unknown": "无法判断",
        "risk.none": "未见异常",
        "risk.desc.high": "高风险：标识符无效、多源检索均未命中或存在关键撤稿/身份冲突，请优先人工核查",
        "risk.desc.medium": "中风险：标题、作者或版本信息存在可疑错配，需核对原始文献",
        "risk.desc.low": "低风险：文献存在但年份、卷期、拼写或缩写等书目字段存在偏差",
        "risk.desc.unknown": "未知：来源不可达、提取粘连或属于非论文资源，暂无法给出存在性判断",
        "risk.desc.none": "未见异常：已核对字段与外部权威来源一致",
        # Verification statuses
        "status.OK": "通过",
        "status.WARNING": "警告",
        "status.ERROR": "错误",
        "status.NOT_FOUND": "未找到",
        "status.UNVERIFIED": "未完成核验",
        # Field check states
        "check.matched": "一致",
        "check.needs_review": "需复核",
        "check.mismatch": "不一致",
        "check.not_provided": "未提供",
        "check.source_missing": "来源缺失",
        "check.unverified": "未核验",
        # Follow-up outcomes
        "followup.SUPPORTED": "证据支持",
        "followup.PARTIALLY_SUPPORTED": "部分支持",
        "followup.NEEDS_REVIEW": "需人工复核",
        "followup.UNVERIFIED": "补查未完成",
        # Review plan categories
        "category.high_risk": "高风险条目需人工确认来源",
        "category.format": "格式可规范",
        "category.missing_year": "缺失年份有来源建议",
        "category.version_choice": "需要选择引用版本",
        "category.author_review": "作者身份或名单需核对",
        "category.source_required": "来源证据不足，不能给出替换",
        "category.field_review": "其他字段需核对",
        # Report headings and labels
        "report.title": "CiteGuard 引用核验报告",
        "report.summary": "核验总览",
        "report.risk_overview": "幻觉风险分级总览",
        "report.status_breakdown": "核验状态分布",
        "report.risk_breakdown": "风险等级分布",
        "report.high_priority": "高优先级复核清单",
        "report.needs_review": "待复核条目明细",
        "report.verified_entries": "已通过条目",
        "report.diagnostics": "输入与解析诊断",
        "report.source_failures": "外部来源异常汇总",
        "report.follow_up": "二轮补查汇总",
        "report.revision_comparison": "修订前后对比",
        "report.review_plan": "修订建议与核查计划",
        "report.patch_preview": "BibTeX 局部补丁预览",
        "report.checked_at": "核验时间",
        "report.tool_version": "工具版本",
        "report.selected_input": "核验输入",
        "report.coverage": "覆盖情况",
        "report.cache_hits": "缓存命中",
        "report.field": "字段",
        "report.input_value": "提交值",
        "report.source_value": "来源值",
        "report.state": "状态",
        "report.evidence": "证据来源",
        "report.reasons": "判定依据",
        "report.no_issues": "所有已核验条目均未发现异常。",
        "report.retracted_warning": "警告：外部权威数据库标记该文献已撤稿，请务必核实是否应继续引用。",
        "report.disclaimer": (
            "说明：本次核验基于外部书目数据库元数据比对，未核查正文论断与引文内容的支持关系。"
            "风险分级仅用于排序人工复核优先级，不构成学术不端认定。"
        ),
        # Common diagnostics
        "diag.PARSE_ERROR": "BibTeX 解析错误：{detail}",
        "diag.UNPARSED_ENTRY": "存在未能解析的条目片段：{detail}",
        "diag.NO_ENTRIES": "未能解析出任何参考文献条目，未完成核验。",
        "diag.DUPLICATE_KEY": "检测到重复引用键 {key}（共 {count} 条）。",
        "diag.MISSING_BIB": "未找到 LaTeX 工程引用的 .bib 文件：{path}",
        "diag.MISSING_TEX_INPUT": "未能读取 LaTeX 子文件：{path}",
        "diag.EXTRACTION_REVIEW": "PDF/文本提取结果尚未经人工确认，请对照原文核对。",
        "diag.UNUSED_ENTRIES": "参考书目中存在 {count} 条正文未引用的条目。",
        "diag.MISSING_CITED_KEYS": "正文引用了 {count} 个在 .bib 中缺失的引用键：{keys}",
        # Common issue messages
        "issue.SOURCE_NOT_FOUND": "已完成的数据库检索中未找到匹配记录，建议人工核查。",
        "issue.SOURCE_UNAVAILABLE": "未完成核验，部分外部来源请求失败：{errors}",
        "issue.RETRACTED": "外部数据库记录该文献已被撤稿（{notice}）。",
        "issue.TITLE_MISMATCH": "题名与来源记录不匹配（相似度 {score:.1f}%）。",
        "issue.TITLE_MINOR_DIFFERENCE": "题名存在细微差异（相似度 {score:.1f}%），建议核对。",
        "issue.AUTHOR_MISMATCH": "作者名单与来源记录冲突（{detail}）。",
        "issue.AUTHOR_ORDER_VARIANT": "作者姓名顺序疑似颠倒（如东亚名序差异），请人工确认。",
        "issue.AUTHOR_GIVEN_NAME_VARIANT": "作者名字拼写或缩写存在差异，请核对。",
        "issue.AUTHORS_INCOMPLETE": "提交的作者列表不完整。",
        "issue.YEAR_DIFFERENCE": "年份与来源记录不一致（提交 {given}，来源 {actual}）。",
        "issue.DOI_MISMATCH": "DOI 与来源记录不一致（提交 {given}，来源 {actual}）。",
        "issue.ARXIV_NOT_FOUND": "引用的 arXiv 编号在官方记录中不存在：{arxiv_id}",
        "issue.ARXIV_MISMATCH": "arXiv 编号指向的文献与提交题名/记录不一致。",
        "issue.IDENTIFIER_UNVERIFIED": "未能核验提交的标识符。",
        "issue.PDF_GLUED_EXTRACTION": "题名疑似包含 PDF 粘连或断词伪影，建议对照原文核对。",
    },
    "en": {
        # Risk levels
        "risk.high": "Suspected fabrication",
        "risk.medium": "Suspected chimera or mismatch",
        "risk.low": "Bibliographic slip",
        "risk.unknown": "Unable to determine",
        "risk.none": "No issues found",
        "risk.desc.high": "High risk: invalid identifier, not found across multiple registries, or critical retraction/identity conflict; verify manually first",
        "risk.desc.medium": "Medium risk: suspicious mismatch in title, authors, or edition; check against the original work",
        "risk.desc.low": "Low risk: work exists, but minor bibliographic fields (year, venue, spelling, abbreviation) differ",
        "risk.desc.unknown": "Unknown: sources unreachable, PDF extraction artifact suspected, or non-paper software/web resource",
        "risk.desc.none": "No issues found: checked fields match authoritative external metadata",
        # Verification statuses
        "status.OK": "Verified",
        "status.WARNING": "Warning",
        "status.ERROR": "Error",
        "status.NOT_FOUND": "Not Found",
        "status.UNVERIFIED": "Unverified",
        # Field check states
        "check.matched": "Matched",
        "check.needs_review": "Needs Review",
        "check.mismatch": "Mismatch",
        "check.not_provided": "Not Provided",
        "check.source_missing": "Source Missing",
        "check.unverified": "Unverified",
        # Follow-up outcomes
        "followup.SUPPORTED": "Supported",
        "followup.PARTIALLY_SUPPORTED": "Partially Supported",
        "followup.NEEDS_REVIEW": "Needs Review",
        "followup.UNVERIFIED": "Unverified",
        # Review plan categories
        "category.high_risk": "High-risk entry requires manual source confirmation",
        "category.format": "Formatting normalization available",
        "category.missing_year": "Missing year with source suggestion",
        "category.version_choice": "Edition / version selection needed",
        "category.author_review": "Author identity or list needs review",
        "category.source_required": "Insufficient source evidence for replacement",
        "category.field_review": "Other fields need review",
        # Report headings and labels
        "report.title": "CiteGuard Citation Verification Report",
        "report.summary": "Summary",
        "report.risk_overview": "Hallucination Risk Triage",
        "report.status_breakdown": "Verification Status Breakdown",
        "report.risk_breakdown": "Risk Level Breakdown",
        "report.high_priority": "High-Priority Review Queue",
        "report.needs_review": "Entries Requiring Review",
        "report.verified_entries": "Verified Entries",
        "report.diagnostics": "Input & Parse Diagnostics",
        "report.source_failures": "External Source Health Issues",
        "report.follow_up": "Follow-Up Verification Summary",
        "report.revision_comparison": "Revision Comparison",
        "report.review_plan": "Review Plan & Amendment Drafts",
        "report.patch_preview": "BibTeX Patch Preview",
        "report.checked_at": "Checked At",
        "report.tool_version": "Tool Version",
        "report.selected_input": "Input",
        "report.coverage": "Coverage",
        "report.cache_hits": "Cache Hits",
        "report.field": "Field",
        "report.input_value": "Submitted",
        "report.source_value": "Source",
        "report.state": "State",
        "report.evidence": "Evidence",
        "report.reasons": "Reasons",
        "report.no_issues": "No issues were detected across verified entries.",
        "report.retracted_warning": "WARNING: External registries mark this publication as RETRACTED. Confirm before citing.",
        "report.disclaimer": (
            "Note: Verification compares bibliographic metadata against external registries and does not "
            "verify in-text claim support. Risk levels prioritize manual review and are not misconduct findings."
        ),
        # Common diagnostics
        "diag.PARSE_ERROR": "BibTeX parse error: {detail}",
        "diag.UNPARSED_ENTRY": "Unparsed BibTeX entry fragment: {detail}",
        "diag.NO_ENTRIES": "No bibliography entries were parsed; verification could not complete.",
        "diag.DUPLICATE_KEY": "Duplicate citation key '{key}' ({count} occurrences).",
        "diag.MISSING_BIB": "Referenced .bib file not found: {path}",
        "diag.MISSING_TEX_INPUT": "Unable to read included LaTeX file: {path}",
        "diag.EXTRACTION_REVIEW": "PDF/text extraction has not been manually confirmed; verify against the original document.",
        "diag.UNUSED_ENTRIES": "{count} bibliography entries are not cited in the manuscript.",
        "diag.MISSING_CITED_KEYS": "{count} cited keys are missing from the bibliography: {keys}",
        # Common issue messages
        "issue.SOURCE_NOT_FOUND": "No matching record found across completed database searches; manual verification recommended.",
        "issue.SOURCE_UNAVAILABLE": "Verification incomplete due to source errors: {errors}",
        "issue.RETRACTED": "External registry marks this work as retracted ({notice}).",
        "issue.TITLE_MISMATCH": "Title does not match source record (similarity {score:.1f}%).",
        "issue.TITLE_MINOR_DIFFERENCE": "Minor title difference detected (similarity {score:.1f}%); please review.",
        "issue.AUTHOR_MISMATCH": "Author list conflicts with source record ({detail}).",
        "issue.AUTHOR_ORDER_VARIANT": "Possible given/family name order swap (e.g. East Asian name order); please verify.",
        "issue.AUTHOR_GIVEN_NAME_VARIANT": "Author given name spelling or initial differs; please verify.",
        "issue.AUTHORS_INCOMPLETE": "Submitted author list appears incomplete.",
        "issue.YEAR_DIFFERENCE": "Publication year differs from source (submitted {given}, source {actual}).",
        "issue.DOI_MISMATCH": "DOI differs from source record (submitted {given}, source {actual}).",
        "issue.ARXIV_NOT_FOUND": "Cited arXiv identifier was not found: {arxiv_id}",
        "issue.ARXIV_MISMATCH": "Cited arXiv identifier points to a different work than the submitted title.",
        "issue.IDENTIFIER_UNVERIFIED": "Submitted identifier could not be verified.",
        "issue.PDF_GLUED_EXTRACTION": "Title appears to contain glued-word PDF extraction artifacts; check against source text.",
    },
}


def normalize_lang(lang: str | None = None) -> str:
    """Normalize a language tag to 'zh' or 'en' (defaults to 'zh')."""
    if not lang:
        return DEFAULT_LANG
    lowered = lang.strip().lower().replace("_", "-")
    if lowered.startswith("en"):
        return "en"
    if lowered.startswith("zh"):
        return "zh"
    return DEFAULT_LANG


def t(key: str, lang: str = DEFAULT_LANG, **kwargs: Any) -> str:
    """Look up a localized template string and format it with kwargs."""
    resolved = normalize_lang(lang)
    template = _CATALOG.get(resolved, {}).get(key)
    if template is None:
        template = _CATALOG["en"].get(key) or _CATALOG["zh"].get(key) or key
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return template


def risk_label(level: str, lang: str = DEFAULT_LANG) -> str:
    """Return the localized label for a risk level."""
    return t(f"risk.{level}", lang=lang)


def status_label(status: str, lang: str = DEFAULT_LANG) -> str:
    """Return the localized label for an entry verification status."""
    return t(f"status.{status}", lang=lang)


def category_label(category: str, lang: str = DEFAULT_LANG) -> str:
    """Return the localized label for a review plan category."""
    return t(f"category.{category}", lang=lang)


__all__ = [
    "DEFAULT_LANG",
    "SUPPORTED_LANGS",
    "category_label",
    "normalize_lang",
    "risk_label",
    "status_label",
    "t",
]
