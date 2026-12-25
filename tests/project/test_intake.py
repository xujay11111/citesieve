"""Offline tests for citesieve.project.intake (ZIP safety, preview, grounded LLM)."""

from __future__ import annotations

import base64
import io
import json
import stat
import struct
import time
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from citesieve.project.intake import (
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
    with patch("citesieve.project.intake.zipfile.ZipFile", _SpoofedSizeZipFile):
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


@pytest.mark.parametrize("needs_review", [False, True])
@pytest.mark.parametrize("kind", ["bbl", "tex", "zip"])
def test_preview_propagates_bbl_extraction_review(kind: str, needs_review: bool) -> None:
    bbl = (
        "\\begin{thebibliography}{2}\n"
        "\\bibitem{good} Alice Smith. \\newblock Solo Paper. \\newblock Nature, 2024.\n"
    )
    if needs_review:
        bbl += "\\bibitem{uncertain} Unstructured citation without recognizable fields.\n"
    bbl += "\\end{thebibliography}\n"
    if kind == "zip":
        archive = _make_zip({
            "main.tex": "\\documentclass{article}\\begin{document}\\nocite{*}\\end{document}",
            "main.bbl": bbl,
        })
        payload = {"filename": "submission.zip", "content_base64": base64.b64encode(archive).decode()}
    else:
        payload = {"filename": f"refs.{kind}", "format": kind, "content": bbl}
    result = preview_input(payload)
    assert result["format"] == kind
    assert [entry["_extraction_review"] for entry in result["entries"]] == (
        [False, True] if needs_review else [False]
    )
    assert result["extraction_review_required"] is needs_review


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
    from citesieve.project.intake import literal_fields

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


@pytest.mark.parametrize(
    ("reference", "title", "year"),
    [
        (
            "Structured information extraction from scientiﬁc text with large language models. "
            "Nature Communications , 15 (1), 1418, 2024. arXiv:2212.05238.",
            "Structured information extraction from scientiﬁc text with large language models",
            "2024",
        ),
        (
            "Can Node.js v2.5 handle U.S. data? Software Methods, 8 ( 2 ):104–109, 2023.",
            "Can Node.js v2.5 handle U.S. data?",
            "2023",
        ),
        (
            "深度学习能识别 v2.5 噪音吗？ Software Methods, 8 (2):104, 2023.",
            "深度学习能识别 v2.5 噪音吗？",
            "2023",
        ),
        (
            "Experiments with Node.js v2.5. Model Groups , 15 (1), 1418 observations, 2024.",
            "Experiments with Node.js v2.5. Model Groups , 15 (1), 1418 observations",
            "2024",
        ),
    ],
)
def test_pdf_static_title_splitter_recognizes_spaced_journal_citation(
    reference: str, title: str, year: str
) -> None:
    from citesieve.project.intake import literal_fields

    raw = f"[2] Jane Doe. {reference}"
    entry = literal_fields(raw, 2)
    assert entry["title"] == title
    assert entry["year"] == year
    assert entry["_raw_reference"] == raw
    assert entry["_extraction_review"] is True


def test_pdf_appendix_boundary_defragmentation_and_degenerate_fragment_filter() -> None:
    """Live 2612.13658v1 PDF regressions: stop at supplementary headings, rejoin word-per-line, drop garbage."""
    import base64

    from citesieve.project.intake import (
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
        "citesieve.project.intake._extract_pdf_references",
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


def test_uploaded_pdf_reference_locations_reach_the_job_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    from citesieve.workflow import jobs

    writer = pypdf.PdfWriter()
    first_lines = ["[1]", "Jane", "Doe.", "A", "Study", "of", "Hy-"]
    last_lines = [
        "phenation.", "Proceedings", "of", "Testing,", "2024.",
        "[2]", "Max", "Roe.", "Studies", "in", "Language.", "Methods", "Journal,", "2025.",
    ]
    for lines in (
        ["MANUSCRIPT BODY: NOT A REFERENCE", *first_lines, *last_lines],
        ["References", *first_lines],
        last_lines,
    ):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }),
            }),
        })
        stream = DecodedStreamObject()
        draw_lines = " T* ".join(f"({line}) Tj" for line in lines)
        stream.set_data(f"BT /F1 12 Tf 14 TL 40 760 Td {draw_lines} ET".encode())
        page[NameObject("/Contents")] = stream

    buf = io.BytesIO()
    writer.write(buf)
    encoded_pdf = base64.b64encode(buf.getvalue()).decode()
    preview = preview_input({"filename": "paper.pdf", "content_base64": encoded_pdf})
    entries = preview["entries"]
    assert [entry["_source_page"] for entry in entries] == [2, 3]
    excerpts = [entry["_raw_reference"] for entry in entries]
    assert excerpts[0] == "\n".join(first_lines + last_lines[:5])
    assert excerpts[1] == "\n".join(last_lines[5:])

    def verify(entries: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        return [
            jobs.unverified_reference(entry, RuntimeError("offline fixture"), lang=kwargs["lang"])
            for entry in entries
        ]

    monkeypatch.setattr(jobs, "verify_entries", verify)
    manager = jobs.AuditJobs(state_dir=tmp_path)
    try:
        job_id = manager.start({**preview, "settings": {"cache": False, "follow_up": False}})
        for _ in range(100):
            snapshot = manager.get(job_id)
            if snapshot["status"] not in manager.ACTIVE:
                break
            time.sleep(0.01)
        assert snapshot["status"] == "completed"
        references = snapshot["report"]["references"]
        assert [(ref["source_page"], ref["raw_reference"]) for ref in references] == list(
            zip((2, 3), excerpts, strict=True)
        )
    finally:
        manager.close()

    for record in (preview, snapshot, json.loads((tmp_path / f"job-{job_id}.json").read_text())):
        serialized = json.dumps(record)
        assert encoded_pdf not in serialized
        assert "MANUSCRIPT BODY: NOT A REFERENCE" not in serialized

    grobid_entry = {
        "ID": "b0",
        "ENTRYTYPE": "article",
        "title": "A Study of Hyphenation",
        "_raw_reference": "Jane Doe. A Study of Hyphenation. Proceedings of Testing, 2024.",
    }
    with patch("citesieve.project.grobid.extract_references_grobid", return_value=[grobid_entry]):
        grobid_preview = preview_input({
            "filename": "paper.pdf",
            "content_base64": encoded_pdf,
            "grobid_url": "http://127.0.0.1:8070",
        })
    assert grobid_preview["entries"][0]["_source_page"] == 2
    assert "Hy-\nphenation." in grobid_preview["entries"][0]["_raw_reference"]


def test_static_pdf_uses_layout_for_flattened_apa_references() -> None:
    pytest.importorskip("pypdf")
    older = (
        "Example, A., & Writer, B. (2010). A comparison of reference structures. "
        "BMC Bioinformatics , 11 (1), 492. https://doi.org/10.1186/1234"
    )
    newest = (
        "Writer, B. (2026). New results in reference structures. "
        "Examples and Applications, 24(2), 16. https://doi.org/10.1007/5678"
    )
    preprint = (
        "Dover, C. (2022). Evaluating models (arXiv:2212.05238). arXiv. "
        "https://doi.org/10.48550/arXiv.2212.05238"
    )

    class Page:
        def extract_text(self, *, extraction_mode: str = "plain", **_kwargs: Any) -> str:
            if extraction_mode == "layout":
                return "\n".join(("References", older, newest, preprint))
            return "References  " + "   ".join((older, newest, preprint))

    with patch("pypdf.PdfReader") as reader:
        reader.return_value.is_encrypted = False
        reader.return_value.pages = [Page()]
        result = preview_input({"filename": "example.pdf", "content_base64": "cGRm"})
    assert result["extraction_review_required"]
    assert [
        (entry["title"], entry["year"], entry["doi"], entry.get("eprint"), entry["_source_page"])
        for entry in result["entries"]
    ] == [
        ("A comparison of reference structures", "2010", "10.1186/1234", None, 1),
        ("New results in reference structures", "2026", "10.1007/5678", None, 1),
        ("Evaluating models", "2022", "10.48550/arxiv.2212.05238", "2212.05238", 1),
    ]
    assert [entry["_raw_reference"] for entry in result["entries"]] == [older, newest, preprint]


@pytest.mark.parametrize(
    "error", [TypeError("Unsupported extraction mode"), RuntimeError("Bad PDF layout")]
)
def test_static_pdf_retains_plain_text_when_layout_extraction_fails(error: Exception) -> None:
    pytest.importorskip("pypdf")
    first = (
        "Example, A., & Writer, B. (2010). A comparison of reference structures. "
        "BMC Bioinformatics, 11 (1), 492. https://doi.org/10.1186/1234"
    )
    second = (
        "Writer, B. (2026). New results in reference structures. "
        "Examples and Applications, 24(2), 16. https://doi.org/10.1007/5678"
    )
    flattened = "References  " + "   ".join((first, second))

    class Page:
        def __init__(self, text: str, fail_layout: bool = False) -> None:
            self.text = text
            self.fail_layout = fail_layout

        def extract_text(self, *, extraction_mode: str = "plain", **_kwargs: Any) -> str:
            if extraction_mode == "layout" and self.fail_layout:
                raise error
            return self.text

    with patch("pypdf.PdfReader") as reader:
        reader.return_value.is_encrypted = False
        normal_page = Page("References\n" + first)
        reader.return_value.pages = [normal_page, Page(flattened)]
        payload = {"filename": "example.pdf", "content_base64": "cGRm"}
        plain = preview_input(payload)
        reader.return_value.pages = [normal_page, Page(flattened, fail_layout=True)]
        result = preview_input(payload)

    assert plain["entries"]
    assert result["entries"] == plain["entries"]
    assert result["extraction_review_required"]
    [warning] = [d for d in result["diagnostics"] if d["code"] == "PDF_LAYOUT_FALLBACK"]
    assert warning["severity"] == "warning"
    assert "Verify reference boundaries" in warning["message"]


def test_misc_note_only_recovery_preserves_declarations_and_does_not_guess():
    from citesieve.project.intake import _preview_bib_text
    from citesieve.workflow.jobs import validate_entries

    raw = r'''@misc{paper, note={C. Yu and J. Smith, "An explicit title," Mar. 2014, \emph{arXiv:1403.2877}}}
    @misc{software, note={Visit https://example.org/releases for source code}}
    @misc{normal, title={An existing title}, note={Comment on arXiv:1403.2877}}'''
    preview = _preview_bib_text(raw, "notes.bib")
    paper, resource, normal = validate_entries(preview["entries"])
    assert preview["extraction_review_required"] and preview["raw_bib"] == raw
    assert paper["eprint"] == "1403.2877" and paper["year"] == "2014"
    assert paper["author"] == "C. Yu and J. Smith" and paper["title"] == "An explicit title"
    assert paper["_raw_reference"] == paper["note"] and paper["_extraction_review"]
    assert set(paper["_declared_fields"]) == {"ID", "ENTRYTYPE", "note"}
    assert resource["_unparsed_reference"] and not resource.get("url")
    assert not normal.get("eprint") and not normal.get("_extraction_review")


def test_zip_member_limit_and_figure_extension_filtering(tmp_path: Path) -> None:
    # 1. Directory bomb exceeds max_members
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(15):
            zf.writestr(f"d{i}/", "")
    target_dirs = tmp_path / "dirs"
    with pytest.raises(ValueError, match="maximum member limit"):
        extract_project_zip(buf.getvalue(), target_dirs, max_members=10)
    assert not target_dirs.exists()

    # 2. Figure-heavy ZIP with 600 PNG/EPS/PDF assets extracts only LaTeX/bib files under max_files=500
    files: dict[str, bytes | str] = {f"figures/f{i}.png": b"\x89PNG" for i in range(600)}
    files["main.tex"] = "\\documentclass{article}\\begin{document}\\cite{k1}\\bibliography{refs}\\end{document}"
    files["refs.bib"] = "@article{k1, title={Real}, author={Alice Smith}, year={2024}}\n"
    extracted = extract_project_zip(_make_zip(files), tmp_path / "fig_zip", max_files=500)
    assert (extracted / "main.tex").is_file()
    assert (extracted / "refs.bib").is_file()
    assert not (extracted / "figures" / "f0.png").exists()


def test_pdf_reference_start_footers_full_author_date_cjk_and_truncation() -> None:
    from citesieve.project.intake import (
        MAX_TEXT_CHARS,
        _extract_reference_section_from_text,
        _reference_start,
        literal_fields,
        split_references,
    )

    # 1. _reference_start skips early TOC heading and recognizes Works Cited / Literature Cited
    toc_doc = (
        "Table of Contents\n1 Introduction\n5 References\n\n"
        + ("Body paragraph with discussion text. " * 40)
        + "\nReferences\n[1] Alice Smith. Real Paper. Nature, 2024.\n"
    )
    start = _reference_start(toc_doc)
    assert start is not None
    assert toc_doc[start:].lstrip().startswith("[1] Alice Smith")

    for alias in ("Works Cited", "Literature Cited", "References and Notes"):
        doc = f"Body.\n\n{alias}\n[1] Alice Smith. Paper. Nature, 2024.\n"
        s = _reference_start(doc)
        assert s is not None and "[1] Alice Smith" in doc[s:]

    # 2. Repeated bottom-edge running footers stripped alongside top headers
    pytest.importorskip("pypdf")
    footer = "Published as a conference paper at ICLR 2024"
    pages_txt = [
        f"Title\nBody text.\n{footer}\n1",
        f"References\n[1] Alice Smith. First Paper. Nature, 2023.\n{footer}\n2",
        f"[2] Bob Jones. Second Paper. Science, 2024.\n{footer}\n3",
    ]

    class _Page:
        def __init__(self, text: str) -> None:
            self.text = text

        def extract_text(self, **_kw: Any) -> str:
            return self.text

    with patch("pypdf.PdfReader") as reader:
        reader.return_value.is_encrypted = False
        reader.return_value.pages = [_Page(t) for t in pages_txt]
        prev = preview_input({"filename": "iclr.pdf", "content_base64": "cGRm"})
    assert len(prev["entries"]) == 2
    assert all(footer not in e["_raw_reference"] for e in prev["entries"])

    # 3. Numbered 1. run after short intro line
    intro_numbered = (
        "The following references are cited below:\n"
        "1. Alice Smith. First Paper. Nature, 2020.\n"
        "2. Bob Jones. Second Paper. Science, 2021."
    )
    assert len(split_references(intro_numbered)) == 2

    # 4. Full-name author-date splitting without blank lines
    acl_refs = (
        "Ashish Vaswani, Noam Shazeer, and Niki Parmar. 2017. Attention is all you need. In NeurIPS.\n"
        "Jacob Devlin, Ming-Wei Chang, and Kenton Lee. 2019. BERT: Pre-training of deep bidirectional transformers. In NAACL."
    )
    acl_blocks = split_references(acl_refs)
    assert len(acl_blocks) == 2
    assert literal_fields(acl_blocks[0], 1)["year"] == "2017"
    assert literal_fields(acl_blocks[1], 2)["title"] == "BERT: Pre-training of deep bidirectional transformers"

    # 5. CJK / GB/T 7714 splitting and parsing
    cjk_refs = (
        "张三, 李四. 基于深度学习的引文核查方法[J]. 计算机学报, 2023, 46(2): 100-112.\n"
        "王五, 赵六, 等. 大语言模型幻觉检测研究[C]//全国计算语言学学术会议论文集. 北京: 科学出版社, 2024: 50-58.\n"
        "周志华。机器学习[M]。北京：清华大学出版社，2016。"
    )
    cjk_blocks = split_references(cjk_refs)
    assert len(cjk_blocks) == 3
    e1 = literal_fields(cjk_blocks[0], 1)
    assert e1["author"] == "张三 and 李四"
    assert e1["title"] == "基于深度学习的引文核查方法"
    assert e1["journal"] == "计算机学报"
    assert e1["year"] == "2023"
    assert e1["volume"] == "46"
    assert e1["number"] == "2"
    assert e1["pages"] == "100-112"
    e2 = literal_fields(cjk_blocks[1], 2)
    assert e2["author"] == "王五 and 赵六 and others"
    assert e2["ENTRYTYPE"] == "inproceedings"
    assert e2["booktitle"] == "全国计算语言学学术会议论文集"
    e3 = literal_fields(cjk_blocks[2], 3)
    assert e3["author"] == "周志华"
    assert e3["ENTRYTYPE"] == "book"
    assert e3["title"] == "机器学习"

    # 6. Explicit truncation warning & count when MAX_TEXT_CHARS caps
    long_refs = "\n".join(
        f"[{i}] Alice Smith. Long Survey Reference Number {i} About Deep Learning Systems. Nature, 2024."
        for i in range(1, 1200)
    )
    assert len(long_refs) > MAX_TEXT_CHARS
    _sec, trunc_notes = _extract_reference_section_from_text("References\n" + long_refs)
    trunc = next(n for n in trunc_notes if n["code"] == "TEXT_TRUNCATED")
    assert trunc["truncated_chars"] > 0
    assert trunc["truncated_entries"] > 0
    assert "omitted" in trunc["message"]
