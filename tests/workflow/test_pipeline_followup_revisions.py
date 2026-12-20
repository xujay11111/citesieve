"""Offline tests for pipeline concurrency, context propagation, follow-up, and revisions."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.workflow.followup import PERSISTENT_CONSTRAINTS, review_reference
from citesieve.workflow.pipeline import verify_entries, verify_reference
from citesieve.workflow.revisions import build_revision_changes, version_patch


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
    assert "tied_candidates" not in result
    assert tier2_called == []


@pytest.mark.parametrize("tier_two", ["skipped", "tied", "better"])
def test_tied_candidates_expose_only_distinct_final_top_matches(
    monkeypatch: pytest.MonkeyPatch, tier_two: str
) -> None:
    entry = {
        "ID": "peva",
        "ENTRYTYPE": "inproceedings",
        "title": "Whole-body conditioned egocentric video prediction",
        "author": "Yutong Bai and Danny Tran",
        "year": "2025",
        "booktitle": "NeurIPS",
    }
    common = {
        "title": "Whole-Body Conditioned Egocentric Video Prediction",
        "authors": ["Yutong Bai", "Danny Tran"],
        "year": "2025" if tier_two == "skipped" else "2024",
        "venue": "NeurIPS",
        "abstract": "Large metadata omitted from candidate summaries",
    }
    crossref = {
        **common,
        "source": "crossref",
        "doi": "10.52202/085713-5482",
        "url": "https://doi.org/10.52202/085713-5482",
    }
    openalex = {
        **crossref,
        "source": "openalex",
        "url": "https://openalex.org/W4415184884",
    }
    openreview = {
        **common,
        "source": "openreview_title",
        "url": "https://openreview.net/forum?id=XDTTwmjhAg",
    }
    lower_rank = {
        **openreview,
        "url": "https://openreview.net/forum?id=other",
        "venue": "arXiv",
    }
    rejected = {
        **openreview,
        "url": "https://openreview.net/forum?id=unrelated",
        "year": "1995",
        "authors": ["Unrelated Author"],
    }
    additional_match = {
        **common,
        "source": "dblp",
        "url": "https://dblp.org/rec/conf/nips/other",
        "year": "2025" if tier_two == "better" else common["year"],
    }
    for name in (
        "search_arxiv_candidates",
        "search_datacite_title",
        "search_acl_anthology",
        "search_semantic_scholar",
        "search_europe_pmc",
    ):
        monkeypatch.setattr(sources, name, lambda *args, **kwargs: [])
    monkeypatch.setattr(sources, "search_crossref_title", lambda *args: [crossref])
    monkeypatch.setattr(sources, "search_openalex_title", lambda *args: [openalex])
    monkeypatch.setattr(
        sources, "search_openreview", lambda *args: [openreview, lower_rank, rejected]
    )
    monkeypatch.setattr(sources, "search_dblp", lambda *args: [additional_match])

    result = verify_reference(entry, lang="en")
    codes = {detail["code"] for detail in result["issue_details"]}
    assert len(result["candidates"]) == (5 if tier_two == "skipped" else 6)
    assert result["candidates"][4]["selection"] == "rejected_year_author_conflict"
    if tier_two == "better":
        assert result["source"] == "dblp"
        assert "tied_candidates" not in result
        assert "CANDIDATE_AMBIGUOUS" not in codes
    else:
        assert "CANDIDATE_AMBIGUOUS" in codes
        expected = [crossref, openreview]
        if tier_two == "tied":
            expected.append(additional_match)
        fields = ("source", "title", "year", "venue", "doi", "url", "arxiv_id")
        assert result["tied_candidates"] == [
            {field: candidate.get(field) for field in fields} for candidate in expected
        ]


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

    with patch("citesieve.workflow.pipeline.verify_reference", side_effect=fake_verify):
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
    from citesieve.workflow.followup import needs_follow_up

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


def test_verify_entries_batch_prefetches_arxiv_once_skipping_per_entry_calls() -> None:
    """verify_entries calls fetch_arxiv_batch ONCE for all arXiv entries instead of N individual calls."""
    entries = [
        {
            "ID": f"arx{i}",
            "ENTRYTYPE": "misc",
            "title": f"ArXiv Batch Paper {i}",
            "author": f"Author {i}",
            "year": "2024",
            "eprint": f"2401.0000{i}",
            "archiveprefix": "arXiv",
        }
        for i in range(1, 5)
    ]
    batch_map = {
        f"2401.0000{i}": {
            "source": "arxiv",
            "title": f"ArXiv Batch Paper {i}",
            "authors": [f"Author {i}"],
            "year": "2024",
            "arxiv_id": f"2401.0000{i}v1",
            "url": f"https://arxiv.org/abs/2401.0000{i}v1",
        }
        for i in range(1, 5)
    }

    batch_calls: list[list[str]] = []

    def fake_batch(ids: list[str], **_kw: Any) -> dict[str, dict[str, Any]]:
        batch_calls.append(list(ids))
        return batch_map

    with (
        patch.object(sources, "fetch_arxiv_batch", side_effect=fake_batch),
        patch.object(sources, "fetch_arxiv_metadata") as mocked_single,
    ):
        results = verify_entries(entries, max_workers=4, lang="en")

    assert len(batch_calls) == 1
    assert batch_calls[0] == ["2401.00001", "2401.00002", "2401.00003", "2401.00004"]
    mocked_single.assert_not_called()
    assert len(results) == 4
    assert all(r["status"] == "OK" for r in results)


def test_needs_follow_up_skips_benign_authors_incomplete_and_keeps_real_discrepancies() -> None:
    """Matched papers with only benign et al./preprint-drift warnings skip Pass 2; real discrepancies do not."""
    from citesieve.workflow.followup import needs_follow_up

    # End-to-end Pass 1 result for a matched arXiv paper with truncated author list (AUTHORS_INCOMPLETE)
    entry = {
        "ID": "xu2026deepseek",
        "ENTRYTYPE": "misc",
        "title": "DeepSeek-R1: Incentivizing Reasoning Capability in LLMs via Reinforcement Learning",
        "author": "Daya Guo and Dejian Yang",
        "year": "2025",
        "eprint": "2501.12948",
        "archiveprefix": "arXiv",
    }
    arxiv_rec = {
        "source": "arxiv",
        "title": "DeepSeek-R1: Incentivizing Reasoning Capability in LLMs via Reinforcement Learning",
        "authors": ["Daya Guo", "Dejian Yang", "Haowei Zhang", "Junxiao Song", "Ruoyu Zhang"],
        "year": "2025",
        "arxiv_id": "2501.12948v1",
        "url": "https://arxiv.org/abs/2501.12948v1",
    }
    with (
        patch.object(sources, "fetch_arxiv_metadata", return_value=arxiv_rec),
        patch.object(sources, "arxiv_history_metadata", return_value=[]),
    ):
        pass1 = verify_reference(entry, lang="en")
    assert pass1["status"] == "WARNING"
    assert pass1["checks"]["title"]["state"] == "matched"
    assert pass1["hallucination_risk"]["level"] == "low"
    assert needs_follow_up(pass1) is False

    # Other benign warning combinations on matched papers also skip Pass 2
    benign_combo = {
        "key": "combo2025",
        "status": "WARNING",
        "source": "crossref",
        "api_data": {"title": "Matched Paper", "year": "2025"},
        "checks": {
            "title": {"state": "matched"},
            "year": {"state": "needs_review", "benign_preprint_year_drift": True},
        },
        "hallucination_risk": {"level": "low", "reasons": []},
        "issue_details": [
            {"code": "AUTHORS_INCOMPLETE", "field": "authors"},
            {"code": "AUTHOR_INITIAL_VARIANT", "field": "authors"},
            {"code": "AUTHOR_ORDER_VARIANT", "field": "authors"},
            {"code": "SOURCE_AUTHOR_ENTRY_MISSING", "field": "authors"},
            {"code": "VENUE_DIFFERENCE", "field": "venue"},
            {"code": "YEAR_DIFFERENCE", "field": "year", "benign_preprint_year_drift": True},
        ],
    }
    assert needs_follow_up(benign_combo) is False

    # Real discrepancies MUST still trigger Pass 2
    non_benign_year = {
        **benign_combo,
        "checks": {"title": {"state": "matched"}, "year": {"state": "needs_review"}},
        "issue_details": [{"code": "YEAR_DIFFERENCE", "field": "year"}],
    }
    assert needs_follow_up(non_benign_year) is True

    minor_title = {
        **benign_combo,
        "checks": {"title": {"state": "needs_review"}},
        "issue_details": [{"code": "TITLE_MINOR_DIFFERENCE", "field": "title"}],
    }
    assert needs_follow_up(minor_title) is True

    author_mismatch = {
        **benign_combo,
        "status": "ERROR",
        "hallucination_risk": {"level": "medium", "reasons": []},
        "issue_details": [{"code": "AUTHOR_MISMATCH", "field": "authors"}],
    }
    assert needs_follow_up(author_mismatch) is True

    assert needs_follow_up({"key": "nf", "status": "NOT_FOUND", "hallucination_risk": {"level": "high"}}) is True
    assert needs_follow_up({"key": "unv", "status": "UNVERIFIED", "hallucination_risk": {"level": "unknown"}}) is True

    secondary_conflict = {
        **benign_combo,
        "arxiv_comparison": {"status": "ERROR", "issue_details": [{"code": "TITLE_MISMATCH"}]},
    }
    assert needs_follow_up(secondary_conflict) is True


def test_collect_followup_sources_runs_expanded_queries_concurrently_with_deterministic_order() -> None:
    """Expanded follow-up title queries run concurrently with Runtime propagation and deterministic output order."""
    import threading
    import time

    from citesieve.workflow.followup import _collect_followup_sources

    entry = {
        "ID": "conc2025",
        "ENTRYTYPE": "article",
        "title": "Concurrent Follow-up Verification Under Load",
        "author": "Alice Researcher and Bob Scientist",
        "year": "2025",
    }
    initial = {"key": "conc2025", "status": "NOT_FOUND", "issue_details": []}

    active_count = 0
    peak_concurrent = 0
    seen_runtimes: list[sources.Runtime | None] = []
    lock = threading.Lock()

    def make_search(src_name: str, delay_s: float) -> Any:
        def _fn(*_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
            nonlocal active_count, peak_concurrent
            with lock:
                active_count += 1
                peak_concurrent = max(peak_concurrent, active_count)
                seen_runtimes.append(sources.current_runtime())
            try:
                time.sleep(delay_s)
                return [
                    {
                        "title": f"Concurrent Follow-up Verification Under Load ({src_name})",
                        "authors": ["Alice Researcher"],
                        "year": "2025",
                    }
                ]
            finally:
                with lock:
                    active_count -= 1

        return _fn

    rt = sources.Runtime(cache_dir=None)
    with (
        sources.use_runtime(rt),
        patch.object(sources, "search_crossref_title", side_effect=make_search("crossref", 0.06)),
        patch.object(sources, "search_openalex_title", side_effect=make_search("openalex", 0.05)),
        patch.object(sources, "search_datacite_title", side_effect=make_search("datacite", 0.04)),
        patch.object(sources, "search_arxiv_candidates", side_effect=make_search("arxiv", 0.03)),
        patch.object(sources, "search_openreview", side_effect=make_search("openreview", 0.02)),
        patch.object(sources, "search_dblp", side_effect=make_search("dblp", 0.015)),
        patch.object(sources, "search_acl_anthology", side_effect=make_search("acl_anthology", 0.01)),
        patch.object(sources, "search_semantic_scholar", side_effect=make_search("semantic_scholar", 0.005)),
    ):
        records, trace = _collect_followup_sources(entry, initial, cancelled=lambda: False, lang="en")

    assert peak_concurrent >= 2
    assert len(seen_runtimes) == 8
    assert all(seen is rt for seen in seen_runtimes)

    expected_trace_sources = [
        "crossref_expanded_title",
        "openalex_expanded_title",
        "datacite_expanded_title",
        "arxiv_expanded_title",
        "openreview_expanded_title",
        "dblp_expanded_title",
        "acl_expanded_title",
        "semantic_scholar_expanded_title",
    ]
    assert [t["source"] for t in trace] == expected_trace_sources
    assert [r["source"] for r in records] == [
        "crossref",
        "openalex",
        "datacite",
        "arxiv",
        "openreview",
        "dblp",
        "acl_anthology",
        "semantic_scholar",
    ]


@pytest.mark.parametrize(
    ("case", "selected", "issue"),
    [
        ("false_neighbor", False, "TITLE_CANDIDATE_IDENTITY_CONFLICT"),
        ("unrelated_same_title", False, "TITLE_CANDIDATE_IDENTITY_CONFLICT"),
        ("canonical_fallback", True, None),
        ("matched_doi", True, "AUTHOR_MISMATCH"),
        ("matched_doi_via_title", True, "AUTHOR_MISMATCH"),
        ("formal_preprint", True, "YEAR_DIFFERENCE"),
        ("nearby_preprint", True, "AUTHOR_MISMATCH"),
        ("alternate_date", True, "AUTHOR_MISMATCH"),
        ("partially_fabricated_authors", True, "AUTHOR_MISMATCH"),
        ("antonym", True, "TITLE_MISMATCH"),
    ],
)
def test_title_candidate_identity_requires_date_and_author_support(
    monkeypatch: pytest.MonkeyPatch, case: str, selected: bool, issue: str | None
) -> None:
    entry = {
        "ID": "sfm",
        "ENTRYTYPE": "inproceedings",
        "title": "Structure-from-motion revisited",
        "author": "Johannes Lutz Schönberger and Jan-Michael Frahm",
        "year": "2016",
    }
    arxiv_candidate = {
        "source": "arxiv_title",
        "title": "Global Structure-from-Motion Revisited",
        "authors": ["Linfei Pan", "Dániel Baráth", "Marc Pollefeys", "Johannes L. Schönberger"],
        "year": "2024",
        "arxiv_id": "2407.20219v2",
        "url": "https://arxiv.org/abs/2407.20219v2",
    }
    candidate = {**arxiv_candidate}
    if case == "unrelated_same_title":
        candidate["title"] = entry["title"]
        candidate["authors"] = candidate["authors"][:-1]
    elif case in {"matched_doi", "matched_doi_via_title"}:
        candidate.update(source="crossref", doi="10.1234/example")
        entry["doi"] = candidate["doi"]
    elif case == "formal_preprint":
        candidate.update(
            title=entry["title"],
            authors=["Johannes L. Schönberger", "Jan-Michael Frahm"],
            year="2015",
            venue="arXiv",
        )
        entry["booktitle"] = "CVPR"
    elif case == "nearby_preprint":
        candidate["year"] = "2015"
    elif case == "alternate_date":
        candidate["publication_dates"] = {"published-online": "2016-02-01", "updated": "2024"}
    elif case == "partially_fabricated_authors":
        candidate["year"] = "2016"
    elif case == "antonym":
        entry.update(title="Deep Residual Learning without Supervision", year="2016")
        candidate.update(
            title="Deep Residual Learning with Supervision",
            year="2016",
            authors=["Johannes L. Schönberger", "Jan-Michael Frahm"],
        )

    for name in (
        "search_crossref_title", "search_openalex_title", "search_openreview",
        "search_datacite_title", "search_acl_anthology", "search_dblp",
        "search_semantic_scholar", "search_europe_pmc", "arxiv_history_metadata",
    ):
        monkeypatch.setattr(sources, name, lambda *args, **kwargs: [])
    monkeypatch.setattr(sources, "search_arxiv_candidates", lambda *args, **kwargs: [candidate])
    if case == "matched_doi":
        monkeypatch.setattr(sources, "fetch_crossref_doi", lambda doi: candidate)
    elif case == "matched_doi_via_title":
        monkeypatch.setattr(sources, "fetch_crossref_doi", lambda doi: None)
        monkeypatch.setattr(sources, "fetch_datacite_doi", lambda doi: None)
        monkeypatch.setattr(sources, "search_arxiv_candidates", lambda *args, **kwargs: [])
        monkeypatch.setattr(sources, "search_crossref_title", lambda *args, **kwargs: [candidate])
    if case == "canonical_fallback":
        canonical = {
            "source": "dblp",
            "title": entry["title"],
            "authors": ["Johannes Lutz Schönberger", "Jan-Michael Frahm"],
            "year": entry["year"],
        }
        monkeypatch.setattr(sources, "search_dblp", lambda *args, **kwargs: [canonical])

    result = verify_reference(entry, lang="en")
    assert bool(result["api_data"]) == selected, result
    if issue is not None:
        assert issue in {detail["code"] for detail in result["issue_details"]}
    if case == "canonical_fallback":
        assert result["source"] == "dblp"
    if case in {"false_neighbor", "unrelated_same_title", "canonical_fallback"}:
        discarded = result["candidates"][0]
        assert discarded["selection"] == "rejected_year_author_conflict"
        assert discarded["year"] == "2024"
        assert discarded["authors"] == candidate["authors"]
    if case == "false_neighbor":
        followup = review_reference(entry, result, lang="en")["follow_up"]
        assert followup["outcome"] == "NEEDS_REVIEW"
        assert followup["field_support"] == {}
        assert followup["citation_options"] == []
        [evidence] = followup["evidence"]
        assert evidence["selection"] == "rejected_year_author_conflict"
