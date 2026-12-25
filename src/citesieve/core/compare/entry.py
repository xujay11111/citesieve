"""Structured field-level comparison between a BibTeX entry and source metadata."""

from __future__ import annotations

import re
from typing import Any

from rapidfuzz import fuzz

from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi
from citesieve.core.compare.title import (
    extract_title_numbers,
    is_pdf_glued_title,
    is_title_with_glued_suffix,
    normalize_title,
    title_spacing_variant,
    title_word_difference,
)
from citesieve.core.compare.venues import canonical_venue_match, normalize_venue
from citesieve.core.names import author_checks, normalize_name
from citesieve.i18n import normalize_lang, t

DEFAULT_TITLE_THRESHOLD = 82
DEFAULT_AUTHOR_THRESHOLD = 72

_EDITOR_CREDIT_TYPES = frozenset(
    {"book", "inbook", "collection", "proceedings", "mvbook", "mvcollection", "mvproceedings"}
)
_PREPRINT_SOURCES = frozenset(
    {"arxiv", "arxiv_title", "arxiv_abstract_html", "arxiv_version_html", "datacite_arxiv"}
)
_PREPRINT_VENUES = frozenset({"arxiv", "arxiv preprint", "corr", "biorxiv", "medrxiv", "preprint"})
_PUBLISHED_SOURCES = frozenset(
    {
        "crossref",
        "crossref_title",
        "crossref_follow_up",
        "openalex",
        "openalex_title",
        "openreview",
        "openreview_title",
        "acl_anthology",
        "acl_anthology_title",
        "dblp",
        "dblp_title",
        "semantic_scholar",
        "semantic_scholar_title",
    }
)

_MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "SOURCE_TITLE_MISSING": "来源元数据缺少标题，无法完成核验。",
        "INPUT_TITLE_MISSING": "BibTeX 中缺少标题字段。",
        "TITLE_SPACING_VARIANT": (
            "来源标题仅空格或词边界与输入不同，请对照原文确认拼写；字符序列相同不代表已确认文献身份。"
        ),
        "WEBPAGE_TITLE_DECORATION": (
            "网页标题包含提交名称及附加文字，请复核页面主体标题；仅凭网页标题不能完整确认书目信息。"
        ),
        "TITLE_WORD_ORDER": "标题词序与来源不同，请核查是否为同一文献。",
        "TITLE_CRITICAL_DIFF": (
            "标题存在关键语义冲突（否定词、反义词或编号不同：{words}），相似度 {score:.1f}% 不能视为同一文献。"
        ),
        "TITLE_MINOR_WORDS": (
            "标题与来源存在细微词语差异（{words}，相似度 {score:.1f}%），请对照原文确认。"
        ),
        "PDF_TITLE_SUFFIX_GLUED": (
            "标题末尾疑似粘连了 PDF 提取的发表场所或卷期信息（相似度 {score:.1f}%），建议清理尾缀后核对。"
        ),
        "SOURCE_AUTHORS_MISSING_REQ": "来源元数据缺少作者，无法完成核验。",
        "SOURCE_AUTHORS_MISSING_OPT": "来源未提供作者，该字段未完成核验。",
        "INPUT_AUTHORS_MISSING": "BibTeX 中缺少作者字段。",
        "SOURCE_AUTHOR_ENTRY_MISSING": "来源作者列表含空白或无效条目，完整署名仍需核对。",
        "SOURCE_EDITORS_MISSING": "来源未提供完整编者，无法完成编者核验；不能用作者名单代替编者。",
        "INPUT_YEAR_INVALID": "年份格式无效：{year}",
        "SOURCE_YEAR_INVALID": "来源年份格式无效：{year}",
        "SOURCE_YEAR_MISSING_REQ": "来源元数据缺少年份，无法完成核验。",
        "SOURCE_YEAR_MISSING_OPT": "来源未提供年份，该字段未完成核验。",
        "INPUT_YEAR_MISSING": "BibTeX 中缺少年份字段，来源显示为 {actual}。",
        "YEAR_DIFF_PREPRINT": "年份相差 1 年（提交 {given}，来源 {actual}；可能为预印本与正式发表跨年差异）。",
        "SOURCE_DOI_MISSING": "来源没有可比对的 DOI，标识符未完成核验。",
        "VENUE_DIFFERENCE": "发表场所不同：提交={given}，来源={actual}；请核查缩写或版本。",
        "SOURCE_VENUE_MISSING": "来源未提供发表场所，该字段未完成核验。",
        "SOURCE_SOFTWARE_VERSION_MISSING": "来源没有核实提交的软件版本；仓库存在不能证明具体版本。",
        "SOFTWARE_VERSION_UNSPECIFIED": "来源引用信息针对具体软件版本，输入未声明版本，请确认实际引用对象。",
        "SOFTWARE_VERSION_MISMATCH": "提交的软件版本与来源引用信息的版本不同，不能跨版本确认。",
        "SOFTWARE_CITATION_TARGET_CHOICE": "项目推荐引用的论文或其他作品与软件本身分别保留，请确认实际引用对象。",
        "SOURCE_YEAR_RANGE": "官方引用提供年份区间，不能自动取其中一年作为出版年。",
        "RETRACTED_DEFAULT_NOTICE": "数据库撤稿标记",
    },
    "en": {
        "SOURCE_TITLE_MISSING": "Source metadata is missing the title; verification incomplete.",
        "INPUT_TITLE_MISSING": "Title field is missing from the BibTeX entry.",
        "TITLE_SPACING_VARIANT": (
            "Title differs from source only in whitespace/word boundaries; confirm against original work."
        ),
        "WEBPAGE_TITLE_DECORATION": (
            "Webpage title contains the submitted name plus extra text; verify page subject manually."
        ),
        "TITLE_WORD_ORDER": "Title word order differs from the source; verify work identity.",
        "TITLE_CRITICAL_DIFF": (
            "Title differs critically on negation, polarity/antonym, or model/version numbers "
            "({words}; similarity {score:.1f}%)."
        ),
        "TITLE_MINOR_WORDS": (
            "Minor title word difference ({words}; similarity {score:.1f}%); please verify."
        ),
        "PDF_TITLE_SUFFIX_GLUED": (
            "Title appears to contain a glued trailing venue/citation suffix from PDF extraction "
            "(similarity {score:.1f}%); clean the suffix and verify."
        ),
        "SOURCE_AUTHORS_MISSING_REQ": "Source metadata is missing authors; verification incomplete.",
        "SOURCE_AUTHORS_MISSING_OPT": "Source did not provide authors; field unverified.",
        "INPUT_AUTHORS_MISSING": "Author field is missing from the BibTeX entry.",
        "SOURCE_AUTHOR_ENTRY_MISSING": "Source author list contains blank/invalid entries; review full attribution.",
        "SOURCE_EDITORS_MISSING": "Source did not provide complete editors; cannot verify editors from authors.",
        "INPUT_YEAR_INVALID": "Invalid publication year format: {year}",
        "SOURCE_YEAR_INVALID": "Invalid source year format: {year}",
        "SOURCE_YEAR_MISSING_REQ": "Source metadata is missing publication year; verification incomplete.",
        "SOURCE_YEAR_MISSING_OPT": "Source did not provide publication year; field unverified.",
        "INPUT_YEAR_MISSING": "Year field is missing from BibTeX; source reports {actual}.",
        "YEAR_DIFF_PREPRINT": (
            "Publication year differs by 1 year (submitted {given}, source {actual}; "
            "likely benign preprint vs. published venue drift)."
        ),
        "SOURCE_DOI_MISSING": "Source has no DOI to compare; identifier unverified.",
        "VENUE_DIFFERENCE": "Venue differs: submitted={given}, source={actual}; check abbreviation or edition.",
        "SOURCE_VENUE_MISSING": "Source did not provide venue; field unverified.",
        "SOURCE_SOFTWARE_VERSION_MISSING": (
            "Source did not verify the submitted software version; repository existence alone is insufficient."
        ),
        "SOFTWARE_VERSION_UNSPECIFIED": (
            "Source citation targets a specific software version while input specifies none; confirm target."
        ),
        "SOFTWARE_VERSION_MISMATCH": (
            "Submitted software version differs from the source citation version; cannot verify across versions."
        ),
        "SOFTWARE_CITATION_TARGET_CHOICE": (
            "Repository recommends citing an associated paper/work separately from the software; confirm target."
        ),
        "SOURCE_YEAR_RANGE": "Official citation lists a year range; cannot collapse automatically to one year.",
        "RETRACTED_DEFAULT_NOTICE": "flagged retracted by registry",
    },
}


def _msg(key: str, lang: str, **kwargs: Any) -> str:
    resolved = normalize_lang(lang)
    template = _MESSAGES.get(resolved, _MESSAGES["zh"]).get(key, key)
    return template.format(**kwargs) if kwargs else template


def _make_issue(
    code: str,
    field: str,
    severity: str,
    message: str,
    given: Any = None,
    actual: Any = None,
    **extra: Any,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "code": code,
        "field": field,
        "severity": severity,
        "input_value": given,
        "source_value": actual,
        "message": message,
    }
    item.update(extra)
    return item


def _is_paper_record(entry: dict[str, Any], source: str | None, data: dict[str, Any]) -> bool:
    """Use a web-page blacklist so thesis/phdthesis/mastersthesis/book/article are verified."""
    entry_type = str(entry.get("ENTRYTYPE") or "article").casefold()
    web_page = entry_type in {"online", "webpage"} or (
        entry_type == "misc"
        and source in {"webpage", "page_metadata"}
        and not entry.get("doi")
        and not extract_arxiv_id(entry)
    )
    return (
        not web_page
        or (source or "").startswith(("crossref", "datacite", "openalex", "arxiv"))
        or data.get("source") == "github_citation"
        or data.get("metadata_route") == "github_repository_title"
    )


def _is_preprint_venue(venue: str | None) -> bool:
    norm = normalize_venue(venue or "")
    if not norm:
        return False
    return norm in _PREPRINT_VENUES or any(
        token in norm.split() for token in ("arxiv", "biorxiv", "medrxiv", "corr")
    )


def _is_benign_preprint_drift(
    entry: dict[str, Any],
    data: dict[str, Any],
    source: str | None,
    *,
    diff: int,
    title_state: str,
    authors_state: str,
) -> bool:
    """Detect benign +/-1 year preprint-vs-published venue drift when title & authors match."""
    if diff != 1 or title_state != "matched" or authors_state not in {"matched", "not_provided"}:
        return False
    entry_venue = str(entry.get("journal") or entry.get("booktitle") or "")
    source_venue = str(data.get("venue") or "")
    entry_is_preprint = bool(extract_arxiv_id(entry)) or _is_preprint_venue(entry_venue)
    source_is_preprint = (
        (source or "") in _PREPRINT_SOURCES
        or (str(data.get("source") or "") in _PREPRINT_SOURCES)
        or _is_preprint_venue(source_venue)
    )
    entry_has_published = bool(entry_venue) and not _is_preprint_venue(entry_venue)
    source_has_published = (
        (bool(source_venue) and not _is_preprint_venue(source_venue))
        or ((source or "") in _PUBLISHED_SOURCES and not source_is_preprint)
    )
    return (entry_is_preprint and source_has_published) or (
        source_is_preprint and entry_has_published
    )


_ACRONYM_WITH_DIGIT_RE = re.compile(
    r"\([A-Za-z][A-Za-z0-9\-/]*\d+[A-Za-z0-9\-/]*\)|\b[A-Za-z]{2,}\d+\b"
)


def _dedup_acronym_repeated_numbers(title: str, numbers: list[str]) -> list[str]:
    """Drop duplicate digits that only repeat an already-present number inside an acronym (e.g. '(icd9)')."""
    if len(numbers) <= len(set(numbers)):
        return list(numbers)
    acronym_nums: list[str] = []
    for match in _ACRONYM_WITH_DIGIT_RE.finditer(title):
        acronym_nums.extend(extract_title_numbers(match.group(0)))
    if not acronym_nums:
        return list(numbers)
    reduced = list(numbers)
    for num in acronym_nums:
        if reduced.count(num) > 1:
            reduced.remove(num)
    return reduced


def _compare_title(
    entry: dict[str, Any],
    data: dict[str, Any],
    source: str | None,
    title_threshold: int,
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    title = str(entry.get("title") or "")
    source_title = data.get("title")
    doi = str(entry.get("doi") or "")
    issues: list[dict[str, Any]] = []

    if not source_title:
        issues.append(
            _make_issue(
                "SOURCE_TITLE_MISSING",
                "title",
                "unverified",
                _msg("SOURCE_TITLE_MISSING", lang),
                title,
                source_title,
            )
        )
        return {"state": "source_missing", "input_value": title, "source_value": source_title}, issues

    if not title:
        issues.append(
            _make_issue(
                "INPUT_TITLE_MISSING",
                "title",
                "warning",
                _msg("INPUT_TITLE_MISSING", lang),
                title,
                source_title,
            )
        )
        return {"state": "not_provided", "input_value": title, "source_value": source_title}, issues

    left = normalize_title(title)
    right = normalize_title(str(source_title))
    score = float(fuzz.token_sort_ratio(left, right))
    given_numbers = extract_title_numbers(title)
    source_numbers = extract_title_numbers(str(source_title))

    web_title_contains_name = (
        source == "webpage"
        and len(left.split()) >= 2
        and bool(left)
        and bool(re.search(r"(?:^|\s)" + re.escape(left) + r"(?:\s|$)", right))
        and left != right
    )
    web_version_differs = source == "webpage" and not set(given_numbers).issubset(
        set(source_numbers)
    )
    spacing_only = title_spacing_variant(title, str(source_title))
    given_arxiv = extract_arxiv_id(entry)
    actual_arxiv = extract_arxiv_id(data)
    exact_arxiv = bool(given_arxiv and actual_arxiv) and (
        actual_arxiv == given_arxiv
        if re.search(r"v\d+$", given_arxiv)
        else re.sub(r"v\d+$", "", actual_arxiv) == given_arxiv
    )
    exact_doi = bool(doi) and normalize_doi(doi).casefold() == normalize_doi(
        str(data.get("doi") or "")
    ).casefold()
    spacing_identity_allowed = not (doi or given_arxiv) or exact_doi or exact_arxiv
    numeric_conflict = False
    if source != "webpage" and given_numbers and source_numbers:
        if sorted(given_numbers) != sorted(source_numbers):
            if set(given_numbers) != set(source_numbers):
                numeric_conflict = True
            else:
                reduced_given = _dedup_acronym_repeated_numbers(title, given_numbers)
                reduced_source = _dedup_acronym_repeated_numbers(str(source_title), source_numbers)
                numeric_conflict = sorted(reduced_given) != sorted(reduced_source)

    if (
        spacing_only
        and spacing_identity_allowed
        and source != "webpage"
        and (doi or given_arxiv or score < title_threshold)
    ):
        state = "needs_review"
        issues.append(
            _make_issue(
                "TITLE_SPACING_VARIANT",
                "title",
                "warning",
                _msg("TITLE_SPACING_VARIANT", lang),
                title,
                source_title,
            )
        )
    elif web_title_contains_name and not web_version_differs:
        state = "needs_review"
        issues.append(
            _make_issue(
                "WEBPAGE_TITLE_DECORATION",
                "title",
                "warning",
                _msg("WEBPAGE_TITLE_DECORATION", lang),
                title,
                source_title,
            )
        )
    elif source != "webpage" and is_title_with_glued_suffix(title, str(source_title)):
        state = "needs_review"
        issues.append(
            _make_issue(
                "PDF_TITLE_SUFFIX_GLUED",
                "title",
                "warning",
                _msg("PDF_TITLE_SUFFIX_GLUED", lang, score=score),
                title,
                source_title,
                similarity=round(score, 1),
            )
        )
    elif score < title_threshold or web_version_differs or numeric_conflict:
        state = "mismatch"
        issues.append(
            _make_issue(
                "TITLE_MISMATCH",
                "title",
                "error",
                t("issue.TITLE_MISMATCH", lang=lang, score=score),
                title,
                source_title,
                similarity=round(score, 1),
            )
        )
    elif left != right and sorted(left.split()) == sorted(right.split()):
        state = "needs_review"
        issues.append(
            _make_issue(
                "TITLE_WORD_ORDER",
                "title",
                "warning",
                _msg("TITLE_WORD_ORDER", lang),
                title,
                source_title,
                similarity=round(score, 1),
            )
        )
    else:
        diff_kind, diff_words = title_word_difference(left, right)
        if diff_kind == "critical":
            state = "mismatch"
            sep = "、" if lang == "zh" else ", "
            issues.append(
                _make_issue(
                    "TITLE_MISMATCH",
                    "title",
                    "error",
                    _msg("TITLE_CRITICAL_DIFF", lang, words=sep.join(diff_words), score=score),
                    title,
                    source_title,
                    similarity=round(score, 1),
                )
            )
        elif diff_kind == "minor":
            state = "needs_review"
            sep = "、" if lang == "zh" else ", "
            issues.append(
                _make_issue(
                    "TITLE_MINOR_DIFFERENCE",
                    "title",
                    "warning",
                    _msg("TITLE_MINOR_WORDS", lang, words=sep.join(diff_words[:6]), score=score),
                    title,
                    source_title,
                    similarity=round(score, 1),
                )
            )
        else:
            state = "matched"

    return {"state": state, "input_value": title, "source_value": source_title}, issues


def _compare_authors(
    entry: dict[str, Any],
    data: dict[str, Any],
    *,
    paper: bool,
    editor_credit: bool,
    author_threshold: int,
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    authors = str(entry.get("author") or "").strip()
    raw_authors = data.get("authors") or []
    indices = (
        [i for i, name in enumerate(raw_authors) if isinstance(name, str) and normalize_name(name)]
        if isinstance(raw_authors, list)
        else []
    )
    actual_authors = [raw_authors[i] for i in indices]
    raw_names = data.get("author_names")
    actual_names = (
        [raw_names[i] for i in indices]
        if isinstance(raw_names, list) and len(raw_names) == len(raw_authors)
        else None
    )
    issues: list[dict[str, Any]] = []

    if editor_credit:
        return {"state": "not_provided", "input_value": authors, "source_value": actual_authors}, []
    if paper and not actual_authors:
        issues.append(
            _make_issue(
                "SOURCE_AUTHORS_MISSING",
                "authors",
                "unverified",
                _msg("SOURCE_AUTHORS_MISSING_REQ", lang),
                authors,
                actual_authors,
            )
        )
        return {"state": "source_missing", "input_value": authors, "source_value": actual_authors}, issues
    if not authors and (paper or actual_authors):
        issues.append(
            _make_issue(
                "INPUT_AUTHORS_MISSING",
                "authors",
                "warning",
                _msg("INPUT_AUTHORS_MISSING", lang),
                authors,
                actual_authors,
            )
        )
        return {"state": "not_provided", "input_value": authors, "source_value": actual_authors}, issues
    if authors and actual_authors:
        checked = author_checks(
            authors,
            actual_authors,
            threshold=author_threshold,
            source_names=actual_names,
            lang=lang,
        )
        issues.extend(checked["issues"])
        state = checked["state"]
        if len(indices) != len(raw_authors):
            issues.append(
                _make_issue(
                    "SOURCE_AUTHOR_ENTRY_MISSING",
                    "authors",
                    "warning",
                    _msg("SOURCE_AUTHOR_ENTRY_MISSING", lang),
                    authors,
                    raw_authors,
                )
            )
            if state == "matched":
                state = "needs_review"
        return {"state": state, "input_value": authors, "source_value": actual_authors}, issues
    if authors:
        issues.append(
            _make_issue(
                "SOURCE_AUTHORS_MISSING",
                "authors",
                "warning",
                _msg("SOURCE_AUTHORS_MISSING_OPT", lang),
                authors,
                actual_authors,
            )
        )
        return {"state": "source_missing", "input_value": authors, "source_value": actual_authors}, issues
    return {"state": "not_provided", "input_value": authors, "source_value": actual_authors}, []


def _compare_editors(
    editors: str,
    data: dict[str, Any],
    *,
    author_threshold: int,
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw_editors = data.get("editors") or []
    valid_editors = isinstance(raw_editors, list) and all(
        isinstance(name, str) and normalize_name(name) for name in raw_editors
    )
    if not valid_editors or not raw_editors:
        return (
            {"state": "source_missing", "input_value": editors, "source_value": raw_editors},
            [
                _make_issue(
                    "SOURCE_EDITORS_MISSING",
                    "editors",
                    "unverified",
                    _msg("SOURCE_EDITORS_MISSING", lang),
                    editors,
                    raw_editors,
                )
            ],
        )
    checked = author_checks(
        editors,
        raw_editors,
        threshold=author_threshold,
        source_names=data.get("editor_names"),
        lang=lang,
    )
    editor_issues: list[dict[str, Any]] = []
    for item in checked["issues"]:
        updated = dict(item)
        updated["field"] = "editors"
        updated["code"] = str(item["code"]).replace("AUTHOR", "EDITOR")
        msg = str(item["message"])
        msg = msg.replace("作者", "编者").replace("Author", "Editor").replace("author", "editor")
        updated["message"] = msg
        editor_issues.append(updated)
    return {"state": checked["state"], "input_value": editors, "source_value": raw_editors}, editor_issues


def _compare_year(
    entry: dict[str, Any],
    data: dict[str, Any],
    *,
    source: str | None,
    paper: bool,
    title_state: str,
    authors_state: str,
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    year = str(entry.get("year") or "").strip()
    actual_year = data.get("year")
    actual_str = "" if actual_year is None else str(actual_year).strip()
    given_valid = bool(re.fullmatch(r"\d{4}", year)) and int(year) > 0
    actual_valid = bool(re.fullmatch(r"\d{4}", actual_str)) and int(actual_str) > 0
    issues: list[dict[str, Any]] = []

    if year and not given_valid:
        issues.append(
            _make_issue(
                "INPUT_YEAR_INVALID",
                "year",
                "warning",
                _msg("INPUT_YEAR_INVALID", lang, year=year),
                year,
                actual_year,
            )
        )
        if actual_str and not actual_valid:
            issues.append(
                _make_issue(
                    "SOURCE_YEAR_INVALID",
                    "year",
                    "unverified",
                    _msg("SOURCE_YEAR_INVALID", lang, year=actual_year),
                    year,
                    actual_year,
                )
            )
            return {"state": "unverified", "input_value": year, "source_value": actual_year}, issues
        return {"state": "needs_review", "input_value": year, "source_value": actual_year}, issues

    if actual_str and not actual_valid:
        issues.append(
            _make_issue(
                "SOURCE_YEAR_INVALID",
                "year",
                "unverified",
                _msg("SOURCE_YEAR_INVALID", lang, year=actual_year),
                year,
                actual_year,
            )
        )
        return {"state": "unverified", "input_value": year, "source_value": actual_year}, issues

    if not actual_str and paper:
        issues.append(
            _make_issue(
                "SOURCE_YEAR_MISSING",
                "year",
                "unverified",
                _msg("SOURCE_YEAR_MISSING_REQ", lang),
                year,
                actual_year,
            )
        )
        return {"state": "source_missing", "input_value": year, "source_value": actual_year}, issues

    if not year and (paper or actual_str):
        issues.append(
            _make_issue(
                "INPUT_YEAR_MISSING",
                "year",
                "warning",
                _msg("INPUT_YEAR_MISSING", lang, actual=actual_str),
                year,
                actual_year,
            )
        )
        return {"state": "not_provided", "input_value": year, "source_value": actual_year}, issues

    if given_valid and actual_valid:
        diff = abs(int(year) - int(actual_str))
        if diff == 0:
            return {"state": "matched", "input_value": year, "source_value": actual_year}, []
        benign_drift = _is_benign_preprint_drift(
            entry,
            data,
            source,
            diff=diff,
            title_state=title_state,
            authors_state=authors_state,
        )
        check_obj: dict[str, Any] = {
            "state": "needs_review",
            "input_value": year,
            "source_value": actual_year,
        }
        if benign_drift:
            check_obj["benign_preprint_year_drift"] = True
            message = _msg("YEAR_DIFF_PREPRINT", lang, given=year, actual=actual_str)
            issues.append(
                _make_issue(
                    "YEAR_DIFFERENCE",
                    "year",
                    "warning",
                    message,
                    year,
                    actual_year,
                    benign_preprint_year_drift=True,
                )
            )
        else:
            message = t("issue.YEAR_DIFFERENCE", lang=lang, given=year, actual=actual_str)
            issues.append(
                _make_issue("YEAR_DIFFERENCE", "year", "warning", message, year, actual_year)
            )
        return check_obj, issues

    if year and not actual_str:
        issues.append(
            _make_issue(
                "SOURCE_YEAR_MISSING",
                "year",
                "warning",
                _msg("SOURCE_YEAR_MISSING_OPT", lang),
                year,
                actual_year,
            )
        )
        return {"state": "source_missing", "input_value": year, "source_value": actual_year}, issues

    return {"state": "not_provided", "input_value": year, "source_value": actual_year}, []


def _compare_identifier(
    doi: str,
    data: dict[str, Any],
    *,
    doi_lookup_issue: str | None,
    identifier_issue_code: str,
    identifier_issue_severity: str,
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    actual_doi = data.get("doi")
    issues: list[dict[str, Any]] = []

    if doi and actual_doi:
        same = normalize_doi(doi).casefold() == normalize_doi(str(actual_doi)).casefold()
        state = "matched" if same else "mismatch"
        if not same:
            issues.append(
                _make_issue(
                    "DOI_MISMATCH",
                    "identifier",
                    "error",
                    t("issue.DOI_MISMATCH", lang=lang, given=doi, actual=actual_doi),
                    doi,
                    actual_doi,
                )
            )
    elif doi:
        state = "source_missing"
        if not doi_lookup_issue:
            issues.append(
                _make_issue(
                    "SOURCE_DOI_MISSING",
                    "identifier",
                    "warning",
                    _msg("SOURCE_DOI_MISSING", lang),
                    doi,
                    actual_doi,
                )
            )
    else:
        state = "not_provided"

    if doi_lookup_issue:
        issues.append(
            _make_issue(
                identifier_issue_code,
                "identifier",
                identifier_issue_severity,
                doi_lookup_issue,
                doi,
                actual_doi,
            )
        )
        if state not in {"mismatch", "source_missing"}:
            state = "needs_review"

    return {"state": state, "input_value": doi, "source_value": actual_doi}, issues


def _compare_venue(
    venue: str | None,
    data: dict[str, Any],
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    actual_venue = data.get("venue")
    if venue and actual_venue:
        if canonical_venue_match(str(venue), str(actual_venue)):
            return {"state": "matched", "input_value": venue, "source_value": actual_venue}, []
        return (
            {"state": "needs_review", "input_value": venue, "source_value": actual_venue},
            [
                _make_issue(
                    "VENUE_DIFFERENCE",
                    "venue",
                    "warning",
                    _msg("VENUE_DIFFERENCE", lang, given=venue, actual=actual_venue),
                    venue,
                    actual_venue,
                )
            ],
        )
    if venue:
        return (
            {"state": "source_missing", "input_value": venue, "source_value": actual_venue},
            [
                _make_issue(
                    "SOURCE_VENUE_MISSING",
                    "venue",
                    "warning",
                    _msg("SOURCE_VENUE_MISSING", lang),
                    venue,
                    actual_venue,
                )
            ],
        )
    return {"state": "not_provided", "input_value": venue, "source_value": actual_venue}, []


def _compare_software(
    entry: dict[str, Any],
    data: dict[str, Any],
    lang: str,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    extra_checks: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    software_record = data.get("source") == "github_citation"
    given_version = str(entry.get("version") or "").strip()
    actual_version = str(data.get("software_version") or "").strip()

    if given_version or (software_record and actual_version):
        if not actual_version:
            extra_checks["software_version"] = {
                "state": "source_missing",
                "input_value": given_version,
                "source_value": None,
            }
            issues.append(
                _make_issue(
                    "SOURCE_SOFTWARE_VERSION_MISSING",
                    "software_version",
                    "unverified",
                    _msg("SOURCE_SOFTWARE_VERSION_MISSING", lang),
                    given_version,
                    None,
                )
            )
        elif not given_version:
            extra_checks["software_version"] = {
                "state": "needs_review",
                "input_value": None,
                "source_value": actual_version,
            }
            issues.append(
                _make_issue(
                    "SOFTWARE_VERSION_UNSPECIFIED",
                    "software_version",
                    "warning",
                    _msg("SOFTWARE_VERSION_UNSPECIFIED", lang),
                    None,
                    actual_version,
                )
            )
        elif re.sub(r"^[vV](?=\d)", "", given_version) != re.sub(r"^[vV](?=\d)", "", actual_version):
            extra_checks["software_version"] = {
                "state": "needs_review",
                "input_value": given_version,
                "source_value": actual_version,
            }
            issues.append(
                _make_issue(
                    "SOFTWARE_VERSION_MISMATCH",
                    "software_version",
                    "warning",
                    _msg("SOFTWARE_VERSION_MISMATCH", lang),
                    given_version,
                    actual_version,
                )
            )
        else:
            extra_checks["software_version"] = {
                "state": "matched",
                "input_value": given_version,
                "source_value": actual_version,
            }

    if software_record and data.get("citation_role") in {
        "preferred_work",
        "recommended_work",
        "related_work",
    }:
        doi = str(entry.get("doi") or "")
        same_doi = bool(
            doi
            and data.get("doi")
            and normalize_doi(doi).casefold() == normalize_doi(str(data["doi"])).casefold()
        )
        declared_arxiv = extract_arxiv_id(entry)
        cited_arxiv = extract_arxiv_id(data)
        same_arxiv = bool(declared_arxiv and cited_arxiv and declared_arxiv == cited_arxiv)
        if not same_doi and not same_arxiv:
            extra_checks["citation_target"] = {
                "state": "needs_review",
                "input_value": entry.get("ENTRYTYPE"),
                "source_value": data.get("citation_role"),
            }
            issues.append(
                _make_issue(
                    "SOFTWARE_CITATION_TARGET_CHOICE",
                    "citation_target",
                    "warning",
                    _msg("SOFTWARE_CITATION_TARGET_CHOICE", lang),
                    None,
                    data.get("citation_role"),
                )
            )

    literal_year = str(data.get("literal_year") or "")
    if software_record and re.fullmatch(r"\d{4}\s*(?:--?|[–—])\s*\d{4}", literal_year):
        issues.append(
            _make_issue(
                "SOURCE_YEAR_RANGE",
                "year",
                "warning",
                _msg("SOURCE_YEAR_RANGE", lang),
                entry.get("year"),
                literal_year,
            )
        )
    return extra_checks, issues


def _original_fields_snapshot(entry: dict[str, Any]) -> dict[str, Any]:
    declared = entry.get("_declared_fields")
    source_dict = declared if isinstance(declared, dict) and declared else entry
    snapshot = {k: v for k, v in source_dict.items() if not str(k).startswith("_")}
    if entry.get("_extraction_review") or (
        isinstance(declared, dict) and declared.get("_extraction_review")
    ):
        snapshot["_extraction_review"] = True
    return snapshot


def compare_entry(
    entry: dict[str, Any],
    *,
    api_data: dict[str, Any] | None,
    source: str | None,
    match_score: int,
    title_threshold: int = DEFAULT_TITLE_THRESHOLD,
    author_threshold: int = DEFAULT_AUTHOR_THRESHOLD,
    api_errors: list[str] | None = None,
    doi_lookup_issue: str | None = None,
    identifier_issue_code: str = "IDENTIFIER_UNVERIFIED",
    identifier_issue_severity: str = "warning",
    lang: str = "zh",
) -> dict[str, Any]:
    """Compare a BibTeX entry against external metadata and return a VerificationResult dict."""
    resolved_lang = normalize_lang(lang)
    details: list[dict[str, Any]] = []
    checks: dict[str, dict[str, Any]] = {}
    data = api_data or {}

    title = str(entry.get("title") or "")
    authors = str(entry.get("author") or "").strip()
    editors = str(entry.get("editor") or "").strip()
    year = str(entry.get("year") or "").strip()
    doi = str(entry.get("doi") or "").strip()
    venue = entry.get("journal") or entry.get("booktitle")
    entry_type = str(entry.get("ENTRYTYPE") or "article").casefold()
    editor_credit = bool(not authors and editors and entry_type in _EDITOR_CREDIT_TYPES)
    retracted = False

    if api_data is None:
        raw_fields: dict[str, tuple[Any, Any]] = {
            "title": (title, None),
            "authors": (authors, None),
            "year": (year, None),
            "identifier": (doi, None),
            "venue": (venue, None),
            "url": (entry.get("url"), None),
        }
        if entry.get("version"):
            raw_fields["software_version"] = (entry["version"], None)
        if editors:
            raw_fields["editors"] = (editors, None)
        for field, (given, actual) in raw_fields.items():
            checks[field] = {
                "state": "unverified" if given else "not_provided",
                "input_value": given,
                "source_value": actual,
            }
        if api_errors:
            details.append(
                _make_issue(
                    "SOURCE_UNAVAILABLE",
                    "existence",
                    "unverified",
                    t("issue.SOURCE_UNAVAILABLE", lang=resolved_lang, errors="; ".join(api_errors)),
                )
            )
            status = "UNVERIFIED"
        else:
            details.append(
                _make_issue(
                    "SOURCE_NOT_FOUND",
                    "existence",
                    "unverified",
                    t("issue.SOURCE_NOT_FOUND", lang=resolved_lang),
                )
            )
            status = "NOT_FOUND"
        if is_pdf_glued_title(title):
            details.append(
                _make_issue(
                    "PDF_GLUED_EXTRACTION",
                    "title",
                    "warning",
                    t("issue.PDF_GLUED_EXTRACTION", lang=resolved_lang),
                    title,
                    None,
                )
            )
    else:
        paper = _is_paper_record(entry, source, data)

        checks["title"], title_issues = _compare_title(
            entry, data, source, title_threshold, resolved_lang
        )
        details.extend(title_issues)

        checks["authors"], author_issues = _compare_authors(
            entry,
            data,
            paper=paper,
            editor_credit=editor_credit,
            author_threshold=author_threshold,
            lang=resolved_lang,
        )
        details.extend(author_issues)

        if editors:
            checks["editors"], editor_issues = _compare_editors(
                editors, data, author_threshold=author_threshold, lang=resolved_lang
            )
            details.extend(editor_issues)

        checks["year"], year_issues = _compare_year(
            entry,
            data,
            source=source,
            paper=paper,
            title_state=checks["title"]["state"],
            authors_state=checks["authors"]["state"],
            lang=resolved_lang,
        )
        details.extend(year_issues)

        checks["identifier"], id_issues = _compare_identifier(
            doi,
            data,
            doi_lookup_issue=doi_lookup_issue,
            identifier_issue_code=identifier_issue_code,
            identifier_issue_severity=identifier_issue_severity,
            lang=resolved_lang,
        )
        details.extend(id_issues)

        checks["venue"], venue_issues = _compare_venue(venue, data, resolved_lang)
        details.extend(venue_issues)

        checks["url"] = {
            "state": "matched"
            if source == "webpage"
            else "unverified"
            if entry.get("url")
            else "not_provided",
            "input_value": entry.get("url"),
            "source_value": data.get("url"),
        }

        sw_checks, sw_issues = _compare_software(entry, data, resolved_lang)
        checks.update(sw_checks)
        details.extend(sw_issues)

        if bool(data.get("retracted")):
            retracted = True
            notice = str(data.get("retraction_notice") or "").strip() or _msg(
                "RETRACTED_DEFAULT_NOTICE", resolved_lang
            )
            checks["retraction"] = {
                "state": "mismatch",
                "input_value": False,
                "source_value": notice,
            }
            details.append(
                _make_issue(
                    "RETRACTED",
                    "retraction",
                    "error",
                    t("issue.RETRACTED", lang=resolved_lang, notice=notice),
                    title,
                    notice,
                )
            )

        severities = {item["severity"] for item in details}
        status = (
            "ERROR"
            if "error" in severities
            else "UNVERIFIED"
            if "unverified" in severities
            else "WARNING"
            if details
            else "OK"
        )

    return {
        "key": str(entry.get("ID") or "unknown"),
        "status": status,
        "bib_title": title,
        "bib_authors": authors,
        "bib_year": year,
        "bib_doi": doi,
        "source": source,
        "match_score": int(match_score) if api_data is not None else 0,
        "api_data": api_data,
        "checks": checks,
        "issues": [item["message"] for item in details],
        "issue_details": details,
        "original_fields": _original_fields_snapshot(entry),
        "retracted": retracted,
        "api_errors": list(api_errors or []),
    }


__all__ = [
    "DEFAULT_AUTHOR_THRESHOLD",
    "DEFAULT_TITLE_THRESHOLD",
    "compare_entry",
]
