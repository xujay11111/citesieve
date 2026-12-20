"""Conservative conference-paper corroboration across independent records."""

from __future__ import annotations

from copy import deepcopy

import pytest

from citesieve.core.corroboration import corroborating_conference_records


def records() -> list[dict]:
    return [
        {
            "source": "crossref",
            "crossref_type": "proceedings-article",
            "entry_type": "inproceedings",
            "title": "Dynamic π-Calculus: Beyond Trees",
            "authors": ["Ana García", "François Martin"],
            "author_names": [
                {"given": "Ana", "family": "García"},
                {"given": "François", "family": "Martin"},
            ],
            "year": "2024",
            "venue": "Advances in Neural Information Processing Systems 37",
            "doi": "10.1234/formal-conference.123",
            "url": "https://doi.org/10.1234/formal-conference.123",
            "retracted": False,
        },
        {
            "source": "openreview_title",
            "entry_type": "inproceedings",
            "title": "dynamic π-calculus:  Beyond Trees",
            "authors": ["Ana García", "François Martin"],
            "year": "2024",
            "venue": "NeurIPS 2024 poster",
            "openreview_venue": "NeurIPS 2024 poster",
            "url": "https://openreview.net/forum?id=abc_123",
            "metadata_route": "openreview_v2",
            "submission_only": False,
            "retracted": False,
        },
    ]


def test_strict_crossref_and_independent_openreview_records_corroborate() -> None:
    items = records()
    assert corroborating_conference_records(items)
    assert corroborating_conference_records(list(reversed(items)))
    third = deepcopy(items[1])
    third.update(
        url="https://openreview.net/forum?id=independent",
        metadata_route="dblp_via_openreview",
        venue="NeurIPS 2024",
        openreview_venue="NeurIPS 2024",
        doi=items[0]["doi"].upper(),
    )
    assert corroborating_conference_records([*items, third])
    assert not corroborating_conference_records([*items, items[1]])


@pytest.mark.parametrize(
    ("conference", "proceedings"),
    [
        ("CVPR", "2024 IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR)"),
        ("ICCV", "2024 IEEE/CVF International Conference on Computer Vision (ICCV)"),
        ("EMNLP", "Proceedings of the 2024 Conference on Empirical Methods in Natural Language Processing"),
    ],
)
def test_formal_proceedings_names_map_to_main_conference(conference: str, proceedings: str) -> None:
    items = records()
    items[0]["venue"] = proceedings
    items[1].update(venue=f"{conference} 2024 Main", openreview_venue=f"{conference} 2024 Main")
    assert corroborating_conference_records(items)


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "datacite_title"},
        {"metadata_route": "unknown"},
        {"submission_only": True},
        {"submission_only": None},
        {"venue": "NeurIPS 2024 Poster", "openreview_venue": "Submitted to NeurIPS 2024"},
        {"venue": "NeurIPS 2024 Workshop", "openreview_venue": "NeurIPS 2024 Workshop"},
        {"venue": "NeurIPS 2024 Withdrawn", "openreview_venue": "NeurIPS 2024 Withdrawn"},
        {"venue": "NeurIPS 2024", "openreview_venue": "NeurIPS 2024"},
        {"venue": "NeurIPS 2023 Poster", "openreview_venue": "NeurIPS 2023 Poster"},
        {"venue": "ICML 2024 Poster", "openreview_venue": "ICML 2024 Poster"},
        {"entry_type": "misc"},
        {"title": "Dynamic pi-Calculus: Beyond Trees"},
        {"title": "Dynamic π Calculus: Beyond Trees"},
        {"title": "Dynamic π-Calculus: Beyond Trees!"},
        {"authors": ["Ana García"]},
        {"authors": ["François Martin", "Ana García"]},
        {"authors": ["Ana García", "François M. Martin"]},
        {"authors": ["Ana García", "François Martin", "others"]},
        {"authors_complete": False},
        {"authors_incomplete": True},
        {"year": "2023"},
        {"doi": "10.1234/some-other-paper"},
        {"linked_registry_doi": "10.1234/some-other-paper"},
        {"arxiv_id": "2401.12345"},
        {"doi": "10.48550/arxiv.2401.12345"},
        {"pmid": "12345"},
        {"url": "https://example.org/forum?id=abc_123"},
        {"url": "https://openreview.net/forum?id=abc_123&conflict=1"},
        {"raw_id": "different"},
        {"retracted": True},
        {"retracted": None},
        {"metadata_conflicts": ["authors"]},
        {"status": "withdrawn"},
    ],
)
def test_openreview_conflicts_are_rejected(changes: dict) -> None:
    items = records()
    items[1].update(changes)
    assert not corroborating_conference_records(items)


@pytest.mark.parametrize(
    "changes",
    [
        {"crossref_type": "posted-content"},
        {"entry_type": "article"},
        {"venue": "Advances in Neural Information Processing Systems 38"},
        {"venue": "NeurIPS Workshop 2024"},
        {"venue": "Conference on Something 2024"},
        {"publication_dates": {"published": "2023"}},
        {"doi": "10.48550/arxiv.2401.12345", "url": "https://doi.org/10.48550/arxiv.2401.12345"},
        {"doi": ""},
        {"url": "https://doi.org/10.1234/other-paper"},
        {"author_names": [{"given": "Ana", "family": "García"}]},
        {"retraction_notice": "retraction"},
        {"metadata_conflicts": {"doi": "unresolved"}},
    ],
)
def test_crossref_conflicts_are_rejected(changes: dict) -> None:
    items = records()
    items[0].update(changes)
    assert not corroborating_conference_records(items)


@pytest.mark.parametrize("authors", [["A. García", "F. Martin"], ["Anonymous", "others"], ["Ana García", "Ana García"]])
def test_incomplete_author_names_remain_ambiguous_even_when_identical(authors: list[str]) -> None:
    items = records()
    items[0].pop("author_names")
    for record in items:
        record["authors"] = authors
    assert not corroborating_conference_records(items)


def test_every_record_must_corroborate_and_exactly_one_crossref_is_allowed() -> None:
    items = records()
    third = deepcopy(items[1])
    third["url"] = "https://openreview.net/forum?id=other"
    third["authors"] = ["Ana García", "Other Person"]
    assert not corroborating_conference_records([*items, third])
    assert not corroborating_conference_records([*items, items[0]])
    assert not corroborating_conference_records(items[:1])
    assert not corroborating_conference_records(items[1:])
    assert not corroborating_conference_records([])
