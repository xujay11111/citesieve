"""Unit and adversarial regression tests for citesieve.core.names."""

from __future__ import annotations

import pytest

from citesieve.core.names import (
    ParsedAuthor,
    author_checks,
    east_asian_order_swap,
    expand_latex_commands,
    normalize_name,
    parse_author,
    same_person,
    split_authors,
    unicode_entry,
)


def test_expand_latex_commands_and_unicode_entry() -> None:
    assert expand_latex_commands(r"\emph{Deep \textbf{Learning}} in \LaTeX{}") == "Deep Learning in LaTeX"
    entry = unicode_entry(
        {
            "ID": "k1",
            "title": r"\emph{M\"uller} Networks",
            "author": r"{OpenAI and Partners} and M{\"u}ller, Hans",
            "url": "https://example.com/\\foo",
        }
    )
    assert "Müller" in entry["title"]
    assert entry["author"].startswith("{OpenAI and Partners} and ")
    assert "Müller" in entry["author"]
    assert entry["url"] == "https://example.com/\\foo"


def test_split_authors_preserves_braced_collectives() -> None:
    parts = split_authors("{OpenAI} and {The RECOVERY Collaborative Group} and {Foo and Bar Labs} and Alice Smith")
    assert parts == [
        "{OpenAI}",
        "{The RECOVERY Collaborative Group}",
        "{Foo and Bar Labs}",
        "Alice Smith",
    ]


@pytest.mark.parametrize(
    ("raw", "family", "given", "suffix"),
    [
        ("John Smith Jr.", "smith", ["john"], "jr"),
        ("Smith, Jr., John", "smith", ["john"], "jr"),
        ("Smith Jr., John", "smith", ["john"], "jr"),
        ("John Smith, Jr.", "smith", ["john"], "jr"),
        ("Robert Brown III", "brown", ["robert"], "iii"),
        ("Luc Van Gool", "van gool", ["luc"], ""),
        ("Van Gool, Luc", "van gool", ["luc"], ""),
        ("Johannes van der Waals", "van der waals", ["johannes"], ""),
        ("Juan de la Cruz", "de la cruz", ["juan"], ""),
        ("Ludwig von Mises", "von mises", ["ludwig"], ""),
    ],
)
def test_parse_author_suffixes_and_compound_surnames(
    raw: str, family: str, given: list[str], suffix: str
) -> None:
    parsed = parse_author(raw)
    assert isinstance(parsed, ParsedAuthor)
    assert parsed.family == family
    assert parsed.given == given
    assert parsed.suffix == suffix
    assert parsed.is_collective is False


def test_parse_author_collectives() -> None:
    openai = parse_author("{OpenAI}")
    assert openai.is_collective is True
    assert openai.family == "openai"
    assert openai.given == []

    recovery = parse_author("{The RECOVERY Collaborative Group}")
    assert recovery.is_collective is True
    assert recovery.family == "the recovery collaborative group"

    # Outer braces closing early must NOT be misclassified as a collective
    braced_person = parse_author("{Alice} {Smith}")
    assert braced_person.is_collective is False
    assert braced_person.family == "smith"
    assert braced_person.given == ["alice"]


def test_same_person_suffixes_compound_recovery_and_collectives() -> None:
    assert same_person("John Smith Jr.", "Smith, Jr., John")
    assert same_person("John Smith Jr.", "John Smith")
    assert not same_person("John Smith Jr.", "John Smith Sr.")
    assert not same_person("John Smith II", "John Smith III")

    assert same_person("Luc Van Gool", "Van Gool, Luc")
    assert same_person("Gabriel García Márquez", "García Márquez, Gabriel")
    assert same_person("Johannes van der Waals", "J. van der Waals")
    assert same_person("{OpenAI}", "OpenAI")
    assert same_person("{The RECOVERY Collaborative Group}", "The RECOVERY Collaborative Group")
    assert normalize_name("Weiß") == "weiss"


def test_east_asian_order_swap_reports_needs_review_not_mismatch() -> None:
    assert east_asian_order_swap("Wei Li", "Li Wei")
    assert east_asian_order_swap("Li Wei", "Wei Li")
    assert east_asian_order_swap("Fei-Fei Li", "Li Fei-Fei")
    assert not east_asian_order_swap("Wei Li", "Li, Wei")
    assert not east_asian_order_swap("Wei Li", "Zhang Wei")

    res_zh = author_checks("Wei Li", ["Li Wei"], lang="zh")
    assert res_zh["state"] == "needs_review"
    assert res_zh["matched_count"] == 1
    assert res_zh["expected_count"] == 1
    assert res_zh["source_count"] == 1
    codes = {item["code"] for item in res_zh["issues"]}
    assert codes == {"AUTHOR_ORDER_VARIANT"}
    assert "AUTHOR_MISMATCH" not in codes

    # Also verify with Crossref structured author_names
    res_en = author_checks(
        "Li Wei",
        ["Wei Li"],
        source_names=[{"given": "Wei", "family": "Li"}],
        lang="en",
    )
    assert res_en["state"] == "needs_review"
    assert {item["code"] for item in res_en["issues"]} == {"AUTHOR_ORDER_VARIANT"}
    assert "East Asian" in res_en["issues"][0]["message"]


def test_greedy_order_preserving_matching_does_not_downgrade_same_person() -> None:
    # Declared "Alex Smith" matches source[1] ("Alex Smith") via same_person,
    # whereas source[0] ("Alexander Smith") is only a given_name_variant.
    # Order-preserving pass MUST NOT downgrade "Alex Smith" to "Alexander Smith".
    res = author_checks(
        "Alex Smith and A. Smith",
        ["Alexander Smith", "Alex Smith"],
        lang="en",
    )
    codes = {item["code"] for item in res["issues"]}
    assert "AUTHOR_GIVEN_NAME_VARIANT" not in codes
    assert "AUTHOR_MISMATCH" not in codes
    assert res["matched_count"] == 2

    # Repeated initials in order must not fabricate AUTHOR_ORDER
    ok = author_checks("A. Smith and A. Smith", ["Alice Smith", "Aaron Smith"], lang="en")
    assert ok["state"] == "matched"
    assert ok["issues"] == []


def test_author_checks_mismatch_counts_and_collective_group() -> None:
    mismatch = author_checks("Alice Fake and Bob Hallucinated", ["Kaiming He", "Xiangyu Zhang"], lang="en")
    assert mismatch["state"] == "mismatch"
    assert mismatch["matched_count"] == 0
    assert mismatch["expected_count"] == 2
    assert mismatch["source_count"] == 2
    issue = mismatch["issues"][0]
    assert issue["code"] == "AUTHOR_MISMATCH"
    assert issue["unmatched_count"] == 2
    assert issue["declared_count"] == 2

    group = author_checks("{Qwen Team}", ["Jinze Bai", "Shuai Bai"], lang="zh")
    assert group["state"] == "needs_review"
    assert {i["code"] for i in group["issues"]} == {"AUTHOR_GROUP_UNVERIFIED"}


def test_compacted_east_asian_given_names_and_subsequence_initials() -> None:
    from citesieve.core.names import given_name_variant

    # Hyphenated vs compacted given-name tokens
    assert same_person("Zhi-Hua Zhou", "Zhihua Zhou")
    assert same_person("Jie-Yu Chen", "Jieyu Chen")
    res = author_checks("Zhi-Hua Zhou", ["Zhihua Zhou"], lang="en")
    assert res["state"] == "matched"
    assert res["issues"] == []

    # Ordered subsequence initial validation: M.-W. matches Mingwei, M.-X. does NOT
    assert same_person("M.-W. Chang", "Mingwei Chang")
    assert same_person("Z. Y. Ma", "Zhongyu Ma")
    assert not same_person("M.-X. Chang", "Mingwei Chang")
    assert not given_name_variant("M.-X. Chang", "Mingwei Chang")
    bad = author_checks("M.-X. Chang", ["Mingwei Chang"], lang="en")
    assert bad["state"] == "mismatch"
    assert any(i["code"] == "AUTHOR_MISMATCH" for i in bad["issues"])

    # Ordered initial subset ("T. Gowers" vs "W. T. Gowers") -> given_name_variant (needs_review)
    assert not same_person("T. Gowers", "W. T. Gowers")
    assert given_name_variant("T. Gowers", "W. T. Gowers")
    assert given_name_variant("T. Gowers", "William Timothy Gowers")
    subset = author_checks("T. Gowers", ["W. T. Gowers"], lang="en")
    assert subset["state"] == "needs_review"
    assert {i["code"] for i in subset["issues"]} == {"AUTHOR_GIVEN_NAME_VARIANT"}


def test_split_authors_initial_surname_comma_lists() -> None:
    assert split_authors("V. Avanesov, N. Buzun and others") == [
        "V. Avanesov",
        "N. Buzun",
        "others",
    ]
    assert split_authors("V. Avanesov, N. Buzun, et al.") == [
        "V. Avanesov",
        "N. Buzun",
        "et al.",
    ]
    assert split_authors("W. T. Gowers, J.-F. Mathiot") == ["W. T. Gowers", "J.-F. Mathiot"]
    # Western "Last, First" and suffixes MUST stay intact
    assert split_authors("Smith, John") == ["Smith, John"]
    assert split_authors("Smith, J.") == ["Smith, J."]
    assert split_authors("A. Smith, Jr.") == ["A. Smith, Jr."]

    checked = author_checks(
        "V. Avanesov, N. Buzun and others",
        ["Valeriy Avanesov", "Nazar Buzun", "Third Author"],
        lang="en",
    )
    assert checked["state"] == "matched"
    assert checked["issues"] == []
