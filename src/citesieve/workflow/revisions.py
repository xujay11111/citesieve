"""Evidence-linked revision drafts preserving canonical BibTeX entry types and venues."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from citesieve import core

EDITABLE_FIELDS: frozenset[str] = frozenset(
    {
        "title",
        "author",
        "editor",
        "year",
        "doi",
        "eprint",
        "archiveprefix",
        "url",
        "journal",
        "booktitle",
        "volume",
        "number",
        "pages",
        "publisher",
        "ENTRYTYPE",
        "version",
    }
)

EDITION_FIELDS: tuple[str, ...] = (
    "journal",
    "booktitle",
    "volume",
    "number",
    "pages",
    "publisher",
)

_TYPE_ALIASES: dict[str, str] = {
    "journal-article": "article",
    "article": "article",
    "proceedings-article": "inproceedings",
    "conference-paper": "inproceedings",
    "inproceedings": "inproceedings",
    "conference": "inproceedings",
    "proceedings": "proceedings",
    "book-chapter": "incollection",
    "incollection": "incollection",
    "book": "book",
    "monograph": "book",
    "report": "techreport",
    "techreport": "techreport",
    "dissertation": "phdthesis",
    "phdthesis": "phdthesis",
    "mastersthesis": "mastersthesis",
    "software": "software",
    "dataset": "misc",
    "posted-content": "misc",
    "preprint": "misc",
    "misc": "misc",
}

_CONFERENCE_VENUE_RE = re.compile(
    r"\b(?:proceedings|proc\.|conference|conf\.|workshop|symposium|"
    r"neurips|nips|iclr|icml|cvpr|iccv|eccv|wacv|bmvc|"
    r"acl|emnlp|naacl|eacl|coling|aacl|conll|lrec|"
    r"aaai|ijcai|aistats|uai|colt|aamas|ecai|"
    r"sigir|kdd|www|thewebconf|wsdm|recsys|cikm|"
    r"icse|fse|ase|issta|pldi|popl|oopsla|chi|uist|cscw|"
    r"osdi|sosp|nsdi|eurosys|atc|sigcomm|mobicom|"
    r"sigmod|vldb|icde|ccs|usenix|ndss|sp|crypto|eurocrypt)\b",
    re.I,
)

_VERSIONED_ARXIV_RE = re.compile(
    r"(?:\d{4}\.\d{4,5}|[a-zA-Z][\w.-]*/\d{7})v[1-9]\d*"
)

_BLOCKING_AUTHOR_CODES: frozenset[str] = frozenset(
    {
        "AUTHOR_GIVEN_NAME_VARIANT",
        "AUTHOR_GROUP_UNVERIFIED",
        "SOURCE_AUTHOR_ENTRY_MISSING",
    }
)


def fingerprint(entries: list[dict[str, Any]], report: dict[str, Any]) -> str:
    """Compute a deterministic fingerprint tying revisions to a specific parent report."""
    raw = json.dumps(
        {"entries": entries, "report": report},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _infer_entry_type(fields: dict[str, Any], *, is_arxiv_only: bool) -> str:
    raw_type = str(fields.get("entry_type") or fields.get("ENTRYTYPE") or "").strip().lower()
    if raw_type in _TYPE_ALIASES:
        mapped = _TYPE_ALIASES[raw_type]
        if mapped != "misc" or is_arxiv_only:
            return mapped

    if fields.get("software_version") or (
        fields.get("url") and core.github_repository(str(fields["url"]))
    ):
        return "software"

    venue = str(fields.get("booktitle") or fields.get("journal") or fields.get("venue") or "").strip()
    if venue and "arxiv" not in venue.lower():
        if fields.get("booktitle") or _CONFERENCE_VENUE_RE.search(venue):
            return "inproceedings"
        return "article"

    if is_arxiv_only:
        return "misc"
    if raw_type in _TYPE_ALIASES:
        return _TYPE_ALIASES[raw_type]
    return "misc"


def version_patch(option: dict[str, Any]) -> dict[str, str]:
    """Build a coherent edition patch retaining canonical ENTRYTYPE, venue, and bibliographic fields.

    Unlike legacy implementations, this preserves and backfills booktitle/journal,
    ENTRYTYPE (article/inproceedings/software/misc), volume, number, pages, publisher,
    doi, and eprint from the chosen source record instead of downgrading to @misc.
    """
    if option.get("blocked_reasons"):
        raise ValueError("Candidate source has conflicts or unverified identity and cannot be applied")

    raw_fields: dict[str, Any] = dict(option.get("record") or {})
    raw_fields.update(option.get("fields") or {})

    issue_codes = set(option.get("issue_codes") or [])
    authors_complete = option.get("authors_complete_in_record", True)
    if (
        not authors_complete
        or not all(str(raw_fields.get(f) or "").strip() for f in ("title", "author", "year"))
        or bool(issue_codes & _BLOCKING_AUTHOR_CODES)
    ):
        raise ValueError(
            "Candidate title, authors, or year are incomplete or ambiguous; verify manually first"
        )

    doi = core.normalize_doi(str(raw_fields.get("doi") or "")).strip()
    eprint = str(raw_fields.get("eprint") or raw_fields.get("arxiv_id") or "").strip()
    url = str(raw_fields.get("url") or "").strip()
    is_formal_doi = bool(doi and not doi.lower().startswith("10.48550/"))
    is_github = bool(url and core.github_repository(url))
    venue = str(raw_fields.get("venue") or "").strip()
    journal = str(raw_fields.get("journal") or "").strip()
    booktitle = str(raw_fields.get("booktitle") or "").strip()

    is_arxiv_only = bool(eprint and not is_formal_doi and not (venue and "arxiv" not in venue.lower()))
    entry_type = _infer_entry_type(raw_fields, is_arxiv_only=is_arxiv_only)

    patch: dict[str, str] = {
        "ENTRYTYPE": entry_type,
        "title": str(raw_fields["title"]).strip(),
        "author": str(raw_fields["author"]).strip(),
        "year": str(raw_fields["year"]).strip(),
    }

    if is_formal_doi:
        patch["doi"] = doi
        if url:
            patch["url"] = url
        else:
            patch["url"] = f"https://doi.org/{doi}"
        # Populate canonical venue field based on ENTRYTYPE
        effective_venue = booktitle or journal or venue
        if effective_venue and "arxiv" not in effective_venue.lower():
            if entry_type in {"inproceedings", "incollection", "proceedings"}:
                patch["booktitle"] = booktitle or effective_venue
            elif entry_type == "article":
                patch["journal"] = journal or effective_venue
        for fld in ("volume", "number", "pages", "publisher"):
            val = str(raw_fields.get(fld) or "").strip()
            if val:
                patch[fld] = val
    elif eprint:
        if not _VERSIONED_ARXIV_RE.fullmatch(eprint):
            raise ValueError(
                "Select an explicit arXiv version (e.g. 2401.12345v1) before applying an arXiv edition patch"
            )
        patch["eprint"] = eprint
        patch["archiveprefix"] = "arXiv"
        patch["url"] = url or f"https://arxiv.org/abs/{eprint}"
        if venue and "arxiv" not in venue.lower():
            if entry_type == "inproceedings":
                patch["booktitle"] = booktitle or venue
            elif entry_type == "article":
                patch["journal"] = journal or venue
        for fld in ("volume", "number", "pages", "publisher"):
            val = str(raw_fields.get(fld) or "").strip()
            if val:
                patch[fld] = val
    elif is_github or entry_type == "software":
        patch["ENTRYTYPE"] = "software"
        if url:
            patch["url"] = url
        sw_ver = str(raw_fields.get("software_version") or raw_fields.get("version") or "").strip()
        if sw_ver:
            patch["version"] = sw_ver
        if raw_fields.get("publisher"):
            patch["publisher"] = str(raw_fields["publisher"]).strip()
    elif venue and (url or entry_type in {"inproceedings", "article"}):
        if entry_type in {"inproceedings", "incollection"}:
            patch["booktitle"] = booktitle or venue
        elif entry_type == "article":
            patch["journal"] = journal or venue
        for fld in ("volume", "number", "pages", "publisher"):
            val = str(raw_fields.get(fld) or "").strip()
            if val:
                patch[fld] = val
        if url:
            patch["url"] = url
    else:
        raise ValueError(
            "Candidate lacks an explicit identifier (DOI, versioned arXiv ID, or venue/URL); verify manually"
        )

    return patch


def _find_source_record_for_option(
    report: dict[str, Any],
    key: str,
    option: dict[str, Any],
) -> dict[str, Any] | None:
    """Locate the full source record (carrying entry_type, pages, volume, etc.) for an option."""
    ref = next(
        (r for r in (report.get("references") or []) if r.get("key") == key),
        None,
    )
    if ref is None:
        return None
    ev_ids = set(option.get("evidence_ids") or [])
    opt_fields = option.get("fields") or {}
    opt_doi = core.normalize_doi(str(opt_fields.get("doi") or "")).casefold()
    opt_eprint = str(opt_fields.get("eprint") or "").strip()

    candidates: list[dict[str, Any]] = []
    if isinstance(ref.get("api_data"), dict):
        if ref.get("evidence_id") and ref["evidence_id"] in ev_ids:
            return dict(ref["api_data"])
        candidates.append(ref["api_data"])
    for item in (ref.get("follow_up") or {}).get("evidence") or []:
        rec = item.get("record")
        if isinstance(rec, dict):
            if item.get("evidence_id") in ev_ids:
                return dict(rec)
            candidates.append(rec)
    for item in ref.get("arxiv_version_evidence") or []:
        rec = item.get("record")
        if isinstance(rec, dict):
            candidates.append(rec)

    for rec in candidates:
        rec_doi = core.normalize_doi(
            str(rec.get("doi") or rec.get("linked_registry_doi") or "")
        ).casefold()
        if opt_doi and rec_doi == opt_doi:
            return dict(rec)
        rec_ep = str(rec.get("arxiv_id") or rec.get("eprint") or "").strip()
        if opt_eprint and rec_ep == opt_eprint:
            return dict(rec)
    return dict(candidates[0]) if candidates else None


def revision_draft(
    parent_id: str,
    entries: list[dict[str, Any]],
    report: dict[str, Any],
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Attach computed version_patch drafts to each option in the review plan."""
    plan = core.build_review_plan(report, lang=lang)
    for row in list(plan.get("items") or []) + list(plan.get("partial_appendix") or []):
        for option in row.get("options") or []:
            try:
                enriched = copy.deepcopy(option)
                if not enriched.get("record"):
                    matched_rec = _find_source_record_for_option(report, row["key"], enriched)
                    if matched_rec:
                        enriched["record"] = matched_rec
                option["revision_patch"] = version_patch(enriched)
                option["revision_blocked_reason"] = ""
            except ValueError as exc:
                option["revision_patch"] = None
                option["revision_blocked_reason"] = str(exc)
    return {
        "parent_id": parent_id,
        "base_fingerprint": fingerprint(entries, report),
        "plan": plan,
    }


def build_revision_changes(
    entries: list[dict[str, Any]],
    report: dict[str, Any],
    selections: list[dict[str, Any]],
    *,
    lang: str = "zh",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute revised entries and surgical field change list from user selections.

    Each selection dict may specify one of:
      - {"key": str, "recommendation": int}  (from build_review_plan recommendations)
      - {"key": str, "option_id": str}       (applies version_patch on chosen edition)
      - {"key": str, "field": str, "to": str, "reason"?: str}  (explicit editable field change)
    """
    if not isinstance(selections, list):
        raise ValueError("selections must be a list")
    if len(selections) > max(1, len(entries)) * len(EDITABLE_FIELDS):
        raise ValueError("Too many revision selections for entry count")

    plan = core.build_review_plan(report, lang=lang)
    rows: dict[str, dict[str, Any]] = {
        row["key"]: row
        for row in list(plan.get("items") or []) + list(plan.get("partial_appendix") or [])
    }

    revised = copy.deepcopy(entries)
    by_key: dict[str, dict[str, Any]] = {entry["ID"]: entry for entry in revised}
    changes: list[dict[str, Any]] = []
    targets: set[tuple[str, str]] = set()

    for selection in selections:
        if not isinstance(selection, dict):
            raise ValueError("Each selection must be a JSON object")
        key = str(selection.get("key") or "")
        if not key or key not in by_key:
            raise ValueError(f"Unknown citation key in selection: {key!r}")
        entry = by_key[key]

        patch: dict[str, str]
        evidence_ids: list[str] = []
        source_urls: list[str] = []
        reason = ""
        kind = "manual_edit"

        if "recommendation" in selection:
            row = rows.get(key)
            if not row:
                raise ValueError(f"No review plan item found for key {key!r}")
            idx = selection["recommendation"]
            recs = row.get("recommendations") or []
            if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(recs):
                raise ValueError(f"Invalid recommendation index {idx!r} for {key!r}")
            rec = recs[idx]
            patch = {str(rec["field"]): str(rec["to"])}
            evidence_ids = list(rec.get("evidence_ids") or [])
            source_urls = list(rec.get("source_urls") or [])
            reason = str(rec.get("reason") or "")
            kind = "field_recommendation"
        elif isinstance(selection.get("option_id"), str) and selection["option_id"].strip():
            row = rows.get(key)
            if not row:
                raise ValueError(f"No review plan item found for key {key!r}")
            opt_id = selection["option_id"].strip()
            option = next(
                (o for o in (row.get("options") or []) if o.get("option_id") == opt_id),
                None,
            )
            if option is None:
                raise ValueError(f"Unknown option_id {opt_id!r} for {key!r}")
            enriched = copy.deepcopy(option)
            if not enriched.get("record"):
                matched_rec = _find_source_record_for_option(report, key, enriched)
                if matched_rec:
                    enriched["record"] = matched_rec
            patch = version_patch(enriched)
            evidence_ids = list(option.get("evidence_ids") or [])
            source_urls = list(option.get("source_urls") or [])
            reason = str(option.get("label") or opt_id)
            kind = "selected_edition"
        elif isinstance(selection.get("field"), str) and "to" in selection:
            fld = str(selection["field"]).strip()
            if fld not in EDITABLE_FIELDS:
                raise ValueError(f"Unsupported or non-editable BibTeX field: {fld!r}")
            val = selection["to"]
            if not isinstance(val, str):
                raise ValueError(f"Replacement value for {fld!r} must be a string")
            patch = {fld: val}
            evidence_ids = [str(e) for e in (selection.get("evidence_ids") or []) if e]
            source_urls = [str(u) for u in (selection.get("source_urls") or []) if u]
            reason = str(selection.get("reason") or "manual_edit")
            kind = "manual_edit"
        else:
            raise ValueError(
                "Selection must specify 'recommendation', 'option_id', or ('field' and 'to')"
            )

        for fld, new_val in patch.items():
            if fld not in EDITABLE_FIELDS:
                continue
            target_id = (key, fld)
            if target_id in targets:
                raise ValueError(
                    f"Conflicting selections modify {key}.{fld} more than once"
                )
            targets.add(target_id)
            prev_val = str(entry.get(fld) or "")
            if prev_val == new_val:
                continue
            changes.append(
                {
                    "key": key,
                    "field": fld,
                    "from": prev_val,
                    "to": new_val,
                    "kind": kind,
                    "reason": reason,
                    "evidence_ids": evidence_ids,
                    "source_urls": source_urls,
                }
            )
            if new_val == "":
                entry.pop(fld, None)
            else:
                entry[fld] = new_val
            declared = entry.setdefault(
                "_declared_fields",
                {k: v for k, v in entry.items() if not k.startswith("_")},
            )
            if new_val == "":
                declared.pop(fld, None)
            else:
                declared[fld] = new_val
            if isinstance(entry.get("_inherited_fields"), dict):
                entry["_inherited_fields"].pop(fld, None)

    return revised, changes


def preview_revision(
    parent_id: str,
    entries: list[dict[str, Any]],
    report: dict[str, Any],
    payload: dict[str, Any],
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Preview a revision against a parent report with optional fingerprint verification."""
    expected_fp = fingerprint(entries, report)
    if payload.get("base_fingerprint") and payload["base_fingerprint"] != expected_fp:
        raise ValueError("Parent report changed since revision preview opened; refresh and retry")
    selections = payload.get("selections") or []
    revised, changes = build_revision_changes(entries, report, selections, lang=lang)
    return {
        "entries": revised,
        "diagnostics": copy.deepcopy(report.get("diagnostics") or []),
        "filename": report.get("run", {}).get("selected_input", "references.bib"),
        "revision": {
            "parent_id": parent_id,
            "base_fingerprint": expected_fp,
            "selections": copy.deepcopy(selections),
            "changes": changes,
        },
        "claim_support_checked": False,
    }


__all__ = [
    "EDITABLE_FIELDS",
    "EDITION_FIELDS",
    "build_revision_changes",
    "fingerprint",
    "preview_revision",
    "revision_draft",
    "version_patch",
]
