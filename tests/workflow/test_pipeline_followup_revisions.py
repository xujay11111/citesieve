"""Offline tests for pipeline concurrency, context propagation, follow-up, and revisions."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from citeguard import sources
from citeguard.workflow.followup import PERSISTENT_CONSTRAINTS, review_reference
from citeguard.workflow.pipeline import verify_entries, verify_reference
from citeguard.workflow.revisions import build_revision_changes, version_patch


def test_tiered_concurrent_propagates_runtime_and_early_stops_on_neurips() -> None:
    """Tier 1 propagates Runtime to worker threads and early-stops on canonical NeurIPS OK match."""
    seen_runtimes: list[sources.Runtime | None] = []
    tier2_called: list[str] = []

    def fake_crossref(title: str, **_kw: Any) -> list[dict[str, Any]]:
        seen_runtimes.append(sources.current_runtime())
        return [
            {
                "source": "crossref",
                "title": "Attention Is All You Need",
                "authors": ["Ashish Vaswani", "Noam Shazeer"],
                "year": "2017",
                "venue": "Advances in Neural Information Processing Systems",
                "doi": "10.5555/3295222.3295349",
                "url": "https://papers.nips.cc/paper/7181",
            }
        ]

    def fake_empty_t1(*_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        seen_runtimes.append(sources.current_runtime())
        return []

    def fail_if_t2(name: str):
        def _inner(*_a: Any, **_kw: Any) -> list[dict[str, Any]]:
            tier2_called.append(name)
            return []

        return _inner

    entry = {
        "ID": "vaswani2017",
        "ENTRYTYPE": "inproceedings",
        "title": "Attention Is All You Need",
        "author": "Ashish Vaswani and Noam Shazeer",
        "booktitle": "NeurIPS",
        "year": "2017",
    }

    active_rt = sources.Runtime(email="researcher@example.edu", openalex_key="oa-secret")
    with (
        patch.object(sources, "search_crossref_title", side_effect=fake_crossref),
        patch.object(sources, "search_openalex_title", side_effect=fake_empty_t1),
        patch.object(sources, "search_arxiv_candidates", side_effect=fake_empty_t1),
        patch.object(sources, "search_openreview", side_effect=fake_empty_t1),
        patch.object(sources, "search_datacite_title", side_effect=fail_if_t2("datacite")),
        patch.object(sources, "search_acl_anthology", side_effect=fail_if_t2("acl")),
        patch.object(sources, "search_dblp", side_effect=fail_if_t2("dblp")),
        patch.object(sources, "search_semantic_scholar", side_effect=fail_if_t2("s2")),
    ):
        with sources.use_runtime(active_rt):
            result = verify_reference(entry, lang="en")

    # Active Runtime propagated into every Tier 1 worker thread!
    assert len(seen_runtimes) == 4
    assert all(rt is active_rt for rt in seen_runtimes)
    # Canonical NeurIPS match produced OK and early-stopped BEFORE Tier 2!
    assert result["status"] == "OK"
    assert result["hallucination_risk"]["level"] == "none"
    assert tier2_called == []


def test_tier2_fallback_and_cancellation() -> None:
    tier2_hits: list[str] = []

    def fake_dblp(title: str, **_kw: Any) -> list[dict[str, Any]]:
        tier2_hits.append("dblp")
        return [
            {
                "source": "dblp",
                "title": "Exact DBLP Paper",
                "authors": ["Ada Lovelace"],
                "year": "2023",
                "venue": "ICML",
                "url": "https://dblp.org/rec/conf/icml/Lovelace23",
            }
        ]

    entry = {
        "ID": "lovelace2023",
        "ENTRYTYPE": "inproceedings",
        "title": "Exact DBLP Paper",
        "author": "Ada Lovelace",
        "booktitle": "ICML",
        "year": "2023",
    }

    with (
        patch.object(sources, "search_crossref_title", return_value=[]),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_dblp", side_effect=fake_dblp),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
    ):
        res = verify_reference(entry, lang="en")
    assert res["status"] == "OK"
    assert res["source"] == "dblp"
    assert tier2_hits == ["dblp"]

    # Cancelled callback prevents searching tiers
    with patch.object(sources, "search_crossref_title") as mocked_cr:
        verify_reference(entry, cancelled=lambda: True, lang="en")
        mocked_cr.assert_not_called()


def test_verify_entries_preserves_order_and_isolates_errors() -> None:
    entries = [
        {"ID": "k1", "ENTRYTYPE": "article", "title": "Paper One", "author": "A One", "year": "2021"},
        {"ID": "k2", "ENTRYTYPE": "article", "title": "Paper Two", "author": "B Two", "year": "2022"},
    ]

    def fake_verify(entry: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        if entry["ID"] == "k2":
            raise RuntimeError("boom")
        return {
            "key": entry["ID"],
            "status": "OK",
            "bib_title": entry["title"],
            "hallucination_risk": {"level": "none", "label": "Clean", "reasons": []},
        }

    with patch("citeguard.workflow.pipeline.verify_reference", side_effect=fake_verify):
        results = verify_entries(entries, max_workers=2, lang="en")
    assert [r["key"] for r in results] == ["k1", "k2"]
    assert results[0]["status"] == "OK"
    assert results[1]["status"] == "UNVERIFIED"


def test_followup_does_not_skip_misc_entries_and_keeps_persistent_constraints() -> None:
    """@misc entries (arXiv BibTeX exports) MUST NOT be skipped in expanded follow-up search."""
    entry = {
        "ID": "arxivmisc2024",
        "ENTRYTYPE": "misc",
        "title": "FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision",
        "author": "Jay Shah and Ganesh Bikshandi and Tri Dao",
        "year": "2024",
    }
    initial = {
        "key": "arxivmisc2024",
        "status": "NOT_FOUND",
        "bib_title": entry["title"],
        "bib_authors": entry["author"],
        "bib_year": "2024",
        "api_data": None,
        "checks": {
            "title": {"state": "unverified", "input_value": entry["title"], "source_value": None},
            "authors": {"state": "unverified", "input_value": entry["author"], "source_value": None},
            "year": {"state": "unverified", "input_value": "2024", "source_value": None},
        },
        "issues": ["Not found"],
        "issue_details": [{"code": "SOURCE_NOT_FOUND", "field": "existence", "severity": "error", "message": "Not found"}],
        "evidence_id": "job1:arxivmisc2024",
    }

    expanded_called = False

    def fake_crossref_expanded(title: str, rows: int = 10) -> list[dict[str, Any]]:
        nonlocal expanded_called
        expanded_called = True
        return [
            {
                "source": "crossref",
                "title": entry["title"],
                "authors": ["Jay Shah", "Ganesh Bikshandi", "Tri Dao"],
                "year": "2024",
                "venue": "Advances in Neural Information Processing Systems",
                "doi": "10.5555/flash3.2024",
                "url": "https://doi.org/10.5555/flash3.2024",
            }
        ]

    with (
        patch.object(sources, "search_crossref_title", side_effect=fake_crossref_expanded),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_dblp", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
    ):
        updated = review_reference(entry, initial, lang="en")

    assert expanded_called is True
    assert updated["follow_up"]["completed"] is True
    assert updated["follow_up"]["outcome"] == "SUPPORTED"
    # Initial status remains intact!
    assert updated["status"] == "NOT_FOUND"

    # Persistent constraint (CANDIDATE_AMBIGUOUS) cannot be cleared by a subsequent lookup!
    assert "CANDIDATE_AMBIGUOUS" in PERSISTENT_CONSTRAINTS
    ambiguous_initial = {
        **initial,
        "follow_up_constraints": {
            "issue_codes": ["CANDIDATE_AMBIGUOUS"],
            "candidate_identities": [["doi", "10.1/a"], ["doi", "10.1/b"]],
        },
    }
    with (
        patch.object(sources, "search_crossref_title", side_effect=fake_crossref_expanded),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_dblp", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
    ):
        constrained = review_reference(entry, ambiguous_initial, lang="en")
    assert constrained["follow_up"]["outcome"] != "SUPPORTED"
    assert "CANDIDATE_AMBIGUOUS" in constrained["follow_up"]["remaining_issue_codes"]


def test_version_patch_retains_canonical_entrytype_venue_and_pages() -> None:
    """version_patch MUST preserve/backfill ENTRYTYPE, booktitle/journal, pages, volume, doi."""
    conf_option = {
        "option_id": "option-1",
        "blocked_reasons": [],
        "authors_complete_in_record": True,
        "issue_codes": [],
        "fields": {
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani and Noam Shazeer",
            "year": "2017",
            "doi": "10.5555/3295222.3295349",
            "venue": "Advances in Neural Information Processing Systems",
        },
        "record": {
            "entry_type": "proceedings-article",
            "volume": "30",
            "pages": "5998--6008",
            "publisher": "Curran Associates, Inc.",
        },
    }
    patch_conf = version_patch(conf_option)
    assert patch_conf["ENTRYTYPE"] == "inproceedings"
    assert patch_conf["booktitle"] == "Advances in Neural Information Processing Systems"
    assert patch_conf["volume"] == "30"
    assert patch_conf["pages"] == "5998--6008"
    assert patch_conf["doi"] == "10.5555/3295222.3295349"

    journal_option = {
        "option_id": "option-2",
        "blocked_reasons": [],
        "authors_complete_in_record": True,
        "issue_codes": [],
        "fields": {
            "title": "Deep learning",
            "author": "Yann LeCun and Yoshua Bengio and Geoffrey Hinton",
            "year": "2015",
            "doi": "10.1038/nature14539",
            "venue": "Nature",
        },
        "record": {"entry_type": "journal-article", "volume": "521", "number": "7553", "pages": "436--444"},
    }
    patch_journal = version_patch(journal_option)
    assert patch_journal["ENTRYTYPE"] == "article"
    assert patch_journal["journal"] == "Nature"
    assert patch_journal["volume"] == "521"
    assert patch_journal["number"] == "7553"
    assert patch_journal["pages"] == "436--444"

    # Unversioned arXiv eprint still refused as edition choice
    with pytest.raises(ValueError, match="explicit arXiv version"):
        version_patch(
            {
                "blocked_reasons": [],
                "authors_complete_in_record": True,
                "issue_codes": [],
                "fields": {
                    "title": "Preprint",
                    "author": "Alice Smith",
                    "year": "2024",
                    "eprint": "2401.12345",
                },
            }
        )

    # Explicit field revision works cleanly via build_revision_changes
    entries = [
        {
            "ID": "vaswani2017",
            "ENTRYTYPE": "misc",
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani and Noam Shazeer",
            "year": "2016",
        }
    ]
    report = {"run": {"selected_input": "refs.bib"}, "references": [], "diagnostics": []}
    revised, changes = build_revision_changes(
        entries,
        report,
        [
            {"key": "vaswani2017", "field": "year", "to": "2017"},
            {"key": "vaswani2017", "field": "booktitle", "to": "NeurIPS"},
            {"key": "vaswani2017", "field": "ENTRYTYPE", "to": "inproceedings"},
        ],
        lang="en",
    )
    assert revised[0]["year"] == "2017"
    assert revised[0]["booktitle"] == "NeurIPS"
    assert revised[0]["ENTRYTYPE"] == "inproceedings"
    assert len(changes) == 3


@pytest.mark.parametrize(
    "url,entry_type",
    [
        ("https://huggingface.co/openai/whisper-large-v3", "article"),
        ("https://docs.livekit.io/agents/overview/", "article"),
        ("https://github.com/modelcontextprotocol/servers", "article"),
        ("https://openai.com/blog/introducing-realtime-api", "article"),
        ("https://www.alibabacloud.com/help/en/model-studio/realtime-api", "article"),
        ("https://modelcontextprotocol.io/introduction", "article"),
        ("https://myproject.readthedocs.io/en/latest/", "misc"),
        ("https://example.org/project-page", "software"),
    ],
)
def test_non_paper_url_fast_path_skips_academic_waterfall_and_expanded_followup(
    url: str,
    entry_type: str,
) -> None:
    """Non-paper URL-only entries (no DOI/arXiv) MUST skip the 8-source academic waterfall in Pass 1 & Pass 2."""
    entry = {
        "ID": "webref01",
        "ENTRYTYPE": entry_type,
        "title": "Some Non-Paper Model or Docs Resource",
        "author": "Some Team",
        "year": "2025",
        "url": url,
    }

    academic_calls: list[str] = []

    def _forbid(name: str):
        def _fn(*_a: Any, **_kw: Any) -> list[dict[str, Any]]:
            academic_calls.append(name)
            return []

        return _fn

    web_calls = 0

    def _fake_webpage(_u: str) -> dict[str, Any] | None:
        nonlocal web_calls
        web_calls += 1
        return None  # Even when webpage lookup yields no_match, academic waterfall MUST NOT run!

    repo_calls = 0

    def _fake_repo(_u: str, **_kw: Any) -> list[dict[str, Any]]:
        nonlocal repo_calls
        repo_calls += 1
        return []

    with (
        patch.object(sources, "repository_records", side_effect=_fake_repo),
        patch.object(sources, "webpage_metadata", side_effect=_fake_webpage),
        patch.object(sources, "search_crossref_title", side_effect=_forbid("crossref")),
        patch.object(sources, "search_openalex_title", side_effect=_forbid("openalex")),
        patch.object(sources, "search_arxiv_candidates", side_effect=_forbid("arxiv")),
        patch.object(sources, "search_openreview", side_effect=_forbid("openreview")),
        patch.object(sources, "search_datacite_title", side_effect=_forbid("datacite")),
        patch.object(sources, "search_acl_anthology", side_effect=_forbid("acl")),
        patch.object(sources, "search_dblp", side_effect=_forbid("dblp")),
        patch.object(sources, "search_semantic_scholar", side_effect=_forbid("s2")),
    ):
        pass1 = verify_reference(entry, lang="en")
        assert academic_calls == []
        assert any(
            tr["source"] == "academic_title_search" and tr["outcome"] == "skipped"
            for tr in pass1["source_trace"]
        )
        calls_after_p1 = (web_calls, repo_calls)

        # Follow-up pass ALSO skips all 8 academic searches AND avoids redundant URL fetch!
        pass2 = review_reference(entry, pass1, lang="en")
        assert academic_calls == []
        assert (web_calls, repo_calls) == calls_after_p1
        assert any(
            tr["source"] == "expanded_title_search" and tr["outcome"] == "skipped"
            for tr in pass2["follow_up"]["source_trace"]
        )


def test_needs_follow_up_skips_already_fetched_non_paper_webpage() -> None:
    from citeguard.workflow.followup import needs_follow_up

    fetched_hf = {
        "key": "ref-027",
        "status": "ERROR",
        "source": "webpage",
        "api_data": {"title": "nvidia/nemotron · Hugging Face", "url": "https://huggingface.co/nvidia/nemotron"},
        "original_fields": {
            "ID": "ref-027",
            "ENTRYTYPE": "article",
            "title": "Nemotron ASR Model",
            "url": "https://huggingface.co/nvidia/nemotron",
        },
    }
    assert needs_follow_up(fetched_hf) is False

    fetched_help = {
        "key": "ref-053",
        "status": "WARNING",
        "source": "webpage",
        "api_data": {"title": "Realtime API Help", "url": "https://www.alibabacloud.com/help/en/doc"},
        "original_fields": {
            "ID": "ref-053",
            "ENTRYTYPE": "article",
            "title": "Alibaba Realtime Docs",
            "url": "https://www.alibabacloud.com/help/en/doc",
        },
    }
    assert needs_follow_up(fetched_help) is False

    # Normal paper without non-paper URL still requires follow-up
    normal_paper = {
        "key": "ref-099",
        "status": "WARNING",
        "source": "crossref",
        "api_data": {"title": "Some Academic Paper"},
        "original_fields": {"ID": "ref-099", "ENTRYTYPE": "article", "title": "Some Academic Paper"},
    }
    assert needs_follow_up(normal_paper) is True

    # Non-paper URL that was NOT fetched (api_data is None) still allows follow-up retry
    unfetched_hf = {**fetched_hf, "source": None, "api_data": None}
    assert needs_follow_up(unfetched_hf) is True
