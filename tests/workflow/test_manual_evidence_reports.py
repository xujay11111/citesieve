"""Regression tests for rejected candidates and original manual-review citations."""

from __future__ import annotations

import pytest

from citesieve.workflow.report import report_html, report_markdown


@pytest.mark.parametrize("render", [report_html, report_markdown])
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_manual_evidence_export(render, lang):
    rejected = {
        "selection": "rejected_identity",
        "title_similarity": 96,
        "title": "Near title <script>",
        "authors": ["Jane Doe", "John Roe"],
        "year": "2024",
        "doi": "10.1000/example",
        "source": "crossref",
    }
    report = {
        "references": [
            {
                "key": "manual",
                "status": "UNVERIFIED",
                "manual_only": True,
                "raw_reference": "Submitted original <img src=x>",
                "candidates": [
                    rejected,
                    {**rejected, "title": "below-threshold", "title_similarity": 89},
                ],
            },
            {
                "key": "matched",
                "status": "OK",
                "api_data": {"title": "Accepted"},
                "candidates": [{**rejected, "title": "hidden-for-matched"}],
            },
        ],
    }
    rendered = render(report, lang=lang)
    assert "已排除候选（待人工核实）" in rendered if lang == "zh" else "Rejected candidates (manual verification required)" in rendered
    assert "Near title &lt;script&gt;" in rendered
    assert "Jane Doe, John Roe" in rendered
    assert "2024" in rendered
    assert "10.1000/example" in rendered
    assert "Submitted original &lt;img src=x&gt;" in rendered
    assert "below-threshold" not in rendered
    assert "hidden-for-matched" not in rendered
