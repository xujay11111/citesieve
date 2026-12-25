"""Offline tests for native .bbl parser (natbib, IEEE, ACM, biblatex, plain) and latex .bbl fallback."""

from __future__ import annotations

from pathlib import Path

from citesieve.core.locator import locator_query
from citesieve.project.bbl import inspect_bbl, parse_bbl
from citesieve.project.intake import preview_input
from citesieve.project.latex import collect_latex_project

NATBIB_BBL = r"""
\begin{thebibliography}{10}
\providecommand{\natexlab}[1]{#1}
\providecommand{\url}[1]{\texttt{#1}}

\bibitem[RedNote HiLab(2026)]{dots2026}
{RedNote HiLab}.
\newblock dots.tts Technical Report.
\newblock \emph{arXiv preprint arXiv:2606.07080}, 2026.

\bibitem[Reece et~al.(2023)Reece, Cooney, Bull, et~al.]{reece2023candor}
Andrew Reece, Gus Cooney, Peter Bull, et~al.
\newblock The {CANDOR} corpus: Insights from a large multimodal dataset of naturalistic conversation.
\newblock \emph{Science Advances}, 9(13):eadf3197, 2023.
\newblock \doi{10.1126/sciadv.adf3197}.

\bibitem[{Adventists AI}(2025)]{adventists2025}
{Adventists AI}.
\newblock Streaming Voice Agents at Scale.
\newblock \emph{arXiv preprint arXiv:2506.22554}, 2025.

\bibitem[{Ant Group}(2025\natexlab{a})]{ant2025}
{Ant Group}.
\newblock Ming-Omni: A Unified Multimodal Model.
\newblock URL \url{https://github.com/inclusionAI/Ming}, 2025\natexlab{a}.

\bibitem[Vaswani et~al.(2017)]{vaswani2017}
Ashish Vaswani, Noam Shazeer, and Niki Parmar.
\newblock Attention is all you need.
\newblock In \emph{Advances in Neural Information Processing Systems}, pages 5998--6008, 2017.

\end{thebibliography}
"""


def test_parse_natbib_bbl_real_arxiv_patterns() -> None:
    entries = parse_bbl(NATBIB_BBL, source_file="paper.bbl")
    by_id = {e["ID"]: e for e in entries}
    assert set(by_id.keys()) == {
        "dots2026",
        "reece2023candor",
        "adventists2025",
        "ant2025",
        "vaswani2017",
    }

    # dots.tts preserved intact
    dots = by_id["dots2026"]
    assert dots["title"] == "dots.tts Technical Report"
    assert dots["author"] == "{RedNote HiLab}"
    assert dots["eprint"] == "2606.07080"
    assert dots["archiveprefix"] == "arXiv"
    assert dots["year"] == "2026"
    assert dots["_source_format"] == "bbl"
    assert dots["_extraction_review"] is False

    # Science Advances journal + DOI + et~al.
    candor = by_id["reece2023candor"]
    assert candor["title"] == "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation"
    assert candor["journal"] == "Science Advances"
    assert candor["ENTRYTYPE"] == "article"
    assert candor["doi"] == "10.1126/sciadv.adf3197"
    assert candor["year"] == "2023"
    assert "others" in candor["author"]

    # Collective braces preserved
    assert by_id["adventists2025"]["author"] == "{Adventists AI}"
    assert by_id["adventists2025"]["eprint"] == "2506.22554"
    assert by_id["ant2025"]["author"] == "{Ant Group}"
    assert by_id["ant2025"]["url"] == "https://github.com/inclusionAI/Ming"
    assert by_id["ant2025"]["year"] == "2025"

    # Conference paper inferred as inproceedings
    assert by_id["vaswani2017"]["ENTRYTYPE"] == "inproceedings"
    assert by_id["vaswani2017"]["booktitle"] == "Advances in Neural Information Processing Systems"
    assert by_id["vaswani2017"]["year"] == "2017"


def test_parse_ieee_acm_and_biblatex_bbl_dialects() -> None:
    ieee_bbl = r"""
    \begin{thebibliography}{1}
    \bibitem{he2016}
    K.~He, X.~Zhang, S.~Ren, and J.~Sun, ``Deep residual learning for image recognition,''
    \newblock in \emph{Proc. IEEE CVPR}, pp. 770--778, 2016.
    \end{thebibliography}
    """
    ieee = parse_bbl(ieee_bbl)
    assert len(ieee) == 1
    assert ieee[0]["ID"] == "he2016"
    assert ieee[0]["title"] == "Deep residual learning for image recognition"
    assert ieee[0]["ENTRYTYPE"] == "inproceedings"
    assert ieee[0]["booktitle"] == "Proc. IEEE CVPR"
    assert ieee[0]["year"] == "2016"

    acm_bbl = r"""
    \begin{thebibliography}{1}
    \bibitem[Brown et~al.(2020)]{brown2020}
    \bibinfo{author}{\bibinfo{person}{Tom B. Brown}} \and \bibinfo{author}{\bibinfo{person}{Benjamin Mann}}.
    \newblock \bibinfo{year}{2020}.
    \newblock \showarticletitle{Language Models are Few-Shot Learners}.
    \newblock In \emph{\bibinfo{booktitle}{NeurIPS}}. \bibinfo{pages}{1877--1901}.
    \newblock \href{https://doi.org/10.5555/3495724.3495883}{doi:10.5555/3495724.3495883}
    \end{thebibliography}
    """
    acm = parse_bbl(acm_bbl)
    assert len(acm) == 1
    assert acm[0]["ID"] == "brown2020"
    assert acm[0]["title"] == "Language Models are Few-Shot Learners"
    assert acm[0]["author"] == "Tom B. Brown and Benjamin Mann"
    assert acm[0]["booktitle"] == "NeurIPS"
    assert acm[0]["year"] == "2020"
    assert acm[0]["doi"] == "10.5555/3495724.3495883"

    biblatex_bbl = r"""
    \entry{lecun2015}{article}{}
      \name{author}{2}{}{%
        {{hash=aaa}{family={LeCun}, familyi={L\bibinitperiod}, given={Yann}, giveni={Y\bibinitperiod}}}%
        {{hash=bbb}{family={Bengio}, familyi={B\bibinitperiod}, given={Yoshua}, giveni={Y\bibinitperiod}}}%
      }
      \list{publisher}{1}{{Nature Publishing Group}}
      \field{journaltitle}{Nature}
      \field{title}{Deep learning}
      \field{volume}{521}
      \field{year}{2015}
      \field{pages}{436\bibrangedash 444}
      \verb{doi}
      \verb 10.1038/nature14539
      \endverb
    \endentry
    """
    blx = parse_bbl(biblatex_bbl)
    assert len(blx) == 1
    assert blx[0]["ID"] == "lecun2015"
    assert blx[0]["ENTRYTYPE"] == "article"
    assert blx[0]["title"] == "Deep learning"
    assert blx[0]["author"] == "Yann LeCun and Yoshua Bengio"
    assert blx[0]["journal"] == "Nature"
    assert blx[0]["pages"] == "436--444"
    assert blx[0]["doi"] == "10.1038/nature14539"
    assert blx[0]["publisher"] == "Nature Publishing Group"


def test_collect_latex_project_auto_falls_back_to_bbl(tmp_path: Path) -> None:
    """A LaTeX directory with .tex + .bbl (and NO .bib) parses .bbl and filters to cited keys."""
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "See \\citep{dots2026} and \\citet{reece2023candor}.\n"
        "\\bibliography{missing_refs}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    (tmp_path / "main.bbl").write_text(NATBIB_BBL, encoding="utf-8")

    proj = collect_latex_project(tmp_path, upload_root=tmp_path)
    assert proj["source_format"] == "bbl"
    assert proj["cited_keys"] == ["dots2026", "reece2023candor"]
    assert [e["ID"] for e in proj["entries"]] == ["dots2026", "reece2023candor"]
    assert "vaswani2017" in proj["uncited_keys"]
    assert not any(d.get("severity") == "error" for d in proj["diagnostics"])
    assert proj["entries"][0]["_citation_locations"][0]["line"] == 3

    # inspect_bbl on file and preview_input on .bbl text
    bbl_input = inspect_bbl(tmp_path / "main.bbl")
    assert len(bbl_input.entries) == 5
    prev = preview_input({"filename": "main.bbl", "content": NATBIB_BBL})
    assert prev["format"] == "bbl"
    assert prev["extraction_review_required"] is False
    assert len(prev["entries"]) == 5


def test_bbl_strips_trailing_year_and_keeps_platform_blurbs_out_of_journal() -> None:
    """Live 2612.13684v1 regressions: flexislm2026 trailing year and qwen_audio_realtime_2026 platform blurb."""
    from citesieve.workflow.pipeline import is_non_paper_url_entry

    live_bbl = r"""
    \begin{thebibliography}{2}
    \bibitem[Wang et~al.(2026)]{flexislm2026}
    J.~Wang, H.~Li, and Y.~Chen.
    \newblock FlexiSLM: A spoken language model with dynamic and controllable frame rates, 2026.
    \newblock \emph{arXiv preprint arXiv:2601.11111}, 2026.

    \bibitem[{Alibaba Cloud}(2026)]{qwen_audio_realtime_2026}
    {Alibaba Cloud}.
    \newblock Qwen-Audio-Realtime.
    \newblock 2026. Alibaba Cloud Model Studio.
    \newblock URL \url{https://www.alibabacloud.com/help/en/model-studio/realtime-api}.
    \end{thebibliography}
    """
    by_id = {e["ID"]: e for e in parse_bbl(live_bbl)}

    flexi = by_id["flexislm2026"]
    assert flexi["title"] == "FlexiSLM: A spoken language model with dynamic and controllable frame rates"
    assert flexi["year"] == "2026"
    assert flexi["eprint"] == "2601.11111"

    qwen = by_id["qwen_audio_realtime_2026"]
    assert qwen["title"] == "Qwen-Audio-Realtime"
    assert qwen["year"] == "2026"
    assert "journal" not in qwen
    assert qwen["ENTRYTYPE"] == "misc"
    assert qwen.get("howpublished") == "2026. Alibaba Cloud Model Studio"
    # Critically: stays on the non-paper URL fast path in pipeline.py!
    assert is_non_paper_url_entry(qwen) is True


def test_bbl_ieeetran_diacritic_quote_and_stray_math_wrapper() -> None:
    """Live 2612.13645v1 regression: \\\" diacritic in author must NOT break IEEEtran quote-split."""
    bbl_text = r"""
    \begin{thebibliography}{3}
    \bibitem{haon2025mechanistic}
    B. H\"aon, K. Stocking, I. Chuang, and C. Tomlin, "Mechanistic interpretability for steering vision-language-action models," arXiv preprint arXiv:2509.00328, 2025.

    \bibitem{haon2025newblock}
    B. H\"aon, K. Stocking, I. Chuang, and C. Tomlin, "Mechanistic interpretability for steering vision-language-action models," \newblock arXiv preprint arXiv:2509.00328, 2025.

    \bibitem{bugauditor2025}
    A. Garc\'{\i}a, B. M\"uller, and P. Erd\H{o}s.
    \newblock $\$BugAuditor$\$: Automated Vulnerability Auditing.
    \newblock In {\em Proceedings of IEEE S\&P}, 2025.
    \end{thebibliography}
    """
    by_id = {e["ID"]: e for e in parse_bbl(bbl_text)}

    for key in ("haon2025mechanistic", "haon2025newblock"):
        entry = by_id[key]
        assert entry["title"] == "Mechanistic interpretability for steering vision-language-action models"
        assert entry["author"] == "B. Häon and K. Stocking and I. Chuang and C. Tomlin"
        assert entry["eprint"] == "2509.00328"
        assert entry["year"] == "2025"
        assert "journal" not in entry

    bug = by_id["bugauditor2025"]
    assert bug["title"] == "BugAuditor: Automated Vulnerability Auditing"
    assert bug["author"] == "A. García and B. Müller and P. Erdős"
    assert bug["booktitle"] == "Proceedings of IEEE S&P"
    assert bug["ENTRYTYPE"] == "inproceedings"


def test_elsarticle_numeric_unquoted_publications() -> None:
    """Unquoted comma-delimited entries from 1801.01206v1 retain field boundaries."""
    source = r"""
    \begin{thebibliography}{5}
    \bibitem{Chen2017Fractional}
    W.~Chen, J.~Fang, G.~Pang, S.~Holm, Fractional biharmonic operator equation
      model for arbitrary frequency-dependent scattering attenuation in acoustic
      wave propagation., Journal of the Acoustical Society of America 141~(1)
      (2017) 244.

    \bibitem{holm2014comparison}
    S.~Holm, S.~P. Nasholm, Comparison of fractional wave equations for power law
      attenuation in ultrasound and elastography, Ultrasound in Medicine and
      Biology 40~(4) (2014) 695--703.

    \bibitem{dipierro2014nonlocal}
    S.~Dipierro, X.~Ros-Oton, E.~Valdinoci, Nonlocal problems with neumann boundary
      conditions, arXiv preprint arXiv:1407.3313.

    \bibitem{holm2011causal}
    S.~Holm, S.~P. N{\"a}sholm, A causal and fractional all-frequency wave equation
      for lossy media, The Journal of the Acoustical Society of America 130~(4)
      (2011) 2195--2202.

    \bibitem{pang2013gauss}
    G.~Pang, W.~Chen, K.~Sze, Gauss--jacobi-type quadrature rules for fractional
      directional integrals, Computers \& Mathematics with Applications 66~(5)
      (2013) 597--607.
    \end{thebibliography}
    """
    by_id = {entry["ID"]: entry for entry in parse_bbl(source)}
    assert len(by_id) == 5
    chen = by_id["Chen2017Fractional"]
    assert chen["title"] == (
        "Fractional biharmonic operator equation model for arbitrary frequency-dependent "
        "scattering attenuation in acoustic wave propagation"
    )
    assert chen["author"] == "W. Chen and J. Fang and G. Pang and S. Holm"
    assert chen["year"] == "2017"
    assert chen["journal"] == "Journal of the Acoustical Society of America"
    assert (chen["volume"], chen["number"], chen["pages"]) == ("141", "1", "244")

    holm = by_id["holm2014comparison"]
    assert holm["title"] == (
        "Comparison of fractional wave equations for power law attenuation in ultrasound and elastography"
    )
    assert holm["author"] == "S. Holm and S. P. Nasholm"
    assert holm["journal"] == "Ultrasound in Medicine and Biology"
    assert holm["pages"] == "695--703"

    dipierro = by_id["dipierro2014nonlocal"]
    assert dipierro["title"] == "Nonlocal problems with neumann boundary conditions"
    assert dipierro["author"] == "S. Dipierro and X. Ros-Oton and E. Valdinoci"
    assert dipierro["ENTRYTYPE"] == "misc"
    assert dipierro["eprint"] == "1407.3313"
    assert dipierro["archiveprefix"] == "arXiv"
    assert "year" not in dipierro
    assert "journal" not in dipierro

    causal = by_id["holm2011causal"]
    assert causal["title"] == "A causal and fractional all-frequency wave equation for lossy media"
    assert causal["author"] == "S. Holm and S. P. Näsholm"
    assert causal["year"] == "2011"
    assert causal["journal"] == "The Journal of the Acoustical Society of America"

    pang = by_id["pang2013gauss"]
    assert pang["title"] == "Gauss--jacobi-type quadrature rules for fractional directional integrals"
    assert pang["author"] == "G. Pang and W. Chen and K. Sze"
    assert pang["journal"] == "Computers & Mathematics with Applications"
    assert all(entry["_extraction_review"] is False for entry in by_id.values())


def test_elsarticle_numeric_preserves_title_commas_and_flags_uncertain_boundaries() -> None:
    source = r"""
    \begin{thebibliography}{4}
    \bibitem{internal_commas}
    F.~T. de Souza, H.-P. Scheffler, A model of diffusion, dispersion, and loss,
      Geophysics 79 (2014) T105--T116.
    \bibitem{unknown_suffix}
    A.~Lischke, G.~Pang, What is the fractional laplacian?, submitted.
    \bibitem{title_only}
    On diffusion, dispersion, and loss, an introductory survey.
    \bibitem{uncertain_author}
    G.~Pang, J.~Garcia Marquez, A study of diffusion, Geophysics 79 (2014) 1--5.
    \end{thebibliography}
    """
    by_id = {entry["ID"]: entry for entry in parse_bbl(source)}
    parsed = by_id["internal_commas"]
    assert parsed["title"] == "A model of diffusion, dispersion, and loss"
    assert parsed["author"] == "F. T. de Souza and H.-P. Scheffler"
    assert parsed["journal"] == "Geophysics"
    assert parsed["year"] == "2014"
    assert parsed["pages"] == "T105--T116"
    assert "number" not in parsed
    assert parsed["_extraction_review"] is False

    assert by_id["unknown_suffix"]["_extraction_review"] is True
    assert by_id["title_only"]["_extraction_review"] is True
    assert by_id["uncertain_author"]["_extraction_review"] is True
    assert by_id["title_only"]["title"] == "On diffusion, dispersion, and loss, an introductory survey"


def test_author_year_blocks_preserve_authors_and_title():
    entries = parse_bbl(r"""
    \begin{thebibliography}{2}
    \bibitem[\protect\citeauthoryear{Kingma and Ba}{2015}]{adam}
    Kingma, D., and Ba, J.
    \newblock 2015.
    \newblock Adam: A method for stochastic optimization.
    \newblock In {\em Proceedings of the ICLR}.
    \bibitem{short}
    Lin, Y.; Shen, S.; and Sun, M.
    \newblock 2016a.
    \newblock Neural relation extraction with selective attention over instances.
    \newblock In {\em Proceedings of the ACL}.
    \end{thebibliography}
    """)
    adam, short = entries
    assert adam["title"] == "Adam: A method for stochastic optimization"
    assert adam["year"] == "2015"
    assert adam["author"] == "Kingma, D. and Ba, J."
    assert not adam["_extraction_review"]
    assert short["title"] == "Neural relation extraction with selective attention over instances"
    assert short["year"] == "2016"
    assert short["author"] == "Lin, Y. and Shen, S. and Sun, M."
    assert short["booktitle"] == "Proceedings of the ACL"


def test_ambiguous_year_or_missing_title_needs_review():
    entries = parse_bbl(r"""
    \begin{thebibliography}{3}
    \bibitem[Smith(2012)]{conflict}
    Smith, A. \newblock 2013. \newblock A conflicting date. \newblock Example Press.
    \bibitem[Smith(2015)]{missing}
    Smith, A. \newblock 2015. \newblock In {\em Proceedings of the ACL}.
    \bibitem{numeric}
    Orwell, G. \newblock 1984. \newblock Example Press, 1949.
    \end{thebibliography}
    """)
    assert all(entry["_extraction_review"] for entry in entries)
    assert entries[1]["title"] == ""
    assert entries[2]["title"] == "1984"


def test_titleless_physics_journal_references_keep_declared_fields() -> None:
    source = r"""
    \begin{thebibliography}{4}
    \bibitem{paper1} Z. Zhang and L.W. Chen, Phys. Rev. C \textbf{94}, 034326 (2016).
    \bibitem{paper2} H. M\"uther, F. Sammarruca, and Z.Y. Ma, Int. J. Mod. Phys. E \textbf{26}, 173001 (2017).
    \bibitem{paper3} P. Grang\'e, A. Lejeune, M. Martzolff, and J.-F.Mathiot,
      Phys. Rev. {\bf C40}, 1040 (1989).
    \bibitem{paper4} R.B. Wiringa, V. Fiks, and A. Fabrocini, Phys. Rev. C \textbf{38}, 1010 (1988).
    \end{thebibliography}
    """
    expected = [
        ("Z. Zhang and L.W. Chen", "Phys. Rev. C", "94", "034326", "2016"),
        ("H. Müther and F. Sammarruca and Z.Y. Ma", "Int. J. Mod. Phys. E", "26", "173001", "2017"),
        ("P. Grangé and A. Lejeune and M. Martzolff and J.-F.Mathiot", "Phys. Rev. C", "40", "1040", "1989"),
        ("R.B. Wiringa and V. Fiks and A. Fabrocini", "Phys. Rev. C", "38", "1010", "1988"),
    ]
    entries = parse_bbl(source)
    assert len(entries) == len(expected)
    for entry, fields in zip(entries, expected, strict=True):
        assert tuple(entry[field] for field in ("author", "journal", "volume", "pages", "year")) == fields
        assert entry["ENTRYTYPE"] == "article"
        assert entry["title"] == ""
        assert entry["_extraction_review"] is True
        assert entry["_locator_ready"] is True
        assert locator_query(entry)
        assert entry["_raw_reference"]


def test_titleless_physics_rejects_ambiguous_boundaries() -> None:
    source = r"""
    \begin{thebibliography}{4}
    \bibitem{with_title} A. Smith, A study of diffusion, Phys. Rev. C 94, 034326 (2016).
    \bibitem{multiple} A. Smith, Phys. Rev. C 94, 034326 (2016); ibid, Phys. Rev. C 95, 034327 (2017).
    \bibitem{unknown} A. Smith, Example words 94, 034326 (2016).
    \bibitem{no_author} Phys. Rev. C 94, 034326 (2016).
    \end{thebibliography}
    """
    entries = parse_bbl(source)
    assert len(entries) == 4
    for entry in entries:
        assert entry["_extraction_review"] is True
        assert entry["title"]
        assert "volume" not in entry
        assert "pages" not in entry
        assert "_locator_ready" not in entry


def test_titleless_physics_accepts_full_formal_journal_names() -> None:
    bbl = r"""
    \bibitem{physics_reports}
    A. Smith, Physics Reports 25, 83 (1976).
    \bibitem{modern_physics}
    P. Grang\'e, Modern Physics Letters A 30, 1530010 (2015).
    \bibitem{physics_b}
    H. Heiselberg, Journal of Physics B: Atomic, Molecular and Optical Physics 37, S141 (2004).
    """
    entries = {entry["ID"]: entry for entry in parse_bbl(bbl)}
    assert entries["physics_reports"]["journal"] == "Physics Reports"
    assert entries["physics_reports"]["title"] == ""
    assert entries["modern_physics"]["author"] == "P. Grangé"
    assert entries["modern_physics"]["pages"] == "1530010"
    assert entries["physics_b"]["journal"] == "Journal of Physics B: Atomic, Molecular and Optical Physics"
    assert entries["physics_b"]["pages"] == "S141"
    assert all(entry["_extraction_review"] is True for entry in entries.values())


DUPLICATE_BBL = r"""
\begin{thebibliography}{4}
\bibitem{same} Alice Smith. \newblock First Paper. \newblock Nature, 2020.
\bibitem{same} Bob Jones. \newblock Second Paper. \newblock Science, 2021.
\bibitem{same__duplicate_2} Carol Brown. \newblock Third Paper. \newblock Nature, 2022.
\bibitem{same} David Wu. \newblock Fourth Paper. \newblock Nature, 2023.
\end{thebibliography}
"""


def test_inspect_bbl_keeps_duplicate_records_and_reserves_original_keys() -> None:
    raw = parse_bbl(DUPLICATE_BBL)
    assert [e["ID"] for e in raw] == ["same", "same", "same__duplicate_2", "same"]
    parsed = inspect_bbl(DUPLICATE_BBL, is_text=True)
    assert [e["ID"] for e in parsed.entries] == ["same", "same__duplicate_3", "same__duplicate_2", "same__duplicate_4"]
    assert [e.get("_original_key") for e in parsed.entries] == ["same", "same", None, "same"]
    assert [e["_raw_reference"] for e in parsed.entries] == [e["_raw_reference"] for e in raw]
    assert len(parsed.diagnostics) == 1
    assert parsed.diagnostics[0]["severity"] == "warning"
    assert "ambiguous" in parsed.diagnostics[0]["message"]
    assert "same__duplicate_4" in parsed.diagnostics[0]["message"]


def test_inline_duplicate_bbl_project_preserves_all_cited_rows_and_omits_ambiguous_contexts(tmp_path: Path) -> None:
    text = (
        "\\documentclass{article}\\begin{document}"
        "A result \\cite{same,same__duplicate_2}. " + DUPLICATE_BBL + "\\end{document}"
    )
    main = tmp_path / "main.tex"
    main.write_text(text)
    project = collect_latex_project(main)
    assert len(project["entries"]) == 4
    assert project["missing_keys"] == []
    assert project["uncited_keys"] == []
    duplicate_entries = [e for e in project["entries"] if e.get("_original_key") == "same"]
    assert len(duplicate_entries) == 3
    assert all(not e["_citation_locations"] for e in duplicate_entries)
    unique = next(e for e in project["entries"] if e["ID"] == "same__duplicate_2")
    assert unique["_citation_locations"]
    assert any(d["code"] == "DUPLICATE_BBL_KEY" for d in project["diagnostics"])
    preview = preview_input({"filename": "main.tex", "format": "tex", "content": text})
    assert len(preview["entries"]) == 4
    assert set(preview["citation_contexts"]) == {"same__duplicate_2"}
    assert preview["citation_contexts"]["same__duplicate_2"][0]["co_cited_keys"] == []


def test_duplicate_bbl_keys_across_files_are_disambiguated_after_collection(tmp_path: Path) -> None:
    main = tmp_path / "main.tex"
    main.write_text("\\documentclass{article}\\begin{document}\\cite{same}\\end{document}")
    (tmp_path / "part1.bbl").write_text(DUPLICATE_BBL)
    (tmp_path / "extra.bbl").write_text(
        r"\begin{thebibliography}{1}\bibitem{same__duplicate_3} Eve Lee. \newblock Fifth Paper. \newblock Science, 2024.\end{thebibliography}"
    )
    project = collect_latex_project(main)
    assert [e["ID"] for e in project["entries"]] == ["same", "same__duplicate_4", "same__duplicate_5"]
    assert len(project["uncited_keys"]) == 2
    assert all(not e["_citation_locations"] for e in project["entries"])


def test_locator_ready_requires_transparent_markup_complete_authors_and_query() -> None:
    text = r"""
    \begin{thebibliography}{8}
    \bibitem{safe} {A. Smith}, {B. Grang\'e}, Phys.\ Rev.\ C {\bf 94}, 034326 (2016).
    \bibitem{macro} A. Smith\otherauthors, Phys. Rev. C 94, 034327 (2016).
    \bibitem{accent} A. Kr$\ddot{u}$ger, Phys. Rev. C 94, 034328 (2016).
    \bibitem{incomplete} A. Smith et al., Phys. Rev. C 94, 034329 (2016).
    \bibitem[Smith(2017)]{conflicting_year} A. Smith, Phys. Rev. C 94, 034330 (2016).
    \bibitem{unknown_journal} A. Smith, J. Phys. A 94, 034331 (2016).
    \bibitem{missing_pages} A. Smith, Phys. Rev. C 94 (2016).
    \bibitem{optional} A. Smith, Phys. Rev. C \textbf[unknown]{94}, 034326 (2016).
    \end{thebibliography}
    """
    by_id = {e["ID"]: e for e in parse_bbl(text)}
    assert by_id["safe"]["_locator_ready"] is True
    assert by_id["safe"]["author"] == "A. Smith and B. Grangé"
    assert locator_query(by_id["safe"])
    for key in ("macro", "accent", "conflicting_year"):
        assert by_id[key]["title"] == ""
        assert by_id[key]["_extraction_review"] is True
        assert locator_query(by_id[key])
    assert all("_locator_ready" not in e for key, e in by_id.items() if key != "safe")


def test_locator_ready_cleared_for_duplicate_key_within_and_across_files(tmp_path: Path) -> None:
    first = r"\bibitem{same} A. Smith, Phys. Rev. C 94, 034326 (2016)."
    second = r"\bibitem{same} B. Jones, Phys. Rev. C 94, 034327 (2016)."
    assert parse_bbl(first)[0]["_locator_ready"] is True
    assert all("_locator_ready" not in e for e in parse_bbl(first + "\n" + second))
    inspected = inspect_bbl(first + "\n" + second, is_text=True)
    assert all("_locator_ready" not in e for e in inspected.entries)
    main = tmp_path / "main.tex"
    main.write_text(r"\documentclass{article}\begin{document}\cite{same}\end{document}")
    (tmp_path / "a.bbl").write_text(first)
    (tmp_path / "b.bbl").write_text(second)
    entries = collect_latex_project(main)["entries"]
    assert len(entries) == 2
    assert all(e["_original_key"] == "same" and "_locator_ready" not in e for e in entries)


def test_titleless_physics_decodes_explicit_roman_math_accent_in_surnames() -> None:
    text = r"""
    \begin{thebibliography}{4}
    \bibitem{first} I. Tews, T. Kr$\ddot{\textrm{u}}$ger, K. Hebeler, and A. Schwenk,
      Phys. Rev. Lett. \textbf{110}, 032504 (2013).
    \bibitem{second} T. Kr$\ddot{\rm{u}}$ger, K. Hebeler, and A. Schwenk,
      Phys. Lett. \textbf{B744}, 18 (2015).
    \bibitem{with_title} T. Smith, Study of x$\ddot{\textrm{u}}$y, Phys. Rev. C 94, 034326 (2016).
    \bibitem{opaque} T. Kr$\ddot{\rm{u}}$ger\otherauthors, Phys. Rev. C 94, 034327 (2016).
    \end{thebibliography}
    """
    first, second, with_title, opaque = parse_bbl(text)
    assert first["author"] == "I. Tews and T. Krüger and K. Hebeler and A. Schwenk"
    assert first["pages"] == "032504"
    assert second["author"] == "T. Krüger and K. Hebeler and A. Schwenk"
    assert second["journal"] == "Phys. Lett. B"
    assert second["volume"] == "744"
    assert all(e["_locator_ready"] and e["_extraction_review"] and locator_query(e) for e in (first, second))
    assert all(r"\ddot" in e["_raw_reference"] for e in (first, second))
    assert "_locator_ready" not in with_title
    assert "ü" not in with_title["title"]
    assert "_locator_ready" not in opaque
    assert "ü" not in opaque.get("author", "")


def test_parallel_edition_and_math_wrapped_urls():
    refs = parse_bbl(r"""
    \begin{thebibliography}{4}
    \bibitem{translation} V. M. Galitskii, Zh. Eksp. Teor. Fiz. \textbf{34}, 151 (1958).
    \newblock [Sov. Phys. JETP \textbf{7}, 104 (1958)].
    \bibitem{site} $http://example.org$, Data Center.
    \bibitem{pdf} Report, $https://example.org/~/media/file\_name.pdf (2015)$.
    \bibitem{price} Dataset, https://example.org/$price.
    \end{thebibliography}
    """)
    assert refs[0]["_extraction_review"] and not refs[0].get("_locator_ready")
    assert [e["url"] for e in refs[1:]] == [
        "http://example.org", "https://example.org/~/media/file_name.pdf", "https://example.org/$price",
    ]


def test_titleless_physics_extended_names_and_locator_punctuation() -> None:
    text = r"""
    \begin{thebibliography}{5}
    \bibitem{compound} C. Ciofi degli Atti and S. Simula, Phys. Rev. C53, 1689 (1996).
    \bibitem{given_names} Gao-Chan Yong and Bao-An Li, Phys. Rev. C96, 064614 (2017).
    \bibitem{initials} M. FARINE, J . M. PEARSON and B . ROUBEN, Nuclear Physics A304, 317 (1978).
    \bibitem{rapid} C. Mondal, J. N. De and X. Vi\~nas, Phys. Rev. C96, 021302(R), (2017).
    \bibitem{suffix} L. Lapikas, Nucl. Phys. A533, 297c (1993).
    \end{thebibliography}
    """
    compound, given_names, initials, rapid, suffix = parse_bbl(text)
    assert compound["author"] == "Ciofi degli Atti, C. and S. Simula"
    assert given_names["author"] == "Gao-Chan Yong and Bao-An Li"
    assert initials["author"] == "M. FARINE and J . M. PEARSON and B . ROUBEN"
    assert rapid["author"] == "C. Mondal and J. N. De and X. Viñas"
    assert rapid["pages"] == "021302(R)"
    assert suffix["pages"] == "297c"
    assert all(e["title"] == "" and e["_extraction_review"] for e in (compound, given_names, initials, rapid, suffix))
    assert all(e["_locator_ready"] and locator_query(e) for e in (compound, given_names, initials))


def test_titleless_physics_truncated_authors_remain_partial_and_reject_opaque_lists() -> None:
    text = r"""
    \begin{thebibliography}{6}
    \bibitem{partial} V. Giordano et al., Phys. Rev. C 81, 044611 (2010).
    \bibitem{known_prefix} A. Smith, B. Jones, et. al., Phys. Rev. Lett. 93, 132702, (2004).
    \bibitem{compound} P. Roy Chowdhury et al., Phys. Rev. C80, 011305 (R) (2009).
    \bibitem{opaque} A. Smith\otherauthors et al., Phys. Rev. C 94, 034327 (2016).
    \bibitem{combined} A. Smith et al., Phys. Rev. C 94, 034327 (2016); ibid, C95, 034328 (2017).
    \bibitem{uncertain_title} A. Smith and B. Jones, Deep Learning, Phys. Rev. C 94, 034327 (2016).
    \end{thebibliography}
    """
    partial, prefix, compound, opaque, combined, uncertain = parse_bbl(text)
    assert partial["author"] == "V. Giordano and others"
    assert prefix["author"] == "A. Smith and B. Jones and others"
    assert compound["author"] == "P. Roy Chowdhury and others"
    for entry in (partial, prefix, compound):
        assert entry["title"] == ""
        assert entry["_authors_truncated"] is True
        assert entry["_extraction_review"] is True
        assert "_locator_ready" not in entry
    for entry in (opaque, combined, uncertain):
        assert "_authors_truncated" not in entry
        assert "_locator_ready" not in entry
        assert entry["title"]


def test_titleless_physics_recovers_explicit_roman_tilde_and_circumflex() -> None:
    text = r"""
    \bibitem{accented} I. Vida$\tilde{\textrm{n}}$a, A. Polls, and C. Provid$\hat{\textrm{e}}$ncia,
      Phys. Rev. C \textbf{84}, 062801(R) (2011).
    \bibitem{year_before_pages} W. Lin, Bao-An Li, L.W. Chen, D.H. Wen and J. Xu,
      J. of Phys. G41 (2014) 075203.
    """
    accented, year_before_pages = parse_bbl(text)
    assert accented["author"] == "I. Vidaña and A. Polls and C. Providência"
    assert accented["pages"] == "062801(R)"
    assert year_before_pages["year"] == "2014"
    assert year_before_pages["pages"] == "075203"
    assert all(e["_locator_ready"] and locator_query(e) for e in (accented, year_before_pages))


def test_two_initial_first_authors_are_not_inverted_name() -> None:
    source = r"""
    \bibitem{two} V.~Avanesov, N.~Buzun, et~al.
    \newblock Change-point detection in high-dimensional covariance structure.
    \newblock {\em Electronic Journal of Statistics}, 12(2):3254--3294, 2018.
    \bibitem{one} Smith, J.
    \newblock A paper.
    \newblock Nature, 2020.
    \bibitem{two_complete} A. Smith, B. Jones.
    \newblock Another paper.
    \newblock Nature, 2020.
    """
    two, one, two_complete = parse_bbl(source)
    assert two["author"] == "V. Avanesov and N. Buzun and others"
    assert one["author"] == "Smith, J."
    assert two_complete["author"] == "A. Smith and B. Jones"


def test_corr_relative_abs_is_explicit_arxiv_identifier() -> None:
    source = r"""
    \bibitem{corr} A. Smith.
    \newblock A paper.
    \newblock {\em CoRR}, abs/1606.04199, 2016.
    \bibitem{unrelated_path} A. Smith.
    \newblock A paper.
    \newblock {\em Other venue}, abs/1606.04199, 2016.
    """
    corr, other = parse_bbl(source)
    assert corr["eprint"] == "1606.04199"
    assert corr["archiveprefix"] == "arXiv"
    assert corr["ENTRYTYPE"] == "misc"
    assert "eprint" not in other


def test_single_block_emphasized_title_and_explicit_repeat_author() -> None:
    source = r"""
    \begin{thebibliography}{5}
    \providecommand{\bysame}{\leavevmode\hbox to3em{\hrulefill}\thinspace}
    \bibitem{one} J.G. van der Corput, \emph{\"Uber Summen von Primzahlen und Primzahlquadraten,} Math. Ann. \textbf{116} (1939), 1--50.
    \bibitem{two} \bysame, \emph{An explicitly delimited title,} preprint.
    \bibitem{three} \bysame, \emph{Another explicitly delimited title,} Collected papers, CUP (2003).
    \bibitem{four} T. Gowers, \emph{A new proof of Szemer\'edi's theorem}, GAFA \textbf{8} (1998), 529--551.
    \end{thebibliography}
    """
    one, two, three, four = parse_bbl(source)
    assert one["author"] == "J.G. van der Corput"
    assert one["title"] == "Über Summen von Primzahlen und Primzahlquadraten"
    assert one["journal"] == "Math. Ann."
    assert one["volume"] == "116"
    assert one["year"] == "1939"
    assert one["pages"] == "1--50"
    assert not one["_extraction_review"]
    assert two["author"] == three["author"] == one["author"]
    assert two["_author_repeated_from"] == "one"
    assert three["_author_repeated_from"] == "two"
    assert three["year"] == "2003"
    assert two["_extraction_review"] and three["_extraction_review"]
    assert "journal" not in three
    assert four["title"] == "A new proof of Szemerédi's theorem"
    assert four["pages"] == "529--551"
    ambiguous = parse_bbl(source.replace(r"\hrulefill", "not a reference to the author"))
    assert "_author_repeated_from" not in ambiguous[1]


def test_emphasized_title_year_and_month_before_url():
    raw = r"""\begin{thebibliography}{3}
    \bibitem{one} Amina Yu and Erik Jones,
    \emph{Breaking Character: Are Letters Enough?},
    \emph{2022}, April,
    \url{https://arxiv.org/pdf/2204.04748.pdf}.
    \bibitem{two} Amina Yu, \emph{An experiment}, \emph{1997}, May,
    \url{https://example.org/abc}, \emph{Green Press}.
    \bibitem{three} Amina Yu, \emph{An experiment}, \emph{1997}, May,
    \url{https://example.org/abc}; and another article.
    \end{thebibliography}"""
    first, second, third = parse_bbl(raw)
    assert first["author"] == "Amina Yu and Erik Jones"
    assert first["title"] == "Breaking Character: Are Letters Enough?"
    assert first["year"] == "2022" and first["eprint"] == "2204.04748"
    assert not first["_extraction_review"]
    assert second["publisher"] == "Green Press" and second["month"] == "May"
    assert third["_extraction_review"]


def test_bbl_parenthesized_year_journal_macros_multi_bib_and_biblatex_prefix_refsection() -> None:
    # 1. Parenthesized (YYYY). block, AASTeX/RevTeX journal macros, and multiple thebibliography blocks
    bbl = r"""
    \begin{thebibliography}{2}
    \bibitem{paren2024}
    A. Smith.
    \newblock (2024).
    \newblock Real Title After Parenthesized Year.
    \newblock NeurIPS.

    \bibitem{astro2020}
    B. Jones, \apj, 900, 12 (2020).
    \end{thebibliography}

    \begin{thebibliography}{2}
    \bibitem{supp_prl}
    C. Lee, \prl, 125, 041101 (2020).

    \bibitem{supp_mnras}
    D. Patel.
    \newblock Galaxy Formation Models.
    \newblock \mnras, 501(2):1200--1215, 2021.
    \end{thebibliography}
    """
    entries = parse_bbl(bbl)
    by_id = {e["ID"]: e for e in entries}
    assert set(by_id) == {"paren2024", "astro2020", "supp_prl", "supp_mnras"}
    assert by_id["paren2024"]["title"] == "Real Title After Parenthesized Year"
    assert by_id["paren2024"]["year"] == "2024"
    assert by_id["paren2024"]["_extraction_review"] is False
    assert by_id["astro2020"]["journal"] == "Astrophys. J."
    assert by_id["astro2020"]["volume"] == "900"
    assert by_id["astro2020"]["pages"] == "12"
    assert by_id["astro2020"]["year"] == "2020"
    assert by_id["supp_prl"]["journal"] == "Phys. Rev. Lett."
    assert by_id["supp_mnras"]["journal"] == "Mon. Not. R. Astron. Soc"

    # 2. BibLaTeX prefix/suffix and deduplication across \refsection blocks
    blx = r"""
    \refsection{0}
    \entry{maaten2008}{article}{}
      \name{author}{2}{}{%
        {{hash=aaa}{family={Maaten}, given={Laurens}, prefix={van\bibnamedelima der}}}%
        {{hash=bbb}{family={Smith}, given={John}, suffix={Jr.}}}%
      }
      \field{title}{Visualizing Data using t-SNE}
      \field{journaltitle}{JMLR}
      \field{year}{2008}
    \endentry
    \endrefsection
    \refsection{1}
    \entry{maaten2008}{article}{}
      \name{author}{2}{}{%
        {{hash=aaa}{family={Maaten}, given={Laurens}, prefix={van\bibnamedelima der}}}%
        {{hash=bbb}{family={Smith}, given={John}, suffix={Jr.}}}%
      }
      \field{title}{Visualizing Data using t-SNE}
      \field{journaltitle}{JMLR}
      \field{year}{2008}
    \endentry
    \endrefsection
    """
    blx_entries = parse_bbl(blx)
    assert len(blx_entries) == 1
    assert blx_entries[0]["author"] == "Laurens van der Maaten and John Smith Jr."
    assert blx_entries[0]["title"] == "Visualizing Data using t-SNE"
