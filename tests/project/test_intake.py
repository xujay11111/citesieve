"""Offline tests for citeguard.project.intake (ZIP safety, preview, grounded LLM)."""

from __future__ import annotations

import base64
import io
import json
import stat
import struct
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from citeguard.project.intake import (
    MAX_PROJECT_BYTES,
    MAX_REQUEST_BYTES,
    extract_project_zip,
    llm_extract_references,
    preview_input,
)


def _make_zip(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_constants_are_50mb() -> None:
    assert MAX_PROJECT_BYTES == 50 * 1024 * 1024
    assert MAX_REQUEST_BYTES == 50 * 1024 * 1024


def test_streaming_zip_bomb_spoofed_file_size_aborts_and_cleans_up(tmp_path: Path) -> None:
    """Actual decompressed byte streaming aborts & cleans up even when ZipInfo.file_size is spoofed to 0."""
    payload = b"A" * (512 * 1024)
    real_zip = _make_zip({"bomb.tex": payload})

    # 1. Spoofed info.file_size == 0 while stream yields 512KB of actual bytes
    orig_zipfile = zipfile.ZipFile

    class _SpoofedSizeZipFile(orig_zipfile):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._real_sizes: dict[str, int] = {}

        def infolist(self) -> list[zipfile.ZipInfo]:
            infos = super().infolist()
            for info in infos:
                self._real_sizes[info.filename] = info.file_size
                info.file_size = 0
            return infos

        def open(self, name: zipfile.ZipInfo | str, mode: str = "r", pwd: bytes | None = None):
            if isinstance(name, zipfile.ZipInfo) and name.filename in self._real_sizes:
                name.file_size = self._real_sizes[name.filename]
            return super().open(name, mode=mode, pwd=pwd)

    target = tmp_path / "extracted_bomb"
    with patch("citeguard.project.intake.zipfile.ZipFile", _SpoofedSizeZipFile):
        with pytest.raises(ValueError, match="maximum decompressed size"):
            extract_project_zip(real_zip, target, max_bytes=128 * 1024)
    assert not target.exists()

    # 2. Tampered raw binary header (file_size=0 in local + central headers) also aborts & cleans up!
    raw_zip = bytearray(real_zip)
    local_sig = raw_zip.find(b"PK\x03\x04")
    cd_sig = raw_zip.find(b"PK\x01\x02")
    raw_zip[local_sig + 22 : local_sig + 26] = struct.pack("<I", 0)
    raw_zip[cd_sig + 24 : cd_sig + 28] = struct.pack("<I", 0)
    target2 = tmp_path / "extracted_tampered"
    with pytest.raises(ValueError, match="Corrupted or invalid ZIP"):
        extract_project_zip(bytes(raw_zip), target2, max_bytes=128 * 1024)
    assert not target2.exists()


def test_zip_rejects_max_files_and_cleans_up(tmp_path: Path) -> None:
    files = {f"f{i}.tex": "hello" for i in range(6)}
    target = tmp_path / "too_many"
    with pytest.raises(ValueError, match="maximum file limit"):
        extract_project_zip(_make_zip(files), target, max_files=3)
    assert not target.exists()


def test_zip_rejects_symlinks_and_path_traversal(tmp_path: Path) -> None:
    # 1. Symlink entry
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("link.tex")
        info.create_system = 3  # Unix
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    target_sym = tmp_path / "sym"
    with pytest.raises(ValueError, match="symbolic link"):
        extract_project_zip(buf.getvalue(), target_sym)
    assert not target_sym.exists()

    # 2. Path traversal (..)
    target_trav = tmp_path / "trav"
    with pytest.raises(ValueError, match="path traversal"):
        extract_project_zip(_make_zip({"../escape.tex": "evil"}), target_trav)
    assert not target_trav.exists()

    # 3. Absolute path
    target_abs = tmp_path / "abs"
    with pytest.raises(ValueError, match="path traversal"):
        extract_project_zip(_make_zip({"/etc/evil.tex": "evil"}), target_abs)
    assert not target_abs.exists()


def test_preview_multi_main_zip_returns_dropdown_candidates() -> None:
    zip_bytes = _make_zip(
        {
            "paper_a.tex": "\\documentclass{article}\\begin{document}\\cite{a1}\\bibliography{refs}\\end{document}",
            "paper_b.tex": "\\documentclass{article}\\begin{document}\\cite{b1}\\bibliography{refs}\\end{document}",
            "refs.bib": (
                "@article{a1, title={Paper A}, author={Alice Lee}, year={2023}}\n"
                "@article{b1, title={Paper B}, author={Bob Chen}, year={2024}}\n"
            ),
        }
    )
    b64 = base64.b64encode(zip_bytes).decode("ascii")

    # Without main_tex -> returns candidate tex_files for UI dropdown cleanly (no exception!)
    first = preview_input({"filename": "submission.zip", "content_base64": b64})
    assert first["format"] == "zip"
    assert sorted(first["tex_files"]) == ["paper_a.tex", "paper_b.tex"]
    assert first["selected_main"] == ""
    assert first["entries"] == []
    assert any(d["code"] == "MULTIPLE_MAIN_TEX" for d in first["diagnostics"])

    # With chosen main_tex -> collects only cited entries for paper_b.tex
    second = preview_input(
        {"filename": "submission.zip", "content_base64": b64, "main_tex": "paper_b.tex"}
    )
    assert second["format"] == "zip"
    assert second["selected_main"] == "paper_b.tex"
    assert [e["ID"] for e in second["entries"]] == ["b1"]
    assert second["raw_bib"] is not None
    assert "Paper B" in second["raw_bib"]


def test_preview_bib_and_txt_formats() -> None:
    bib_text = (
        "@inproceedings{vaswani2017,\n"
        "  title = {Attention Is All You Need},\n"
        "  author = {Ashish Vaswani and Noam Shazeer},\n"
        "  booktitle = {NeurIPS},\n"
        "  year = {2017}\n"
        "}\n"
    )
    res_bib = preview_input({"filename": "refs.bib", "content": bib_text})
    assert res_bib["format"] == "bib"
    assert res_bib["extraction_review_required"] is False
    assert res_bib["raw_bib"] == bib_text
    assert len(res_bib["entries"]) == 1
    assert res_bib["entries"][0]["ID"] == "vaswani2017"

    txt = (
        "[1] Ashish Vaswani and Noam Shazeer. Attention Is All You Need. "
        "NeurIPS, 2017. https://arxiv.org/abs/1706.03762\n"
    )
    res_txt = preview_input({"filename": "refs.txt", "content": txt})
    assert res_txt["format"] == "txt"
    assert res_txt["extraction_review_required"] is True
    assert len(res_txt["entries"]) == 1
    assert res_txt["entries"][0]["eprint"] == "1706.03762"
    assert res_txt["entries"][0]["year"] == "2017"


def test_llm_extract_ssrf_blocking_and_grounding() -> None:
    blocks = ["[1] Alice Smith. Real Paper Title. Nature, 2022. doi:10.1000/abc"]

    # Link-local / cloud metadata ALWAYS blocked even if allow_private_provider=True
    with pytest.raises(ValueError, match="Blocked link-local"):
        llm_extract_references(
            blocks,
            {"base_url": "http://169.254.169.254/v1", "model": "gpt-4o-mini"},
            allow_private_provider=True,
        )

    # Private non-loopback IP blocked by default
    with pytest.raises(ValueError, match="Blocked private network"):
        llm_extract_references(
            blocks,
            {"base_url": "http://10.0.0.5:8000/v1", "model": "local-llm"},
            allow_private_provider=False,
        )

    # Loopback allowed & grounding discards hallucinated fields
    fake_llm_resp = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "references": [
                                {
                                    "index": 1,
                                    "title": "Real Paper Title",
                                    "author": "Alice Smith",
                                    "year": "2099",  # ungrounded!
                                    "doi": "10.9999/invented",  # ungrounded!
                                }
                            ]
                        }
                    )
                }
            }
        ]
    }

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return json.dumps(fake_llm_resp).encode("utf-8")

    with patch("urllib.request.OpenerDirector.open", return_value=_FakeResp()):
        entries, notes = llm_extract_references(
            blocks,
            {"base_url": "http://127.0.0.1:11434/v1", "model": "llama3"},
        )
    assert entries[0]["title"] == "Real Paper Title"
    assert entries[0]["year"] == "2022"  # ungrounded 2099 rejected
    assert entries[0]["doi"] == "10.1000/abc"  # ungrounded DOI rejected
    assert any(n["code"] == "UNGROUNDED_EXTRACTED_FIELD" for n in notes)


def test_pdf_static_title_splitter_preserves_dots_and_splits_glued_venue() -> None:
    """Real-paper regressions from arXiv:2612.13684v1 (ref-034 dots.tts, ref-055 glued Science Advances)."""
    from citeguard.project.intake import literal_fields

    # ref-034 with author prefix: dots.tts MUST NOT truncate to "dots"
    ref34_authored = literal_fields(
        "[34] RedNote HiLab. dots.tts Technical Report. arXiv preprint arXiv:2606.07080, 2026.",
        34,
    )
    assert ref34_authored["title"] == "dots.tts Technical Report"
    assert ref34_authored["eprint"] == "2606.07080"
    assert ref34_authored["year"] == "2026"

    # ref-034 without explicit author prefix
    ref34_bare = literal_fields(
        "[34] dots.tts Technical Report. arXiv:2606.07080, 2026.",
        34,
    )
    assert ref34_bare["title"] == "dots.tts Technical Report"
    assert ref34_bare["eprint"] == "2606.07080"

    # Embedded dotted software/version tokens (Node.js, v2.5) stay intact
    ref_node = literal_fields(
        "[12] Jane Doe. Scaling Node.js v2.5 Event Loops. Proceedings of USENIX ATC, 2024.",
        12,
    )
    assert ref_node["title"] == "Scaling Node.js v2.5 Event Loops"
    assert ref_node["year"] == "2024"

    # ref-055: glued period before capitalized journal/volume splits cleanly!
    ref55 = literal_fields(
        "[55] Andrew Reece, Gus Cooney, Peter Bull, et al. The CANDOR corpus: "
        "Insights from a large multimodal dataset of naturalistic conversation."
        "Science Advances, 9(13):eadf3197, 2023.",
        55,
    )
    assert (
        ref55["title"]
        == "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation"
    )
    assert ref55["year"] == "2023"


def test_pdf_appendix_boundary_defragmentation_and_degenerate_fragment_filter() -> None:
    """Live 2612.13658v1 PDF regressions: stop at supplementary headings, rejoin word-per-line, drop garbage."""
    import base64

    from citeguard.project.intake import (
        _extract_reference_section_from_text,
        _is_fragmented_pdf_section,
        split_references,
    )

    # 1. Post-reference headings (Supplementary Information / Table / Figure / Supporting Information / Appendix)
    for heading in (
        "Appendix A: Additional Results",
        "Supplementary Material",
        "Supplementary Information",
        "Supplementary Table 1: Hyperparameters",
        "Supplementary Figure 2: Convergence",
        "Supporting Information",
    ):
        pdf_text = (
            "1 Introduction\nBody text.\n\n"
            "References\n"
            "[1] John Jumper and Richard Evans. Highly accurate protein structure prediction with AlphaFold. Nature, 2021.\n"
            "[2] Zeming Lin and Alexander Rives. Evolutionary-scale prediction of atomic-level protein structure. Science, 2023.\n\n"
            f"{heading}\n"
            "*\n000 These\nmapping.\n0.678]\nthe\n"
        )
        section, _notes = _extract_reference_section_from_text(pdf_text)
        assert "0.678]" not in section, f"Failed to stop at heading: {heading}"
        assert "mapping." not in section, f"Failed to stop at heading: {heading}"
        assert "AlphaFold" in section
        assert "Evolutionary-scale" in section

    # 2. Fragmented word-per-line PDF reference section rejoins into clean entries instead of 1-word fragments
    frag_pdf_text = (
        "Introduction\nSome text.\n\n"
        "References\n"
        "[1]\nAshish\nVaswani,\nNoam\nShazeer.\nAttention\nIs\nAll\nYou\nNeed.\nNeurIPS,\n2017.\n"
        "[2]\nKaiming\nHe,\nJian\nSun.\nDeep\nResidual\nLearning\nfor\nImage\nRecog-\nnition.\nCVPR,\n2016.\n"
        "Supplementary\nTable 1\n0.678]\n*\n"
    )
    raw_after_heading = frag_pdf_text.split("References\n", 1)[1]
    assert _is_fragmented_pdf_section(raw_after_heading) is True
    rejoined, _ = _extract_reference_section_from_text(frag_pdf_text)
    blocks = split_references(rejoined)
    assert len(blocks) == 2
    assert "Attention Is All You Need" in blocks[0]
    assert "Recognition" in blocks[1]

    # 3. End-to-end preview_input(format='pdf') filters degenerate noise fragments & emits single EXTRACTION_REVIEW
    noisy_section = "\n\n".join(
        [
            "John Jumper and Richard Evans. Highly accurate protein structure prediction with AlphaFold. Nature, 2021.",
            "*",
            "000 These",
            "mapping.",
            "0.678]",
            "the",
            "0.112 0.234 0.456 0.678 0.890 0.912 0.345",
            "arXiv:2401.12345",
            "Ashish Vaswani and Noam Shazeer. Attention Is All You Need. NeurIPS, 2017.",
        ]
    )
    fake_pages = [{"page": 10, "text": noisy_section}]
    fake_notes = [
        {
            "code": "EXTRACTION_REVIEW",
            "severity": "warning",
            "message": "PDF references extracted statically; verify boundaries and field accuracy against the paper",
        }
    ]
    b64_dummy = base64.b64encode(b"%PDF-1.4 dummy").decode("ascii")
    with patch(
        "citeguard.project.intake._extract_pdf_references",
        return_value=(noisy_section, fake_pages, fake_notes),
    ):
        prev = preview_input(
            {"filename": "2612.13658v1.pdf", "format": "pdf", "content_base64": b64_dummy}
        )

    assert prev["format"] == "pdf"
    # Kept: Jumper 2021, arXiv:2401.12345 (has identifier), Vaswani 2017; dropped all 6 garbage fragments!
    assert len(prev["entries"]) == 3
    assert [e["ID"] for e in prev["entries"]] == ["ref-001", "ref-002", "ref-003"]
    assert "AlphaFold" in prev["entries"][0]["title"]
    assert prev["entries"][1]["eprint"] == "2401.12345"
    assert "Attention Is All You Need" in prev["entries"][2]["title"]
    review_diags = [d for d in prev["diagnostics"] if d["code"] == "EXTRACTION_REVIEW"]
    assert len(review_diags) == 1
    assert "filtered 6" in review_diags[0]["message"]
