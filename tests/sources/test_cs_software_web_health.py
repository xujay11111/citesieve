"""Offline tests for CS sources (OpenReview v2+v1, ACL FTS5, DBLP, S2), Software/GitHub, Web/PDF, and Health."""

from __future__ import annotations

import base64
import email.message
import hashlib
import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from citesieve.sources import cs as cs_mod
from citesieve.sources import health as health_mod
from citesieve.sources import http as http_mod
from citesieve.sources import software as software_mod
from citesieve.sources import web as web_mod
from citesieve.sources.cs import (
    search_acl_anthology,
    search_dblp,
    search_openreview,
    search_semantic_scholar,
    update_acl_index,
)
from citesieve.sources.health import check_sources_health, summarize_source_failures
from citesieve.sources.http import ApiRequestError, SourceNotFound
from citesieve.sources.runtime import Runtime, SourceCoordinator, use_runtime
from citesieve.sources.software import parse_cff, readme_citations, repository_records
from citesieve.sources.web import extract_page_records, fetch_pdf_front_matter, webpage_metadata

# ── OpenReview v2 -> v1 fallback tests ────────────────────────────────────────


def test_openreview_v2_falls_back_to_v1_for_pre2023_classics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called_endpoints: list[str] = []

    def fake_http_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        called_endpoints.append(url)
        if "api2.openreview.net" in url:
            # v2 only returns an unrelated 2024 note and an anonymous blind submission
            return {
                "notes": [
                    {
                        "id": "anon1",
                        "forum": "anon1",
                        "content": {
                            "title": {"value": "An Image is Worth 16x16 Words"},
                            "authors": {"value": ["Anonymous"]},
                            "venue": {"value": "Submitted to ICLR 2025"},
                        },
                    },
                    {
                        "id": "v2other",
                        "forum": "v2other",
                        "content": {
                            "title": {"value": "Completely Unrelated 2024 Vision Paper"},
                            "authors": {"value": ["Some Author"]},
                            "venue": {"value": "ICLR 2024"},
                        },
                    },
                ]
            }
        if "api.openreview.net" in url:
            # v1 holds the pre-2023 ICLR 2021 ViT classic!
            return {
                "notes": [
                    {
                        "id": "YicbFdNTTy",
                        "forum": "YicbFdNTTy",
                        "invitation": "ICLR.cc/2021/Conference/-/Blind_Submission",
                        "content": {
                            "title": "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
                            "authors": ["Alexey Dosovitskiy", "Lucas Beyer"],
                            "venue": "ICLR 2021 Oral",
                        },
                    }
                ]
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(cs_mod, "http_get", fake_http_get)

    results = search_openreview(
        "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
        limit=5,
    )
    assert len(called_endpoints) == 2
    assert called_endpoints[0].startswith("https://api2.openreview.net")
    assert called_endpoints[1].startswith("https://api.openreview.net")
    assert results[0]["title"].startswith("An Image is Worth 16x16 Words")
    assert results[0]["year"] == "2021"
    assert results[0]["openreview_api"] == "v1"
    assert all(set(r["authors"]) != {"Anonymous"} for r in results)


def test_openreview_v2_strong_match_skips_v1(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    def fake_http_get(url: str, **kwargs: Any) -> Any:
        called.append(url)
        return {
            "notes": [
                {
                    "id": "iclr2024hit",
                    "forum": "iclr2024hit",
                    "content": {
                        "title": {"value": "Direct Preference Optimization"},
                        "authors": {"value": ["Rafael Rafailov", "Archit Sharma"]},
                        "venue": {"value": "NeurIPS 2023"},
                    },
                }
            ]
        }

    monkeypatch.setattr(cs_mod, "http_get", fake_http_get)
    results = search_openreview("Direct Preference Optimization")
    assert len(called) == 1
    assert "api2.openreview.net" in called[0]
    assert results[0]["year"] == "2023"


# ── ACL Anthology SQLite FTS5 tests ───────────────────────────────────────────


def test_acl_anthology_zero_network_when_missing_and_fts5_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITESIEVE_ACL_INDEX", raising=False)

    # Guard against ANY accidental network call during search_acl_anthology
    def forbidden_network(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("search_acl_anthology must NEVER perform network I/O!")

    monkeypatch.setattr(cs_mod, "fetch_bytes_with_meta", forbidden_network)
    monkeypatch.setattr(http_mod, "build_opener", forbidden_network)

    rt = Runtime(cache_dir=tmp_path)
    with use_runtime(rt):
        # Index missing -> returns [] immediately with zero network
        assert search_acl_anthology("BERT: Pre-training of Deep Bidirectional Transformers") == []

        sample_bib = """
@proceedings{naacl-2019-1,
    title = "Proceedings of NAACL 2019",
    year = "2019"
}

@inproceedings{devlin-etal-2019-bert,
    title = "{BERT}: Pre-training of Deep Bidirectional Transformers for Language Understanding",
    author = "Devlin, Jacob and Chang, Ming-Wei and Lee, Kenton and Toutanova, Kristina",
    booktitle = "Proceedings of the 2019 Conference of the North American Chapter of the Association for Computational Linguistics",
    year = "2019",
    doi = "10.18653/v1/N19-1423",
    url = "https://aclanthology.org/N19-1423"
}

@inproceedings{lewis-etal-2020-bart,
    title = "{BART}: Denoising Sequence-to-Sequence Pre-training for Natural Language Generation, Translation, and Comprehension",
    author = "Lewis, Mike and Liu, Yinhan",
    booktitle = "Proceedings of the 58th Annual Meeting of the Association for Computational Linguistics",
    year = "2020",
    url = "https://aclanthology.org/2020.acl-main.703"
}
"""
        summary = update_acl_index(bib_text=sample_bib)
        assert summary["count"] == 2  # @proceedings skipped
        assert summary["source"] == "inline"
        assert Path(summary["path"]).is_file()

        hits = search_acl_anthology(
            "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
            limit=3,
        )
        assert len(hits) == 1
        assert hits[0]["source"] == "acl_anthology_title"
        assert hits[0]["year"] == "2019"
        assert hits[0]["doi"] == "10.18653/v1/N19-1423"
        assert hits[0]["authors"][0] == "Jacob Devlin"


# ── DBLP & Semantic Scholar tests ─────────────────────────────────────────────


def test_dblp_parsing_and_bot_challenge_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    dblp_json = json.dumps(
        {
            "result": {
                "hits": {
                    "hit": [
                        {
                            "info": {
                                "title": "Graph Convolutional Networks.",
                                "authors": {"author": [{"text": "Wei Li 0001"}, {"text": "Max Welling"}]},
                                "year": "2017",
                                "venue": "ICLR",
                                "type": "Conference and Workshop Papers",
                                "url": "https://dblp.org/rec/conf/iclr/KipfW17",
                            }
                        }
                    ]
                }
            }
        }
    )

    monkeypatch.setattr(cs_mod, "fetch_text_with_url", lambda url, **kw: (dblp_json, url))
    hits = search_dblp("Graph Convolutional Networks")
    assert len(hits) == 1
    assert hits[0]["title"] == "Graph Convolutional Networks"
    assert hits[0]["authors"] == ["Wei Li", "Max Welling"]
    assert hits[0]["entry_type"] == "inproceedings"

    # Bot challenge triggers pause on dblp.org
    monkeypatch.setattr(
        cs_mod,
        "fetch_text_with_url",
        lambda url, **kw: ("<html><body>Please confirm you are not a bot</body></html>", url),
    )
    rt = Runtime()
    with use_runtime(rt):
        with pytest.raises(ApiRequestError, match="anti-bot"):
            search_dblp("Another Query")
        assert rt.paused_source("dblp.org") is not None


def test_semantic_scholar_api_key_header_and_multi_key_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_headers: list[dict[str, str]] = []

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> Any:
            hdrs = {k.lower(): v for k, v in req.header_items()}
            seen_headers.append(hdrs)
            if hdrs.get("x-api-key") == "s2-A":
                msg = email.message.Message()
                msg["X-RateLimit-Remaining"] = "0"
                msg["Retry-After"] = "120"
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", msg, io.BytesIO(b"{}"))
            payload = json.dumps(
                {
                    "data": [
                        {
                            "paperId": "abc",
                            "title": "LoRA: Low-Rank Adaptation of Large Language Models",
                            "authors": [{"name": "Edward J. Hu"}],
                            "year": 2021,
                            "venue": "ICLR",
                            "externalIds": {"ArXiv": "2106.09685"},
                            "url": "https://www.semanticscholar.org/paper/abc",
                        }
                    ]
                }
            ).encode("utf-8")
            resp_headers = email.message.Message()
            resp_headers["Content-Type"] = "application/json"

            class _Resp:
                status = 200
                headers = resp_headers

                def __init__(self) -> None:
                    self._buf = io.BytesIO(payload)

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

    coord = SourceCoordinator()
    rt_a = Runtime(semantic_scholar_key="s2-A", source_coordinator=coord)
    rt_b = Runtime(semantic_scholar_key="s2-B", source_coordinator=coord)

    with use_runtime(rt_a):
        with pytest.raises(ApiRequestError, match="HTTP 429"):
            search_semantic_scholar("LoRA")
        assert rt_a.paused_source("api.semanticscholar.org") is not None

    # Key s2-B MUST NOT be paused by s2-A's 429!
    with use_runtime(rt_b):
        assert rt_b.paused_source("api.semanticscholar.org") is None
        hits = search_semantic_scholar("LoRA")
        assert len(hits) == 1
        assert hits[0]["arxiv_id"] == "2106.09685"
        assert hits[0]["url"] == "https://arxiv.org/abs/2106.09685"

    assert any(h.get("x-api-key") == "s2-A" for h in seen_headers)
    assert any(h.get("x-api-key") == "s2-B" for h in seen_headers)


# ── Software / GitHub / CFF YAML bomb tests ───────────────────────────────────


def _git_blob_payload(path: str, text: str, repo: str = "org/tool") -> dict[str, Any]:
    raw = text.encode("utf-8")
    sha = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
    return {
        "type": "file",
        "encoding": "base64",
        "size": len(raw),
        "path": path,
        "sha": sha,
        "html_url": f"https://github.com/{repo}/blob/main/{path}",
        "content": base64.b64encode(raw).decode("ascii"),
    }


def test_cff_loader_rejects_yaml_bombs_duplicates_merges_and_deep_nesting() -> None:
    alias_bomb = """cff-version: 1.2.0
title: &a "lol"
authors:
  - name: *a
"""
    with pytest.raises(ValueError, match="aliases"):
        parse_cff(alias_bomb, repository="org/tool", url="https://github.com/org/tool/blob/main/CITATION.cff")

    duplicate_key = """cff-version: 1.2.0
title: "First"
title: "Second"
"""
    with pytest.raises(ValueError, match="duplicate"):
        parse_cff(duplicate_key, repository="org/tool", url="https://github.com/org/tool/blob/main/CITATION.cff")

    merge_key = """cff-version: 1.2.0
title: "Tool"
<<: {foo: bar}
"""
    with pytest.raises(ValueError, match="merged"):
        parse_cff(merge_key, repository="org/tool", url="https://github.com/org/tool/blob/main/CITATION.cff")

    deep_yaml = "cff-version: 1.2.0\ntitle: Deep\nnested: " + "[" * 45 + "1" + "]" * 45
    with pytest.raises(ValueError, match="nesting"):
        parse_cff(deep_yaml, repository="org/tool", url="https://github.com/org/tool/blob/main/CITATION.cff")


def test_github_token_header_and_sha1_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_env_test_token")
    captured_headers: list[dict[str, str]] = []

    cff_text = """cff-version: 1.2.0
title: CiteSieve CLI
version: 0.1.0
date-released: 2026-01-15
authors:
  - given-names: Alice
    family-names: Smith
"""
    cff_payload = _git_blob_payload("CITATION.cff", cff_text, repo="org/citesieve")

    def fake_fetch_text_with_url(
        url: str, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> tuple[str, str]:
        captured_headers.append(dict(headers or {}))
        if url.endswith("/contents/CITATION.cff"):
            return json.dumps(cff_payload), url
        if url.endswith("/releases?per_page=5"):
            return json.dumps([]), url
        raise SourceNotFound("HTTP 404")

    monkeypatch.setattr(software_mod, "fetch_text_with_url", fake_fetch_text_with_url)

    rt = Runtime(github_token="")
    with use_runtime(rt):
        records = repository_records("https://github.com/org/citesieve")

    assert len(records) == 1
    assert records[0]["title"] == "CiteSieve CLI"
    assert records[0]["authors"] == ["Alice Smith"]
    assert records[0]["year"] == "2026"
    assert records[0]["software_version"] == "0.1.0"
    assert all(h.get("Authorization") == "Bearer ghp_env_test_token" for h in captured_headers)

    # Tampered SHA-1 must be rejected!
    bad_payload = dict(cff_payload)
    bad_payload["sha"] = "0" * 40

    def fake_tampered(url: str, **kwargs: Any) -> tuple[str, str]:
        if url.endswith("/contents/CITATION.cff"):
            return json.dumps(bad_payload), url
        if url.endswith("/releases?per_page=5"):
            return json.dumps([]), url
        raise SourceNotFound("HTTP 404")

    monkeypatch.setattr(software_mod, "fetch_text_with_url", fake_tampered)
    with use_runtime(Runtime()):
        tampered_records = repository_records("https://github.com/org/citesieve")
    assert tampered_records == []


# ── Web & PDF tests ───────────────────────────────────────────────────────────


def test_webpage_metadata_single_pass_identity_and_conflicts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html_with_conflict = """<!doctype html><html><head>
      <title>Example Paper</title>
      <meta name="citation_title" content="Reliable Citation Auditing" />
      <meta name="citation_author" content="Alice Smith" />
      <meta name="citation_publication_date" content="2023/05/01" />
      <meta name="citation_html_url" content="https://journal.example.org/paper/42" />
      <script type="application/ld+json">
        {
          "@type": "ScholarlyArticle",
          "headline": "Reliable Citation Auditing",
          "author": [{"name": "Alice Smith"}],
          "datePublished": "2024-01-10",
          "url": "https://journal.example.org/paper/42"
        }
      </script>
      <script type="application/ld+json">
        {
          "@type": "ScholarlyArticle",
          "headline": "Unrelated Sidebar Paper",
          "author": [{"name": "Bob Other"}],
          "datePublished": "2020-01-01",
          "url": "https://journal.example.org/paper/999"
        }
      </script>
    </head><body></body></html>"""

    # Foreign sidebar URL (paper/999) MUST be filtered out; conflict on year (2023 vs 2024) flagged
    recs = extract_page_records(html_with_conflict, "https://journal.example.org/paper/42")
    assert len(recs) == 2
    assert all(r["title"] == "Reliable Citation Auditing" for r in recs)
    assert all("year" in (r.get("metadata_conflicts") or []) for r in recs)

    # Confirm webpage_metadata does NOT double-parse HTML
    feed_calls = 0
    orig_feed = web_mod._Page.feed

    def counted_feed(self: Any, data: str) -> None:
        nonlocal feed_calls
        feed_calls += 1
        orig_feed(self, data)

    monkeypatch.setattr(web_mod._Page, "feed", counted_feed)
    monkeypatch.setattr(
        web_mod,
        "fetch_text_with_url",
        lambda url, **kw: ("<html><head><title>GitHub - org/tool: Fast auditor</title></head></html>", url),
    )

    gh_meta = webpage_metadata("https://github.com/org/tool")
    assert gh_meta is not None
    assert gh_meta["metadata_route"] == "github_repository_title"
    assert gh_meta["title"] == "tool"
    assert feed_calls == 1


def test_fetch_pdf_front_matter_missing_pypdf_diagnostic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raise_missing(name: str) -> Any:
        raise ImportError("No module named 'pypdf'")

    monkeypatch.setattr(web_mod.importlib, "import_module", raise_missing)
    with pytest.raises(ApiRequestError, match=r"citesieve\[pdf\]"):
        fetch_pdf_front_matter("https://example.org/paper.pdf")


# ── Health & failure summary tests ────────────────────────────────────────────


def test_check_sources_health_and_failure_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENALEX_API_KEY", "oa-key")
    monkeypatch.delenv("SEMANTIC_SCHOLAR_API_KEY", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.delenv("CITESIEVE_ACL_INDEX", raising=False)

    rt = Runtime(cache_dir=tmp_path)
    health = check_sources_health(timeout=0.0, runtime=rt, probe=False)
    assert health["env_configured"]["openalex_api_key"] is True
    assert health["env_configured"]["semantic_scholar_api_key"] is False
    assert health["env_configured"]["github_token"] is True
    assert health["openalex_key_configured"] is True
    assert health["semantic_scholar_key_configured"] is False
    assert health["github_token_configured"] is True
    assert health["acl_index_ready"] is False
    assert health["probes_run"] is False

    # After explicitly building ACL index, health reports acl_index_ready == True
    with use_runtime(rt):
        update_acl_index(bib_text='@inproceedings{k1, title={Test Paper}, author={A B}, year={2024}}')
    health_after = check_sources_health(timeout=0.0, runtime=rt, probe=False)
    assert health_after["acl_index_ready"] is True
    assert health_after["acl_index_count"] == 1

    # Failure summary handles follow_up=None and bilingual zh/en output
    results = [
        {
            "key": "paper1",
            "status": "UNVERIFIED",
            "follow_up": None,
            "source_trace": [
                {"source": "semantic_scholar_title", "outcome": "failed", "reason": "HTTP 429 rate limited"},
                {"source": "dblp_title", "outcome": "failed", "reason": "DBLP returned an anti-bot challenge page"},
            ],
        },
        {
            "key": "paper2",
            "status": "OK",
            "follow_up": {
                "outcome": "SUPPORTED",
                "source_trace": [
                    {"source": "openalex", "outcome": "failed", "reason": "HTTP 503 timeout"},
                ],
            },
            "source_trace": [],
        },
    ]
    summary_en = summarize_source_failures(results, lang="en")
    assert summary_en["counts"] == {
        "rate_limited": 1,
        "access_denied": 1,
        "transient_access": 1,
    }
    assert summary_en["affected_entries"] == 2
    assert summary_en["unresolved_entries"] == 1
    assert "do not prove" in summary_en["note"]


def test_readme_citations_only_extracts_instructed_blocks() -> None:
    readme = """# Tool

## Example
```bibtex
@misc{ignored, title={Ignored Example}, author={Nobody}, year={2020}}
```

## Citation
If you use this software, please cite:
```bibtex
@software{citesieve2026,
  title = {CiteSieve},
  author = {Alice Smith and Bob Lee},
  year = {2026},
  url = {https://github.com/org/citesieve}
}
```
"""
    records = readme_citations(
        readme,
        repository="org/citesieve",
        url="https://github.com/org/citesieve/blob/main/README.md",
    )
    assert len(records) == 1
    assert records[0]["title"] == "CiteSieve"
    assert records[0]["citation_role"] == "software"


def test_webpage_alternate_language_link_single_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    zh_page = """<!doctype html><html><head>
      <title>说明页</title>
      <link rel="alternate" hreflang="en" href="https://docs.example.org/paper?lang=en" />
    </head><body></body></html>"""
    en_page = """<!doctype html><html><head>
      <meta name="citation_title" content="Bilingual Documentation Paper" />
      <meta name="citation_author" content="Wei Zhang" />
      <meta name="citation_publication_date" content="2025/02/01" />
    </head><body></body></html>"""

    feed_calls = 0
    orig_feed = web_mod._Page.feed

    def counted_feed(self: Any, data: str) -> None:
        nonlocal feed_calls
        feed_calls += 1
        orig_feed(self, data)

    monkeypatch.setattr(web_mod._Page, "feed", counted_feed)
    monkeypatch.setattr(
        web_mod,
        "fetch_text_with_url",
        lambda url, **kw: (en_page if "lang=en" in url else zh_page, url),
    )

    rec = webpage_metadata("https://docs.example.org/paper")
    assert rec is not None
    assert rec["title"] == "Bilingual Documentation Paper"
    assert rec["year"] == "2025"
    # Parsed zh_page once + en_page once = 2 total (NOT 3!)
    assert feed_calls == 2


def test_fetch_pdf_front_matter_parsing_and_metadata_caching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeBox:
        height = 800.0

    class _FakePage:
        mediabox = _FakeBox()

        def get_contents(self) -> None:
            return None

        def extract_text(self, visitor_text: Any = None) -> str:
            if visitor_text is not None:
                visitor_text("Auditing Academic Citations at Scale", [1, 0, 0, 1, 72, 700], [1, 0, 0, 1, 0, 0], None, 18.0)
                visitor_text("Alice Smith, Bob Jones", [1, 0, 0, 1, 72, 660], [1, 0, 0, 1, 0, 0], None, 12.0)
                visitor_text("Published: 2024-05-10", [1, 0, 0, 1, 72, 620], [1, 0, 0, 1, 0, 0], None, 10.0)
            return "arXiv:2405.01234v1 [cs.CL] 10 May 2024\nAuditing Academic Citations at Scale"

    class _FakeReader:
        is_encrypted = False
        pages = [_FakePage()]

        def __init__(self, stream: Any) -> None:
            assert stream.read(5) == b"%PDF-"

    class _FakePyPdfModule:
        PdfReader = _FakeReader

    fetch_count = 0

    def fake_fetch_bytes(url: str, **kwargs: Any) -> tuple[bytes, str, dict[str, str]]:
        nonlocal fetch_count
        fetch_count += 1
        return b"%PDF-1.7\nfake-bytes", url, {"content-type": "application/pdf"}

    monkeypatch.setattr(web_mod.importlib, "import_module", lambda name: _FakePyPdfModule())
    monkeypatch.setattr(web_mod, "fetch_bytes_with_meta", fake_fetch_bytes)

    rt = Runtime(cache_dir=tmp_path)
    with use_runtime(rt):
        rec1 = fetch_pdf_front_matter("https://example.org/report.pdf")
        assert rec1 is not None
        assert rec1["title"] == "Auditing Academic Citations at Scale"
        assert rec1["authors"] == ["Alice Smith", "Bob Jones"]
        assert rec1["year"] == "2024"
        assert rec1["arxiv_id"] == "2405.01234v1"
        assert fetch_count == 1

        # Second call hits cached parsed metadata without re-downloading PDF bytes
        rec2 = fetch_pdf_front_matter("https://example.org/report.pdf")
        assert rec2 == rec1
        assert fetch_count == 1
        assert rt.cache_hits == 1


def test_check_sources_health_with_mocked_probes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeProbeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 5.0) -> Any:
            if "api.crossref.org" in req.full_url:
                raise urllib.error.HTTPError(
                    req.full_url, 405, "Method Not Allowed", email.message.Message(), io.BytesIO(b"")
                )
            if "api.semanticscholar.org" in req.full_url:
                raise urllib.error.HTTPError(
                    req.full_url, 429, "Too Many Requests", email.message.Message(), io.BytesIO(b"")
                )
            if "dblp.org" in req.full_url:
                raise urllib.error.URLError("DNS lookup failed")

            class _OkResp:
                status = 200

                def read(self, amt: int = -1) -> bytes:
                    return b"ok"

                def __enter__(self) -> _OkResp:
                    return self

                def __exit__(self, *args: Any) -> None:
                    return None

            return _OkResp()

    monkeypatch.setattr(health_mod, "build_opener", lambda **kwargs: _FakeProbeOpener())

    rt = Runtime(cache_dir=tmp_path)
    report = check_sources_health(timeout=2.0, runtime=rt, probe=True)
    assert report["probes_run"] is True
    assert report["sources"]["crossref"]["reachable"] is True
    assert report["sources"]["datacite"]["reachable"] is True
    assert report["sources"]["semantic_scholar"]["status"] == "rate_limited"
    assert report["sources"]["dblp"]["status"] == "unreachable"


def test_openreview_health_probe_uses_search_endpoint_and_v1_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_openreview_requests: list[tuple[str, str, dict[str, str]]] = []

    class _FakeFallbackProbeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 5.0) -> Any:
            hdrs = {k.lower(): v for k, v in req.header_items()}
            if "openreview.net" in req.full_url:
                seen_openreview_requests.append((req.get_method(), req.full_url, hdrs))
            if "api2.openreview.net" in req.full_url:
                raise urllib.error.HTTPError(
                    req.full_url, 403, "Forbidden", email.message.Message(), io.BytesIO(b"")
                )

            class _OkResp:
                status = 200

                def read(self, amt: int = -1) -> bytes:
                    return b'{"notes": []}'

                def __enter__(self) -> _OkResp:
                    return self

                def __exit__(self, *args: Any) -> None:
                    return None

            return _OkResp()

    monkeypatch.setattr(health_mod, "build_opener", lambda **kwargs: _FakeFallbackProbeOpener())

    rt = Runtime(cache_dir=tmp_path)
    report = check_sources_health(timeout=2.0, runtime=rt, probe=True)

    assert len(seen_openreview_requests) == 2
    v2_method, v2_url, v2_hdrs = seen_openreview_requests[0]
    v1_method, v1_url, v1_hdrs = seen_openreview_requests[1]
    assert v2_method == "GET"
    assert v2_url.startswith("https://api2.openreview.net/notes/search?")
    assert v2_hdrs.get("accept") == "application/json"
    assert v1_method == "GET"
    assert v1_url.startswith("https://api.openreview.net/notes/search?")
    assert v1_hdrs.get("accept") == "application/json"

    or_status = report["sources"]["openreview"]
    assert or_status["reachable"] is True
    assert or_status["status"] == "ok"
    assert or_status["probed_url"] == v1_url



def test_source_failure_summary_treats_read_deadline_as_retryable() -> None:
    trace = {
        "source": "dblp_title",
        "outcome": "failed",
        "reason": "HTTP response read deadline exceeded",
    }
    summary = summarize_source_failures(
        [{
            "key": "paper",
            "status": "UNVERIFIED",
            "source_trace": [trace],
            "follow_up": {"source_trace": [trace]},
        }],
        lang="en",
    )
    assert summary["counts"] == {"transient_access": 1}
    [failure] = summary["items"]
    assert failure["potentially_retryable"]
    assert summary["unresolved_entries"] == 1


# ── OpenReview Status/Gating, DBLP ee List, ACL URI Encoding, S2 Abstract, Caching, & GROBID SSRF ──


def test_openreview_withdrawn_rejected_status_and_v1_gating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    withdrawn_note = {
        "id": "w1",
        "forum": "w1",
        "content": {
            "title": {"value": "Withdrawn Paper"},
            "authors": {"value": ["Alice Smith"]},
            "venue": {"value": "ICLR 2024 Conference Withdrawn Submission"},
            "venueid": {"value": "ICLR.cc/2024/Conference/Withdrawn_Submission"},
        },
    }
    rejected_note = {
        "id": "r1",
        "forum": "r1",
        "content": {
            "title": {"value": "Desk Rejected Paper"},
            "authors": {"value": ["Bob Lee"]},
            "venue": {"value": "NeurIPS 2024 Desk Rejected"},
            "venueid": {"value": "NeurIPS.cc/2024/Conference/Rejected_Submission"},
        },
    }
    rec_w = cs_mod._openreview_record(withdrawn_note, api_version="v2")
    assert rec_w["withdrawn"] is True
    assert rec_w["submission_only"] is True
    assert rec_w["entry_type"] == "misc"

    rec_r = cs_mod._openreview_record(rejected_note, api_version="v2")
    assert rec_r["withdrawn"] is True
    assert rec_r["submission_only"] is True
    assert rec_r["entry_type"] == "misc"

    # Skip v1 fallback when query has year >= 2024
    called: list[str] = []

    def fake_or_get(url: str, **kwargs: Any) -> Any:
        called.append(url)
        return {"notes": []}

    monkeypatch.setattr(cs_mod, "http_get", fake_or_get)
    assert search_openreview("Benchmarking LLMs in 2025") == []
    assert len(called) == 1
    assert "api2.openreview.net" in called[0]

    called.clear()
    assert search_openreview("Some Recent Paper", year=2024) == []
    assert len(called) == 1

    # Skip v1 fallback when v2 raises ApiRequestError (rate limit / error)
    called.clear()

    def fake_or_rate_limited(url: str, **kwargs: Any) -> Any:
        called.append(url)
        raise ApiRequestError("HTTP 429 rate limited")

    monkeypatch.setattr(cs_mod, "http_get", fake_or_rate_limited)
    with pytest.raises(ApiRequestError, match="HTTP 429"):
        search_openreview("Old Paper Title")
    assert len(called) == 1


def test_dblp_ee_list_and_acl_special_chars_path_and_s2_abstract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # DBLP ee as list when url is absent
    rec = cs_mod._dblp_record(
        {
            "title": "Multi-Link Paper.",
            "authors": {"author": [{"text": "Ada Lovelace"}]},
            "year": "2024",
            "ee": ["https://doi.org/10.1000/dblp-list", "https://arxiv.org/abs/2401.00001"],
        }
    )
    assert rec["url"] == "https://doi.org/10.1000/dblp-list"

    # ACL SQLite index inside directory containing '#' and '?' characters
    weird_dir = tmp_path / "cache#1?v=2"
    rt = Runtime(cache_dir=weird_dir)
    with use_runtime(rt):
        update_acl_index(
            bib_text='@inproceedings{k1, title={Encoded URI ACL Paper}, author={Ada Lovelace}, year={2024}}'
        )
        info = cs_mod.inspect_acl_index()
        assert info["ready"] is True
        assert info["count"] == 1
        hits = search_acl_anthology("Encoded URI ACL Paper")
        assert len(hits) == 1
        assert hits[0]["title"] == "Encoded URI ACL Paper"

    # Semantic Scholar requests & preserves abstract field + fetch_semantic_scholar_paper
    seen_fields: list[str] = []

    def fake_s2_get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        seen_fields.append(str((params or {}).get("fields") or ""))
        paper = {
            "paperId": "p1",
            "title": "S2 Abstract Paper",
            "authors": [{"name": "Ada Lovelace"}],
            "year": 2024,
            "venue": "ICML",
            "abstract": "Detailed Semantic Scholar abstract text.",
            "externalIds": {"DOI": "10.1000/s2-abs"},
        }
        if "/paper/search" in url:
            return {"data": [paper]}
        return paper

    monkeypatch.setattr(cs_mod, "http_get", fake_s2_get)
    s2_hits = search_semantic_scholar("S2 Abstract Paper")
    assert "abstract" in seen_fields[0]
    assert s2_hits[0]["abstract"] == "Detailed Semantic Scholar abstract text."

    s2_one = cs_mod.fetch_semantic_scholar_paper("DOI:10.1000/s2-abs")
    assert s2_one is not None
    assert s2_one["source"] == "semantic_scholar"
    assert s2_one["abstract"] == "Detailed Semantic Scholar abstract text."


def test_webpage_metadata_and_github_404_caching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web_calls = 0

    def fake_web_fetch(url: str, **kw: Any) -> tuple[str, str]:
        nonlocal web_calls
        web_calls += 1
        if "missing" in url:
            raise SourceNotFound("HTTP 404")
        return "<html><head><title>Cached Page Title</title></head></html>", url

    monkeypatch.setattr(web_mod, "fetch_text_with_url", fake_web_fetch)
    rt = Runtime(cache_dir=tmp_path)
    with use_runtime(rt):
        r1 = webpage_metadata("https://example.org/cached-page")
        r2 = webpage_metadata("https://example.org/cached-page")
        assert r1 == r2
        assert r1 is not None and r1["title"] == "Cached Page Title"
        assert web_calls == 1

        # 404 negative cache for webpage_metadata
        assert webpage_metadata("https://example.org/missing-page") is None
        assert webpage_metadata("https://example.org/missing-page") is None
        assert web_calls == 2

    # GitHub _github_json negative 404 cache
    gh_calls = 0

    def fake_gh_fetch(url: str, **kw: Any) -> tuple[str, str]:
        nonlocal gh_calls
        gh_calls += 1
        raise SourceNotFound("HTTP 404")

    monkeypatch.setattr(software_mod, "fetch_text_with_url", fake_gh_fetch)
    with use_runtime(rt):
        assert software_mod._github_json("org/repo", "contents/CITATION.cff") is None
        assert software_mod._github_json("org/repo", "contents/CITATION.cff") is None
        assert gh_calls == 1


def test_grobid_redirect_handler_blocks_metadata_and_health_passes_openalex_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    # 1. _validate_grobid_url blocks metadata.google.internal, link-local, and fails closed on DNS errors
    for bad in (
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fe80::1]/",
        "http://0.0.0.0:8070/",
        "http://224.0.0.1:8070/",
    ):
        with pytest.raises(ApiRequestError, match="Blocked"):
            health_mod._validate_grobid_url(bad)

    monkeypatch.setattr(
        health_mod.socket,
        "getaddrinfo",
        lambda *a, **kw: (_ for _ in ()).throw(socket.gaierror("DNS fail")),
    )
    with pytest.raises(ApiRequestError, match="unresolvable"):
        health_mod._validate_grobid_url("http://nonexistent.grobid.invalid:8070/api/isalive")

    # RFC1918 and loopback remain allowed
    assert health_mod._validate_grobid_url("http://127.0.0.1:8070/api/isalive") == "127.0.0.1"
    assert health_mod._validate_grobid_url("http://10.0.0.5:8070/api/isalive") == "10.0.0.5"

    # 2. _GrobidRedirectHandler blocks 302 -> 169.254.169.254 BEFORE following the hop!
    followed_urls: list[str] = []

    class _RedirectingGrobidHTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request) -> Any:
            followed_urls.append(req.full_url)
            if "127.0.0.1" in req.full_url:
                headers = email.message.Message()
                headers["Location"] = "http://169.254.169.254/latest/meta-data/"
                return self.parent.error("http", req, io.BytesIO(b""), 302, "Found", headers)
            raise AssertionError(f"SSRF hop should NEVER be followed: {req.full_url}")

    opener = urllib.request.build_opener(
        _RedirectingGrobidHTTPHandler(),
        health_mod._GrobidRedirectHandler(),
    )
    monkeypatch.setattr(health_mod, "build_opener", lambda **kwargs: opener)
    probe = health_mod._probe_grobid("http://127.0.0.1:8070", timeout=2.0)
    assert probe["reachable"] is False
    assert "Blocked" in probe["error"]
    assert followed_urls == ["http://127.0.0.1:8070/api/isalive"]

    # 3. _probe_url_once passes OpenAlex api_key + mailto AND scrubs key from exception strings
    seen_oa_urls: list[str] = []

    class _FailingOAOpener:
        def open(self, req: urllib.request.Request, timeout: float = 5.0) -> Any:
            seen_oa_urls.append(req.full_url)
            raise urllib.error.URLError(f"failed reaching {req.full_url}")

    monkeypatch.setattr(health_mod, "build_opener", lambda **kwargs: _FailingOAOpener())
    monkeypatch.setattr(
        http_mod.socket,
        "getaddrinfo",
        lambda host, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 0))],
    )
    rt = Runtime(openalex_key="OA_SECRET_PROBE_KEY", email="researcher@univ.edu")
    oa_res = health_mod._probe_url_once(
        "openalex",
        host="api.openalex.org",
        url="https://api.openalex.org/works?per-page=1",
        method="HEAD",
        timeout=2.0,
        runtime=rt,
    )
    assert len(seen_oa_urls) == 1
    assert "api_key=OA_SECRET_PROBE_KEY" in seen_oa_urls[0]
    assert "mailto=researcher%40univ.edu" in seen_oa_urls[0]
    assert "OA_SECRET_PROBE_KEY" not in oa_res["error"]
    assert "[REDACTED]" in oa_res["error"]
