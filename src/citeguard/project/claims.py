"""LaTeX manuscript citation-context extractor for optional claim-consistency checks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from citeguard.project.bbl import _clean_latex_text
from citeguard.project.latex import (
    _COMMAND_WORD_RE,
    _IMPORT_RE,
    _INPUT_RE,
    _OPT_ARG_RE,
    _PAREN_ARG_RE,
    ALL_CITE_COMMANDS,
    MULTI_CITE_COMMANDS,
    _skip_balanced,
    active_tex,
    list_tex_candidates,
)

_SECTION_RE = re.compile(
    r"\\(?:section|subsection|subsubsection|chapter|paragraph)\*?(?:\s*\[[^\]]*\])?\s*\{"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\\(\[\u4e00-\u9fff])|\n[ \t]*\n+")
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

    def walk(tex_file: Path) -> None:
        resolved = tex_file.resolve()
        if resolved in visited or not resolved.is_file():
            return
        visited.add(resolved)
        ordered.append(resolved)
        cleaned = active_tex(_read_tex_safe(resolved))
        for m in _INPUT_RE.finditer(cleaned):
            inc = _resolve_tex_include(resolved.parent, m.group(1), root)
            if inc is not None:
                walk(inc)
        for m in _IMPORT_RE.finditer(cleaned):
            sub_dir = (resolved.parent / m.group(1).strip()).resolve()
            if sub_dir == root or sub_dir.is_relative_to(root):
                inc = _resolve_tex_include(sub_dir, m.group(2), root)
                if inc is not None:
                    walk(inc)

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
    """Split cleaned TeX into (start, end, clean_text) sentence spans."""
    spans: list[tuple[int, int, str]] = []
    last = 0
    for m in _SENTENCE_SPLIT_RE.finditer(cleaned):
        seg = cleaned[last : m.start()]
        if seg.strip():
            spans.append((last, m.start(), seg))
        last = m.end()
    if last < len(cleaned) and cleaned[last:].strip():
        spans.append((last, len(cleaned), cleaned[last:]))
    return spans


def _clean_prose(raw: str) -> str:
    no_cite = _CITE_STRIP_RE.sub(" [CITATION] ", raw)
    cleaned = _clean_latex_text(no_cite)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _find_cite_occurrences(cleaned: str) -> list[tuple[int, int, list[str]]]:
    """Find (start_offset, line_no, keys) for every non-nocite whitelisted citation command."""
    occurrences: list[tuple[int, int, list[str]]] = []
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
        while True:
            while m_opt := _OPT_ARG_RE.match(cleaned, cur):
                cur = m_opt.end()
            ws = cur
            while ws < n and cleaned[ws] in " \t\r\n":
                ws += 1
            if ws >= n or cleaned[ws] != "{":
                break
            end = _skip_balanced(cleaned, ws, "{", "}")
            raw_keys = cleaned[ws + 1 : end - 1]
            for raw_k in raw_keys.split(","):
                k = raw_k.strip()
                if k and k != "*":
                    keys.append(k)
            cur = end
            if not is_multi:
                break

        if keys:
            line_no = cleaned.count("\n", 0, match.start()) + 1
            occurrences.append((match.start(), line_no, keys))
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
    for start_off, line_no, keys in occurrences:
        # Locate sentence index containing start_off
        sent_idx = 0
        for idx, (s_start, s_end, _raw) in enumerate(spans):
            if s_start <= start_off <= s_end:
                sent_idx = idx
                break
        if not spans:
            continue

        sentence = _clean_prose(spans[sent_idx][2])
        win_parts = [
            _clean_prose(spans[i][2])
            for i in range(max(0, sent_idx - 1), min(len(spans), sent_idx + 2))
        ]
        context_text = " ".join(p for p in win_parts if p).strip()
        section = _section_at(start_off, headings)

        for key in keys:
            bucket = contexts.setdefault(key, [])
            if len(bucket) >= _MAX_CONTEXTS_PER_KEY:
                continue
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
