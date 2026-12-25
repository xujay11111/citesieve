"""Title normalization, word-level diffing, and PDF glued-word detection."""

from __future__ import annotations

import difflib
import html
import re
import unicodedata

from citesieve.core.names import expand_latex_commands

_HTML_TAG_RE = re.compile(
    r"</?(?:"
    r"i|b|u|em|strong|sub|sup|inf|scp|small|span|italic|bold|underline|monospace|"
    r"roman|sans-serif|sc|tt|code|kbd|var|math|p|br|a|title|subtitle|xref|"
    r"[a-zA-Z]+:[a-zA-Z0-9_-]+"
    r")(?:\s+(?:[a-zA-Z_:][a-zA-Z0-9_.:-]*(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?\s*)*)?/?>",
    re.I,
)

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CJK_INTER_SPACE_RE = re.compile(
    r"(?<=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])\s+(?=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])"
)
_CJK_NEGATIONS = frozenset({"不", "非", "无", "無", "未", "反"})
_CJK_SUPERVISION_RE = re.compile(r"([有无無半全弱自])(?:监督|監督)(?=学习|學習|训练|訓練)")
_CJK_ANTONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ("无监督", "有监督"),
    ("非线性", "线性"),
    ("高", "低"),
    ("大", "小"),
    ("单", "多"),
    ("静", "动"),
    ("正", "负"),
    ("离线", "在线"),
    ("稀疏", "稠密"),
    ("安全", "不安全"),
)

# A fuzzy score alone cannot see that "is not all you need" reverses a title.
_NEGATIONS = frozenset({"not", "no", "non", "without", "never", "cannot", "nor"})
_TITLE_FILLER = frozenset({"a", "an", "the"})

# Negation prefixes that invert meaning when paired with their exact stem across titles.
_STRONG_NEG_PREFIXES = ("un", "non", "anti", "dis")
_IN_FALSE_STEMS = frozenset({"form", "sight", "side", "stead", "state", "store", "stall"})
_ALPHA_PRIVATIVE_STEM_PREFIXES = (
    "synchron",
    "symmetr",
    "cyclic",
    "period",
    "typical",
    "modal",
    "thermal",
    "causal",
    "biotic",
    "chromatic",
    "sexual",
    "tonal",
)

# Explicit scientific antonym / regime groups (pairs of opposite word sets).
_ANTONYM_GROUPS: tuple[tuple[frozenset[str], frozenset[str]], ...] = (
    (frozenset({"zero"}), frozenset({"few", "one", "many", "multi", "multiple"})),
    (frozenset({"single"}), frozenset({"multi", "multiple", "dual", "many"})),
    (frozenset({"high"}), frozenset({"low"})),
    (frozenset({"higher"}), frozenset({"lower"})),
    (frozenset({"large"}), frozenset({"small"})),
    (frozenset({"larger"}), frozenset({"smaller"})),
    (
        frozenset({"linear"}),
        frozenset(
            {"quadratic", "cubic", "exponential", "sublinear", "superlinear", "nonlinear", "logarithmic"}
        ),
    ),
    (frozenset({"fast"}), frozenset({"slow"})),
    (frozenset({"faster"}), frozenset({"slower"})),
    (frozenset({"dense"}), frozenset({"sparse"})),
    (frozenset({"static"}), frozenset({"dynamic"})),
    (frozenset({"local"}), frozenset({"global"})),
    (frozenset({"open"}), frozenset({"closed"})),
    (frozenset({"public"}), frozenset({"private"})),
    (
        frozenset({"prevent", "preventing", "prevented", "prevention"}),
        frozenset(
            {
                "extract",
                "extracting",
                "extracted",
                "extraction",
                "enable",
                "enabling",
                "enabled",
                "attack",
                "attacking",
                "attacked",
            }
        ),
    ),
    (
        frozenset({"defend", "defending", "defended", "defense", "defence"}),
        frozenset({"attack", "attacking", "attacked"}),
    ),
    (frozenset({"offline"}), frozenset({"online"})),
    (frozenset({"exact"}), frozenset({"approximate", "inexact"})),
    (
        frozenset({"maximize", "maximizing", "maximized", "maximization"}),
        frozenset({"minimize", "minimizing", "minimized", "minimization"}),
    ),
    (frozenset({"maximum", "max"}), frozenset({"minimum", "min"})),
    (
        frozenset({"increase", "increasing", "increased"}),
        frozenset({"decrease", "decreasing", "decreased", "reduce", "reducing", "reduced"}),
    ),
    (frozenset({"positive"}), frozenset({"negative"})),
    (frozenset({"causal"}), frozenset({"noncausal", "acausal", "bidirectional"})),
    (frozenset({"unidirectional"}), frozenset({"bidirectional"})),
    (frozenset({"forward"}), frozenset({"backward", "reverse"})),
    (frozenset({"robust"}), frozenset({"fragile", "vulnerable", "brittle"})),
    (frozenset({"safe"}), frozenset({"unsafe", "dangerous", "harmful"})),
    (frozenset({"true"}), frozenset({"false"})),
    (frozenset({"real"}), frozenset({"synthetic", "fake"})),
    (frozenset({"implicit"}), frozenset({"explicit"})),
    (
        frozenset({"supervised"}),
        frozenset({"unsupervised", "selfsupervised", "semisupervised", "weaklysupervised"}),
    ),
    (frozenset({"continuous"}), frozenset({"discrete", "discontinuous"})),
    (frozenset({"deterministic"}), frozenset({"stochastic", "probabilistic", "nondeterministic"})),
    (frozenset({"encode", "encoding", "encoded"}), frozenset({"decode", "decoding", "decoded"})),
    (frozenset({"encrypt", "encrypting", "encrypted"}), frozenset({"decrypt", "decrypting", "decrypted"})),
)

# Strip thousands-separator commas inside numbers (e.g. "1,000" -> "1000", "1,000,000" -> "1000000").
_THOUSANDS_COMMA = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_NUMBER_TOKEN = re.compile(r"\d+(?:\.\d+)*")

# Normalize Roman numerals immediately following structural title markers (e.g. "Part I" <-> "Part 1").
_ROMAN_TO_ARABIC: dict[str, str] = {
    "i": "1",
    "ii": "2",
    "iii": "3",
    "iv": "4",
    "v": "5",
    "vi": "6",
    "vii": "7",
    "viii": "8",
    "ix": "9",
    "x": "10",
}
_STRUCTURAL_ROMAN_RE = re.compile(
    r"\b(part|vol\.?|volume|paper|section|sec\.?|chapter|chap\.?|phase|stage|study)\s+"
    r"(x|ix|viii|vii|vi|v|iv|iii|ii|i)\b",
    re.I,
)

# Strip URLs, DOIs, and emails before checking for PDF glued-word extraction artifacts.
_URL_PATTERN = re.compile(r"(?:https?://|www\.)\S+", re.I)
_DOI_PATTERN = re.compile(r"(?:doi:\s*)?10\.\d{4,9}/\S+", re.I)
_EMAIL_PATTERN = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_GLUED_RUN_PATTERN = re.compile(r"[A-Za-z0-9]{22,}")

# Trailing venue/citation signals for PDF glued-suffix detection.
_GLUED_VENUE_SIGNAL = re.compile(
    r"(?:"
    r"\b(?:proceedings|proc\.?|conference|conf\.?|journal|transactions|trans\.?|"
    r"advances|letters|review|reviews|symposium|workshop|press|publisher|lab|labs|"
    r"institute|university|arxiv|preprint|biorxiv|medrxiv|corr|technical\s+report|"
    r"tech\.?\s*rep\.?|vol\.?|volume|no\.?|pp\.?|pages|issn|isbn|doi|blog|"
    r"neurips|nips|iclr|icml|cvpr|iccv|eccv|acl|emnlp|naacl|eacl|tacl|aaai|ijcai|"
    r"siggraph|icra|iros|corl|kdd|www|sigir|chi|osdi|sosp|nsdi|tpami|jmlr|pnas|"
    r"nature|science|cell|lancet|ieee|acm|springer|elsevier|wiley|mlr|pmlr)\b"
    r"|\b\d+\s*\(\d+\)"
    r"|\b(?:19|20)\d{2}\b"
    r")",
    re.I,
)
_SEQUEL_SUFFIX_PATTERN = re.compile(
    r"^(?:"
    r"(?:part|chapter|section|book|volume|vol\.?)\s*(?:\d+|[ivx]+)\b"
    r"|(?:version|ver\.?|edition|ed\.?)\s*\d+(?:\.\d+)*\b"
    r"|v\d+(?:\.\d+)*\b"
    r"|(?:revisited|redux|sequel|extended(?:\s+version)?|continued)\b"
    r"|(?:\d+(?:\.\d+)*|[ivx]{2,})$"
    r")",
    re.I,
)


_UNAMBIGUOUS_PREFIX_MODIFIERS = frozenset(
    {"self", "semi", "weakly", "sub", "super", "multi", "mono", "bi", "uni"}
)
_PREPOSITIONAL_PREFIX_MODIFIERS = frozenset({"over", "under"})
_ALL_CONTRAST_MODIFIERS = _UNAMBIGUOUS_PREFIX_MODIFIERS | _PREPOSITIONAL_PREFIX_MODIFIERS
_COMMON_PREPOSITIONS = frozenset(
    {
        "in",
        "on",
        "of",
        "for",
        "with",
        "by",
        "from",
        "to",
        "at",
        "via",
        "through",
        "across",
        "about",
        "into",
        "upon",
        "between",
        "among",
        "within",
        "during",
        "after",
        "before",
        "without",
        "against",
    }
)
_ACRONYM_DIGIT_TOKEN_RE = re.compile(r"^([a-z]{2,})(\d+)$")


def _strip_html(text: str) -> str:
    """Strip inline HTML/JATS tags and decode HTML character entities."""
    if not isinstance(text, str) or not text:
        return ""
    return html.unescape(_HTML_TAG_RE.sub("", text))


def strip_thousands_commas(text: str) -> str:
    """Remove thousands-separator commas inside numbers while preserving other commas."""
    if not isinstance(text, str):
        return ""
    return _THOUSANDS_COMMA.sub("", text)


def _normalize_structural_romans(text: str) -> str:
    """Replace structural Roman numerals (e.g. 'Part I', 'Phase III') with Arabic digits."""
    if not isinstance(text, str) or not text:
        return ""
    return _STRUCTURAL_ROMAN_RE.sub(
        lambda m: f"{m.group(1)} {_ROMAN_TO_ARABIC[m.group(2).lower()]}",
        text,
    )


def extract_title_numbers(title: str) -> list[str]:
    """Extract numeric tokens after normalizing HTML, thousands separators, and structural Roman numerals."""
    if not isinstance(title, str):
        return []
    cleaned = strip_thousands_commas(unicodedata.normalize("NFKC", _strip_html(title)))
    cleaned = _normalize_structural_romans(cleaned)
    return _NUMBER_TOKEN.findall(cleaned)


def normalize_title(title: str) -> str:
    """Normalize title text: strip HTML/JATS tags and unescape entities, NFKC,
    join PDF line-wrap hyphens, expand LaTeX, strip thousands commas inside numbers,
    drop punctuation, and lowercase.
    """
    if not isinstance(title, str) or not title:
        return ""
    text = unicodedata.normalize("NFKC", _strip_html(title))
    # PDF line wraps can split a word before whitespace; keep original field intact.
    text = re.sub(r"(?<=\w)-\s+(?=\w)", "", text)
    text = expand_latex_commands(text)
    while True:
        unbraced = re.sub(r"\{([^{}]*)\}", r"\1", text)
        if unbraced == text:
            break
        text = unbraced
    text = re.sub(r"\\[a-zA-Z]+\s*", " ", text)
    # Strip thousands commas BEFORE punctuation replacement so "1,000" matches "1000".
    text = strip_thousands_commas(text)
    text = re.sub(r"[^\w\s]|_", " ", text)
    # Collapse PDF/punctuation-induced spaces between adjacent CJK ideographs.
    text = _CJK_INTER_SPACE_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def title_spacing_variant(left: str, right: str) -> bool:
    """Detect lost word boundaries without collapsing distinct numeric tokens."""
    given = normalize_title(left)
    actual = normalize_title(right)
    return (
        bool(given)
        and given != actual
        and given.replace(" ", "") == actual.replace(" ", "")
        and extract_title_numbers(left) == extract_title_numbers(right)
    )


def _title_token(word: str) -> str:
    """Fold plurals, British/American doubled 'l', and degree suffixes."""
    word = re.sub(r"(?<=\d)(?:degrees?|deg)$", "", word.replace("ll", "l"))
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _unmatched_words(words: list[str], other: list[str]) -> list[str]:
    """Words absent from `other`, counting PDF-joined pairs ('collision free' vs 'collisionfree')."""
    folded = [_title_token(w) for w in other]
    joined = {_title_token(a + b) for a, b in zip(other, other[1:], strict=False)}
    remaining = list(folded)
    missing: list[str] = []
    for index, word in enumerate(words):
        token = _title_token(word)
        pair = _title_token(word + words[index + 1]) if index + 1 < len(words) else None
        if token in remaining:
            remaining.remove(token)
        elif (
            token not in joined
            and not (pair and pair in folded)
            and not (index and _title_token(words[index - 1] + word) in folded)
        ):
            missing.append(token)
    return missing


def _is_negation_prefix_pair(word_a: str, word_b: str) -> bool:
    """Return True when one word is a negation-prefixed form of the other."""
    short, long_ = (word_a, word_b) if len(word_a) < len(word_b) else (word_b, word_a)
    if len(short) < 4 or not long_.endswith(short):
        return False
    prefix = long_[: -len(short)]
    if prefix in _STRONG_NEG_PREFIXES:
        return True
    if prefix == "im":
        return len(short) >= 5 and short[0] in {"b", "m", "p"}
    if prefix == "in":
        return len(short) >= 5 and short not in _IN_FALSE_STEMS
    if prefix == "de":
        return len(short) >= 6
    if prefix == "a":
        return short.startswith(_ALPHA_PRIVATIVE_STEM_PREFIXES)
    return False


def _is_scientific_antonym_pair(word_a: str, word_b: str) -> bool:
    """Return True when two tokens are opposite scientific/polarity terms."""
    if word_a == word_b:
        return False
    if _is_negation_prefix_pair(word_a, word_b):
        return True
    for left_set, right_set in _ANTONYM_GROUPS:
        if (word_a in left_set and word_b in right_set) or (
            word_a in right_set and word_b in left_set
        ):
            return True
    return False


def _polarity_flip_words(left_only: list[str], right_only: list[str]) -> list[str]:
    """Collect cross-side tokens that form negation-prefix or scientific antonym flips."""
    flagged: list[str] = []
    for lw in left_only:
        for rw in right_only:
            if _is_scientific_antonym_pair(lw, rw):
                if lw not in flagged:
                    flagged.append(lw)
                if rw not in flagged:
                    flagged.append(rw)
    return flagged


def _cjk_title_difference(left_norm: str, right_norm: str) -> tuple[str, list[str]]:
    """Compare titles containing CJK ideographs cleanly without whitespace assumptions."""
    compact_left = _CJK_INTER_SPACE_RE.sub("", left_norm).strip()
    compact_right = _CJK_INTER_SPACE_RE.sub("", right_norm).strip()
    if compact_left == compact_right:
        return "same", []
    if extract_title_numbers(compact_left) != extract_title_numbers(compact_right):
        nums = sorted(
            set(extract_title_numbers(compact_left)) ^ set(extract_title_numbers(compact_right))
        )
        return "critical", nums or [compact_left, compact_right]

    # Character alignment often leaves only the contrasting prefix (有/半),
    # because the rest of the supervision term is shared.
    supervision_left = {
        match[1].replace("無", "无"): match[0]
        for match in _CJK_SUPERVISION_RE.finditer(compact_left)
    }
    supervision_right = {
        match[1].replace("無", "无"): match[0]
        for match in _CJK_SUPERVISION_RE.finditer(compact_right)
    }
    if supervision_left and supervision_right:
        changed = supervision_left.keys() ^ supervision_right.keys()
        if changed:
            terms = supervision_left | supervision_right
            return "critical", [term for prefix, term in terms.items() if prefix in changed]

    matcher = difflib.SequenceMatcher(a=compact_left, b=compact_right)
    diffs: list[str] = []
    critical: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        seg_l = compact_left[i1:i2].strip()
        seg_r = compact_right[j1:j2].strip()
        for seg in (seg_l, seg_r):
            if seg and seg not in diffs:
                diffs.append(seg)
            if seg and (re.search(r"\d", seg) or seg in _CJK_NEGATIONS):
                if seg not in critical:
                    critical.append(seg)
        if seg_l and seg_r:
            if _is_scientific_antonym_pair(seg_l, seg_r) or any(
                (a in seg_l and b in seg_r) or (b in seg_l and a in seg_r)
                for a, b in _CJK_ANTONYM_PAIRS
            ):
                for seg in (seg_l, seg_r):
                    if seg not in critical:
                        critical.append(seg)
    if critical:
        return "critical", critical
    return ("minor", diffs) if diffs else ("same", [])


def _hyphen_modifier_contrasts(
    given: list[str],
    actual: list[str],
    left_only: list[str],
    right_only: list[str],
) -> list[str]:
    """Detect hyphen-split modifier contrasts (e.g. 'self supervised' vs 'supervised')."""
    flagged: list[str] = []

    def add(token: str) -> None:
        if token and token not in flagged:
            flagged.append(token)

    def scan(
        tokens: list[str],
        other_tokens: list[str],
        side_only: set[str],
        other_only: list[str],
    ) -> None:
        folded = [_title_token(w) for w in tokens]
        other_folded = [_title_token(w) for w in other_tokens]
        for idx in range(len(tokens) - 1):
            mod = tokens[idx]
            if mod not in _ALL_CONTRAST_MODIFIERS or _title_token(mod) not in side_only:
                continue
            stem_raw = tokens[idx + 1]
            stem = folded[idx + 1]
            if len(stem) < 4:
                continue
            other_positions = [j for j, tok in enumerate(other_folded) if tok == stem]
            if other_positions:
                if mod in _UNAMBIGUOUS_PREFIX_MODIFIERS:
                    add(mod)
                else:
                    for pos in other_positions:
                        prev_other = other_tokens[pos - 1] if pos > 0 else ""
                        if (
                            prev_other in _ALL_CONTRAST_MODIFIERS
                            or prev_other not in _COMMON_PREPOSITIONS
                        ):
                            add(mod)
                            if prev_other in _ALL_CONTRAST_MODIFIERS and prev_other != mod:
                                add(prev_other)
                            break
            joined = _title_token(mod + stem_raw)
            for other_word in other_only:
                if _is_scientific_antonym_pair(joined, other_word):
                    add(mod)
                    add(other_word)

    scan(given, actual, set(left_only), right_only)
    scan(actual, given, set(right_only), left_only)
    return flagged


def _is_redundant_acronym_digit(
    word: str,
    other_tokens: set[str],
    shared_numbers: set[str],
    same_number_set: bool,
) -> bool:
    """Return True when an acronym+digit token (e.g. 'icd9') merely repeats a shared number."""
    if not same_number_set:
        return False
    match = _ACRONYM_DIGIT_TOKEN_RE.fullmatch(word)
    if not match:
        return False
    stem, digits = match.group(1), match.group(2)
    return stem in other_tokens and digits in shared_numbers


def title_word_difference(left: str, right: str) -> tuple[str, list[str]]:
    """Classify word-level differences between two normalized titles.

    Returns ("same" | "minor" | "critical", differing_words).
    "critical" indicates a differing negation word, digit-bearing token (model/version number),
    hyphen-split modifier contrast, or cross-title scientific antonym / polarity flip.
    """
    left_norm = _normalize_structural_romans(unicodedata.normalize("NFKC", left))
    right_norm = _normalize_structural_romans(unicodedata.normalize("NFKC", right))
    if _CJK_CHAR_RE.search(left_norm) or _CJK_CHAR_RE.search(right_norm):
        return _cjk_title_difference(left_norm, right_norm)
    given = [w for w in left_norm.split() if w not in _TITLE_FILLER]
    actual = [w for w in right_norm.split() if w not in _TITLE_FILLER]
    if "".join(map(_title_token, given)) == "".join(map(_title_token, actual)):
        return "same", []
    left_only = _unmatched_words(given, actual)
    right_only = _unmatched_words(actual, given)
    differing = left_only + right_only
    if not differing:
        return "same", []

    left_nums = set(extract_title_numbers(left_norm))
    right_nums = set(extract_title_numbers(right_norm))
    same_num_set = left_nums == right_nums
    shared_nums = left_nums & right_nums
    given_tokens = {_title_token(w) for w in given}
    actual_tokens = {_title_token(w) for w in actual}

    critical: list[str] = []
    for w in left_only:
        if w in _NEGATIONS:
            critical.append(w)
        elif re.search(r"\d", w) and not _is_redundant_acronym_digit(
            w, actual_tokens, shared_nums, same_num_set
        ):
            critical.append(w)
    for w in right_only:
        if w in _NEGATIONS:
            critical.append(w)
        elif re.search(r"\d", w) and not _is_redundant_acronym_digit(
            w, given_tokens, shared_nums, same_num_set
        ):
            critical.append(w)
    for word in _polarity_flip_words(left_only, right_only):
        if word not in critical:
            critical.append(word)
    for word in _hyphen_modifier_contrasts(given, actual, left_only, right_only):
        if word not in critical:
            critical.append(word)
    return ("critical", critical) if critical else ("minor", differing)


def is_pdf_glued_title(title: str) -> bool:
    """Detect unbroken ASCII alphabetic/alphanumeric runs >= 22 chars with no spaces.

    Ignores URLs, DOIs, emails, and non-Latin scripts (e.g. CJK titles).
    Example: 'Compositional3dassetscreationusing' -> True.
    """
    if not isinstance(title, str) or not title.strip():
        return False
    cleaned = unicodedata.normalize("NFKC", title)
    cleaned = _URL_PATTERN.sub(" ", cleaned)
    cleaned = _DOI_PATTERN.sub(" ", cleaned)
    cleaned = _EMAIL_PATTERN.sub(" ", cleaned)
    cleaned = expand_latex_commands(cleaned)
    cleaned = re.sub(r"\\[a-zA-Z]+\*?", " ", cleaned)
    cleaned = cleaned.replace("{", "").replace("}", "")
    for match in _GLUED_RUN_PATTERN.finditer(cleaned):
        token = match.group(0)
        if re.search(r"[A-Za-z]", token):
            return True
    return False


def _extract_glued_tail(bib_title: str, api_title: str) -> str | None:
    """Return the raw trailing text after `api_title` inside `bib_title`, or None."""
    api_tokens = normalize_title(api_title).split()
    if len(api_tokens) < 4:
        return None
    norm_bib = normalize_title(bib_title)
    api_prefix = " ".join(api_tokens)
    if not norm_bib.startswith(api_prefix + " "):
        return None

    work = unicodedata.normalize("NFKC", _strip_html(bib_title))
    work = re.sub(r"(?<=\w)-\s+(?=\w)", "", work)
    work = expand_latex_commands(work)
    while True:
        unbraced = re.sub(r"\{([^{}]*)\}", r"\1", work)
        if unbraced == work:
            break
        work = unbraced
    work = re.sub(r"\\[a-zA-Z]+\s*", " ", work)
    work = strip_thousands_commas(work)

    matches = list(re.finditer(r"[^\W_]+", work))
    if len(matches) <= len(api_tokens):
        return None
    if [m.group(0).lower() for m in matches[: len(api_tokens)]] != api_tokens:
        return None
    return work[matches[len(api_tokens) - 1].end() :]


def is_title_with_glued_suffix(bib_title: str, api_title: str) -> bool:
    """Return True ONLY when `bib_title` is `api_title` (>=4 words) plus a glued venue/citation suffix.

    Strictly rejects negations, mid-title changes, and fabricated sequels (e.g. 'Part 2',
    'Revisited', 'v2', 'Without ...').
    """
    if not isinstance(bib_title, str) or not isinstance(api_title, str):
        return False
    raw_tail = _extract_glued_tail(bib_title, api_title)
    if raw_tail is None:
        return False

    trimmed = raw_tail.lstrip()
    if not trimmed:
        return False

    # Require an explicit boundary separator (period/sentence-end or venue delimiter).
    has_period_sep = trimmed[0] in {".", "?", "!"}
    has_delim_sep = trimmed[0] in {",", ";", "(", "[", "—", "–"} or bool(
        re.match(r"^\s+In\s+(?:Proceedings|Proc\.?|Advances)\b", raw_tail)
    )
    if not (has_period_sep or has_delim_sep):
        return False

    tail_text = re.sub(r'^[\s.?!,;:\'"()\[\]—–-]+', "", trimmed).strip()
    if not tail_text or not re.search(r"[A-Za-z]", tail_text):
        return False

    tail_words = normalize_title(tail_text).split()
    if not tail_words:
        return False
    if any(word in _NEGATIONS for word in tail_words):
        return False
    if _SEQUEL_SUFFIX_PATTERN.match(tail_text):
        return False

    if has_period_sep:
        # After a sentence-ending period, accept known venue/citation metadata OR
        # title-cased multi-word venue/publisher strings (e.g. "Thinking Machines Lab: Connectionism").
        if _GLUED_VENUE_SIGNAL.search(tail_text):
            return True
        return bool(
            re.match(r"^[A-Z]", tail_text)
            and (":" in tail_text or "," in tail_text or len(tail_words) >= 2)
        )

    # For comma/parenthetical/In-proceedings separators, require an explicit venue/citation signal.
    return bool(_GLUED_VENUE_SIGNAL.search(tail_text))


__all__ = [
    "extract_title_numbers",
    "is_pdf_glued_title",
    "is_title_with_glued_suffix",
    "normalize_title",
    "strip_thousands_commas",
    "title_spacing_variant",
    "title_word_difference",
]
