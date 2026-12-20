"""Offline reports preserve locator candidates and their conflicts."""

from __future__ import annotations

import pytest

from citesieve.workflow.report import report_html, report_markdown


@pytest.mark.parametrize("lang, label, status, original, conflict", [
    ("en", "Volume and page lookup candidates", "Conflicting candidate", "Submitted citation", "Conflicts: Pages, Authors"),
    ("zh", "卷页定位候选", "候选存在冲突", "原始引用", "冲突项: 页码, 作者"),
])
@pytest.mark.parametrize("renderer", [report_markdown, report_html])
def test_locator_export_preserves_original_locator_and_conflicting_candidate(renderer, lang, label, status, original, conflict):
    report = {"references": [{
        "key": "Example",
        "status": "UNVERIFIED",
        "original_fields": {"journal": "Phys. Rev. C", "volume": "94", "pages": "034326", "year": "2016"},
        "locator_lookup": {"state": "conflict", "records": [{
            "title": "Extended Skyrme interactions", "authors": ["Zhen Zhang", "Lie-Wen Chen"],
            "venue": "Physical Review C", "volume": "94", "article_number": "064326", "first_page": "064326",
            "year": "2016", "doi": "10.1103/physrevc.94.064326", "url": "https://doi.org/10.1103/physrevc.94.064326",
            "conflicts": ["pages", "author"], "retracted": True,
        }]},
    }]}
    result = renderer(report, lang=lang)
    for value in (label, status, original, conflict, "Phys. Rev. C", "034326", "Extended Skyrme interactions",
                  "Zhen Zhang", "Lie-Wen Chen", "Physical Review C", "064326", "10.1103/physrevc.94.064326",
                  "https://doi.org/10.1103/physrevc.94.064326", "Retracted" if lang == "en" else "已撤稿"):
        assert value in result


@pytest.mark.parametrize("renderer", [report_markdown, report_html])
@pytest.mark.parametrize("state, label", [("candidate", "Candidate for review"), ("ambiguous", "Multiple candidates"),
                                         ("empty", "No candidates found"), ("failed", "Lookup failed")])
def test_locator_lookup_states_and_untrusted_fields(renderer, state, label):
    report = {"references": [{
        "key": "Example", "status": "UNVERIFIED", "original_fields": {"journal": "Original journal"},
        "locator_lookup": {"state": state, "records": [{
            "title": "<script>alert(1)</script>", "url": "javascript:alert(1)",
            "conflicts": ["[x](javascript:bad)"],
        }] if state in {"candidate", "ambiguous"} else []},
    }]}
    result = renderer(report, lang="en")
    assert label in result
    assert "Original journal" in result
    assert "<script>alert(1)</script>" not in result
    assert "javascript:alert(1)" not in result
    if state in {"candidate", "ambiguous"}:
        assert "&lt;script&gt;" in result
