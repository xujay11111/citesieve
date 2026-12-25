"""Offline tests for surgical span-based citesieve.project.bib_patch."""

from __future__ import annotations

from pathlib import Path

from citesieve.core.loader import inspect_bib
from citesieve.project.bib_patch import apply_bib_patch, build_bib_patch

SAMPLE_BIB = (
    "% Header comment that MUST stay untouched\n"
    "@string{neurips = {Advances in Neural Information Processing Systems}}\n"
    "\n"
    "@misc{vaswani2017,\n"
    "    title = {Attention Is All You Need},\n"
    '    author = "Ashish Vaswani and Noam Shazeer",\n'
    "    year = {2016},\n"
    "    eprint = {1706.03762}\n"
    "}\n"
    "\n"
    "% Keep this mid-file comment verbatim!\n"
    "@article{lecun2015,\n"
    "  title = {Deep learning},\n"
    "  author = {LeCun, Yann},\n"
    "  year = {2015},\n"
    "}\n"
)


def test_surgical_patch_preserves_comments_strings_order_and_style(tmp_path: Path) -> None:
    changes = [
        {"key": "vaswani2017", "field": "ENTRYTYPE", "to": "inproceedings", "reason": "published"},
        {"key": "vaswani2017", "field": "year", "to": "2017", "reason": "canonical year"},
        {"key": "vaswani2017", "field": "author", "to": "Vaswani, Ashish and Shazeer, Noam"},
        {"key": "vaswani2017", "field": "booktitle", "to": "NeurIPS"},
        {"key": "vaswani2017", "field": "doi", "to": "10.5555/3295222.3295349"},
        {"key": "lecun2015", "field": "journal", "to": "Nature"},
        {"key": "missing_key", "field": "year", "to": "2020"},
    ]
    res = build_bib_patch(SAMPLE_BIB, changes, filename="refs.bib")

    patched = res["patched_bib"]
    # Comments & @string preserved verbatim
    assert "% Header comment that MUST stay untouched" in patched
    assert "@string{neurips = {Advances in Neural Information Processing Systems}}" in patched
    assert "% Keep this mid-file comment verbatim!" in patched
    # Entry order preserved
    assert patched.index("@inproceedings{vaswani2017,") < patched.index("@article{lecun2015,")
    # Delimiter style preserved: quotes stay quotes, braces stay braces, 4-space indent preserved
    assert '    author = "Vaswani, Ashish and Shazeer, Noam",' in patched
    assert "    year = {2017}," in patched
    assert "    booktitle = {NeurIPS}" in patched
    assert "    doi = {10.5555/3295222.3295349}" in patched
    assert "  journal = {Nature}," in patched
    # Unified diff generated cleanly
    assert "--- a/refs.bib" in res["unified_diff"]
    assert "+++ b/refs.bib" in res["unified_diff"]
    assert "-@misc{vaswani2017," in res["unified_diff"]
    assert "+@inproceedings{vaswani2017," in res["unified_diff"]
    # Skipped records unknown key cleanly
    assert any(s["key"] == "missing_key" and s["reason"] == "entry_not_found" for s in res["skipped"])
    # apply_bib_patch reproduces patched_bib identically from serialized hunks
    assert apply_bib_patch(SAMPLE_BIB, res["hunks"]) == patched

    # Resulting .bib parses cleanly with core.loader.inspect_bib!
    out_bib = tmp_path / "patched.bib"
    out_bib.write_text(patched, encoding="utf-8")
    parsed = inspect_bib(out_bib)
    assert not any(d.get("severity") == "error" for d in parsed.diagnostics)
    by_id = {e["ID"]: e for e in parsed.entries}
    assert by_id["vaswani2017"]["ENTRYTYPE"] == "inproceedings"
    assert by_id["vaswani2017"]["year"] == "2017"
    assert by_id["vaswani2017"]["booktitle"] == "NeurIPS"
    assert by_id["lecun2015"]["journal"] == "Nature"


def test_delete_last_field_and_insert_new_field_no_overlap(tmp_path: Path) -> None:
    raw = (
        "@misc{foo,\n"
        "  title = {Bar},\n"
        "  eprint = {2401.00001}\n"
        "}\n"
    )
    res = build_bib_patch(
        raw,
        [
            {"key": "foo", "field": "eprint", "to": ""},
            {"key": "foo", "field": "ENTRYTYPE", "to": "inproceedings"},
            {"key": "foo", "field": "booktitle", "to": "ICLR"},
            {"key": "foo", "field": "year", "to": "2024"},
        ],
    )
    patched = res["patched_bib"]
    assert "eprint" not in patched
    assert "@inproceedings{foo," in patched
    assert "booktitle = {ICLR}" in patched
    assert "year = {2024}" in patched

    out_bib = tmp_path / "out.bib"
    out_bib.write_text(patched, encoding="utf-8")
    parsed = inspect_bib(out_bib)
    assert len(parsed.entries) == 1
    assert parsed.entries[0]["booktitle"] == "ICLR"
    assert parsed.entries[0]["year"] == "2024"


def test_in_entry_percent_comments_and_quoted_parens_in_string(tmp_path: Path) -> None:
    raw = (
        '@string(icml = "ICML (2024)")\n'
        '@comment(keep this ")" paren inside quotes)\n'
        "@article{smith2024,\n"
        "  % TODO: verify title capitalization\n"
        "  title = {Original Title},\n"
        "  % another in-entry comment\n"
        "  author = {Alice Smith},\n"
        "  year = {2023},\n"
        "}\n"
    )
    res = build_bib_patch(
        raw,
        [
            {"key": "smith2024", "field": "title", "to": "Updated Title"},
            {"key": "smith2024", "field": "year", "to": "2024"},
        ],
    )
    patched = res["patched_bib"]
    assert "% TODO: verify title capitalization" in patched
    assert "% another in-entry comment" in patched
    assert patched.count("title =") == 1
    assert "title = {Updated Title}," in patched
    assert "year = {2024}," in patched
    # Stripping in-entry % comments produces a clean BibTeX file parseable by inspect_bib
    out_bib = tmp_path / "comments.bib"
    no_in_entry_comments = "\n".join(
        ln for ln in patched.splitlines() if not ln.lstrip().startswith("%")
    ) + "\n"
    out_bib.write_text(no_in_entry_comments, encoding="utf-8")
    parsed = inspect_bib(out_bib)
    assert not any(d.get("severity") == "error" for d in parsed.diagnostics)
    assert parsed.entries[0]["title"] == "Updated Title"
    assert parsed.entries[0]["year"] == "2024"


def test_format_value_quote_safety_brace_balancing_and_string_macro_preservation(tmp_path: Path) -> None:
    raw = (
        "@string{icml = {International Conference on Machine Learning}}\n"
        "@inproceedings{macro2024,\n"
        '  title = "Old Title",\n'
        "  booktitle = icml,\n"
        '  series = {Proc. } # icml,\n'
        "  note = {Ok},\n"
        "  year = {2024},\n"
        "}\n"
    )
    res = build_bib_patch(
        raw,
        [
            {"key": "macro2024", "field": "title", "to": 'A "Quoted" Study on {BERT}'},
            # Expanded @string value unchanged -> must preserve bare macro & # concatenation!
            {"key": "macro2024", "field": "booktitle", "to": "International Conference on Machine Learning"},
            {"key": "macro2024", "field": "series", "to": "Proc. International Conference on Machine Learning"},
            # Unbalanced braces in new value -> escaped cleanly
            {"key": "macro2024", "field": "note", "to": "Unbalanced } and { braces"},
        ],
    )
    patched = res["patched_bib"]
    # Never emit invalid \" inside "..."
    assert '\\"' not in patched
    assert 'title = {A "Quoted" Study on {BERT}},' in patched
    # @string macros preserved verbatim
    assert "booktitle = icml," in patched
    assert "series = {Proc. } # icml," in patched
    assert any(s["field"] == "booktitle" and s["reason"] == "no_change" for s in res["skipped"])
    assert any(s["field"] == "series" and s["reason"] == "no_change" for s in res["skipped"])
    # Unbalanced braces replaced with balanced LaTeX commands so BibTeX parses cleanly
    assert r"note = {Unbalanced \textbraceright{} and \textbraceleft{} braces}," in patched

    out_bib = tmp_path / "formatted.bib"
    out_bib.write_text(patched, encoding="utf-8")
    parsed = inspect_bib(out_bib)
    assert not any(d.get("severity") == "error" for d in parsed.diagnostics)
    assert parsed.entries[0]["title"] == 'A "Quoted" Study on BERT'


def test_case_insensitive_key_lookup_and_crlf_field_deletion() -> None:
    raw = (
        "@misc{Vaswani2017,\r\n"
        "  title = {Attention},\r\n"
        "  eprint = {1706.03762},\r\n"
        "  year = {2017},\r\n"
        "}\r\n"
    )
    res = build_bib_patch(
        raw,
        [
            {"key": "vaswani2017", "field": "eprint", "to": ""},
            {"key": "VASWANI2017", "field": "doi", "to": "10.5555/3295222.3295349"},
        ],
    )
    patched = res["patched_bib"]
    assert "eprint" not in patched
    assert "\r\r" not in patched
    assert "  doi = {10.5555/3295222.3295349},\r\n" in patched
    # No stray lone LF or stray CR after CRLF deletion
    assert patched.replace("\r\n", "") == patched.replace("\r\n", "").replace("\r", "").replace("\n", "")
