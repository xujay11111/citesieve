"""Matching source records remain inspectable in offline exports."""

from __future__ import annotations

import pytest

from citesieve.workflow.report import report_html, report_markdown


@pytest.mark.parametrize("lang, heading, route", [
    ("en", "Matching records", "DBLP via OpenReview"),
    ("zh", "多来源一致", "DBLP（经 OpenReview）"),
])
@pytest.mark.parametrize("risk, status", [("none", "OK"), ("low", "WARNING")])
def test_matching_records_are_visible_for_each_risk_level(lang, heading, route, risk, status):
    report = {"references": [{
        "key": "example",
        "status": status,
        "hallucination_risk": {"level": risk},
        "source": "crossref",
        "corroborating_records": [
            {"source": "crossref", "title": "Registry Title", "year": "2025",
             "venue": "Conference A", "doi": "10.1000/abc", "url": "https://doi.org/10.1000/abc"},
            {"source": "openreview", "title": "OpenReview Title", "year": "2026",
             "venue": "Conference B", "url": "https://openreview.net/forum?id=abc", "arxiv_id": "2501.01234"},
            {"source": "dblp", "metadata_route": "dblp_via_openreview", "title": "DBLP Title",
             "url": "https://dblp.org/rec/example"},
        ],
    }]}
    for render in (report_markdown, report_html):
        result = render(report, lang=lang)
        assert result.count(heading) == 1
        for value in ("Crossref", "OpenReview", route, "Registry Title", "OpenReview Title", "DBLP Title",
                      "2025", "2026", "Conference A", "Conference B", "10.1000/abc", "2501.01234",
                      "https://doi.org/10.1000/abc", "https://openreview.net/forum?id=abc",
                      "https://dblp.org/rec/example"):
            assert value in result


def test_matching_records_escape_untrusted_text_and_filter_unsafe_links():
    report = {"references": [{
        "key": "example",
        "status": "OK",
        "corroborating_records": [
            {"source": "crossref", "title": '<script>alert(1)</script> [click](javascript:evil)',
             "url": "javascript:alert(1)"},
            {"source": "openreview", "title": "Paper (revised)",
             "url": 'https://openreview.net/forum?id=abc&name=\"quoted\"'},
        ],
    }]}
    html = report_html(report, lang="en")
    markdown = report_markdown(report, lang="en")
    for result in (html, markdown):
        assert "<script>alert(1)</script>" not in result
        assert "&lt;script&gt;" in result
        assert "javascript:alert(1)" not in result
    assert 'href="https://openreview.net/forum?id=abc&amp;name=&quot;quoted&quot;"' in html
    assert '[click](javascript:evil)' not in markdown
    assert 'https://openreview.net/forum?id=abc&amp;name=%22quoted%22' in markdown
