"""Unit and integration tests for duplicate detection, venue display, and BibTeX enrichment."""

from __future__ import annotations

import pytest

import citesieve.core as core
from citesieve.core.compare.venues import canonical_venue_display
from citesieve.core.duplicates import find_duplicate_entries
from citesieve.core.enrich import plan_enrichment_changes
from citesieve.project.bib_patch import build_bib_patch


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


def test_find_duplicate_entries_does_not_cluster_distinct_versions_or_numbers() -> None:
    entries = [
        # Distinct model/dataset versions with >94% token_sort_ratio (real arXiv 2612.13614v1 case)
        {
            "ID": "bardsai_base",
            "ENTRYTYPE": "misc",
            "title": "eu-pii-anonimization-multilang",
            "author": "BardsAI",
            "year": "2025",
        },
        {
            "ID": "bardsai_v1",
            "ENTRYTYPE": "misc",
            "title": "eu-pii-anonimization-multilang-v1",
            "author": "BardsAI",
            "year": "2025",
        },
        {
            "ID": "bardsai_v3",
            "ENTRYTYPE": "misc",
            "title": "eu-pii-anonimization-multilang-v3",
            "author": "BardsAI",
            "year": "2025",
        },
        # Explicit version token differences (v1 vs v2, v1a vs v1b)
        {
            "ID": "ds_v1",
            "ENTRYTYPE": "misc",
            "title": "Open Multilingual Entity Dataset v1",
            "author": "Jane Doe",
            "year": "2024",
        },
        {
            "ID": "ds_v2",
            "ENTRYTYPE": "misc",
            "title": "Open Multilingual Entity Dataset v2",
            "author": "Jane Doe",
            "year": "2024",
        },
        {
            "ID": "ds_v1a",
            "ENTRYTYPE": "misc",
            "title": "Open Multilingual Entity Dataset v1a",
            "author": "Jane Doe",
            "year": "2024",
        },
        {
            "ID": "ds_v1b",
            "ENTRYTYPE": "misc",
            "title": "Open Multilingual Entity Dataset v1b",
            "author": "Jane Doe",
            "year": "2024",
        },
        # Distinct numbered parts (Arabic and Roman)
        {
            "ID": "part_1",
            "ENTRYTYPE": "article",
            "title": "Advances in Neural Information Retrieval Systems: Part 1",
            "author": "Alice Smith",
            "year": "2023",
        },
        {
            "ID": "part_2",
            "ENTRYTYPE": "article",
            "title": "Advances in Neural Information Retrieval Systems: Part 2",
            "author": "Alice Smith",
            "year": "2023",
        },
        {
            "ID": "roman_1",
            "ENTRYTYPE": "article",
            "title": "Foundations of Probabilistic Graphical Models: Part I",
            "author": "Bob Jones",
            "year": "2022",
        },
        {
            "ID": "roman_2",
            "ENTRYTYPE": "article",
            "title": "Foundations of Probabilistic Graphical Models: Part II",
            "author": "Bob Jones",
            "year": "2022",
        },
    ]
    assert find_duplicate_entries(entries, lang="en") == []


def test_find_duplicate_entries_still_clusters_equivalent_numbers_and_versions() -> None:
    entries = [
        # Structural Roman <-> Arabic equivalence ("Part I" == "Part 1")
        {
            "ID": "part_roman",
            "ENTRYTYPE": "article",
            "title": "Scalable Distributed Optimization Methods: Part I",
            "author": "Alice Smith",
            "year": "2024",
        },
        {
            "ID": "part_arabic",
            "ENTRYTYPE": "article",
            "title": "Scalable Distributed Optimization Methods: Part 1",
            "author": "Alice Smith",
            "journal": "JMLR",
            "year": "2024",
        },
        # Thousands-comma equivalence ("1,000" == "1000")
        {
            "ID": "k_comma",
            "ENTRYTYPE": "inproceedings",
            "title": "Training 1,000 Sparse Mixture Experts in Parallel",
            "author": "Wei Li",
            "year": "2025",
        },
        {
            "ID": "k_plain",
            "ENTRYTYPE": "inproceedings",
            "title": "Training 1000 Sparse Mixture Experts in Parallel",
            "author": "Wei Li",
            "booktitle": "ICML",
            "year": "2025",
        },
        # Case/separator equivalence on same explicit version ("-v3" == " V3")
        {
            "ID": "hf_v3_a",
            "ENTRYTYPE": "misc",
            "title": "eu-pii-anonimization-multilang-v3",
            "author": "BardsAI",
            "year": "2025",
        },
        {
            "ID": "hf_v3_b",
            "ENTRYTYPE": "misc",
            "title": "eu-pii-anonimization-multilang V3",
            "author": "BardsAI",
            "url": "https://huggingface.co/bardsai/eu-pii-anonimization-multilang-v3",
            "year": "2025",
        },
    ]
    groups = find_duplicate_entries(entries, lang="en")
    clustered = {frozenset(g["keys"]) for g in groups}
    assert clustered == {
        frozenset({"part_roman", "part_arabic"}),
        frozenset({"k_comma", "k_plain"}),
        frozenset({"hf_v3_a", "hf_v3_b"}),
    }


@pytest.mark.parametrize(
    ("entry_type", "api_venue"),
    [
        ("misc", "arXiv"),
        ("misc", "arXiv (Cornell University)"),
        ("misc", "arXiv preprint arXiv:2507.18546"),
        ("misc", "CoRR"),
        ("misc", "Hugging Face"),
        ("software", "GitHub"),
        ("software", "Zenodo"),
        ("online", "OSF"),
        ("online", "OSF Preprints"),
        ("webpage", "bioRxiv"),
        ("misc", "medRxiv"),
    ],
)
def test_plan_enrichment_skips_journal_for_preprint_and_hosting_platforms(
    entry_type: str,
    api_venue: str,
) -> None:
    entries = [
        {
            "ID": "item1",
            "ENTRYTYPE": entry_type,
            "title": "Example Preprint or Hosted Model Artifact",
            "author": "Jane Doe",
            "year": "2025",
        }
    ]
    results = [
        {
            "key": "item1",
            "status": "OK",
            "retracted": False,
            "source": "datacite",
            "evidence_id": "ev-1",
            "hallucination_risk": {"level": "none", "label": "Clean", "reasons": []},
            "checks": {"title": {"state": "matched"}},
            "api_data": {
                "source": "datacite",
                "title": "Example Preprint or Hosted Model Artifact",
                "authors": ["Jane Doe"],
                "year": "2025",
                "doi": "10.57967/hf/9999",
                "publisher": api_venue,
                "venue": api_venue,
            },
        }
    ]
    for style in ("preserve", "short", "full"):
        changes = plan_enrichment_changes(entries, results, venue_style=style, lang="en")
        added_fields = {c["field"]: c["to"] for c in changes}
        assert "journal" not in added_fields
        assert "booktitle" not in added_fields
        assert added_fields["doi"] == "10.57967/hf/9999"
        assert added_fields["publisher"] == api_venue


def test_plan_enrichment_arxiv_misc_normalizes_eprint_and_keeps_real_venue_backfill() -> None:
    entries = [
        # Real arXiv 2612.13614v1 case: @misc arXiv preprint gets clean versionless eprint + archiveprefix, NOT journal
        {
            "ID": "zaratiana2025gliner2",
            "ENTRYTYPE": "misc",
            "title": "GLiNER2: Unified Schema-Driven Information Extraction",
            "author": "Urchade Zaratiana",
            "year": "2025",
        },
        # Real arXiv 2612.13614v1 case: @misc Hugging Face model gets doi + publisher, NOT journal
        {
            "ID": "bardsaiv1",
            "ENTRYTYPE": "misc",
            "title": "eu-pii-anonimization-multilang",
            "author": "BardsAI",
            "year": "2025",
        },
        # Control: @misc matched to a genuine peer-reviewed journal STILL receives journal
        {
            "ID": "published_misc",
            "ENTRYTYPE": "misc",
            "title": "Deep Learning",
            "author": "Yann LeCun and Yoshua Bengio and Geoffrey Hinton",
            "year": "2015",
        },
    ]
    results = [
        {
            "key": "zaratiana2025gliner2",
            "status": "OK",
            "retracted": False,
            "source": "arxiv",
            "evidence_id": "ev-gliner2",
            "hallucination_risk": {"level": "none", "label": "Clean", "reasons": []},
            "checks": {"title": {"state": "matched"}},
            "api_data": {
                "source": "arxiv",
                "title": "GLiNER2: Unified Schema-Driven Information Extraction",
                "authors": ["Urchade Zaratiana"],
                "year": "2025",
                "arxiv_id": "2507.18546v2",
                "doi": "10.48550/arXiv.2507.18546",
                "venue": "arXiv",
                "url": "https://arxiv.org/abs/2507.18546v2",
            },
        },
        {
            "key": "bardsaiv1",
            "status": "OK",
            "retracted": False,
            "source": "datacite",
            "evidence_id": "ev-bards",
            "hallucination_risk": {"level": "none", "label": "Clean", "reasons": []},
            "checks": {"title": {"state": "matched"}},
            "api_data": {
                "source": "datacite",
                "title": "eu-pii-anonimization-multilang",
                "authors": ["BardsAI"],
                "year": "2025",
                "doi": "10.57967/hf/4321",
                "publisher": "Hugging Face",
                "venue": "Hugging Face",
                "url": "https://huggingface.co/bardsai/eu-pii-anonimization-multilang",
            },
        },
        {
            "key": "published_misc",
            "status": "OK",
            "retracted": False,
            "source": "crossref",
            "evidence_id": "ev-lecun",
            "hallucination_risk": {"level": "none", "label": "Clean", "reasons": []},
            "checks": {"title": {"state": "matched"}},
            "api_data": {
                "source": "crossref",
                "title": "Deep learning",
                "authors": ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"],
                "year": "2015",
                "doi": "10.1038/nature14539",
                "venue": "Nature",
                "pages": "436--444",
                "volume": "521",
            },
        },
    ]

    changes = plan_enrichment_changes(entries, results, venue_style="preserve", lang="en")
    by_key: dict[str, dict[str, str]] = {}
    for item in changes:
        by_key.setdefault(item["key"], {})[item["field"]] = item["to"]

    assert by_key["zaratiana2025gliner2"] == {
        "doi": "10.48550/arXiv.2507.18546",
        "eprint": "2507.18546",
        "archiveprefix": "arXiv",
    }
    assert "journal" not in by_key["zaratiana2025gliner2"]

    assert by_key["bardsaiv1"] == {
        "doi": "10.57967/hf/4321",
        "publisher": "Hugging Face",
    }
    assert "journal" not in by_key["bardsaiv1"]

    assert by_key["published_misc"]["journal"] == "Nature"
    assert by_key["published_misc"]["doi"] == "10.1038/nature14539"


def test_core_reexports_new_sprint_symbols() -> None:
    assert hasattr(core, "find_duplicate_entries")
    assert hasattr(core, "plan_enrichment_changes")
    assert hasattr(core, "canonical_venue_display")


def test_enrich_disqualifies_ambiguous_mismatched_and_unverified_id_writes() -> None:
    entries = [
        {"ID": "ambig", "ENTRYTYPE": "inproceedings", "title": "Shared Title Paper on Verification", "author": "Alice Smith", "year": "2024"},
        {"ID": "order_var", "ENTRYTYPE": "article", "title": "Order Variant Study on Graphs", "author": "Wei Li", "year": "2024"},
        {"ID": "title_minor", "ENTRYTYPE": "article", "title": "Deep Learning for Visual Analysis", "author": "Alice Smith", "year": "2024"},
        {"ID": "no_auth_title", "ENTRYTYPE": "article", "title": "Title Search With Missing Source Authors", "author": "Alice Smith", "year": "2024"},
    ]
    results = [
        {
            "key": "ambig",
            "status": "WARNING",
            "source": "crossref_title",
            "hallucination_risk": {"level": "low", "label": "Low", "reasons": []},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "matched"}},
            "issue_details": [{"code": "CANDIDATE_AMBIGUOUS", "severity": "warning"}],
            "api_data": {"doi": "10.1000/ambig", "venue": "NeurIPS", "pages": "1--10"},
        },
        {
            "key": "order_var",
            "status": "WARNING",
            "source": "crossref_title",
            "hallucination_risk": {"level": "low", "label": "Low", "reasons": []},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "needs_review"}},
            "issue_details": [{"code": "AUTHOR_ORDER_VARIANT", "severity": "warning"}],
            "api_data": {"doi": "10.1000/order", "pages": "1--5"},
        },
        {
            "key": "title_minor",
            "status": "WARNING",
            "source": "crossref_title",
            "hallucination_risk": {"level": "low", "label": "Low", "reasons": []},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "matched"}},
            "issue_details": [{"code": "TITLE_MINOR_DIFFERENCE", "severity": "warning"}],
            "api_data": {"doi": "10.1000/minor", "pages": "1--5"},
        },
        {
            "key": "no_auth_title",
            "status": "WARNING",
            "source": "crossref_title",
            "hallucination_risk": {"level": "low", "label": "Low", "reasons": []},
            "checks": {"title": {"state": "matched"}, "authors": {"state": "source_missing"}},
            "issue_details": [{"code": "SOURCE_AUTHORS_MISSING", "severity": "warning"}],
            "api_data": {"doi": "10.1000/unverified", "arxiv_id": "2401.12345", "pages": "1--5"},
        },
    ]
    changes = plan_enrichment_changes(entries, results, lang="en")
    keys = {c["key"] for c in changes}
    assert "ambig" not in keys
    assert "order_var" not in keys
    assert "title_minor" not in keys
    # For no_auth_title, doi and eprint MUST NOT be added without verified author or ID match
    no_auth_fields = {c["field"] for c in changes if c["key"] == "no_auth_title"}
    assert "doi" not in no_auth_fields
    assert "eprint" not in no_auth_fields


def test_duplicates_require_author_overlap_and_support_east_asian_swap() -> None:
    entries = [
        # Disjoint authors with same year & nearly identical title MUST NOT merge
        {
            "ID": "survey_a",
            "ENTRYTYPE": "article",
            "title": "A Comprehensive Survey on Large Language Models for Healthcare",
            "author": "Alice Smith",
            "year": "2024",
        },
        {
            "ID": "survey_b",
            "ENTRYTYPE": "article",
            "title": "A Comprehensive Survey on Large Language Models in Healthcare",
            "author": "Carlos Gomez",
            "year": "2024",
        },
        # East Asian order swap + preprint/published year drift MUST merge
        {
            "ID": "ea_preprint",
            "ENTRYTYPE": "misc",
            "title": "Efficient Sparse Attention Mechanisms for Long Sequence Modeling",
            "author": "Wei Li",
            "year": "2023",
        },
        {
            "ID": "ea_published",
            "ENTRYTYPE": "inproceedings",
            "title": "Efficient Sparse Attention Mechanisms for Long Sequence Modeling",
            "author": "Li Wei",
            "booktitle": "ICML",
            "year": "2024",
        },
        # Missing authors falls back to year equality
        {
            "ID": "noauth_1",
            "ENTRYTYPE": "misc",
            "title": "Benchmarking Foundation Models on Structured Scientific Reasoning",
            "year": "2025",
        },
        {
            "ID": "noauth_2",
            "ENTRYTYPE": "misc",
            "title": "Benchmarking Foundation Models on Structured Scientific Reasoning",
            "year": "2025",
            "url": "https://example.org/bench",
        },
    ]
    groups = find_duplicate_entries(entries, lang="en")
    clusters = {frozenset(g["keys"]) for g in groups}
    assert frozenset({"survey_a", "survey_b"}) not in clusters
    assert frozenset({"ea_preprint", "ea_published"}) in clusters
    assert frozenset({"noauth_1", "noauth_2"}) in clusters
