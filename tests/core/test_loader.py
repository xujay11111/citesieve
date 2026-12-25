"""Unit and edge-case tests for citesieve.core.loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from citesieve.core.loader import (
    BibInput,
    inspect_bib,
    load_bib,
    mask_bib_comments,
    resolve_inheritance,
)


def test_mask_bib_comments_preserves_offsets_and_in_entry_percents() -> None:
    raw = (
        "% leading comment line\n"
        "@comment{ignored block\nspanning two lines}\n"
        "@article{k1,\n"
        "  title = {100% Accuracy},\n"
        "  url = {https://example.com/a%20b},\n"
        "  year = {2024}\n"
        "}\n"
        "% trailing comment\n"
    )
    masked = mask_bib_comments(raw)
    assert len(masked) == len(raw)
    assert masked.count("\n") == raw.count("\n")
    assert "leading comment" not in masked
    assert "ignored block" not in masked
    assert "100% Accuracy" in masked
    assert "a%20b" in masked


def test_inspect_bib_exact_spans_and_metadata(tmp_path: Path) -> None:
    raw = (
        "% File header comment\n"
        "@string{neurips = {NeurIPS}}\n\n"
        "@article{first2024,\n"
        "  title = {First {Paper} on \\emph{Verification}},\n"
        "  author = {Alice Smith and Bob Jones},\n"
        "  journal = neurips,\n"
        "  year = {2024}\n"
        "}\n\n"
        "@inproceedings(second2023,\n"
        '  title = "A ) Quote Inside Quotes",\n'
        '  author = "Wei Li",\n'
        '  date = "2023-07-15"\n'
        ")\n"
    )
    bib = tmp_path / "refs.bib"
    bib.write_text(raw, encoding="utf-8")

    parsed = inspect_bib(bib)
    assert isinstance(parsed, BibInput)
    assert parsed.raw_text == raw
    assert not parsed.diagnostics
    assert len(parsed.entries) == 2

    first, second = parsed.entries
    assert first["ID"] == "first2024"
    assert first["title"] == "First Paper on Verification"
    assert first["journal"] == "NeurIPS"
    assert raw[first["_start_offset"] : first["_end_offset"]].startswith("@article{first2024,")
    assert raw[first["_start_offset"] : first["_end_offset"]].endswith("}")
    assert first["_line_start"] == 4
    assert first["_line_end"] == 9
    assert first["_source_file"] == str(bib.resolve())
    assert "title" in first["_declared_fields"]
    assert first["_inherited_fields"] == {}

    assert second["ID"] == "second2023"
    assert second["year"] == "2023"
    assert raw[second["_start_offset"] : second["_end_offset"]].startswith("@inproceedings(second2023,")
    assert raw[second["_start_offset"] : second["_end_offset"]].endswith(")")
    assert second["_line_start"] == 11
    assert second["_line_end"] == 15


def test_inspect_bib_utf8_bom_preserves_slice_offsets(tmp_path: Path) -> None:
    body = "@article{bom2025,\n  title = {UTF-8 BOM Entry},\n  year = {2025}\n}\n"
    bib = tmp_path / "bom.bib"
    bib.write_text("\ufeff" + body, encoding="utf-8")

    parsed = inspect_bib(str(bib))
    assert len(parsed.entries) == 1
    entry = parsed.entries[0]
    assert parsed.raw_text[entry["_start_offset"] : entry["_end_offset"]] == body.strip()
    assert entry["_start_offset"] == 1


def test_inspect_bib_duplicate_keys_distinct_spans(tmp_path: Path) -> None:
    raw = (
        "@article{dup, title={One}, year={2021}}\n"
        "@article{dup, title={Two}, year={2022}}\n"
    )
    bib = tmp_path / "dup.bib"
    bib.write_text(raw, encoding="utf-8")

    parsed = inspect_bib(bib)
    assert any(d["code"] == "DUPLICATE_KEY" for d in parsed.diagnostics)
    assert len(parsed.entries) == 2
    first, second = parsed.entries
    assert first["_line_start"] == 1
    assert second["_line_start"] == 2
    assert parsed.raw_text[first["_start_offset"] : first["_end_offset"]] == "@article{dup, title={One}, year={2021}}"
    assert parsed.raw_text[second["_start_offset"] : second["_end_offset"]] == "@article{dup, title={Two}, year={2022}}"


def test_crossref_inherits_container_fields_without_parent_doi_or_title(tmp_path: Path) -> None:
    bib = tmp_path / "crossref.bib"
    bib.write_text(
        "@proceedings{conf2025,title={Example Conference},year={2025},doi={10.1000/container}}\n"
        "@inproceedings{paper2025,title={My Paper},author={Alice Smith},crossref={conf2025}}\n",
        encoding="utf-8",
    )
    parsed = inspect_bib(bib)
    assert not parsed.diagnostics
    child = next(e for e in parsed.entries if e["ID"] == "paper2025")
    assert child["title"] == "My Paper"
    assert child["booktitle"] == "Example Conference"
    assert child["year"] == "2025"
    assert "doi" not in child
    assert "year" not in child["_declared_fields"]
    assert child["_inherited_fields"]["year"]["key"] == "conf2025"


def test_nested_xdata_inheritance_and_last_template_wins(tmp_path: Path) -> None:
    bib = tmp_path / "xdata.bib"
    bib.write_text(
        "@xdata{base,date={2023-05-10},journal={Old Journal}}\n"
        "@xdata{mid,xdata={base}}\n"
        "@xdata{override,journal={New Journal}}\n"
        "@article{paper,title={My Paper},author={Alice Smith},xdata={mid,override}}\n",
        encoding="utf-8",
    )
    parsed = inspect_bib(bib)
    assert not parsed.diagnostics
    child = next(e for e in parsed.entries if e["ID"] == "paper")
    assert child["year"] == "2023"
    assert child["journal"] == "New Journal"
    assert child["_inherited_fields"]["year"]["key"] == "base"
    assert child["_inherited_fields"]["year"]["via"] == ["mid", "base"]
    assert child["_inherited_fields"]["journal"]["key"] == "override"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("@article{p,title={P},crossref={missing}}", "MISSING_INHERITANCE_PARENT"),
        ("@xdata{a,xdata={b}}\n@xdata{b,xdata={a}}\n@article{p,xdata={a}}", "INHERITANCE_CYCLE"),
        ("@xdata{a,year={2025}}\n@xdata{a,year={2024}}\n@article{p,xdata={a}}", "AMBIGUOUS_INHERITANCE_PARENT"),
        ("@article{parent,title={Parent}}\n@article{p,xdata={parent}}", "INVALID_XDATA_PARENT"),
    ],
)
def test_inheritance_diagnostics(tmp_path: Path, text: str, code: str) -> None:
    bib = tmp_path / "bad.bib"
    bib.write_text(text, encoding="utf-8")
    parsed = inspect_bib(bib, lang="en")
    assert any(diag["code"] == code for diag in parsed.diagnostics)


def test_cross_file_resolve_inheritance_and_load_bib(tmp_path: Path) -> None:
    f1 = tmp_path / "papers.bib"
    f2 = tmp_path / "templates.bib"
    f1.write_text("@article{p1,title={Paper},author={Jane Doe},xdata={tmpl}}\n", encoding="utf-8")
    f2.write_text("@xdata{tmpl,year={2024},journal={Nature}}\n", encoding="utf-8")

    entries = load_bib(f1, resolve_inherited_fields=False) + load_bib(
        f2, resolve_inherited_fields=False
    )
    diags: list[dict] = []
    resolved = resolve_inheritance(entries, diagnostics=diags, lang="en")
    assert resolved is entries
    assert not diags
    paper = next(e for e in resolved if e["ID"] == "p1")
    assert paper["year"] == "2024"
    assert paper["journal"] == "Nature"


def test_inspect_bib_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        inspect_bib(tmp_path / "does_not_exist.bib")


def test_inspect_bib_empty_and_unparsed_diagnostics(tmp_path: Path) -> None:
    empty_bib = tmp_path / "empty.bib"
    empty_bib.write_text("% only comments\n", encoding="utf-8")
    parsed_empty = inspect_bib(empty_bib, lang="en")
    assert not parsed_empty.entries
    assert any(d["code"] == "NO_ENTRIES" for d in parsed_empty.diagnostics)

    broken_bib = tmp_path / "broken.bib"
    broken_bib.write_text('@article{bad, title = "Unbalanced } brace"}\n', encoding="utf-8")
    parsed_broken = inspect_bib(broken_bib, lang="en")
    assert any(d["code"] == "UNPARSED_ENTRY" for d in parsed_broken.diagnostics)


def test_crossref_periodical_maps_title_to_journal(tmp_path: Path) -> None:
    bib = tmp_path / "periodical.bib"
    bib.write_text(
        "@periodical{per2024, title={Journal of Testing}, year={2024}}\n"
        "@article{art2024, title={Article Title}, author={Jane Doe}, crossref={per2024}}\n",
        encoding="utf-8",
    )
    parsed = inspect_bib(bib)
    art = next(e for e in parsed.entries if e["ID"] == "art2024")
    assert art["journal"] == "Journal of Testing"
    assert art["year"] == "2024"
    assert art["_inherited_fields"]["journal"]["key"] == "per2024"


def test_case_insensitive_crossref_and_xdata_resolution(tmp_path: Path) -> None:
    bib = tmp_path / "case.bib"
    bib.write_text(
        "@proceedings{Proc2024, title={Example Conference}, year={2024}}\n"
        "@xdata{TmplA, publisher={ACM}}\n"
        "@inproceedings{paper2024, title={My Paper}, author={Alice Smith}, crossref={proc2024}, xdata={tmpla}}\n",
        encoding="utf-8",
    )
    parsed = inspect_bib(bib, lang="en")
    assert not parsed.diagnostics
    child = next(e for e in parsed.entries if e["ID"] == "paper2024")
    assert child["booktitle"] == "Example Conference"
    assert child["year"] == "2024"
    assert child["publisher"] == "ACM"
    assert child["_inherited_fields"]["booktitle"]["key"] == "Proc2024"
    assert child["_inherited_fields"]["publisher"]["key"] == "TmplA"


def test_loader_encoding_fallback_cp1252_and_latin1_with_warning(tmp_path: Path) -> None:
    # CP1252 with curly quotes (\x93/\x94) and u-umlaut (\xfc)
    cp1252_bib = tmp_path / "cp1252.bib"
    cp1252_bib.write_bytes(
        b'@article{muller2024, title={\x93Deep Learning\x94}, author={Hans M\xfcller}, year={2024}}\n'
    )
    parsed_cp = inspect_bib(cp1252_bib, lang="en")
    assert len(parsed_cp.entries) == 1
    assert "Müller" in parsed_cp.entries[0]["author"]
    enc_diags = [d for d in parsed_cp.diagnostics if d["code"] == "ENCODING_FALLBACK"]
    assert len(enc_diags) == 1
    assert enc_diags[0]["severity"] == "warning"
    assert enc_diags[0]["encoding"] == "cp1252"

    # Raw Latin-1 byte (\x81 is undefined in CP1252) falls back to latin-1
    latin1_bib = tmp_path / "latin1.bib"
    latin1_bib.write_bytes(b"@article{lat2024, title={Note \x81 Entry}, year={2024}}\n")
    parsed_lat = inspect_bib(latin1_bib, lang="zh")
    assert len(parsed_lat.entries) == 1
    lat_diags = [d for d in parsed_lat.diagnostics if d["code"] == "ENCODING_FALLBACK"]
    assert len(lat_diags) == 1
    assert lat_diags[0]["encoding"] == "latin-1"


def test_loader_biblatex_date_slash_separators(tmp_path: Path) -> None:
    bib = tmp_path / "dates.bib"
    bib.write_text(
        "@article{range1, title={Range One}, date={2024/2025}}\n"
        "@article{range2, title={Range Two}, date={2023-05/2023-06}}\n"
        "@article{slash3, title={Slash Date}, date={2022/07/15}}\n",
        encoding="utf-8",
    )
    parsed = inspect_bib(bib, lang="en")
    by_id = {e["ID"]: e for e in parsed.entries}
    assert by_id["range1"]["year"] == "2024"
    assert by_id["range2"]["year"] == "2023"
    assert by_id["slash3"]["year"] == "2022"
