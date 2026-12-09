"""Offline tests for native .bbl parser (natbib, IEEE, ACM, biblatex, plain) and latex .bbl fallback."""

from __future__ import annotations

from pathlib import Path

from citeguard.project.bbl import inspect_bbl, parse_bbl
from citeguard.project.intake import preview_input
from citeguard.project.latex import collect_latex_project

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
    from citeguard.workflow.pipeline import is_non_paper_url_entry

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
