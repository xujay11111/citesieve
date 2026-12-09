"""Native LaTeX .bbl parser supporting biblatex, natbib, IEEEtran, ACM, and plain/unsrt/abbrv."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from citeguard.core.compare.identifiers import normalize_doi
from citeguard.core.loader import BibInput
from citeguard.core.names import expand_latex_commands

_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s<>\"{}]+", re.I)
_ARXIV_RE = re.compile(
    r"(?:arxiv\s*(?:preprint\s+)?(?:arxiv\s*)?:\s*"
    r"|(?<![\w.-])(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/\s*)"
    r"(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?!\d)",
    re.I,
)
_URL_RE = re.compile(r'https?://[^\s<>"{}]+', re.I)
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})[a-z]?\b")
_CONFERENCE_RE = re.compile(
    r"\b(?:proceedings|proc\.|conference|conf\.|workshop|symposium|"
    r"neurips|nips|iclr|icml|cvpr|iccv|eccv|wacv|bmvc|"
    r"acl|emnlp|naacl|eacl|coling|aacl|conll|lrec|"
    r"aaai|ijcai|aistats|uai|colt|icassp|interspeech|asru|slt|"
    r"sigir|kdd|www|thewebconf|wsdm|recsys|cikm|"
    r"icse|fse|ase|pldi|popl|oopsla|chi|uist|osdi|sosp|nsdi|"
    r"sigmod|vldb|icde|ccs|usenix|ndss|siggraph|icra|iros|corl|rss)\b",
    re.I,
)
_BIBITEM_CMD_RE = re.compile(r"\\bibitem\b")
_BIBLATEX_ENTRY_RE = re.compile(r"\\entry\s*\{([^}]+)\}\s*\{([^}]+)\}\s*\{[^}]*\}")
_BIBLATEX_ENDENTRY_RE = re.compile(r"\\endentry\b")
_NEWBLOCK_RE = re.compile(r"\\newblock\b")
_APA_AUTHOR_RE = re.compile(
    r"(?:^|[,;&]\s*|\band\s+)([\w’\' -]+),\s*((?:[A-Z]\.(?:[A-Za-z]\.)*(?:-[A-Za-z]\.)?\s*)+)"
)
_UNWRAP_CMDS = (
    "emph",
    "textit",
    "textbf",
    "texttt",
    "textsc",
    "textrm",
    "textsf",
    "textup",
    "textsl",
    "textnormal",
    "mbox",
    "hbox",
    "showarticletitle",
    "showeprint",
    "bibauthor",
    "bibtitle",
    "bibjournal",
    "bibbooktitle",
    "bibyear",
    "bibvolume",
    "bibpages",
    "enquote",
    "text",
    "mathrm",
    "mathsf",
    "mathit",
    "mathbf",
    "mathcal",
    "operatorname",
)

_SYMBOL_ACCENTS: dict[str, str] = {
    '"': "\u0308",
    "'": "\u0301",
    "`": "\u0300",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    ".": "\u0307",
}
_LETTER_ACCENTS: dict[str, str] = {
    "u": "\u0306",
    "v": "\u030c",
    "H": "\u030b",
    "c": "\u0327",
    "r": "\u030a",
    "d": "\u0323",
    "k": "\u0328",
}
_SPECIAL_LATEX_LETTERS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\{\\o\s*\}|\\o(?![A-Za-z])"), "ø"),
    (re.compile(r"\{\\O\s*\}|\\O(?![A-Za-z])"), "Ø"),
    (re.compile(r"\{\\ae\s*\}|\\ae(?![A-Za-z])"), "æ"),
    (re.compile(r"\{\\AE\s*\}|\\AE(?![A-Za-z])"), "Æ"),
    (re.compile(r"\{\\oe\s*\}|\\oe(?![A-Za-z])"), "œ"),
    (re.compile(r"\{\\OE\s*\}|\\OE(?![A-Za-z])"), "Œ"),
    (re.compile(r"\{\\aa\s*\}|\\aa(?![A-Za-z])"), "å"),
    (re.compile(r"\{\\AA\s*\}|\\AA(?![A-Za-z])"), "Å"),
    (re.compile(r"\{\\l\s*\}|\\l(?![A-Za-z])"), "ł"),
    (re.compile(r"\{\\L\s*\}|\\L(?![A-Za-z])"), "Ł"),
    (re.compile(r"\{\\ss\s*\}|\\ss(?![A-Za-z])"), "ß"),
]
_BRACED_SYM_ACCENT_RE = re.compile(r"\{\\([\"'`^~=.])\s*\{?(\\i|\\j|[A-Za-z])\}?\}")
_DIRECT_SYM_ACCENT_RE = re.compile(r"\\([\"'`^~=.])\s*\{(\\i|\\j|[A-Za-z])\}")
_UNBRACED_SYM_ACCENT_RE = re.compile(r"\\([\"'`^~=.])(\\i|\\j|[A-Za-z])")
_BRACED_LTR_ACCENT_RE = re.compile(r"\{\\([uvHcrdk])(?:\s+|\s*\{)(\\i|\\j|[A-Za-z])\}?\}")
_DIRECT_LTR_ACCENT_RE = re.compile(r"\\([uvHcrdk])\s*\{(\\i|\\j|[A-Za-z])\}")
_SPACE_LTR_ACCENT_RE = re.compile(r"\\([uvHcrdk])\s+(\\i|\\j|[A-Za-z])\b")

# Match IEEEtran / quoted titles: ``...'', “...”, or unescaped "..." (>= 4 chars).
_IEEE_QUOTED_TITLE_RE = re.compile(
    r"(?:``(.{4,}?)''|“(.{4,}?)”|(?<!\\)\"([^\"\\]{4,}(?:\\.[^\"\\]*)*)\")",
    re.S,
)
# Strip stray inline math wrappers around word/identifier tokens (e.g. $\$BugAuditor$\$ or $Foo$).
_STRAY_MATH_DOLLAR_RE = re.compile(r"(?<!\\)\$\\\$\s*([^$\n]{1,120}?)\s*(?:\$\\\$|\\\$\$)")
_INLINE_MATH_TOKEN_RE = re.compile(r"(?<!\\)\$+\s*([A-Za-z][^$\n]{0,100}?)\s*(?<!\\)\$+")


def _apply_accent(accent_key: str, base: str, table: dict[str, str]) -> str:
    letter = "i" if base == r"\i" else ("j" if base == r"\j" else base)
    return unicodedata.normalize("NFC", letter + table[accent_key])


def _decode_latex_diacritics(text: str) -> str:
    """Decode braced and unbraced LaTeX diacritics (e.g. H\\\"aon -> Häon) to NFC Unicode."""
    if "\\" not in text:
        return text
    out = _BRACED_SYM_ACCENT_RE.sub(
        lambda m: _apply_accent(m.group(1), m.group(2), _SYMBOL_ACCENTS), text
    )
    out = _DIRECT_SYM_ACCENT_RE.sub(
        lambda m: _apply_accent(m.group(1), m.group(2), _SYMBOL_ACCENTS), out
    )
    out = _UNBRACED_SYM_ACCENT_RE.sub(
        lambda m: _apply_accent(m.group(1), m.group(2), _SYMBOL_ACCENTS), out
    )
    out = _BRACED_LTR_ACCENT_RE.sub(
        lambda m: _apply_accent(m.group(1), m.group(2), _LETTER_ACCENTS), out
    )
    out = _DIRECT_LTR_ACCENT_RE.sub(
        lambda m: _apply_accent(m.group(1), m.group(2), _LETTER_ACCENTS), out
    )
    out = _SPACE_LTR_ACCENT_RE.sub(
        lambda m: _apply_accent(m.group(1), m.group(2), _LETTER_ACCENTS), out
    )
    for pat, repl in _SPECIAL_LATEX_LETTERS:
        out = pat.sub(repl, out)
    return out


def _strip_tex_comments(text: str) -> str:
    """Remove unescaped % comments while preserving line structure."""
    out_lines: list[str] = []
    for line in text.splitlines():
        idx = 0
        n = len(line)
        cut = n
        while idx < n:
            if line[idx] == "\\" and idx + 1 < n:
                idx += 2
                continue
            if line[idx] == "%":
                cut = idx
                break
            idx += 1
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _skip_balanced(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    """Advance past a balanced group starting at text[pos] == open_ch."""
    n = len(text)
    if pos >= n or text[pos] != open_ch:
        return pos
    depth = 0
    brace_depth = 0
    idx = pos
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


def _read_braced(text: str, pos: int) -> tuple[str | None, int]:
    n = len(text)
    idx = pos
    while idx < n and text[idx].isspace():
        idx += 1
    if idx >= n or text[idx] != "{":
        return None, pos
    end = _skip_balanced(text, idx, "{", "}")
    return text[idx + 1 : end - 1], end


def _find_cmd_args(text: str, cmd: str, num_args: int = 1) -> list[tuple[int, int, list[str]]]:
    """Find all occurrences of \\cmd{arg1}...{argN} respecting nested braces."""
    pat = re.compile(r"\\" + re.escape(cmd) + r"(?![A-Za-z])")
    results: list[tuple[int, int, list[str]]] = []
    pos = 0
    while m := pat.search(text, pos):
        cur = m.end()
        args: list[str] = []
        ok = True
        for _ in range(num_args):
            # Allow optional [...] between command and brace
            while cur < len(text) and text[cur].isspace():
                cur += 1
            if cur < len(text) and text[cur] == "[":
                cur = _skip_balanced(text, cur, "[", "]")
            arg, nxt = _read_braced(text, cur)
            if arg is None:
                ok = False
                break
            args.append(arg)
            cur = nxt
        if ok:
            results.append((m.start(), cur, args))
            pos = cur
        else:
            pos = m.end()
    return results


def _replace_cmd(text: str, cmd: str, num_args: int, repl_fn: Any) -> str:
    """Replace all \\cmd{...} occurrences using brace-aware parsing."""
    matches = _find_cmd_args(text, cmd, num_args=num_args)
    if not matches:
        return text
    out: list[str] = []
    last = 0
    for start, end, args in matches:
        if start < last:
            continue
        out.append(text[last:start])
        out.append(repl_fn(args))
        last = end
    out.append(text[last:])
    return "".join(out)


def _trim_url(url: str) -> str:
    url = url.strip().rstrip(".,;:")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1]
    return url


def _clean_latex_text(raw: str, *, keep_outer_braces: bool = False) -> str:
    """Clean LaTeX formatting macros, ties, quotes, and diacritics into clean Unicode text."""
    text = raw
    # Strip zero-content macros
    text = _replace_cmd(text, "natexlab", 1, lambda _a: "")
    text = _replace_cmd(text, "bibinfo", 2, lambda a: a[1])
    text = _replace_cmd(text, "href", 2, lambda a: a[1] if a[1].strip() else a[0])
    text = _replace_cmd(text, "url", 1, lambda a: a[0])
    text = _replace_cmd(text, "doi", 1, lambda a: f"doi:{a[0]}")
    text = _replace_cmd(text, "path", 1, lambda a: a[0])

    # Unwrap common formatting commands (multi-pass for nested wrappers like \emph{\textbf{...}})
    for _ in range(3):
        prev = text
        for cmd in _UNWRAP_CMDS:
            text = _replace_cmd(text, cmd, 1, lambda a: a[0])
        # Old-style switch groups: {\em ...}, {\it ...}, {\bf ...}, {\sc ...}, {\tt ...}
        text = re.sub(
            r"\{\\(?:em|it|bf|sc|tt|rm|sl|itshape|bfseries|scshape|ttfamily)\b\s*([^{}]*)\}",
            r"\1",
            text,
        )
        if text == prev:
            break

    # Remove layout/spacing directives
    text = re.sub(r"\\(?:penalty\s*-?\d+|allowbreak|relax|protect|noindent|smallskip|medskip|bigskip)\b", " ", text)
    text = re.sub(r"\\hskip\s+[\d.]+[a-z]+(?:\s+(?:plus|minus)\s+[\d.]+[a-z]+)*", " ", text)
    text = re.sub(r"\\(?:bibrangedash|textendash)\b\s*", "--", text)
    text = re.sub(r"\\(?:textemdash)\b\s*", "—", text)
    text = re.sub(r"\\bibinitperiod\b", ".", text)
    text = re.sub(r"\\bibinitdelim\b", " ", text)
    text = re.sub(r"\\BibTeX\b", "BibTeX", text)
    text = re.sub(r"\\LaTeX\b", "LaTeX", text)
    text = re.sub(r"\\TeX\b", "TeX", text)

    # Expand LaTeX diacritics (\'{e}, \"{u}, H\"aon, etc.) before quote/math cleanup
    text = _decode_latex_diacritics(text)
    text = expand_latex_commands(text)

    # Strip stray math wrappers around tokens (e.g. $\$BugAuditor$\$ -> BugAuditor)
    text = _STRAY_MATH_DOLLAR_RE.sub(r"\1", text)
    text = _INLINE_MATH_TOKEN_RE.sub(r"\1", text)

    # Ties, spacing macros, escaped punctuation, LaTeX quotes
    text = text.replace("~", " ")
    text = re.sub(r"\\[,;:! ]", " ", text)
    text = text.replace("``", '"').replace("''", '"')
    text = text.replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_")
    text = text.replace(r"\#", "#").replace(r"\$", "$")
    text = text.replace(r"\{", "(").replace(r"\}", ")")

    # Strip remaining unknown single control words without args (e.g. \newblock, \xspace)
    text = re.sub(r"\\[A-Za-z]+\*?(?=\s|$|[.,;:])", "", text)

    if not keep_outer_braces:
        text = text.replace("{", "").replace("}", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_raw_identifiers(raw_body: str) -> tuple[str, str, str]:
    """Extract (doi, arxiv_id, url) directly from raw LaTeX before macro stripping."""
    dois: list[str] = []
    urls: list[str] = []
    arxiv_ids: list[str] = []

    for _, _, args in _find_cmd_args(raw_body, "doi", 1):
        d = normalize_doi(_trim_url(args[0]))
        if d and d not in dois:
            dois.append(d)

    for _, _, args in _find_cmd_args(raw_body, "href", 2):
        u = _trim_url(args[0].replace(r"\_", "_").replace(r"\%", "%"))
        if u.startswith(("http://", "https://")) and u not in urls:
            urls.append(u)

    for _, _, args in _find_cmd_args(raw_body, "url", 1):
        u = _trim_url(args[0].replace(r"\_", "_").replace(r"\%", "%"))
        if u.startswith(("http://", "https://")) and u not in urls:
            urls.append(u)

    cleaned_for_id = raw_body.replace(r"\_", "_").replace("~", " ")
    for m in _URL_RE.finditer(cleaned_for_id):
        u = _trim_url(m.group())
        if u not in urls:
            urls.append(u)

    for u in urls:
        try:
            host = (urlsplit(u).hostname or "").lower()
        except ValueError:
            host = ""
        if host in {"doi.org", "dx.doi.org"}:
            d = normalize_doi(u)
            if d and d not in dois:
                dois.append(d)

    for m in _DOI_RE.finditer(cleaned_for_id):
        d = normalize_doi(_trim_url(m.group()))
        if d and d not in dois:
            dois.append(d)

    for m in _ARXIV_RE.finditer(cleaned_for_id):
        aid = re.sub(r"\s+", "", m.group(1)).rstrip(".,;)")
        if aid and aid not in arxiv_ids:
            arxiv_ids.append(aid)

    doi = dois[0] if dois else ""
    arxiv_id = arxiv_ids[0] if arxiv_ids else ""
    # Prefer a non-DOI, non-arXiv URL if we already have DOI/arXiv, or first URL overall
    chosen_url = ""
    if urls:
        non_resolver = [
            u
            for u in urls
            if (urlsplit(u).hostname or "").lower() not in {"doi.org", "dx.doi.org"}
        ]
        chosen_url = non_resolver[0] if non_resolver else urls[0]
    return doi, arxiv_id, chosen_url


def _format_bbl_authors(raw_author_block: str) -> str:
    """Convert a .bbl author segment into clean BibTeX 'and'-separated authors."""
    # Preserve single brace-wrapped collective org like {Adventists AI} or {Ant Group}
    stripped = raw_author_block.strip().rstrip(".,;:")
    # Remove trailing year like (2024) or (2024a) or , 2024
    stripped = re.sub(r"\s*\((?:19|20)\d{2}[a-z]?(?:\\natexlab\{[^}]*\})?\)\.?$", "", stripped).strip()
    stripped = re.sub(r",?\s*(?:19|20)\d{2}[a-z]?\.?$", "", stripped).strip()
    stripped = stripped.rstrip(".,;:")

    # Check if entire author block is a single brace-protected collective ({Ant Group})
    if stripped.startswith("{") and _skip_balanced(stripped, 0, "{", "}") == len(stripped):
        inner = _clean_latex_text(stripped[1:-1])
        return f"{{{inner}}}" if inner else ""

    text = _clean_latex_text(stripped)
    text = text.strip().rstrip(".,;:")
    if not text:
        return ""

    # Detect et al. / others
    truncated = bool(re.search(r"(?:\bet\s+al|\bothers)\.?$", text, re.I))
    if truncated:
        text = re.sub(r"[,;\s]*(?:and\s+)?(?:\bet\s+al|\bothers)\.?$", "", text, flags=re.I).strip()

    # Check APA "Surname, F. M., Surname2, G., and Surname3, H." format
    apa_matches = list(_APA_AUTHOR_RE.finditer(text))
    if apa_matches:
        cursor = 0
        valid_apa = True
        for m in apa_matches:
            if re.sub(r"[,;&\s]|\band\b", "", text[cursor : m.start()]):
                valid_apa = False
                break
            cursor = m.end()
        if valid_apa and not re.sub(r"[,;&\s]|\band\b", "", text[cursor:]):
            names = [
                re.sub(r"^and\s+", "", m.group(1).strip()) + ", " + m.group(2).strip()
                for m in apa_matches
            ]
            if truncated:
                names.append("others")
            return " and ".join(names)

    # Check standard "First Last, Second Last, and Third Last" or "A. Smith and B. Jones"
    # Note: distinguish "Last, First" (single person with 1 comma) from "A, B, and C"
    if " and " not in text and " & " not in text and text.count(",") == 1:
        left, right = [p.strip() for p in text.split(",", 1)]
        # If right side has initials or single given name, treat as single "Family, Given"
        if right and (len(right.split()) <= 2 or re.search(r"\b[A-Z]\.", right)):
            res = f"{left}, {right}"
            return f"{res} and others" if truncated else res

    parts = [
        p.strip()
        for p in re.split(r",\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*", text)
        if p.strip()
    ]
    if not parts:
        return ""
    if len(parts) == 1 and re.search(
        r"\b(?:Team|Group|Lab|AI|Consortium|Institute|Research|Project|Protocol|Community|Corporation|Inc)\b",
        parts[0],
        re.I,
    ):
        org = f"{{{parts[0]}}}"
        return f"{org} and others" if truncated else org
    if truncated:
        parts.append("others")
    return " and ".join(parts)


_TRAILING_YEAR_RE = re.compile(r",\s*((?:19|20)\d{2})[a-z]?\.?$")
_BARE_YEAR_PREFIX_RE = re.compile(r"^(?:19|20)\d{2}[a-z]?\.(?:\s+|$)")
_ACADEMIC_VENUE_HINT_RE = re.compile(
    r"\b(?:proceedings|proc\.|journal|transactions|trans\.|conference|conf\.|"
    r"advances|letters|review|workshop|symposium|annals|nature|science|cell|lancet|"
    r"neurips|nips|iclr|icml|cvpr|iccv|eccv|acl|emnlp|naacl|eacl|tacl|aaai|ijcai|"
    r"sigir|kdd|www|chi|osdi|sosp|nsdi|vldb|sigmod|icse|fse|icassp|interspeech|"
    r"miccai|bioinformatics|ieee|acm|springer|elsevier|wiley|press|bulletin|"
    r"quarterly|magazine|communications|monograph|studies)\b",
    re.I,
)


def _strip_trailing_year(title: str) -> tuple[str, str]:
    """Strip trailing ', YYYY.' / ', YYYYa' from a parsed .bbl title; return (clean_title, year)."""
    cleaned = title.strip().rstrip(".")
    m = _TRAILING_YEAR_RE.search(cleaned)
    if not m:
        return cleaned, ""
    return cleaned[: m.start()].strip().rstrip("., "), m.group(1)


def _extract_venue_and_type(
    raw_venue_blocks: list[str],
    *,
    arxiv_id: str,
    url: str,
) -> tuple[str, str, str]:
    """Infer (ENTRYTYPE, venue_field_name, venue_value) from venue blocks."""
    raw_joined = " ".join(raw_venue_blocks)
    # Prefer italicized segment (\emph{...}, \textit{...}, {\em ...}) for crisp venue name
    emph_candidates: list[str] = []
    for cmd in ("emph", "textit"):
        for _, _, args in _find_cmd_args(raw_joined, cmd, 1):
            cleaned = _clean_latex_text(args[0]).strip(" .,;:")
            if cleaned:
                emph_candidates.append(cleaned)
    for m in re.finditer(r"\{\\(?:em|it)\b\s*([^{}]+)\}", raw_joined):
        cleaned = _clean_latex_text(m.group(1)).strip(" .,;:")
        if cleaned:
            emph_candidates.append(cleaned)

    cleaned_joined = _clean_latex_text(raw_joined)
    # Strip URLs / DOIs / arXiv tokens from venue string
    venue_plain = _URL_RE.sub("", cleaned_joined)
    venue_plain = re.sub(r"\bdoi\s*:\s*\S+", "", venue_plain, flags=re.I)
    venue_plain = re.sub(r"\bURL\b\s*:?", "", venue_plain)
    venue_plain = re.sub(r"\s+", " ", venue_plain).strip(" .,;:")

    # Pick primary venue candidate
    venue = ""
    from_emph = False
    for cand in emph_candidates:
        if not re.match(r"^arXiv\b|^CoRR\b|^https?://", cand, re.I):
            venue = cand
            from_emph = True
            break
    if not venue and venue_plain:
        # Take segment before volume/pages/year
        seg = re.split(
            r",\s*(?:vol(?:ume)?\.?\s*\d|pp\.?\s*\d|pages?\s*\d|\d+\(\d+\)|(?:19|20)\d{2}\b)",
            venue_plain,
            maxsplit=1,
            flags=re.I,
        )[0]
        seg = re.sub(r"^In\s+", "", seg, flags=re.I).strip(" .,;:")
        if seg and not re.match(r"^(?:arXiv|preprint|CoRR|accessed|retrieved|\d{4}$)", seg, re.I):
            venue = seg

    # Do NOT assign bare-year / platform blurbs (e.g., "2026. Alibaba Cloud Model Studio")
    # into academic `journal` when a URL is present or text starts with YYYY. without academic venue hints!
    if venue:
        has_academic_hint = bool(
            re.match(r"^\s*In\b", venue_plain)
            or _ACADEMIC_VENUE_HINT_RE.search(venue)
            or _ACADEMIC_VENUE_HINT_RE.search(venue_plain)
        )
        starts_with_year = bool(_BARE_YEAR_PREFIX_RE.match(venue))
        if (starts_with_year or (url and not from_emph)) and not has_academic_hint:
            return "misc", "howpublished", venue

    # Determine ENTRYTYPE
    is_conf = bool(
        re.match(r"^\s*In\b", venue_plain)
        or (venue and _CONFERENCE_RE.search(venue))
        or _CONFERENCE_RE.search(venue_plain)
    )
    if venue and is_conf:
        return "inproceedings", "booktitle", venue
    if venue:
        return "article", "journal", venue
    if arxiv_id:
        return "misc", "", ""
    if url:
        return "misc", "", ""
    return "article", "", ""


def _parse_biblatex_bbl(text: str, *, source_file: str = "") -> list[dict[str, Any]]:
    """Parse biber/biblatex \\entry{key}{type}{...}\\endentry records."""
    entries: list[dict[str, Any]] = []
    pos = 0
    while m := _BIBLATEX_ENTRY_RE.search(text, pos):
        key = m.group(1).strip()
        etype = m.group(2).strip().lower() or "article"
        end_m = _BIBLATEX_ENDENTRY_RE.search(text, m.end())
        body_end = end_m.start() if end_m else len(text)
        body = text[m.end() : body_end]
        pos = end_m.end() if end_m else len(text)

        entry: dict[str, Any] = {
            "ID": key,
            "ENTRYTYPE": etype,
            "_raw_reference": text[m.start() : (end_m.end() if end_m else len(text))].strip(),
            "_source_file": source_file,
            "_source_format": "bbl",
            "_extraction_review": False,
        }

        # Extract \field{name}{value}
        field_map = {
            "title": "title",
            "booktitle": "booktitle",
            "journaltitle": "journal",
            "journal": "journal",
            "year": "year",
            "volume": "volume",
            "number": "number",
            "pages": "pages",
            "doi": "doi",
            "url": "url",
            "eprint": "eprint",
            "eprinttype": "archiveprefix",
            "version": "version",
        }
        for _, _, args in _find_cmd_args(body, "field", 2):
            fname = args[0].strip().lower()
            if fname in field_map:
                val = _clean_latex_text(args[1])
                if val:
                    entry[field_map[fname]] = val

        # Extract \verb{doi|url|eprint}\n\verb <val>\n\endverb
        for vm in re.finditer(
            r"\\verb\{([^}]+)\}\s*\\verb\s+([^\n]+?)\s*\\endverb",
            body,
        ):
            vname = vm.group(1).strip().lower()
            vval = vm.group(2).strip()
            if vname in field_map and vval:
                entry[field_map[vname]] = normalize_doi(vval) if vname == "doi" else vval

        # Extract \list{publisher}{N}{{Value}}
        for _, _, args in _find_cmd_args(body, "list", 3):
            if args[0].strip().lower() == "publisher":
                pub = _clean_latex_text(args[2]).strip(" {}")
                if pub:
                    entry["publisher"] = pub

        # Extract \name{author}{N}{...}{ ... }
        for _, _, args in _find_cmd_args(body, "name", 4):
            if args[0].strip().lower() != "author":
                continue
            name_block = args[3]
            people: list[str] = []
            for fam_m in re.finditer(r"family=\{", name_block):
                fam_start = fam_m.end() - 1
                fam_end = _skip_balanced(name_block, fam_start, "{", "}")
                family = _clean_latex_text(name_block[fam_start + 1 : fam_end - 1])
                # Look for given={...} within same person block (up to next family= or }}%)
                next_fam = name_block.find("family={", fam_end)
                chunk = name_block[fam_end : next_fam if next_fam >= 0 else len(name_block)]
                given = ""
                gm = re.search(r"given=\{", chunk)
                if gm:
                    g_start = gm.end() - 1
                    g_end = _skip_balanced(chunk, g_start, "{", "}")
                    given = _clean_latex_text(chunk[g_start + 1 : g_end - 1])
                if family and given:
                    people.append(f"{given} {family}")
                elif family:
                    people.append(f"{{{family}}}")
            if people:
                entry["author"] = " and ".join(people)

        if "doi" in entry:
            entry["doi"] = normalize_doi(entry["doi"])
        if entry.get("eprint") and not entry.get("archiveprefix"):
            entry["archiveprefix"] = "arXiv"
        entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
        entries.append(entry)
    return entries


def _parse_acm_structured_bibitem(
    key: str,
    raw_body: str,
    opt_year: str,
    *,
    source_file: str = "",
) -> dict[str, Any] | None:
    """Parse ACM-Reference-Format \\bibitem containing \\showarticletitle / \\bibinfo tags."""
    title_matches = _find_cmd_args(raw_body, "showarticletitle", 1)
    bibinfo_matches = _find_cmd_args(raw_body, "bibinfo", 2)
    if not title_matches and len(bibinfo_matches) < 2:
        return None

    doi, arxiv_id, url = _extract_raw_identifiers(raw_body)
    persons: list[str] = []
    title = _clean_latex_text(title_matches[0][2][0]).strip(" .") if title_matches else ""
    year = ""
    booktitle = ""
    journal = ""
    volume = ""
    number = ""
    pages = ""

    for _, _, args in bibinfo_matches:
        tag = args[0].strip().lower()
        val = _clean_latex_text(args[1]).strip(" .,;")
        if not val:
            continue
        if tag == "person":
            persons.append(val)
        elif tag == "author":
            nested_persons = _find_cmd_args(args[1], "bibinfo", 2)
            inner = [
                _clean_latex_text(na[1]).strip(" .,;")
                for _, _, na in nested_persons
                if na[0].strip().lower() == "person" and _clean_latex_text(na[1]).strip(" .,;")
            ]
            if inner:
                persons.extend(inner)
            else:
                persons.append(val)
        elif tag == "year" and not year:
            ym = _YEAR_RE.search(val)
            if ym:
                year = ym.group(1)
        elif tag == "booktitle" and not booktitle:
            booktitle = val
        elif tag in {"journal", "journaltitle"} and not journal:
            journal = val
        elif tag == "volume" and not volume:
            volume = val
        elif tag == "number" and not number:
            number = val
        elif tag == "pages" and not pages:
            pages = val
        elif tag == "title" and not title:
            title = val

    if not title:
        return None

    etype = "inproceedings" if booktitle else ("article" if journal else "misc")
    entry: dict[str, Any] = {
        "ID": key,
        "ENTRYTYPE": etype,
        "title": title,
        "_raw_reference": raw_body.strip(),
        "_source_file": source_file,
        "_source_format": "bbl",
        "_extraction_review": False,
    }
    if persons:
        entry["author"] = " and ".join(persons)
    if year or opt_year:
        entry["year"] = year or opt_year
    if booktitle:
        entry["booktitle"] = booktitle
    elif journal:
        entry["journal"] = journal
    if volume:
        entry["volume"] = volume
    if number:
        entry["number"] = number
    if pages:
        entry["pages"] = pages
    if doi:
        entry["doi"] = doi
    if arxiv_id:
        entry["eprint"] = arxiv_id
        entry["archiveprefix"] = "arXiv"
    if url:
        entry["url"] = url
    entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
    return entry


def _parse_single_bibitem(
    key: str,
    opt_arg: str,
    raw_body: str,
    *,
    source_file: str = "",
) -> dict[str, Any]:
    """Parse one \\bibitem[opt]{key} body into a clean BibTeX-compatible dict."""
    opt_year_m = _YEAR_RE.search(_clean_latex_text(opt_arg)) if opt_arg else None
    opt_year = opt_year_m.group(1) if opt_year_m else ""

    # 1. Structured ACM tags (\showarticletitle / \bibinfo)
    acm_entry = _parse_acm_structured_bibitem(key, raw_body, opt_year, source_file=source_file)
    if acm_entry is not None:
        return acm_entry

    doi, arxiv_id, url = _extract_raw_identifiers(raw_body)
    blocks = [b.strip() for b in _NEWBLOCK_RE.split(raw_body) if b.strip()]

    author = ""
    title = ""
    venue_blocks: list[str] = []
    year = ""

    if len(blocks) >= 2:
        first_raw = _decode_latex_diacritics(blocks[0])
        # Check for IEEEtran style: Authors, ``Title,'' or Authors, "Title," in block 0
        ieee_q = _IEEE_QUOTED_TITLE_RE.search(first_raw)
        if ieee_q and not blocks[1].startswith(("``", "“", '"')):
            matched_q = ieee_q.group(1) or ieee_q.group(2) or ieee_q.group(3) or ""
            author = _format_bbl_authors(first_raw[: ieee_q.start()])
            title = _clean_latex_text(matched_q).strip(" .,")
            post_q = first_raw[ieee_q.end() :].strip(" .,")
            venue_blocks = ([post_q] if post_q else []) + blocks[1:]
        else:
            # Standard natbib / plain / unsrt / abbrv / IEEEtran with \newblock before title
            ym_first = _YEAR_RE.search(_clean_latex_text(first_raw))
            if ym_first:
                year = ym_first.group(1)
            author = _format_bbl_authors(first_raw)

            raw_title_blk = _decode_latex_diacritics(blocks[1])
            # Strip outer IEEEtran quotes ``...'' or "..."
            q_match = re.match(
                r'^\s*(?:``|“|(?<!\\)")(.+?)(?:\'\'|”|(?<!\\)")[.,;\s]*$', raw_title_blk, re.S
            )
            if q_match:
                title = _clean_latex_text(q_match.group(1)).strip(" .,")
                venue_blocks = blocks[2:]
            else:
                # Some plain/natbib styles put title + venue without a second \newblock
                cleaned_b1 = _clean_latex_text(raw_title_blk).strip()
                # Check if blocks[2..] exist; if yes, blocks[1] is cleanly the title!
                if len(blocks) >= 3:
                    title = cleaned_b1.rstrip(".")
                    venue_blocks = blocks[2:]
                else:
                    # Only 2 blocks total: check if block 1 contains both title and venue/arXiv
                    from citeguard.project.intake import _TITLE_VENUE_SPLIT_RE

                    parts = _TITLE_VENUE_SPLIT_RE.split(cleaned_b1, maxsplit=1)
                    title = parts[0].strip().rstrip(".")
                    if len(parts) > 1 and parts[1].strip():
                        venue_blocks = [parts[1].strip()]
                    else:
                        # Fallback: strip trailing ", 2024." from title if no separate venue block
                        tr_yr = re.search(r",\s*((?:19|20)\d{2}[a-z]?)\.?$", title)
                        if tr_yr:
                            if not year:
                                year = tr_yr.group(1)[:4]
                            title = title[: tr_yr.start()].strip().rstrip("., ")
                        venue_blocks = [raw_title_blk]

        # Always strip trailing ', YYYY.' from parsed .bbl titles (e.g. flexislm2026)
        title, trailing_yr = _strip_trailing_year(title)
        if trailing_yr and not year:
            year = trailing_yr

        # Extract year from venue blocks if not found in block 0 or title
        if not year and venue_blocks:
            venue_clean = _clean_latex_text(" ".join(venue_blocks))
            venue_no_ids = _URL_RE.sub("", _ARXIV_RE.sub("", _DOI_RE.sub("", venue_clean)))
            all_years = _YEAR_RE.findall(venue_no_ids)
            if all_years:
                year = all_years[-1]
        if not year and opt_year:
            year = opt_year

        etype, venue_fld, venue_val = _extract_venue_and_type(
            venue_blocks, arxiv_id=arxiv_id, url=url
        )
    else:
        # No \newblock: check IEEEtran quoted title first (after decoding LaTeX diacritics)
        raw_decoded = _decode_latex_diacritics(raw_body)
        ieee_q = _IEEE_QUOTED_TITLE_RE.search(raw_decoded)
        if ieee_q:
            matched_q = ieee_q.group(1) or ieee_q.group(2) or ieee_q.group(3) or ""
            author = _format_bbl_authors(raw_decoded[: ieee_q.start()])
            title = _clean_latex_text(matched_q).strip(" .,")
            post_q = raw_decoded[ieee_q.end() :].strip(" .,")
            venue_blocks = [post_q] if post_q else []
            title, trailing_yr = _strip_trailing_year(title)
            if trailing_yr:
                year = trailing_yr
            if not year and venue_blocks:
                venue_clean = _clean_latex_text(" ".join(venue_blocks))
                venue_no_ids = _URL_RE.sub("", _ARXIV_RE.sub("", _DOI_RE.sub("", venue_clean)))
                all_years = _YEAR_RE.findall(venue_no_ids)
                if all_years:
                    year = all_years[-1]
            if not year and opt_year:
                year = opt_year
            etype, venue_fld, venue_val = _extract_venue_and_type(
                venue_blocks, arxiv_id=arxiv_id, url=url
            )
        else:
            # Plain unquoted single block: clean LaTeX and delegate to literal_fields
            from citeguard.project.intake import literal_fields

            cleaned_flat = _clean_latex_text(raw_decoded)
            parsed = literal_fields(cleaned_flat, 1)
            title = str(parsed.get("title") or "")
            title, trailing_yr = _strip_trailing_year(title)
            author = str(parsed.get("author") or "")
            year = str(parsed.get("year") or trailing_yr or opt_year or "")
            doi = doi or str(parsed.get("doi") or "")
            arxiv_id = arxiv_id or str(parsed.get("eprint") or "")
            url = url or str(parsed.get("url") or "")
            # Pass only the post-title tail to venue extraction so author+title never leak into journal
            tail_blocks: list[str] = []
            if title:
                t_idx = cleaned_flat.find(title)
                if t_idx >= 0:
                    tail = cleaned_flat[t_idx + len(title) :].strip(" .,;:")
                    if tail:
                        tail_blocks = [tail]
            etype, venue_fld, venue_val = _extract_venue_and_type(
                tail_blocks, arxiv_id=arxiv_id, url=url
            )

    entry: dict[str, Any] = {
        "ID": key,
        "ENTRYTYPE": etype,
        "title": title,
        "_raw_reference": raw_body.strip(),
        "_source_file": source_file,
        "_source_format": "bbl",
        "_extraction_review": False,
    }
    if author:
        entry["author"] = author
    if year:
        entry["year"] = year
    if venue_fld and venue_val:
        entry[venue_fld] = venue_val
    if doi:
        entry["doi"] = doi
    if arxiv_id:
        entry["eprint"] = arxiv_id
        entry["archiveprefix"] = "arXiv"
    if url:
        entry["url"] = url
    entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
    return entry


def _parse_bibitem_bbl(text: str, *, source_file: str = "") -> list[dict[str, Any]]:
    """Parse \\bibitem[...]{key} entries (natbib, plain, unsrt, abbrv, IEEEtran, ACM)."""
    # Restrict to \begin{thebibliography}...\end{thebibliography} if present
    start_m = re.search(r"\\begin\s*\{thebibliography\}(?:\s*\{[^}]*\})?", text)
    search_start = start_m.end() if start_m else 0
    end_m = re.search(r"\\end\s*\{thebibliography\}", text[search_start:])
    region = text[search_start : search_start + end_m.start()] if end_m else text[search_start:]

    items: list[tuple[int, int, str, str]] = []
    pos = 0
    n = len(region)
    while m := _BIBITEM_CMD_RE.search(region, pos):
        cur = m.end()
        while cur < n and region[cur].isspace():
            cur += 1
        opt_arg = ""
        if cur < n and region[cur] == "[":
            opt_end = _skip_balanced(region, cur, "[", "]")
            opt_arg = region[cur + 1 : opt_end - 1]
            cur = opt_end
        key, key_end = _read_braced(region, cur)
        if key is None:
            pos = m.end()
            continue
        items.append((m.start(), key_end, opt_arg, key.strip()))
        pos = key_end

    entries: list[dict[str, Any]] = []
    for idx, (_cmd_start, body_start, opt_arg, key) in enumerate(items):
        body_end = items[idx + 1][0] if idx + 1 < len(items) else len(region)
        raw_body = region[body_start:body_end].strip()
        if not key:
            key = f"bbl-{idx + 1:03d}"
        entries.append(
            _parse_single_bibitem(key, opt_arg, raw_body, source_file=source_file)
        )
    return entries


def parse_bbl(text: str, *, source_file: str = "") -> list[dict[str, Any]]:
    """Parse LaTeX .bbl content into normalized BibTeX-compatible entry dicts."""
    cleaned = _strip_tex_comments(text.lstrip("\ufeff"))
    if _BIBLATEX_ENTRY_RE.search(cleaned):
        return _parse_biblatex_bbl(cleaned, source_file=source_file)
    if _BIBITEM_CMD_RE.search(cleaned):
        return _parse_bibitem_bbl(cleaned, source_file=source_file)
    return []


def inspect_bbl(
    path_or_text: Path | str,
    *,
    is_text: bool = False,
    source_file: str = "",
) -> BibInput:
    """Read and parse a .bbl file (or raw .bbl text) into a BibInput object."""
    if is_text:
        raw_text = str(path_or_text)
        src = source_file or "input.bbl"
    else:
        p = Path(path_or_text)
        raw_text = p.read_text(encoding="utf-8", errors="replace")
        src = source_file or str(p)

    entries = parse_bbl(raw_text, source_file=src)
    diagnostics: list[dict[str, Any]] = []
    if not entries:
        diagnostics.append(
            {
                "code": "NO_ENTRIES",
                "file": src,
                "severity": "error",
                "message": "No bibliography entries found in .bbl source",
            }
        )
    return BibInput(entries=entries, diagnostics=diagnostics, raw_text=raw_text)


__all__ = ["inspect_bbl", "parse_bbl"]
