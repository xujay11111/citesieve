"""Safe arXiv source (e-print tar.gz / single .tex / PDF fallback) fetcher."""

from __future__ import annotations

import base64
import bz2
import gzip
import io
import lzma
import re
import shutil
import tarfile
import tempfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from citesieve.project.bbl import inspect_bbl, omit_ambiguous_bbl_contexts
from citesieve.project.intake import (
    ALLOWED_PROJECT_EXTENSIONS,
    MAX_PROJECT_BYTES,
    preview_input,
)
from citesieve.project.latex import collect_latex_project, extract_cited_keys, list_tex_candidates

_CHUNK_SIZE: int = 64 * 1024
_TAR_PROBE_MAX_BYTES: int = 256 * 1024

_NEW_ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}(?:v\d+)?$")
_OLD_ARXIV_ID_RE = re.compile(
    r"^(?:astro-ph|cond-mat|cs|econ|eess|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|"
    r"math|math-ph|nlin|nucl-ex|nucl-th|physics|q-bio|q-fin|quant-ph|stat)"
    r"(?:\.[A-Za-z-]+)?/\d{7}(?:v\d+)?$"
)
_ARXIV_HOSTS: frozenset[str] = frozenset(
    {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}
)
_ARXIV_PATH_RE = re.compile(
    r"^/(?:abs|pdf|src|e-print|html)/(.+?)(?:\.pdf)?$",
    re.I,
)


class _DecompressedLimitError(ValueError):
    """Raised when a streaming compressed tar reader exceeds its decompressed byte cap."""


class _BoundedStream:
    """Wrap a binary stream and abort if cumulative bytes read exceed ``max_bytes``."""

    def __init__(self, stream: Any, max_bytes: int) -> None:
        self._stream = stream
        self._max_bytes = max_bytes
        self._total = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        if chunk:
            self._total += len(chunk)
            if self._total > self._max_bytes:
                raise _DecompressedLimitError(
                    f"Tar archive exceeds maximum decompressed size ({self._max_bytes} bytes)"
                )
        return chunk

    def close(self) -> None:
        self._stream.close()


def _open_bounded_tar_stream(data: bytes, max_stream_bytes: int) -> tuple[Any, _BoundedStream]:
    """Open a raw or compressed (gzip/bz2/xz) tar payload through a byte-capped reader."""
    raw_bio = io.BytesIO(data)
    if data.startswith(b"\x1f\x8b"):
        inner: Any = gzip.GzipFile(fileobj=raw_bio, mode="rb")
    elif data.startswith(b"BZh"):
        inner = bz2.BZ2File(raw_bio, mode="rb")
    elif data.startswith(b"\xfd7zXZ\x00"):
        inner = lzma.LZMAFile(raw_bio, mode="rb")
    else:
        inner = raw_bio
    bounded = _BoundedStream(inner, max_stream_bytes)
    return inner, bounded


def parse_arxiv_spec(value: str) -> str | None:
    """Parse an arXiv specifier (arxiv:<id>, bare <id>, or arxiv.org URL) into a canonical ID."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None

    # 1. Explicit arxiv: prefix
    if raw.lower().startswith("arxiv:"):
        candidate = raw.split(":", 1)[1].strip()
        if _NEW_ARXIV_ID_RE.fullmatch(candidate) or _OLD_ARXIV_ID_RE.fullmatch(candidate):
            return candidate
        return None

    # 2. arXiv URL (/abs/, /pdf/, /src/, /e-print/)
    if raw.lower().startswith(("http://", "https://")):
        try:
            parsed = urlsplit(raw)
        except ValueError:
            return None
        if (parsed.hostname or "").lower() not in _ARXIV_HOSTS:
            return None
        m = _ARXIV_PATH_RE.match((parsed.path or "").rstrip("/"))
        if not m:
            return None
        candidate = m.group(1).strip()
        if _NEW_ARXIV_ID_RE.fullmatch(candidate) or _OLD_ARXIV_ID_RE.fullmatch(candidate):
            return candidate
        return None

    # 3. Bare new-style or old-style arXiv ID
    if _NEW_ARXIV_ID_RE.fullmatch(raw) or _OLD_ARXIV_ID_RE.fullmatch(raw):
        return raw
    return None


def _extract_project_tar(
    data: bytes,
    target_dir: Path,
    *,
    max_bytes: int = MAX_PROJECT_BYTES,
    max_files: int = 500,
    max_members: int = 5000,
) -> Path:
    """Safely stream-extract a tar/tar.gz archive enforcing member/byte/file limits and rejecting unsafe entries."""
    root = Path(target_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    file_count = 0
    member_count = 0

    def _abort(msg: str) -> None:
        shutil.rmtree(root, ignore_errors=True)
        raise ValueError(msg)

    stream_limit = max(max_bytes * 4, max_bytes)
    inner_stream: Any = None
    try:
        inner_stream, bounded = _open_bounded_tar_stream(data, stream_limit)
        archive = tarfile.open(fileobj=bounded, mode="r|")
    except _DecompressedLimitError as exc:
        if inner_stream is not None:
            inner_stream.close()
        shutil.rmtree(root, ignore_errors=True)
        raise ValueError(str(exc)) from exc
    except (tarfile.TarError, OSError, zlib.error, lzma.LZMAError) as exc:
        if inner_stream is not None:
            inner_stream.close()
        shutil.rmtree(root, ignore_errors=True)
        raise ValueError(f"Not a valid tar archive: {exc}") from exc

    try:
        with archive:
            try:
                for member in archive:
                    member_count += 1
                    if member_count > max_members:
                        _abort(f"Tar archive exceeds maximum member limit ({max_members})")

                    raw_name = member.name.replace("\\", "/")
                    if not raw_name or raw_name in {".", "./"}:
                        continue
                    if raw_name.startswith("./"):
                        raw_name = raw_name[2:]
                    if not raw_name or raw_name.startswith("__MACOSX/") or "/__MACOSX/" in raw_name:
                        continue

                    # Reject symlinks, hardlinks, FIFOs, devices, or any special member
                    if (
                        member.issym()
                        or member.islnk()
                        or member.isfifo()
                        or member.ischr()
                        or member.isblk()
                        or member.isdev()
                        or not (member.isfile() or member.isdir())
                    ):
                        _abort(f"Tar archive contains unsafe non-regular entry: {raw_name[:120]}")

                    pure_parts = Path(raw_name).parts
                    if (
                        raw_name.startswith("/")
                        or (pure_parts and ":" in pure_parts[0])
                        or any(part == ".." for part in pure_parts)
                    ):
                        _abort(f"Tar archive contains unsafe path traversal: {raw_name[:120]}")

                    dest = (root / raw_name).resolve()
                    if dest != root and not dest.is_relative_to(root):
                        _abort(f"Tar archive entry escapes target directory: {raw_name[:120]}")

                    if member.isdir():
                        continue

                    # Skip non-LaTeX/bib binary assets (figures, PDFs, etc.) so figure-heavy
                    # papers do not trip max_files or decompressed size budgets.
                    if Path(raw_name).suffix.lower() not in ALLOWED_PROJECT_EXTENSIONS:
                        continue

                    file_count += 1
                    if file_count > max_files:
                        _abort(f"Tar archive exceeds maximum file limit ({max_files})")

                    src = archive.extractfile(member)
                    if src is None:
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with src, open(dest, "wb") as dst:
                        while True:
                            chunk = src.read(_CHUNK_SIZE)
                            if not chunk:
                                break
                            total_bytes += len(chunk)
                            if total_bytes > max_bytes:
                                dst.close()
                                src.close()
                                _abort(
                                    f"Tar archive exceeds maximum decompressed size ({max_bytes} bytes)"
                                )
                            dst.write(chunk)
            except _DecompressedLimitError as exc:
                _abort(str(exc))
            except ValueError:
                raise
            except (tarfile.TarError, OSError, zlib.error, lzma.LZMAError, EOFError) as exc:
                _abort(f"Corrupted or truncated tar stream: {exc}")
    finally:
        if inner_stream is not None:
            inner_stream.close()

    return root


def _bounded_gunzip(data: bytes, max_bytes: int) -> bytes:
    """Decompress a single gzip stream enforcing a strict cumulative max_bytes ceiling."""
    chunks: list[bytes] = []
    total = 0
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as gz:
            while True:
                chunk = gz.read(_CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"Gzip stream exceeds maximum decompressed size ({max_bytes} bytes)"
                    )
                chunks.append(chunk)
    except ValueError:
        raise
    except (OSError, zlib.error, EOFError) as exc:
        raise ValueError(f"Corrupted gzip payload: {exc}") from exc
    return b"".join(chunks)


def _is_tar_payload(data: bytes) -> bool:
    """Probe whether bytes represent a tar or compressed tar archive using a byte-capped reader."""
    if not data or b"%PDF-" in data[:1024]:
        return False
    inner_stream: Any = None
    try:
        inner_stream, bounded = _open_bounded_tar_stream(data, _TAR_PROBE_MAX_BYTES)
        with tarfile.open(fileobj=bounded, mode="r|") as tf:
            # Accessing first member confirms valid tar headers
            tf.next()
        return True
    except _DecompressedLimitError as exc:
        raise ValueError(str(exc)) from exc
    except (tarfile.TarError, OSError, zlib.error, lzma.LZMAError, EOFError):
        return False
    finally:
        if inner_stream is not None:
            inner_stream.close()


def _pick_arxiv_main_tex(root: Path) -> str:
    """Select the most likely main .tex file inside an arXiv e-print source tree."""
    candidates = list_tex_candidates(root)
    if not candidates:
        return ""
    if len(candidates) == 1:
        return str(candidates[0].relative_to(root))
    named_main = [p for p in candidates if p.name.lower() in {"main.tex", "ms.tex", "paper.tex"}]
    if len(named_main) == 1:
        return str(named_main[0].relative_to(root))
    # Prefer candidate with matching .bbl or \bibliography / \begin{thebibliography}
    for cand in candidates:
        if cand.with_suffix(".bbl").is_file():
            return str(cand.relative_to(root))
    for cand in candidates:
        try:
            txt = cand.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "\\bibliography{" in txt or "\\addbibresource" in txt or "\\begin{thebibliography}" in txt:
            return str(cand.relative_to(root))
    return str(candidates[0].relative_to(root))


def _preview_pdf_bytes(
    data: bytes,
    arxiv_id: str,
    *,
    grobid_url: str = "",
    allow_private_provider: bool | None = None,
) -> dict[str, Any]:
    b64 = base64.b64encode(data).decode("ascii")
    payload: dict[str, Any] = {
        "filename": f"arxiv-{arxiv_id}.pdf",
        "content_base64": b64,
        "format": "pdf",
    }
    if grobid_url:
        payload["grobid_url"] = grobid_url
    if allow_private_provider is not None:
        payload["allow_private_provider"] = allow_private_provider
    prev = preview_input(payload)
    prev["filename"] = f"arxiv:{arxiv_id}"
    prev["source_kind"] = "arxiv_pdf"
    prev["arxiv_id"] = arxiv_id
    if prev.get("source_format") != "grobid":
        prev["extraction_review_required"] = True
    return prev


def _extract_from_eprint_bytes(
    data: bytes,
    arxiv_id: str,
    *,
    max_bytes: int,
    max_files: int,
    grobid_url: str = "",
    allow_private_provider: bool | None = None,
) -> dict[str, Any] | None:
    """Parse an arXiv e-print payload (PDF, tar/tar.gz, or single gzipped/plain .tex)."""
    if data.startswith(b"%PDF-"):
        return _preview_pdf_bytes(
            data,
            arxiv_id,
            grobid_url=grobid_url,
            allow_private_provider=allow_private_provider,
        )

    if _is_tar_payload(data):
        with tempfile.TemporaryDirectory(prefix="citesieve-arxiv-") as tmp:
            root = _extract_project_tar(
                data, Path(tmp), max_bytes=max_bytes, max_files=max_files
            )
            chosen_main = _pick_arxiv_main_tex(root)
            candidates = list_tex_candidates(root)
            rel_tex = [str(p.relative_to(root)) for p in candidates]

            try:
                project = collect_latex_project(root, main=chosen_main, upload_root=root)
            except ValueError:
                # Fallback: directly look for standalone .bib or .bbl files if no valid main .tex
                bibs = sorted(root.rglob("*.bib"))
                bbls = sorted(root.rglob("*.bbl"))
                if bibs:
                    project = collect_latex_project(bibs[0], upload_root=root)
                elif bbls:
                    project = collect_latex_project(bbls[0], upload_root=root)
                else:
                    return None

            if not project.get("entries"):
                return None

            def _rel(val: str) -> str:
                try:
                    return str(Path(val).resolve().relative_to(root.resolve()))
                except (ValueError, OSError):
                    return val

            diagnostics = []
            for note in project["diagnostics"]:
                item = dict(note)
                if isinstance(item.get("file"), str):
                    item["file"] = _rel(item["file"])
                diagnostics.append(item)

            entries = []
            for entry in project["entries"]:
                e = dict(entry)
                if e.get("_source_file"):
                    e["_source_file"] = _rel(str(e["_source_file"]))
                if e.get("_citation_locations"):
                    e["_citation_locations"] = [
                        {"file": _rel(str(loc["file"])), "line": loc["line"]}
                        for loc in e["_citation_locations"]
                    ][:20]
                entries.append(e)

            src_fmt = str(project.get("source_format") or "bib")
            source_kind = "arxiv_bib" if src_fmt == "bib" else "arxiv_bbl"
            selected_rel = _rel(project["main_tex"]) if project.get("main_tex") else chosen_main
            from citesieve.project.claims import extract_citation_contexts

            try:
                citation_contexts = omit_ambiguous_bbl_contexts(
                    entries, extract_citation_contexts(root, main=selected_rel) if selected_rel else {}
                )
            except Exception:
                citation_contexts = {}
            return {
                "filename": f"arxiv:{arxiv_id}",
                "format": src_fmt,
                "source_kind": source_kind,
                "arxiv_id": arxiv_id,
                "entries": entries,
                "diagnostics": diagnostics,
                "tex_files": rel_tex or [_rel(p) for p in project.get("tex_files", [])],
                "selected_main": selected_rel,
                "extraction_review_required": any(entry.get("_extraction_review") for entry in entries),
                "raw_bib": project.get("raw_bib") or None,
                "citation_contexts": citation_contexts,
            }

    # Single gzipped .tex (arXiv serves single-file submissions as gzip-compressed .tex)
    raw_tex_bytes = _bounded_gunzip(data, max_bytes) if data.startswith(b"\x1f\x8b") else data
    tex_text = raw_tex_bytes.decode("utf-8", errors="replace").lstrip("\ufeff")
    if "\\begin{thebibliography}" in tex_text or "\\bibitem" in tex_text or "\\entry{" in tex_text:
        parsed_bbl = inspect_bbl(tex_text, is_text=True, source_file=f"arxiv:{arxiv_id}.tex")
        entries = list(parsed_bbl.entries)
        if not entries:
            return None
        cited = extract_cited_keys(tex_text, file=f"arxiv:{arxiv_id}.tex")
        if cited and "*" not in cited:
            cited_set = set(cited)
            filtered = [e for e in entries if e.get("_original_key", e["ID"]) in cited_set]
            if filtered:
                for e in filtered:
                    e["_citation_locations"] = [] if "_original_key" in e else list(cited.get(e["ID"], []))[:20]
                entries = filtered
        from citesieve.project.claims import extract_citation_contexts_from_tex

        return {
            "filename": f"arxiv:{arxiv_id}",
            "format": "bbl",
            "source_kind": "arxiv_bbl",
            "arxiv_id": arxiv_id,
            "entries": entries,
            "diagnostics": list(parsed_bbl.diagnostics),
            "tex_files": [f"arxiv:{arxiv_id}.tex"],
            "selected_main": f"arxiv:{arxiv_id}.tex",
            "extraction_review_required": any(entry.get("_extraction_review") for entry in entries),
            "raw_bib": None,
            "citation_contexts": omit_ambiguous_bbl_contexts(
                entries, extract_citation_contexts_from_tex(tex_text, file=f"arxiv:{arxiv_id}.tex")
            ),
        }
    return None


def fetch_arxiv_paper(
    spec: str,
    *,
    timeout: float = 45.0,
    max_bytes: int = MAX_PROJECT_BYTES,
    max_files: int = 500,
    grobid_url: str = "",
    allow_private_provider: bool | None = None,
) -> dict[str, Any]:
    """Fetch an arXiv submission's bibliography via e-print source (.bib -> .bbl) or PDF fallback."""
    arxiv_id = parse_arxiv_spec(spec)
    if not arxiv_id:
        raise ValueError(f"Invalid arXiv identifier or URL: {spec!r}")

    from citesieve import sources

    eprint_url = f"https://arxiv.org/e-print/{arxiv_id}"
    eprint_result: dict[str, Any] | None = None
    eprint_error: Exception | None = None

    try:
        raw_bytes, _ctype = sources.fetch_bytes(
            eprint_url, timeout=timeout, max_bytes=max_bytes
        )
    except (sources.ApiRequestError, sources.SourceNotFound, OSError) as exc:
        eprint_error = exc
        raw_bytes = b""

    if raw_bytes:
        # Security / archive-bomb ValueErrors from _extract_project_tar / _bounded_gunzip
        # MUST propagate immediately instead of silently falling back to PDF!
        eprint_result = _extract_from_eprint_bytes(
            raw_bytes,
            arxiv_id,
            max_bytes=max_bytes,
            max_files=max_files,
            grobid_url=grobid_url,
            allow_private_provider=allow_private_provider,
        )
        if eprint_result is not None:
            return eprint_result

    # Fallback to arXiv PDF when e-print failed or contained 0 extractable bibliography entries
    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}"
    try:
        pdf_bytes, _pdf_ctype = sources.fetch_bytes(
            pdf_url, timeout=timeout, max_bytes=max_bytes
        )
    except (sources.ApiRequestError, sources.SourceNotFound, OSError) as exc:
        if eprint_error is not None:
            raise sources.ApiRequestError(
                f"Failed to fetch arXiv e-print ({eprint_error}) and PDF ({exc})"
            ) from exc
        raise

    return _preview_pdf_bytes(
        pdf_bytes,
        arxiv_id,
        grobid_url=grobid_url,
        allow_private_provider=allow_private_provider,
    )


__all__ = ["fetch_arxiv_paper", "parse_arxiv_spec"]
