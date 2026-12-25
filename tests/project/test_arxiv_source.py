"""Offline tests for citesieve.project.arxiv_source (spec parsing, tar safety, .bib/.bbl/.pdf priority)."""

from __future__ import annotations

import gzip
import io
import tarfile
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec


def _make_targz(files: dict[str, bytes | str], *, extra_members: list[tarfile.TarInfo] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in files.items():
            raw = content.encode("utf-8") if isinstance(content, str) else content
            info = tarfile.TarInfo(name=name)
            info.size = len(raw)
            tf.addfile(info, io.BytesIO(raw))
        for member in extra_members or []:
            tf.addfile(member)
    return buf.getvalue()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("arxiv:2612.13684", "2612.13684"),
        ("arXiv:2612.13684v1", "2612.13684v1"),
        ("2612.13684v1", "2612.13684v1"),
        ("1706.03762", "1706.03762"),
        ("hep-th/9901001", "hep-th/9901001"),
        ("arxiv:math.GT/0309136v2", "math.GT/0309136v2"),
        ("https://arxiv.org/abs/2612.13684v1", "2612.13684v1"),
        ("https://arxiv.org/pdf/2612.13684v1.pdf", "2612.13684v1"),
        ("https://arxiv.org/src/2612.13684", "2612.13684"),
        ("https://arxiv.org/e-print/2612.13684v2", "2612.13684v2"),
        ("https://arxiv.org/html/2612.13684v1", "2612.13684v1"),
        ("not-an-arxiv-id", None),
        ("references.bib", None),
        ("https://example.org/abs/2612.13684", None),
    ],
)
def test_parse_arxiv_spec(raw: str, expected: str | None) -> None:
    assert parse_arxiv_spec(raw) == expected


def test_fetch_arxiv_paper_prefers_bib_then_bbl_then_single_tex_then_pdf() -> None:
    # 1. tar.gz with .bib -> source_kind == "arxiv_bib"
    tar_with_bib = _make_targz(
        {
            "main.tex": "\\documentclass{article}\\begin{document}\\cite{k1}\\bibliography{refs}\\end{document}",
            "refs.bib": "@article{k1, title={Real Bib Paper}, author={Alice Smith}, year={2025}}\n",
        }
    )
    with patch.object(sources, "fetch_bytes", return_value=(tar_with_bib, "application/x-eprint-tar")):
        res = fetch_arxiv_paper("arxiv:2501.00001")
    assert res["source_kind"] == "arxiv_bib"
    assert res["format"] == "bib"
    assert res["extraction_review_required"] is False
    assert [e["ID"] for e in res["entries"]] == ["k1"]
    assert res["raw_bib"] is not None

    # 2. tar.gz with .bbl only (typical arXiv submission!) -> source_kind == "arxiv_bbl"
    tar_with_bbl = _make_targz(
        {
            "main.tex": "\\documentclass{article}\\begin{document}\\cite{dots2026}\\bibliography{refs}\\end{document}",
            "main.bbl": (
                "\\begin{thebibliography}{1}\n"
                "\\bibitem[HiLab(2026)]{dots2026}\n"
                "{RedNote HiLab}.\n"
                "\\newblock dots.tts Technical Report.\n"
                "\\newblock \\emph{arXiv preprint arXiv:2606.07080}, 2026.\n"
                "\\end{thebibliography}\n"
            ),
        }
    )
    with patch.object(sources, "fetch_bytes", return_value=(tar_with_bbl, "application/x-eprint-tar")):
        res_bbl = fetch_arxiv_paper("2612.13684v1")
    assert res_bbl["source_kind"] == "arxiv_bbl"
    assert res_bbl["format"] == "bbl"
    assert res_bbl["extraction_review_required"] is False
    assert res_bbl["entries"][0]["title"] == "dots.tts Technical Report"

    # 3. Single gzipped .tex with inline \begin{thebibliography} -> source_kind == "arxiv_bbl"
    single_tex = (
        b"\\documentclass{article}\\begin{document}\\cite{solo1}\n"
        b"\\begin{thebibliography}{1}\n"
        b"\\bibitem{solo1} Alice Smith. \\newblock Solo Paper. \\newblock Nature, 2024.\n"
        b"\\end{thebibliography}\\end{document}\n"
    )
    gz_tex = gzip.compress(single_tex)
    with patch.object(sources, "fetch_bytes", return_value=(gz_tex, "application/x-eprint")):
        res_gz = fetch_arxiv_paper("arxiv:2401.12345")
    assert res_gz["source_kind"] == "arxiv_bbl"
    assert res_gz["format"] == "bbl"
    assert [e["ID"] for e in res_gz["entries"]] == ["solo1"]

    # 4. e-print fails -> falls back to https://arxiv.org/pdf/<id> -> source_kind == "arxiv_pdf"
    called_urls: list[str] = []

    def fake_fetch(url: str, **_kw):
        called_urls.append(url)
        if "/e-print/" in url:
            raise sources.ApiRequestError("no source uploaded")
        return b"%PDF-1.4 dummy", "application/pdf"

    fake_pdf_preview = {
        "filename": "arxiv-2401.99999.pdf",
        "format": "pdf",
        "entries": [{"ID": "ref-001", "title": "Fallback PDF Paper"}],
        "diagnostics": [],
        "tex_files": [],
        "selected_main": "",
        "extraction_review_required": True,
        "raw_bib": None,
    }
    with (
        patch.object(sources, "fetch_bytes", side_effect=fake_fetch),
        patch("citesieve.project.arxiv_source.preview_input", return_value=dict(fake_pdf_preview)),
    ):
        res_pdf = fetch_arxiv_paper("arxiv:2401.99999")
    assert called_urls == [
        "https://arxiv.org/e-print/2401.99999",
        "https://arxiv.org/pdf/2401.99999",
    ]
    assert res_pdf["source_kind"] == "arxiv_pdf"
    assert res_pdf["extraction_review_required"] is True


@pytest.mark.parametrize("needs_review", [False, True])
@pytest.mark.parametrize("archive", [False, True])
def test_arxiv_bbl_propagates_extraction_review(archive: bool, needs_review: bool) -> None:
    bbl = (
        "\\begin{thebibliography}{2}\n"
        "\\bibitem{good} Alice Smith. \\newblock Solo Paper. \\newblock Nature, 2024.\n"
    )
    if needs_review:
        bbl += "\\bibitem{uncertain} Unstructured citation without recognizable fields.\n"
    bbl += "\\end{thebibliography}\n"
    main = "\\documentclass{article}\\begin{document}\\nocite{*}"
    if archive:
        content = _make_targz({"main.tex": main + "\\end{document}", "main.bbl": bbl})
    else:
        content = gzip.compress((main + bbl + "\\end{document}").encode())
    with patch.object(sources, "fetch_bytes", return_value=(content, "application/x-eprint")):
        result = fetch_arxiv_paper("2401.12345")
    assert result["source_kind"] == "arxiv_bbl"
    assert [entry["_extraction_review"] for entry in result["entries"]] == (
        [False, True] if needs_review else [False]
    )
    assert result["extraction_review_required"] is needs_review


def test_fetch_arxiv_paper_blocks_tar_slip_symlink_and_tar_bomb() -> None:
    # 1. Tar-slip (..) MUST abort immediately (never fall back to PDF!)
    tar_slip = _make_targz({"../../escape.tex": "evil"})
    with patch.object(sources, "fetch_bytes", return_value=(tar_slip, "application/x-eprint-tar")):
        with pytest.raises(ValueError, match="path traversal"):
            fetch_arxiv_paper("arxiv:2501.00002")

    # 2. Symlink member MUST abort immediately
    sym = tarfile.TarInfo(name="link.tex")
    sym.type = tarfile.SYMTYPE
    sym.linkname = "/etc/passwd"
    tar_sym = _make_targz({"main.tex": "hi"}, extra_members=[sym])
    with patch.object(sources, "fetch_bytes", return_value=(tar_sym, "application/x-eprint-tar")):
        with pytest.raises(ValueError, match="non-regular entry"):
            fetch_arxiv_paper("arxiv:2501.00003")

    # 3. Streaming tar-bomb exceeding max_bytes MUST abort immediately
    tar_bomb = _make_targz({"huge.tex": b"A" * (256 * 1024)})
    with patch.object(sources, "fetch_bytes", return_value=(tar_bomb, "application/x-eprint-tar")):
        with pytest.raises(ValueError, match="maximum decompressed size"):
            fetch_arxiv_paper("arxiv:2501.00004", max_bytes=64 * 1024)


@pytest.mark.parametrize("archive", [False, True])
def test_arxiv_duplicate_bbl_keys_preserve_rows_and_ambiguous_contexts(archive: bool) -> None:
    bbl = r"""
    \begin{thebibliography}{3}
    \bibitem{same} Alice Smith. \newblock First Paper. \newblock Nature, 2020.
    \bibitem{same} Bob Jones. \newblock Second Paper. \newblock Science, 2021.
    \bibitem{other} Carol Brown. \newblock Third Paper. \newblock Nature, 2022.
    \end{thebibliography}
    """
    main = r"\documentclass{article}\begin{document}A result \cite{same,other}."
    if archive:
        content = _make_targz({"main.tex": main + r"\end{document}", "main.bbl": bbl})
    else:
        content = gzip.compress((main + bbl + r"\end{document}").encode())
    with patch.object(sources, "fetch_bytes", return_value=(content, "application/x-eprint")):
        result = fetch_arxiv_paper("2401.12345")
    assert [e["ID"] for e in result["entries"]] == ["same", "same__duplicate_2", "other"]
    assert any(d["code"] == "DUPLICATE_BBL_KEY" for d in result["diagnostics"])
    assert all(not e.get("_citation_locations") for e in result["entries"] if e.get("_original_key"))
    assert set(result["citation_contexts"]) == {"other"}
    assert result["citation_contexts"]["other"][0]["co_cited_keys"] == []


def test_tar_member_limit_extension_filter_and_bounded_decompression(tmp_path) -> None:
    from citesieve.project.arxiv_source import _extract_project_tar

    # 1. Directory-only bomb exceeds max_members even with 0 extracted files
    dir_members = []
    for i in range(15):
        ti = tarfile.TarInfo(name=f"dir_{i}/")
        ti.type = tarfile.DIRTYPE
        dir_members.append(ti)
    dir_tar = _make_targz({}, extra_members=dir_members)
    with pytest.raises(ValueError, match="maximum member limit"):
        _extract_project_tar(dir_tar, tmp_path / "dirs", max_members=10)

    # 2. Figure-heavy tar with 600 .png files + 2 TeX/Bib files succeeds under max_files=500
    many_figs: dict[str, bytes | str] = {f"figs/fig_{i}.png": b"\x89PNG\r\n" for i in range(600)}
    many_figs["main.tex"] = "\\documentclass{article}\\begin{document}\\cite{k1}\\bibliography{refs}\\end{document}"
    many_figs["refs.bib"] = "@article{k1, title={Real}, author={Alice Smith}, year={2024}}\n"
    fig_tar = _make_targz(many_figs)
    extracted = _extract_project_tar(fig_tar, tmp_path / "figs_ok", max_files=500)
    assert (extracted / "main.tex").is_file()
    assert (extracted / "refs.bib").is_file()
    assert not (extracted / "figs" / "fig_0.png").exists()

    # 3. Compressed non-TeX tar bomb exceeding stream byte cap aborts cleanly
    png_bomb = _make_targz({"huge.png": b"\x00" * (512 * 1024), "main.tex": "hi"})
    with pytest.raises(ValueError, match="maximum decompressed size"):
        _extract_project_tar(png_bomb, tmp_path / "png_bomb", max_bytes=64 * 1024)
