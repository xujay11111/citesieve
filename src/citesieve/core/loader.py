"""BibTeX loading, exact source span tracking, and crossref/xdata inheritance."""

from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bibtexparser.bparser import BibTexParser

from citesieve.core.names import unicode_entry
from citesieve.i18n import normalize_lang, t

CROSSREF_FIELDS: frozenset[str] = frozenset(
    {
        "year",
        "date",
        "month",
        "publisher",
        "address",
        "location",
        "organization",
        "series",
        "volume",
        "number",
        "edition",
        "editor",
        "isbn",
        "issn",
        "language",
        "booktitle",
        "journal",
    }
)

_NON_ENTRY_TYPES: frozenset[str] = frozenset({"comment", "preamble", "string"})

_INHERITANCE_MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "INHERITANCE_CYCLE": "字段继承形成循环：{chain}",
        "MISSING_INHERITANCE_PARENT": "{key} 的 {relation} 父条目 {parent} 不存在。",
        "AMBIGUOUS_INHERITANCE_PARENT": "{key} 的 {relation} 父条目 {parent} 不唯一。",
        "INVALID_XDATA_PARENT": "{parent} 不是 @xdata 模板，不能通过 xdata 继承。",
        "ENCODING_FALLBACK": "文件不是有效的 UTF-8 编码，已回退使用 {encoding} 解码；建议转换为 UTF-8。",
    },
    "en": {
        "INHERITANCE_CYCLE": "Field inheritance forms a cycle: {chain}",
        "MISSING_INHERITANCE_PARENT": (
            "{relation} parent '{parent}' referenced by '{key}' does not exist."
        ),
        "AMBIGUOUS_INHERITANCE_PARENT": (
            "{relation} parent '{parent}' referenced by '{key}' is ambiguous."
        ),
        "INVALID_XDATA_PARENT": (
            "'{parent}' is not an @xdata template and cannot be inherited via xdata."
        ),
        "ENCODING_FALLBACK": (
            "File is not valid UTF-8; fell back to {encoding} decoding. Consider re-saving as UTF-8."
        ),
    },
}


def _extract_date_year(value: Any) -> str:
    """Extract a 4-digit year from a BibLaTeX date field (accepting '-' and '/' separators)."""
    text = str(value or "").strip()
    match = re.match(r"^([1-9]\d{3})(?:[-/]|$)", text)
    return match.group(1) if match else ""


def _decode_bib_bytes(raw_bytes: bytes) -> tuple[str, str | None]:
    """Decode BibTeX bytes: UTF-8 (preserving BOM for offsets) -> UTF-8-SIG -> CP1252 -> Latin-1."""
    if not raw_bytes:
        return "", None
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        try:
            return raw_bytes.decode("utf-8"), None
        except UnicodeDecodeError:
            pass
    try:
        return raw_bytes.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        pass
    for enc in ("cp1252", "latin-1"):
        try:
            return raw_bytes.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1"), "latin-1"


def _inheritance_msg(code: str, lang: str, **kwargs: Any) -> str:
    resolved = normalize_lang(lang)
    template = _INHERITANCE_MESSAGES.get(resolved, _INHERITANCE_MESSAGES["zh"]).get(code, code)
    return template.format(**kwargs) if kwargs else template


@dataclass
class BibInput:
    """Parsed BibTeX entries, diagnostics, and verbatim raw source text."""

    entries: list[dict[str, Any]]
    diagnostics: list[dict[str, Any]]
    raw_text: str = ""


def _declaration_end(text: str, start: int) -> int | None:
    """Find the index immediately after the matching closing '}' or ')' of a BibTeX block."""
    opening = text[start]
    braces, parentheses = (1, 0) if opening == "{" else (0, 1)
    base_braces = braces
    quoted = False
    i = start + 1
    length = len(text)
    while i < length:
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char == '"' and braces == base_braces:
            quoted = not quoted
        elif quoted:
            if char == "{":
                braces += 1
            elif char == "}" and braces > base_braces:
                braces -= 1
        else:
            if char == "{":
                braces += 1
            elif char == "}":
                braces -= 1
                if opening == "{" and braces == 0:
                    return i + 1
            elif braces == 0 and char == "(":
                parentheses += 1
            elif braces == 0 and char == ")":
                parentheses -= 1
                if opening == "(" and parentheses == 0:
                    return i + 1
        i += 1
    return None


def mask_bib_comments(text: str) -> str:
    """Replace top-level '%' and '@comment' spans with spaces without shifting offsets."""
    masked = list(text)
    if masked and masked[0] == "\ufeff":
        masked[0] = " "
    position = 0
    pattern = re.compile(r"@([A-Za-z]+)\b\s*([({])?|%")
    while match := pattern.search(text, position):
        token = match.group()
        kind = (match.group(1) or "").lower()
        delim = match.group(2)
        if token == "%" or (kind == "comment" and not delim):
            end = text.find("\n", match.end())
            end = len(text) if end == -1 else end
        elif delim:
            end = _declaration_end(text, match.end() - 1)
            if end is None:
                position = match.end()
                continue
        else:
            position = match.end()
            continue

        if token == "%" or kind == "comment":
            for idx in range(match.start(), end):
                if text[idx] != "\n":
                    masked[idx] = " "
        position = end
    return "".join(masked)


def _scan_entry_spans(parsed_text: str) -> dict[str, deque[tuple[int, int, int, int]]]:
    """Locate exact (start_offset, end_offset, line_start, line_end) for each BibTeX entry."""
    spans_by_key: dict[str, deque[tuple[int, int, int, int]]] = {}
    position = 0
    pattern = re.compile(r"@([A-Za-z]+)\s*([({])")
    while match := pattern.search(parsed_text, position):
        kind = match.group(1).lower()
        open_idx = match.end() - 1
        end_idx = _declaration_end(parsed_text, open_idx)
        if end_idx is None:
            position = match.end()
            continue
        if kind not in _NON_ENTRY_TYPES:
            body = parsed_text[open_idx + 1 : end_idx - 1]
            comma_pos = body.find(",")
            raw_key = body[:comma_pos] if comma_pos != -1 else body
            key = raw_key.strip()
            if key:
                start_offset = match.start()
                line_start = parsed_text.count("\n", 0, start_offset) + 1
                line_end = parsed_text.count("\n", 0, max(start_offset, end_idx - 1)) + 1
                spans_by_key.setdefault(key, deque()).append(
                    (start_offset, end_idx, line_start, line_end)
                )
        position = end_idx
    return spans_by_key


_NOTE_PREPRINT = re.compile(
    r'(?P<author>[^,;:"“”]{3,350}),\s*["“](?P<title>[^"“”]+)["”],?\s+'
    r'(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?\s+)?'
    r'(?P<year>(?:19|20)\d{2}),\s*arXiv:\s*(?P<eprint>\d{4}\.\d{4,5}(?:v\d+)?)\.?'
)


def _resolve_note_only(entry: dict[str, Any], declared: dict[str, Any]) -> None:
    """Keep note-only citations reviewable while preserving the original field map."""
    if set(declared) != {"ID", "ENTRYTYPE", "note"} or declared["ENTRYTYPE"].lower() != "misc":
        return
    note = declared["note"].strip()
    if not note:
        return
    entry.update(_raw_reference=note, _extraction_review=True)
    match = _NOTE_PREPRINT.fullmatch(" ".join(note.split()))
    if match and match["title"].strip(" ,"):
        entry.update(author=match["author"].strip(), title=match["title"].strip(" ,"),
                     year=match["year"], eprint=match["eprint"], archiveprefix="arXiv")
    else:
        entry["_unparsed_reference"] = True


def _attach_entry_metadata(
    entries: list[dict[str, Any]],
    parsed_text: str,
    source_file: str,
) -> None:
    """Attach declared fields, source file, and exact char/line spans to parsed entries."""
    spans_by_key = _scan_entry_spans(parsed_text)
    lower_spans: dict[str, deque[tuple[int, int, int, int]]] = {}
    for key, queue in spans_by_key.items():
        lower_spans.setdefault(key.casefold(), deque()).extend(queue)

    for entry in entries:
        key = entry["ID"]
        declared = {k: v for k, v in entry.items() if not k.startswith("_")}
        span: tuple[int, int, int, int] | None = None
        if spans_by_key.get(key):
            span = spans_by_key[key].popleft()
            lower_queue = lower_spans.get(key.casefold())
            if lower_queue:
                lower_queue.popleft()
        elif lower_spans.get(key.casefold()):
            span = lower_spans[key.casefold()].popleft()

        entry["_declared_fields"] = declared
        _resolve_note_only(entry, declared)
        entry["_inherited_fields"] = {}
        entry["_source_file"] = source_file
        if span is not None:
            start_offset, end_offset, line_start, line_end = span
            entry["_start_offset"] = start_offset
            entry["_end_offset"] = end_offset
            entry["_line_start"] = line_start
            entry["_line_end"] = line_end
            entry["_source_line"] = line_start
        else:
            entry["_start_offset"] = None
            entry["_end_offset"] = None
            entry["_line_start"] = None
            entry["_line_end"] = None
            entry["_source_line"] = None

        if not entry.get("year"):
            date_year = _extract_date_year(entry.get("date"))
            if date_year:
                entry["year"] = date_year


def inspect_bib(
    path: Path | str,
    *,
    resolve_inherited_fields: bool = True,
    lang: str = "zh",
) -> BibInput:
    """Parse a .bib file retaining diagnostics, nonstandard types, and exact source spans."""
    bib_path = Path(path)
    if not bib_path.exists():
        raise FileNotFoundError(f"BibTeX file not found: {bib_path}")

    resolved_lang = normalize_lang(lang)
    diagnostics: list[dict[str, Any]] = []
    raw_text, fallback_encoding = _decode_bib_bytes(bib_path.read_bytes())
    if fallback_encoding is not None:
        diagnostics.append(
            {
                "code": "ENCODING_FALLBACK",
                "file": str(bib_path),
                "encoding": fallback_encoding,
                "message": _inheritance_msg(
                    "ENCODING_FALLBACK", resolved_lang, encoding=fallback_encoding
                ),
                "severity": "warning",
            }
        )
    parsed_text = mask_bib_comments(raw_text)

    parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
    parser.customization = unicode_entry
    try:
        db = parser.parse(parsed_text)
    except Exception as exc:
        db = parser.bib_database
        diagnostics.append(
            {
                "code": "PARSE_ERROR",
                "file": str(bib_path),
                "message": t("diag.PARSE_ERROR", lang=resolved_lang, detail=str(exc)),
                "severity": "error",
            }
        )

    for comment in db.comments:
        if re.search(r"@\w+\s*[{(]", comment):
            diagnostics.append(
                {
                    "code": "UNPARSED_ENTRY",
                    "file": str(bib_path),
                    "message": t("diag.UNPARSED_ENTRY", lang=resolved_lang, detail=comment[:180]),
                    "severity": "error",
                }
            )

    if not db.entries:
        diagnostics.append(
            {
                "code": "NO_ENTRIES",
                "file": str(bib_path),
                "message": t("diag.NO_ENTRIES", lang=resolved_lang),
                "severity": "error",
            }
        )

    for dup_key, count in Counter(entry["ID"] for entry in db.entries).items():
        if count > 1:
            diagnostics.append(
                {
                    "code": "DUPLICATE_KEY",
                    "file": str(bib_path),
                    "key": dup_key,
                    "message": t("diag.DUPLICATE_KEY", lang=resolved_lang).format(
                        key=dup_key, count=count
                    ),
                    "severity": "error",
                }
            )

    _attach_entry_metadata(db.entries, parsed_text, str(bib_path.resolve()))
    if resolve_inherited_fields:
        resolve_inheritance(db.entries, diagnostics=diagnostics, lang=resolved_lang)
    return BibInput(entries=db.entries, diagnostics=diagnostics, raw_text=raw_text)


def _inherit_parent_fields(
    *,
    original: dict[str, Any],
    parent_key: str,
    parent: dict[str, Any],
    relation: str,
    inherited: dict[str, Any],
    provenance: dict[str, dict[str, Any]],
) -> None:
    """Copy eligible fields from a resolved crossref/xdata parent with provenance."""
    child_type = str(original.get("ENTRYTYPE") or "").casefold()
    parent_type = str(parent.get("ENTRYTYPE") or "").casefold()
    for field, value in parent.items():
        if field.startswith("_") or field in {"ID", "ENTRYTYPE", "crossref", "xdata"}:
            continue
        target = field
        if relation == "crossref":
            if field == "title" and child_type in {"inproceedings", "incollection"}:
                target = "booktitle"
            elif field == "title" and child_type == "article" and parent_type == "periodical":
                target = "journal"
            elif field not in CROSSREF_FIELDS:
                continue
        inherited[target] = value
        source = (parent.get("_inherited_fields") or {}).get(
            field,
            {
                "key": parent_key,
                "file": parent.get("_source_file"),
                "line": parent.get("_line_start") or parent.get("_source_line"),
                "parent_field": field,
            },
        )
        provenance[target] = {**source, "via": [parent_key, *source.get("via", [])]}


def resolve_inheritance(
    entries: list[dict[str, Any]],
    *,
    diagnostics: list[dict[str, Any]] | None = None,
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Resolve crossref and xdata inheritance across entries in place and return entries.

    Explicit child fields override xdata (last template wins), then crossref.
    Crossref copies container fields only, never the container's DOI or paper title.
    Any inheritance diagnostics are appended to `diagnostics` when provided.
    """
    resolved_lang = normalize_lang(lang)
    diag_out = diagnostics if diagnostics is not None else []
    index: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        index.setdefault(entry["ID"].casefold(), []).append(dict(entry))

    resolved: dict[str, dict[str, Any]] = {}
    active: list[str] = []
    active_folded: set[str] = set()

    def record_problem(owner: dict[str, Any], code: str, message: str) -> None:
        diag_out.append(
            {
                "code": code,
                "file": owner.get("_source_file"),
                "line": owner.get("_line_start") or owner.get("_source_line"),
                "key": owner["ID"],
                "message": message,
                "severity": "error",
            }
        )

    def resolve(key_folded: str) -> dict[str, Any]:
        if key_folded in resolved:
            return resolved[key_folded]
        original = index[key_folded][0]
        canonical_key = original["ID"]
        if key_folded in active_folded:
            chain = " -> ".join([*active, canonical_key])
            record_problem(
                original,
                "INHERITANCE_CYCLE",
                _inheritance_msg("INHERITANCE_CYCLE", resolved_lang, chain=chain),
            )
            return {**original, "_inheritance_failed": True}

        active.append(canonical_key)
        active_folded.add(key_folded)
        inherited: dict[str, Any] = {}
        provenance: dict[str, dict[str, Any]] = {}
        failed = False

        def apply_parent(parent_key: str, relation: str) -> None:
            nonlocal failed
            parent_folded = parent_key.casefold()
            candidates = index.get(parent_folded, [])
            if len(candidates) != 1:
                code = (
                    "MISSING_INHERITANCE_PARENT"
                    if not candidates
                    else "AMBIGUOUS_INHERITANCE_PARENT"
                )
                record_problem(
                    original,
                    code,
                    _inheritance_msg(
                        code,
                        resolved_lang,
                        key=canonical_key,
                        relation=relation,
                        parent=parent_key,
                    ),
                )
                failed = True
                return
            parent = resolve(parent_folded)
            if parent.get("_inheritance_failed"):
                failed = True
                return
            parent_canonical = parent["ID"]
            if relation == "xdata" and str(parent.get("ENTRYTYPE") or "").casefold() != "xdata":
                record_problem(
                    original,
                    "INVALID_XDATA_PARENT",
                    _inheritance_msg("INVALID_XDATA_PARENT", resolved_lang, parent=parent_key),
                )
                failed = True
                return
            _inherit_parent_fields(
                original=original,
                parent_key=parent_canonical,
                parent=parent,
                relation=relation,
                inherited=inherited,
                provenance=provenance,
            )

        if original.get("crossref"):
            apply_parent(str(original["crossref"]).strip(), "crossref")
        for raw_parent in str(original.get("xdata", "")).split(","):
            parent_key = raw_parent.strip()
            if parent_key:
                apply_parent(parent_key, "xdata")

        value = {**inherited, **original}
        value["_inherited_fields"] = {
            field: src for field, src in provenance.items() if field not in original
        }
        if not value.get("year"):
            date_year = _extract_date_year(value.get("date"))
            if date_year:
                value["year"] = date_year
                if "date" in value["_inherited_fields"]:
                    value["_inherited_fields"]["year"] = value["_inherited_fields"]["date"]
        if failed:
            value["_inheritance_failed"] = True

        active.pop()
        active_folded.discard(key_folded)
        resolved[key_folded] = value
        return value

    for entry in entries:
        folded = entry["ID"].casefold()
        if len(index[folded]) == 1:
            updated = resolve(folded)
            entry.clear()
            entry.update(updated)
    return entries


def load_bib(
    path: Path | str,
    *,
    resolve_inherited_fields: bool = True,
) -> list[dict[str, Any]]:
    """Parse a .bib file and return its list of entry dicts."""
    return inspect_bib(path, resolve_inherited_fields=resolve_inherited_fields).entries


__all__ = [
    "BibInput",
    "CROSSREF_FIELDS",
    "inspect_bib",
    "load_bib",
    "mask_bib_comments",
    "resolve_inheritance",
]
