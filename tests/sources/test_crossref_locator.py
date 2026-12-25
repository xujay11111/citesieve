"""Crossref bibliographic locator search and scoped fallback."""

from __future__ import annotations

from typing import Any

import pytest

from citesieve.sources import registries as registries_mod
from citesieve.sources import search_crossref_locator
from citesieve.sources.http import ApiRequestError


def _payload(venue: str, volume: str, doi: str = "10.1103/PhysRevC.94.034326") -> dict:
    return {
        "status": "ok",
        "message": {
            "items": [{
                "title": ["Study of nuclear matter"],
                "container-title": [venue],
                "volume": volume,
                "DOI": doi,
                "author": [{"given": "Z.", "family": "Zhang"}],
                "issued": {"date-parts": [[2016]]},
                "type": "journal-article",
            }],
        },
    }


def test_locator_fallback_uses_modern_prc_issn_and_splits_author(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def fake_http_get(url: str, **kwargs: Any) -> dict:
        calls.append((url, kwargs))
        if len(calls) == 1:
            return _payload("Physical Review D", "94")
        return _payload("Physical Review C", "94")

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)
    records = search_crossref_locator("Physical Review C 94 034326 2016 Zhang")
    assert calls == [
        (
            "https://api.crossref.org/works",
            {
                "params": {
                    "query.bibliographic": "Physical Review C 94 034326 2016 Zhang",
                    "rows": 5,
                    "select": registries_mod._CROSSREF_SELECT,
                },
                "timeout": 15.0,
            },
        ),
        (
            "https://api.crossref.org/works",
            {
                "params": {
                    "query.bibliographic": "Physical Review C 94 034326 2016",
                    "query.author": "Zhang",
                    "rows": 5,
                    "filter": "issn:2469-9985",
                },
                "timeout": 15.0,
            },
        ),
    ]
    assert records[0]["source"] == "crossref"
    assert records[0]["venue"] == "Physical Review C"
    assert records[0]["volume"] == "94"


@pytest.mark.parametrize(
    ("query", "venue", "volume"),
    [
        ("Physical Review C 94 034326 2016 Zhang", "Physical Review C", "94"),
        ("Physical Review C 94 034326 2016 Zhang", "Phys. Rev. C", "94"),
        ("Physical Review C 40 1040 1989 Grange", "Physical Review D", "94"),
        ("Physics Letters B 94 341 2016 Zhang", "Physical Review C", "95"),
    ],
)
def test_locator_only_falls_back_for_modern_prc_missing_same_volume(
    monkeypatch: pytest.MonkeyPatch, query: str, venue: str, volume: str,
) -> None:
    calls = []

    def fake_http_get(url: str, **kwargs: Any) -> dict:
        calls.append(kwargs)
        return _payload(venue, volume)

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)
    assert search_crossref_locator(query)
    assert len(calls) == 1


def test_empty_locator_fallback_preserves_original_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    payloads = iter((_payload("Physical Review C", "93"), {"message": {"items": []}}))
    monkeypatch.setattr(
        "citesieve.sources.registries.http_get", lambda *_args, **_kwargs: next(payloads)
    )
    records = search_crossref_locator("Physical Review C 94 034326 2016 Zhang")
    assert records[0]["volume"] == "93"


def test_locator_propagates_adapter_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def fake_http_get(url: str, **kwargs: Any) -> dict:
        calls.append(kwargs)
        if len(calls) == 2:
            raise ApiRequestError("Crossref timed out")
        return _payload("Physical Review D", "94")

    monkeypatch.setattr("citesieve.sources.registries.http_get", fake_http_get)
    with pytest.raises(ApiRequestError, match="Crossref timed out"):
        search_crossref_locator("Physical Review C 94 034326 2016 Zhang")
