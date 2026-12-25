"""Author name parsing, normalization, and bilingual comparison helpers."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from bibtexparser.customization import convert_to_unicode, splitname
from bibtexparser.latexenc import latex_to_unicode

from citesieve.i18n import normalize_lang, t

# Multi-letter formatting commands wrap visible words; bibtexparser would turn
# "\\emph{Deep}" into "\\emphDeep", which normalization would then drop.
# Single-character accent commands ("\\'{e}") are left to latexenc.
_FORMATTING_COMMAND = re.compile(r"\\(?:[a-zA-Z]{2,})\*?\s*\{([^{}]*)\}")
_TEX_LOGOS = re.compile(r"\\(LaTeX|TeX|BibTeX)\b(?:\{\})?")

_NAME_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv"})

_SURNAME_PARTICLES = frozenset(
    {
        "al",
        "ben",
        "bin",
        "da",
        "das",
        "de",
        "del",
        "della",
        "den",
        "der",
        "des",
        "di",
        "do",
        "dos",
        "du",
        "el",
        "ibn",
        "la",
        "las",
        "le",
        "los",
        "st",
        "te",
        "ten",
        "ter",
        "van",
        "von",
    }
)

_COLLECTIVE_KEYWORDS = re.compile(
    r"\b(?:team|consortium|collaboration|collaborative\s+group|working\s+group|"
    r"study\s+group|task\s+force|committee|organization|organisation|project|contributors)\b",
    re.I,
)

_CJK_CHAR_RE = re.compile(
    r"[\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]"
)
_PURE_CJK_NAME_RE = re.compile(
    r"^[\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff·•\s]+$"
)
_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_KANJI_KANA_SPLIT_RE = re.compile(
    r"^([\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]{1,3})([\u3040-\u309f\u30a0-\u30ff]{1,4})$"
)
_KOREAN_COMPOUND_SURNAMES: frozenset[str] = frozenset(
    {"남궁", "황보", "제갈", "사공", "선우", "독고", "동방"}
)
_INITIAL_SURNAME_RE = re.compile(
    r"^(?:[A-Z]\.(?:\s*-\s*[A-Z]\.)*\s*)+"
    r"(?:(?:al|ben|bin|da|das|de|del|della|den|der|des|di|do|dos|du|el|ibn|la|las|le|los|st\.?|te|ten|ter|van|von)\s+)*"
    r"[A-ZÀ-ÖØ-Þ][^\W\d_]+(?:[-'’\s][^\W\d_]{2,})*$",
    re.UNICODE,
)
_CJK_COLLECTIVE_RE = re.compile(
    r"(?:实验室|研究所|大学|学院|团队|课题组|委员会|中心|公司|集团|协会|联盟|合作组|工作组)"
)
_CJK_COMPOUND_SURNAMES: frozenset[str] = frozenset(
    {
        "欧阳",
        "歐陽",
        "司马",
        "司馬",
        "上官",
        "诸葛",
        "諸葛",
        "东方",
        "東方",
        "南宫",
        "南宮",
        "慕容",
        "夏侯",
        "皇甫",
        "尉迟",
        "尉遲",
        "令狐",
        "公孙",
        "公孫",
        "长孙",
        "長孫",
        "宇文",
        "独孤",
        "獨孤",
        "司徒",
        "司空",
        "端木",
        "百里",
        "呼延",
    }
)
_AUTHOR_SPLIT_RE = re.compile(r"\s+and\s+|[、；;，]", re.I)

_UMLAUT_MAP = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"}
)

_LOCAL_MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "INPUT_AUTHORS_EMPTY": "作者声明没有任何可核验的作者姓名。",
        "AUTHOR_MISMATCH_DETAIL": "未匹配作者：{names}",
        "AUTHOR_GROUP_UNVERIFIED": (
            "提交采用团队/合作组织署名，来源列出的作者未明确标注对应团队；"
            "需对照原文确认组织与个人名单关系：{names}"
        ),
        "AUTHORS_INCOMPLETE": "作者数量或列表不完整：来源中还有 {names}",
        "AUTHOR_ORDER": "作者顺序与来源不同，请核查版本或团队署名。",
        "AUTHOR_ORDER_VARIANT": "作者姓名顺序疑似颠倒（如东亚名序差异），请人工确认：{pairs}",
        "AUTHOR_GIVEN_NAME_MISSING": "作者名字信息不足，不能仅凭同姓确认身份：{names}",
        "AUTHOR_SPELLING_VARIANT": "作者重音拼写与转写形式不同，请对照作者署名复核：{pairs}",
        "AUTHOR_SPACING_VARIANT": "作者复姓空格与来源不同，请对照原始署名复核：{pairs}",
        "AUTHOR_GIVEN_NAME_VARIANT": (
            "作者名字可能为缩写或不同署名，尚不能确认是同一人，请对照作者原始署名：{pairs}"
        ),
    },
    "en": {
        "INPUT_AUTHORS_EMPTY": "Author declaration contains no verifiable author names.",
        "AUTHOR_MISMATCH_DETAIL": "unmatched authors: {names}",
        "AUTHOR_GROUP_UNVERIFIED": (
            "Submitted entry uses a collective/group credit not explicitly listed by the source; "
            "verify group-to-individual attribution: {names}"
        ),
        "AUTHORS_INCOMPLETE": "Author list appears incomplete; source also lists: {names}",
        "AUTHOR_ORDER": "Author order differs from the source; verify edition or authorship order.",
        "AUTHOR_ORDER_VARIANT": (
            "Possible given/family name order swap (e.g. East Asian name order); "
            "please verify: {pairs}"
        ),
        "AUTHOR_GIVEN_NAME_MISSING": (
            "Insufficient given-name information to confirm identity by surname alone: {names}"
        ),
        "AUTHOR_SPELLING_VARIANT": (
            "Author diacritic/transliteration spelling differs; please review: {pairs}"
        ),
        "AUTHOR_SPACING_VARIANT": (
            "Compound surname spacing differs from source; please review: {pairs}"
        ),
        "AUTHOR_GIVEN_NAME_VARIANT": (
            "Author given name may be shortened or a different attribution; please verify: {pairs}"
        ),
    },
}


def _msg(key: str, lang: str, **kwargs: Any) -> str:
    resolved = normalize_lang(lang)
    template = _LOCAL_MESSAGES.get(resolved, _LOCAL_MESSAGES["zh"]).get(key, key)
    return template.format(**kwargs) if kwargs else template


@dataclass(frozen=True)
class ParsedAuthor:
    """Structured representation of a single author name."""

    raw: str
    family: str
    given: list[str]
    suffix: str = ""
    is_collective: bool = False


def expand_latex_commands(value: str) -> str:
    """Replace '\\cmd{X}' with 'X' (including nested groups), keeping TeX logos."""
    if not isinstance(value, str):
        return ""
    value = _TEX_LOGOS.sub(r"\1", value)
    while True:
        expanded = _FORMATTING_COMMAND.sub(r"\1", value)
        if expanded == value:
            return value
        value = expanded


def normalize_name(value: str) -> str:
    """Fold case, ß->ss, strip diacritics and punctuation, collapse whitespace."""
    if not isinstance(value, str):
        return ""
    folded = unicodedata.normalize("NFKD", value.casefold().replace("ß", "ss"))
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s]", " ", stripped).split())


def _split_top_level(value: str, pattern: re.Pattern[str]) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    scanned = 0
    for match in pattern.finditer(value):
        for ch in value[scanned : match.start()]:
            depth += (ch == "{") - (ch == "}")
        if depth == 0:
            segment = value[start : match.start()].strip()
            if segment:
                parts.append(segment)
            start = match.end()
        scanned = match.end()
    tail = value[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _is_pure_cjk_personal(text: str) -> bool:
    compact = re.sub(r"\s+", "", text)
    return bool(compact) and len(compact) >= 2 and bool(_PURE_CJK_NAME_RE.fullmatch(compact))


def _is_initial_surname_item(text: str) -> bool:
    stripped = text.strip()
    if not stripped or normalize_name(stripped) in _NAME_SUFFIXES:
        return False
    return bool(_INITIAL_SURNAME_RE.fullmatch(stripped))


def split_authors(value: str) -> list[str]:
    """Split author list on top-level 'and', ';', and CJK delimiters ('、'/'，'/'；').

    Preserves brace-protected institution groups and Western 'Last, First' comma syntax,
    while splitting unambiguous comma-separated pure CJK or 'Initial. Surname' lists.
    """
    if not isinstance(value, str) or not value.strip():
        return []
    raw_parts = _split_top_level(value, _AUTHOR_SPLIT_RE)
    # Also support ASCII comma-separated pure CJK author lists (e.g. "周志华, 张三, 李四")
    # and unambiguous "Initial. Surname" lists (e.g. "V. Avanesov, N. Buzun")
    # without ever splitting Western "Last, First" or single-char "周, 志华".
    expanded: list[str] = []
    for part in raw_parts:
        if "," in part and not _is_outer_braced(part):
            comma_pieces = _split_top_level(part, re.compile(r","))
            if len(comma_pieces) >= 2 and all(
                _is_pure_cjk_personal(p) or p.strip() == "等" for p in comma_pieces
            ):
                expanded.extend(comma_pieces)
                continue
            if len(comma_pieces) >= 2:
                trailing_etc = normalize_name(comma_pieces[-1]) in {"others", "et al"}
                author_pieces = comma_pieces[:-1] if trailing_etc else comma_pieces
                if author_pieces and all(_is_initial_surname_item(p) for p in author_pieces):
                    expanded.extend(comma_pieces)
                    continue
        expanded.append(part)
    return expanded


def _is_outer_braced(text: str) -> bool:
    """Return True only when one pair of outer braces encloses the entire string."""
    if not (text.startswith("{") and text.endswith("}")):
        return False
    depth = 0
    for idx, ch in enumerate(text):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and idx < len(text) - 1:
                return False
    return depth == 0


def unicode_entry(record: dict[str, Any]) -> dict[str, Any]:
    """Normalize LaTeX accents while keeping brace-protected institution authors."""
    raw_authors = record.get("author", "")
    cleaned = {
        key: (
            expand_latex_commands(val)
            if isinstance(val, str) and key not in {"ID", "url", "doi"}
            else val
        )
        for key, val in record.items()
    }
    converted = convert_to_unicode(cleaned)
    if isinstance(raw_authors, str) and raw_authors.strip():
        normalized_authors: list[str] = []
        for name in split_authors(raw_authors):
            if _is_outer_braced(name):
                inner = expand_latex_commands(name[1:-1])
                normalized_authors.append("{" + latex_to_unicode(inner) + "}")
            else:
                normalized_authors.append(latex_to_unicode(expand_latex_commands(name)))
        converted["author"] = " and ".join(normalized_authors)
    return converted


def _lowercase_surname_particles(text: str) -> str:
    """Lowercase known surname particles before the final surname token for splitname."""
    words = text.split()
    position = len(words) - 2
    while position > 0 and words[position].casefold() in _SURNAME_PARTICLES:
        words[position] = words[position].lower()
        position -= 1
    return " ".join(words)


def _extract_suffix(value: str) -> tuple[str, str]:
    """Extract generational suffix (Jr./Sr./II/III/IV) across common name formats."""
    comma_parts = [p.strip() for p in value.split(",")]
    if len(comma_parts) == 1:
        words = value.split()
        if len(words) >= 2 and normalize_name(words[-1]) in _NAME_SUFFIXES:
            return " ".join(words[:-1]), normalize_name(words[-1])
        return value, ""
    if len(comma_parts) == 2:
        # Handle "John Smith, Jr."
        if normalize_name(comma_parts[1]) in _NAME_SUFFIXES:
            return comma_parts[0], normalize_name(comma_parts[1])
        # Handle "Smith Jr., John"
        left_words = comma_parts[0].split()
        if len(left_words) >= 2 and normalize_name(left_words[-1]) in _NAME_SUFFIXES:
            suffix = normalize_name(left_words[-1])
            return f"{' '.join(left_words[:-1])}, {comma_parts[1]}", suffix
    return value, ""


def _parse_cjk_author(value: str, stripped: str) -> ParsedAuthor:
    """Parse a pure CJK (Han/Kanji, Kana, Hangul) personal or institutional author name."""
    compact = re.sub(r"\s+", "", stripped)
    if _CJK_COLLECTIVE_RE.search(compact):
        return ParsedAuthor(raw=value, family=compact, given=[], suffix="", is_collective=True)
    if "·" in compact or "•" in compact:
        tokens = [t for t in re.split(r"[·•]", compact) if t]
        if len(tokens) >= 2:
            return ParsedAuthor(
                raw=value,
                family=tokens[-1],
                given=tokens[:-1],
                suffix="",
                is_collective=False,
            )
    ws_parts = stripped.split()
    if len(ws_parts) >= 2:
        return ParsedAuthor(
            raw=value,
            family=ws_parts[0],
            given=ws_parts[1:],
            suffix="",
            is_collective=False,
        )
    if _HANGUL_RE.search(compact):
        if len(compact) >= 3 and compact[:2] in _KOREAN_COMPOUND_SURNAMES:
            return ParsedAuthor(
                raw=value,
                family=compact[:2],
                given=[compact[2:]],
                suffix="",
                is_collective=False,
            )
        if 2 <= len(compact) <= 4:
            return ParsedAuthor(
                raw=value,
                family=compact[0],
                given=[compact[1:]],
                suffix="",
                is_collective=False,
            )
        return ParsedAuthor(raw=value, family=compact, given=[], suffix="", is_collective=len(compact) > 4)
    if _KANA_RE.search(compact):
        kanji_kana = _KANJI_KANA_SPLIT_RE.fullmatch(compact)
        if kanji_kana:
            return ParsedAuthor(
                raw=value,
                family=kanji_kana.group(1),
                given=[kanji_kana.group(2)],
                suffix="",
                is_collective=False,
            )
        return ParsedAuthor(raw=value, family=compact, given=[], suffix="", is_collective=False)
    if len(compact) >= 3 and compact[:2] in _CJK_COMPOUND_SURNAMES:
        return ParsedAuthor(
            raw=value,
            family=compact[:2],
            given=[compact[2:]],
            suffix="",
            is_collective=False,
        )
    if 2 <= len(compact) <= 3:
        return ParsedAuthor(
            raw=value,
            family=compact[0],
            given=[compact[1:]],
            suffix="",
            is_collective=False,
        )
    if len(compact) == 4:
        # Avoid blind 1+3 splitting on unspaced 4-char Japanese/compound Kanji names (e.g. 山田太郎).
        return ParsedAuthor(raw=value, family=compact, given=[], suffix="", is_collective=False)
    return ParsedAuthor(raw=value, family=compact, given=[], suffix="", is_collective=len(compact) > 4)


def parse_author(value: str) -> ParsedAuthor:
    """Parse a single author string into family, given tokens, suffix, and collective flag."""
    if not isinstance(value, str):
        return ParsedAuthor(raw="", family="", given=[], suffix="", is_collective=False)
    stripped = value.strip()
    norm_full = normalize_name(stripped)
    if not norm_full:
        return ParsedAuthor(raw=value, family="", given=[], suffix="", is_collective=False)
    if _is_outer_braced(stripped):
        return ParsedAuthor(
            raw=value,
            family=norm_full,
            given=[],
            suffix="",
            is_collective=True,
        )
    if "," not in stripped and _PURE_CJK_NAME_RE.fullmatch(stripped):
        return _parse_cjk_author(value, stripped)
    if "," not in stripped and _COLLECTIVE_KEYWORDS.search(norm_full):
        return ParsedAuthor(
            raw=value,
            family=norm_full,
            given=[],
            suffix="",
            is_collective=True,
        )

    cleaned, suffix = _extract_suffix(stripped)
    if "," not in cleaned:
        cleaned = _lowercase_surname_particles(cleaned)
    parsed = splitname(cleaned, strict_mode=False)
    family = normalize_name(" ".join(parsed.get("von", []) + parsed.get("last", [])))
    given = [
        token for part in parsed.get("first", []) for token in normalize_name(part).split()
    ]
    jr = normalize_name(" ".join(parsed.get("jr", []))) or suffix
    return ParsedAuthor(
        raw=value,
        family=family,
        given=given,
        suffix=jr,
        is_collective=False,
    )


def name_parts(value: str) -> tuple[str, list[str]]:
    """Return (normalized_family, normalized_given_tokens) for a single author string."""
    parsed = parse_author(value)
    return parsed.family, list(parsed.given)


def _align_compound_surname(
    left_family: str,
    left_given: list[str],
    right_family: str,
    right_given: list[str],
) -> tuple[str, list[str], str, list[str]]:
    """Restore compound surname boundaries lost in flat display names."""
    left_words = left_family.split()
    right_words = right_family.split()
    if len(left_words) > len(right_words):
        full_right = right_given + right_words
        if full_right[-len(left_words) :] == left_words:
            right_family = left_family
            right_given = full_right[: -len(left_words)]
    elif len(right_words) > len(left_words):
        full_left = left_given + left_words
        if full_left[-len(right_words) :] == right_words:
            left_family = right_family
            left_given = full_left[: -len(right_words)]
    return left_family, left_given, right_family, right_given


def _initials_match_compacted_given(initials: list[str], full_given: str) -> bool:
    """Validate multi-initial forms (e.g. 'M.-W.' / 'Z. Y.') as ordered subsequence of 'Mingwei'/'Zhongyu'."""
    if not full_given or not full_given.isascii() or len(full_given) < len(initials):
        return False
    if initials[0] != full_given[0]:
        return False
    remainder = iter(full_given[1:])
    return all(ch in remainder for ch in initials[1:])


def _is_ordered_initial_subset(short_given: list[str], long_given: list[str]) -> bool:
    """Return True when `short_given` is a strict ordered subsequence of `long_given`."""
    if not short_given or len(short_given) >= len(long_given):
        return False
    if not all(tok.isascii() for tok in short_given + long_given):
        return False
    # Never treat a single full given name against multi-initial forms ("Mingwei" vs "M.-X.")
    # as an initial subset; that is handled strictly by _initials_match_compacted_given.
    if all(len(tok) == 1 for tok in long_given) and any(len(tok) > 1 for tok in short_given):
        return False
    pos = 0
    for token in short_given:
        matched = False
        while pos < len(long_given):
            candidate = long_given[pos]
            pos += 1
            if token == candidate or (
                min(len(token), len(candidate)) == 1 and token[0] == candidate[0]
            ):
                matched = True
                break
        if not matched:
            return False
    return True


def same_person(left: str, right: str) -> bool:
    """Return True if two author strings plausibly name the same person or group."""
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    left_norm = normalize_name(left)
    right_norm = normalize_name(right)
    if not left_norm or not right_norm:
        return False
    left_parsed = parse_author(left)
    right_parsed = parse_author(right)
    if left_norm == right_norm and (
        ("," in left) == ("," in right)
        or left_parsed.is_collective
        or right_parsed.is_collective
    ):
        return True
    if (
        "," not in left
        and "," not in right
        and _PURE_CJK_NAME_RE.fullmatch(left.strip())
        and _PURE_CJK_NAME_RE.fullmatch(right.strip())
        and left_norm.replace(" ", "") == right_norm.replace(" ", "")
    ):
        return True
    if left_parsed.suffix and right_parsed.suffix and left_parsed.suffix != right_parsed.suffix:
        return False

    left_family, left_given, right_family, right_given = _align_compound_surname(
        left_parsed.family,
        list(left_parsed.given),
        right_parsed.family,
        list(right_parsed.given),
    )
    if not left_family or not right_family:
        return False
    if left_family.replace(" ", "") != right_family.replace(" ", ""):
        return False
    if left_given and right_given:
        if "".join(left_given) == "".join(right_given):
            return True
        if len(left_given) != len(right_given):
            short_g, long_g = (
                (left_given, right_given)
                if len(left_given) < len(right_given)
                else (right_given, left_given)
            )
            if (
                len(short_g) == 1
                and len(short_g[0]) > 1
                and all(len(tok) == 1 and tok.isascii() for tok in long_g)
            ):
                return _initials_match_compacted_given(long_g, short_g[0])
    for first, second in zip(left_given, right_given, strict=False):
        if first != second and not (
            first
            and second
            and first.isascii()
            and second.isascii()
            and first[0] == second[0]
            and min(len(first), len(second)) == 1
        ):
            return False
    return True


def surname_spacing_variant(left: str, right: str) -> bool:
    """Return True when two matched names differ only by compound surname spacing."""
    left_family, _ = name_parts(left)
    right_family, _ = name_parts(right)
    return (
        bool(left_family)
        and left_family != right_family
        and left_family.replace(" ", "") == right_family.replace(" ", "")
        and same_person(left, right)
    )


def umlaut_name_variant(left: str, right: str) -> bool:
    """Recognize explicit German umlaut transliteration (ä/ö/ü <-> ae/oe/ue) as reviewable."""
    left_exp = left.translate(_UMLAUT_MAP)
    right_exp = right.translate(_UMLAUT_MAP)
    if left == left_exp and right == right_exp:
        return False
    return same_person(left_exp, right_exp)


def given_name_variant(left: str, right: str) -> bool:
    """Recognize shortened full given names (Alex vs Alexander) or ordered initial subsets (T. vs W. T.)."""
    left_parsed = parse_author(left)
    right_parsed = parse_author(right)
    if left_parsed.is_collective or right_parsed.is_collective:
        return False
    if left_parsed.suffix and right_parsed.suffix and left_parsed.suffix != right_parsed.suffix:
        return False
    left_family, left_given, right_family, right_given = _align_compound_surname(
        left_parsed.family,
        list(left_parsed.given),
        right_parsed.family,
        list(right_parsed.given),
    )
    if left_family != right_family or not left_given or not right_given:
        return False
    if len(left_given) != len(right_given):
        short_g, long_g = (
            (left_given, right_given)
            if len(left_given) < len(right_given)
            else (right_given, left_given)
        )
        if _is_ordered_initial_subset(short_g, long_g):
            return True
    found_variant = False
    for first, second in zip(left_given, right_given, strict=False):
        if first == second:
            continue
        if not (first.isascii() and second.isascii()):
            return False
        if min(len(first), len(second)) >= 4 and (
            first.startswith(second) or second.startswith(first)
        ):
            found_variant = True
        elif min(len(first), len(second)) == 1 and first[0] == second[0]:
            continue
        else:
            return False
    return found_variant


def east_asian_order_swap(left: str, right: str) -> bool:
    """Detect 2-part given/family name order swaps (e.g. 'Wei Li' <-> 'Li Wei')."""
    if same_person(left, right):
        return False
    left_parsed = parse_author(left)
    right_parsed = parse_author(right)
    if left_parsed.is_collective or right_parsed.is_collective:
        return False
    if left_parsed.suffix and right_parsed.suffix and left_parsed.suffix != right_parsed.suffix:
        return False
    if not left_parsed.family or not right_parsed.family:
        return False
    if not left_parsed.given or not right_parsed.given:
        return False
    left_given_str = " ".join(left_parsed.given)
    right_given_str = " ".join(right_parsed.given)
    if len(left_parsed.family) < 2 or len(right_parsed.family) < 2:
        return False
    if len(left_given_str) < 2 or len(right_given_str) < 2:
        return False
    if left_parsed.family == right_parsed.family:
        return False
    return (
        left_parsed.family == right_given_str and right_parsed.family == left_given_str
    )


def _prepare_source_names(
    source_authors: list[str],
    source_names: list[dict[str, Any]] | None,
) -> list[str]:
    """Use explicit registry given/family boundaries when available."""
    api_names = list(source_authors)
    if isinstance(source_names, list) and len(source_names) == len(source_authors):
        for idx, parts in enumerate(source_names):
            if not isinstance(parts, dict):
                continue
            given, family = parts.get("given"), parts.get("family")
            if not isinstance(given, str) or not isinstance(family, str) or not given or not family:
                continue
            norm_src = normalize_name(source_authors[idx])
            if norm_src in {
                normalize_name(f"{given} {family}"),
                normalize_name(f"{family} {given}"),
            }:
                api_names[idx] = f"{family}, {given}"
    return api_names


def _match_authors(
    declared: list[str],
    source_authors: list[str],
    api_names: list[str],
) -> tuple[dict[int, int], list[str]]:
    """Run maximum bipartite matching, then prefer order-preserving exact matches."""

    def comparison_name(name: str, idx: int) -> str:
        return source_authors[idx] if same_person(name, source_authors[idx]) else api_names[idx]

    def match_rank(name: str, idx: int) -> tuple[int, int, int, int]:
        actual = comparison_name(name, idx)
        is_exact_same = same_person(name, actual)
        is_norm_equal = normalize_name(name) == normalize_name(actual)
        is_spacing = surname_spacing_variant(name, actual) if is_exact_same else False
        return (
            0 if is_exact_same else 1,
            0 if is_norm_equal else 1,
            1 if is_spacing else 0,
            idx,
        )

    candidates: dict[int, list[int]] = {}
    for i, name in enumerate(declared):
        matches = [
            j
            for j in range(len(api_names))
            if same_person(name, comparison_name(name, j))
            or east_asian_order_swap(name, comparison_name(name, j))
            or umlaut_name_variant(name, comparison_name(name, j))
            or given_name_variant(name, comparison_name(name, j))
        ]
        candidates[i] = sorted(matches, key=lambda j, n=name: match_rank(n, j))

    assigned: dict[int, int] = {}

    def assign(i: int, visited: set[int]) -> bool:
        for j in candidates[i]:
            if j in visited:
                continue
            visited.add(j)
            if j not in assigned or assign(assigned[j], visited):
                assigned[j] = i
                return True
        return False

    for i in range(len(declared)):
        assign(i, set())

    matched = {i: j for j, i in assigned.items()}
    if matched:
        # Prefer a complete order-preserving assignment when it exists, without
        # ever downgrading a confirmed same_person match to a weaker variant.
        ordered: dict[int, int] = {}
        previous = -1
        for i in sorted(matched):
            was_same = same_person(declared[i], comparison_name(declared[i], matched[i]))
            choices = [j for j in candidates[i] if j > previous]
            if was_same:
                choices = [
                    j
                    for j in choices
                    if same_person(declared[i], comparison_name(declared[i], j))
                ]
            if not choices:
                break
            previous = min(choices)
            ordered[i] = previous
        if len(ordered) == len(matched):
            matched = ordered

    resolved_actuals = [
        comparison_name(declared[i], matched[i]) if i in matched else ""
        for i in range(len(declared))
    ]
    return matched, resolved_actuals


def author_checks(
    bib_authors: str,
    source_authors: list[str],
    *,
    threshold: int = 72,
    source_names: list[dict[str, Any]] | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    """Compare BibTeX author list against source author list and return structured result.

    Returns:
        {
            'state': CheckState,
            'issues': list[IssueDetailDict],
            'matched_count': int,
            'expected_count': int,
            'source_count': int,
        }
    """
    _ = threshold  # Retained for API compatibility; exact/variant rules govern name identity.
    resolved_lang = normalize_lang(lang)
    valid_source = [a for a in (source_authors or []) if isinstance(a, str) and normalize_name(a)]
    raw_declared = split_authors(bib_authors)
    abbreviated = any(normalize_name(name) in {"others", "et al", "等"} for name in raw_declared)
    cleaned_declared: list[str] = []
    for name in raw_declared:
        norm = normalize_name(name)
        if not name or norm in {"others", "et al", "等"}:
            continue
        compact = re.sub(r"\s+", "", name)
        if len(compact) >= 3 and compact.endswith("等") and _PURE_CJK_NAME_RE.fullmatch(compact):
            abbreviated = True
            cleaned_declared.append(compact[:-1])
        else:
            cleaned_declared.append(name)
    declared = cleaned_declared

    issues: list[dict[str, Any]] = []

    def add(code: str, severity: str, message: str, **extra: Any) -> None:
        item: dict[str, Any] = {
            "code": code,
            "field": "authors",
            "severity": severity,
            "input_value": bib_authors,
            "source_value": source_authors,
            "message": message,
        }
        item.update(extra)
        issues.append(item)

    if not declared and not valid_source:
        return {
            "state": "not_provided",
            "issues": [],
            "matched_count": 0,
            "expected_count": 0,
            "source_count": 0,
        }
    if not declared:
        add("INPUT_AUTHORS_EMPTY", "warning", _msg("INPUT_AUTHORS_EMPTY", resolved_lang))
        return {
            "state": "needs_review",
            "issues": issues,
            "matched_count": 0,
            "expected_count": 0,
            "source_count": len(valid_source),
        }
    if not valid_source:
        return {
            "state": "source_missing",
            "issues": [],
            "matched_count": 0,
            "expected_count": len(declared),
            "source_count": 0,
        }

    api_names = _prepare_source_names(source_authors, source_names)
    matched, resolved_actuals = _match_authors(declared, source_authors, api_names)
    remaining = [
        (j, name) for j, name in enumerate(source_authors) if j not in set(matched.values())
    ]

    matched_indices: list[int] = []
    unmatched: list[str] = []
    collective_unverified: list[str] = []
    missing_given: list[str] = []
    spelling_variants: list[str] = []
    spacing_variants: list[str] = []
    given_variants: list[str] = []
    order_variants: list[str] = []

    for i, name in enumerate(declared):
        if i not in matched:
            parsed_name = parse_author(name)
            if parsed_name.is_collective or _COLLECTIVE_KEYWORDS.search(normalize_name(name)):
                collective_unverified.append(name)
            else:
                unmatched.append(name)
            continue

        actual = resolved_actuals[i]
        matched_indices.append(matched[i])
        if same_person(name, actual):
            if surname_spacing_variant(name, actual):
                spacing_variants.append(f"{name} / {actual}")
            cjk_compact_same = (
                _PURE_CJK_NAME_RE.fullmatch(name.strip())
                and _PURE_CJK_NAME_RE.fullmatch(actual.strip())
                and normalize_name(name).replace(" ", "") == normalize_name(actual).replace(" ", "")
            )
            if (
                not cjk_compact_same
                and normalize_name(name) != normalize_name(actual)
                and (not name_parts(name)[1] or not name_parts(actual)[1])
            ):
                missing_given.append(name)
        elif east_asian_order_swap(name, actual):
            order_variants.append(f"{name} / {actual}")
        elif given_name_variant(name, actual):
            given_variants.append(f"{name} / {actual}")
        else:
            spelling_variants.append(f"{name} / {actual}")

    if unmatched:
        detail = _msg("AUTHOR_MISMATCH_DETAIL", resolved_lang, names="; ".join(unmatched))
        add(
            "AUTHOR_MISMATCH",
            "error",
            t("issue.AUTHOR_MISMATCH", lang=resolved_lang, detail=detail),
            unmatched_count=len(unmatched),
            declared_count=len(declared),
            matched_count=len(matched),
            source_count=len(valid_source),
            unmatched_authors=list(unmatched),
        )
    if collective_unverified:
        add(
            "AUTHOR_GROUP_UNVERIFIED",
            "warning",
            _msg("AUTHOR_GROUP_UNVERIFIED", resolved_lang, names="; ".join(collective_unverified)),
        )
    if remaining and not abbreviated and not collective_unverified:
        add(
            "AUTHORS_INCOMPLETE",
            "warning",
            _msg(
                "AUTHORS_INCOMPLETE",
                resolved_lang,
                names="; ".join(name for _, name in remaining),
            ),
        )
    if matched_indices != sorted(matched_indices) and not unmatched:
        add("AUTHOR_ORDER", "warning", _msg("AUTHOR_ORDER", resolved_lang))
    if order_variants:
        add(
            "AUTHOR_ORDER_VARIANT",
            "warning",
            _msg("AUTHOR_ORDER_VARIANT", resolved_lang, pairs="; ".join(order_variants)),
        )
    if missing_given:
        add(
            "AUTHOR_GIVEN_NAME_MISSING",
            "warning",
            _msg("AUTHOR_GIVEN_NAME_MISSING", resolved_lang, names="; ".join(missing_given)),
        )
    if spelling_variants:
        add(
            "AUTHOR_SPELLING_VARIANT",
            "warning",
            _msg("AUTHOR_SPELLING_VARIANT", resolved_lang, pairs="; ".join(spelling_variants)),
        )
    if spacing_variants:
        add(
            "AUTHOR_SPACING_VARIANT",
            "warning",
            _msg("AUTHOR_SPACING_VARIANT", resolved_lang, pairs="; ".join(spacing_variants)),
        )
    if given_variants:
        add(
            "AUTHOR_GIVEN_NAME_VARIANT",
            "warning",
            _msg("AUTHOR_GIVEN_NAME_VARIANT", resolved_lang, pairs="; ".join(given_variants)),
        )

    state = (
        "mismatch"
        if any(item["severity"] == "error" for item in issues)
        else "needs_review"
        if issues
        else "matched"
    )
    return {
        "state": state,
        "issues": issues,
        "matched_count": len(matched),
        "expected_count": len(declared),
        "source_count": len(valid_source),
    }


__all__ = [
    "ParsedAuthor",
    "author_checks",
    "east_asian_order_swap",
    "expand_latex_commands",
    "given_name_variant",
    "name_parts",
    "normalize_name",
    "parse_author",
    "same_person",
    "split_authors",
    "surname_spacing_variant",
    "umlaut_name_variant",
    "unicode_entry",
]
