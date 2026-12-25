"""Offline tests for citesieve.project.latex."""

from __future__ import annotations

from pathlib import Path

import pytest

from citesieve.project.latex import active_tex, collect_latex_project, extract_cited_keys


def test_newcommand_mycitecolor_produces_no_error(tmp_path: Path) -> None:
    """\\newcommand{\\mycitecolor}{blue} and \\Declare* definitions must NEVER error."""
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{smith2020,\n"
        "  title = {Reliable Citation Auditing},\n"
        "  author = {Alice Smith},\n"
        "  year = {2020}\n"
        "}\n",
        encoding="utf-8",
    )
    tex = tmp_path / "main.tex"
    tex.write_text(
        "\\documentclass{article}\n"
        "\\newcommand{\\mycitecolor}{blue}\n"
        "\\renewcommand{\\cite}[1]{\\textcolor{\\mycitecolor}{#1}}\n"
        "\\DeclareCiteCommand{\\customcite}{\\usebibmacro{prenote}}{#1}{}{}\n"
        "\\begin{document}\n"
        "See \\citep[e.g.][p.~4]{smith2020} and \\mycitecolor.\n"
        "\\bibliography{refs}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )

    project = collect_latex_project(tmp_path)
    assert project["cited_keys"] == ["smith2020"]
    assert project["missing_keys"] == []
    assert len(project["entries"]) == 1
    assert project["entries"][0]["ID"] == "smith2020"
    assert not any(d.get("severity") == "error" for d in project["diagnostics"])


def test_whitelist_citation_commands_and_locations() -> None:
    tex = (
        "% \\cite{commented_out}\n"
        "\\begin{verbatim}\n"
        "\\cite{in_verbatim}\n"
        "\\end{verbatim}\n"
        "Line5 \\cite{k1} and \\citep*{k2, k3}\n"
        "Line6 \\citet{k4} \\citealt{k5} \\citealp{k6}\n"
        "Line7 \\citeauthor{k7} \\citeyear{k8} \\autocite{k9}\n"
        "Line8 \\parencite{k10} \\Textcite{k11} \\footcite{k12}\n"
        "Line9 \\citenum{k13} \\citetitle{k14} \\fullcite{k15}\n"
        "Line10 \\cites[see]{k16}[and]{k17} \\nocite{k18}\n"
        "Line11 \\verb|\\cite{in_verb}|\n"
    )
    cited = extract_cited_keys(tex, file="main.tex")
    expected = {f"k{i}" for i in range(1, 19)}
    assert set(cited.keys()) == expected
    assert "commented_out" not in cited
    assert "in_verbatim" not in cited
    assert "in_verb" not in cited
    assert cited["k1"] == [{"file": "main.tex", "line": 5}]
    assert cited["k13"] == [{"file": "main.tex", "line": 9}]
    assert cited["k16"] == [{"file": "main.tex", "line": 10}]
    assert cited["k17"] == [{"file": "main.tex", "line": 10}]


def test_recursive_subfile_import_and_cycle_protection(tmp_path: Path) -> None:
    (tmp_path / "sections").mkdir()
    (tmp_path / "parts").mkdir()
    (tmp_path / "refs.bib").write_text(
        "@inproceedings{a2021, title={Alpha}, author={Ann Lee}, year={2021}, crossref={conf2021}}\n"
        "@proceedings{conf2021, title={NeurIPS 2021}, booktitle={NeurIPS}, year={2021}}\n"
        "@article{b2022, title={Beta}, author={Bob Wu}, year={2022}}\n"
        "@article{unused2023, title={Unused}, author={Dan Kim}, year={2023}}\n",
        encoding="utf-8",
    )
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\subfile{sections/intro}\n"
        "\\import{parts/}{methods}\n"
        "\\addbibresource{refs.bib}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    # Introduce a deliberate cycle back to main.tex!
    (tmp_path / "sections" / "intro.tex").write_text(
        "Intro cites \\citenum{a2021}.\n\\input{../main}\n",
        encoding="utf-8",
    )
    (tmp_path / "parts" / "methods.tex").write_text(
        "Methods cites \\fullcite{b2022} and \\cite{missing99}.\n",
        encoding="utf-8",
    )

    proj = collect_latex_project(tmp_path, upload_root=tmp_path)
    assert proj["cited_keys"] == ["a2021", "b2022", "missing99"]
    assert proj["missing_keys"] == ["missing99"]
    assert "unused2023" in proj["uncited_keys"]
    assert len(proj["tex_files"]) == 3
    by_id = {e["ID"]: e for e in proj["entries"]}
    assert set(by_id.keys()) == {"a2021", "b2022"}
    # Crossref inheritance resolved (@inproceedings inherits booktitle from @proceedings title)!
    assert by_id["a2021"].get("booktitle") == "NeurIPS 2021"
    assert by_id["a2021"]["_citation_locations"][0]["file"].endswith("intro.tex")


def test_non_utf8_tex_read_with_errors_replace(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(
        "@article{k1, title={Test}, author={Jane Doe}, year={2024}}\n",
        encoding="utf-8",
    )
    # Write invalid UTF-8 bytes (Latin-1 café / 0xff) inside .tex
    (tmp_path / "main.tex").write_bytes(
        b"\\documentclass{article}\n\\begin{document}\n"
        b"Caf\xe9 \xff \\cite{k1}\n"
        b"\\bibliography{refs}\n\\end{document}\n"
    )
    proj = collect_latex_project(tmp_path)
    assert proj["cited_keys"] == ["k1"]
    assert len(proj["entries"]) == 1


def test_upload_root_containment_blocks_traversal(tmp_path: Path) -> None:
    outside = tmp_path / "secret.tex"
    outside.write_text("\\cite{secret}\n", encoding="utf-8")
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\input{../secret}\n\\end{document}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="escapes project root"):
        collect_latex_project(project_dir, upload_root=project_dir)


def test_active_tex_preserves_line_numbers() -> None:
    src = "line1\n% comment\n\\newcommand{\\foo}[1]{\n  \\cite{#1}\n}\nline6 \\cite{ok}\n"
    cleaned = active_tex(src)
    assert cleaned.count("\n") == src.count("\n")
    cited = extract_cited_keys(src, file="x.tex")
    assert cited == {"ok": [{"file": "x.tex", "line": 6}]}


def test_expanded_cite_commands_nested_brackets_and_braceless_input(tmp_path: Path) -> None:
    tex = (
        "\\onlinecite{c1} \\shortcite{c2} \\shortciteA{c3} \\shortciteN{c4}\n"
        "\\citeA{c5} \\citeN{c6} \\citeNP{c7} \\citeyearNP{c8}\n"
        "\\citen{c9} \\citeurl{c10}\n"
        "\\volcite{3}{c11} \\Volcite[see]{2}[p.~5]{c12} \\pvolcite{1}{c13} \\fvolcite{4}{c14} \\tvolcite{5}{c15}\n"
        "\\cite[see {[1]}]{c16} \\citep[cf. [2] and [3]]{c17}\n"
    )
    cited = extract_cited_keys(tex, file="main.tex")
    assert set(cited) == {f"c{i}" for i in range(1, 18)}

    # Brace-less \input foo and exclusion of subfiles/standalone in list_tex_candidates
    (tmp_path / "sections").mkdir()
    (tmp_path / "refs.bib").write_text(
        "@article{k1, title={Real}, author={Alice Smith}, year={2024}}\n",
        encoding="utf-8",
    )
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\input sections/body\n\\bibliography{refs}\n\\end{document}\n",
        encoding="utf-8",
    )
    (tmp_path / "sections" / "body.tex").write_text(
        "\\documentclass[../main.tex]{subfiles}\n\\begin{document}\nSee \\onlinecite{k1}.\n\\end{document}\n",
        encoding="utf-8",
    )
    (tmp_path / "fig.tex").write_text(
        "\\documentclass{standalone}\n\\begin{document}\nTikZ figure\n\\end{document}\n",
        encoding="utf-8",
    )
    proj = collect_latex_project(tmp_path)
    assert Path(proj["main_tex"]).name == "main.tex"
    assert proj["cited_keys"] == ["k1"]
    assert [e["ID"] for e in proj["entries"]] == ["k1"]


def test_stem_matched_bbl_preferred_over_other_bbl_files(tmp_path: Path) -> None:
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nSee \\cite{k1}.\n\\end{document}\n",
        encoding="utf-8",
    )
    (tmp_path / "main.bbl").write_text(
        "\\begin{thebibliography}{1}\n"
        "\\bibitem{k1} Alice Smith. \\newblock Main Paper. \\newblock Nature, 2024.\n"
        "\\end{thebibliography}\n",
        encoding="utf-8",
    )
    sub = tmp_path / "supplement"
    sub.mkdir()
    (sub / "supp.bbl").write_text(
        "\\begin{thebibliography}{1}\n"
        "\\bibitem{k1} Bob Jones. \\newblock Duplicate In Supplement. \\newblock Science, 2023.\n"
        "\\end{thebibliography}\n",
        encoding="utf-8",
    )
    proj = collect_latex_project(tmp_path)
    assert len(proj["entries"]) == 1
    assert proj["entries"][0]["ID"] == "k1"
    assert proj["entries"][0]["title"] == "Main Paper"
    assert not any(d["code"] == "DUPLICATE_BBL_KEY" for d in proj["diagnostics"])
