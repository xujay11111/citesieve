"""Surgical span-based BibTeX patcher preserving comments, @string macros, order, and style."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

from citesieve.models import PatchHunk

_NON_ENTRY_TYPES: frozenset[str] = frozenset({"comment", "preamble", "string"})


@dataclass
class _FieldSpan:
    name: str
    name_lower: str
    field_start: int
    field_end: int
    val_start: int
    val_end: int
    raw_value: str
    style: str  # "braces" | "quotes" | "bare"
    has_comma: bool
    comma_end: int
    indent: str
    eq_spacing: str


@dataclass
class _EntrySpan:
    key: str
    entry_type: str
    type_start: int
    type_end: int
    entry_start: int
    entry_end: int
    header_comma_end: int
    close_pos: int
    open_delim: str
    close_delim: str
    fields: list[_FieldSpan] = field(default_factory=list)
    default_indent: str = "  "
    default_style: str = "braces"
    default_eq: str = " = "


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _skip_ws(text: str, pos: int) -> int:
    n = len(text)
    while pos < n and text[pos] in " \t\r\n":
        pos += 1
    return pos


def _skip_ws_and_comments(text: str, pos: int) -> int:
    n = len(text)
    while pos < n:
        pos = _skip_ws(text, pos)
        if pos < n and text[pos] == "%":
            nl = text.find("\n", pos)
            pos = nl + 1 if nl >= 0 else n
            continue
        break
    return pos


def _skip_braced(text: str, pos: int) -> int:
    """Skip balanced {...} starting at pos."""
    n = len(text)
    depth = 0
    while pos < n:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return pos + 1
        pos += 1
    return n


def _skip_quoted(text: str, pos: int) -> int:
    """Skip "..." respecting nested braces and escaped quotes."""
    n = len(text)
    pos += 1  # consume opening "
    brace_depth = 0
    while pos < n:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        if ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
        elif ch == '"' and brace_depth == 0:
            return pos + 1
        pos += 1
    return n


def _skip_value(text: str, pos: int, close_delim: str) -> tuple[int, str]:
    """Skip a BibTeX field value (supporting # concatenation); return (end_pos, style)."""
    n = len(text)
    if pos >= n:
        return pos, "bare"
    first_style = "bare"
    while pos < n:
        ch = text[pos]
        if ch == "{":
            if first_style == "bare":
                first_style = "braces"
            pos = _skip_braced(text, pos)
        elif ch == '"':
            if first_style == "bare":
                first_style = "quotes"
            pos = _skip_quoted(text, pos)
        else:
            while pos < n and text[pos] not in ("," + close_delim + "#%\r\n"):
                pos += 1
            # Trim trailing horizontal whitespace before checking for #
            while pos > 0 and text[pos - 1] in " \t":
                pos -= 1
        ws_after = _skip_ws_and_comments(text, pos)
        if ws_after < n and text[ws_after] == "#":
            pos = _skip_ws_and_comments(text, ws_after + 1)
            continue
        break
    return pos, first_style


def _has_macro_or_concat(raw_value: str) -> bool:
    """Return True if raw_value is a bare macro token or uses top-level # concatenation."""
    s = raw_value.strip()
    if not s:
        return False
    if not s.startswith(("{", '"')) and not s.isdigit():
        return True
    n = len(s)
    pos = 0
    while pos < n:
        ch = s[pos]
        if ch == "{":
            pos = _skip_braced(s, pos)
        elif ch == '"':
            pos = _skip_quoted(s, pos)
        elif ch == "#":
            return True
        else:
            pos += 1
    return False


def _expand_raw_value(raw_value: str, strings: dict[str, str]) -> str:
    """Expand a BibTeX raw value (with @string tokens and # concatenation) to plain text."""
    s = raw_value.strip()
    n = len(s)
    pos = 0
    parts: list[str] = []
    while pos < n:
        pos = _skip_ws_and_comments(s, pos)
        if pos >= n:
            break
        ch = s[pos]
        if ch == "{":
            end = _skip_braced(s, pos)
            parts.append(s[pos + 1 : end - 1] if end > pos + 1 and s[end - 1] == "}" else s[pos + 1 : end])
            pos = end
        elif ch == '"':
            end = _skip_quoted(s, pos)
            parts.append(s[pos + 1 : end - 1] if end > pos + 1 and s[end - 1] == '"' else s[pos + 1 : end])
            pos = end
        elif ch == "#":
            pos += 1
        else:
            start = pos
            while pos < n and s[pos] not in "# \t\r\n%":
                pos += 1
            tok = s[start:pos]
            parts.append(strings.get(tok.lower(), tok))
    return "".join(parts)


def _scan_strings(raw_bib: str) -> dict[str, str]:
    """Collect @string macro definitions in declaration order."""
    strings: dict[str, str] = {}
    n = len(raw_bib)
    pos = 0
    while pos < n:
        ch = raw_bib[pos]
        if ch == "%":
            nl = raw_bib.find("\n", pos)
            pos = nl + 1 if nl >= 0 else n
            continue
        if ch != "@":
            pos += 1
            continue
        pos += 1
        type_start = pos
        while pos < n and (raw_bib[pos].isalnum() or raw_bib[pos] in "_-"):
            pos += 1
        entry_type = raw_bib[type_start:pos].lower()
        pos = _skip_ws(raw_bib, pos)
        if pos >= n or raw_bib[pos] not in "{(":
            continue
        open_delim = raw_bib[pos]
        close_delim = "}" if open_delim == "{" else ")"
        body_start = pos + 1
        if open_delim == "{":
            block_end = _skip_braced(raw_bib, pos)
        else:
            block_end = _skip_paren_block(raw_bib, pos)
        if entry_type == "string":
            inner = raw_bib[body_start : block_end - 1] if block_end > body_start else ""
            p = _skip_ws_and_comments(inner, 0)
            name_start = p
            while p < len(inner) and (inner[p].isalnum() or inner[p] in "_-:+"):
                p += 1
            macro_name = inner[name_start:p].strip()
            p = _skip_ws_and_comments(inner, p)
            if macro_name and p < len(inner) and inner[p] == "=":
                val_start = _skip_ws_and_comments(inner, p + 1)
                val_end, _ = _skip_value(inner, val_start, close_delim)
                strings[macro_name.lower()] = _expand_raw_value(inner[val_start:val_end], strings)
        pos = block_end
    return strings


def _skip_paren_block(text: str, pos: int) -> int:
    """Skip balanced (...) block starting at text[pos] == '(', respecting quotes and braces."""
    n = len(text)
    if pos >= n or text[pos] != "(":
        return pos
    depth = 1
    pos += 1
    while pos < n and depth > 0:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        if ch == '"':
            pos = _skip_quoted(text, pos)
            continue
        if ch == "{":
            pos = _skip_braced(text, pos)
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        pos += 1
    return pos


def _scan_entries(raw_bib: str) -> dict[str, _EntrySpan]:
    """Character-level BibTeX scanner locating exact spans for entries and fields."""
    entries: dict[str, _EntrySpan] = {}
    n = len(raw_bib)
    pos = 0

    while pos < n:
        ch = raw_bib[pos]
        if ch == "%":
            nl = raw_bib.find("\n", pos)
            pos = nl + 1 if nl >= 0 else n
            continue
        if ch != "@":
            pos += 1
            continue

        entry_start = pos
        pos += 1
        type_start = pos
        while pos < n and (raw_bib[pos].isalnum() or raw_bib[pos] in "_-"):
            pos += 1
        type_end = pos
        entry_type = raw_bib[type_start:type_end]
        if not entry_type:
            continue

        pos = _skip_ws(raw_bib, pos)
        if pos >= n or raw_bib[pos] not in "{(":
            continue
        open_delim = raw_bib[pos]
        close_delim = "}" if open_delim == "{" else ")"
        body_start = pos + 1

        if entry_type.lower() in _NON_ENTRY_TYPES:
            # Skip entire @comment / @preamble / @string block safely
            if open_delim == "{":
                pos = _skip_braced(raw_bib, pos)
            else:
                pos = _skip_paren_block(raw_bib, pos)
            continue

        # Parse citation key up to ',' or close_delim
        key_start = _skip_ws(raw_bib, body_start)
        p = key_start
        while p < n and raw_bib[p] not in ("," + close_delim + " \t\r\n"):
            p += 1
        key = raw_bib[key_start:p].strip()
        p = _skip_ws(raw_bib, p)
        if not key or p >= n or raw_bib[p] != ",":
            # Malformed or empty entry; advance past matching delimiter
            pos = _skip_braced(raw_bib, body_start - 1) if open_delim == "{" else p + 1
            continue

        header_comma_end = p + 1
        p = header_comma_end
        fields: list[_FieldSpan] = []

        while p < n:
            ws_start = p
            p = _skip_ws_and_comments(raw_bib, p)
            if p >= n:
                break
            if raw_bib[p] == close_delim:
                close_pos = p
                entry_end = p + 1
                span = _EntrySpan(
                    key=key,
                    entry_type=entry_type,
                    type_start=type_start,
                    type_end=type_end,
                    entry_start=entry_start,
                    entry_end=entry_end,
                    header_comma_end=header_comma_end,
                    close_pos=close_pos,
                    open_delim=open_delim,
                    close_delim=close_delim,
                    fields=fields,
                )
                if fields:
                    span.default_indent = fields[0].indent or "  "
                    non_bare = [f.style for f in fields if f.style != "bare"]
                    if non_bare:
                        span.default_style = non_bare[0]
                    span.default_eq = fields[0].eq_spacing or " = "
                # Keep first occurrence if duplicate keys exist
                entries.setdefault(key, span)
                pos = entry_end
                break

            # Infer indentation of this field from preceding line start
            line_break = raw_bib.rfind("\n", ws_start, p)
            indent = raw_bib[line_break + 1 : p] if line_break >= 0 else "  "
            field_start = line_break + 1 if line_break >= 0 else p

            name_start = p
            while p < n and (raw_bib[p].isalnum() or raw_bib[p] in "_-:+"):
                p += 1
            field_name = raw_bib[name_start:p]
            eq_start = p
            p = _skip_ws(raw_bib, p)
            if not field_name or p >= n or raw_bib[p] != "=":
                # Skip unexpected token until comma or close_delim
                while p < n and raw_bib[p] not in ("," + close_delim):
                    p += 1
                if p < n and raw_bib[p] == ",":
                    p += 1
                continue
            p += 1  # consume '='
            val_start = _skip_ws_and_comments(raw_bib, p)
            eq_spacing = raw_bib[eq_start:val_start]
            if "\n" in eq_spacing or "\r" in eq_spacing or "%" in eq_spacing or not eq_spacing:
                eq_spacing = " = "

            val_end, style = _skip_value(raw_bib, val_start, close_delim)
            after_val = _skip_ws_and_comments(raw_bib, val_end)
            has_comma = after_val < n and raw_bib[after_val] == ","
            comma_end = after_val + 1 if has_comma else val_end
            field_end = comma_end
            # Include trailing newline (CRLF or LF) if present on the same line
            eol = field_end
            while eol < n and raw_bib[eol] in " \t":
                eol += 1
            if eol + 1 < n and raw_bib[eol : eol + 2] == "\r\n":
                field_end = eol + 2
            elif eol < n and raw_bib[eol] in "\r\n":
                field_end = eol + 1

            fields.append(
                _FieldSpan(
                    name=field_name,
                    name_lower=field_name.lower(),
                    field_start=field_start,
                    field_end=field_end,
                    val_start=val_start,
                    val_end=val_end,
                    raw_value=raw_bib[val_start:val_end],
                    style=style,
                    has_comma=has_comma,
                    comma_end=comma_end,
                    indent=indent,
                    eq_spacing=eq_spacing,
                )
            )
            p = comma_end
        else:
            pos = p

    return entries


def _escape_unbalanced_braces(value: str) -> str:
    """Replace any unmatched '{' or '}' with brace-balanced LaTeX commands while keeping balanced groups intact."""
    chars = list(value)
    open_stack: list[int] = []
    unmatched_close: set[int] = set()
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ch == "{":
            open_stack.append(i)
        elif ch == "}":
            if open_stack:
                open_stack.pop()
            else:
                unmatched_close.add(i)
        i += 1
    unmatched_open = set(open_stack)
    if not unmatched_open and not unmatched_close:
        return value
    out: list[str] = []
    for idx, ch in enumerate(chars):
        if idx in unmatched_open:
            out.append(r"\textbraceleft{}")
        elif idx in unmatched_close:
            out.append(r"\textbraceright{}")
        else:
            out.append(ch)
    return "".join(out)


def _format_value(value: str, style: str, fallback_style: str) -> str:
    chosen = style
    if chosen == "bare":
        if value.isdigit():
            return value
        chosen = fallback_style
    safe = _escape_unbalanced_braces(value)
    if chosen == "quotes":
        # BibTeX closes "..." at brace-depth 0 regardless of backslash, so never emit \".
        if '"' in safe:
            return "{" + safe + "}"
        return f'"{safe}"'
    return "{" + safe + "}"


def apply_bib_patch(
    raw_bib: str,
    hunks: list[PatchHunk | dict[str, Any]],
) -> str:
    """Apply span-anchored PatchHunks to raw_bib without altering untouched spans."""
    parsed: list[PatchHunk] = [
        h if isinstance(h, PatchHunk) else PatchHunk.from_dict(h) for h in hunks
    ]
    if not parsed:
        return raw_bib

    n = len(raw_bib)
    for h in parsed:
        if not (0 <= h.start_offset <= h.end_offset <= n):
            raise ValueError(
                f"PatchHunk for {h.key}.{h.field} has out-of-range offsets "
                f"({h.start_offset}, {h.end_offset}) for buffer of length {n}"
            )

    # Sort descending by start_offset; keep original insertion order when offsets match.
    indexed = list(enumerate(parsed))
    indexed.sort(key=lambda item: (-item[1].start_offset, -item[1].end_offset, -item[0]))

    # Validate non-overlapping spans (pure insertions at identical offsets are allowed)
    last_start = n + 1
    for _, h in indexed:
        if h.end_offset > last_start:
            raise ValueError(
                f"Overlapping PatchHunk detected for {h.key}.{h.field} at offset {h.start_offset}"
            )
        last_start = h.start_offset

    out = raw_bib
    for _, h in indexed:
        out = out[: h.start_offset] + h.new_value + out[h.end_offset :]
    return out


def build_bib_patch(
    raw_bib: str,
    changes: list[dict[str, Any]],
    *,
    filename: str = "references.bib",
) -> dict[str, Any]:
    """Build span-based format-preserving PatchHunks, patched_bib, and unified_diff."""
    entries = _scan_entries(raw_bib)
    entries_ci: dict[str, _EntrySpan] = {}
    for entry_key, entry_span in entries.items():
        entries_ci.setdefault(entry_key.casefold(), entry_span)
    strings = _scan_strings(raw_bib)
    nl = "\r\n" if "\r\n" in raw_bib else "\n"
    hunks: list[PatchHunk] = []
    skipped: list[dict[str, Any]] = []

    def _lookup_entry(raw_key: str) -> _EntrySpan | None:
        return entries.get(raw_key) or entries_ci.get(raw_key.casefold())

    # Deduplicate changes targeting the same (canonical_key, field.lower()) keeping last change
    ordered_changes: list[dict[str, Any]] = []
    seen_targets: dict[tuple[str, str], int] = {}
    for change in changes:
        key = str(change.get("key") or "")
        field_name = str(change.get("field") or "")
        if not key or not field_name:
            skipped.append({"change": change, "reason": "missing_key_or_field"})
            continue
        matched_span = _lookup_entry(key)
        canon_key = matched_span.key if matched_span is not None else key
        target_id = (canon_key, "ENTRYTYPE" if field_name == "ENTRYTYPE" else field_name.lower())
        if target_id in seen_targets:
            ordered_changes[seen_targets[target_id]] = change
        else:
            seen_targets[target_id] = len(ordered_changes)
            ordered_changes.append(change)

    # Identify which existing fields are being deleted so insertions never anchor inside them.
    deleted_fields: dict[str, set[str]] = {}
    for change in ordered_changes:
        key = str(change["key"])
        field_name = str(change["field"])
        raw_new = change.get("to") if "to" in change else change.get("new_value")
        matched_span = _lookup_entry(key)
        canon_key = matched_span.key if matched_span is not None else key
        if field_name != "ENTRYTYPE" and (raw_new is None or str(raw_new) == ""):
            deleted_fields.setdefault(canon_key, set()).add(field_name.lower())

    for change in ordered_changes:
        key = str(change["key"])
        field_name = str(change["field"])
        raw_new = change.get("to") if "to" in change else change.get("new_value")
        new_val = "" if raw_new is None else str(raw_new)
        reason = str(change.get("reason") or change.get("kind") or "")
        evidence_ids = [str(e) for e in (change.get("evidence_ids") or []) if e]
        source_urls = [str(u) for u in (change.get("source_urls") or []) if u]

        span = _lookup_entry(key)
        if span is None:
            skipped.append({"key": key, "field": field_name, "reason": "entry_not_found"})
            continue

        if field_name == "ENTRYTYPE":
            clean_type = new_val.strip().lstrip("@")
            if not clean_type or clean_type.lower() == span.entry_type.lower():
                skipped.append({"key": key, "field": field_name, "reason": "no_change"})
                continue
            hunks.append(
                PatchHunk(
                    key=key,
                    field="ENTRYTYPE",
                    old_value=span.entry_type,
                    new_value=clean_type,
                    start_offset=span.type_start,
                    end_offset=span.type_end,
                    line_start=_line_number(raw_bib, span.type_start),
                    line_end=_line_number(raw_bib, span.type_end),
                    reason=reason,
                    evidence_ids=evidence_ids,
                    source_urls=source_urls,
                )
            )
            continue

        existing = next(
            (f for f in span.fields if f.name_lower == field_name.lower()), None
        )

        if existing is not None:
            if new_val == "":
                # Cleanly delete the existing field line
                hunks.append(
                    PatchHunk(
                        key=key,
                        field=existing.name,
                        old_value=raw_bib[existing.field_start : existing.field_end],
                        new_value="",
                        start_offset=existing.field_start,
                        end_offset=existing.field_end,
                        line_start=_line_number(raw_bib, existing.field_start),
                        line_end=_line_number(raw_bib, existing.field_end),
                        reason=reason,
                        evidence_ids=evidence_ids,
                        source_urls=source_urls,
                    )
                )
                continue

            if _has_macro_or_concat(existing.raw_value):
                expanded = _expand_raw_value(existing.raw_value, strings)
                if expanded == new_val or existing.raw_value.strip() == new_val.strip():
                    skipped.append({"key": key, "field": existing.name, "reason": "no_change"})
                    continue

            formatted = _format_value(new_val, existing.style, span.default_style)
            if formatted == existing.raw_value:
                skipped.append({"key": key, "field": existing.name, "reason": "no_change"})
                continue

            hunks.append(
                PatchHunk(
                    key=key,
                    field=existing.name,
                    old_value=existing.raw_value,
                    new_value=formatted,
                    start_offset=existing.val_start,
                    end_offset=existing.val_end,
                    line_start=_line_number(raw_bib, existing.val_start),
                    line_end=_line_number(raw_bib, existing.val_end),
                    reason=reason,
                    evidence_ids=evidence_ids,
                    source_urls=source_urls,
                )
            )
        else:
            if new_val == "":
                skipped.append({"key": key, "field": field_name, "reason": "empty_new_value"})
                continue
            formatted = _format_value(new_val, span.default_style, span.default_style)
            surviving = [
                f for f in span.fields if f.name_lower not in deleted_fields.get(span.key, set())
            ]
            if surviving:
                last = surviving[-1]
                if last.has_comma:
                    insert_pos = last.comma_end
                    insertion = f"{nl}{span.default_indent}{field_name}{span.default_eq}{formatted},"
                else:
                    insert_pos = last.val_end
                    insertion = f",{nl}{span.default_indent}{field_name}{span.default_eq}{formatted}"
            else:
                insert_pos = span.header_comma_end
                insertion = f"{nl}{span.default_indent}{field_name}{span.default_eq}{formatted},{nl}"

            line_no = _line_number(raw_bib, insert_pos)
            hunks.append(
                PatchHunk(
                    key=key,
                    field=field_name,
                    old_value="",
                    new_value=insertion,
                    start_offset=insert_pos,
                    end_offset=insert_pos,
                    line_start=line_no,
                    line_end=line_no,
                    reason=reason,
                    evidence_ids=evidence_ids,
                    source_urls=source_urls,
                )
            )

    patched_bib = apply_bib_patch(raw_bib, hunks)
    unified_diff = "".join(
        difflib.unified_diff(
            raw_bib.splitlines(keepends=True),
            patched_bib.splitlines(keepends=True),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
        )
    )
    return {
        "hunks": [h.to_dict() for h in hunks],
        "patched_bib": patched_bib,
        "unified_diff": unified_diff,
        "skipped": skipped,
    }


__all__ = ["apply_bib_patch", "build_bib_patch"]
