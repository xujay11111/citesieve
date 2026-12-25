"""Offline tests for GROBID TEI-XML parsing, OpenReview/PDF URL intake, and LaTeX citation contexts."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from citesieve import sources
from citesieve.project.claims import extract_citation_contexts
from citesieve.project.grobid import (
    extract_references_grobid,
    parse_grobid_tei_xml,
    validate_grobid_url,
)
from citesieve.project.intake import preview_input
from citesieve.project.remote_sources import (
    fetch_openreview_paper,
    fetch_pdf_url_paper,
    is_pdf_url,
    parse_openreview_spec,
)

SAMPLE_TEI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text>
    <back>
      <div type="references">
        <listBibl>
          <biblStruct xml:id="b0" coords="7,10,20,30,40;8,11,22,33,44">
            <analytic>
              <title level="a" type="main">Attention Is All You Need</title>
              <author><persName><forename type="first">Ashish</forename><surname>Vaswani</surname></persName></author>
              <author><persName><forename type="first">Noam</forename><surname>Shazeer</surname></persName></author>
              <idno type="DOI">10.5555/3295222.3295349</idno>
            </analytic>
            <monogr>
              <title level="m">Advances in Neural Information Processing Systems</title>
              <imprint>
                <date type="published" when="2017"/>
                <biblScope unit="volume">30</biblScope>
                <biblScope unit="page" from="5998" to="6008"/>
              </imprint>
            </monogr>
            <note type="raw_reference">Ashish Vaswani and Noam Shazeer. Attention Is All You Need.</note>
          </biblStruct>
          <biblStruct xml:id="b1">
            <analytic>
              <title level="a" type="main">Highly accurate protein structure prediction with AlphaFold</title>
              <author><persName><forename type="first">John</forename><surname>Jumper</surname></persName></author>
              <idno type="DOI">10.1038/s41586-021-03819-2</idno>
            </analytic>
            <monogr>
              <title level="j">Nature</title>
              <imprint>
                <date type="published" when="2021-07-15"/>
                <biblScope unit="volume">596</biblScope>
                <biblScope unit="issue">7873</biblScope>
                <biblScope unit="page" from="583" to="589"/>
              </imprint>
            </monogr>
          </biblStruct>
          <biblStruct xml:id="b2">
            <monogr>
              <title level="m">The Art and Science of Negotiation</title>
              <author><persName><forename type="first">Howard</forename><surname>Raiffa</surname></persName></author>
              <imprint>
                <publisher>Harvard University Press</publisher>
                <date type="published" when="1982"/>
              </imprint>
            </monogr>
          </biblStruct>
        </listBibl>
      </div>
    </back>
  </text>
</TEI>
"""


def test_parse_grobid_tei_xml_and_security_guards() -> None:
    entries = parse_grobid_tei_xml(SAMPLE_TEI_XML, source_file="paper.pdf")
    assert len(entries) == 3

    e0, e1, e2 = entries
    assert e0["ID"] == "b0"
    assert e0["ENTRYTYPE"] == "inproceedings"
    assert e0["title"] == "Attention Is All You Need"
    assert e0["author"] == "Ashish Vaswani and Noam Shazeer"
    assert e0["booktitle"] == "Advances in Neural Information Processing Systems"
    assert e0["year"] == "2017"
    assert e0["pages"] == "5998--6008"
    assert e0["_source_page"] == 7
    assert e0["_raw_reference"] == "Ashish Vaswani and Noam Shazeer. Attention Is All You Need."
    assert e0["doi"] == "10.5555/3295222.3295349"
    assert e0["_source_format"] == "grobid"
    assert e0["_extraction_review"] is False

    assert e1["ENTRYTYPE"] == "article"
    assert e1["journal"] == "Nature"
    assert e1["volume"] == "596"
    assert e1["number"] == "7873"

    assert e2["ENTRYTYPE"] == "book"
    assert e2["publisher"] == "Harvard University Press"
    assert e2["year"] == "1982"

    # Blocks DOCTYPE/ENTITY XXE
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse_grobid_tei_xml("<!DOCTYPE foo><TEI/>")

    # Blocks cloud metadata link-local IP while permitting localhost GROBID
    with pytest.raises(ValueError, match="Blocked link-local"):
        validate_grobid_url("http://169.254.169.254:8070")
    assert validate_grobid_url("http://127.0.0.1:8070/") == "http://127.0.0.1:8070"


def test_preview_input_uses_grobid_and_falls_back_cleanly() -> None:
    b64_pdf = base64.b64encode(b"%PDF-1.4 fake").decode("ascii")

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return SAMPLE_TEI_XML.encode("utf-8")

    # 1. GROBID alive -> clean structured entries, extraction_review_required=False
    with patch("urllib.request.OpenerDirector.open", return_value=_FakeResp()) as opener:
        prev = preview_input(
            {
                "filename": "paper.pdf",
                "format": "pdf",
                "content_base64": b64_pdf,
                "grobid_url": "http://127.0.0.1:8070",
            }
        )
    assert prev["source_format"] == "grobid"
    assert prev["extraction_review_required"] is False
    assert len(prev["entries"]) == 3
    assert b'name="includeRawCitations"\r\n\r\n1\r\n' in opener.call_args.args[0].data

    # 2. GROBID unreachable -> seamless static PDF fallback with GROBID_FALLBACK warning
    fallback_text = (
        "[1] Ashish Vaswani and Noam Shazeer. Attention Is All You Need. NeurIPS, 2017."
    )
    with (
        patch(
            "citesieve.project.grobid.extract_references_grobid",
            side_effect=RuntimeError("Connection refused"),
        ),
        patch(
            "citesieve.project.intake._extract_pdf_references",
            return_value=(
                fallback_text,
                [{"page": 1, "text": fallback_text}],
                [{"code": "EXTRACTION_REVIEW", "severity": "warning", "message": "Static PDF"}],
            ),
        ),
    ):
        prev_fb = preview_input(
            {
                "filename": "paper.pdf",
                "format": "pdf",
                "content_base64": b64_pdf,
                "grobid_url": "http://127.0.0.1:8070",
            }
        )
    assert prev_fb["extraction_review_required"] is True
    assert len(prev_fb["entries"]) == 1
    assert any(d["code"] == "GROBID_FALLBACK" for d in prev_fb["diagnostics"])

    # Direct extract_references_grobid raises RuntimeError on metadata host
    with pytest.raises(RuntimeError, match="Blocked link-local"):
        extract_references_grobid(b"%PDF-1.4", "http://169.254.169.254")


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("openreview:abcDEF_123", "abcDEF_123"),
        ("OpenReview:ICLR2025-xyz", "ICLR2025-xyz"),
        ("https://openreview.net/forum?id=abcDEF_123", "abcDEF_123"),
        ("https://openreview.net/pdf?id=abcDEF_123", "abcDEF_123"),
        ("https://example.org/forum?id=abcDEF_123", None),
        ("arxiv:2612.13684", None),
    ],
)
def test_parse_openreview_spec_and_is_pdf_url(spec: str, expected: str | None) -> None:
    assert parse_openreview_spec(spec) == expected
    assert is_pdf_url("https://proceedings.mlr.press/v202/paper.pdf") is True
    assert is_pdf_url("https://example.org/pdf/12345") is True
    assert is_pdf_url("https://example.org/index.html") is False


def test_fetch_openreview_and_pdf_url_paper_and_ssrf_guard() -> None:
    fake_entries = [
        {
            "ID": "b0",
            "ENTRYTYPE": "inproceedings",
            "title": "Attention Is All You Need",
            "author": "Ashish Vaswani",
            "year": "2017",
        }
    ]
    with (
        patch.object(sources, "fetch_bytes", return_value=(b"%PDF-1.4 fake", "application/pdf")),
        patch(
            "citesieve.project.remote_sources.preview_input",
            return_value={
                "filename": "openreview-abc123.pdf",
                "format": "pdf",
                "entries": fake_entries,
                "diagnostics": [],
                "tex_files": [],
                "selected_main": "",
                "extraction_review_required": True,
                "raw_bib": None,
            },
        ),
    ):
        or_res = fetch_openreview_paper("https://openreview.net/forum?id=abc12345")
        assert or_res["source_kind"] == "openreview_pdf"
        assert or_res["openreview_id"] == "abc12345"
        assert len(or_res["entries"]) == 1

        pdf_res = fetch_pdf_url_paper("https://93.184.216.34/papers/demo.pdf")
        assert pdf_res["source_kind"] == "remote_pdf"
        assert pdf_res["filename"] == "demo.pdf"

    # SSRF guard blocks loopback & private/metadata IPs on remote PDF URLs
    with pytest.raises(ValueError, match="Blocked non-public"):
        fetch_pdf_url_paper("http://127.0.0.1/secret.pdf")
    with pytest.raises(ValueError, match="Blocked non-public"):
        fetch_pdf_url_paper("http://169.254.169.254/latest/meta.pdf")


def test_extract_citation_contexts_multi_file_sections_and_co_citations(tmp_path: Path) -> None:
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\section{Introduction}\n"
        "Transformers revolutionized NLP. "
        "Earlier work introduced self-attention for sequence modeling \\citep{vaswani2017,devlin2019}. "
        "We build directly upon these architectures.\n"
        "% \\cite{commented_out_key}\n"
        "\\input{sections/method}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    sec_dir = tmp_path / "sections"
    sec_dir.mkdir()
    (sec_dir / "method.tex").write_text(
        "\\subsection{Memory Optimization}\n"
        "Serving long contexts requires efficient KV-cache paging. "
        "PagedAttention achieves 2.4x higher throughput without accuracy loss \\cite{kwon2023vllm}. "
        "We adopt a similar block-table design.\n",
        encoding="utf-8",
    )

    contexts: dict[str, list[dict[str, Any]]] = extract_citation_contexts(tmp_path)
    assert "commented_out_key" not in contexts
    assert set(contexts) == {"vaswani2017", "devlin2019", "kwon2023vllm"}

    v_ctx = contexts["vaswani2017"][0]
    assert v_ctx["file"] == "main.tex"
    assert v_ctx["section"] == "Introduction"
    assert "self-attention" in v_ctx["sentence"]
    assert "Transformers revolutionized NLP" in v_ctx["context"]
    assert "We build directly upon these architectures" in v_ctx["context"]
    assert v_ctx["co_cited_keys"] == ["devlin2019"]

    k_ctx = contexts["kwon2023vllm"][0]
    assert k_ctx["file"] == "sections/method.tex"
    assert k_ctx["section"] == "Memory Optimization"
    assert "2.4x higher throughput" in k_ctx["sentence"]
    assert k_ctx["co_cited_keys"] == []


def test_grobid_titleless_journal_fallback_ids_tei_coords_and_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    tei = """<?xml version="1.0" encoding="UTF-8"?>
    <TEI xmlns="http://www.tei-c.org/ns/1.0">
      <text><back><listBibl>
        <biblStruct xml:id="phys1">
          <analytic>
            <author><persName><forename>A.</forename><surname>Einstein</surname></persName></author>
          </analytic>
          <monogr>
            <title level="j">Phys. Rev.</title>
            <imprint>
              <date type="published" when="1935"/>
              <biblScope unit="volume">47</biblScope>
              <biblScope unit="page">777</biblScope>
            </imprint>
          </monogr>
          <note type="raw_reference">A. Einstein, Phys. Rev. 47, 777 (1935). doi:10.1103/PhysRev.47.777 arXiv:2401.12345</note>
        </biblStruct>
        <biblStruct xml:id="incomplete1">
          <analytic>
            <title level="a" type="main">Missing Year And Author Paper</title>
          </analytic>
          <monogr>
            <imprint/>
          </monogr>
        </biblStruct>
      </listBibl></back></text>
    </TEI>
    """
    entries = parse_grobid_tei_xml(tei, source_file="phys.pdf")
    assert len(entries) == 2
    phys, incomplete = entries
    assert phys["title"] == ""
    assert phys["journal"] == "Phys. Rev."
    assert phys["ENTRYTYPE"] == "article"
    assert phys["author"] == "A. Einstein"
    assert phys["year"] == "1935"
    assert phys["doi"] == "10.1103/PhysRev.47.777"
    assert phys["eprint"] == "2401.12345"
    assert phys["_extraction_review"] is True
    assert incomplete["_extraction_review"] is True

    # Multipart POST includes teiCoordinates=biblStruct
    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return SAMPLE_TEI_XML.encode("utf-8")

    with patch("urllib.request.OpenerDirector.open", return_value=_FakeResp()) as opener:
        extract_references_grobid(b"%PDF-1.4", "http://127.0.0.1:8070")
    req_data = opener.call_args.args[0].data
    assert b'name="teiCoordinates"\r\n\r\nbiblStruct\r\n' in req_data

    # SSRF validation: link-local IPv4/IPv6, multicast, unspecified, metadata.google.internal ALWAYS blocked
    for bad_url in (
        "http://169.254.169.254:8070",
        "http://[fe80::1]:8070",
        "http://224.0.0.1:8070",
        "http://0.0.0.0:8070",
        "http://metadata.google.internal:8070",
    ):
        with pytest.raises(ValueError):
            validate_grobid_url(bad_url, allow_private_provider=True)

    # RFC1918 private IP allowed only when allow_private_provider=True
    assert validate_grobid_url("http://10.0.0.5:8070/", allow_private_provider=True) == "http://10.0.0.5:8070"
    with pytest.raises(ValueError, match="Blocked private network"):
        validate_grobid_url("http://10.0.0.5:8070/", allow_private_provider=False)
    # Loopback stays permitted even when allow_private_provider=False
    assert validate_grobid_url("http://127.0.0.1:8070/", allow_private_provider=False) == "http://127.0.0.1:8070"

    # Fail-closed on DNS resolution error
    with patch("socket.getaddrinfo", side_effect=OSError("DNS failure")):
        with pytest.raises(ValueError, match="Could not resolve GROBID host"):
            validate_grobid_url("http://nonexistent.invalid:8070")

    # preview_input enforces allow_private_provider=False for payload grobid_url while trusting CITESIEVE_GROBID_URL
    b64_pdf = base64.b64encode(b"%PDF-1.4 fake").decode("ascii")
    with patch("citesieve.project.intake._extract_pdf_references", return_value=("", [], [])):
        prev_blocked = preview_input(
            {
                "filename": "paper.pdf",
                "format": "pdf",
                "content_base64": b64_pdf,
                "grobid_url": "http://10.0.0.5:8070",
                "allow_private_provider": False,
            }
        )
    assert any(d["code"] == "GROBID_FALLBACK" and "Blocked private network" in d["message"] for d in prev_blocked["diagnostics"])

    monkeypatch.setenv("CITESIEVE_GROBID_URL", "http://10.0.0.5:8070")
    with patch("urllib.request.OpenerDirector.open", return_value=_FakeResp()):
        prev_env = preview_input(
            {
                "filename": "paper.pdf",
                "format": "pdf",
                "content_base64": b64_pdf,
                "allow_private_provider": False,
            }
        )
    assert prev_env["source_format"] == "grobid"


def test_remote_pdf_header_window_html_diagnostics_and_ssrf() -> None:
    fake_preview = {
        "filename": "paper.pdf",
        "format": "pdf",
        "entries": [{"ID": "ref-001", "title": "Paper"}],
        "diagnostics": [],
        "tex_files": [],
        "selected_main": "",
        "extraction_review_required": True,
        "raw_bib": None,
    }
    # ISO 32000 allows %PDF- anywhere within the first 1024 bytes
    padded_pdf = (b"\x00" * 64) + b"%PDF-1.7 body"
    with (
        patch.object(sources, "fetch_bytes", return_value=(padded_pdf, "application/pdf")),
        patch("citesieve.project.remote_sources.preview_input", return_value=dict(fake_preview)),
    ):
        res = fetch_pdf_url_paper("https://93.184.216.34/papers/padded.pdf")
    assert res["source_kind"] == "remote_pdf"

    # Paywall / anti-bot HTML raises clear diagnostic
    paywall_html = b"<!DOCTYPE html><html><body>Please sign in or complete CAPTCHA to access PDF</body></html>"
    with patch.object(sources, "fetch_bytes", return_value=(paywall_html, "text/html; charset=utf-8")):
        with pytest.raises(ValueError, match="paywall"):
            fetch_pdf_url_paper("https://93.184.216.34/papers/paywalled.pdf")

    # Generic HTML raises clear text/html diagnostic
    plain_html = b"<html><body><h1>Article Abstract</h1></body></html>"
    with patch.object(sources, "fetch_bytes", return_value=(plain_html, "text/html")):
        with pytest.raises(ValueError, match="text/html"):
            fetch_pdf_url_paper("https://93.184.216.34/papers/landing.pdf")

    # Delegates .internal/.localhost SSRF rules to sources.http.validate_http_url
    with pytest.raises(ValueError, match="Blocked non-public"):
        fetch_pdf_url_paper("http://service.internal/secret.pdf")


def test_claims_nested_inputs_abbreviations_target_vs_other_and_macro_stripping(tmp_path: Path) -> None:
    (tmp_path / "sections").mkdir()
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\input{sections/a}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    # Nested include using root-relative path inside sections/a.tex + brace-less \input
    (tmp_path / "sections" / "a.tex").write_text(
        "\\section{Analysis}\\label{sec:analysis}\n"
        "\\input sections/b\n",
        encoding="utf-8",
    )
    (tmp_path / "sections" / "b.tex").write_text(
        "As shown by Vaswani et al. \\cite{vaswani2017} in Fig. 2 and Eq. (4) (cf. Sec. 3, e.g. BERT, p. 4), "
        "attention outperforms RNNs \\cite{hochreiter1997} as seen in Fig. \\ref{fig:attn}\\includegraphics[width=1cm]{a.png}. "
        "Next sentence.\n",
        encoding="utf-8",
    )

    contexts = extract_citation_contexts(tmp_path)
    assert set(contexts) == {"vaswani2017", "hochreiter1997"}

    v_sent = contexts["vaswani2017"][0]["sentence"]
    assert "Vaswani et al." in v_sent
    assert "Fig. 2" in v_sent
    assert "Eq. (4)" in v_sent
    assert "[TARGET_CITATION]" in v_sent
    assert "[OTHER_CITATION]" in v_sent
    assert v_sent.index("[TARGET_CITATION]") < v_sent.index("[OTHER_CITATION]")
    assert "fig:attn" not in v_sent
    assert "a.png" not in v_sent
    assert "Next sentence" not in v_sent

    h_sent = contexts["hochreiter1997"][0]["sentence"]
    assert "[OTHER_CITATION]" in h_sent
    assert "[TARGET_CITATION]" in h_sent
    assert h_sent.index("[OTHER_CITATION]") < h_sent.index("[TARGET_CITATION]")
