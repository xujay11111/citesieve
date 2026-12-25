"""Offline tests for Crossref, DataCite, OpenAlex, and arXiv adapters."""

from __future__ import annotations

import email.message
import io
import json
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from citesieve.sources import arxiv as arxiv_mod
from citesieve.sources import http as http_mod
from citesieve.sources.arxiv import (
    arxiv_history_metadata,
    build_arxiv_title_query,
    fetch_arxiv_batch,
    fetch_arxiv_metadata,
    search_arxiv_candidates,
)
from citesieve.sources.http import ApiRequestError, SourceNotFound
from citesieve.sources.registries import (
    fetch_crossref_doi,
    fetch_datacite_doi,
    search_crossref_title,
    search_datacite_title,
    search_openalex_title,
)
from citesieve.sources.runtime import Runtime, use_runtime


class _BytesResponse:
    def __init__(self, body: bytes, url: str, content_type: str = "application/json") -> None:
        self._buf = io.BytesIO(body)
        self._url = url
        self.status = 200
        msg = email.message.Message()
        msg["Content-Type"] = content_type
        self.headers = msg

    def read(self, amt: int = -1) -> bytes:
        return self._buf.read(amt)

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> _BytesResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


# ── Crossref tests ────────────────────────────────────────────────────────────


def test_crossref_null_author_and_collective_author(monkeypatch: pytest.MonkeyPatch) -> None:
    payloads = {
        "10.1000/null-author": {
            "status": "ok",
            "message": {
                "title": ["Editorial Note Without Authors"],
                "author": None,
                "editor": None,
                "issued": {"date-parts": [[2023]]},
                "container-title": ["Nature"],
                "DOI": "10.1000/null-author",
                "type": "journal-article",
            },
        },
        "10.1000/collective": {
            "status": "ok",
            "message": {
                "title": ["Dexamethasone in Hospitalized Patients with Covid-19"],
                "author": [
                    {"name": "The RECOVERY Collaborative Group"},
                    {"given": None, "family": None},
                    {"given": "Peter", "family": "Horby"},
                    "not-a-dict",
                ],
                "published-print": {"date-parts": [[2021, 2, 25]]},
                "container-title": ["New England Journal of Medicine"],
                "DOI": "10.1000/collective",
                "volume": "384",
                "issue": "8",
                "page": "693-704",
                "type": "journal-article",
            },
        },
    }

    seen_timeouts: list[float | None] = []

    def fake_http_get(url: str, **kwargs: Any) -> Any:
        seen_timeouts.append(kwargs.get("timeout"))
        doi = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        return payloads.get(doi)

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)

    null_rec = fetch_crossref_doi("10.1000/null-author")
    assert seen_timeouts == [12.0]
    assert null_rec is not None
    assert null_rec["authors"] == []
    assert null_rec["year"] == "2023"
    assert null_rec["retracted"] is False

    coll_rec = fetch_crossref_doi("https://doi.org/10.1000/collective")
    assert coll_rec is not None
    assert coll_rec["authors"] == ["The RECOVERY Collaborative Group", "Peter Horby"]
    assert "" not in coll_rec["authors"]
    assert coll_rec["entry_type"] == "article"
    assert coll_rec["volume"] == "384"
    assert coll_rec["number"] == "8"
    assert coll_rec["pages"] == "693-704"


def test_crossref_retraction_detection_update_to_and_relation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads = {
        "10.1000/retracted-updated-by": {
            "status": "ok",
            "message": {
                "title": ["Retracted Study via updated-by"],
                "author": [{"given": "Jane", "family": "Doe"}],
                "issued": {"date-parts": [[2020]]},
                "DOI": "10.1000/retracted-updated-by",
                "updated-by": [
                    {
                        "type": "retraction",
                        "label": "Retraction",
                        "DOI": "10.1000/retraction-notice",
                    },
                    {
                        "type": "expression_of_concern",
                        "label": "Expression of concern",
                        "DOI": "10.1000/eoc-notice",
                    },
                    {
                        "type": "erratum",
                        "label": "Erratum",
                        "DOI": "10.1000/erratum-notice",
                    },
                ],
            },
        },
        "10.1000/retraction-notice-update-to": {
            "status": "ok",
            "message": {
                "title": ["Retraction Notice for Original Study"],
                "author": [{"given": "Editor", "family": "Board"}],
                "issued": {"date-parts": [[2021]]},
                "DOI": "10.1000/retraction-notice-update-to",
                "update-to": [
                    {
                        "type": "retraction",
                        "label": "Retraction",
                        "DOI": "10.1000/original-paper",
                    }
                ],
                "relation": {
                    "retracts": [{"id-type": "doi", "id": "10.1000/original-paper"}]
                },
            },
        },
        "10.1000/retracted-relation": {
            "status": "ok",
            "message": {
                "title": ["Retracted Study via relation"],
                "author": [{"given": "John", "family": "Smith"}],
                "issued": {"date-parts": [[2019]]},
                "DOI": "10.1000/retracted-relation",
                "relation": {
                    "is-retracted-by": [
                        {"id-type": "doi", "id": "10.1000/retraction-notice-2021"}
                    ]
                },
            },
        },
    }

    def fake_http_get(url: str, **kwargs: Any) -> Any:
        doi = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        return payloads.get(doi)

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)

    r1 = fetch_crossref_doi("10.1000/retracted-updated-by")
    assert r1 is not None
    assert r1["retracted"] is True
    assert "Retraction" in r1["retraction_notice"]
    assert "10.1000/retraction-notice" in r1["retraction_notice"]
    assert r1["expression_of_concern"] == ["Expression of concern (DOI: 10.1000/eoc-notice)"]
    assert r1["erratum_notices"] == ["Erratum (DOI: 10.1000/erratum-notice)"]

    notice = fetch_crossref_doi("10.1000/retraction-notice-update-to")
    assert notice is not None
    assert notice["retracted"] is False
    assert notice["is_retraction_notice"] is True

    r2 = fetch_crossref_doi("10.1000/retracted-relation")
    assert r2 is not None
    assert r2["retracted"] is True
    assert "10.1000/retraction-notice-2021" in r2["retraction_notice"]


def test_crossref_and_datacite_title_search(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_timeouts: list[float | None] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        if "crossref" in url:
            seen_timeouts.append(kwargs.get("timeout"))
            return {
                "message": {
                    "items": [
                        {
                            "title": ["Deep Residual Learning for Image Recognition"],
                            "author": [{"given": "Kaiming", "family": "He"}],
                            "issued": {"date-parts": [[2016]]},
                            "container-title": ["CVPR"],
                            "DOI": "10.1109/CVPR.2016.90",
                            "type": "proceedings-article",
                            "page": "770-778",
                            "article-number": "012345",
                        }
                    ]
                }
            }
        if "datacite" in url and params:
            return {
                "data": [
                    {
                        "id": "10.48550/arxiv.1512.03385",
                        "attributes": {
                            "titles": [{"title": "Deep Residual Learning for Image Recognition"}],
                            "creators": [{"name": "He, Kaiming"}],
                            "publicationYear": 2015,
                            "publisher": "arXiv",
                            "doi": "10.48550/arxiv.1512.03385",
                            "url": "https://arxiv.org/abs/1512.03385",
                        },
                    }
                ]
            }
        return {
            "data": {
                "attributes": {
                    "titles": [{"title": "Dataset Record"}],
                    "creators": [{"givenName": "Ada", "familyName": "Lovelace"}],
                    "publicationYear": 2024,
                    "publisher": {"name": "Zenodo"},
                    "doi": "10.5281/zenodo.12345",
                }
            }
        }

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)

    cr = search_crossref_title("Deep Residual Learning", rows=3)
    assert len(cr) == 1
    assert cr[0]["entry_type"] == "inproceedings"
    assert cr[0]["year"] == "2016"
    assert cr[0]["pages"] == "770-778"
    assert cr[0]["article_number"] == "012345"
    assert seen_timeouts == [15.0]

    dc_list = search_datacite_title("Deep Residual Learning", rows=3)
    assert len(dc_list) == 1
    assert dc_list[0]["source"] == "datacite_title"
    assert dc_list[0]["doi"] == "10.48550/arxiv.1512.03385"

    dc_one = fetch_datacite_doi("10.5281/zenodo.12345")
    assert dc_one is not None
    assert dc_one["authors"] == ["Ada Lovelace"]
    assert dc_one["publisher"] == "Zenodo"


# ── OpenAlex tests ────────────────────────────────────────────────────────────


def test_openalex_env_key_cache_stripping_and_retraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENALEX_API_KEY", "secret-oa-env-key")
    seen_urls: list[str] = []

    oa_payload = json.dumps(
        {
            "results": [
                {
                    "id": "https://openalex.org/W123456",
                    "title": "Retracted Neural Scaling Claims",
                    "authorships": [
                        {"author": {"display_name": "Alice Researcher"}},
                        {"author": None},
                    ],
                    "publication_year": 2022,
                    "primary_location": {
                        "source": {"display_name": "Journal of Examples"},
                        "landing_page_url": "https://example.org/paper",
                    },
                    "doi": "https://doi.org/10.1000/oa-retracted",
                    "type": "article",
                    "is_retracted": True,
                    "biblio": {"volume": "12", "issue": "3", "first_page": "10", "last_page": "20"},
                }
            ]
        }
    ).encode("utf-8")

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> _BytesResponse:
            seen_urls.append(req.full_url)
            return _BytesResponse(oa_payload, url=req.full_url)

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _FakeOpener())

    rt1 = Runtime(openalex_key="", cache_dir=tmp_path)
    with use_runtime(rt1):
        results1 = search_openalex_title("Retracted Neural Scaling Claims", rows=5)
    assert len(seen_urls) == 1
    assert "api_key=secret-oa-env-key" in seen_urls[0]
    assert len(results1) == 1
    assert results1[0]["retracted"] is True
    assert "OpenAlex" in results1[0]["retraction_notice"]
    assert results1[0]["authors"] == ["Alice Researcher"]
    assert results1[0]["pages"] == "10-20"
    assert results1[0]["doi"] == "10.1000/oa-retracted"

    # Second runtime with DIFFERENT explicit key hits the exact same disk cache entry!
    rt2 = Runtime(openalex_key="different-oa-key", cache_dir=tmp_path)
    with use_runtime(rt2):
        results2 = search_openalex_title("Retracted Neural Scaling Claims", rows=5)
    assert len(seen_urls) == 1  # Zero second HTTP request!
    assert rt2.cache_hits == 1
    assert results2 == results1

    # Confirm secret never leaked into SQLite WAL cache filenames or database contents
    db_file = tmp_path / "cache.sqlite3"
    assert db_file.is_file()
    assert b"secret-oa-env-key" not in db_file.read_bytes()


# ── arXiv tests ───────────────────────────────────────────────────────────────


def test_arxiv_smart_colon_query_builder() -> None:
    # Generic 1-word colon prefixes MUST NOT collapse into ti:"survey" / ti:"tutorial"
    q_survey = build_arxiv_title_query("Survey: Deep Learning for Graph Reasoning")
    assert q_survey != 'ti:"survey"'
    assert 'ti:"deep"' in q_survey
    assert 'ti:"learning"' in q_survey
    assert 'ti:"graph"' in q_survey

    q_tutorial = build_arxiv_title_query("Tutorial: Attention Mechanisms in Transformers")
    assert 'ti:"attention"' in q_tutorial
    assert 'ti:"transformers"' in q_tutorial

    q_attention = build_arxiv_title_query("Attention: All You Need for Translation")
    assert 'ti:"need"' in q_attention
    assert 'ti:"translation"' in q_attention

    # Distinctive acronym / CamelCase / hyphen+digit prefixes SHOULD focus on the brand token
    q_bert = build_arxiv_title_query("BERT: Pre-training of Deep Bidirectional Transformers")
    assert q_bert == 'ti:"bert"'

    q_struct = build_arxiv_title_query(
        "StructDiffusion: Language-Guided Creation of Physically-Valid Structures",
        author="Weiyu Liu and Yilun Du",
    )
    assert q_struct == 'ti:"structdiffusion" AND au:"Liu"'

    q_gpt4 = build_arxiv_title_query("GPT-4: Technical Report")
    assert 'ti:"gpt"' in q_gpt4
    assert 'ti:"4"' not in q_gpt4  # single-char token dropped; distinctive prefix preserved


def test_arxiv_fetch_fallbacks_and_search_and_history(monkeypatch: pytest.MonkeyPatch) -> None:
    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/1706.03762v7</id>
        <published>2017-06-12T17:57:34Z</published>
        <updated>2023-08-02T00:41:18Z</updated>
        <title>Attention Is All You Need</title>
        <author><name>Ashish Vaswani</name></author>
        <author><name>Noam Shazeer</name></author>
      </entry>
    </feed>"""

    atom_v1_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/1706.03762v1</id>
        <published>2017-06-12T17:57:34Z</published>
        <updated>2017-06-12T17:57:34Z</updated>
        <title>Attention Is All You Need (Initial)</title>
        <author><name>Ashish Vaswani</name></author>
      </entry>
    </feed>"""

    abs_html = """<!doctype html><html><head>
      <meta name="citation_title" content="Attention Is All You Need" />
      <meta name="citation_author" content="Vaswani, Ashish" />
      <meta name="citation_date" content="2017/06/12" />
      <meta name="citation_arxiv_id" content="1706.03762" />
    </head><body>
      <div class="submission-history">
        <a href="/abs/1706.03762v1">[v1]</a> Mon, 12 Jun 2017 17:57:34 UTC
        <strong>[v2]</strong> Tue, 13 Jun 2017 12:00:00 UTC
      </div>
    </body></html>"""

    def fake_fetch_text_with_url(url: str, **kwargs: Any) -> tuple[str, str]:
        if "id_list=1706.03762v1" in url:
            return atom_v1_xml, url
        if "id_list=1706.03762" in url:
            return atom_xml, url
        if "id_list=2000.00001" in url:
            raise ApiRequestError("Atom temporarily down")
        if url == "https://arxiv.org/abs/2000.00001":
            return abs_html.replace("1706.03762", "2000.00001"), url
        if "id_list=9999.99999" in url or url == "https://arxiv.org/abs/9999.99999":
            raise SourceNotFound("HTTP 404")
        if "search_query=" in url:
            return atom_xml, url
        if url == "https://arxiv.org/abs/1706.03762":
            return abs_html, url
        raise SourceNotFound("HTTP 404")

    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", fake_fetch_text_with_url)
    monkeypatch.setattr(arxiv_mod, "fetch_datacite_doi", lambda doi: None)

    rec = fetch_arxiv_metadata("1706.03762")
    assert rec is not None
    assert rec["title"] == "Attention Is All You Need"
    assert rec["year"] == "2017"
    assert rec["arxiv_id"] == "1706.03762v7"

    # Atom error -> abs HTML fallback succeeds
    html_rec = fetch_arxiv_metadata("2000.00001")
    assert html_rec is not None
    assert html_rec["source"] == "arxiv_abstract_html"
    assert html_rec["arxiv_id"] == "2000.00001v2"
    assert len(html_rec["submission_history"]) == 2

    # Confirmed absent across all routes -> returns None
    assert fetch_arxiv_metadata("9999.99999") is None

    # Search candidates
    candidates = search_arxiv_candidates("Attention Is All You Need", author="Vaswani, Ashish")
    assert len(candidates) == 1
    assert candidates[0]["source"] == "arxiv_title"

    # Historical version lookup with accept callback early-stop
    history_records = arxiv_history_metadata(
        "1706.03762",
        initial=rec,
        max_versions=3,
        accept=lambda item: item["arxiv_id"] == "1706.03762v1",
    )
    assert isinstance(history_records, list)
    assert len(history_records) == 1
    assert history_records[0]["arxiv_id"] == "1706.03762v1"


def test_arxiv_datacite_doi_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def all_404(url: str, **kwargs: Any) -> tuple[str, str]:
        raise SourceNotFound("HTTP 404")

    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", all_404)
    monkeypatch.setattr(
        arxiv_mod,
        "fetch_datacite_doi",
        lambda doi: {
            "source": "datacite",
            "title": "Fallback Paper via DataCite arXiv DOI",
            "authors": ["Ada Lovelace"],
            "year": "2023",
            "doi": "10.48550/arxiv.2301.12345",
            "venue": "arXiv",
            "url": "https://arxiv.org/abs/2301.12345",
            "retracted": False,
        }
        if doi == "10.48550/arxiv.2301.12345"
        else None,
    )

    rec = fetch_arxiv_metadata("2301.12345")
    assert rec is not None
    assert rec["source"] == "datacite_arxiv"
    assert rec["arxiv_id"] == "2301.12345"
    assert rec["title"] == "Fallback Paper via DataCite arXiv DOI"


def _make_atom_entry_xml(
    arxiv_id: str,
    title: str,
    authors: list[str],
    published: str = "2024-06-01T00:00:00Z",
    doi: str = "",
) -> str:
    author_xml = "".join(f"<author><name>{name}</name></author>" for name in authors)
    doi_xml = f"<arxiv:doi>{doi}</arxiv:doi>" if doi else ""
    return (
        f"<entry>"
        f"<id>http://arxiv.org/abs/{arxiv_id}</id>"
        f"<published>{published}</published>"
        f"<updated>{published}</updated>"
        f"<title>{title}</title>"
        f"{author_xml}"
        f"{doi_xml}"
        f"</entry>"
    )


def _wrap_atom_feed(entries_xml: list[str]) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">'
        + "".join(entries_xml)
        + "</feed>"
    )


def test_fetch_arxiv_batch_chunking_cache_split_missing_ids_and_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog: dict[str, str] = {
        "1706.03762": _make_atom_entry_xml(
            "1706.03762v7",
            "Attention Is All You Need",
            ["Ashish Vaswani", "Noam Shazeer"],
            published="2017-06-12T17:57:34Z",
            doi="10.48550/arXiv.1706.03762",
        ),
        "2301.00001v1": _make_atom_entry_xml(
            "2301.00001v1",
            "First Version Paper",
            ["Alice Chen"],
            published="2023-01-01T10:00:00Z",
        ),
        "2401.00002": _make_atom_entry_xml(
            "2401.00002v2",
            "Second Batch Paper",
            ["Bob Lin"],
            published="2024-01-02T10:00:00Z",
        ),
        "2501.00003": _make_atom_entry_xml(
            "2501.00003v1",
            "Third Batch Paper",
            ["Carol Park"],
            published="2025-01-03T10:00:00Z",
        ),
    }
    error_entry_xml = (
        "<entry>"
        "<id>http://arxiv.org/api/errors#incorrect_id_format_for_9999.99999</id>"
        "<title>Error</title>"
        "<summary>id not found</summary>"
        "</entry>"
    )

    seen_queries: list[dict[str, str]] = []

    def fake_fetch_text_with_url(url: str, **kwargs: Any) -> tuple[str, str]:
        parsed = urllib.parse.urlsplit(url)
        params = dict(urllib.parse.parse_qsl(parsed.query))
        seen_queries.append(params)
        requested = [item for item in params.get("id_list", "").split(",") if item]
        entries: list[str] = []
        for item in requested:
            if item in catalog:
                entries.append(catalog[item])
            elif item == "9999.99999":
                entries.append(error_entry_xml)
        return _wrap_atom_feed(entries), url

    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", fake_fetch_text_with_url)

    # First verify Atom parse parity between single fetch_arxiv_metadata and fetch_arxiv_batch
    rt_single = Runtime(cache_dir=tmp_path / "single")
    with use_runtime(rt_single):
        single_rec = fetch_arxiv_metadata("1706.03762")
    assert single_rec is not None

    # Pre-warm 1706.03762 in the batch runtime cache to verify cache hit/miss split
    rt_batch = Runtime(cache_dir=tmp_path / "batch")
    seen_queries.clear()
    with use_runtime(rt_batch):
        prewarm = fetch_arxiv_metadata("1706.03762")
        assert prewarm is not None
        assert len(seen_queries) == 1
        seen_queries.clear()

        # Request mix of: cached (with duplicates/URLs), uncached versioned & unversioned,
        # nonexistent ID (9999.99999), and malformed string ("not-an-arxiv-id").
        batch_result = fetch_arxiv_batch(
            [
                "arXiv:1706.03762",
                "https://arxiv.org/abs/1706.03762",
                "2301.00001v1",
                "2401.00002",
                "9999.99999",
                "2501.00003",
                "not-an-arxiv-id",
            ],
            batch_size=2,
        )

        # 1706.03762 came from cache -> only 4 uncached valid IDs -> 2 chunks of size 2!
        assert len(seen_queries) == 2
        assert seen_queries[0] == {"id_list": "2301.00001v1,2401.00002", "max_results": "2"}
        assert seen_queries[1] == {"id_list": "9999.99999,2501.00003", "max_results": "2"}
        assert rt_batch.cache_hits == 1

        # Returned dict keyed by both requested canonical IDs and versionless/returned IDs
        assert batch_result["1706.03762"]["title"] == "Attention Is All You Need"
        assert batch_result["1706.03762v7"]["title"] == "Attention Is All You Need"
        assert batch_result["2301.00001v1"]["title"] == "First Version Paper"
        assert batch_result["2301.00001"]["title"] == "First Version Paper"
        assert batch_result["2401.00002"]["title"] == "Second Batch Paper"
        assert batch_result["2401.00002v2"]["title"] == "Second Batch Paper"
        assert batch_result["2501.00003"]["title"] == "Third Batch Paper"
        assert "9999.99999" not in batch_result
        assert "not-an-arxiv-id" not in batch_result

        # Subsequent fetch_arxiv_metadata hits disk cache populated by fetch_arxiv_batch (0 network calls!)
        seen_queries.clear()
        cached_2401 = fetch_arxiv_metadata("2401.00002")
        cached_2301 = fetch_arxiv_metadata("2301.00001v1")
        assert len(seen_queries) == 0
        assert cached_2401 == batch_result["2401.00002"]
        assert cached_2301 == batch_result["2301.00001v1"]

    # Check exact field parity between batch record and single fetch_arxiv_metadata record
    rt_parity = Runtime(cache_dir=tmp_path / "parity")
    with use_runtime(rt_parity):
        batch_single = fetch_arxiv_batch(["1706.03762"])["1706.03762"]
    for field in (
        "source",
        "title",
        "authors",
        "year",
        "doi",
        "arxiv_id",
        "venue",
        "url",
        "entry_type",
        "metadata_route",
        "publication_dates",
        "raw_id",
        "requested_identifier",
        "returned_identifier",
        "requested_version",
        "returned_version",
        "date_basis",
    ):
        assert batch_single[field] == single_rec[field], f"Mismatch on field {field}"


# ── Batching, Precision Search, DataCite Abstracts, & arXiv Hardening Tests ──


def test_fetch_openalex_doi_batch_chunks_and_shares_single_doi_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from citesieve.sources import fetch_openalex_doi_batch
    from citesieve.sources.registries import fetch_openalex_doi

    seen_calls: list[dict[str, Any]] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        seen_calls.append({"url": url, "params": dict(params or {})})
        filt = (params or {}).get("filter", "")
        dois_in_req = [
            d.removeprefix("https://doi.org/")
            for d in filt.removeprefix("doi:").split("|")
            if d
        ]
        return {
            "results": [
                {
                    "id": f"https://openalex.org/W{idx}",
                    "title": f"Paper {d}",
                    "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
                    "publication_year": 2024,
                    "doi": f"https://doi.org/{d}",
                    "is_retracted": False,
                }
                for idx, d in enumerate(dois_in_req)
                if not d.endswith("missing")
            ]
        }

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)

    rt = Runtime(cache_dir=tmp_path)
    batch = fetch_openalex_doi_batch(
        ["10.1000/a1", "https://doi.org/10.1000/a2", "10.1000/missing", "10.1000/a1"],
        runtime=rt,
    )
    assert len(seen_calls) == 1
    assert "doi:https://doi.org/10.1000/a1|https://doi.org/10.1000/a2|https://doi.org/10.1000/missing" in seen_calls[0]["params"]["filter"]
    assert set(batch.keys()) == {"10.1000/a1", "10.1000/a2"}
    assert batch["10.1000/a1"]["title"] == "Paper 10.1000/a1"

    # Subsequent batch call for already-cached DOIs makes ZERO network requests!
    seen_calls.clear()
    batch2 = fetch_openalex_doi_batch(["10.1000/a1", "10.1000/a2"], runtime=rt)
    assert len(seen_calls) == 0
    assert batch2["10.1000/a1"]["title"] == "Paper 10.1000/a1"

    # Verify fetch_openalex_doi cache URL matches batch-populated cache
    with use_runtime(rt):
        from citesieve.sources.registries import _openalex_doi_cache_url
        from citesieve.sources.runtime import cache_get

        _, _, single_url = _openalex_doi_cache_url("10.1000/a1")
        hit, val = cache_get(single_url)
        assert hit is True
        assert val["title"] == "Paper 10.1000/a1"
        _ = fetch_openalex_doi  # imported cleanly


def test_openalex_title_filter_with_search_fallback_and_datacite_and_or_abstract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oa_params_seen: list[dict[str, Any]] = []

    def fake_oa_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        p = dict(params or {})
        oa_params_seen.append(p)
        if "filter" in p:
            return {"results": []}
        return {
            "results": [
                {
                    "id": "https://openalex.org/W55",
                    "title": "Fallback OpenAlex Hit",
                    "authorships": [],
                    "publication_year": 2024,
                    "doi": "https://doi.org/10.1000/fb",
                    "is_retracted": False,
                }
            ]
        }

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_oa_get)
    oa_hits = search_openalex_title("Fallback OpenAlex Hit", rows=3)
    assert len(oa_params_seen) == 2
    assert oa_params_seen[0]["filter"] == "title.search:fallback openalex hit"
    assert oa_params_seen[1]["search"] == "fallback openalex hit"
    assert len(oa_hits) == 1

    dc_queries: list[str] = []

    def fake_dc_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        q = str((params or {}).get("query") or "")
        dc_queries.append(q)
        if " AND " in q:
            return {"data": []}
        return {
            "data": [
                {
                    "id": "10.5281/zenodo.99",
                    "attributes": {
                        "titles": [{"title": "Quantum Graph Dataset"}],
                        "creators": [{"name": "Ada Lovelace"}],
                        "publicationYear": 2024,
                        "publisher": "Zenodo",
                        "doi": "10.5281/zenodo.99",
                        "descriptions": [
                            {"descriptionType": "Methods", "description": "Ignored"},
                            {"descriptionType": "Abstract", "description": "<p>A curated <b>quantum</b> graph dataset.</p>"},
                        ],
                    },
                }
            ]
        }

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_dc_get)
    dc_hits = search_datacite_title("Quantum Graph Dataset", rows=3)
    assert len(dc_queries) == 2
    assert " AND " in dc_queries[0]
    assert " OR " in dc_queries[1]
    assert dc_hits[0]["abstract"] == "A curated quantum graph dataset."


def test_arxiv_xxe_rejection_withdrawal_comment_html_abstract_and_search_resilience(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. XXE / DOCTYPE rejected
    xxe_xml = """<?xml version="1.0"?>
    <!DOCTYPE feed [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
    <feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2401.00001</id></entry></feed>"""
    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", lambda url, **kw: (xxe_xml, url))
    with pytest.raises(ApiRequestError, match="Unsafe XML"):
        arxiv_mod._fetch_arxiv_atom("2401.00001")
    with pytest.raises(ApiRequestError, match="Unsafe XML"):
        search_arxiv_candidates("Any Title")

    # 2. <arxiv:comment> withdrawal detection
    withdrawn_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2401.00002v2</id>
        <published>2024-01-01T00:00:00Z</published>
        <updated>2024-02-01T00:00:00Z</updated>
        <title>Flawed Scaling Proof</title>
        <arxiv:comment>This paper has been withdrawn by the authors due to a proof error.</arxiv:comment>
        <author><name>Jane Doe</name></author>
      </entry>
    </feed>"""
    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", lambda url, **kw: (withdrawn_xml, url))
    rec = fetch_arxiv_metadata("2401.00002")
    assert rec is not None
    assert rec["withdrawn"] is True
    assert "withdrawn by the authors" in rec["withdrawal_notice"]

    # 3. HTML abstract scraping from <blockquote class="abstract">
    abs_html = """<!doctype html><html><head>
      <meta name="citation_title" content="HTML Abstract Paper" />
      <meta name="citation_author" content="Doe, Jane" />
      <meta name="citation_date" content="2024/03/01" />
      <meta name="citation_arxiv_id" content="2403.00001" />
    </head><body>
      <blockquote class="abstract mathjax">
        <span class="descriptor">Abstract:</span>
        We present a concise abstract scraped from arXiv HTML.
      </blockquote>
    </body></html>"""
    monkeypatch.setattr(
        arxiv_mod,
        "fetch_text_with_url",
        lambda url, **kw: (abs_html, url) if "arxiv.org/abs/" in url else (_ for _ in ()).throw(SourceNotFound("404")),
    )
    html_rec = fetch_arxiv_metadata("2403.00001")
    assert html_rec is not None
    assert html_rec["abstract"] == "We present a concise abstract scraped from arXiv HTML."

    # 4. search_arxiv_candidates: skips error entries, retries without au: on 0 hits, and caches results
    search_urls: list[str] = []
    mixed_feed = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/api/errors#bad</id>
        <title>Error</title>
      </entry>
      <entry>
        <id>http://arxiv.org/abs/2404.11111v1</id>
        <published>2024-04-10T00:00:00Z</published>
        <updated>2024-04-10T00:00:00Z</updated>
        <title>Resilient Search Target</title>
        <summary>Valid abstract.</summary>
        <author><name>Ada Lovelace</name></author>
      </entry>
    </feed>"""
    empty_feed = '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"></feed>'

    def fake_search_fetch(url: str, **kw: Any) -> tuple[str, str]:
        search_urls.append(url)
        if "au%3A" in url or "au:" in urllib.parse.unquote(url):
            return empty_feed, url
        return mixed_feed, url

    monkeypatch.setattr(arxiv_mod, "fetch_text_with_url", fake_search_fetch)
    rt = Runtime(cache_dir=tmp_path)
    with use_runtime(rt):
        hits = search_arxiv_candidates("Resilient Search Target", author="Misspelled Author")
        assert len(hits) == 1
        assert hits[0]["arxiv_id"] == "2404.11111v1"
        assert len(search_urls) == 2  # First with au:, second relaxed without au:

        # Second call hits disk cache (0 additional network calls!)
        hits2 = search_arxiv_candidates("Resilient Search Target", author="Misspelled Author")
        assert len(hits2) == 1
        assert len(search_urls) == 2
