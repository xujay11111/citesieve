"""Regression fixtures for static parsing of numbered PDF bibliographies."""

from unittest.mock import patch

import pytest

from citesieve.core.locator import locator_query
from citesieve.project.intake import _pdf_fields, _reference_start, preview_input
from citesieve.workflow.jobs import validate_entries


def _preview_pages(*pages: str):
    pytest.importorskip("pypdf")

    class Page:
        def __init__(self, text: str):
            self.text = text

        def extract_text(self, **_kwargs):
            return self.text

    with patch("pypdf.PdfReader") as reader:
        reader.return_value.is_encrypted = False
        reader.return_value.pages = [Page(text) for text in pages]
        return preview_input({"filename": "sample.pdf", "content_base64": "cGRm"})


def test_headingless_numbered_bibliography_ignores_body_numbered_list_and_preserves_locations():
    body_list = "\n".join(f"[{i}] A discussion item {i} with ordinary text." for i in range(1, 7))
    assert _reference_start(body_list) is None
    assert not _preview_pages(body_list)["entries"]
    refs = [f"[{i}] A. Author, Phys. Rev. C 94, 0{i}4326 (2016)." for i in range(1, 7)]
    preview = _preview_pages(body_list, "\n".join(refs[:3]), "\n".join(refs[3:]))
    entries = preview["entries"]
    assert len(entries) == 6
    assert [entry["_source_page"] for entry in entries] == [2, 2, 2, 3, 3, 3]
    assert [entry["_raw_reference"] for entry in entries] == refs
    assert all(entry["title"] == "" and entry["_extraction_review"] for entry in entries)
    assert all(locator_query(entry) for entry in entries)
    validate_entries(entries)


@pytest.mark.parametrize("raw, author, year, page", [
    ("[1] A. Einstein, Sitzungsber. K. Preuss. Akad. Wiss. 1, 688\n(1916).", "A. Einstein", "1916", "688"),
    ("[2] A. Einstein, Sitzungsber. K. Preuss. Akad. Wiss. 1, 154\n(1918).", "A. Einstein", "1918", "154"),
    ("[4] K. Schwarzschild, Sitzungsber. K. Preuss. Akad. Wiss. 1,\n189 (1916).", "K. Schwarzschild", "1916", "189"),
])
def test_historical_journal_abbreviation_remains_manual_review(raw, author, year, page):
    entry = _pdf_fields(raw, 1)
    assert entry["title"] == ""
    assert entry["author"] == author
    assert entry["journal"] == "Sitzungsber. K. Preuss. Akad. Wiss."
    assert entry["volume"] == "1" and entry["pages"] == page and entry["year"] == year
    assert entry["_unparsed_reference"] and entry["_extraction_review"]
    assert entry["_raw_reference"] == raw
    assert not locator_query(entry)
    validate_entries([entry])


def test_repeated_journal_footer_and_roster_are_excluded_from_reference_blocks():
    footer = "PRL 116, 061102 (2016) PHYSICAL REVIEW LETTERS week ending 12 FEBRUARY 2016"
    refs = [f"[{i}] A. Author, Phys. Rev. C 94, 0{i}4326 (2016)." for i in range(1, 7)]
    roster = "B. P. Abbott,1 R. Abbott,1 T. D. Abbott,2 M. R. Abernathy,1 F. Acernese,3,4 K. Ackley,5\nR. X. Adhikari,1 V. B. Adya,8 C. Affeldt,8 M. Agathos,9 K. Agatsuma,9"
    first = "\n".join(["Main paper text with no bibliography at this stage", footer, "061102-1"])
    second = "\n".join([*refs[:3], footer, "061102-2"])
    third = "\n".join([*refs[3:], roster, footer, "061102-3"])
    entries = _preview_pages(first, second, third)["entries"]
    assert len(entries) == 6
    assert [e["_raw_reference"] for e in entries] == refs
    assert [e["_source_page"] for e in entries] == [2, 2, 2, 3, 3, 3]


def test_systematic_square_glyphs_and_numbered_biomed_reference_location():
    first = "1. Kapranov P, Cawley SE: Large-scale transcriptional activity in chromosomes 21 and 22. Science 2002, 296(5569):916-919."
    second = "2. Storz G: An expanding universe of noncoding RNAs. Science 2002, 296(5571):1260-1263."
    entries = _preview_pages(("Reference list\n" + first + "\n" + second + "\nFigure legends:\nFigure 1. Caption with sufficient words.").replace(" ", "□"))["entries"]
    assert [(e["title"], e["author"], e["_source_page"]) for e in entries] == [
        ("Large-scale transcriptional activity in chromosomes 21 and 22", "Kapranov, P. and Cawley, S. E.", 1),
        ("An expanding universe of noncoding RNAs", "Storz, G.", 1),
    ]
    assert [e["_raw_reference"] for e in entries] == [first, second]


def test_wrapped_url_stays_complete_and_arxiv_identifier_is_not_a_title():
    raw = "[115] B. Abbott et al., https://dcc.ligo.org/LIGO‑P1500222/\npublic/main."
    entry = _pdf_fields(raw, 115)
    assert entry["url"] == "https://dcc.ligo.org/LIGO-P1500222/public/main"
    assert entry["_raw_reference"] == raw
    preprint = _pdf_fields("[53] A. Author, arXiv:1602.03837.", 53)
    assert preprint["title"] == "" and preprint["eprint"] == "1602.03837"
    validate_entries([entry, preprint])


@pytest.mark.parametrize("raw", [
    "[10] S. Chandrasekhar and S. L. Detweiler, Proc. R. Soc. A 344, 441 (1975).",
    "[50] R. Schilling (unpublished).",
    "[49] T. Miller et al.,inQuantum Optics, edited by P. Smith, Ser. B, Vol. 94 (1983).",
    "[117] B. Abbott et al. (Virgo Collaboration), Living Rev. Relativity 19, 1 (2016).",
])
def test_numbered_titleless_citations_do_not_search_venue_or_publication_status(raw):
    entry = _pdf_fields(raw, 1)
    assert entry["_unparsed_reference"] and not entry["title"]
    assert entry["_raw_reference"] == raw


def test_numbered_technical_report_uses_url_instead_of_identifier_fragment():
    raw = "[31] A. Smith et al., Virgo Project Technical Report No. VIR-0517A-15, 1989, https://example.org/ql/?\nc=11247."
    entry = _pdf_fields(raw, 31)
    assert not entry["title"] and entry["url"] == "https://example.org/ql/?c=11247"
    titled = _pdf_fields('[4] J. Jones, “A real work title”, Report No. A4, 1999, https://example.org/a.', 4)
    assert titled["title"] == "A real work title"
