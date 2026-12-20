"""Submitted links are safe manual lookup hints, never verified evidence."""

from __future__ import annotations

from copy import deepcopy
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.core.submitted_links import (
    safe_submitted_url,
    submitted_links,
    submitted_resource,
    visible_submitted_links,
)
from citesieve.workflow.pipeline import unverified_reference, verify_reference
from citesieve.workflow.report import report_html, report_markdown


@pytest.mark.parametrize("url", [
    "http://example.com",
    "javascript:https://example.com",
    "https://localhost",
    "https://localhost.localdomain",
    "https://metadata.internal/",
    "https://shared.lan/",
    "https://host.local/",
    "https://127.0.0.1/",
    "https://127.1/",
    "https://2130706433/",
    "https://[::1]/",
    "https://user@example.com/",
    "https://user:pass@example.com/",
    "https://user%40example.com/",
    "https://example.com:99999/",
    "https://-example.com/",
    "https://example_.com/",
    "https://example.com/abc\x00",
    "https://example.com/abc\n",
    "https://example.com/abc\u202e",
    "https://example.com/abc%0a",
    "https://example.com/abc%00",
    "https://example.com/abc%7f",
    "https://example.com/abc%5c",
    "https://example.com/abc%3Cscript%3E",
    "https://example.com/abc%22",
    'https://example.com/abc"onclick=evil',
    "https://example.com/abc\\evil",
    "https://example.com/abc%",
])
def test_unsafe_submitted_links_are_rejected(url: str) -> None:
    assert safe_submitted_url(url) == ""
    assert submitted_links({"note": url}) == []


def test_distinct_links_and_declared_fields_are_preserved() -> None:
    fields = {
        "note": "See <https://Example.com/report> and https://github.com/example/project.",
        "howpublished": "Reference https://example.com/report and model card https://huggingface.co/example/model",
        "url": "https://example.org/url-field",
    }
    before = deepcopy(fields)
    assert submitted_links(fields) == [
        {"field": "note", "url": "https://Example.com/report"},
        {"field": "note", "url": "https://github.com/example/project",
         "resource": {"kind": "github_repository", "identifier": "example/project"}},
        {"field": "howpublished", "url": "https://huggingface.co/example/model",
         "resource": {"kind": "huggingface_model", "identifier": "example/model"}},
    ]
    assert fields == before
    assert submitted_links({"note": "URL:https://example.com/report"}) == [
        {"field": "note", "url": "https://example.com/report"},
    ]
    assert submitted_links({"note": "https://example.com/file."}) == [
        {"field": "note", "url": "https://example.com/file."},
    ]
    assert safe_submitted_url("https://example.com:8443/path?q=a%20b&x=1#section") == (
        "https://example.com:8443/path?q=a%20b&x=1#section"
    )


def test_pipeline_does_not_fetch_note_links_or_change_verification() -> None:
    entry = {
        "ID": "tool", "ENTRYTYPE": "misc", "title": "Example software tooling",
        "note": "https://github.com/example/project",
        "howpublished": "Model card https://huggingface.co/example/model",
    }
    original = deepcopy(entry)
    with (
        sources.use_runtime(sources.Runtime(cache_dir=None)),
        patch.object(sources, "search_crossref_title", return_value=[]),
        patch.object(sources, "search_openalex_title", return_value=[]),
        patch.object(sources, "search_arxiv_candidates", return_value=[]),
        patch.object(sources, "search_openreview", return_value=[]),
        patch.object(sources, "search_datacite_title", return_value=[]),
        patch.object(sources, "search_acl_anthology", return_value=[]),
        patch.object(sources, "search_dblp", return_value=[]),
        patch.object(sources, "search_semantic_scholar", return_value=[]),
        patch.object(sources, "search_europe_pmc", return_value=[]),
        patch.object(sources, "search_openlibrary_books", return_value=[]),
        patch.object(sources, "webpage_metadata") as webpage,
        patch.object(sources, "repository_records") as repository,
        patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")),
        patch("socket.socket.connect_ex", side_effect=AssertionError("Unexpected network access")),
    ):
        result = verify_reference(entry, lang="en")
        with patch("citesieve.workflow.pipeline.attach_submitted_links"):
            baseline = verify_reference(entry, lang="en")
    assert result["status"] in {"NOT_FOUND", "UNVERIFIED"}
    assert result["status"] == baseline["status"]
    assert result["hallucination_risk"] == baseline["hallucination_risk"]
    assert result["api_data"] is None
    assert result["source"] is None
    assert result["evidence_url"] is None
    assert result["submitted_links"] == submitted_links(entry)
    assert result["original_fields"] == original
    assert entry == original
    webpage.assert_not_called()
    repository.assert_not_called()


def test_unexpected_unverified_result_exposes_only_declared_links() -> None:
    entry = {
        "ID": "tool", "ENTRYTYPE": "misc", "title": "Tool",
        "note": "https://example.com/inherited",
        "_declared_fields": {"ID": "tool", "title": "Tool", "howpublished": "https://example.com/declared"},
    }
    result = unverified_reference(entry, RuntimeError("timeout"), lang="en")
    assert result["status"] == "UNVERIFIED"
    assert result["submitted_links"] == [{"field": "howpublished", "url": "https://example.com/declared"}]


@pytest.mark.parametrize("lang, heading", [
    ("zh", "原文声明链接（未核实）"),
    ("en", "Submitted links (unverified)"),
])
def test_reports_revalidate_links_and_render_safe_manual_links(lang: str, heading: str) -> None:
    url = "https://example.com/p(a)?foo=1&bar=2"
    ref = {
        "key": "tool",
        "status": "UNVERIFIED",
        "bib_title": "Example",
        "submitted_links": [
            {"field": "note", "url": url},
            {"field": "howpublished", "url": "https://github.com/example/project"},
            {"field": "note", "url": "javascript:alert(1)"},
            {"field": "note", "url": "https://evil.local/"},
            {"field": "note", "url": "https://example.com/path%22"},
            {"field": "url", "url": "https://example.org/undeclared"},
            {"field": "howpublished", "url": url},
        ],
        "api_data": None,
        "source": None,
    }
    report = {"references": [ref]}
    md = report_markdown(report, lang=lang)
    rendered = report_html(report, lang=lang)
    assert heading in md and heading in rendered
    assert "(https://example.com/p%28a%29?foo=1&amp;bar=2)" in md
    assert 'href="https://example.com/p(a)?foo=1&amp;bar=2" target="_blank" rel="noopener noreferrer"' in rendered
    assert 'href="https://github.com/example/project"' in rendered
    assert len(visible_submitted_links(ref)) == 2
    for forbidden in ("javascript:alert", "evil.local", "path%22", "example.org/undeclared"):
        assert forbidden not in md and forbidden not in rendered
    ref["api_data"] = {"title": "Verified"}
    assert heading not in report_markdown(report, lang=lang)
    assert heading not in report_html(report, lang=lang)
    ref["api_data"] = None
    ref["status"] = "OK"
    assert heading not in report_markdown(report, lang=lang)
    assert heading not in report_html(report, lang=lang)


@pytest.mark.parametrize(("url", "expected"), [
    ("https://github.com/openai/openai-python",
     {"kind": "github_repository", "identifier": "openai/openai-python"}),
    ("https://github.com/openai/openai-python/releases/tag/v1.2.3",
     {"kind": "github_repository", "identifier": "openai/openai-python", "revision": "v1.2.3",
      "revision_kind": "tag"}),
    ("https://github.com/example/project/commit/abcdef1234567",
     {"kind": "github_repository", "identifier": "example/project", "revision": "abcdef1234567",
      "revision_kind": "commit"}),
    ("https://github.com/example/project/releases/latest",
     {"kind": "github_repository", "identifier": "example/project"}),
    ("https://github.com/example/project/tree/main/folder",
     {"kind": "github_repository", "identifier": "example/project"}),
    ("https://huggingface.co/example/model/tree/v2",
     {"kind": "huggingface_model", "identifier": "example/model", "revision": "v2",
      "revision_kind": "ref"}),
    ("https://huggingface.co/datasets/example/dataset-v1",
     {"kind": "huggingface_dataset", "identifier": "example/dataset-v1"}),
    ("https://huggingface.co/datasets/example/dataset/resolve/main/data.csv",
     {"kind": "huggingface_dataset", "identifier": "example/dataset", "revision": "main",
      "revision_kind": "ref"}),
    ("https://nvd.nist.gov/vuln/detail/CVE-2026-62683",
     {"kind": "nvd_cve", "identifier": "CVE-2026-62683"}),
])
def test_resource_metadata_uses_only_explicit_url_and_version(url: str, expected: dict) -> None:
    assert submitted_resource(url, {}) == expected
    assert submitted_resource(url, {"version": "2.1"}) == {**expected, "declared_version": "2.1"}


@pytest.mark.parametrize("url", [
    "https://github.com.evil.example.com/example/project",
    "https://github.com:8443/example/project",
    "https://github.com/topics/python",
    "https://github.com/orgs/openai",
    "https://github.com/example/project/issues/123",
    "https://github.com/example/project/tree/%2e%2e",
    "https://github.com/example/project?redirect=https://other.example.org",
    "https://huggingface.co/docs/hub",
    "https://huggingface.co/spaces/example/demo",
    "https://huggingface.co/datasets/example",
    "https://huggingface.co/example/model-fake/unknown",
    "https://huggingface.co/example/model-",
    "https://github.com/example/project/tree/@invalid",
    "https://nvd.nist.gov/general/news/CVE-2026-62683",
    "https://nvd.nist.gov.evil.example.com/vuln/detail/CVE-2026-62683",
])
def test_unrecognized_or_ambiguous_resource_urls_remain_generic(url: str) -> None:
    assert submitted_resource(url, {}) == {}


@pytest.mark.parametrize("lang, heading, field, guidance", [
    ("zh", "原文声明链接（未核实）", "仓库标识", "推荐引用"),
    ("en", "Submitted links (unverified)", "Repository identifier", "recommended citation"),
])
def test_resource_guidance_is_recomputed_and_safely_exported(
    lang: str, heading: str, field: str, guidance: str,
) -> None:
    ref = {
        "key": "tool",
        "status": "NOT_FOUND",
        "original_fields": {"version": "1.0 <script>alert(17)</script>"},
        "submitted_links": [
            {"field": "note", "url": "https://github.com/example/project/releases/tag/v1.0",
             "resource": {"kind": "nvd_cve", "identifier": "Injected", "revision": "Wrong"}},
            {"field": "note", "url": "https://example.com/generic",
             "resource": {"kind": "github_repository", "identifier": "Injected"}},
        ],
    }
    links = visible_submitted_links(ref)
    assert links[0]["resource"] == {
        "kind": "github_repository", "identifier": "example/project",
        "revision": "v1.0", "revision_kind": "tag", "declared_version": "1.0 <script>alert(17)</script>",
    }
    assert "resource" not in links[1]
    report = {"references": [ref]}
    for rendered in (report_html(report, lang=lang), report_markdown(report, lang=lang)):
        assert heading in rendered
        assert field in rendered and guidance in rendered
        assert "example/project" in rendered and "v1.0" in rendered
        assert "Injected" not in rendered and "Wrong" not in rendered
        assert "<script>alert(17)</script>" not in rendered
