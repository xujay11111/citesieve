"""LaTeX manuscript citation-context extractor for optional claim-consistency checks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from citesieve.project.bbl import _clean_latex_text, _replace_cmd
from citesieve.project.latex import (
    _COMMAND_WORD_RE,
    _IMPORT_RE,
    _INPUT_RE,
    _PAREN_ARG_RE,
    ALL_CITE_COMMANDS,
    MULTI_CITE_COMMANDS,
    VOL_CITE_COMMANDS,
    _read_braced_arg,
    _skip_balanced,
    _skip_opt_args,
    active_tex,
    list_tex_candidates,
)

_SECTION_RE = re.compile(
    r"\\(?:section|subsection|subsubsection|chapter|paragraph)\*?(?:\s*\[[^\]]*\])?\s*\{"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\\(\[\u4e00-\u9fff])|\n[ \t]*\n+")
_ABBREV_END_RE = re.compile(
    r"(?i:\bet\s+al|\bfigs?|\btabs?|\beqs?|\bsecs?|\brefs?|\be\.g|\bi\.e|"
    r"\bvs|\bpp?|\bno|\bvol|\bdr|\bmrs?|\bms|\bprof|\bcf|\betc|"
    r"\bch|\bapp|\balg|\bthm|\bdef|\bprop|\blem|\bcor|\brem)\.$"
)
_INITIAL_END_RE = re.compile(r"(?:^|[\s(\[{,~])[A-Z]\.$")
_NON_PROSE_STRIP_CMDS = (
    "label",
    "ref",
    "eqref",
    "pageref",
    "autoref",
    "cref",
    "Cref",
    "includegraphics",
)
_CITE_STRIP_RE = re.compile(
    r"\\(?:" + "|".join(sorted(ALL_CITE_COMMANDS, key=len, reverse=True)) + r")\*?(?:\s*\[[^\]]*\])*\s*\{[^}]*\}",
    re.I,
)
_MAX_CONTEXTS_PER_KEY = 10


def _read_tex_safe(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _resolve_tex_include(base_dir: Path, raw_target: str, root: Path) -> Path | None:
    target = raw_target.strip()
    if not target:
        return None
    candidates = [base_dir / target]
    if not target.lower().endswith(".tex"):
        candidates.append(base_dir / f"{target}.tex")
    root_resolved = root.resolve()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved.is_file() and (resolved == root_resolved or resolved.is_relative_to(root_resolved)):
            return resolved
    return None


def _collect_active_tex_files(path: Path, *, main: str = "") -> tuple[Path, list[Path]]:
    """Resolve main .tex and recursively collect all included .tex files with cycle protection."""
    target = Path(path).resolve()
    if target.is_file():
        root = target.parent
        entry_tex = target
    elif target.is_dir():
        root = target
        if main:
            cand = (root / main).resolve()
            if cand.is_file() and cand.is_relative_to(root):
                entry_tex = cand
            else:
                raise ValueError(f"Main .tex file not found inside project: {main}")
        else:
            cands = list_tex_candidates(root)
            if not cands:
                texs = sorted(root.rglob("*.tex"))
                if not texs:
                    return root, []
                entry_tex = texs[0]
            else:
                named = [p for p in cands if p.name.lower() in {"main.tex", "ms.tex", "paper.tex"}]
                entry_tex = named[0] if named else cands[0]
    else:
        return target.parent, []

    ordered: list[Path] = []
    visited: set[Path] = set()
    main_dir = entry_tex.resolve().parent

    def walk(tex_file: Path) -> None:
        resolved = tex_file.resolve()
        if resolved in visited or not resolved.is_file():
            return
        visited.add(resolved)
        ordered.append(resolved)
        cleaned = active_tex(_read_tex_safe(resolved))
        for m in _INPUT_RE.finditer(cleaned):
            raw_target = (m.group(1) or m.group(2) or "").strip()
            if not raw_target:
                continue
            inc = (
                _resolve_tex_include(resolved.parent, raw_target, root)
                or _resolve_tex_include(main_dir, raw_target, root)
                or _resolve_tex_include(root, raw_target, root)
            )
            if inc is not None:
                walk(inc)
        for m in _IMPORT_RE.finditer(cleaned):
            dir_part = m.group(1).strip()
            file_part = m.group(2).strip()
            for base in (resolved.parent, main_dir, root):
                sub_dir = (base / dir_part).resolve()
                if sub_dir == root or sub_dir.is_relative_to(root):
                    inc = _resolve_tex_include(sub_dir, file_part, root)
                    if inc is not None:
                        walk(inc)
                        break

    walk(entry_tex)
    return root, ordered


def _extract_sections(cleaned: str) -> list[tuple[int, str]]:
    """Return sorted (char_offset, section_heading) pairs inside cleaned active TeX."""
    headings: list[tuple[int, str]] = []
    pos = 0
    while m := _SECTION_RE.search(cleaned, pos):
        brace_start = m.end() - 1
        brace_end = _skip_balanced(cleaned, brace_start, "{", "}")
        raw_title = cleaned[brace_start + 1 : brace_end - 1]
        clean_title = _clean_latex_text(raw_title)
        if clean_title:
            headings.append((m.start(), clean_title))
        pos = brace_end
    return headings


def _section_at(offset: int, headings: list[tuple[int, str]]) -> str:
    current = ""
    for pos, heading in headings:
        if pos <= offset:
            current = heading
        else:
            break
    return current


def _split_sentence_spans(cleaned: str) -> list[tuple[int, int, str]]:
    """Split cleaned TeX into abbreviation-aware (start, end, raw_text) sentence spans."""
    spans: list[tuple[int, int, str]] = []
    last = 0
    for m in _SENTENCE_SPLIT_RE.finditer(cleaned):
        sep = m.group()
        is_paragraph_break = "\n" in sep and bool(re.fullmatch(r"\n[ \t]*\n+", sep))
        if not is_paragraph_break:
            before = cleaned[max(0, m.start() - 24) : m.start()]
            if before.endswith(".") and (
                _ABBREV_END_RE.search(before) or _INITIAL_END_RE.search(before)
            ):
                continue
        seg = cleaned[last : m.start()]
        if seg.strip():
            spans.append((last, m.start(), seg))
        last = m.end()
    if last < len(cleaned) and cleaned[last:].strip():
        spans.append((last, len(cleaned), cleaned[last:]))
    return spans


def _strip_non_prose_macros(raw: str) -> str:
    text = raw
    for cmd in _NON_PROSE_STRIP_CMDS:
        text = _replace_cmd(text, cmd, 1, lambda _a: "")
    return text


def _clean_prose(
    raw: str,
    *,
    span_start: int = 0,
    occurrences: list[tuple[int, int, int, list[str]]] | None = None,
    target_key: str = "",
) -> str:
    if occurrences is not None:
        parts: list[str] = []
        cursor = 0
        span_end = span_start + len(raw)
        for c_start, c_end, _line, c_keys in occurrences:
            if c_end <= span_start or c_start >= span_end:
                continue
            rel_start = max(0, c_start - span_start)
            rel_end = min(len(raw), c_end - span_start)
            if rel_start < cursor:
                continue
            parts.append(raw[cursor:rel_start])
            if target_key:
                marker = " [TARGET_CITATION] " if target_key in c_keys else " [OTHER_CITATION] "
            else:
                marker = " [CITATION] "
            parts.append(marker)
            cursor = rel_end
        parts.append(raw[cursor:])
        no_cite = "".join(parts)
    else:
        no_cite = _CITE_STRIP_RE.sub(" [CITATION] ", raw)
    no_macro = _strip_non_prose_macros(no_cite)
    cleaned = _clean_latex_text(no_macro)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _find_cite_occurrences(cleaned: str) -> list[tuple[int, int, int, list[str]]]:
    """Find (start_offset, end_offset, line_no, keys) for every non-nocite whitelisted citation command."""
    occurrences: list[tuple[int, int, int, list[str]]] = []
    n = len(cleaned)
    pos = 0
    while match := _COMMAND_WORD_RE.search(cleaned, pos):
        cmd_lower = match.group(1).lower()
        if cmd_lower not in ALL_CITE_COMMANDS or cmd_lower == "nocite":
            pos = match.end()
            continue

        cur = match.end()
        keys: list[str] = []
        is_multi = cmd_lower in MULTI_CITE_COMMANDS
        if is_multi:
            while m_paren := _PAREN_ARG_RE.match(cleaned, cur):
                cur = m_paren.end()
            while cur < n:
                saved = cur
                cur = _skip_opt_args(cleaned, cur)
                raw_keys, end = _read_braced_arg(cleaned, cur)
                if raw_keys is None:
                    cur = saved
                    break
                for raw_k in raw_keys.split(","):
                    k = raw_k.strip()
                    if k and k != "*":
                        keys.append(k)
                cur = end
        elif cmd_lower in VOL_CITE_COMMANDS:
            cur = _skip_opt_args(cleaned, cur)
            first_arg, after_first = _read_braced_arg(cleaned, cur)
            if first_arg is not None:
                after_page = _skip_opt_args(cleaned, after_first)
                second_arg, after_second = _read_braced_arg(cleaned, after_page)
                raw_keys = second_arg if second_arg is not None else first_arg
                cur = after_second if second_arg is not None else after_first
                for raw_k in raw_keys.split(","):
                    k = raw_k.strip()
                    if k and k != "*":
                        keys.append(k)
        else:
            cur = _skip_opt_args(cleaned, cur)
            raw_keys, end = _read_braced_arg(cleaned, cur)
            if raw_keys is not None:
                for raw_k in raw_keys.split(","):
                    k = raw_k.strip()
                    if k and k != "*":
                        keys.append(k)
                cur = end

        if keys:
            line_no = cleaned.count("\n", 0, match.start()) + 1
            occurrences.append((match.start(), cur, line_no, keys))
        pos = max(cur, match.end())
    return occurrences


def extract_citation_contexts_from_tex(
    text: str,
    *,
    file: str = "main.tex",
) -> dict[str, list[dict[str, Any]]]:
    """Extract citation context sentences from a single LaTeX string."""
    cleaned = active_tex(text)
    headings = _extract_sections(cleaned)
    spans = _split_sentence_spans(cleaned)
    occurrences = _find_cite_occurrences(cleaned)

    contexts: dict[str, list[dict[str, Any]]] = {}
    for start_off, _end_off, line_no, keys in occurrences:
        # Locate sentence index containing start_off
        sent_idx = 0
        for idx, (s_start, s_end, _raw) in enumerate(spans):
            if s_start <= start_off <= s_end:
                sent_idx = idx
                break
        if not spans:
            continue

        section = _section_at(start_off, headings)
        s_start, _s_end, s_raw = spans[sent_idx]

        for key in keys:
            bucket = contexts.setdefault(key, [])
            if len(bucket) >= _MAX_CONTEXTS_PER_KEY:
                continue
            sentence = _clean_prose(
                s_raw,
                span_start=s_start,
                occurrences=occurrences,
                target_key=key,
            )
            win_parts = [
                _clean_prose(
                    spans[i][2],
                    span_start=spans[i][0],
                    occurrences=occurrences,
                    target_key=key,
                )
                for i in range(max(0, sent_idx - 1), min(len(spans), sent_idx + 2))
            ]
            context_text = " ".join(p for p in win_parts if p).strip()
            co_cited = [other for other in keys if other != key]
            bucket.append(
                {
                    "key": key,
                    "file": file,
                    "line": line_no,
                    "section": section,
                    "sentence": sentence,
                    "context": context_text,
                    "co_cited_keys": co_cited,
                }
            )
    return contexts


def extract_citation_contexts(
    path: Path | str,
    *,
    main: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """Recursively extract manuscript citation contexts from a .tex file or LaTeX project dir."""
    root, tex_files = _collect_active_tex_files(Path(path), main=main)
    merged: dict[str, list[dict[str, Any]]] = {}
    for tex_file in tex_files:
        try:
            rel = str(tex_file.resolve().relative_to(root.resolve()))
        except (ValueError, OSError):
            rel = tex_file.name
        per_file = extract_citation_contexts_from_tex(_read_tex_safe(tex_file), file=rel)
        for key, items in per_file.items():
            bucket = merged.setdefault(key, [])
            for item in items:
                if len(bucket) >= _MAX_CONTEXTS_PER_KEY:
                    break
                bucket.append(item)
    return merged


__all__ = [
    "extract_citation_contexts",
    "extract_citation_contexts_from_tex",
]
