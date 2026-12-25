"""LaTeX project citation collector and source analyzer."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from citesieve.core.loader import inspect_bib, resolve_inheritance
from citesieve.i18n import t

# Explicit citation-command whitelist (case-insensitive matching covers capitalized
# variants such as \Citep, \Textcite, \Autocite, \Parencite, etc.).
SINGLE_CITE_COMMANDS: frozenset[str] = frozenset(
    {
        "cite",
        "citep",
        "citet",
        "citealt",
        "citealp",
        "citeauthor",
        "citeyear",
        "citeyearpar",
        "citefullauthor",
        "autocite",
        "parencite",
        "textcite",
        "footcite",
        "footcitetext",
        "smartcite",
        "supercite",
        "citenum",
        "citetitle",
        "fullcite",
        "footfullcite",
        "notecite",
        "pnotecite",
        "fnotecite",
        "nocite",
        "onlinecite",
        "shortcite",
        "shortcitea",
        "shortciten",
        "citea",
        "citen",
        "citenp",
        "citeyearnp",
        "citeurl",
        "volcite",
        "pvolcite",
        "fvolcite",
        "tvolcite",
    }
)

VOL_CITE_COMMANDS: frozenset[str] = frozenset(
    {
        "volcite",
        "pvolcite",
        "fvolcite",
        "tvolcite",
    }
)

MULTI_CITE_COMMANDS: frozenset[str] = frozenset(
    {
        "cites",
        "parencites",
        "textcites",
        "footcites",
        "footcitetexts",
        "autocites",
        "smartcites",
        "supercites",
    }
)

ALL_CITE_COMMANDS: frozenset[str] = SINGLE_CITE_COMMANDS | MULTI_CITE_COMMANDS

# Scan comments, verbatim environments, and \verb in source order while keeping newlines.
_TEX_LITERAL_RE = re.compile(
    r"\\begin\s*\{(?P<env>verbatim\*?|Verbatim\*?|lstlisting|minted|comment)\}"
    r"|\\verb\*?(?![A-Za-z])(?P<delimiter>[^\s])"
    r"|\\[%\\]"
    r"|%[^\n]*"
)

# Macro definition commands whose bodies should never be parsed as citations.
_MACRO_DEF_RE = re.compile(
    r"\\(?:(?:re|provide)?newcommand|Declare[A-Za-z]+)\b\*?"
)

# Whitelisted citation command pattern: match any control word, then filter via whitelist.
_COMMAND_WORD_RE = re.compile(r"\\([A-Za-z]+)\*?")
_OPT_ARG_RE = re.compile(r"\s*\[[^\]]*\]")
_PAREN_ARG_RE = re.compile(r"\s*\([^)]*\)")

# File inclusion & bibliography patterns.
_INPUT_RE = re.compile(r"\\(?:input|include|subfile)(?:\s*\{([^}]+)\}|[ \t]+([^\s{}\\%]+))")
_IMPORT_RE = re.compile(
    r"\\(?:(?:sub)?import|(?:sub)?includefrom)\s*\{([^}]+)\}\s*\{([^}]+)\}"
)
_BIB_RE = re.compile(
    r"\\(?:bibliography|addbibresource)(?:\s*\[[^\]]*\])*\s*\{([^}]+)\}"
)
_DOCUMENTCLASS_RE = re.compile(r"\\documentclass\b")
_EXCLUDED_DOC_CLASSES: frozenset[str] = frozenset({"subfiles", "standalone"})
_BEGIN_DOCUMENT_RE = re.compile(r"\\begin\s*\{document\}")


def _skip_balanced(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    """Advance past a balanced delimiter group starting at text[pos] == open_ch."""
    if pos >= len(text) or text[pos] != open_ch:
        return pos
    depth = 0
    brace_depth = 0
    idx = pos
    n = len(text)
    while idx < n:
        ch = text[idx]
        if ch == "\\" and idx + 1 < n:
            idx += 2
            continue
        if open_ch == "[" and ch == "{":
            brace_depth += 1
        elif open_ch == "[" and ch == "}":
            brace_depth = max(0, brace_depth - 1)
        elif ch == open_ch and (open_ch != "[" or brace_depth == 0):
            depth += 1
        elif ch == close_ch and (open_ch != "[" or brace_depth == 0):
            depth -= 1
            if depth == 0:
                return idx + 1
        idx += 1
    return n


def _skip_opt_args(text: str, pos: int) -> int:
    """Skip zero or more optional [...] arguments respecting nested brackets and braces."""
    n = len(text)
    idx = pos
    while idx < n:
        ws = idx
        while ws < n and text[ws] in " \t\r\n":
            ws += 1
        if ws >= n or text[ws] != "[":
            break
        idx = _skip_balanced(text, ws, "[", "]")
    return idx


def _documentclass_name(text: str) -> str | None:
    """Return lowercased class name from \\documentclass[...]{name}, or None if absent."""
    match = _DOCUMENTCLASS_RE.search(text)
    if not match:
        return None
    idx = _skip_opt_args(text, match.end())
    arg, _ = _read_braced_arg(text, idx)
    return arg.strip().lower() if arg is not None else ""


def _strip_macro_definitions(text: str) -> str:
    """Mask \\newcommand / \\renewcommand / \\providecommand / \\Declare* definitions.

    Preserves exact newline counts so line numbers remain accurate.
    """
    chunks: list[str] = []
    pos = 0
    n = len(text)
    while match := _MACRO_DEF_RE.search(text, pos):
        start = match.start()
        idx = match.end()
        chunks.append(text[pos:start])
        # Consume optional target command token: {\cmd} or \cmd
        while idx < n and text[idx].isspace():
            idx += 1
        if idx < n and text[idx] == "{":
            idx = _skip_balanced(text, idx, "{", "}")
        elif idx < n and text[idx] == "\\":
            idx += 1
            while idx < n and text[idx].isalpha():
                idx += 1
        # Consume optional [args] / [default] and up to 5 braced groups (covers
        # \newcommand{\foo}[1][def]{body} and \DeclareCiteCommand{\c}{p}{l}{s}{p}).
        consumed_braces = 0
        while idx < n and consumed_braces < 6:
            ws = idx
            while ws < n and text[ws] in " \t\r\n":
                ws += 1
            if ws >= n:
                break
            if text[ws] == "[":
                idx = _skip_balanced(text, ws, "[", "]")
            elif text[ws] == "{":
                idx = _skip_balanced(text, ws, "{", "}")
                consumed_braces += 1
                # Standard \newcommand has 1 body brace group; \Declare* may have up to 5.
                if not match.group(0).startswith("\\Declare"):
                    break
            else:
                break
        newlines = text.count("\n", start, idx)
        chunks.append(" " + ("\n" * newlines) + " ")
        pos = idx
    chunks.append(text[pos:])
    return "".join(chunks)


def active_tex(text: str) -> str:
    """Strip LaTeX comments, verbatim blocks, \\verb, and macro definitions.

    Preserves newline positions so line-number mapping remains exact.
    """
    chunks: list[str] = []
    start = 0
    while match := _TEX_LITERAL_RE.search(text, start):
        end = match.end()
        if match["env"]:
            close = re.compile(
                r"\\end\s*\{" + re.escape(match["env"]) + r"\}"
            ).search(text, end)
            end = close.end() if close else len(text)
        elif match["delimiter"]:
            newline = text.find("\n", end)
            limit = newline if newline >= 0 else len(text)
            close_pos = text.find(match["delimiter"], end, limit)
            end = close_pos + 1 if close_pos >= 0 else limit
        else:
            # Escaped \% or \\ — preserve as harmless spaces if \% / \\
            pass
        newlines = text.count("\n", match.start(), end)
        chunks.append(text[start : match.start()])
        chunks.append(" " + ("\n" * newlines) + " ")
        start = end
    chunks.append(text[start:])
    stripped = "".join(chunks)
    return _strip_macro_definitions(stripped)


def _read_braced_arg(text: str, pos: int) -> tuple[str | None, int]:
    """Read whitespace + optional {content} starting at pos."""
    n = len(text)
    idx = pos
    while idx < n and text[idx].isspace():
        idx += 1
    if idx >= n or text[idx] != "{":
        return None, pos
    end = _skip_balanced(text, idx, "{", "}")
    return text[idx + 1 : end - 1], end


def extract_cited_keys(
    text: str,
    *,
    file: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """Extract citation keys and their source locations from LaTeX text.

    Uses an explicit citation-command whitelist and ignores macro definitions,
    comments, and verbatim environments.
    """
    cleaned = active_tex(text)
    citations: dict[str, list[dict[str, Any]]] = {}
    n = len(cleaned)
    pos = 0
    while match := _COMMAND_WORD_RE.search(cleaned, pos):
        cmd_lower = match.group(1).lower()
        pos = match.end()
        if cmd_lower not in ALL_CITE_COMMANDS:
            continue
        line_no = cleaned.count("\n", 0, match.start()) + 1
        idx = pos
        if cmd_lower in MULTI_CITE_COMMANDS:
            # Optional global pre/post notes in (...)
            while paren := _PAREN_ARG_RE.match(cleaned, idx):
                idx = paren.end()
            # Consume one or more [opt]*{keys} groups
            while idx < n:
                saved = idx
                idx = _skip_opt_args(cleaned, idx)
                arg, next_idx = _read_braced_arg(cleaned, idx)
                if arg is None:
                    idx = saved
                    break
                for raw_key in arg.split(","):
                    key = raw_key.strip()
                    if key:
                        citations.setdefault(key, []).append(
                            {"file": file, "line": line_no}
                        )
                idx = next_idx
            pos = idx
        elif cmd_lower in VOL_CITE_COMMANDS:
            # \volcite[prenote]{volume}[page]{key}
            idx = _skip_opt_args(cleaned, idx)
            first_arg, after_first = _read_braced_arg(cleaned, idx)
            if first_arg is None:
                continue
            after_page = _skip_opt_args(cleaned, after_first)
            second_arg, after_second = _read_braced_arg(cleaned, after_page)
            arg = second_arg if second_arg is not None else first_arg
            next_idx = after_second if second_arg is not None else after_first
            for raw_key in arg.split(","):
                key = raw_key.strip()
                if key:
                    citations.setdefault(key, []).append(
                        {"file": file, "line": line_no}
                    )
            pos = next_idx
        else:
            idx = _skip_opt_args(cleaned, idx)
            arg, next_idx = _read_braced_arg(cleaned, idx)
            if arg is None:
                continue
            for raw_key in arg.split(","):
                key = raw_key.strip()
                if key:
                    citations.setdefault(key, []).append(
                        {"file": file, "line": line_no}
                    )
            pos = next_idx
    return citations


def _read_tex_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    return raw.lstrip("\ufeff")


def list_tex_candidates(root: Path) -> list[Path]:
    """List root .tex candidates inside a directory, prioritizing \\documentclass files."""
    tex_files = sorted(
        p
        for p in root.rglob("*.tex")
        if not any(part.startswith(".") or part == "__MACOSX" for part in p.relative_to(root).parts)
    )
    if not tex_files:
        return []
    doc_roots: list[Path] = []
    for path in tex_files:
        try:
            text = active_tex(_read_tex_text(path))
        except OSError:
            continue
        doc_class = _documentclass_name(text)
        if doc_class is not None and doc_class not in _EXCLUDED_DOC_CLASSES and _BEGIN_DOCUMENT_RE.search(text):
            doc_roots.append(path)
    if doc_roots:
        return doc_roots
    # Fallback: .tex files not included by another .tex file
    included: set[Path] = set()
    for path in tex_files:
        try:
            text = active_tex(_read_tex_text(path))
        except OSError:
            continue
        for match in _INPUT_RE.finditer(text):
            raw_inc = (match.group(1) or match.group(2) or "").strip()
            if not raw_inc:
                continue
            name = Path(raw_inc)
            if not name.suffix:
                name = name.with_suffix(".tex")
            included.add((path.parent / name).resolve())
            included.add((root / name).resolve())
    roots = [p for p in tex_files if p.resolve() not in included]
    return roots or tex_files


def _check_containment(target: Path, upload_root: Path | None) -> None:
    if upload_root is None:
        return
    resolved_root = upload_root.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Referenced path escapes project root: {target}")


def _resolve_resource(
    main_dir: Path,
    current_dir: Path,
    rel: Path,
    *,
    upload_root: Path | None,
) -> Path:
    if upload_root is not None and rel.is_absolute():
        raise ValueError(f"Absolute path not permitted inside uploaded project: {rel}")
    if rel.is_absolute():
        return rel.resolve()
    candidates = [
        (current_dir / rel).resolve(),
        (main_dir / rel).resolve(),
    ]
    if upload_root is not None:
        resolved_root = upload_root.resolve()
        safe = [c for c in candidates if c.is_relative_to(resolved_root)]
        if not safe:
            raise ValueError(f"Referenced path escapes project root: {rel}")
        candidates = safe
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def _select_entry_point(
    path: Path,
    *,
    main: str = "",
    upload_root: Path | None = None,
) -> Path:
    resolved = path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Input path does not exist: {path}")
    if not resolved.is_dir():
        _check_containment(resolved, upload_root)
        return resolved
    if main:
        main_rel = Path(main)
        if main_rel.is_absolute():
            raise ValueError(f"Main file must be relative to project directory: {main}")
        target = (resolved / main_rel).resolve()
        _check_containment(target, upload_root or resolved)
        if not target.is_file():
            raise ValueError(f"Specified main .tex file not found: {main}")
        return target
    candidates = list_tex_candidates(resolved)
    if len(candidates) == 1:
        return candidates[0].resolve()
    if len(candidates) > 1:
        named_main = [p for p in candidates if p.name.lower() == "main.tex"]
        if len(named_main) == 1:
            return named_main[0].resolve()
        rel_names = ", ".join(str(p.relative_to(resolved)) for p in candidates[:8])
        raise ValueError(
            f"Multiple candidate main .tex files found ({rel_names}); specify main_tex explicitly"
        )
    bib_files = sorted(resolved.glob("*.bib"))
    if len(bib_files) == 1:
        return bib_files[0].resolve()
    if len(bib_files) > 1:
        raise ValueError("Multiple .bib files found and no .tex file present; specify a file explicitly")
    bbl_files = sorted(resolved.glob("*.bbl"))
    if len(bbl_files) == 1:
        return bbl_files[0].resolve()
    if len(bbl_files) > 1:
        raise ValueError("Multiple .bbl files found and no .tex file present; specify a file explicitly")
    raise ValueError("No .tex, .bib, or .bbl files found in project directory")


def _walk_tex_project(
    main_tex_path: Path,
    *,
    upload_root: Path | None = None,
    lang: str = "zh",
) -> tuple[list[Path], list[Path], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Recursively collect .tex files, .bib files, and cited keys from main_tex_path."""
    main_dir = main_tex_path.parent.resolve()
    tex_files: list[Path] = []
    bib_files: list[Path] = []
    citations: dict[str, list[dict[str, Any]]] = {}
    diagnostics: list[dict[str, Any]] = []
    visited: set[Path] = set()
    pending: list[Path] = [main_tex_path.resolve()]

    while pending:
        current = pending.pop(0)
        if current in visited:
            continue
        _check_containment(current, upload_root)
        visited.add(current)
        if not current.is_file():
            diagnostics.append(
                {
                    "code": "MISSING_TEX_INPUT",
                    "file": str(current),
                    "message": t("diag.MISSING_TEX_INPUT", lang=lang, path=str(current)),
                    "severity": "warning",
                }
            )
            continue
        tex_files.append(current)
        raw_text = _read_tex_text(current)
        cleaned = active_tex(raw_text)

        # Extract citations using whitelist
        file_cites = extract_cited_keys(raw_text, file=str(current))
        for key, locs in file_cites.items():
            citations.setdefault(key, []).extend(locs)

        # Collect bibliography resources
        for match in _BIB_RE.finditer(cleaned):
            for raw_name in match.group(1).split(","):
                name = raw_name.strip()
                if not name:
                    continue
                bib_rel = Path(name)
                if not bib_rel.suffix:
                    bib_rel = bib_rel.with_suffix(".bib")
                bib_path = _resolve_resource(
                    main_dir, current.parent, bib_rel, upload_root=upload_root
                )
                if bib_path not in bib_files:
                    bib_files.append(bib_path)

        # Collect \input, \include, \subfile (both braced and brace-less)
        for match in _INPUT_RE.finditer(cleaned):
            name = (match.group(1) or match.group(2) or "").strip()
            if not name:
                continue
            inc_rel = Path(name)
            if not inc_rel.suffix:
                inc_rel = inc_rel.with_suffix(".tex")
            inc_path = _resolve_resource(
                main_dir, current.parent, inc_rel, upload_root=upload_root
            )
            if inc_path not in visited:
                pending.append(inc_path)

        # Collect \import{dir}{file}, \subimport{dir}{file}, \includefrom, \subincludefrom
        for match in _IMPORT_RE.finditer(cleaned):
            dir_part = match.group(1).strip()
            file_part = match.group(2).strip()
            if not file_part:
                continue
            inc_rel = Path(dir_part) / file_part
            if not inc_rel.suffix:
                inc_rel = inc_rel.with_suffix(".tex")
            inc_path = _resolve_resource(
                main_dir, current.parent, inc_rel, upload_root=upload_root
            )
            if inc_path not in visited:
                pending.append(inc_path)

    return tex_files, bib_files, citations, diagnostics


def collect_latex_project(
    path: Path | str,
    *,
    main: str = "",
    upload_root: Path | None = None,
) -> dict[str, Any]:
    """Collect a LaTeX project (dir or .tex) or standalone .bib file.

    Returns the locked project dictionary specified in architecture.md Section 5.
    """
    target = Path(path)
    selected = _select_entry_point(target, main=main, upload_root=upload_root)
    suffix = selected.suffix.lower()
    if suffix not in {".tex", ".bib", ".bbl"}:
        raise ValueError(
            f"Unsupported project entry file: {selected.name} (expected .tex, .bib, or .bbl)"
        )

    diagnostics: list[dict[str, Any]] = []
    tex_paths: list[Path] = []
    bib_paths: list[Path] = []
    bbl_paths: list[Path] = []
    citations: dict[str, list[dict[str, Any]]] | None = None
    main_tex_str = ""
    source_format = "bib"

    if suffix == ".tex":
        main_tex_str = str(selected)
        tex_paths, bib_paths, citations, walk_diags = _walk_tex_project(
            selected, upload_root=upload_root
        )
        diagnostics.extend(walk_diags)
    elif suffix == ".bbl":
        bbl_paths = [selected]
        source_format = "bbl"
    else:
        bib_paths = [selected]

    all_entries: list[dict[str, Any]] = []
    raw_bib_parts: list[str] = []
    missing_bib_diags: list[dict[str, Any]] = []

    for bib_path in bib_paths:
        if not bib_path.is_file():
            missing_bib_diags.append(
                {
                    "code": "MISSING_BIB",
                    "file": str(bib_path),
                    "message": t("diag.MISSING_BIB", lang="zh", path=str(bib_path)),
                    "severity": "error",
                }
            )
            continue
        try:
            parsed = inspect_bib(bib_path, resolve_inherited_fields=False)
            all_entries.extend(parsed.entries)
            diagnostics.extend(parsed.diagnostics)
            raw_text = parsed.raw_text or bib_path.read_text(encoding="utf-8", errors="replace")
            raw_bib_parts.append(raw_text)
        except (OSError, UnicodeError) as exc:
            diagnostics.append(
                {
                    "code": "PARSE_ERROR",
                    "file": str(bib_path),
                    "message": t("diag.PARSE_ERROR", lang="zh", detail=str(exc)),
                    "severity": "error",
                }
            )

    # Automatic .bbl fallback when a LaTeX project has no readable .bib entries
    if suffix == ".tex" and not all_entries:
        candidate_bbls: list[Path] = []
        same_stem = selected.with_suffix(".bbl")
        if same_stem.is_file():
            _check_containment(same_stem, upload_root)
            resolved_same = same_stem.resolve()
            try:
                from citesieve.project.bbl import inspect_bbl

                parsed_same = inspect_bbl(resolved_same, disambiguate_keys=False)
            except (OSError, UnicodeError):
                parsed_same = None
            if parsed_same is not None and parsed_same.entries:
                candidate_bbls = [resolved_same]
        if not candidate_bbls:
            for found_bbl in sorted(selected.parent.rglob("*.bbl")):
                resolved_bbl = found_bbl.resolve()
                if upload_root is not None and not resolved_bbl.is_relative_to(upload_root.resolve()):
                    continue
                if resolved_bbl not in candidate_bbls:
                    candidate_bbls.append(resolved_bbl)
        if candidate_bbls:
            bbl_paths = candidate_bbls
            source_format = "bbl"
        else:
            # Also check inline \begin{thebibliography} inside visited .tex files
            from citesieve.project.bbl import parse_bbl

            for tp in tex_paths:
                t_raw = _read_tex_text(tp)
                if "\\begin{thebibliography}" in t_raw or "\\bibitem" in t_raw:
                    inline_entries = parse_bbl(t_raw, source_file=str(tp))
                    if inline_entries:
                        all_entries.extend(inline_entries)
                        source_format = "bbl"
            if not all_entries:
                if missing_bib_diags:
                    diagnostics.extend(missing_bib_diags)
                elif not bib_paths:
                    diagnostics.append(
                        {
                            "code": "MISSING_BIB",
                            "file": str(selected),
                            "message": t("diag.MISSING_BIB", lang="zh", path=str(selected)),
                            "severity": "error",
                        }
                    )
    elif missing_bib_diags:
        diagnostics.extend(missing_bib_diags)

    if bbl_paths:
        from citesieve.project.bbl import inspect_bbl

        for bbl_path in bbl_paths:
            try:
                parsed_bbl = inspect_bbl(bbl_path, disambiguate_keys=False)
                all_entries.extend(parsed_bbl.entries)
                if not parsed_bbl.entries:
                    diagnostics.extend(parsed_bbl.diagnostics)
            except (OSError, UnicodeError) as exc:
                diagnostics.append(
                    {
                        "code": "PARSE_ERROR",
                        "file": str(bbl_path),
                        "message": t("diag.PARSE_ERROR", lang="zh", detail=str(exc)),
                        "severity": "error",
                    }
                )

    # Detect duplicate citation keys across collected .bib files
    key_counts = Counter(entry.get("ID", "") for entry in all_entries if entry.get("ID"))
    for dup_key, count in key_counts.items():
        if count > 1 and source_format != "bbl":
            diagnostics.append(
                {
                    "code": "DUPLICATE_KEY",
                    "key": dup_key,
                    "message": t("diag.DUPLICATE_KEY", lang="zh").format(
                        key=dup_key, count=count
                    ),
                    "severity": "warning",
                }
            )

    # Resolve cross-file crossref / xdata inheritance via core.loader
    resolved_entries = resolve_inheritance(all_entries, diagnostics=diagnostics)
    if resolved_entries is None:
        resolved_entries = all_entries

    bib_entries = [
        entry
        for entry in resolved_entries
        if str(entry.get("ENTRYTYPE", "")).lower() != "xdata"
    ]
    if source_format == "bbl":
        from citesieve.project.bbl import disambiguate_bbl_keys

        diagnostics.extend(disambiguate_bbl_keys(bib_entries))
    entry_ids = {entry.get("_original_key", entry["ID"]) for entry in bib_entries}

    cited_keys: list[str] = []
    uncited_keys: list[str] = []
    missing_keys: list[str] = []

    if citations is not None:
        nocite_all = "*" in citations
        cited_keys = [k for k in citations if k != "*"]
        cited_set = set(cited_keys)
        missing_keys = [k for k in cited_keys if k not in entry_ids]
        if nocite_all:
            selected_entries = list(bib_entries)
            uncited_keys = []
        else:
            selected_entries = [e for e in bib_entries if e.get("_original_key", e["ID"]) in cited_set]
            uncited_keys = [e["ID"] for e in bib_entries if e.get("_original_key", e["ID"]) not in cited_set]

        for entry in selected_entries:
            key = entry.get("ID", "")
            entry["_citation_locations"] = [] if "_original_key" in entry else list(citations.get(key, []))

        if missing_keys:
            diagnostics.append(
                {
                    "code": "MISSING_CITED_KEYS",
                    "message": t(
                        "diag.MISSING_CITED_KEYS",
                        lang="zh",
                        count=len(missing_keys),
                        keys=", ".join(missing_keys[:10]),
                    ),
                    "severity": "warning",
                }
            )
        if uncited_keys:
            diagnostics.append(
                {
                    "code": "UNUSED_ENTRIES",
                    "count": len(uncited_keys),
                    "message": t("diag.UNUSED_ENTRIES", lang="zh", count=len(uncited_keys)),
                    "severity": "warning",
                }
            )
    else:
        selected_entries = list(bib_entries)

    if not selected_entries and not any(d.get("severity") == "error" for d in diagnostics):
        diagnostics.append(
            {
                "code": "NO_ENTRIES",
                "message": t("diag.NO_ENTRIES", lang="zh"),
                "severity": "error",
            }
        )

    return {
        "main_tex": main_tex_str,
        "tex_files": [str(p) for p in tex_paths],
        "bib_files": [str(p) for p in bib_paths],
        "bbl_files": [str(p) for p in bbl_paths],
        "source_format": source_format,
        "cited_keys": cited_keys,
        "uncited_keys": uncited_keys,
        "missing_keys": missing_keys,
        "entries": selected_entries,
        "diagnostics": diagnostics,
        "raw_bib": "\n\n".join(raw_bib_parts),
    }


__all__ = [
    "ALL_CITE_COMMANDS",
    "MULTI_CITE_COMMANDS",
    "SINGLE_CITE_COMMANDS",
    "active_tex",
    "collect_latex_project",
    "extract_cited_keys",
    "list_tex_candidates",
]
