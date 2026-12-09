"""Hallucination-risk triage built on top of strict field-level verification results."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any
from urllib.parse import urlsplit

from citeguard.core.compare.identifiers import github_repository
from citeguard.core.compare.title import (
    is_pdf_glued_title,
    is_title_with_glued_suffix,
    normalize_title,
)
from citeguard.i18n import normalize_lang, risk_label
from citeguard.models import RISK_LEVELS

IDENTIFIER_ROUTES: frozenset[str] = frozenset(
    {"crossref", "datacite", "arxiv", "arxiv_abstract_html", "arxiv_version_html", "datacite_arxiv"}
)
TITLE_ROUTES: frozenset[str] = frozenset(
    {
        "crossref_title",
        "datacite_title",
        "openalex_title",
        "arxiv_title",
        "openreview_title",
        "acl_anthology_title",
        "dblp_title",
        "semantic_scholar_title",
    }
)
NOT_FOUND_QUORUM: int = 3
DISTINCTIVE_TITLE_WORDS: int = 4

_NON_PAPER_TYPES = frozenset({"online", "software", "webpage", "manual"})
_NON_PAPER_PATH_RE = re.compile(r"/(?:blog|docs|documentation|help)(?:[/?#]|$)", re.I)

_MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "RES_TYPE": "条目明确声明为软件、网页或手册",
        "RES_GITHUB": "链接指向 GitHub 仓库或项目页",
        "RES_HF": "链接指向 Hugging Face 平台页面",
        "RES_GITHUB_IO": "链接指向 GitHub Pages 项目主页",
        "RES_DOCS_HOST": "链接指向文档站点（docs.*）",
        "RES_BLOG_PATH": "链接指向博客、文档或帮助中心路径",
        "RETRACTED": "外部权威数据库标记该文献已撤稿",
        "ARXIV_NOT_FOUND": "引用的 arXiv 编号不存在",
        "ARXIV_MISMATCH": "arXiv 编号与按题名找到的文献不一致",
        "DOI_ABSENT": "DOI 在 Crossref 与 DataCite 均不存在",
        "ID_TITLE_MISMATCH": "标识符指向题名不同的另一篇文献",
        "ARXIV_TITLE_MISMATCH": "引用的 arXiv 记录与提交的题名不一致",
        "ARXIV_DOI_MISMATCH": "arXiv 记录的 DOI 与提交的 DOI 不一致，请核对所引版本",
        "FOLLOWUP_SUPPORTED": "进一步复核已取得支持证据",
        "NON_PAPER_UNKNOWN": (
            "疑似软件、网页或文档等非论文资源（{signals}）；论文数据库通常不收录，请打开链接或官网确认是否存在"
        ),
        "PDF_GLUED_UNKNOWN": "题名疑似包含 PDF 提取粘连伪影（长连续无空格词段），暂无法确认文献存在性，请对照原文核对",
        "NEAR_TITLE_NO_OVERLAP": "存在题名几乎相同的文献「{title}」，但作者没有交集",
        "MULTI_SOURCE_NOT_FOUND": "已完成检索的 {count} 个来源均未找到匹配记录",
        "MULTI_SOURCE_NOT_FOUND_FAILED": "（另有 {failed} 个来源未能访问）",
        "GENERIC_NOT_FOUND": "已完成检索的数据库均未找到匹配记录",
        "GENERIC_SHORT_TITLE": (
            "题名过于常见（{words} 个词），匹配到的可能是同名文献；请补充 DOI 或 arXiv 编号后复核"
        ),
        "AUTHOR_MAJORITY_MISMATCH": "{prefix}题名一致或相近，但至少半数作者不同（{wrong}/{declared} 位不一致）",
        "AUTHOR_PARTIAL_MISMATCH": "{prefix}部分作者与来源不一致（{wrong}/{declared} 位），可能是姓名格式或署名错误",
        "AUTHOR_CONFLICT_NEUTRAL": "{prefix}题名一致或相近，但作者名单与来源存在冲突，请核对原始署名",
        "TITLE_MISMATCH_MED": "找到的最接近文献题名存在关键差异（否定词、编号或整体不同）",
        "DOI_MISMATCH_MED": "DOI 与找到的文献不一致",
        "GITHUB_CITATION_TARGET": (
            "GitHub 仓库的引用说明（CITATION.cff / README）推荐引用关联论文，题名或作者与软件条目本身不同；"
            "请确认实际想引用的是软件仓库还是其推荐论文"
        ),
        "PDF_SUFFIX_GLUED_LOW": (
            "题名末尾疑似粘连了 PDF 提取的发表场所或卷期信息，请清理尾缀并核对原文献"
        ),
        "NON_PAPER_WEBPAGE_TITLE": (
            "非论文网页可访问，但网页 HTML 标题与引用描述格式不同，请打开链接核对页面主体内容"
        ),
        "BIB_SLIP": "书目信息与来源存在差异：{codes}",
        "PENDING_CONSTRAINTS": "进一步复核仍有未解决的问题：{codes}",
        "INCOMPLETE_SEARCH": "核查未完成：{searched} 个来源完成检索，{failed} 个来源未能访问",
        "ARXIV_PREFIX": "arXiv 记录：",
    },
    "en": {
        "RES_TYPE": "entry explicitly declared as software, webpage, or manual",
        "RES_GITHUB": "URL points to a GitHub repository/page",
        "RES_HF": "URL points to a Hugging Face page",
        "RES_GITHUB_IO": "URL points to a GitHub Pages site",
        "RES_DOCS_HOST": "URL points to a documentation host (docs.*)",
        "RES_BLOG_PATH": "URL points to a /blog/, /docs/, or /help/ path",
        "RETRACTED": "External registry marks this publication as retracted",
        "ARXIV_NOT_FOUND": "Cited arXiv identifier was not found",
        "ARXIV_MISMATCH": "Cited arXiv identifier disagrees with the title-matched work",
        "DOI_ABSENT": "DOI was not found in either Crossref or DataCite",
        "ID_TITLE_MISMATCH": "Identifier points to a different work with a mismatched title",
        "ARXIV_TITLE_MISMATCH": "Referenced arXiv record title disagrees with the submitted title",
        "ARXIV_DOI_MISMATCH": "arXiv record DOI differs from the submitted DOI; verify edition",
        "FOLLOWUP_SUPPORTED": "Follow-up verification obtained supporting evidence",
        "NON_PAPER_UNKNOWN": (
            "Likely non-paper software, webpage, or documentation resource ({signals}); "
            "academic registries rarely index these, so verify the URL directly"
        ),
        "PDF_GLUED_UNKNOWN": (
            "Title appears to contain glued-word PDF extraction artifacts; "
            "cannot determine existence without checking the original source"
        ),
        "NEAR_TITLE_NO_OVERLAP": (
            "A work with a nearly identical title exists ('{title}'), but its authors do not overlap"
        ),
        "MULTI_SOURCE_NOT_FOUND": "No matching record found across {count} completed title searches",
        "MULTI_SOURCE_NOT_FOUND_FAILED": " ({failed} additional sources failed to respond)",
        "GENERIC_NOT_FOUND": "No matching record found across completed database searches",
        "GENERIC_SHORT_TITLE": (
            "Title is very short ({words} words) and may collide with a namesake; "
            "add a DOI or arXiv ID to verify"
        ),
        "AUTHOR_MAJORITY_MISMATCH": (
            "{prefix}Title matches or is similar, but at least half of the authors differ "
            "({wrong}/{declared} unmatched)"
        ),
        "AUTHOR_PARTIAL_MISMATCH": (
            "{prefix}Some authors differ from source ({wrong}/{declared} unmatched); "
            "check spelling or attribution"
        ),
        "AUTHOR_CONFLICT_NEUTRAL": (
            "{prefix}Title matches or is similar, but the author list conflicts with the source; "
            "verify original authorship"
        ),
        "TITLE_MISMATCH_MED": (
            "Closest matched record differs critically in title (negation, numbering, or overall text)"
        ),
        "DOI_MISMATCH_MED": "Submitted DOI differs from the matched publication",
        "GITHUB_CITATION_TARGET": (
            "GitHub repository citation metadata (CITATION.cff / README) recommends an associated paper "
            "whose title or authors differ from the software entry; confirm whether you intend to cite "
            "the software repository or its recommended paper"
        ),
        "PDF_SUFFIX_GLUED_LOW": (
            "Title appears to have a trailing venue or volume suffix glued during PDF extraction; "
            "clean the suffix and verify against the source"
        ),
        "NON_PAPER_WEBPAGE_TITLE": (
            "Non-paper webpage is reachable, but its HTML <title> differs from the citation "
            "description; open the URL to verify"
        ),
        "BIB_SLIP": "Bibliographic fields differ from source: {codes}",
        "PENDING_CONSTRAINTS": "Unresolved issues remain after follow-up: {codes}",
        "INCOMPLETE_SEARCH": (
            "Verification incomplete: {searched} title sources searched, {failed} failed"
        ),
        "ARXIV_PREFIX": "arXiv record: ",
    },
}


def _msg(key: str, lang: str, **kwargs: Any) -> str:
    resolved = normalize_lang(lang)
    template = _MESSAGES.get(resolved, _MESSAGES["zh"]).get(key, key)
    return template.format(**kwargs) if kwargs else template


def _entry_fields(result: dict[str, Any]) -> dict[str, Any]:
    """Return original declared fields, falling back cleanly if _declared_fields is absent."""
    fields = result.get("original_fields")
    if isinstance(fields, dict) and fields:
        return fields
    declared = result.get("_declared_fields")
    if isinstance(declared, dict) and declared:
        return declared
    return {}


def resource_reasons(result: dict[str, Any], *, lang: str = "zh") -> list[str]:
    """Detect STRONG non-paper resource signals ONLY (never broad CS title keywords)."""
    resolved_lang = normalize_lang(lang)
    fields = _entry_fields(result)
    signals: list[str] = []
    kind = str(fields.get("ENTRYTYPE") or "").casefold()
    if kind in _NON_PAPER_TYPES:
        signals.append(_msg("RES_TYPE", resolved_lang))

    if fields.get("journal") or fields.get("booktitle"):
        return signals

    url = str(fields.get("url") or "").strip()
    if not url:
        return signals

    try:
        parsed = urlsplit(url)
    except ValueError:
        return signals
    host = (parsed.hostname or "").casefold()
    path = parsed.path or ""

    if github_repository(url) or host in {"github.com", "www.github.com"}:
        signals.append(_msg("RES_GITHUB", resolved_lang))
    elif host in {"huggingface.co", "www.huggingface.co"} or host.endswith(".huggingface.co"):
        signals.append(_msg("RES_HF", resolved_lang))
    elif host.endswith(".github.io"):
        signals.append(_msg("RES_GITHUB_IO", resolved_lang))
    elif host.startswith("docs.") or host.endswith(".readthedocs.io"):
        signals.append(_msg("RES_DOCS_HOST", resolved_lang))
    elif _NON_PAPER_PATH_RE.search(path):
        signals.append(_msg("RES_BLOG_PATH", resolved_lang))
    return signals


def _issue_codes(record: dict[str, Any]) -> set[str]:
    return {
        str(item.get("code"))
        for item in (record.get("issue_details") or [])
        if isinstance(item, dict) and item.get("code")
    }


def _collect_title_outcomes(trace: list[dict[str, Any]]) -> dict[str, str]:
    outcomes: dict[str, str] = {}
    for item in trace:
        if not isinstance(item, dict):
            continue
        src = item.get("source")
        if src in TITLE_ROUTES:
            previous = outcomes.get(src)
            outcome = str(item.get("outcome") or "")
            outcomes[src] = outcome if previous in {None, "failed"} else previous
    return outcomes


def _identifier_and_retraction_reasons(
    *,
    codes: set[str],
    secondary_codes: set[str],
    doi: str,
    registry: dict[Any, Any],
    via_identifier: bool,
    is_retracted: bool,
    exempt_glued_title_mismatch: bool,
    lang: str,
) -> tuple[list[str], list[str]]:
    high: list[str] = []
    medium: list[str] = []
    if is_retracted:
        high.append(_msg("RETRACTED", lang))
    if "ARXIV_NOT_FOUND" in codes:
        high.append(_msg("ARXIV_NOT_FOUND", lang))
    if "ARXIV_MISMATCH" in codes:
        high.append(_msg("ARXIV_MISMATCH", lang))
    if doi and registry.get("crossref") == "no_match" and registry.get("datacite") == "no_match":
        high.append(_msg("DOI_ABSENT", lang))
    if via_identifier and "TITLE_MISMATCH" in codes and not exempt_glued_title_mismatch:
        high.append(_msg("ID_TITLE_MISMATCH", lang))
    if "TITLE_MISMATCH" in secondary_codes:
        high.append(_msg("ARXIV_TITLE_MISMATCH", lang))
    if "DOI_MISMATCH" in secondary_codes:
        medium.append(_msg("ARXIV_DOI_MISMATCH", lang))
    return high, medium


def _pending_followup_constraints(
    result: dict[str, Any],
    codes: set[str],
    secondary_codes: set[str],
    review: dict[str, Any],
) -> set[str]:
    unresolved = (codes - set(review.get("resolved_issue_codes", []))) | secondary_codes
    conflicts = {
        code
        for code in unresolved
        if code
        and (
            code == "RETRACTED"
            or "ARXIV" in code
            or "IDENTIFIER" in code
            or "MISMATCH" in code
            or code
            in {
                "CANDIDATE_AMBIGUOUS",
                "INPUT_YEAR_INVALID",
                "SOURCE_METADATA_CONFLICT",
                "SOURCE_VERSION_CONFLICT",
            }
        )
    }
    remaining = set(review.get("remaining_issue_codes") or [])
    persisted = set((result.get("follow_up_constraints") or {}).get("issue_codes") or [])
    return remaining | conflicts | persisted


def _triage_unmatched(
    result: dict[str, Any],
    *,
    status: str,
    codes: set[str],
    raw_title: str,
    near_titles: list[dict[str, Any]],
    distinctive: bool,
    title_outcomes: dict[str, str],
    no_match_sources: list[str],
    failed: list[str],
    has_high: bool,
    lang: str,
) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """Triage NOT_FOUND/UNVERIFIED entries without api_data."""
    if status not in {"NOT_FOUND", "UNVERIFIED"} or result.get("api_data"):
        return None, [], []

    if not has_high:
        if is_pdf_glued_title(raw_title) or "PDF_GLUED_EXTRACTION" in codes:
            return (
                {
                    "level": "unknown",
                    "label": risk_label("unknown", lang),
                    "reasons": [_msg("PDF_GLUED_UNKNOWN", lang)],
                },
                [],
                [],
            )
        signals = resource_reasons(result, lang=lang)
        if signals:
            sep = "、" if lang == "zh" else "; "
            return (
                {
                    "level": "unknown",
                    "label": risk_label("unknown", lang),
                    "reasons": [_msg("NON_PAPER_UNKNOWN", lang, signals=sep.join(signals))],
                },
                [],
                [],
            )

    high: list[str] = []
    medium: list[str] = []
    if near_titles and distinctive:
        medium.append(
            _msg("NEAR_TITLE_NO_OVERLAP", lang, title=near_titles[0].get("title", ""))
        )
    elif len(no_match_sources) >= NOT_FOUND_QUORUM:
        reason = _msg("MULTI_SOURCE_NOT_FOUND", lang, count=len(no_match_sources))
        if failed:
            reason += _msg("MULTI_SOURCE_NOT_FOUND_FAILED", lang, failed=len(failed))
        high.append(reason)
    elif status == "NOT_FOUND" and not title_outcomes:
        high.append(_msg("GENERIC_NOT_FOUND", lang))
    return None, high, medium


def _triage_author_mismatch(
    comparison: dict[str, Any],
    *,
    prefix: str,
    distinctive: bool,
    via_identifier: bool,
    title_words: int,
    lang: str,
    medium: list[str],
    low: list[str],
) -> None:
    """Evaluate AUTHOR_MISMATCH when title is matched or needs_review."""
    mismatch = next(
        (
            item
            for item in (comparison.get("issue_details") or [])
            if isinstance(item, dict) and item.get("code") == "AUTHOR_MISMATCH"
        ),
        None,
    )
    if not mismatch:
        return
    title_state = (comparison.get("checks") or {}).get("title", {}).get("state")
    if title_state not in {"matched", "needs_review"}:
        return

    wrong = mismatch.get("unmatched_count")
    declared = mismatch.get("declared_count")
    has_valid_counts = (
        isinstance(wrong, int)
        and not isinstance(wrong, bool)
        and isinstance(declared, int)
        and not isinstance(declared, bool)
        and declared > 0
    )

    if not distinctive and not via_identifier:
        low.append(_msg("GENERIC_SHORT_TITLE", lang, words=title_words))
    elif has_valid_counts:
        if wrong / declared >= 0.5:
            medium.append(
                _msg(
                    "AUTHOR_MAJORITY_MISMATCH",
                    lang,
                    prefix=prefix,
                    wrong=wrong,
                    declared=declared,
                )
            )
        else:
            low.append(
                _msg(
                    "AUTHOR_PARTIAL_MISMATCH",
                    lang,
                    prefix=prefix,
                    wrong=wrong,
                    declared=declared,
                )
            )
    else:
        medium.append(_msg("AUTHOR_CONFLICT_NEUTRAL", lang, prefix=prefix))


def _finalize_risk(
    *,
    status: str,
    high: list[str],
    medium: list[str],
    low: list[str],
    pending_constraints: set[str],
    searched_count: int,
    failed_count: int,
    lang: str,
) -> dict[str, Any]:
    if high:
        level, reasons = "high", high + medium
    elif medium:
        level, reasons = "medium", medium
    elif low:
        level, reasons = "low", low
    elif status == "OK" and not pending_constraints:
        level, reasons = "none", []
    else:
        level = "unknown"
        if pending_constraints:
            sep = "、" if lang == "zh" else ", "
            reasons = [
                _msg("PENDING_CONSTRAINTS", lang, codes=sep.join(sorted(pending_constraints)))
            ]
        else:
            reasons = [
                _msg("INCOMPLETE_SEARCH", lang, searched=searched_count, failed=failed_count)
            ]
    return {"level": level, "label": risk_label(level, lang), "reasons": reasons}


def _triage_matched_conflicts(
    result: dict[str, Any],
    *,
    secondary: dict[str, Any],
    api_data: dict[str, Any],
    status: str,
    codes: set[str],
    distinctive: bool,
    via_identifier: bool,
    title_words: int,
    is_github_citation: bool,
    extraction_glued_suffix: bool,
    lang: str,
    high: list[str],
    medium: list[str],
) -> list[str]:
    """Triage matched-record title/author/DOI/GitHub/PDF-suffix differences."""
    low: list[str] = []
    if is_github_citation and (
        {"TITLE_MISMATCH", "AUTHOR_MISMATCH", "SOFTWARE_CITATION_TARGET_CHOICE"} & codes
    ):
        low.append(_msg("GITHUB_CITATION_TARGET", lang))
    if "PDF_TITLE_SUFFIX_GLUED" in codes or (extraction_glued_suffix and "TITLE_MISMATCH" in codes):
        low.append(_msg("PDF_SUFFIX_GLUED_LOW", lang))

    for comparison, prefix in ((result, ""), (secondary, _msg("ARXIV_PREFIX", lang))):
        if comparison and not (comparison is result and is_github_citation):
            _triage_author_mismatch(
                comparison,
                prefix=prefix,
                distinctive=distinctive,
                via_identifier=via_identifier,
                title_words=title_words,
                lang=lang,
                medium=medium,
                low=low,
            )

    is_github_repo_fallback = api_data.get("metadata_route") == "github_repository_title"
    is_reachable_non_paper_webpage = (
        (result.get("source") == "webpage" or api_data.get("source") == "webpage")
        and bool(result.get("api_data"))
        and bool(resource_reasons(result, lang=lang))
    )
    if is_reachable_non_paper_webpage and "TITLE_MISMATCH" in codes and not is_github_repo_fallback:
        low.append(_msg("NON_PAPER_WEBPAGE_TITLE", lang))
    if (
        "TITLE_MISMATCH" in codes
        and not via_identifier
        and bool(result.get("api_data"))
        and not is_github_repo_fallback
        and not is_github_citation
        and not is_reachable_non_paper_webpage
        and not extraction_glued_suffix
    ):
        medium.append(_msg("TITLE_MISMATCH_MED", lang))
    if "DOI_MISMATCH" in codes and not high:
        medium.append(_msg("DOI_MISMATCH_MED", lang))
    if status in {"WARNING", "ERROR"} and not high and not medium and not low:
        sep = "、" if lang == "zh" else ", "
        low.append(
            _msg(
                "BIB_SLIP",
                lang,
                codes=sep.join(sorted(code for code in codes if code)[:4]),
            )
        )
    return low


def assess_risk(result: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]:
    """Return {'level': RiskLevel, 'label': str, 'reasons': list[str]} for one result."""
    resolved_lang = normalize_lang(lang)
    status = str(result.get("status") or "")
    codes = _issue_codes(result)
    fields = _entry_fields(result)
    trace = result.get("source_trace") or []

    title_outcomes = _collect_title_outcomes(trace)
    no_match_sources = sorted(k for k, v in title_outcomes.items() if v == "no_match")
    searched = sorted(k for k, v in title_outcomes.items() if v in {"no_match", "found"})
    failed = sorted(k for k, v in title_outcomes.items() if v == "failed")
    via_identifier = any(
        isinstance(item, dict)
        and item.get("source") in IDENTIFIER_ROUTES
        and item.get("outcome") == "found"
        for item in trace
    )
    doi = str(fields.get("doi") or result.get("bib_doi") or "").strip()
    registry = {
        item.get("source"): item.get("outcome")
        for item in trace
        if isinstance(item, dict) and item.get("source") in {"crossref", "datacite"}
    }
    near_titles = [
        cand
        for cand in (result.get("candidates") or [])
        if isinstance(cand, dict)
        and cand.get("selection") == "rejected_identity"
        and (cand.get("title_similarity") or 0) >= 90
    ]
    review = result.get("follow_up") or {}
    raw_title = str(fields.get("title") or result.get("bib_title") or "")
    title_words = len(normalize_title(raw_title).split())
    distinctive = not title_words or title_words >= DISTINCTIVE_TITLE_WORDS
    secondary = result.get("arxiv_comparison") or {}
    secondary_codes = _issue_codes(secondary)
    is_retracted = bool(result.get("retracted")) or "RETRACTED" in codes
    api_data = result.get("api_data") or {}
    is_github_citation = (
        result.get("source") == "github_citation"
        or api_data.get("source") == "github_citation"
    )
    extraction_glued_suffix = (
        bool(fields.get("_extraction_review") or result.get("_extraction_review"))
        and bool(api_data.get("title"))
        and is_title_with_glued_suffix(raw_title, str(api_data.get("title") or ""))
    )

    high, medium = _identifier_and_retraction_reasons(
        codes=codes,
        secondary_codes=secondary_codes,
        doi=doi,
        registry=registry,
        via_identifier=via_identifier,
        is_retracted=is_retracted,
        exempt_glued_title_mismatch=extraction_glued_suffix,
        lang=resolved_lang,
    )
    pending_constraints = _pending_followup_constraints(result, codes, secondary_codes, review)
    if (
        review.get("completed")
        and review.get("outcome") == "SUPPORTED"
        and not pending_constraints
        and not is_retracted
    ):
        return {
            "level": "none",
            "label": risk_label("none", resolved_lang),
            "reasons": [_msg("FOLLOWUP_SUPPORTED", resolved_lang)],
        }

    early_unknown, unmatched_high, unmatched_medium = _triage_unmatched(
        result,
        status=status,
        codes=codes,
        raw_title=raw_title,
        near_titles=near_titles,
        distinctive=distinctive,
        title_outcomes=title_outcomes,
        no_match_sources=no_match_sources,
        failed=failed,
        has_high=bool(high),
        lang=resolved_lang,
    )
    if early_unknown is not None:
        return early_unknown
    high.extend(unmatched_high)
    medium.extend(unmatched_medium)

    low = _triage_matched_conflicts(
        result,
        secondary=secondary,
        api_data=api_data,
        status=status,
        codes=codes,
        distinctive=distinctive,
        via_identifier=via_identifier,
        title_words=title_words,
        is_github_citation=is_github_citation,
        extraction_glued_suffix=extraction_glued_suffix,
        lang=resolved_lang,
        high=high,
        medium=medium,
    )

    return _finalize_risk(
        status=status,
        high=high,
        medium=medium,
        low=low,
        pending_constraints=pending_constraints,
        searched_count=len(searched),
        failed_count=len(failed),
        lang=resolved_lang,
    )


def annotate_results(
    results: list[dict[str, Any]],
    *,
    lang: str = "zh",
) -> dict[str, int]:
    """Attach result['hallucination_risk'] in place; return counts per canonical risk level."""
    for result in results:
        result["hallucination_risk"] = assess_risk(result, lang=lang)
    counts = Counter(result["hallucination_risk"]["level"] for result in results)
    return {level: counts.get(level, 0) for level in RISK_LEVELS}


__all__ = [
    "DISTINCTIVE_TITLE_WORDS",
    "IDENTIFIER_ROUTES",
    "NOT_FOUND_QUORUM",
    "TITLE_ROUTES",
    "annotate_results",
    "assess_risk",
    "resource_reasons",
]
