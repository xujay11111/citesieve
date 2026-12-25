"""Unit and regression tests for CJK / Chinese author and title support."""

from __future__ import annotations

import pytest

from citesieve.core.compare import compare_entry, normalize_title, title_word_difference
from citesieve.core.names import author_checks, parse_author, same_person, split_authors
from citesieve.core.risk import assess_risk


def test_split_authors_cjk_delimiters_without_breaking_western_commas() -> None:
    assert split_authors("周志华、张三、李四") == ["周志华", "张三", "李四"]
    assert split_authors("周志华，张三，李四") == ["周志华", "张三", "李四"]
    assert split_authors("周志华；张三；欧阳修") == ["周志华", "张三", "欧阳修"]
    assert split_authors("周志华, 张三, 李四") == ["周志华", "张三", "李四"]
    assert split_authors("周志华 and 张三") == ["周志华", "张三"]
    assert split_authors("Smith, Alice; Doe, Bob") == ["Smith, Alice", "Doe, Bob"]
    # Western "Last, First" MUST NOT be split on ASCII comma!
    assert split_authors("Vaswani, Ashish and Shazeer, Noam") == [
        "Vaswani, Ashish",
        "Shazeer, Noam",
    ]
    assert split_authors("Smith, John") == ["Smith, John"]
    # Single-character Chinese surname + comma + given stays one author
    assert split_authors("周, 志华") == ["周, 志华"]
    # Brace-protected groups with CJK delimiters stay intact
    assert split_authors("{中国科学院、清华大学联合团队}、周志华") == [
        "{中国科学院、清华大学联合团队}",
        "周志华",
    ]


@pytest.mark.parametrize(
    ("raw", "family", "given", "collective"),
    [
        ("周志华", "周", ["志华"], False),
        ("张三", "张", ["三"], False),
        ("欧阳修", "欧阳", ["修"], False),
        ("司马迁", "司马", ["迁"], False),
        ("上官婉儿", "上官", ["婉儿"], False),
        ("诸葛亮", "诸葛", ["亮"], False),
        ("东方朔", "东方", ["朔"], False),
        ("南宫适", "南宫", ["适"], False),
        ("慕容复", "慕容", ["复"], False),
        ("夏侯惇", "夏侯", ["惇"], False),
        ("皇甫谧", "皇甫", ["谧"], False),
        ("尉迟恭", "尉迟", ["恭"], False),
        ("中国科学院自动化研究所", "中国科学院自动化研究所", [], True),
    ],
)
def test_parse_author_cjk_names_and_compound_surnames(
    raw: str, family: str, given: list[str], collective: bool
) -> None:
    parsed = parse_author(raw)
    assert parsed.family == family
    assert parsed.given == given
    assert parsed.is_collective is collective


def test_same_person_and_author_checks_cjk() -> None:
    assert same_person("周志华", "周志华")
    assert same_person("周 志华", "周志华")
    assert same_person("周, 志华", "周志华")
    assert same_person("欧阳修", "欧阳, 修")
    # 1-char CJK given name is a full given name, NOT a Western initial!
    assert not same_person("张明", "张明华")
    assert not same_person("周志华", "周志明")
    assert not same_person("欧阳修", "欧阳明")
    assert not same_person("周志华", "李志华")

    # Chinese "等" behaves like "et al." / "others"
    res = author_checks("周志华、张三、等", ["周志华", "张三", "李四"], lang="zh")
    assert res["state"] == "matched"
    assert res["issues"] == []

    res_glued = author_checks("周志华、张三等", ["周志华", "张三", "李四"], lang="zh")
    assert res_glued["state"] == "matched"
    assert res_glued["issues"] == []


def test_cjk_title_normalization_and_word_difference() -> None:
    # Full-width punctuation and PDF line-wrap spaces between CJK ideographs normalize cleanly
    assert (
        normalize_title("《基于深度学习的 医学图像分割方法研究》")
        == normalize_title("基于深度学习的医学图像分割方法研究")
    )
    assert (
        normalize_title("基于 Transformer 的 1,000 类图像识别研究")
        == "基于 transformer 的 1000 类图像识别研究"
    )

    assert title_word_difference(
        normalize_title("基于深度学习的医学图像分割方法研究"),
        normalize_title("基于深度学习的医学图像分割方法研究"),
    ) == ("same", [])

    # Benign phrasing difference -> minor
    kind_minor, diffs_minor = title_word_difference(
        normalize_title("基于深度学习的医学图像分割方法研究"),
        normalize_title("基于深度学习的医学图像分类方法研究"),
    )
    assert kind_minor == "minor"
    assert diffs_minor

    # Chinese polarity/negation/number flip -> critical
    for left, right in (
        ("基于无监督深度学习的图像识别研究", "基于有监督深度学习的图像识别研究"),
        ("基于GPT-4的医学知识图谱构建研究", "基于GPT-3的医学知识图谱构建研究"),
        ("不基于注意力的多模态融合方法研究", "基于注意力的多模态融合方法研究"),
    ):
        kind_crit, _ = title_word_difference(normalize_title(left), normalize_title(right))
        assert kind_crit == "critical"


def test_cjk_paper_chimera_stays_medium_risk() -> None:
    # Whitespace-free Chinese title (>= 8 CJK chars) MUST count as distinctive so fake authors escalate!
    entry = {
        "ID": "zh_chimera",
        "ENTRYTYPE": "article",
        "title": "基于深度残差网络的大规模医学图像识别研究",
        "author": "张三、李四",
        "year": "2024",
    }
    api_data = {
        "title": "基于深度残差网络的大规模医学图像识别研究",
        "authors": ["周志华", "欧阳修"],
        "year": "2024",
    }
    compared = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=100, lang="zh")
    assert compared["checks"]["title"]["state"] == "matched"
    assert compared["checks"]["authors"]["state"] == "mismatch"
    assert assess_risk(compared, lang="zh")["level"] == "medium"


@pytest.mark.parametrize(
    ("cited_title", "source_title", "difference"),
    [
        (
            "基于有监督学习的遥感图像分析方法研究",
            "基于半监督学习的遥感图像分析方法研究",
            ("有监督", "半监督"),
        ),
        (
            "基於全監督學習的遙測影像分類方法研究",
            "基於弱監督學習的遙測影像分類方法研究",
            ("全監督", "弱監督"),
        ),
        (
            "新藥對高血壓患者長期預後有顯著影響",
            "新藥對高血壓患者長期預後無顯著影響",
            ("無",),
        ),
    ],
)
def test_cjk_scientific_title_conflicts_raise_risk(
    cited_title: str, source_title: str, difference: tuple[str, ...]
) -> None:
    kind, words = title_word_difference(normalize_title(cited_title), normalize_title(source_title))
    assert kind == "critical"
    assert all(word in words for word in difference)

    compared = compare_entry(
        {"ID": "cjk", "title": cited_title, "author": "周志华", "year": "2024"},
        api_data={"title": source_title, "authors": ["周志华"], "year": "2024"},
        source="crossref",
        match_score=99,
        lang="zh",
    )
    assert compared["checks"]["title"]["state"] == "mismatch"
    assert assess_risk(compared, lang="zh")["level"] == "medium"


def test_hangul_kana_and_four_char_japanese_names() -> None:
    # Korean Hangul
    kor = parse_author("김철수")
    assert kor.family == "김"
    assert kor.given == ["철수"]
    assert kor.is_collective is False
    assert same_person("김철수", "김 철수")

    kor_comp = parse_author("남궁민수")
    assert kor_comp.family == "남궁"
    assert kor_comp.given == ["민수"]

    # Japanese 4-char Kanji must NOT blind-split 1+3 into ("山", ["田太郎"])
    jp4 = parse_author("山田太郎")
    assert jp4.family != "山"
    assert jp4.given != ["田太郎"]
    assert jp4.is_collective is False

    # Space-separated Japanese Kanji & Kana
    jp_spaced = parse_author("山田 太郎")
    assert jp_spaced.family == "山田"
    assert jp_spaced.given == ["太郎"]
    assert same_person("山田 太郎", "山田太郎")
    res = author_checks("山田 太郎", ["山田太郎"], lang="en")
    assert res["state"] == "matched"

    # Kanji surname + Hiragana given name
    jp_kana = parse_author("山田はなこ")
    assert jp_kana.family == "山田"
    assert jp_kana.given == ["はなこ"]
    assert jp_kana.is_collective is False

    # Pure Kana with space
    kana_spaced = parse_author("やまだ たろう")
    assert kana_spaced.family == "やまだ"
    assert kana_spaced.given == ["たろう"]
