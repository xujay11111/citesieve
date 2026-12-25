"""Hallucination-risk triage built on top of strict field-level verification results."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from citesieve.core.compare.identifiers import extract_arxiv_id, github_repository, normalize_doi
from citesieve.core.compare.title import (
    is_pdf_glued_title,
    is_title_with_glued_suffix,
    normalize_title,
)
from citesieve.core.compare.venues import is_known_academic_venue
from citesieve.core.names import parse_author, same_person, split_authors
from citesieve.i18n import normalize_lang, risk_label
from citesieve.models import RISK_LEVELS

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
PRIMARY_GENERAL_REGISTRIES: frozenset[str] = frozenset(
    {"crossref", "crossref_title", "openalex", "openalex_title"}
)
DISTINCTIVE_TITLE_WORDS: int = 4

_NON_PAPER_TYPES = frozenset({"online", "software", "webpage", "manual"})
_BOOK_TYPES = frozenset({"book", "inbook", "booklet"})
_NON_PAPER_PATH_RE = re.compile(r"/(?:blog|docs|documentation|help)(?:[/?#]|$)", re.I)
_HF_REPO_PATH = r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*/?"
_HF_HOWPUBLISHED_RE = re.compile(
    r"Hugging Face (?:"
    r"model card,\s*https?://(?:www\.)?huggingface\.co/"
    r"(?!(?:api|blog|collections|datasets|docs|models|organizations|papers|settings|spaces|users)/)"
    r"|dataset,\s*https?://(?:www\.)?huggingface\.co/datasets/"
    r")" + _HF_REPO_PATH,
    re.I | re.ASCII,
)
_NVD_RECORD_RE = re.compile(
    r"https?://nvd\.nist\.gov/vuln/detail/(CVE-\d{4}-\d{4,})/?", re.I | re.ASCII
)
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
DISTINCTIVE_CJK_CHARS: int = 8

_MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "RES_TYPE": "条目明确声明为软件、网页或手册",
        "RES_GITHUB": "链接指向 GitHub 仓库或项目页",
        "RES_HF": "链接指向 Hugging Face 平台页面",
        "RES_NVD_CVE": "链接指向与题名编号一致的 NIST 国家漏洞数据库记录",
        "RES_HF_DOI": "DOI 属于 Hugging Face 模型/数据集前缀（10.57967/hf/*）",
        "RES_GITHUB_IO": "链接指向 GitHub Pages 项目主页",
        "RES_DOCS_HOST": "链接指向文档站点（docs.*）",
        "RES_BLOG_PATH": "链接指向博客、文档或帮助中心路径",
        "RETRACTED": "外部权威数据库标记该文献已撤稿",
        "ARXIV_NOT_FOUND": "未查到引用的 arXiv 编号",
        "ARXIV_MISMATCH": "arXiv 编号与按题名找到的文献不一致",
        "DOI_ABSENT": "Crossref 与 DataCite 均未查到该 DOI",
        "ID_TITLE_MISMATCH": "标识符指向题名不同的另一篇文献",
        "ARXIV_TITLE_MISMATCH": "引用的 arXiv 记录与提交的题名不一致",
        "ARXIV_DOI_MISMATCH": "arXiv 记录的 DOI 与提交的 DOI 不一致，请核对所引版本",
        "FOLLOWUP_SUPPORTED": "进一步复核已取得支持证据",
        "NON_PAPER_UNKNOWN": (
            "疑似软件、网页或文档等非论文资源（{signals}）；论文数据库通常不收录，请打开链接或官网确认是否存在"
        ),
        "BOOK_UNVERIFIED_UNKNOWN": (
            "图书/专著条目在学术论文数据库中覆盖有限，暂无法仅凭论文检索确认存在性，请核对 ISBN 或出版商目录"
        ),
        "BOOK_CHECKED_NOT_FOUND": (
            "已在 Open Library 及 {count} 个学术文献库检索该图书/专著，但均未找到匹配记录，请核对 ISBN 或出版商目录"
        ),
        "GITHUB_URL_NOT_FOUND": (
            "已直接核查所引用的 GitHub 仓库链接，返回不存在或 404，请确认仓库地址是否拼写错误或已失效"
        ),
        "URL_NOT_FOUND": (
            "已直接访问所引用链接，但页面返回 404 不存在，请确认链接是否有效"
        ),
        "YEAR_EXTREME_MISMATCH": (
            "出版年份与来源相差过大（提交 {given}，来源 {actual}，相差 {diff} 年），请核对是否为不同文献或错误年份"
        ),
        "PDF_GLUED_UNKNOWN": "题名疑似包含 PDF 提取粘连伪影（长连续无空格词段），暂无法确认文献存在性，请对照原文核对",
        "NEAR_TITLE_NO_OVERLAP": "存在题名几乎相同的文献「{title}」，但未能确认两份署名一致",
        "MULTI_SOURCE_NOT_FOUND": "已完成检索的 {count} 个来源均未找到匹配记录",
        "MULTI_SOURCE_NOT_FOUND_FAILED": "（另有 {failed} 个来源未能访问）",
        "PRIMARY_REGISTRY_UNAVAILABLE": (
            "核心综合文献库（Crossref/OpenAlex）未完成查询，无法仅凭领域/预印本库判定文献不存在"
        ),
        "GENERIC_NOT_FOUND": "已完成检索的数据库均未找到匹配记录",
        "GENERIC_SHORT_TITLE": (
            "题名过于常见（{words} 个词），匹配到的可能是同名文献；请补充 DOI 或 arXiv 编号后复核"
        ),
        "AUTHOR_MAJORITY_MISMATCH": "{prefix}题名一致或相近，但至少半数作者与来源不一致（{wrong}/{declared} 位）",
        "AUTHOR_SIGNIFICANT_MISMATCH": "{prefix}题名一致或相近，但多位或较高比例作者与来源不一致（{wrong}/{declared} 位），请核对原始署名",
        "AUTHOR_PARTIAL_MISMATCH": "{prefix}少数作者与来源不一致（{wrong}/{declared} 位），可能是姓名格式或署名错误",
        "AUTHOR_CONFLICT_NEUTRAL": "{prefix}题名一致或相近，但作者名单与来源存在冲突，请核对原始署名",
        "TITLE_MISMATCH_MED": "找到的最接近文献题名存在关键差异（否定词、反义词、编号或整体不同）",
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
        "PREPRINT_ARXIV_DOI_LOW": (
            "题名与作者一致，但来源匹配到了该文献的 arXiv 预印本 DOI（10.48550/arXiv.*），"
            "与提交的正式出版商 DOI 不同；请核对版本对应的 DOI"
        ),
        "ZENODO_SINGLE_UPLOADER_LOW": (
            "Zenodo 制品记录（10.5281/zenodo.*）仅登记了 1 位上传者且已与提交作者匹配，"
            "其余合著者可能未在 Zenodo 完整列出，请核对原文署名"
        ),
        "HF_DOI_TITLE_LOW": (
            "记录属于 Hugging Face 模型/数据集 DOI（10.57967/hf/*），仓库名称/版本号尾缀可能与引用描述不同，请核对模型卡页面"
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
        "RES_NVD_CVE": "URL points to a NIST National Vulnerability Database record matching the cited CVE identifier",
        "RES_HF_DOI": "DOI belongs to Hugging Face model/dataset prefix (10.57967/hf/*)",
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
        "BOOK_UNVERIFIED_UNKNOWN": (
            "Book/monograph entries have limited coverage in academic paper registries; "
            "verify via ISBN or publisher catalog"
        ),
        "BOOK_CHECKED_NOT_FOUND": (
            "Book/monograph was searched in Open Library and {count} scholarly registries with no match; "
            "verify ISBN or publisher catalog"
        ),
        "GITHUB_URL_NOT_FOUND": (
            "Cited GitHub repository URL was checked directly and returned not found / 404; "
            "verify the repository link"
        ),
        "URL_NOT_FOUND": (
            "Cited URL was checked directly and returned HTTP 404 / not found; verify the link"
        ),
        "YEAR_EXTREME_MISMATCH": (
            "Publication year differs substantially from source (submitted {given}, source {actual}; "
            "off by {diff} years); verify whether this is a different work or fabricated year"
        ),
        "PDF_GLUED_UNKNOWN": (
            "Title appears to contain glued-word PDF extraction artifacts; "
            "cannot determine existence without checking the original source"
        ),
        "NEAR_TITLE_NO_OVERLAP": (
            "A work with a nearly identical title exists ('{title}'), but the author match is uncertain"
        ),
        "MULTI_SOURCE_NOT_FOUND": "No matching record found across {count} completed title searches",
        "MULTI_SOURCE_NOT_FOUND_FAILED": " ({failed} additional sources failed to respond)",
        "PRIMARY_REGISTRY_UNAVAILABLE": (
            "Core general registries (Crossref/OpenAlex) did not complete; "
            "cannot infer non-existence from specialized or preprint sources alone"
        ),
        "GENERIC_NOT_FOUND": "No matching record found across completed database searches",
        "GENERIC_SHORT_TITLE": (
            "Title is very short ({words} words) and may collide with a namesake; "
            "add a DOI or arXiv ID to verify"
        ),
        "AUTHOR_MAJORITY_MISMATCH": (
            "{prefix}Title matches or is similar, but at least half of the authors differ "
            "({wrong}/{declared} unmatched)"
        ),
        "AUTHOR_SIGNIFICANT_MISMATCH": (
            "{prefix}Title matches or is similar, but a substantial share of authors differ "
            "({wrong}/{declared} unmatched); verify original authorship"
        ),
        "AUTHOR_PARTIAL_MISMATCH": (
            "{prefix}A small share of authors differ from source ({wrong}/{declared} unmatched); "
            "check spelling or attribution"
        ),
        "AUTHOR_CONFLICT_NEUTRAL": (
            "{prefix}Title matches or is similar, but the author list conflicts with the source; "
            "verify original authorship"
        ),
        "TITLE_MISMATCH_MED": (
            "Closest matched record differs critically in title (negation, polarity, numbering, or overall text)"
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
        "PREPRINT_ARXIV_DOI_LOW": (
            "Title and authors match, but the source matched the work's arXiv preprint DOI "
            "(10.48550/arXiv.*) rather than the submitted publisher DOI; verify edition DOI"
        ),
        "ZENODO_SINGLE_UPLOADER_LOW": (
            "Zenodo artifact deposit (10.5281/zenodo.*) lists only 1 uploader who matches the "
            "submitted authors; coauthors may simply be omitted in the Zenodo record"
        ),
        "HF_DOI_TITLE_LOW": (
            "Record uses a Hugging Face model/dataset DOI (10.57967/hf/*); repository slug or "
            "version suffix may differ from the citation description, so verify the model card"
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


def _has_academic_venue(fields: dict[str, Any]) -> bool:
    """Return True when journal/booktitle names a genuine academic venue (not a platform blurb)."""
    venue = str(fields.get("journal") or fields.get("booktitle") or "").strip()
    return bool(venue) and is_known_academic_venue(venue)


def _is_hf_doi(doi: str) -> bool:
    return normalize_doi(doi).casefold().startswith("10.57967/hf/")


def resource_reasons(result: dict[str, Any], *, lang: str = "zh") -> list[str]:
    """Detect STRONG non-paper resource signals ONLY (never broad CS title keywords)."""
    resolved_lang = normalize_lang(lang)
    fields = _entry_fields(result)
    signals: list[str] = []
    kind = str(fields.get("ENTRYTYPE") or "").casefold()
    if kind in _NON_PAPER_TYPES:
        signals.append(_msg("RES_TYPE", resolved_lang))

    bib_doi = str(fields.get("doi") or result.get("bib_doi") or "").strip()
    api_doi = str((result.get("api_data") or {}).get("doi") or "").strip()
    if _is_hf_doi(bib_doi) or _is_hf_doi(api_doi):
        signals.append(_msg("RES_HF_DOI", resolved_lang))

    has_academic_id = bool(
        (bib_doi and not _is_hf_doi(bib_doi)) or extract_arxiv_id(fields)
    )
    if has_academic_id or _has_academic_venue(fields):
        return signals

    url = str(fields.get("url") or "").strip()
    if not url:
        if kind == "misc" and not any(
            fields.get(name) for name in ("eprint", "pmid", "pmcid", "isbn", "issn")
        ):
            howpublished = str(fields.get("howpublished") or "").strip()
            note = str(fields.get("note") or "").strip()
            if _HF_HOWPUBLISHED_RE.fullmatch(howpublished):
                signals.append(_msg("RES_HF", resolved_lang))
            elif (match := _NVD_RECORD_RE.fullmatch(note)) and (
                match.group(1).casefold() == str(fields.get("title") or "").strip().casefold()
            ):
                signals.append(_msg("RES_NVD_CVE", resolved_lang))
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


def _make_risk(
    level: str,
    reasons: list[str],
    reason_codes: list[str],
    lang: str,
) -> dict[str, Any]:
    dedup_codes = list(dict.fromkeys(code for code in reason_codes if code))
    return {
        "level": level,
        "label": risk_label(level, lang),
        "reasons": reasons,
        "reason_codes": dedup_codes,
    }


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
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    high: list[tuple[str, str]] = []
    medium: list[tuple[str, str]] = []
    if is_retracted:
        high.append(("RETRACTED", _msg("RETRACTED", lang)))
    if "ARXIV_NOT_FOUND" in codes:
        high.append(("ARXIV_NOT_FOUND", _msg("ARXIV_NOT_FOUND", lang)))
    if "ARXIV_MISMATCH" in codes:
        high.append(("ARXIV_MISMATCH", _msg("ARXIV_MISMATCH", lang)))
    if doi and registry.get("crossref") == "no_match" and registry.get("datacite") == "no_match":
        high.append(("DOI_ABSENT", _msg("DOI_ABSENT", lang)))
    if via_identifier and "TITLE_MISMATCH" in codes and not exempt_glued_title_mismatch:
        high.append(("ID_TITLE_MISMATCH", _msg("ID_TITLE_MISMATCH", lang)))
    if "TITLE_MISMATCH" in secondary_codes:
        high.append(("ARXIV_TITLE_MISMATCH", _msg("ARXIV_TITLE_MISMATCH", lang)))
    if "DOI_MISMATCH" in secondary_codes:
        medium.append(("ARXIV_DOI_MISMATCH", _msg("ARXIV_DOI_MISMATCH", lang)))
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


def _openlibrary_checked_not_found(trace: list[dict[str, Any]]) -> bool:
    """Return True when Open Library was explicitly searched and returned no_match without failing."""
    saw_no_match = False
    for item in trace:
        if not isinstance(item, dict):
            continue
        if item.get("source") in {"openlibrary_title", "openlibrary"}:
            outcome = str(item.get("outcome") or "")
            if outcome == "failed":
                return False
            if outcome in {"no_match", "not_found"}:
                saw_no_match = True
    return saw_no_match


def _resource_url_explicitly_missing(
    result: dict[str, Any],
    fields: dict[str, Any],
) -> tuple[bool, bool]:
    """Return (explicitly_missing, is_github_url) when direct URL/GitHub checks returned 404/not-found."""
    trace = result.get("source_trace") or []
    url = str(fields.get("url") or "").strip()
    is_github = bool(url and github_repository(url))
    github_outcomes: list[str] = []
    webpage_outcomes: list[str] = []
    explicit_404 = False

    for item in trace:
        if not isinstance(item, dict):
            continue
        src = str(item.get("source") or "")
        if src not in {"github", "webpage"}:
            continue
        outcome = str(item.get("outcome") or "")
        if src == "github":
            github_outcomes.append(outcome)
        else:
            webpage_outcomes.append(outcome)
        http_status = item.get("http_status") or item.get("status_code")
        reason_text = str(item.get("reason") or item.get("error") or "")
        if (
            http_status == 404
            or outcome == "not_found"
            or bool(re.search(r"\b404\b", reason_text))
        ):
            explicit_404 = True

    if explicit_404:
        return True, is_github
    if (
        is_github
        and github_outcomes
        and webpage_outcomes
        and "failed" not in github_outcomes
        and "failed" not in webpage_outcomes
        and all(o in {"no_match", "not_found"} for o in github_outcomes)
        and all(o in {"no_match", "not_found"} for o in webpage_outcomes)
    ):
        return True, True
    return False, is_github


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
) -> tuple[dict[str, Any] | None, list[tuple[str, str]], list[tuple[str, str]]]:
    """Triage NOT_FOUND/UNVERIFIED entries without api_data."""
    if status not in {"NOT_FOUND", "UNVERIFIED"} or result.get("api_data"):
        return None, [], []

    high: list[tuple[str, str]] = []
    medium: list[tuple[str, str]] = []

    if not has_high:
        if is_pdf_glued_title(raw_title) or "PDF_GLUED_EXTRACTION" in codes:
            return (
                _make_risk(
                    "unknown",
                    [_msg("PDF_GLUED_UNKNOWN", lang)],
                    ["PDF_GLUED_UNKNOWN"],
                    lang,
                ),
                [],
                [],
            )
        fields = _entry_fields(result)
        kind = str(fields.get("ENTRYTYPE") or "").casefold()
        has_id = bool(
            str(fields.get("doi") or result.get("bib_doi") or "").strip()
            or extract_arxiv_id(fields)
        )
        trace = result.get("source_trace") or []
        if kind in _BOOK_TYPES and not has_id:
            primary_no_match = any(src in PRIMARY_GENERAL_REGISTRIES for src in no_match_sources)
            if (
                _openlibrary_checked_not_found(trace)
                and len(no_match_sources) >= NOT_FOUND_QUORUM
                and primary_no_match
            ):
                return (
                    None,
                    [],
                    [
                        (
                            "BOOK_CHECKED_NOT_FOUND",
                            _msg("BOOK_CHECKED_NOT_FOUND", lang, count=len(no_match_sources)),
                        )
                    ],
                )
            return (
                _make_risk(
                    "unknown",
                    [_msg("BOOK_UNVERIFIED_UNKNOWN", lang)],
                    ["BOOK_UNVERIFIED_UNKNOWN"],
                    lang,
                ),
                [],
                [],
            )
        signals = resource_reasons(result, lang=lang)
        if signals:
            explicitly_missing, is_github = _resource_url_explicitly_missing(result, fields)
            if explicitly_missing:
                msg_key = "GITHUB_URL_NOT_FOUND" if is_github else "URL_NOT_FOUND"
                return None, [], [(msg_key, _msg(msg_key, lang))]
            sep = "、" if lang == "zh" else "; "
            return (
                _make_risk(
                    "unknown",
                    [_msg("NON_PAPER_UNKNOWN", lang, signals=sep.join(signals))],
                    ["NON_PAPER_UNKNOWN"],
                    lang,
                ),
                [],
                [],
            )

    if near_titles and distinctive:
        medium.append(
            (
                "NEAR_TITLE_NO_OVERLAP",
                _msg("NEAR_TITLE_NO_OVERLAP", lang, title=near_titles[0].get("title", "")),
            )
        )
    elif len(no_match_sources) >= NOT_FOUND_QUORUM:
        primary_completed_no_match = any(
            src in PRIMARY_GENERAL_REGISTRIES for src in no_match_sources
        ) or any(
            isinstance(item, dict)
            and item.get("source") in PRIMARY_GENERAL_REGISTRIES
            and item.get("outcome") == "no_match"
            for item in (result.get("source_trace") or [])
        )
        if status == "UNVERIFIED" and not primary_completed_no_match:
            if not has_high:
                return (
                    _make_risk(
                        "unknown",
                        [_msg("PRIMARY_REGISTRY_UNAVAILABLE", lang)],
                        ["PRIMARY_REGISTRY_UNAVAILABLE"],
                        lang,
                    ),
                    [],
                    [],
                )
        else:
            reason = _msg("MULTI_SOURCE_NOT_FOUND", lang, count=len(no_match_sources))
            if failed:
                reason += _msg("MULTI_SOURCE_NOT_FOUND_FAILED", lang, failed=len(failed))
            high.append(("MULTI_SOURCE_NOT_FOUND", reason))
    elif status == "NOT_FOUND" and not title_outcomes:
        high.append(("GENERIC_NOT_FOUND", _msg("GENERIC_NOT_FOUND", lang)))
    return None, high, medium


def _is_zenodo_single_uploader_match(
    comparison: dict[str, Any],
    mismatch: dict[str, Any],
    wrong: int | None,
    declared: int | None,
) -> bool:
    """Return True when a Zenodo deposit lists only 1 uploader who matched the BibTeX authors."""
    api_data = comparison.get("api_data") or {}
    api_doi = normalize_doi(str(api_data.get("doi") or "")).casefold()
    if not api_doi.startswith("10.5281/zenodo."):
        return False

    source_count = mismatch.get("source_count")
    if not isinstance(source_count, int) or isinstance(source_count, bool):
        raw_src = api_data.get("authors")
        if not isinstance(raw_src, list):
            raw_src = (comparison.get("checks") or {}).get("authors", {}).get("source_value")
        source_count = (
            len([a for a in raw_src if isinstance(a, str) and a.strip()])
            if isinstance(raw_src, list)
            else 0
        )

    matched_count = mismatch.get("matched_count")
    if not isinstance(matched_count, int) or isinstance(matched_count, bool):
        if (
            isinstance(declared, int)
            and not isinstance(declared, bool)
            and isinstance(wrong, int)
            and not isinstance(wrong, bool)
        ):
            matched_count = max(0, declared - wrong)
        else:
            matched_count = 0

    return source_count == 1 and matched_count == 1


def _valid_year_int(value: Any) -> int | None:
    text = str(value or "").strip()
    if re.fullmatch(r"[1-9]\d{3}", text):
        return int(text)
    return None


def _is_book_review_collision(
    result: dict[str, Any],
    api_data: dict[str, Any],
    fields: dict[str, Any],
    codes: set[str],
    *,
    via_identifier: bool,
) -> bool:
    """Guard real @book entries matched against later journal book reviews with 0 author overlap."""
    if via_identifier or not api_data or "AUTHOR_MISMATCH" not in codes:
        return False
    kind = str(fields.get("ENTRYTYPE") or "").casefold()
    has_isbn = bool(str(fields.get("isbn") or "").strip())
    has_publisher_only = (
        bool(str(fields.get("publisher") or "").strip())
        and not str(fields.get("journal") or "").strip()
        and not str(fields.get("booktitle") or "").strip()
    )
    if not (kind in _BOOK_TYPES or has_isbn or has_publisher_only):
        return False

    crossref_type = str(api_data.get("crossref_type") or "").casefold()
    api_entry_type = str(api_data.get("entry_type") or "").casefold()
    is_journal_article = crossref_type == "journal-article" or (
        not crossref_type and api_entry_type == "article"
    )
    if not is_journal_article:
        return False

    entry_year = _valid_year_int(fields.get("year") or result.get("bib_year"))
    source_year = _valid_year_int(api_data.get("year"))
    if entry_year is None or source_year is None or source_year <= entry_year:
        return False

    mismatch = next(
        (
            item
            for item in (result.get("issue_details") or [])
            if isinstance(item, dict) and item.get("code") == "AUTHOR_MISMATCH"
        ),
        None,
    )
    if not mismatch:
        return False
    matched_count = mismatch.get("matched_count")
    if isinstance(matched_count, int) and not isinstance(matched_count, bool):
        return matched_count == 0
    wrong = mismatch.get("unmatched_count")
    declared = mismatch.get("declared_count")
    if (
        isinstance(wrong, int)
        and not isinstance(wrong, bool)
        and isinstance(declared, int)
        and not isinstance(declared, bool)
        and declared > 0
    ):
        return wrong == declared
    return False


def _declared_names_for_mismatch(
    comparison: dict[str, Any],
    mismatch: dict[str, Any],
) -> list[str]:
    is_editor = mismatch.get("code") == "EDITOR_MISMATCH"
    raw = mismatch.get("input_value")
    if not isinstance(raw, str) or not raw.strip():
        fields = _entry_fields(comparison)
        raw = str(fields.get("editor" if is_editor else "author") or comparison.get("bib_authors") or "")
    return [
        name
        for name in split_authors(raw)
        if name and name.strip().casefold() not in {"others", "et al", "et al.", "等"}
    ]


def _source_names_for_mismatch(
    comparison: dict[str, Any],
    mismatch: dict[str, Any],
) -> list[str]:
    is_editor = mismatch.get("code") == "EDITOR_MISMATCH"
    raw = mismatch.get("source_value")
    if not isinstance(raw, list) or not raw:
        api_data = comparison.get("api_data") or {}
        raw = api_data.get("editors" if is_editor else "authors") or []
    return [name for name in raw if isinstance(name, str) and name.strip()]


def _alternative_candidate_shares_author(
    comparison: dict[str, Any],
    mismatch: dict[str, Any],
) -> bool:
    """Return True if any non-selected candidate in comparison['candidates'] shares a declared author."""
    candidates = comparison.get("candidates") or []
    if not isinstance(candidates, list) or not candidates:
        return False
    declared = _declared_names_for_mismatch(comparison, mismatch)
    if not declared:
        return False
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        if cand.get("selection") == "selected":
            continue
        cand_authors = cand.get("authors") or []
        if not isinstance(cand_authors, list) or not cand_authors:
            continue
        for left in declared:
            for right in cand_authors:
                if isinstance(right, str) and same_person(left, right):
                    return True
    return False


def _surname_has_fuzzy_match(unmatched_name: str, source_families: list[str]) -> bool:
    u_fam = parse_author(unmatched_name).family
    if not u_fam or not source_families:
        return False
    for s_fam in source_families:
        if not s_fam:
            continue
        if u_fam == s_fam or u_fam.replace(" ", "") == s_fam.replace(" ", ""):
            return True
        if min(len(u_fam), len(s_fam)) >= 5 and fuzz.ratio(u_fam, s_fam) >= 80:
            return True
    return False


def _has_unmatched_nonfuzzy_surname(
    comparison: dict[str, Any],
    mismatch: dict[str, Any],
) -> bool:
    """Return True when at least one unmatched author surname has no fuzzy match in source authors."""
    source_names = _source_names_for_mismatch(comparison, mismatch)
    if not source_names:
        return True
    source_families = [parse_author(name).family for name in source_names]
    unmatched = mismatch.get("unmatched_authors")
    if not isinstance(unmatched, list) or not unmatched:
        declared = _declared_names_for_mismatch(comparison, mismatch)
        unmatched = [
            name
            for name in declared
            if not any(same_person(name, src) for src in source_names)
        ]
    if not unmatched:
        return True
    return any(not _surname_has_fuzzy_match(str(name), source_families) for name in unmatched)


def _triage_author_mismatch(
    comparison: dict[str, Any],
    *,
    prefix: str,
    distinctive: bool,
    via_identifier: bool,
    title_words: int,
    lang: str,
    medium: list[tuple[str, str]],
    low: list[tuple[str, str]],
) -> None:
    """Evaluate AUTHOR_MISMATCH and EDITOR_MISMATCH when title is matched or needs_review."""
    mismatches = [
        item
        for item in (comparison.get("issue_details") or [])
        if isinstance(item, dict) and item.get("code") in {"AUTHOR_MISMATCH", "EDITOR_MISMATCH"}
    ]
    if not mismatches:
        return
    title_state = (comparison.get("checks") or {}).get("title", {}).get("state")
    if title_state not in {"matched", "needs_review"}:
        return

    for mismatch in mismatches:
        wrong = mismatch.get("unmatched_count")
        declared = mismatch.get("declared_count")
        if (
            mismatch.get("code") == "AUTHOR_MISMATCH"
            and _is_zenodo_single_uploader_match(comparison, mismatch, wrong, declared)
        ):
            low.append(("ZENODO_SINGLE_UPLOADER_LOW", _msg("ZENODO_SINGLE_UPLOADER_LOW", lang)))
            continue
        has_valid_counts = (
            isinstance(wrong, int)
            and not isinstance(wrong, bool)
            and isinstance(declared, int)
            and not isinstance(declared, bool)
            and declared > 0
        )

        if not distinctive and not via_identifier:
            if (
                has_valid_counts
                and wrong == declared
                and not _alternative_candidate_shares_author(comparison, mismatch)
            ):
                medium.append(
                    (
                        "AUTHOR_MAJORITY_MISMATCH",
                        _msg(
                            "AUTHOR_MAJORITY_MISMATCH",
                            lang,
                            prefix=prefix,
                            wrong=wrong,
                            declared=declared,
                        ),
                    )
                )
            else:
                low.append(
                    ("GENERIC_SHORT_TITLE", _msg("GENERIC_SHORT_TITLE", lang, words=title_words))
                )
        elif has_valid_counts:
            ratio = wrong / declared
            if ratio >= 0.5:
                medium.append(
                    (
                        "AUTHOR_MAJORITY_MISMATCH",
                        _msg(
                            "AUTHOR_MAJORITY_MISMATCH",
                            lang,
                            prefix=prefix,
                            wrong=wrong,
                            declared=declared,
                        ),
                    )
                )
            elif declared >= 2 and ratio >= 0.30:
                medium.append(
                    (
                        "AUTHOR_SIGNIFICANT_MISMATCH",
                        _msg(
                            "AUTHOR_SIGNIFICANT_MISMATCH",
                            lang,
                            prefix=prefix,
                            wrong=wrong,
                            declared=declared,
                        ),
                    )
                )
            elif (
                declared <= 4
                and wrong >= 1
                and _has_unmatched_nonfuzzy_surname(comparison, mismatch)
            ):
                medium.append(
                    (
                        "AUTHOR_SIGNIFICANT_MISMATCH",
                        _msg(
                            "AUTHOR_SIGNIFICANT_MISMATCH",
                            lang,
                            prefix=prefix,
                            wrong=wrong,
                            declared=declared,
                        ),
                    )
                )
            else:
                low.append(
                    (
                        "AUTHOR_PARTIAL_MISMATCH",
                        _msg(
                            "AUTHOR_PARTIAL_MISMATCH",
                            lang,
                            prefix=prefix,
                            wrong=wrong,
                            declared=declared,
                        ),
                    )
                )
        else:
            medium.append(
                ("AUTHOR_CONFLICT_NEUTRAL", _msg("AUTHOR_CONFLICT_NEUTRAL", lang, prefix=prefix))
            )


def _finalize_risk(
    *,
    status: str,
    high: list[tuple[str, str]],
    medium: list[tuple[str, str]],
    low: list[tuple[str, str]],
    pending_constraints: set[str],
    searched_count: int,
    failed_count: int,
    lang: str,
    extra_low_codes: list[str] | None = None,
) -> dict[str, Any]:
    if high:
        combined = high + medium
        level = "high"
        reasons = [msg for _, msg in combined]
        reason_codes = [code for code, _ in combined]
    elif medium:
        level = "medium"
        reasons = [msg for _, msg in medium]
        reason_codes = [code for code, _ in medium]
    elif low:
        level = "low"
        reasons = [msg for _, msg in low]
        reason_codes = [code for code, _ in low]
        if extra_low_codes:
            reason_codes.extend(extra_low_codes)
    elif status == "OK" and not pending_constraints:
        level = "none"
        reasons = []
        reason_codes = []
    else:
        level = "unknown"
        if pending_constraints:
            sep = "、" if lang == "zh" else ", "
            sorted_pending = sorted(pending_constraints)
            reasons = [_msg("PENDING_CONSTRAINTS", lang, codes=sep.join(sorted_pending))]
            reason_codes = ["PENDING_CONSTRAINTS", *sorted_pending]
        else:
            reasons = [
                _msg("INCOMPLETE_SEARCH", lang, searched=searched_count, failed=failed_count)
            ]
            reason_codes = ["INCOMPLETE_SEARCH"]
    return _make_risk(level, reasons, reason_codes, lang)


def _is_preprint_arxiv_doi_mismatch(
    result: dict[str, Any],
    api_data: dict[str, Any],
    codes: set[str],
) -> bool:
    """Return True when DOI_MISMATCH is only an arXiv DataCite DOI on the exact same paper."""
    if "DOI_MISMATCH" not in codes or "AUTHOR_MISMATCH" in codes or "TITLE_MISMATCH" in codes:
        return False
    if "ARXIV_NOT_FOUND" in codes or "ARXIV_MISMATCH" in codes:
        return False
    api_doi = normalize_doi(str(api_data.get("doi") or "")).casefold()
    if not api_doi.startswith("10.48550/arxiv."):
        return False
    checks = result.get("checks") or {}
    title_ok = checks.get("title", {}).get("state") == "matched"
    authors_ok = checks.get("authors", {}).get("state") in {"matched", "needs_review"}
    return title_ok and authors_ok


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
    is_hf_doi_resource: bool,
    lang: str,
    high: list[tuple[str, str]],
    medium: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Triage matched-record title/author/DOI/GitHub/PDF-suffix differences."""
    low: list[tuple[str, str]] = []
    if is_github_citation and (
        {"TITLE_MISMATCH", "AUTHOR_MISMATCH", "SOFTWARE_CITATION_TARGET_CHOICE"} & codes
    ):
        low.append(("GITHUB_CITATION_TARGET", _msg("GITHUB_CITATION_TARGET", lang)))
    if "PDF_TITLE_SUFFIX_GLUED" in codes or (extraction_glued_suffix and "TITLE_MISMATCH" in codes):
        low.append(("PDF_SUFFIX_GLUED_LOW", _msg("PDF_SUFFIX_GLUED_LOW", lang)))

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
    fields = _entry_fields(result)
    bib_doi = str(fields.get("doi") or result.get("bib_doi") or "").strip()
    has_academic_id = bool(
        (bib_doi and not _is_hf_doi(bib_doi)) or extract_arxiv_id(fields)
    )
    is_web_source = (
        result.get("source") in {"webpage", "page_metadata"}
        or api_data.get("source") in {"webpage", "page_metadata"}
    )
    is_reachable_standalone_webpage = (
        is_web_source
        and bool(result.get("api_data"))
        and not via_identifier
        and not has_academic_id
        and not _has_academic_venue(fields)
        and (bool(str(fields.get("url") or "").strip()) or bool(resource_reasons(result, lang=lang)))
    )
    if is_reachable_standalone_webpage and "TITLE_MISMATCH" in codes and not is_github_repo_fallback:
        low.append(("NON_PAPER_WEBPAGE_TITLE", _msg("NON_PAPER_WEBPAGE_TITLE", lang)))
    if is_hf_doi_resource and "TITLE_MISMATCH" in codes:
        low.append(("HF_DOI_TITLE_LOW", _msg("HF_DOI_TITLE_LOW", lang)))
    if (
        "TITLE_MISMATCH" in codes
        and not via_identifier
        and bool(result.get("api_data"))
        and not is_github_repo_fallback
        and not is_github_citation
        and not is_reachable_standalone_webpage
        and not is_hf_doi_resource
        and not extraction_glued_suffix
    ):
        medium.append(("TITLE_MISMATCH_MED", _msg("TITLE_MISMATCH_MED", lang)))
    if "DOI_MISMATCH" in codes and not high:
        if _is_preprint_arxiv_doi_mismatch(result, api_data, codes):
            low.append(("PREPRINT_ARXIV_DOI_LOW", _msg("PREPRINT_ARXIV_DOI_LOW", lang)))
        else:
            medium.append(("DOI_CONFLICT", _msg("DOI_MISMATCH_MED", lang)))
    entry_kind = str(fields.get("ENTRYTYPE") or "").casefold()
    api_crossref_type = str(api_data.get("crossref_type") or "").casefold()
    api_entry_type = str(api_data.get("entry_type") or "").casefold()
    is_book_reprint_source = api_crossref_type in {
        "book",
        "book-chapter",
        "monograph",
        "edited-book",
        "reference-book",
    } or api_entry_type in {"book", "inbook", "incollection", "booklet"}
    is_extraction_review = bool(fields.get("_extraction_review") or result.get("_extraction_review"))
    if (
        "YEAR_DIFFERENCE" in codes
        and entry_kind not in _BOOK_TYPES
        and (distinctive or via_identifier)
        and not is_extraction_review
        and status != "UNVERIFIED"
        and not (codes & {"INPUT_AUTHORS_MISSING", "SOURCE_AUTHORS_MISSING", "CANDIDATE_AMBIGUOUS"})
        and not is_github_citation
        and not is_reachable_standalone_webpage
        and not is_hf_doi_resource
    ):
        year_issue = next(
            (
                item
                for item in (result.get("issue_details") or [])
                if isinstance(item, dict) and item.get("code") == "YEAR_DIFFERENCE"
            ),
            None,
        )
        year_check = (result.get("checks") or {}).get("year") or {}
        given_y = _valid_year_int(
            (year_issue or {}).get("input_value") or year_check.get("input_value")
        )
        actual_y = _valid_year_int(
            (year_issue or {}).get("source_value") or year_check.get("source_value")
        )
        checks_map = result.get("checks") or {}
        matched_anthology_reprint = (
            is_book_reprint_source
            and given_y is not None
            and actual_y is not None
            and actual_y > given_y
            and (checks_map.get("title") or {}).get("state") == "matched"
            and (checks_map.get("authors") or {}).get("state") == "matched"
        )
        if (
            given_y is not None
            and actual_y is not None
            and abs(given_y - actual_y) >= 5
            and not matched_anthology_reprint
        ):
            medium.append(
                (
                    "YEAR_EXTREME_MISMATCH",
                    _msg(
                        "YEAR_EXTREME_MISMATCH",
                        lang,
                        given=given_y,
                        actual=actual_y,
                        diff=abs(given_y - actual_y),
                    ),
                )
            )
    if status in {"WARNING", "ERROR"} and not high and not medium and not low:
        sep = "、" if lang == "zh" else ", "
        low.append(
            (
                "BIB_SLIP",
                _msg(
                    "BIB_SLIP",
                    lang,
                    codes=sep.join(sorted(code for code in codes if code)[:4]),
                ),
            )
        )
    return low


def assess_risk(result: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]:
    """Return {'level': RiskLevel, 'label': str, 'reasons': list[str], 'reason_codes': list[str]}."""
    resolved_lang = normalize_lang(lang)
    status = str(result.get("status") or "")
    codes = _issue_codes(result)
    if (result.get("locator_lookup") or result.get("manual_only")) and status == "UNVERIFIED" and "RETRACTED" not in codes:
        reason_code = (
            "LOCATOR_LOOKUP_UNVERIFIED"
            if result.get("locator_lookup")
            else "MANUAL_VERIFICATION_REQUIRED"
        )
        return _make_risk(
            "unknown",
            list(result.get("issues") or [])[:1],
            [reason_code],
            resolved_lang,
        )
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
    norm_title = normalize_title(raw_title)
    title_words = len(norm_title.split())
    cjk_chars = len(_CJK_CHAR_RE.findall(norm_title))
    distinctive = (
        not title_words
        or title_words >= DISTINCTIVE_TITLE_WORDS
        or cjk_chars >= DISTINCTIVE_CJK_CHARS
    )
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
    api_doi = str(api_data.get("doi") or "").strip()
    is_hf_doi_resource = _is_hf_doi(api_doi) or _is_hf_doi(doi)
    hf_same_doi = _is_hf_doi(api_doi) and (
        not doi or normalize_doi(doi).casefold() == normalize_doi(api_doi).casefold()
    )

    high, medium = _identifier_and_retraction_reasons(
        codes=codes,
        secondary_codes=secondary_codes,
        doi=doi,
        registry=registry,
        via_identifier=via_identifier,
        is_retracted=is_retracted,
        exempt_glued_title_mismatch=extraction_glued_suffix or hf_same_doi,
        lang=resolved_lang,
    )
    pending_constraints = _pending_followup_constraints(result, codes, secondary_codes, review)
    if (
        review.get("completed")
        and review.get("outcome") == "SUPPORTED"
        and not pending_constraints
        and not is_retracted
    ):
        return _make_risk(
            "none",
            [_msg("FOLLOWUP_SUPPORTED", resolved_lang)],
            ["FOLLOWUP_SUPPORTED"],
            resolved_lang,
        )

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

    if (
        not high
        and not is_retracted
        and _is_book_review_collision(
            result, api_data, fields, codes, via_identifier=via_identifier
        )
    ):
        return _make_risk(
            "unknown",
            [_msg("BOOK_UNVERIFIED_UNKNOWN", resolved_lang)],
            ["BOOK_UNVERIFIED_UNKNOWN"],
            resolved_lang,
        )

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
        is_hf_doi_resource=is_hf_doi_resource,
        lang=resolved_lang,
        high=high,
        medium=medium,
    )

    extra_low_codes = ["CANDIDATE_AMBIGUOUS"] if "CANDIDATE_AMBIGUOUS" in codes else []
    return _finalize_risk(
        status=status,
        high=high,
        medium=medium,
        low=low,
        pending_constraints=pending_constraints,
        searched_count=len(searched),
        failed_count=len(failed),
        lang=resolved_lang,
        extra_low_codes=extra_low_codes,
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
