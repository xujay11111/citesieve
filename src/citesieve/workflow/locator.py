"""Keep bibliographic search leads separate from verified publication metadata."""

import re
from urllib.parse import quote

from citesieve.core.compare.identifiers import normalize_doi
from citesieve.core.locator import (
    locator_author_lead,
    locator_author_prefix,
    locator_conflicts,
    locator_page,
)

_MESSAGES = {
    "candidate": ("卷页和作者等字段吻合，原引用缺少题名，仍需确认。",
                  "The citation fields agree. Confirm the work because the submitted title is missing."),
    "conflict": ("卷页检索发现候选，但部分字段有出入。", "Some fields differ from the bibliographic candidate."),
    "ambiguous": ("多条记录符合检索条件，需要核对原文。", "Several records are plausible. Check the original paper."),
    "empty": ("未找到足够吻合的卷页记录。", "No sufficiently close journal and page record was found."),
    "failed": ("卷页检索未完成，暂时无法核实。", "Bibliographic lookup did not complete."),
}


def candidate_records(entry: dict, hits: list[dict]) -> list[dict]:
    records = []
    for hit in hits:
        page = locator_page(hit)
        if (
            not page
            or not re.fullmatch(r"(?:19|20)\d{2}", str(hit.get("year") or "").strip())
            or not isinstance(hit.get("retracted"), bool)
        ):
            continue
        conflicts = locator_conflicts(entry, hit)
        if entry.get("_authors_truncated") is True:
            # An explicitly partial author list can support only a manual
            # candidate with every locator field and all declared authors confirmed.
            if conflicts != ["author"] or not locator_author_prefix(entry, hit):
                continue
        else:
            if set(conflicts) - {"pages", "author", "year", "retracted"}:
                continue
            differences = set(conflicts) - {"retracted"}
            if "author" in differences and not locator_author_lead(entry, hit):
                continue
            if len(differences) > 1 and differences != {"author", "pages"}:
                continue
        doi = normalize_doi(hit["doi"]).lower()
        record = {k: hit[k] for k in (
            "title", "authors", "venue", "volume", "pages", "article_number", "year", "retracted"
        ) if hit.get(k) is not None}
        record.update(doi=doi, url="https://doi.org/" + quote(doi, safe="/"),
                      first_page=page, conflicts=conflicts)
        if record not in records:
            records.append(record)
    return records


def attach_locator(result: dict, entry: dict, records: list[dict], failed: bool, lang: str) -> None:
    if failed:
        state = "failed"
    elif not records:
        state = "empty"
    elif len(records) > 1:
        state = "ambiguous"
    else:
        state = "conflict" if records[0]["conflicts"] else "candidate"
    message = _MESSAGES[state][lang == "en"]
    result.update(status="UNVERIFIED", locator_lookup={"state": state, "records": records})
    if not failed:
        result["issues"] = []
        result["issue_details"] = []
    result["issues"].insert(0, message)
    result["issue_details"].insert(0, {
        "code": f"LOCATOR_{state.upper()}", "field": "existence", "severity": "unverified",
        "input_value": None, "source_value": None, "message": message,
    })
    for field in ("volume", "pages"):
        result["checks"][field] = {"state": "unverified", "input_value": entry[field], "source_value": None}
