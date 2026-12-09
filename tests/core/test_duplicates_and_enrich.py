"""Unit and integration tests for duplicate detection, venue display, and BibTeX enrichment."""

from __future__ import annotations

import pytest

import citeguard.core as core
from citeguard.core.compare.venues import canonical_venue_display
from citeguard.core.duplicates import find_duplicate_entries
from citeguard.core.enrich import plan_enrichment_changes
from citeguard.project.bib_patch import build_bib_patch


def test_find_duplicate_entries_by_doi_arxiv_and_title_author() -> None:
    entries = [
        # Pair 1: DOI duplicate (entry 2 is richer with publisher DOI + pages + venue)
        {
            "ID": "vaswani_short",
            "ENTRYTYPE": "misc",
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani",
            "year": "2017",
            "doi": "https://doi.org/10.48550/arXiv.1706.03762",
        },
        {
            "ID": "vaswani_full",
            "ENTRYTYPE": "inproceedings",
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani and Noam Shazeer",
            "booktitle": "NeurIPS",
            "pages": "5998--6008",
            "year": "2017",
            "doi": "10.48550/arXiv.1706.03762",
        },
        # Pair 2: Versionless arXiv ID duplicate (v1 vs v2)
        {
            "ID": "lora_v1",
            "ENTRYTYPE": "misc",
            "title": "LoRA: Low-Rank Adaptation of Large Language Models",
            "author": "Edward J. Hu",
            "eprint": "2106.09685v1",
            "archiveprefix": "arXiv",
            "year": "2021",
        },
        {
            "ID": "lora_v2",
            "ENTRYTYPE": "inproceedings",
            "title": "LoRA: Low-Rank Adaptation of Large Language Models",
            "author": "Edward J. Hu and Yelong Shen",
            "booktitle": "ICLR",
            "eprint": "2106.09685v2",
            "archiveprefix": "arXiv",
            "year": "2022",
        },
        # Pair 3: Title + author/year duplicate (including CJK!)
        {
            "ID": "zh_a",
            "ENTRYTYPE": "article",
            "title": "基于深度残差网络的大规模医学图像识别研究",
            "author": "周志华",
            "year": "2024",
        },
        {
            "ID": "zh_b",
            "ENTRYTYPE": "article",
            "title": "《基于深度残差网络的大规模医学图像识别研究》",
            "author": "周志华、欧阳修",
            "journal": "计算机学报",
            "year": "2024",
        },
        # Non-duplicate generic short title (must NOT be grouped even with same year!)
        {"ID": "short1", "ENTRYTYPE": "misc", "title": "Deep Learning", "author": "Alice Smith", "year": "2020"},
        {"ID": "short2", "ENTRYTYPE": "misc", "title": "Deep Learning", "author": "Bob Jones", "year": "2020"},
        # @xdata template must be ignored
        {"ID": "tmpl", "ENTRYTYPE": "xdata", "doi": "10.48550/arXiv.1706.03762"},
    ]

    groups_zh = find_duplicate_entries(entries, lang="zh")
    groups_en = find_duplicate_entries(entries, lang="en")
    assert len(groups_zh) == 3
    assert len(groups_en) == 3

    by_basis = {g["match_basis"]: g for g in groups_zh}
    assert set(by_basis["doi"]["keys"]) == {"vaswani_short", "vaswani_full"}
    assert by_basis["doi"]["canonical_key"] == "vaswani_full"

    assert set(by_basis["arxiv"]["keys"]) == {"lora_v1", "lora_v2"}
    assert by_basis["arxiv"]["canonical_key"] == "lora_v2"

    assert set(by_basis["title_author"]["keys"]) == {"zh_a", "zh_b"}
    assert by_basis["title_author"]["canonical_key"] == "zh_b"


def test_find_duplicate_entries_uses_matched_result_doi() -> None:
    entries = [
        {"ID": "p_preprint", "ENTRYTYPE": "misc", "title": "Paper A Preprint Title", "author": "Alice Smith", "year": "2023"},
        {"ID": "p_published", "ENTRYTYPE": "inproceedings", "title": "Paper A Published Camera Ready", "author": "Alice Smith", "year": "2024", "doi": "10.1000/same-paper"},
    ]
    results = [
        {
            "key": "p_preprint",
            "status": "OK",
            "checks": {"title": {"state": "matched"}},
            "api_data": {"doi": "10.1000/same-paper", "title": "Paper A Preprint Title"},
        }
    ]
    groups = find_duplicate_entries(entries, results, lang="en")
    assert len(groups) == 1
    assert groups[0]["match_basis"] == "doi"
    assert groups[0]["canonical_key"] == "p_published"


@pytest.mark.parametrize(
    ("venue", "style", "expected"),
    [
        ("Advances in Neural Information Processing Systems", "short", "NeurIPS"),
        ("NeurIPS", "full", "Advances in Neural Information Processing Systems"),
        ("NeurIPS", "preserve", "NeurIPS"),
        ("2023 IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR)", "short", "CVPR"),
        ("CVPR", "full", "IEEE/CVF Conference on Computer Vision and Pattern Recognition"),
        ("The New England Journal of Medicine", "short", "NEJM"),
        ("NEJM", "full", "The New England Journal of Medicine"),
        ("Physical Review Letters", "short", "PRL"),
        ("PRL", "full", "Physical Review Letters"),
        ("Proceedings of the 61st Annual Meeting of the Association for Computational Linguistics", "short", "ACL"),
        ("Unknown Regional Workshop", "short", "Unknown Regional Workshop"),
    ],
)
def test_canonical_venue_display(venue: str, style: str, expected: str) -> None:
    assert canonical_venue_display(venue, style=style) == expected


def test_plan_enrichment_changes_safe_additive_and_bib_patch_compatible() -> None:
    raw_bib = (
        "@inproceedings{he2016,\n"
        "  title = {Deep Residual Learning for Image Recognition},\n"
        "  author = {Kaiming He and Xiangyu Zhang},\n"
        "  booktitle = {Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition},\n"
        "  year = {2016}\n"
        "}\n\n"
        "@article{retracted2020,\n"
        "  title = {Retracted Example Study},\n"
        "  author = {Alice Fake},\n"
        "  year = {2020}\n"
        "}\n\n"
        "@article{chimera2024,\n"
        "  title = {Deep Residual Learning for Image Recognition},\n"
        "  author = {Fake One and Fake Two},\n"
        "  year = {2016}\n"
        "}\n"
    )
    entries = [
        {
            "ID": "he2016",
            "ENTRYTYPE": "inproceedings",
            "title": "Deep Residual Learning for Image Recognition",
            "author": "Kaiming He and Xiangyu Zhang",
            "booktitle": "Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition",
            "year": "2016",
        },
        {
            "ID": "retracted2020",
            "ENTRYTYPE": "article",
            "title": "Retracted Example Study",
            "author": "Alice Fake",
            "year": "2020",
        },
        {
            "ID": "chimera2024",
            "ENTRYTYPE": "article",
            "title": "Deep Residual Learning for Image Recognition",
            "author": "Fake One and Fake Two",
            "year": "2016",
        },
    ]
    results = [
        {
            "key": "he2016",
            "status": "OK",
            "retracted": False,
            "source": "crossref",
            "evidence_id": "ev-he",
            "hallucination_risk": {"level": "none", "label": "Clean", "reasons": []},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "matched"}},
            "api_data": {
                "source": "crossref",
                "title": "Deep Residual Learning for Image Recognition",
                "authors": ["Kaiming He", "Xiangyu Zhang"],
                "year": "2016",
                "doi": "10.1109/CVPR.2016.90",
                "arxiv_id": "1512.03385",
                "pages": "770--778",
                "publisher": "IEEE",
                "venue": "IEEE/CVF Conference on Computer Vision and Pattern Recognition",
                "url": "https://doi.org/10.1109/CVPR.2016.90",
            },
        },
        {
            "key": "retracted2020",
            "status": "ERROR",
            "retracted": True,
            "hallucination_risk": {"level": "high", "label": "High", "reasons": ["retracted"]},
            "checks": {"title": {"state": "matched"}},
            "api_data": {"doi": "10.1000/ret", "pages": "1--5"},
        },
        {
            "key": "chimera2024",
            "status": "ERROR",
            "retracted": False,
            "hallucination_risk": {"level": "medium", "label": "Medium", "reasons": ["author mismatch"]},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "mismatch"}},
            "api_data": {"doi": "10.1109/CVPR.2016.90", "pages": "770--778"},
        },
    ]

    # Mode 1: venue_style="preserve" adds missing fields only, never overwrites booktitle
    changes_preserve = plan_enrichment_changes(entries, results, venue_style="preserve", lang="en")
    assert {c["key"] for c in changes_preserve} == {"he2016"}
    fields_preserve = {c["field"]: c["to"] for c in changes_preserve}
    assert fields_preserve == {
        "doi": "10.1109/CVPR.2016.90",
        "eprint": "1512.03385",
        "archiveprefix": "arXiv",
        "pages": "770--778",
        "publisher": "IEEE",
    }
    assert "booktitle" not in fields_preserve

    # Mode 2: venue_style="short" also normalizes booktitle -> "CVPR"
    changes_short = plan_enrichment_changes(entries, results, venue_style="short", lang="zh")
    fields_short = {c["field"]: c["to"] for c in changes_short}
    assert fields_short["booktitle"] == "CVPR"
    assert all(isinstance(c["fields"], dict) and c["field"] in c["fields"] for c in changes_short)

    # Directly pass into project.bib_patch.build_bib_patch with zero skipped hunks!
    patch = build_bib_patch(raw_bib, changes_short)
    assert patch["skipped"] == []
    assert len(patch["hunks"]) == len(changes_short)
    assert "booktitle = {CVPR}" in patch["patched_bib"]
    assert "doi = {10.1109/CVPR.2016.90}" in patch["patched_bib"]
    assert "eprint = {1512.03385}" in patch["patched_bib"]
    assert "archiveprefix = {arXiv}" in patch["patched_bib"]
    assert "pages = {770--778}" in patch["patched_bib"]


def test_core_reexports_new_sprint_symbols() -> None:
    assert hasattr(core, "find_duplicate_entries")
    assert hasattr(core, "plan_enrichment_changes")
    assert hasattr(core, "canonical_venue_display")
