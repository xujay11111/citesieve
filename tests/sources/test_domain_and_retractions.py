"""Offline mocked tests for Phase 3 domain adapters (INSPIRE-HEP, zbMATH Open) and local Retraction Watch SQLite index."""

from __future__ import annotations

import email.message
import io
import json
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from citesieve import sources as sources_pkg
from citesieve.sources import domain as domain_mod
from citesieve.sources import http as http_mod
from citesieve.sources import retractions as retractions_mod
from citesieve.sources.domain import (
    INSPIRE_HEP_API_URL,
    ZBMATH_SEARCH_URL,
    fetch_inspire_hep_doi,
    search_inspire_hep,
    search_zbmath,
)
from citesieve.sources.http import ApiRequestError
from citesieve.sources.retractions import (
    DEFAULT_RETRACTION_WATCH_URL,
    build_retraction_watch_index_from_csv,
    inspect_retraction_watch_index,
    lookup_retraction_watch,
    retraction_watch_index_path,
    update_retraction_watch_index,
)
from citesieve.sources.runtime import Runtime, current_runtime, use_runtime

# ── Sample payloads ───────────────────────────────────────────────────────────

_INSPIRE_LIGO_HIT: dict[str, Any] = {
    "id": "1421100",
    "links": {"html": "https://inspirehep.net/literature/1421100"},
    "metadata": {
        "control_number": 1421100,
        "titles": [
            {
                "title": "Observation of Gravitational Waves from a Binary Black Hole Merger",
                "source": "APS",
            }
        ],
        "authors": [
            {"full_name": "Abbott, B.P."},
            {"first_name": "R.", "last_name": "Abbott"},
        ],
        "dois": [{"value": "10.1103/PhysRevLett.116.061102"}],
        "arxiv_eprints": [{"value": "1602.03837", "categories": ["gr-qc"]}],
        "publication_info": [
            {
                "journal_title": "Phys. Rev. Lett.",
                "journal_volume": "116",
                "journal_issue": "6",
                "artid": "061102",
                "year": 2016,
            }
        ],
        "earliest_date": "2016-02-11",
        "abstracts": [
            {
                "value": "On September 14, 2015 the two detectors of LIGO observed a transient gravitational-wave signal.",
                "source": "arXiv",
            }
        ],
        "document_type": ["article"],
        "withdrawn": False,
    },
}

_INSPIRE_WITHDRAWN_HIT: dict[str, Any] = {
    "id": "1999999",
    "metadata": {
        "titles": [{"title": "Superluminal Neutrino Anomaly Study"}],
        "collaborations": [{"value": "Example Physics Collaboration"}],
        "arxiv_eprints": [{"value": "1109.4897"}],
        "earliest_date": "2011-09-22",
        "abstracts": [{"value": "Withdrawn due to measurement calibration error."}],
        "withdrawn": True,
    },
}

_ZBMATH_RESPONSE: dict[str, Any] = {
    "result": [
        {
            "id": "7108291",
            "title": {
                "title": "The primes contain arbitrarily long arithmetic progressions",
                "subtitle": "",
            },
            "contributors": {
                "authors": [
                    {"name": "Green, Ben"},
                    {"name": "Tao, Terence"},
                ]
            },
            "year": "2008",
            "source": {
                "series": [
                    {
                        "title": "Annals of Mathematics. Second Series",
                        "short_title": "Ann. Math. (2)",
                        "volume": "167",
                        "issue": "2",
                    }
                ],
                "pages": "481-547",
            },
            "links": [
                {
                    "type": "doi",
                    "identifier": "10.4007/annals.2008.167.481",
                    "url": "https://doi.org/10.4007/annals.2008.167.481",
                },
                {
                    "type": "arxiv",
                    "identifier": "math/0404188",
                    "url": "https://arxiv.org/abs/math/0404188",
                },
            ],
            "zbmath_url": "https://zbmath.org/1191.11025",
            "document_type": {"code": "j", "description": "journal article"},
        },
        {
            "id": "6543210",
            "title": {"title": "Additive Combinatorics"},
            "contributors": {
                "authors": [{"name": "Tao, Terence"}, {"name": "Vu, Van H."}],
            },
            "year": 2006,
            "source": {
                "book": [
                    {
                        "title": "Cambridge Studies in Advanced Mathematics",
                        "publisher": "Cambridge University Press",
                    }
                ]
            },
            "links": [
                {
                    "type": "other",
                    "url": "https://doi.org/10.1017/CBO9780511755149",
                }
            ],
            "document_type": "book",
        },
    ]
}

_SAMPLE_RW_CSV = """\ufeffRecord ID,Title,OriginalPaperDOI,OriginalPaperPubMedID,RetractionDOI,RetractionDate,RetractionNature,Reason
10001,"Hydroxychloroquine or chloroquine for COVID-19: a multinational registry analysis",10.1016/S0140-6736(20)31180-6,32450107,10.1016/S0140-6736(20)31324-6,2020-06-05,Retraction,+Concerns/Issues About Data;+Unreliable Results;
10002,"Early Expression of Concern Paper",10.1000/eoc-only,11223344,10.1000/eoc-notice,2021-03-10,Expression of concern,+Investigation by Journal/Publisher;
10003,"Escalated Paper Title",10.1000/escalated,55667788,10.1000/escalated-eoc,2021-01-15,Expression of concern,+Concerns/Issues About Data;
10004,"Escalated Paper Title",10.1000/escalated,55667788,10.1000/escalated-ret,2022-04-20,Retraction,+Falsification/Fabrication of Data;
10005,"Title-Only Retracted Study: {LaTeX} &amp; <i>HTML</i>",unavailable,0,,2019-08-01,Retraction,+Plagiarism of Article;
10006,"Another Unavailable DOI Paper",Unavailable,0,,2019-09-01,Retraction,+Duplication of Image;
10007,"Minor Correction Study",10.1000/correction-only,99887766,10.1000/corr-notice,2023-02-01,Correction,+Error in Text;
"""


# ── Package exports ───────────────────────────────────────────────────────────


def test_sources_package_exports_phase3_symbols() -> None:
    expected = {
        "fetch_inspire_hep_doi",
        "search_inspire_hep",
        "search_zbmath",
        "retraction_watch_index_path",
        "inspect_retraction_watch_index",
        "build_retraction_watch_index_from_csv",
        "update_retraction_watch_index",
        "lookup_retraction_watch",
    }
    for name in expected:
        assert hasattr(sources_pkg, name), f"Missing export {name} in citesieve.sources"
        assert name in sources_pkg.__all__, f"Missing {name} in citesieve.sources.__all__"


# ── INSPIRE-HEP tests ─────────────────────────────────────────────────────────


def test_inspire_hep_fetch_doi_and_standard_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_calls: list[tuple[str, dict[str, Any] | None]] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        seen_calls.append((url, dict(params or {})))
        q = str((params or {}).get("q") or "")
        if "10.1103/PhysRevLett.116.061102" in q:
            return {"hits": {"hits": [_INSPIRE_LIGO_HIT]}}
        return {"hits": {"hits": []}}

    monkeypatch.setattr(domain_mod, "http_get", fake_http_get)

    rec = fetch_inspire_hep_doi("https://doi.org/10.1103/PhysRevLett.116.061102")
    assert rec is not None
    assert seen_calls[0][0] == INSPIRE_HEP_API_URL
    assert seen_calls[0][1] == {"q": 'doi:"10.1103/PhysRevLett.116.061102"', "size": 1}
    assert rec["source"] == "inspire_hep"
    assert rec["title"] == "Observation of Gravitational Waves from a Binary Black Hole Merger"
    assert rec["authors"] == ["B.P. Abbott", "R. Abbott"]
    assert rec["year"] == "2016"
    assert rec["venue"] == "Phys. Rev. Lett."
    assert rec["volume"] == "116"
    assert rec["number"] == "6"
    assert rec["pages"] == "061102"
    assert rec["doi"] == "10.1103/PhysRevLett.116.061102"
    assert rec["arxiv_id"] == "1602.03837"
    assert rec["url"] == "https://inspirehep.net/literature/1421100"
    assert rec["abstract"].startswith("On September 14, 2015")
    assert rec["entry_type"] == "article"
    assert rec["withdrawn"] is False

    assert fetch_inspire_hep_doi("10.9999/nonexistent") is None
    assert fetch_inspire_hep_doi("   ") is None


def test_inspire_hep_search_filters_withdrawn_and_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_queries: list[dict[str, Any]] = []
    seen_runtimes: list[Runtime | None] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        assert url == INSPIRE_HEP_API_URL
        seen_queries.append(dict(params or {}))
        seen_runtimes.append(current_runtime())
        return {"hits": {"hits": [_INSPIRE_WITHDRAWN_HIT, _INSPIRE_LIGO_HIT]}}

    monkeypatch.setattr(domain_mod, "http_get", fake_http_get)

    rt = Runtime()
    hits = search_inspire_hep(
        "Superluminal Neutrino Anomaly Study",
        author="Abbott, B. P.",
        year="2011",
        rows=2,
        runtime=rt,
    )
    assert len(hits) == 2
    assert seen_runtimes == [rt]
    assert seen_queries[0]["size"] == 2
    assert 't "Superluminal Neutrino Anomaly Study"' in seen_queries[0]["q"]
    assert 'a "Abbott"' in seen_queries[0]["q"]
    assert "date 2011" in seen_queries[0]["q"]

    withdrawn = hits[0]
    assert withdrawn["source"] == "inspire_hep"
    assert withdrawn["withdrawn"] is True
    assert withdrawn["authors"] == ["Example Physics Collaboration"]
    assert withdrawn["year"] == "2011"
    assert withdrawn["arxiv_id"] == "1109.4897"
    assert withdrawn["entry_type"] == "misc"
    assert withdrawn["abstract"] == "Withdrawn due to measurement calibration error."

    assert search_inspire_hep("   ") == []


def test_inspire_hep_caching_and_error_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call_count = 0
    payload = json.dumps({"hits": {"hits": [_INSPIRE_LIGO_HIT]}}).encode("utf-8")

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> Any:
            nonlocal call_count
            call_count += 1
            headers = email.message.Message()
            headers["Content-Type"] = "application/json"

            class _Resp:
                status = 200

                def __init__(self) -> None:
                    self._buf = io.BytesIO(payload)
                    self.headers = headers

                def read(self, amt: int = -1) -> bytes:
                    return self._buf.read(amt)

                def geturl(self) -> str:
                    return req.full_url

                def __enter__(self) -> _Resp:
                    return self

                def __exit__(self, *args: Any) -> None:
                    return None

            return _Resp()

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _FakeOpener())
    monkeypatch.setattr(http_mod, "private_address_reason", lambda host: None)

    rt = Runtime(cache_dir=tmp_path)
    try:
        first = fetch_inspire_hep_doi("10.1103/PhysRevLett.116.061102", runtime=rt)
        second = fetch_inspire_hep_doi("10.1103/PhysRevLett.116.061102", runtime=rt)
        assert first is not None and second is not None
        assert first["title"] == second["title"]
        assert call_count == 1
        assert rt.cache_hits == 1
    finally:
        rt.close()

    # Malformed payload raises ApiRequestError
    monkeypatch.setattr(domain_mod, "http_get", lambda *a, **kw: {"unexpected": True})
    with pytest.raises(ApiRequestError, match="INSPIRE-HEP"):
        search_inspire_hep("Malformed Test")


# ── zbMATH Open tests ─────────────────────────────────────────────────────────


def test_zbmath_search_parsing_doi_arxiv_and_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_calls: list[tuple[str, dict[str, Any]]] = []
    seen_runtimes: list[Runtime | None] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        seen_calls.append((url, dict(params or {})))
        seen_runtimes.append(current_runtime())
        return _ZBMATH_RESPONSE

    monkeypatch.setattr(domain_mod, "http_get", fake_http_get)

    rt = Runtime()
    hits = search_zbmath(
        "The primes contain arbitrarily long arithmetic progressions",
        author="Green, Ben and Tao, Terence",
        year="2008",
        rows=5,
        runtime=rt,
    )
    assert len(hits) == 2
    assert seen_runtimes == [rt]
    assert seen_calls[0][0] == ZBMATH_SEARCH_URL
    search_string = seen_calls[0][1]["search_string"]
    assert 'ti:"The primes contain arbitrarily long arithmetic progressions"' in search_string
    assert "au:Green" in search_string
    assert "py:2008" in search_string
    assert seen_calls[0][1]["results_per_page"] == 5

    paper = hits[0]
    assert paper["source"] == "zbmath"
    assert paper["title"] == "The primes contain arbitrarily long arithmetic progressions"
    assert paper["authors"] == ["Ben Green", "Terence Tao"]
    assert paper["year"] == "2008"
    assert paper["venue"] == "Annals of Mathematics. Second Series"
    assert paper["volume"] == "167"
    assert paper["number"] == "2"
    assert paper["pages"] == "481-547"
    assert paper["doi"] == "10.4007/annals.2008.167.481"
    assert paper["arxiv_id"] == "math/0404188"
    assert paper["url"] == "https://zbmath.org/1191.11025"
    assert paper["entry_type"] == "article"

    book = hits[1]
    assert book["source"] == "zbmath"
    assert book["title"] == "Additive Combinatorics"
    assert book["authors"] == ["Terence Tao", "Van H. Vu"]
    assert book["year"] == "2006"
    assert book["venue"] == "Cambridge Studies in Advanced Mathematics"
    assert book["publisher"] == "Cambridge University Press"
    assert book["doi"] == "10.1017/CBO9780511755149"
    assert book["url"] == "https://zbmath.org/6543210"
    assert book["entry_type"] == "book"


def test_zbmath_empty_404_and_malformed_responses(monkeypatch: pytest.MonkeyPatch) -> None:
    assert search_zbmath("   ") == []

    # zbMATH returns 404 (http_get -> None) when zero documents match
    monkeypatch.setattr(domain_mod, "http_get", lambda *a, **kw: None)
    assert search_zbmath("Nonexistent Theorem") == []

    monkeypatch.setattr(domain_mod, "http_get", lambda *a, **kw: {"result": None})
    assert search_zbmath("Empty Result List") == []

    monkeypatch.setattr(domain_mod, "http_get", lambda *a, **kw: {"result": "invalid"})
    with pytest.raises(ApiRequestError, match="zbMATH Open"):
        search_zbmath("Malformed Response")


# ── Retraction Watch local SQLite index tests ─────────────────────────────────


def test_retraction_watch_path_resolution_and_missing_index_silent_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITESIEVE_RETRACTION_WATCH_INDEX", raising=False)

    def forbidden_network(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Retraction Watch lookup/inspect must NEVER touch the network")

    monkeypatch.setattr(retractions_mod, "fetch_bytes_with_meta", forbidden_network)
    monkeypatch.setattr(http_mod, "build_opener", forbidden_network)

    rt = Runtime(cache_dir=tmp_path)
    expected_path = tmp_path / "retraction_watch.sqlite3"
    assert retraction_watch_index_path(rt) == expected_path

    with use_runtime(rt):
        assert retraction_watch_index_path() == expected_path

    status = inspect_retraction_watch_index(rt)
    assert status == {
        "exists": False,
        "path": str(expected_path),
        "records": 0,
        "updated_at": None,
        "size_bytes": 0,
    }
    assert (
        lookup_retraction_watch(
            doi="10.1016/S0140-6736(20)31180-6",
            pmid="32450107",
            title="Hydroxychloroquine or chloroquine for COVID-19",
            runtime=rt,
        )
        is None
    )

    custom_path = tmp_path / "custom" / "rw.db"
    monkeypatch.setenv("CITESIEVE_RETRACTION_WATCH_INDEX", str(custom_path))
    assert retraction_watch_index_path(rt) == custom_path


def test_retraction_watch_build_inspect_and_lookup_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITESIEVE_RETRACTION_WATCH_INDEX", raising=False)
    rt = Runtime(cache_dir=tmp_path)
    db_path = retraction_watch_index_path(rt)

    summary = build_retraction_watch_index_from_csv(_SAMPLE_RW_CSV, db_path)
    assert summary["exists"] is True
    assert summary["path"] == str(db_path)
    assert summary["records"] == 7
    assert isinstance(summary["updated_at"], str) and summary["updated_at"]
    assert summary["size_bytes"] > 0
    # Atomic build leaves no temp files behind
    assert list(tmp_path.glob(".tmp-rw-*")) == []

    inspected = inspect_retraction_watch_index(rt)
    assert inspected["exists"] is True
    assert inspected["records"] == 7
    assert inspected["updated_at"] == summary["updated_at"]
    assert inspected["size_bytes"] == summary["size_bytes"]

    # 1. Normalized DOI lookup (uppercase + https://doi.org/ resolver URL)
    doi_hit = lookup_retraction_watch(
        doi="https://doi.org/10.1016/s0140-6736(20)31180-6",
        runtime=rt,
    )
    assert doi_hit is not None
    assert doi_hit["source"] == "retraction_watch"
    assert doi_hit["retracted"] is True
    assert doi_hit["expression_of_concern"] is False
    assert doi_hit["retraction_nature"] == "Retraction"
    assert doi_hit["retraction_doi"] == "10.1016/S0140-6736(20)31324-6"
    assert doi_hit["retraction_date"] == "2020-06-05"
    assert "+Concerns/Issues About Data; +Unreliable Results" == doi_hit["retraction_reason"]
    assert doi_hit["record_id"] == "10001"
    assert "Retraction" in doi_hit["retraction_notice"]
    assert "10.1016/S0140-6736(20)31324-6" in doi_hit["retraction_notice"]

    # 2. Expression of concern vs Retraction distinction (PMID lookup)
    eoc_hit = lookup_retraction_watch(pmid="PMID:11223344", runtime=rt)
    assert eoc_hit is not None
    assert eoc_hit["retracted"] is False
    assert eoc_hit["expression_of_concern"] is True
    assert eoc_hit["retraction_nature"] == "Expression of concern"
    assert eoc_hit["retraction_doi"] == "10.1000/eoc-notice"
    assert eoc_hit["record_id"] == "10002"

    # 3. Escalated paper (both EoC and Retraction rows) prefers Retraction
    escalated = lookup_retraction_watch(doi="doi:10.1000/escalated", runtime=rt)
    assert escalated is not None
    assert escalated["retracted"] is True
    assert escalated["expression_of_concern"] is False
    assert escalated["record_id"] == "10004"
    assert escalated["retraction_doi"] == "10.1000/escalated-ret"

    # 4. Exact normalized title lookup (LaTeX/HTML/case/punctuation insensitive)
    title_hit = lookup_retraction_watch(
        title="title-only retracted study: latex & html",
        runtime=rt,
    )
    assert title_hit is not None
    assert title_hit["retracted"] is True
    assert title_hit["record_id"] == "10005"

    # 5. Precedence: DOI match wins over conflicting PMID/title
    precedence_hit = lookup_retraction_watch(
        doi="10.1000/eoc-only",
        pmid="32450107",
        title="Title-Only Retracted Study: LaTeX & HTML",
        runtime=rt,
    )
    assert precedence_hit is not None
    assert precedence_hit["record_id"] == "10002"

    # 6. Correction nature is neither retracted nor expression_of_concern
    corr_hit = lookup_retraction_watch(doi="10.1000/correction-only", runtime=rt)
    assert corr_hit is not None
    assert corr_hit["retracted"] is False
    assert corr_hit["expression_of_concern"] is False
    assert corr_hit["retraction_nature"] == "Correction"

    # 7. Placeholder DOIs ("unavailable") and PMID "0" must NEVER collide/match
    assert lookup_retraction_watch(doi="unavailable", pmid="0", runtime=rt) is None
    assert lookup_retraction_watch(title="Completely Clean Paper", runtime=rt) is None


def test_retraction_watch_update_atomic_and_ssrf_guarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITESIEVE_RETRACTION_WATCH_INDEX", raising=False)
    rt = Runtime(cache_dir=tmp_path)
    seen_downloads: list[tuple[str, int]] = []

    def fake_fetch(url: str, **kwargs: Any) -> tuple[bytes, str, dict[str, str]]:
        seen_downloads.append((url, int(kwargs.get("max_bytes", 0))))
        return _SAMPLE_RW_CSV.encode("utf-8"), url, {"_charset": "utf-8"}

    monkeypatch.setattr(retractions_mod, "fetch_bytes_with_meta", fake_fetch)

    first = update_retraction_watch_index(rt)
    assert seen_downloads[-1][0] == DEFAULT_RETRACTION_WATCH_URL
    assert seen_downloads[-1][1] > 0
    assert first["exists"] is True
    assert first["records"] == 7
    assert first["source"] == DEFAULT_RETRACTION_WATCH_URL

    # Second update with custom CSV URL replaces the SQLite file atomically
    smaller_csv = (
        "Record ID,Title,OriginalPaperDOI,OriginalPaperPubMedID,RetractionDOI,"
        "RetractionDate,RetractionNature,Reason\n"
        '20001,"Freshly Retracted Paper",10.1000/fresh,77777777,10.1000/fresh-ret,'
        "2025-01-01,Retraction,+Fake Peer Review;\n"
    )
    monkeypatch.setattr(
        retractions_mod,
        "fetch_bytes_with_meta",
        lambda url, **kw: (smaller_csv.encode("utf-8"), url, {"_charset": "utf-8"}),
    )
    custom_url = "https://example.org/retraction_watch.csv"
    updated = update_retraction_watch_index(rt, csv_url=custom_url)
    assert updated["records"] == 1
    assert updated["source"] == custom_url
    assert lookup_retraction_watch(doi="10.1000/fresh", runtime=rt) is not None
    assert lookup_retraction_watch(doi="10.1016/S0140-6736(20)31180-6", runtime=rt) is None
    assert list(tmp_path.glob(".tmp-rw-*")) == []

    # Real fetch_bytes_with_meta blocks SSRF private/loopback URLs without overwriting DB
    monkeypatch.undo()
    monkeypatch.delenv("CITESIEVE_RETRACTION_WATCH_INDEX", raising=False)
    monkeypatch.delenv("CITESIEVE_ALLOW_PRIVATE_SOURCES", raising=False)
    with pytest.raises(ApiRequestError, match="Blocked request"):
        update_retraction_watch_index(rt, csv_url="http://127.0.0.1/retraction_watch.csv")
    # Existing DB remains intact after failed update
    assert inspect_retraction_watch_index(rt)["records"] == 1

    # Corrupt DB degrades cleanly on inspect & lookup
    db_path = retraction_watch_index_path(rt)
    db_path.write_bytes(b"not a valid sqlite database")
    assert inspect_retraction_watch_index(rt)["exists"] is False
    assert lookup_retraction_watch(doi="10.1000/fresh", runtime=rt) is None


def test_retraction_watch_lookup_uses_readonly_uri(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITESIEVE_RETRACTION_WATCH_INDEX", raising=False)
    rt = Runtime(cache_dir=tmp_path)
    db_path = retraction_watch_index_path(rt)
    build_retraction_watch_index_from_csv(_SAMPLE_RW_CSV, db_path)

    seen_uris: list[tuple[str, bool]] = []
    real_connect = sqlite3.connect

    def spy_connect(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        seen_uris.append((str(database), bool(kwargs.get("uri", False))))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(retractions_mod.sqlite3, "connect", spy_connect)

    hit = lookup_retraction_watch(doi="10.1016/S0140-6736(20)31180-6", runtime=rt)
    assert hit is not None
    assert len(seen_uris) == 1
    assert seen_uris[0][1] is True
    assert seen_uris[0][0].startswith("file://")
    assert seen_uris[0][0].endswith("?mode=ro")
