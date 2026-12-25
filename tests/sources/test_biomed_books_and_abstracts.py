"""Offline tests for Europe PMC, Open Library books, abstract aggregation, and extended health checks."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from citesieve.core.compare.entry import compare_entry
from citesieve.core.risk import assess_risk
from citesieve.sources import abstracts as abstracts_mod
from citesieve.sources import arxiv as arxiv_mod
from citesieve.sources import biomed as biomed_mod
from citesieve.sources import books as books_mod
from citesieve.sources import cs as cs_mod
from citesieve.sources import health as health_mod
from citesieve.sources import registries as registries_mod
from citesieve.sources.abstracts import fetch_abstract_for_result
from citesieve.sources.arxiv import fetch_arxiv_metadata, search_arxiv_candidates
from citesieve.sources.biomed import fetch_europe_pmc_doi, fetch_pmid, search_europe_pmc
from citesieve.sources.books import search_openlibrary_books
from citesieve.sources.cs import search_openreview
from citesieve.sources.health import check_sources_health
from citesieve.sources.http import ApiRequestError
from citesieve.sources.registries import (
    fetch_crossref_doi,
    reconstruct_openalex_abstract,
    search_openalex_title,
    strip_jats_xml,
)
from citesieve.sources.runtime import Runtime, SourceCoordinator

# ── Europe PMC / PubMed tests ─────────────────────────────────────────────────


def test_europe_pmc_search_retraction_and_fetch_pmid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_params: list[dict[str, Any]] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        assert "www.ebi.ac.uk/europepmc/webservices/rest/search" in url
        p = dict(params or {})
        seen_params.append(p)
        q = p.get("query", "")
        if "EXT_ID:32678530" in q:
            return {
                "resultList": {
                    "result": [
                        {
                            "pmid": "32678530",
                            "pmcid": "PMC7383595",
                            "doi": "10.1056/NEJMoa2021436",
                            "title": "Dexamethasone in Hospitalized Patients with Covid-19.",
                            "authorList": {
                                "author": [
                                    {"collectiveName": "RECOVERY Collaborative Group"},
                                    {"fullName": "Peter Horby"},
                                ]
                            },
                            "pubYear": "2021",
                            "journalInfo": {
                                "volume": "384",
                                "issue": "8",
                                "journal": {"title": "New England Journal of Medicine"},
                            },
                            "pageInfo": "693-704",
                            "abstractText": "<p>In patients hospitalized with Covid-19, <i>dexamethasone</i> reduced 28-day mortality.</p>",
                            "isRetracted": "N",
                            "pubTypeList": {"pubType": ["Journal Article"]},
                        }
                    ]
                }
            }
        if "retracted" in q.lower():
            return {
                "resultList": {
                    "result": [
                        {
                            "pmid": "32450107",
                            "doi": "10.1016/S0140-6736(20)31180-6",
                            "title": "Hydroxychloroquine or chloroquine for COVID-19.",
                            "authorString": "Mehra MR, Desai SS",
                            "pubYear": "2020",
                            "journalTitle": "The Lancet",
                            "isRetracted": "Y",
                            "pubTypeList": {"pubType": ["Journal Article", "Retracted Publication"]},
                            "abstractText": "Retracted registry study.",
                        },
                        {
                            "pmid": "99999999",
                            "title": "Retracted via pubTypeList only.",
                            "authorString": "Doe J",
                            "pubYear": "2019",
                            "journalTitle": "BMJ",
                            "isRetracted": "N",
                            "pubTypeList": {"pubType": ["Retracted Publication"]},
                        },
                    ]
                }
            }
        return {"resultList": {"result": []}}

    monkeypatch.setattr(biomed_mod, "http_get", fake_http_get)

    rec = fetch_pmid("PMID:32678530")
    assert rec is not None
    assert rec["source"] == "europe_pmc"
    assert rec["title"] == "Dexamethasone in Hospitalized Patients with Covid-19"
    assert rec["authors"] == ["RECOVERY Collaborative Group", "Peter Horby"]
    assert rec["year"] == "2021"
    assert rec["venue"] == "New England Journal of Medicine"
    assert rec["volume"] == "384"
    assert rec["number"] == "8"
    assert rec["pages"] == "693-704"
    assert rec["pmid"] == "32678530"
    assert rec["pmcid"] == "PMC7383595"
    assert rec["retracted"] is False
    assert rec["abstract"] == "In patients hospitalized with Covid-19, dexamethasone reduced 28-day mortality."
    assert rec["url"] == "https://europepmc.org/article/MED/32678530"

    assert fetch_pmid("not-a-pmid") is None

    retracted_hits = search_europe_pmc("Retracted: Hydroxychloroquine AND COVID-19", limit=5)
    assert len(retracted_hits) == 2
    assert retracted_hits[0]["retracted"] is True
    assert retracted_hits[1]["retracted"] is True
    assert retracted_hits[0]["authors"] == ["Mehra MR", "Desai SS"]
    # Colon and uppercase Lucene operator AND sanitized cleanly
    assert ":" not in seen_params[-1]["query"].removeprefix("TITLE:")


def test_europe_pmc_medline_initials_match_bibliography(monkeypatch: pytest.MonkeyPatch) -> None:
    item = {
        "pmid": "13295397",
        "doi": "10.1172/jci103282",
        "title": (
            "A new method for measuring airway resistance in man using a body plethysmograph: "
            "values in normal subjects and in patients with respiratory disease."
        ),
        "authorList": {
            "author": [
                {
                    "fullName": "DUBOIS AB",
                    "lastName": "DUBOIS",
                    "firstName": "A B",
                    "initials": "AB",
                },
                {
                    "fullName": "BOTELHO SY",
                    "lastName": "BOTELHO",
                    "firstName": "S Y",
                    "initials": "SY",
                },
                {
                    "fullName": "COMROE JH Jr",
                    "lastName": "COMROE",
                    "firstName": "J H",
                    "initials": "JH",
                },
            ]
        },
        "pubYear": "1956",
        "journalTitle": "The Journal of clinical investigation",
    }
    monkeypatch.setattr(
        biomed_mod, "http_get", lambda *args, **kwargs: {"resultList": {"result": [item]}}
    )
    rec = fetch_pmid("13295397")
    assert rec is not None
    assert rec["authors"] == ["A B DUBOIS", "S Y BOTELHO", "J H COMROE Jr"]
    entry = {
        "ID": "dubois1956",
        "ENTRYTYPE": "article",
        "title": item["title"].rstrip("."),
        "author": "A. B. DuBois and S. Y. Botelho and J. H. Comroe",
        "year": "1956",
        "journal": "Journal of Clinical Investigation",
    }
    result = compare_entry(entry, api_data=rec, source="europe_pmc", match_score=100)
    assert result["checks"]["authors"]["state"] == "matched"
    assert result["status"] == "OK"
    assert assess_risk(result)["level"] == "none"

    for wrong_author in ("A. C. DuBois", "A. B. Smith"):
        incorrect = dict(entry, author=f"{wrong_author} and S. Y. Botelho and J. H. Comroe")
        result = compare_entry(incorrect, api_data=rec, source="europe_pmc", match_score=100)
        assert result["checks"]["authors"]["state"] == "mismatch"
        assert "AUTHOR_MISMATCH" in {issue["code"] for issue in result["issue_details"]}


def test_europe_pmc_structured_name_fallbacks_and_suffixes() -> None:
    item = {
        "authorList": {
            "author": [
                {"collectiveName": "Study Group", "fullName": "Alternate name"},
                {"fullName": "Smith J", "firstName": "John", "lastName": "Smith"},
                {"fullName": "Jones II", "firstName": "I I", "lastName": "Jones", "initials": "II"},
                {"firstName": "John", "lastName": "Smith", "suffix": "Sr."},
                {"fullName": "Jane Doe"},
                {"lastName": "Example"},
            ]
        }
    }
    assert biomed_mod._extract_authors(item) == [
        "Study Group",
        "John Smith",
        "I I Jones",
        "John Smith Sr.",
        "Jane Doe",
        "Example",
    ]


# ── Open Library books tests ──────────────────────────────────────────────────


def test_openlibrary_books_isbn_and_title_search(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_params: list[dict[str, Any]] = []
    seen_kwargs: list[dict[str, Any]] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        assert url == "https://openlibrary.org/search.json"
        p = dict(params or {})
        seen_params.append(p)
        seen_kwargs.append(dict(kwargs))
        return {
            "docs": [
                {
                    "key": "/works/OL45804W",
                    "title": "The Art and Science of Negotiation",
                    "author_name": ["Howard Raiffa"],
                    "first_publish_year": 1982,
                    "publisher": ["Belknap Press of Harvard University Press", "Harvard University Press"],
                    "isbn": ["0674048121", "9780674048126"],
                }
            ]
        }

    monkeypatch.setattr(books_mod, "http_get", fake_http_get)

    isbn_hits = search_openlibrary_books("", isbn="978-0-674-04812-6", limit=3)
    assert len(isbn_hits) == 1
    assert seen_params[-1]["isbn"] == "9780674048126"
    assert seen_kwargs[-1]["timeout"] == 6.0
    assert seen_kwargs[-1]["retries"] == 1
    assert "title" not in seen_params[-1]
    assert isbn_hits[0]["source"] == "openlibrary"
    assert isbn_hits[0]["entry_type"] == "book"
    assert isbn_hits[0]["title"] == "The Art and Science of Negotiation"
    assert isbn_hits[0]["authors"] == ["Howard Raiffa"]
    assert isbn_hits[0]["year"] == "1982"
    assert isbn_hits[0]["publisher"] == "Belknap Press of Harvard University Press"
    assert isbn_hits[0]["url"] == "https://openlibrary.org/works/OL45804W"
    assert isbn_hits[0]["isbn"] == "0674048121"

    title_hits = search_openlibrary_books(
        "The Art and Science of Negotiation",
        author="Howard Raiffa",
        limit=5,
    )
    assert len(title_hits) == 1
    assert seen_params[-1]["title"] == "The Art and Science of Negotiation"
    assert seen_params[-1]["author"] == "Howard Raiffa"

    assert search_openlibrary_books("") == []


# ── Abstract extraction & aggregator tests ───────────────────────────────────


def test_crossref_jats_stripping_and_openalex_inverted_index_reconstruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jats = (
        "<jats:title>Abstract</jats:title>"
        "<jats:p>We study <jats:italic>large-scale</jats:italic> transformers &amp; scaling laws.</jats:p>"
    )
    assert strip_jats_xml(jats) == "We study large-scale transformers & scaling laws."

    inverted = {
        "Attention": [0],
        "is": [1],
        "all": [2],
        "you": [3],
        "need": [4],
        "for": [5],
        "sequence": [6],
        "modeling.": [7],
        "bad": ["not-int", -1, True],
    }
    assert reconstruct_openalex_abstract(inverted) == "Attention is all you need for sequence modeling."
    assert reconstruct_openalex_abstract(None) == ""

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        if "crossref" in url:
            return {
                "status": "ok",
                "message": {
                    "title": ["Scaling Study"],
                    "author": [{"given": "Ada", "family": "Lovelace"}],
                    "issued": {"date-parts": [[2024]]},
                    "DOI": "10.1000/scaling",
                    "abstract": jats,
                },
            }
        return {
            "results": [
                {
                    "id": "https://openalex.org/W999",
                    "title": "Attention Is All You Need",
                    "authorships": [{"author": {"display_name": "Ashish Vaswani"}}],
                    "publication_year": 2017,
                    "doi": "https://doi.org/10.48550/arXiv.1706.03762",
                    "is_retracted": False,
                    "abstract_inverted_index": inverted,
                }
            ]
        }

    monkeypatch.setattr(registries_mod, "http_get", fake_http_get)

    cr = fetch_crossref_doi("10.1000/scaling")
    assert cr is not None
    assert cr["abstract"] == "We study large-scale transformers & scaling laws."

    oa = search_openalex_title("Attention Is All You Need")
    assert len(oa) == 1
    assert oa[0]["abstract"] == "Attention is all you need for sequence modeling."


def test_arxiv_preserves_atom_summary_as_abstract(monkeypatch: pytest.MonkeyPatch) -> None:
    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/1706.03762v7</id>
        <published>2017-06-12T17:57:34Z</published>
        <updated>2023-08-02T00:41:18Z</updated>
        <title>Attention Is All You Need</title>
        <summary>  The dominant sequence   transduction models are based on complex
        recurrent or convolutional neural networks. </summary>
        <author><name>Ashish Vaswani</name></author>
      </entry>
    </feed>"""

    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", lambda url, **kw: (atom_xml, url))

    rec = fetch_arxiv_metadata("1706.03762")
    assert rec is not None
    assert (
        rec["abstract"]
        == "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks."
    )

    cands = search_arxiv_candidates("Attention Is All You Need")
    assert len(cands) == 1
    assert cands[0]["abstract"] == rec["abstract"]


def test_fetch_abstract_for_result_cascade(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Embedded abstract in api_data -> zero network calls
    def forbid(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Should not hit network when abstract is already embedded")

    monkeypatch.setattr(abstracts_mod, "fetch_arxiv_metadata", forbid)
    monkeypatch.setattr(abstracts_mod, "fetch_europe_pmc_doi", forbid)
    monkeypatch.setattr(abstracts_mod, "fetch_openalex_doi", forbid)
    monkeypatch.setattr(abstracts_mod, "fetch_semantic_scholar_paper", forbid)
    monkeypatch.setattr(abstracts_mod, "fetch_crossref_doi", forbid)
    monkeypatch.setattr(abstracts_mod, "search_europe_pmc", forbid)
    monkeypatch.setattr(abstracts_mod, "search_openalex_title", forbid)
    monkeypatch.setattr(abstracts_mod, "search_semantic_scholar", forbid)
    monkeypatch.setattr(abstracts_mod, "search_openreview", forbid)
    monkeypatch.setattr(abstracts_mod, "search_arxiv_candidates", forbid)

    direct = fetch_abstract_for_result(
        {
            "source": "crossref",
            "api_data": {
                "source": "crossref",
                "url": "https://doi.org/10.1000/abc",
                "abstract": "Already embedded abstract text.",
            },
        }
    )
    assert direct == {
        "abstract": "Already embedded abstract text.",
        "source": "crossref",
        "url": "https://doi.org/10.1000/abc",
        "available": True,
    }

    nested = fetch_abstract_for_result(
        {
            "api_data": {
                "source": "openalex",
                "url": "https://openalex.org/W1",
                "extra": {"abstract": "Nested extra abstract."},
            }
        }
    )
    assert nested["available"] is True
    assert nested["abstract"] == "Nested extra abstract."

    # 2. Missing abstract + arXiv ID -> fetches from arXiv
    monkeypatch.setattr(
        abstracts_mod,
        "fetch_arxiv_metadata",
        lambda aid: {
            "source": "arxiv",
            "url": f"https://arxiv.org/abs/{aid}",
            "abstract": "Abstract fetched from arXiv Atom API.",
        },
    )
    from_arxiv = fetch_abstract_for_result(
        {"api_data": {"arxiv_id": "2401.12345", "title": "Some arXiv Paper"}}
    )
    assert from_arxiv["available"] is True
    assert from_arxiv["source"] == "arxiv"
    assert from_arxiv["abstract"] == "Abstract fetched from arXiv Atom API."

    # 3. DOI fallback: Europe PMC fails -> OpenAlex succeeds
    monkeypatch.setattr(
        abstracts_mod,
        "fetch_europe_pmc_doi",
        lambda doi: (_ for _ in ()).throw(ApiRequestError("timeout")),
    )
    monkeypatch.setattr(
        abstracts_mod,
        "fetch_openalex_doi",
        lambda doi: {
            "source": "openalex",
            "url": "https://openalex.org/W42",
            "abstract": "OpenAlex reconstructed abstract via DOI.",
        },
    )
    monkeypatch.setattr(abstracts_mod, "fetch_semantic_scholar_paper", lambda pid: None)
    monkeypatch.setattr(abstracts_mod, "fetch_crossref_doi", lambda doi: None)
    from_doi = fetch_abstract_for_result(
        {"bib_doi": "10.1000/xyz", "api_data": {"doi": "10.1000/xyz"}}
    )
    assert from_doi["available"] is True
    assert from_doi["source"] == "openalex"
    assert from_doi["abstract"] == "OpenAlex reconstructed abstract via DOI."

    # 4. Title fallback rejects low-similarity hits and returns available=False
    monkeypatch.setattr(abstracts_mod, "fetch_openalex_doi", lambda doi: None)
    monkeypatch.setattr(abstracts_mod, "fetch_crossref_doi", lambda doi: None)
    monkeypatch.setattr(abstracts_mod, "search_semantic_scholar", lambda title, limit=3: [])
    monkeypatch.setattr(abstracts_mod, "search_openreview", lambda title, limit=3: [])
    monkeypatch.setattr(
        abstracts_mod,
        "search_europe_pmc",
        lambda title, limit=3: [
            {"source": "europe_pmc", "title": "Completely Unrelated Biology Paper", "abstract": "Wrong"}
        ],
    )
    monkeypatch.setattr(
        abstracts_mod,
        "search_openalex_title",
        lambda title, rows=3: [],
    )
    monkeypatch.setattr(
        abstracts_mod,
        "search_arxiv_candidates",
        lambda title, max_results=3: [
            {
                "source": "arxiv_title",
                "title": "Exact Target Transformer Architecture With Completely Different Subtitle",
                "abstract": "Low similarity title should be rejected.",
                "url": "https://arxiv.org/abs/2401.00001",
            }
        ],
    )
    missing = fetch_abstract_for_result({"bib_title": "Exact Target Transformer Architecture"})
    assert missing == {"abstract": "", "source": "", "url": "", "available": False}

    # 5. arXiv title fallback succeeds when normalized similarity >= 92 (even if OpenAlex 429s)
    monkeypatch.setattr(
        abstracts_mod,
        "search_openalex_title",
        lambda title, rows=3: (_ for _ in ()).throw(ApiRequestError("HTTP 429")),
    )
    monkeypatch.setattr(
        abstracts_mod,
        "search_arxiv_candidates",
        lambda title, max_results=3: [
            {
                "source": "arxiv_title",
                "title": "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena",
                "abstract": "Evaluating large language model based chat assistants is challenging.",
                "url": "https://arxiv.org/abs/2306.05685v4",
            }
        ],
    )
    from_arxiv_title = fetch_abstract_for_result(
        {"bib_title": "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena"}
    )
    assert from_arxiv_title == {
        "abstract": "Evaluating large language model based chat assistants is challenging.",
        "source": "arxiv_title",
        "url": "https://arxiv.org/abs/2306.05685v4",
        "available": True,
    }


def test_openreview_v2_and_v1_preserve_abstract(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        if "api2.openreview.net" in url:
            if "Direct Preference" in (params or {}).get("term", ""):
                return {
                    "notes": [
                        {
                            "id": "dpo2023",
                            "forum": "dpo2023",
                            "content": {
                                "title": {"value": "Direct Preference Optimization"},
                                "authors": {"value": ["Rafael Rafailov"]},
                                "venue": {"value": "NeurIPS 2023"},
                                "abstract": {"value": "  We derive a closed-form\n  preference loss. "},
                            },
                        }
                    ]
                }
            return {"notes": []}
        return {
            "notes": [
                {
                    "id": "vit2021",
                    "forum": "vit2021",
                    "content": {
                        "title": "An Image is Worth 16x16 Words",
                        "authors": ["Alexey Dosovitskiy"],
                        "venue": "ICLR 2021",
                        "abstract": "A pure transformer applied directly to sequences of image patches.",
                    },
                }
            ]
        }

    monkeypatch.setattr(cs_mod, "http_get", fake_http_get)

    v2_hits = search_openreview("Direct Preference Optimization")
    assert len(v2_hits) == 1
    assert v2_hits[0]["abstract"] == "We derive a closed-form preference loss."

    v1_hits = search_openreview("An Image is Worth 16x16 Words")
    assert len(v1_hits) == 1
    assert v1_hits[0]["openreview_api"] == "v1"
    assert v1_hits[0]["abstract"] == "A pure transformer applied directly to sequences of image patches."


# ── Extended health & coordinator concurrency tests ──────────────────────────


def test_coordinator_concurrency_and_health_probes_with_grobid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    coord = SourceCoordinator()
    assert coord.concurrency_for("www.ebi.ac.uk") == 4
    assert coord.concurrency_for("openlibrary.org") == 4

    seen_urls: list[str] = []

    class _FakeProbeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 5.0) -> Any:
            seen_urls.append(req.full_url)

            class _Resp:
                status = 200

                def geturl(self) -> str:
                    return req.full_url

                def read(self, amt: int = -1) -> bytes:
                    if "/api/isalive" in req.full_url:
                        return b"true"
                    return json.dumps({"ok": True}).encode("utf-8")

                def __enter__(self) -> _Resp:
                    return self

                def __exit__(self, *args: Any) -> None:
                    return None

            return _Resp()

    monkeypatch.setattr(health_mod, "build_opener", lambda **kwargs: _FakeProbeOpener())
    monkeypatch.delenv("CITESIEVE_GROBID_URL", raising=False)

    rt = Runtime(cache_dir=tmp_path)
    report = check_sources_health(
        timeout=2.0,
        runtime=rt,
        probe=True,
        grobid_url="http://127.0.0.1:8070",
    )
    assert report["grobid_configured"] is True
    assert report["sources"]["europe_pmc"]["reachable"] is True
    assert report["sources"]["openlibrary"]["reachable"] is True
    assert report["sources"]["grobid"]["reachable"] is True
    assert report["sources"]["grobid"]["status"] == "ok"
    assert any(u == "http://127.0.0.1:8070/api/isalive" for u in seen_urls)
    assert any("www.ebi.ac.uk/europepmc/webservices/rest/search" in u for u in seen_urls)
    assert any("openlibrary.org/search.json" in u for u in seen_urls)

    # Cloud metadata link-local GROBID URL MUST be blocked without hitting network
    seen_urls.clear()
    blocked_report = check_sources_health(
        timeout=2.0,
        runtime=rt,
        probe=True,
        grobid_url="http://169.254.169.254:8070",
    )
    assert blocked_report["sources"]["grobid"]["reachable"] is False
    assert blocked_report["sources"]["grobid"]["status"] == "unreachable"
    assert "Blocked" in blocked_report["sources"]["grobid"]["error"]
    assert not any("169.254.169.254" in u for u in seen_urls)

    # Unconfigured GROBID reports not_configured without network
    unconf = check_sources_health(timeout=0.0, runtime=rt, probe=False, grobid_url="")
    assert unconf["grobid_configured"] is False
    assert unconf["sources"]["grobid"]["status"] == "not_configured"


def test_europe_pmc_doi_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        biomed_mod,
        "http_get",
        lambda url, params=None, **kw: {
            "resultList": {
                "result": [
                    {
                        "pmid": "123456",
                        "doi": "10.1038/s41586-021-03819-2",
                        "title": "Highly accurate protein structure prediction with AlphaFold.",
                        "authorString": "Jumper J, Evans R",
                        "pubYear": "2021",
                        "journalTitle": "Nature",
                        "abstractText": "Proteins are essential to life.",
                    }
                ]
            }
        },
    )
    rec = fetch_europe_pmc_doi("10.1038/s41586-021-03819-2")
    assert rec is not None
    assert rec["title"] == "Highly accurate protein structure prediction with AlphaFold"
    assert rec["abstract"] == "Proteins are essential to life."


# ── Europe PMC commentCorrectionList & AND Fallback, OpenLibrary ISBN->Title, & Concurrent Abstracts ──


def test_europe_pmc_comment_corrections_and_unquoted_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queries_seen: list[str] = []

    def fake_epmc_get(url: str, params: dict[str, Any] | None = None, **kw: Any) -> Any:
        q = str((params or {}).get("query") or "")
        queries_seen.append(q)
        if q.startswith('TITLE:"'):
            return {"resultList": {"result": []}}
        return {
            "resultList": {
                "result": [
                    {
                        "pmid": "40000001",
                        "title": "Alpha Receptor Study With Corrections.",
                        "authorString": "Smith J",
                        "pubYear": "2022",
                        "journalTitle": "Lancet",
                        "isRetracted": "N",
                        "commentCorrectionList": {
                            "commentCorrection": [
                                {
                                    "id": "40000002",
                                    "type": "Retraction in",
                                    "reference": "Lancet. 2023;401:10",
                                },
                                {
                                    "id": "40000003",
                                    "type": "Expression of concern in",
                                    "reference": "Lancet. 2022;400:99",
                                },
                                {
                                    "id": "40000004",
                                    "type": "Erratum in",
                                    "reference": "Lancet. 2022;400:50",
                                },
                            ]
                        },
                    },
                    {
                        "pmid": "40000002",
                        "title": "Retraction of Alpha Receptor Study.",
                        "authorString": "Editors",
                        "pubYear": "2023",
                        "journalTitle": "Lancet",
                        "isRetracted": "N",
                        "commentCorrectionList": {
                            "commentCorrection": [
                                {
                                    "id": "40000001",
                                    "type": "Retraction of",
                                    "reference": "Lancet. 2022;400:1",
                                }
                            ]
                        },
                    },
                ]
            }
        }

    monkeypatch.setattr(biomed_mod, "http_get", fake_epmc_get)
    hits = search_europe_pmc("Alpha Receptor Study With Typo", limit=5)
    assert len(queries_seen) == 2
    assert queries_seen[0].startswith('TITLE:"')
    assert queries_seen[1] == "TITLE:(Alpha AND Receptor AND Study AND Typo)"
    assert len(hits) == 2

    retracted_paper, retraction_notice = hits
    assert retracted_paper["retracted"] is True
    assert "Retraction in" in retracted_paper["retraction_notice"]
    assert retracted_paper["expression_of_concern"] == ["Expression of concern in: Lancet. 2022;400:99"]
    assert retracted_paper["erratum_notices"] == ["Erratum in: Lancet. 2022;400:50"]

    assert retraction_notice["retracted"] is False
    assert retraction_notice["is_retraction_notice"] is True


def test_openlibrary_isbn_falls_back_to_title_when_isbn_misses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    def fake_ol_get(url: str, params: dict[str, Any] | None = None, **kw: Any) -> Any:
        p = dict(params or {})
        seen.append(p)
        if "isbn" in p:
            return {"docs": []}
        return {
            "docs": [
                {
                    "key": "/works/OL99W",
                    "title": "Deep Learning Foundations",
                    "author_name": ["Ian Goodfellow"],
                    "first_publish_year": 2016,
                    "publisher": ["MIT Press"],
                }
            ]
        }

    monkeypatch.setattr(books_mod, "http_get", fake_ol_get)
    hits = search_openlibrary_books(
        "Deep Learning Foundations",
        author="Ian Goodfellow",
        isbn="978-0-000-00000-0",
    )
    assert len(seen) == 2
    assert seen[0]["isbn"] == "9780000000000"
    assert seen[1]["title"] == "Deep Learning Foundations"
    assert seen[1]["author"] == "Ian Goodfellow"
    assert len(hits) == 1
    assert hits[0]["title"] == "Deep Learning Foundations"


def test_abstracts_skips_checked_source_and_uses_s2_and_openreview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called_sources: list[str] = []

    def forbid_crossref(doi: str) -> Any:
        called_sources.append("crossref")
        raise AssertionError("Should skip already-checked Crossref source!")

    monkeypatch.setattr(abstracts_mod, "fetch_crossref_doi", forbid_crossref)
    monkeypatch.setattr(abstracts_mod, "fetch_europe_pmc_doi", lambda doi: (called_sources.append("epmc"), None)[1])
    monkeypatch.setattr(abstracts_mod, "fetch_openalex_doi", lambda doi: (called_sources.append("oa"), None)[1])
    monkeypatch.setattr(
        abstracts_mod,
        "fetch_semantic_scholar_paper",
        lambda pid: (
            called_sources.append("s2"),
            {
                "source": "semantic_scholar",
                "url": "https://www.semanticscholar.org/paper/p1",
                "abstract": "Abstract retrieved via Semantic Scholar DOI.",
            },
        )[1],
    )

    hit = fetch_abstract_for_result(
        {
            "source": "crossref",
            "bib_doi": "10.1000/no-crossref-abs",
            "api_data": {"source": "crossref", "doi": "10.1000/no-crossref-abs"},
        }
    )
    assert hit["available"] is True
    assert hit["source"] == "semantic_scholar"
    assert hit["abstract"] == "Abstract retrieved via Semantic Scholar DOI."
    assert "crossref" not in called_sources

    # OpenReview title fallback when other title sources miss
    monkeypatch.setattr(abstracts_mod, "search_europe_pmc", lambda q, limit=3: [])
    monkeypatch.setattr(abstracts_mod, "search_openalex_title", lambda q, rows=3: [])
    monkeypatch.setattr(abstracts_mod, "search_semantic_scholar", lambda q, limit=3: [])
    monkeypatch.setattr(
        abstracts_mod,
        "search_openreview",
        lambda q, limit=3: [
            {
                "source": "openreview_title",
                "title": "Direct Preference Optimization",
                "url": "https://openreview.net/forum?id=dpo",
                "abstract": "Abstract from OpenReview fallback.",
            }
        ],
    )
    monkeypatch.setattr(abstracts_mod, "search_arxiv_candidates", lambda q, max_results=3: [])
    or_hit = fetch_abstract_for_result({"bib_title": "Direct Preference Optimization"})
    assert or_hit == {
        "abstract": "Abstract from OpenReview fallback.",
        "source": "openreview_title",
        "url": "https://openreview.net/forum?id=dpo",
        "available": True,
    }
