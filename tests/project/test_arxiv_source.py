"""Offline tests for citeguard.project.arxiv_source (spec parsing, tar safety, .bib/.bbl/.pdf priority)."""

from __future__ import annotations

import gzip
import io
import tarfile
from unittest.mock import patch

import pytest

from citeguard import sources
from citeguard.project.arxiv_source import fetch_arxiv_paper, parse_arxiv_spec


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
        patch("citeguard.project.arxiv_source.preview_input", return_value=dict(fake_pdf_preview)),
    ):
        res_pdf = fetch_arxiv_paper("arxiv:2401.99999")
    assert called_urls == [
        "https://arxiv.org/e-print/2401.99999",
        "https://arxiv.org/pdf/2401.99999",
    ]
    assert res_pdf["source_kind"] == "arxiv_pdf"
    assert res_pdf["extraction_review_required"] is True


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
