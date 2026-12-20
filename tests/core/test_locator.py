"""Strict bibliographic locator queries and matching."""

from __future__ import annotations

import pytest

from citesieve.core.locator import (
    locator_author_lead,
    locator_author_prefix,
    locator_conflicts,
    locator_page,
    locator_query,
)


def entry_and_record() -> tuple[dict, dict]:
    return (
        {
            "ENTRYTYPE": "article",
            "title": "",
            "journal": "Phys. Rev. C",
            "volume": "94",
            "pages": "034326",
            "year": "2016",
            "author": "Z. Zhang and L.W. Chen",
        },
        {
            "source": "crossref",
            "crossref_type": "journal-article",
            "entry_type": "article",
            "title": "A nuclear physics study",
            "venue": "Physical Review C",
            "volume": "94",
            "year": "2016",
            "authors": ["Zhi Zhang", "Lie-Wen Chen"],
            "author_names": [
                {"given": "Zhi", "family": "Zhang"},
                {"given": "Lie-Wen", "family": "Chen"},
            ],
            "doi": "10.1103/PhysRevC.94.034326",
            "retracted": False,
        },
    )


def test_aps_article_number_can_be_corroborated_via_exact_doi() -> None:
    entry, record = entry_and_record()
    assert locator_query(entry) == "Physical Review C 94 034326 2016 Zhang"
    assert locator_page(record) == "034326"
    assert locator_conflicts(entry, record) == []
    record["pages"] = "034326--034335"
    assert locator_conflicts(entry, record) == []


def test_ordered_initials_and_accents_match() -> None:
    entry, record = entry_and_record()
    entry.update(
        author="P. Grangé and A. Lejeune and M. Martzolff and J.-F.Mathiot",
        volume="40", pages="1040", year="1989",
    )
    record.pop("author_names")
    record.update(
        authors=["P. Grange", "A. Lejeune", "M. Martzolff", "Jean-François Mathiot"],
        volume="40", pages="1040--1054", year="1989", doi="10.1103/PhysRevC.40.1040",
    )
    assert locator_query(entry) == "Physical Review C 40 1040 1989 Grangé"
    assert locator_conflicts(entry, record) == []
    entry["author"] = "P. Grangé and A. Lejeune and M. Martzolff and JF Mathiot"
    assert locator_conflicts(entry, record) == []


def test_international_journal_of_modern_physics_e_uses_record_article_number() -> None:
    entry, record = entry_and_record()
    entry.update(
        journal="Int. J. Mod. Phys. E", volume="26", pages="173001",
        year="2017", author="H. Müther and F. Sammarruca and Z.Y. Ma",
    )
    record.pop("author_names")
    record.update(
        venue="International Journal of Modern Physics E",
        volume="26", year="2017", authors=["Herbert Müther", "Francesca Sammarruca", "Z. Y. Ma"],
        article_number="173001", doi="10.1142/S1234567890",
    )
    assert locator_query(entry) == "International Journal of Modern Physics E 26 173001 2017 Müther"
    assert locator_conflicts(entry, record) == []
    record["article_number"] = "1730015"
    assert locator_conflicts(entry, record) == ["pages"]


@pytest.mark.parametrize(
    "changes",
    [
        {"title": "Known title"},
        {"doi": "10.1234/example"},
        {"url": "https://example.org"},
        {"eprint": "1601.12345"},
        {"volume": ""},
        {"volume": "ninety four"},
        {"journal": "Int. J. Unknown. Phys"},
        {"journal": ""},
        {"year": "2016a"},
        {"pages": "volume 034326"},
        {"author": "Zhang and Chen"},
        {"author": "Z. Zhang and others"},
        {"ENTRYTYPE": "book"},
    ],
)
def test_locator_query_requires_valid_titleless_bibliography(changes: dict) -> None:
    entry, _ = entry_and_record()
    entry.update(changes)
    assert locator_query(entry) == ""


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"venue": "Physical Review D"}, "journal"),
        ({"venue": "Physical Review C: Supplement"}, "journal"),
        ({"volume": "95"}, "volume"),
        ({"pages": "34326"}, "pages"),
        ({"year": "2015"}, "year"),
        ({"authors": ["Zhi Zhang"]}, "author"),
        ({"authors": ["Lie-Wen Chen", "Zhi Zhang"]}, "author"),
        ({"authors": ["Zhi Zhang", "L. Chen"], "author_names": None}, "author"),
        ({"authors": ["Zhi Zhang", "W. L. Chen"], "author_names": None}, "author"),
        ({"authors": ["J. Zhang", "Lie-Wen Chen"], "author_names": None}, "author"),
        ({"doi": ""}, "doi"),
        ({"doi": "https://example.org"}, "doi"),
        ({"doi": "10.48550/arxiv.1601.12345"}, "doi"),
        ({"title": ""}, "title"),
        ({"retracted": True}, "retracted"),
        ({"retracted": None}, "retracted"),
        ({"crossref_type": "posted-content"}, "type"),
        ({"source": "datacite_title"}, "source"),
        ({"metadata_conflicts": {"year": "2016/2017"}}, "metadata"),
    ],
)
def test_conflicting_or_missing_fields_prevent_locator_match(changes: dict, field: str) -> None:
    entry, record = entry_and_record()
    record.update(changes)
    assert field in locator_conflicts(entry, record)


@pytest.mark.parametrize(
    "changes",
    [
        {"doi": "10.1103/PhysRevD.94.034326"},
        {"doi": "10.1103/PhysRevC.95.034326"},
        {"doi": "10.1103/PhysRevC.94.34326"},
        {"doi": "10.1103/PhysRevC.94.034326.extra"},
        {"doi": "10.1234/PhysRevC.94.034326"},
        {"pages": "034326", "article_number": "034327"},
    ],
)
def test_doi_inference_does_not_guess_or_override_conflicts(changes: dict) -> None:
    entry, record = entry_and_record()
    record.update(changes)
    assert "pages" in locator_conflicts(entry, record)


@pytest.mark.parametrize(
    ("abbreviation", "full"),
    [
        ("Phys. Lett. B", "Physics Letters B"),
        ("Phys. Rep.", "Physics Reports"),
        ("Rev. Mod. Phys.", "Reviews of Modern Physics"),
        ("Ann. Rev. Nucl. Part. Sci.", "Annual Review of Nuclear and Particle Science"),
        ("Prog. Part. Nucl. Phys.", "Progress in Particle and Nuclear Physics"),
        ("Nucl. Sci. Tech.", "Nuclear Science and Techniques"),
        ("Sov. Phys. JETP.", "Soviet Physics JETP"),
        ("Mod. Phys. Lett. A", "Modern Physics Letters A"),
        ("J. Phys. B", "Journal of Physics B: Atomic, Molecular and Optical Physics"),
    ],
)
def test_physics_abbreviations_have_explicit_full_journal_mappings(abbreviation: str, full: str) -> None:
    entry, record = entry_and_record()
    entry["journal"] = abbreviation
    record.update(venue=full, doi="10.1234/formal-journal.123", pages="034326")
    assert locator_query(entry) == f"{full} 94 034326 2016 Zhang"
    assert locator_conflicts(entry, record) == []
    record["venue"] = full + " Supplement"
    assert "journal" in locator_conflicts(entry, record)



def test_locator_query_keeps_latex_and_unicode_surname_diacritics() -> None:
    entry, _ = entry_and_record()
    entry["author"] = r"P. Grang\'e and A. Lejeune"
    assert locator_query(entry).endswith(" Grangé")
    entry["author"] = r'H. M\"uther and F. Sammarruca'
    assert locator_query(entry).endswith(" Müther")


def test_author_lead_allows_compacted_given_names_without_changing_strict_matching() -> None:
    entry, record = entry_and_record()
    entry["author"] = "H. Müther and F. Sammarruca and Z.Y. Ma"
    record.pop("author_names")
    record["authors"] = ["Herbert Muther", "Francesca Sammarruca", "Zhongyu Ma"]
    assert locator_author_lead(entry, record)
    assert "author" in locator_conflicts(entry, record)
    record["authors"] = ["Herbert Muther", "Francesca Sammarruca", "Yang Ma"]
    assert not locator_author_lead(entry, record)
    record["authors"] = ["Herbert Muther", "Zhongyu Ma", "Francesca Sammarruca"]
    assert not locator_author_lead(entry, record)
    record["authors"] = ["Herbert Muther", "Francesca Sammarruca", "Zhongyu Zhang"]
    assert not locator_author_lead(entry, record)
    record["authors"] = ["Herbert Muther", "Francesca Sammarruca"]
    assert not locator_author_lead(entry, record)
    record["authors"] = ["Herbert Muther", "Francesca Sammarruca", "Zhongyu Ma"]
    record["authors_incomplete"] = True
    assert not locator_author_lead(entry, record)



def test_truncated_author_query_and_prefix_are_explicit_and_never_strict() -> None:
    entry, record = entry_and_record()
    entry.update(author="Z. Zhang and others", _authors_truncated=True)
    assert locator_query(entry) == "Physical Review C 94 034326 2016 Zhang"
    assert locator_author_prefix(entry, record)
    assert not locator_author_lead(entry, record)
    assert locator_conflicts(entry, record) == ["author"]
    entry["author"] = "L.W. Chen and others"
    assert not locator_author_prefix(entry, record)
    entry["author"] = "Z. Zhang and L.W. Chen and others"
    assert not locator_author_prefix(entry, record)  # Source must include omitted authors.
    entry["author"] = "Z. Zhang and others"
    record["authors_incomplete"] = True
    assert not locator_author_prefix(entry, record)
    entry["_authors_truncated"] = False
    assert not locator_query(entry)


def test_compound_family_names_and_structured_registry_names() -> None:
    entry, record = entry_and_record()
    entry["author"] = "C. Ciofi degli Atti and E. Moya de Guerra"
    record["authors"] = ["Carlo Ciofi degli Atti", "Elena Moya de Guerra"]
    record["author_names"] = [
        {"given": "Carlo", "family": "Ciofi degli Atti"},
        {"given": "Elena", "family": "Moya de Guerra"},
    ]
    assert locator_query(entry).endswith(" Ciofi degli Atti")
    assert locator_conflicts(entry, record) == []
    record["author_names"][0]["family"] = "degli Atti"
    assert "author" in locator_conflicts(entry, record)


def test_locator_keeps_article_designation_and_suffix() -> None:
    entry, record = entry_and_record()
    entry["pages"] = "034326 (R)"
    assert "034326(R)" in locator_query(entry)
    record["pages"] = "034326(R)"
    record["article_number"] = "034326"
    assert locator_page(record) == "034326(R)"
    assert locator_conflicts(entry, record) == []
    record["pages"] = "034326"
    assert locator_conflicts(entry, record) == ["pages"]
    record["article_number"] = "034327"
    assert locator_page(record) == ""
    entry["pages"] = "297c"
    assert "297C" in locator_query(entry)


@pytest.mark.parametrize(("abbreviation", "full"), [
    ("Nucl. Phys.", "Nuclear Physics"),
    ("At. Data Nucl. Data Tables", "Atomic Data and Nuclear Data Tables"),
    ("Annu. Rev. Nucl. Part. Sci.", "Annual Review of Nuclear and Particle Science"),
    ("the Astrophys. J.", "The Astrophysical Journal"),
    ("J. of Phys. G", "Journal of Physics G: Nuclear and Particle Physics"),
    ("New J. Phys.", "New Journal of Physics"),
    ("Nat. Phys.", "Nature Physics"),
    ("Eur. Phys. Lett.", "Europhysics Letters"),
    ("Euro Phys. J. A", "European Physical Journal A"),
    ("Acta Phys. Polon. B", "Acta Physica Polonica B"),
    ("Phys. Lett.", "Physics Letters"),
    ("Ann. Phys. (N. Y.)", "Annals of Physics"),
])
def test_additional_titleless_physics_journals(abbreviation: str, full: str) -> None:
    entry, record = entry_and_record()
    entry["journal"] = abbreviation
    record.update(venue=full, doi="10.1234/example", pages="034326")
    assert locator_query(entry).startswith(full + " ")
    assert not locator_conflicts(entry, record)
