"""Biomedical literature adapter backed by the Europe PMC / PubMed REST API."""

from __future__ import annotations

import html
import re
from typing import Any

from citesieve.models import SourceRecord
from citesieve.sources._text import clean_text, normalize_doi
from citesieve.sources.http import ApiRequestError, http_get

EUROPE_PMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
_XML_TAG_RE = re.compile(r"<[^>]+>")
_LUCENE_SPECIAL_RE = re.compile(r'[:"()\[\]{}^~*?\\/]')
_LUCENE_BOOL_RE = re.compile(r"\b(AND|OR|NOT)\b")
_NAME_SUFFIX_RE = re.compile(r"[\s,]+(Jr\.?|Sr\.?|II|III|IV)$", re.IGNORECASE)
_QUERY_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
    }
)


def _strip_markup(text: Any) -> str:
    if not isinstance(text, str) or not text.strip():
        return ""
    cleaned = _XML_TAG_RE.sub(" ", text)
    return clean_text(html.unescape(cleaned))


def _extract_authors(item: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    author_list = item.get("authorList")
    raw_authors = author_list.get("author") if isinstance(author_list, dict) else None
    if isinstance(raw_authors, list):
        for person in raw_authors:
            if not isinstance(person, dict):
                continue
            collective = clean_text(person.get("collectiveName"))
            full = clean_text(person.get("fullName"))
            first = clean_text(person.get("firstName"))
            last = clean_text(person.get("lastName"))
            if collective:
                display = collective
            elif first and last:
                display = f"{first} {last}"
                # Older MEDLINE entries can store the suffix only in fullName.
                suffix = clean_text(person.get("suffix"))
                if not suffix and (match := _NAME_SUFFIX_RE.search(full)):
                    initials = clean_text(person.get("initials")) or "".join(
                        part[0] for part in first.split()
                    )
                    if match.group(1).rstrip(".").casefold() != initials.casefold():
                        suffix = match.group(1)
                if suffix and not _NAME_SUFFIX_RE.search(last):
                    display = f"{display} {suffix}"
            else:
                display = full or first or last
            if display:
                authors.append(display)
    if authors:
        return authors

    author_str = clean_text(item.get("authorString"))
    if author_str:
        return [
            part
            for raw in author_str.rstrip(".").split(",")
            for part in [clean_text(raw)]
            if part
        ]
    return []


def _is_retracted(item: dict[str, Any]) -> bool:
    flag = item.get("isRetracted")
    if flag is True or (isinstance(flag, str) and flag.strip().upper() == "Y"):
        return True
    pub_type_list = item.get("pubTypeList")
    pub_types = pub_type_list.get("pubType") if isinstance(pub_type_list, dict) else None
    if isinstance(pub_types, str):
        pub_types = [pub_types]
    if isinstance(pub_types, list):
        for pub_type in pub_types:
            if isinstance(pub_type, str) and pub_type.strip().casefold() == "retracted publication":
                return True
    return False


def _parse_comment_corrections(item: dict[str, Any]) -> dict[str, Any]:
    """Parse Europe PMC ``commentCorrectionList`` for retractions, EoCs, and errata."""
    retraction_notices: list[str] = []
    expression_of_concern: list[str] = []
    erratum_notices: list[str] = []
    is_retraction_notice = False

    cc_list = item.get("commentCorrectionList")
    raw_items = cc_list.get("commentCorrection") if isinstance(cc_list, dict) else None
    if isinstance(raw_items, dict):
        raw_items = [raw_items]
    if not isinstance(raw_items, list):
        raw_items = []

    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        cc_type = clean_text(entry.get("type"))
        cc_cf = cc_type.casefold()
        ref = clean_text(entry.get("reference"))
        cid = clean_text(str(entry.get("id") or ""))
        detail = f"{cc_type}: {ref or cid}" if (ref or cid) else cc_type
        if not cc_cf:
            continue
        if cc_cf.startswith("retraction of"):
            is_retraction_notice = True
        elif "retract" in cc_cf:
            retraction_notices.append(detail)
        elif "expression of concern" in cc_cf and not cc_cf.startswith("expression of concern for"):
            expression_of_concern.append(detail)
        elif any(tok in cc_cf for tok in ("erratum in", "corrigendum in", "correction in")):
            erratum_notices.append(detail)

    return {
        "retraction_notices": list(dict.fromkeys(retraction_notices)),
        "expression_of_concern": list(dict.fromkeys(expression_of_concern)),
        "erratum_notices": list(dict.fromkeys(erratum_notices)),
        "is_retraction_notice": is_retraction_notice,
    }


def _extract_europe_pmc_record(item: dict[str, Any]) -> dict[str, Any]:
    title = _strip_markup(item.get("title")).rstrip(".")
    authors = _extract_authors(item)

    raw_year = str(item.get("pubYear") or "").strip()
    year = raw_year if re.fullmatch(r"\d{4}", raw_year) else ""

    doi = normalize_doi(str(item.get("doi") or ""))
    pmid = clean_text(str(item.get("pmid") or ""))
    pmcid = clean_text(str(item.get("pmcid") or ""))

    journal_info = item.get("journalInfo") if isinstance(item.get("journalInfo"), dict) else {}
    journal_obj = journal_info.get("journal") if isinstance(journal_info.get("journal"), dict) else {}
    book_details = (
        item.get("bookOrReportDetails") if isinstance(item.get("bookOrReportDetails"), dict) else {}
    )

    venue = (
        clean_text(item.get("journalTitle"))
        or clean_text(journal_obj.get("title"))
        or clean_text(journal_obj.get("medlineAbbreviation"))
        or clean_text(book_details.get("comprisingTitle"))
        or clean_text(book_details.get("publisher"))
    )
    volume = clean_text(journal_info.get("volume")) or clean_text(item.get("journalVolume"))
    number = clean_text(journal_info.get("issue")) or clean_text(item.get("issue"))
    pages = clean_text(item.get("pageInfo"))
    publisher = clean_text(book_details.get("publisher"))

    if pmid:
        url = f"https://europepmc.org/article/MED/{pmid}"
    elif pmcid:
        url = f"https://europepmc.org/article/PMC/{pmcid}"
    elif doi:
        url = f"https://doi.org/{doi}"
    else:
        url = ""

    cc_info = _parse_comment_corrections(item)
    retracted = _is_retracted(item) or bool(cc_info["retraction_notices"])
    if cc_info["retraction_notices"]:
        retraction_notice = "; ".join(cc_info["retraction_notices"])
    elif retracted:
        retraction_notice = "Marked as retracted in Europe PMC"
    else:
        retraction_notice = ""
    abstract = _strip_markup(item.get("abstractText"))

    entry_type = "book" if (book_details and not journal_obj and not item.get("journalTitle")) else "article"
    extra: dict[str, Any] = {}
    if pmid:
        extra["pmid"] = pmid
    if pmcid:
        extra["pmcid"] = pmcid
    if abstract:
        extra["abstract"] = abstract
    if cc_info["is_retraction_notice"]:
        extra["is_retraction_notice"] = True
    if cc_info["expression_of_concern"]:
        extra["expression_of_concern"] = cc_info["expression_of_concern"]
    if cc_info["erratum_notices"]:
        extra["erratum_notices"] = cc_info["erratum_notices"]

    return SourceRecord(
        source="europe_pmc",
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        venue=venue,
        url=url,
        entry_type=entry_type,
        volume=volume,
        number=number,
        pages=pages,
        publisher=publisher,
        retracted=retracted,
        retraction_notice=retraction_notice,
        raw_id=pmid or pmcid or doi,
        extra=extra,
    ).to_dict()


def _query_europe_pmc(query: str, *, page_size: int) -> list[dict[str, Any]]:
    data = http_get(
        EUROPE_PMC_SEARCH_URL,
        params={
            "query": query,
            "format": "json",
            "resultType": "core",
            "pageSize": page_size,
        },
        timeout=12.0,
    )
    if data is None:
        return []
    if not isinstance(data, dict):
        raise ApiRequestError("Europe PMC returned malformed metadata")
    result_list = data.get("resultList")
    results = result_list.get("result") if isinstance(result_list, dict) else None
    if not isinstance(results, list):
        raise ApiRequestError("Europe PMC returned no usable search response")
    return [
        _extract_europe_pmc_record(item)
        for item in results[:page_size]
        if isinstance(item, dict)
    ]


def search_europe_pmc(title: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Search Europe PMC / PubMed biomedical literature by title with unquoted AND fallback."""
    cleaned = clean_text(title)
    if not cleaned:
        return []
    safe = clean_text(_LUCENE_SPECIAL_RE.sub(" ", cleaned))
    safe = _LUCENE_BOOL_RE.sub(lambda m: m.group(1).lower(), safe)
    if not safe:
        return []
    cap = max(1, min(int(limit), 25))
    exact_hits = _query_europe_pmc(f'TITLE:"{safe}"', page_size=cap)
    if exact_hits:
        return exact_hits

    raw_tokens = [tok for tok in re.findall(r"[^\s,.;]+", safe) if tok]
    filtered = [tok for tok in raw_tokens if len(tok) > 1 and tok.casefold() not in _QUERY_STOP_WORDS]
    tokens = list(dict.fromkeys(filtered if len(filtered) >= 2 else raw_tokens))[:8]
    if len(tokens) < 2:
        return exact_hits
    and_expr = " AND ".join(tokens)
    return _query_europe_pmc(f"TITLE:({and_expr})", page_size=cap)


def fetch_pmid(pmid: str) -> dict[str, Any] | None:
    """Fetch normalized Europe PMC / PubMed metadata by PMID, or ``None`` if not found."""
    if not isinstance(pmid, str):
        return None
    cleaned = re.sub(r"^pmid:\s*", "", pmid.strip(), flags=re.I).strip()
    if not re.fullmatch(r"\d{1,12}", cleaned):
        return None
    records = _query_europe_pmc(f"EXT_ID:{cleaned} AND SRC:MED", page_size=1)
    for record in records:
        if str(record.get("pmid") or "") == cleaned:
            return record
    return None


def fetch_europe_pmc_doi(doi: str) -> dict[str, Any] | None:
    """Fetch normalized Europe PMC metadata by DOI, or ``None`` if not found."""
    normalized = normalize_doi(doi)
    if not normalized:
        return None
    escaped = normalized.replace('"', "")
    records = _query_europe_pmc(f'DOI:"{escaped}"', page_size=1)
    for record in records:
        if normalize_doi(str(record.get("doi") or "")).casefold() == normalized.casefold():
            return record
    return records[0] if records else None
