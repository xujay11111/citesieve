"""Canonical academic venue normalization and abbreviation matching."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from citesieve.core.compare.title import normalize_title

# Exact-only single-word journals so "Nature" never matches "Nature Machine Intelligence"
# and "Science" never matches "Computer Science".
_EXACT_VENUES: dict[str, str] = {
    "nature": "nature",
    "science": "science",
    "cell": "cell",
    "lancet": "lancet",
    "the lancet": "lancet",
    "bmj": "bmj",
    "the bmj": "bmj",
    "bioinformatics": "bioinformatics",
    "micro": "micro",
}

# Multi-word distinctive venue phrases -> canonical ID (checked longest-first via word boundaries).
_VENUE_PHRASES: dict[str, str] = {
    # ML / AI
    "advances in neural information processing systems": "neurips",
    "conference on neural information processing systems": "neurips",
    "neural information processing systems": "neurips",
    "international conference on learning representations": "iclr",
    "international conference on machine learning": "icml",
    "international conference on artificial intelligence and statistics": "aistats",
    "artificial intelligence and statistics": "aistats",
    "conference on uncertainty in artificial intelligence": "uai",
    "uncertainty in artificial intelligence": "uai",
    "conference on learning theory": "colt",
    "aaai conference on artificial intelligence": "aaai",
    "national conference on artificial intelligence": "aaai",
    "international joint conference on artificial intelligence": "ijcai",
    "european conference on artificial intelligence": "ecai",
    "journal of machine learning research": "jmlr",
    "transactions on machine learning research": "tmlr",
    "conference on language modeling": "colm",
    # CV / Graphics / Multimedia
    "ieee cvf conference on computer vision and pattern recognition": "cvpr",
    "ieee conference on computer vision and pattern recognition": "cvpr",
    "computer vision and pattern recognition": "cvpr",
    "ieee cvf international conference on computer vision": "iccv",
    "international conference on computer vision": "iccv",
    "european conference on computer vision": "eccv",
    "winter conference on applications of computer vision": "wacv",
    "british machine vision conference": "bmvc",
    "asian conference on computer vision": "accv",
    "ieee transactions on pattern analysis and machine intelligence": "tpami",
    "transactions on pattern analysis and machine intelligence": "tpami",
    "international journal of computer vision": "ijcv",
    "ieee transactions on image processing": "tip",
    "transactions on image processing": "tip",
    "special interest group on computer graphics and interactive techniques": "siggraph",
    "computer graphics and interactive techniques": "siggraph",
    "acm transactions on graphics": "acm_tog",
    "transactions on graphics": "acm_tog",
    "acm international conference on multimedia": "acmmm",
    # NLP / Speech
    "transactions of the association for computational linguistics": "tacl",
    "north american chapter of the association for computational linguistics": "naacl",
    "european chapter of the association for computational linguistics": "eacl",
    "annual meeting of the association for computational linguistics": "acl",
    "conference on empirical methods in natural language processing": "emnlp",
    "empirical methods in natural language processing": "emnlp",
    "international conference on computational linguistics": "coling",
    "language resources and evaluation": "lrec",
    "ieee international conference on acoustics speech and signal processing": "icassp",
    "acoustics speech and signal processing": "icassp",
    # Robotics
    "robotics science and systems": "rss",
    "ieee international conference on robotics and automation": "icra",
    "international conference on robotics and automation": "icra",
    "ieee rsj international conference on intelligent robots and systems": "iros",
    "intelligent robots and systems": "iros",
    "conference on robot learning": "corl",
    "ieee robotics and automation letters": "ral",
    "robotics and automation letters": "ral",
    "ieee transactions on robotics": "tro",
    "transactions on robotics": "tro",
    "international journal of robotics research": "ijrr",
    # Data Mining / Web / IR / HCI / DB
    "acm sigkdd international conference on knowledge discovery and data mining": "kdd",
    "knowledge discovery and data mining": "kdd",
    "international world wide web conference": "www",
    "the web conference": "www",
    "acm web conference": "www",
    "world wide web conference": "www",
    "research and development in information retrieval": "sigir",
    "web search and data mining": "wsdm",
    "conference on information and knowledge management": "cikm",
    "acm conference on recommender systems": "recsys",
    "chi conference on human factors in computing systems": "chi",
    "human factors in computing systems": "chi",
    "user interface software and technology": "uist",
    "computer supported cooperative work": "cscw",
    "international conference on management of data": "sigmod",
    "management of data": "sigmod",
    "proceedings of the vldb endowment": "vldb",
    "very large data bases": "vldb",
    "international conference on data engineering": "icde",
    # Systems / Architecture / Networking / Security / PL / SE / Theory
    "usenix symposium on operating systems design and implementation": "osdi",
    "operating systems design and implementation": "osdi",
    "acm symposium on operating systems principles": "sosp",
    "symposium on operating systems principles": "sosp",
    "usenix symposium on networked systems design and implementation": "nsdi",
    "networked systems design and implementation": "nsdi",
    "european conference on computer systems": "eurosys",
    "usenix annual technical conference": "atc",
    "architectural support for programming languages and operating systems": "asplos",
    "international symposium on computer architecture": "isca",
    "ieee acm international symposium on microarchitecture": "micro",
    "international symposium on microarchitecture": "micro",
    "ieee acm micro": "micro",
    "ieee micro": "ieee_micro",
    "high performance computer architecture": "hpca",
    "mobile computing and networking": "mobicom",
    "acm conference on computer and communications security": "ccs",
    "computer and communications security": "ccs",
    "ieee symposium on security and privacy": "ieee_sp",
    "usenix security symposium": "usenix_sec",
    "usenix security": "usenix_sec",
    "network and distributed system security": "ndss",
    "principles of programming languages": "popl",
    "programming language design and implementation": "pldi",
    "object oriented programming systems languages and applications": "oopsla",
    "international conference on software engineering": "icse",
    "foundations of software engineering": "fse",
    "symposium on theory of computing": "stoc",
    "foundations of computer science": "focs",
    "symposium on discrete algorithms": "soda",
    # General Science / BioMed / Physics / Math / Preprints
    "proceedings of the national academy of sciences of the united states of america": "pnas",
    "proceedings of the national academy of sciences": "pnas",
    "proc natl acad sci": "pnas",
    "nature communications": "nature_comm",
    "nat commun": "nature_comm",
    "nature machine intelligence": "nature_mi",
    "nat mach intell": "nature_mi",
    "nature medicine": "nature_med",
    "nat med": "nature_med",
    "nature methods": "nature_methods",
    "nat methods": "nature_methods",
    "nature biotechnology": "nature_biotech",
    "nat biotechnol": "nature_biotech",
    "nat biotech": "nature_biotech",
    "nature genetics": "nature_genet",
    "nat genet": "nature_genet",
    "nature neuroscience": "nature_neuro",
    "nat neurosci": "nature_neuro",
    "nature physics": "nature_phys",
    "nat phys": "nature_phys",
    "science advances": "science_adv",
    "sci adv": "science_adv",
    "science robotics": "science_robotics",
    "sci robot": "science_robotics",
    "science translational medicine": "science_transl_med",
    "sci transl med": "science_transl_med",
    "cell reports": "cell_reports",
    "cell systems": "cell_systems",
    "lancet oncology": "lancet_oncol",
    "lancet digital health": "lancet_digital_health",
    "new england journal of medicine": "nejm",
    "n engl j med": "nejm",
    "british medical journal": "bmj",
    "jama network open": "jama_network_open",
    "journal of the american medical association": "jama",
    "medical image computing and computer assisted intervention": "miccai",
    "bmc bioinformatics": "bmc_bioinformatics",
    "briefings in bioinformatics": "brief_bioinformatics",
    "intelligent systems for molecular biology": "ismb",
    "physical review letters": "prl",
    "phys rev lett": "prl",
    "physical review d": "prd",
    "phys rev d": "prd",
    "physical review b": "prb",
    "phys rev b": "prb",
    "physical review a": "pra",
    "phys rev a": "pra",
    "physical review x": "prx",
    "phys rev x": "prx",
    "reviews of modern physics": "rmp",
    "rev mod phys": "rmp",
    "journal of high energy physics": "jhep",
    "j high energy phys": "jhep",
    "annals of mathematics": "ann_math",
    "ann of math": "ann_math",
    "ann math": "ann_math",
    "inventiones mathematicae": "invent_math",
    "invent math": "invent_math",
    "journal of the american mathematical society": "jams",
    "siam journal on computing": "sicomp",
    "computing research repository": "arxiv",
    "arxiv preprint": "arxiv",
}

# Venue acronyms / abbreviations -> canonical ID (matched via word boundaries, longest-first).
_VENUE_ACRONYMS: dict[str, str] = {
    "neurips": "neurips",
    "nips": "neurips",
    "iclr": "iclr",
    "icml": "icml",
    "aistats": "aistats",
    "uai": "uai",
    "colt": "colt",
    "aaai": "aaai",
    "ijcai": "ijcai",
    "ecai": "ecai",
    "jmlr": "jmlr",
    "tmlr": "tmlr",
    "colm": "colm",
    "cvpr": "cvpr",
    "iccv": "iccv",
    "eccv": "eccv",
    "wacv": "wacv",
    "bmvc": "bmvc",
    "accv": "accv",
    "tpami": "tpami",
    "pami": "tpami",
    "ijcv": "ijcv",
    "siggraph": "siggraph",
    "acm tog": "acm_tog",
    "trans graph": "acm_tog",
    "acmmm": "acmmm",
    "acm mm": "acmmm",
    "naacl": "naacl",
    "eacl": "eacl",
    "tacl": "tacl",
    "emnlp": "emnlp",
    "coling": "coling",
    "lrec": "lrec",
    "icassp": "icassp",
    "interspeech": "interspeech",
    "acl": "acl",
    "rss": "rss",
    "icra": "icra",
    "iros": "iros",
    "corl": "corl",
    "ra l": "ral",
    "ral": "ral",
    "t ro": "tro",
    "tro": "tro",
    "ijrr": "ijrr",
    "sigkdd": "kdd",
    "kdd": "kdd",
    "thewebconf": "www",
    "www": "www",
    "sigir": "sigir",
    "wsdm": "wsdm",
    "cikm": "cikm",
    "recsys": "recsys",
    "chi": "chi",
    "uist": "uist",
    "cscw": "cscw",
    "sigmod": "sigmod",
    "pvldb": "vldb",
    "vldb": "vldb",
    "icde": "icde",
    "osdi": "osdi",
    "sosp": "sosp",
    "nsdi": "nsdi",
    "eurosys": "eurosys",
    "usenix atc": "atc",
    "asplos": "asplos",
    "isca": "isca",
    "hpca": "hpca",
    "sigcomm": "sigcomm",
    "mobicom": "mobicom",
    "acm ccs": "ccs",
    "ccs": "ccs",
    "ieee s p": "ieee_sp",
    "ieee sp": "ieee_sp",
    "usenix sec": "usenix_sec",
    "ndss": "ndss",
    "popl": "popl",
    "pldi": "pldi",
    "oopsla": "oopsla",
    "icse": "icse",
    "esec fse": "fse",
    "fse": "fse",
    "stoc": "stoc",
    "focs": "focs",
    "soda": "soda",
    "pnas": "pnas",
    "nejm": "nejm",
    "jama": "jama",
    "miccai": "miccai",
    "ismb": "ismb",
    "prl": "prl",
    "prd": "prd",
    "prb": "prb",
    "pra": "pra",
    "prx": "prx",
    "rmp": "rmp",
    "jhep": "jhep",
    "jams": "jams",
    "sicomp": "sicomp",
    "arxiv": "arxiv",
    "corr": "arxiv",
    "biorxiv": "biorxiv",
    "medrxiv": "medrxiv",
}

_SORTED_PHRASES = sorted(_VENUE_PHRASES.items(), key=lambda item: len(item[0]), reverse=True)
_SORTED_ACRONYMS = sorted(_VENUE_ACRONYMS.items(), key=lambda item: len(item[0]), reverse=True)
_PHRASE_PATTERNS = [
    (re.compile(r"\b" + re.escape(phrase) + r"\b"), canon) for phrase, canon in _SORTED_PHRASES
]
_ACRONYM_PATTERNS = [
    (re.compile(r"\b" + re.escape(acronym) + r"\b"), canon) for acronym, canon in _SORTED_ACRONYMS
]

_ABBREV_EXPANSIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bproc\b"), "proceedings"),
    (re.compile(r"\bconf\b"), "conference"),
    (re.compile(r"\bint(?:l)?\b"), "international"),
    (re.compile(r"\btrans\b"), "transactions"),
    (re.compile(r"\bsymp\b"), "symposium"),
    (re.compile(r"\bj\b"), "journal"),
    (re.compile(r"\bannu\b"), "annual"),
    (re.compile(r"\bcomput\b"), "computational"),
    (re.compile(r"\bphys\b"), "physical"),
    (re.compile(r"\brev\b"), "review"),
)

_TRACK_QUALIFIER_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bworkshops?\b", re.I), "workshop"),
    (re.compile(r"\bfindings\b", re.I), "findings"),
    (re.compile(r"\b(?:demos?|demonstrations?)\b", re.I), "demo"),
    (re.compile(r"\btutorials?\b", re.I), "tutorial"),
    (re.compile(r"\bcompanion\b", re.I), "companion"),
    (re.compile(r"\bstudent\s+research\b", re.I), "student_research"),
    (re.compile(r"\bindustry(?:\s+track)?\b", re.I), "industry"),
)

_NON_SERIES_PRECEDING = frozenset({"of", "in", "on", "for", "as", "at", "by", "to", "with", "from"})

_WRAPPER_NOISE = re.compile(
    r"\b(?:proceedings|proc|of|the|in|annual|international|conference|symposium|"
    r"ieee|acm|cvf|usenix|rsj|\d+(?:st|nd|rd|th)|(?:19|20)\d{2})\b"
)

_ACADEMIC_VENUE_KEYWORD_RE = re.compile(
    r"\b(?:proceedings|proc\.?|conference|conf\.?|journal|transactions|trans\.?|symposium|"
    r"workshop|findings|letters|review|reviews|annals|bulletin|quarterly|magazine|advances|archive|"
    r"archives|studies|monograph|series|communications|reports|science|medicine|biology|"
    r"physics|mathematics|computing|linguistics|vision|robotics|security|ieee|acm|usenix|"
    r"springer|elsevier|wiley|oxford|cambridge|mit\s+press|pmlr|lncs|ceur|arxiv|biorxiv|medrxiv)\b",
    re.I,
)


def is_known_academic_venue(venue: str) -> bool:
    """Return True if `venue` looks like an academic journal/conference rather than a platform blurb."""
    if not isinstance(venue, str) or not venue.strip():
        return False
    return _resolve_canonical_venue(venue) is not None or bool(
        _ACADEMIC_VENUE_KEYWORD_RE.search(venue)
    )


def normalize_venue(venue: str) -> str:
    """Normalize a venue string (conference/journal) for comparison."""
    if not isinstance(venue, str) or not venue.strip():
        return ""
    return normalize_title(venue)


def _strip_year_and_ordinals(norm: str) -> str:
    cleaned = re.sub(r"\b(?:19|20)\d{2}\b", " ", norm)
    cleaned = re.sub(r"\b\d+(?:st|nd|rd|th)\b", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _track_qualifiers(norm: str) -> frozenset[str]:
    """Return canonical track qualifier tags (workshop, findings, demo, tutorial, etc.)."""
    if not norm:
        return frozenset()
    return frozenset(tag for pattern, tag in _TRACK_QUALIFIER_PATTERNS if pattern.search(norm))


def _trailing_series_from_norm(norm: str) -> str | None:
    tokens = norm.split()
    if len(tokens) < 2:
        return None
    if tokens[-2:] in (["u", "s"], ["u", "k"]):
        return None
    last = tokens[-1]
    if re.fullmatch(r"[a-z]|ii|iii|iv|v", last):
        if last == "a" and tokens[-2] in _NON_SERIES_PRECEDING:
            return None
        return last
    return None


def _extract_trailing_series(raw: str, expanded_norm: str) -> str | None:
    """Extract a trailing journal series letter (A-Z) or Roman numeral (I-V)."""
    if isinstance(raw, str) and ":" in raw:
        prefix = _expand_common_abbrevs(_strip_year_and_ordinals(normalize_venue(raw.split(":", 1)[0])))
        series = _trailing_series_from_norm(prefix)
        if series is not None:
            return series
    return _trailing_series_from_norm(expanded_norm)


def _resolve_canonical_venue(venue: str) -> str | None:
    norm = normalize_venue(venue)
    if not norm:
        return None
    cleaned = _strip_year_and_ordinals(norm)
    if _track_qualifiers(cleaned):
        return None
    if cleaned in _EXACT_VENUES:
        return _EXACT_VENUES[cleaned]
    if re.fullmatch(r"micro\s+\d{1,3}", cleaned):
        return "micro"
    for pattern, canon in _PHRASE_PATTERNS:
        if pattern.search(cleaned):
            return canon
    for pattern, canon in _ACRONYM_PATTERNS:
        if pattern.search(cleaned):
            return canon
    return None


def _expand_common_abbrevs(norm: str) -> str:
    expanded = norm
    for pattern, replacement in _ABBREV_EXPANSIONS:
        expanded = pattern.sub(replacement, expanded)
    return re.sub(r"\s+", " ", expanded).strip()


def canonical_venue_match(left: str, right: str) -> bool:
    """Return True if two venue names refer to the same conference or journal."""
    left_norm = normalize_venue(left)
    right_norm = normalize_venue(right)
    if not left_norm or not right_norm:
        return False
    if left_norm == right_norm:
        return True
    if _track_qualifiers(left_norm) != _track_qualifiers(right_norm):
        return False

    left_canon = _resolve_canonical_venue(left)
    right_canon = _resolve_canonical_venue(right)
    if left_canon and right_canon:
        return left_canon == right_canon

    left_exp = _expand_common_abbrevs(_strip_year_and_ordinals(left_norm))
    right_exp = _expand_common_abbrevs(_strip_year_and_ordinals(right_norm))
    if left_exp == right_exp and left_exp:
        return True
    if _extract_trailing_series(left, left_exp) != _extract_trailing_series(right, right_exp):
        return False
    if left_canon or right_canon:
        # One side is a known venue and the other did not resolve to any known alias;
        # require high similarity after removing boilerplate wrappers.
        left_core = re.sub(r"\s+", " ", _WRAPPER_NOISE.sub(" ", left_exp)).strip()
        right_core = re.sub(r"\s+", " ", _WRAPPER_NOISE.sub(" ", right_exp)).strip()
        if not left_core or not right_core:
            return False
        return fuzz.token_sort_ratio(left_core, right_core) >= 85
    return fuzz.token_sort_ratio(left_exp, right_exp) >= 72


_CANONICAL_DISPLAY: dict[str, tuple[str, str]] = {
    # ML / AI
    "neurips": ("NeurIPS", "Advances in Neural Information Processing Systems"),
    "iclr": ("ICLR", "International Conference on Learning Representations"),
    "icml": ("ICML", "International Conference on Machine Learning"),
    "aistats": ("AISTATS", "International Conference on Artificial Intelligence and Statistics"),
    "uai": ("UAI", "Conference on Uncertainty in Artificial Intelligence"),
    "colt": ("COLT", "Conference on Learning Theory"),
    "aaai": ("AAAI", "AAAI Conference on Artificial Intelligence"),
    "ijcai": ("IJCAI", "International Joint Conference on Artificial Intelligence"),
    "ecai": ("ECAI", "European Conference on Artificial Intelligence"),
    "jmlr": ("JMLR", "Journal of Machine Learning Research"),
    "tmlr": ("TMLR", "Transactions on Machine Learning Research"),
    "colm": ("COLM", "Conference on Language Modeling"),
    # CV / Graphics / Multimedia
    "cvpr": ("CVPR", "IEEE/CVF Conference on Computer Vision and Pattern Recognition"),
    "iccv": ("ICCV", "IEEE/CVF International Conference on Computer Vision"),
    "eccv": ("ECCV", "European Conference on Computer Vision"),
    "wacv": ("WACV", "IEEE/CVF Winter Conference on Applications of Computer Vision"),
    "bmvc": ("BMVC", "British Machine Vision Conference"),
    "accv": ("ACCV", "Asian Conference on Computer Vision"),
    "tpami": ("TPAMI", "IEEE Transactions on Pattern Analysis and Machine Intelligence"),
    "ijcv": ("IJCV", "International Journal of Computer Vision"),
    "tip": ("TIP", "IEEE Transactions on Image Processing"),
    "siggraph": ("SIGGRAPH", "ACM SIGGRAPH Conference on Computer Graphics and Interactive Techniques"),
    "acm_tog": ("ACM TOG", "ACM Transactions on Graphics"),
    "acmmm": ("ACM MM", "ACM International Conference on Multimedia"),
    # NLP / Speech
    "acl": ("ACL", "Annual Meeting of the Association for Computational Linguistics"),
    "emnlp": ("EMNLP", "Conference on Empirical Methods in Natural Language Processing"),
    "naacl": ("NAACL", "North American Chapter of the Association for Computational Linguistics"),
    "eacl": ("EACL", "European Chapter of the Association for Computational Linguistics"),
    "tacl": ("TACL", "Transactions of the Association for Computational Linguistics"),
    "coling": ("COLING", "International Conference on Computational Linguistics"),
    "lrec": ("LREC", "International Conference on Language Resources and Evaluation"),
    "icassp": ("ICASSP", "IEEE International Conference on Acoustics, Speech and Signal Processing"),
    "interspeech": ("INTERSPEECH", "INTERSPEECH"),
    # Robotics
    "rss": ("RSS", "Robotics: Science and Systems"),
    "icra": ("ICRA", "IEEE International Conference on Robotics and Automation"),
    "iros": ("IROS", "IEEE/RSJ International Conference on Intelligent Robots and Systems"),
    "corl": ("CoRL", "Conference on Robot Learning"),
    "ral": ("RA-L", "IEEE Robotics and Automation Letters"),
    "tro": ("T-RO", "IEEE Transactions on Robotics"),
    "ijrr": ("IJRR", "The International Journal of Robotics Research"),
    # Data Mining / Web / IR / HCI / DB
    "kdd": ("KDD", "ACM SIGKDD International Conference on Knowledge Discovery and Data Mining"),
    "www": ("WWW", "ACM Web Conference"),
    "sigir": ("SIGIR", "ACM SIGIR Conference on Research and Development in Information Retrieval"),
    "wsdm": ("WSDM", "ACM International Conference on Web Search and Data Mining"),
    "cikm": ("CIKM", "ACM International Conference on Information and Knowledge Management"),
    "recsys": ("RecSys", "ACM Conference on Recommender Systems"),
    "chi": ("CHI", "CHI Conference on Human Factors in Computing Systems"),
    "uist": ("UIST", "ACM Symposium on User Interface Software and Technology"),
    "cscw": ("CSCW", "ACM Conference on Computer-Supported Cooperative Work and Social Computing"),
    "sigmod": ("SIGMOD", "ACM SIGMOD International Conference on Management of Data"),
    "vldb": ("PVLDB", "Proceedings of the VLDB Endowment"),
    "icde": ("ICDE", "IEEE International Conference on Data Engineering"),
    # Systems / Architecture / Networking / Security / PL / SE / Theory
    "osdi": ("OSDI", "USENIX Symposium on Operating Systems Design and Implementation"),
    "sosp": ("SOSP", "ACM Symposium on Operating Systems Principles"),
    "nsdi": ("NSDI", "USENIX Symposium on Networked Systems Design and Implementation"),
    "eurosys": ("EuroSys", "European Conference on Computer Systems"),
    "atc": ("USENIX ATC", "USENIX Annual Technical Conference"),
    "asplos": ("ASPLOS", "Architectural Support for Programming Languages and Operating Systems"),
    "isca": ("ISCA", "International Symposium on Computer Architecture"),
    "micro": ("MICRO", "IEEE/ACM International Symposium on Microarchitecture"),
    "ieee_micro": ("IEEE Micro", "IEEE Micro"),
    "hpca": ("HPCA", "IEEE International Symposium on High-Performance Computer Architecture"),
    "sigcomm": ("SIGCOMM", "ACM SIGCOMM Conference"),
    "mobicom": ("MobiCom", "ACM International Conference on Mobile Computing and Networking"),
    "ccs": ("CCS", "ACM Conference on Computer and Communications Security"),
    "ieee_sp": ("IEEE S&P", "IEEE Symposium on Security and Privacy"),
    "usenix_sec": ("USENIX Security", "USENIX Security Symposium"),
    "ndss": ("NDSS", "Network and Distributed System Security Symposium"),
    "popl": ("POPL", "ACM SIGPLAN Symposium on Principles of Programming Languages"),
    "pldi": ("PLDI", "ACM SIGPLAN Conference on Programming Language Design and Implementation"),
    "oopsla": ("OOPSLA", "Proceedings of the ACM on Programming Languages (OOPSLA)"),
    "icse": ("ICSE", "International Conference on Software Engineering"),
    "fse": ("FSE", "ACM International Conference on the Foundations of Software Engineering"),
    "stoc": ("STOC", "ACM Symposium on Theory of Computing"),
    "focs": ("FOCS", "IEEE Symposium on Foundations of Computer Science"),
    "soda": ("SODA", "ACM-SIAM Symposium on Discrete Algorithms"),
    # General Science / BioMed / Physics / Math / Preprints
    "nature": ("Nature", "Nature"),
    "nature_comm": ("Nat. Commun.", "Nature Communications"),
    "nature_mi": ("Nat. Mach. Intell.", "Nature Machine Intelligence"),
    "nature_med": ("Nat. Med.", "Nature Medicine"),
    "nature_methods": ("Nat. Methods", "Nature Methods"),
    "nature_biotech": ("Nat. Biotechnol.", "Nature Biotechnology"),
    "nature_genet": ("Nat. Genet.", "Nature Genetics"),
    "nature_neuro": ("Nat. Neurosci.", "Nature Neuroscience"),
    "nature_phys": ("Nat. Phys.", "Nature Physics"),
    "science": ("Science", "Science"),
    "science_adv": ("Sci. Adv.", "Science Advances"),
    "science_robotics": ("Sci. Robot.", "Science Robotics"),
    "science_transl_med": ("Sci. Transl. Med.", "Science Translational Medicine"),
    "cell": ("Cell", "Cell"),
    "cell_reports": ("Cell Rep.", "Cell Reports"),
    "cell_systems": ("Cell Syst.", "Cell Systems"),
    "lancet": ("The Lancet", "The Lancet"),
    "lancet_oncol": ("Lancet Oncol.", "The Lancet Oncology"),
    "lancet_digital_health": ("Lancet Digit. Health", "The Lancet Digital Health"),
    "nejm": ("NEJM", "The New England Journal of Medicine"),
    "bmj": ("BMJ", "British Medical Journal"),
    "jama": ("JAMA", "Journal of the American Medical Association"),
    "jama_network_open": ("JAMA Netw. Open", "JAMA Network Open"),
    "pnas": ("PNAS", "Proceedings of the National Academy of Sciences"),
    "miccai": ("MICCAI", "Medical Image Computing and Computer Assisted Intervention"),
    "bioinformatics": ("Bioinformatics", "Bioinformatics"),
    "bmc_bioinformatics": ("BMC Bioinform.", "BMC Bioinformatics"),
    "brief_bioinformatics": ("Brief. Bioinform.", "Briefings in Bioinformatics"),
    "ismb": ("ISMB", "Intelligent Systems for Molecular Biology"),
    "prl": ("PRL", "Physical Review Letters"),
    "prd": ("PRD", "Physical Review D"),
    "prb": ("PRB", "Physical Review B"),
    "pra": ("PRA", "Physical Review A"),
    "prx": ("PRX", "Physical Review X"),
    "rmp": ("Rev. Mod. Phys.", "Reviews of Modern Physics"),
    "jhep": ("JHEP", "Journal of High Energy Physics"),
    "ann_math": ("Ann. Math.", "Annals of Mathematics"),
    "invent_math": ("Invent. Math.", "Inventiones Mathematicae"),
    "jams": ("JAMS", "Journal of the American Mathematical Society"),
    "sicomp": ("SICOMP", "SIAM Journal on Computing"),
    "arxiv": ("arXiv", "arXiv preprint"),
    "biorxiv": ("bioRxiv", "bioRxiv"),
    "medrxiv": ("medRxiv", "medRxiv"),
}


def canonical_venue_display(venue: str, *, style: str = "preserve") -> str:
    """Format a venue string as canonical 'short' abbreviation, 'full' name, or 'preserve'."""
    if not isinstance(venue, str) or not venue.strip():
        return ""
    resolved_style = (style or "preserve").strip().lower()
    if resolved_style == "preserve":
        return venue
    if _track_qualifiers(normalize_venue(venue)):
        return venue
    canon = _resolve_canonical_venue(venue)
    if canon is None or canon not in _CANONICAL_DISPLAY:
        return venue
    short_name, full_name = _CANONICAL_DISPLAY[canon]
    if resolved_style == "short":
        return short_name
    if resolved_style == "full":
        return full_name
    return venue


__all__ = [
    "canonical_venue_display",
    "canonical_venue_match",
    "is_known_academic_venue",
    "normalize_venue",
]
