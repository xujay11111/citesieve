"""Multi-format citation intake: streaming ZIP extraction, PDF/text parsing, and grounded LLM extraction."""

from __future__ import annotations

import base64
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import stat
import statistics
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from bisect import bisect_right
from collections import Counter
from pathlib import Path
from typing import Any

from citesieve.core.compare.identifiers import normalize_doi
from citesieve.core.compare.title import normalize_title
from citesieve.core.loader import inspect_bib
from citesieve.core.names import same_person, split_authors
from citesieve.project.latex import (
    collect_latex_project,
    extract_cited_keys,
    list_tex_candidates,
)

MAX_PROJECT_BYTES: int = 50 * 1024 * 1024
MAX_REQUEST_BYTES: int = 50 * 1024 * 1024
MAX_TEXT_CHARS: int = 80_000
_ZIP_CHUNK_SIZE: int = 64 * 1024
ALLOWED_PROJECT_EXTENSIONS: frozenset[str] = frozenset(
    {".tex", ".bib", ".bbl", ".sty", ".cls", ".bst", ".ltx", ".inc", ".txt"}
)

_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s<>\"{}]+", re.I)
_ARXIV_RE = re.compile(
    r"(?:arxiv\s*:\s*|arxiv\s*,\s*abs/\s*|(?<![\w.-])(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/\s*)"
    r"(\d{4}\.\s*\d{4,5}(?:v\d+)?)(?!\d)",
    re.I,
)
_URL_RE = re.compile(r'https?://[^\s<>"{}]+', re.I)
_HEADING_RE = re.compile(
    r"(?im)^\s*(?:\d+[.\s]+)?(?:"
    r"references(?:[ \t]+and[ \t]+notes)?"
    r"|reference[ \t]+list"
    r"|bibliography"
    r"|works[ \t]+cited"
    r"|literature[ \t]+cited"
    r"|参考文献"
    r")[ \t]*:?[ \t]*$"
)
_FLATTENED_APA_HEADING_RE = re.compile(
    r"(?m)^[ \t]*(?i:references|bibliography)[ \t]+"
    r"[A-ZÀ-ÖØ-Þ][\w’' -]+,[ \t]+[A-Z]\.[^\n]+"
    r"\((?:19|20)\d{2}[a-z]?\)\.[^\n]+"
    r"\((?:19|20)\d{2}[a-z]?\)\."
)
_POST_REF_HEADING_WORDS = (
    r"appendix|appendices|"
    r"supplementary[ \t]+(?:materials?|information|tables?|figures?|fig\.?|methods?|notes?|text|data)|"
    r"supporting[ \t]+(?:information|materials?|tables?|figures?)|"
    r"extended[ \t]+data(?:[ \t]+(?:tables?|figures?|fig\.?))?|"
    r"附录"
)
_SECTION_END_RE = re.compile(
    r"(?m)^[ \t]*(?:"
    r"(?:(?:[A-Z]\d*|\d+)(?:\.\d+)*\.?[ \t]+)?"
    r"(?i:" + _POST_REF_HEADING_WORDS + r")"
    r"(?:[ \t:.—–-][^\n]*)?"
    r"|[A-Z][.]?[ \t]+[A-Z][^,\n]{2,}"
    r"|In this supplementary[^\n]*"
    r")[ \t]*$"
)
_ALPHA_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,}|[\u4e00-\u9fff]{2,}")
_PDF_REFERENCE_SPACING_RE = re.compile(r"(?<=\w)-\s+(?=[a-z])|\s+")
_APA_PERSON_RE = re.compile(
    r"(?:^|[,;&]\s*|\band\s+)([\w’\' ¸´-]+),\s*((?:[A-Z]\.(?:[A-Za-z]\.)*(?:-[A-Za-z]\.)?\s*)+)"
)
_BIBTEX_SNIPPET_RE = re.compile(r"@[a-z][a-z0-9_-]*\s*[{(]", re.I)
_BIBITEM_RE = re.compile(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}")


def _diag(code: str, message: str, severity: str = "error") -> dict[str, Any]:
    return {"code": code, "message": message, "severity": severity}


def _check_provider_url(base_url: str, *, allow_private_provider: bool = False) -> urllib.parse.SplitResult:
    """Validate an HTTP(S) LLM provider URL against SSRF/link-local policies.

    Always blocks 169.254.0.0/16 (cloud metadata/link-local) and unspecified/multicast
    addresses. Blocks non-loopback private IPs unless allow_private_provider=True.
    Loopback (127.0.0.1, localhost, ::1) is permitted for local LLM servers.
    """
    parsed = urllib.parse.urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid provider base_url: must be a plain http:// or https:// URL")

    host = parsed.hostname.strip("[]")
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        addresses.append(ipaddress.ip_address(host))
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
            for info in infos:
                addr_str = info[4][0].split("%")[0]
                addresses.append(ipaddress.ip_address(addr_str))
        except OSError:
            # Let downstream HTTP call fail naturally if DNS is offline/unresolvable
            if host.lower() in {"metadata.google.internal", "metadata"}:
                raise ValueError("Blocked cloud metadata host") from None
            return parsed

    for addr in addresses:
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        if addr.is_link_local or addr.is_unspecified or addr.is_multicast:
            raise ValueError(f"Blocked link-local or reserved provider address: {addr}")
        if addr.is_loopback:
            continue
        if (addr.is_private or addr.is_reserved) and not allow_private_provider:
            raise ValueError(
                f"Blocked private network provider address ({addr}); pass allow_private_provider=True to permit"
            )
    return parsed


def extract_project_zip(
    data: bytes,
    target_dir: Path,
    *,
    max_bytes: int = MAX_PROJECT_BYTES,
    max_files: int = 500,
    max_members: int = 5000,
) -> Path:
    """Safely extract a ZIP archive by streaming decompressed bytes in 64KB chunks.

    Tracks actual decompressed bytes across all entries (immune to spoofed ZipInfo.file_size),
    enforces a total member cap including directories, extracts only LaTeX/bib-relevant files,
    rejects symlinks and path traversal, and immediately aborts & deletes target_dir on violation.
    """
    root = Path(target_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    file_count = 0
    member_count = 0

    def _abort(msg: str) -> None:
        shutil.rmtree(root, ignore_errors=True)
        raise ValueError(msg)

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        shutil.rmtree(root, ignore_errors=True)
        raise ValueError("Invalid or corrupted ZIP archive") from exc

    with archive:
        for info in archive.infolist():
            member_count += 1
            if member_count > max_members:
                _abort(f"ZIP archive exceeds maximum member limit ({max_members})")

            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.startswith("__MACOSX/") or "/__MACOSX/" in raw_name:
                continue

            # Reject Unix symlinks regardless of extension
            unix_mode = info.external_attr >> 16
            if stat.S_ISLNK(unix_mode):
                _abort(f"ZIP archive contains a symbolic link: {raw_name[:120]}")

            # Reject absolute paths, drive letters, and '..' traversal segments
            pure_parts = Path(raw_name).parts
            if (
                raw_name.startswith("/")
                or (pure_parts and ":" in pure_parts[0])
                or any(part == ".." for part in pure_parts)
            ):
                _abort(f"ZIP archive contains unsafe path traversal: {raw_name[:120]}")

            dest = (root / raw_name).resolve()
            if dest != root and not dest.is_relative_to(root):
                _abort(f"ZIP archive entry escapes target directory: {raw_name[:120]}")

            if info.is_dir():
                continue

            # Skip binary figure assets (PNG/PDF/EPS/etc.) so figure-heavy papers
            # do not hit max_files or decompressed size budgets.
            if Path(raw_name).suffix.lower() not in ALLOWED_PROJECT_EXTENSIONS:
                continue

            file_count += 1
            if file_count > max_files:
                _abort(f"ZIP archive exceeds maximum file limit ({max_files})")

            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                with archive.open(info, "r") as src, open(dest, "wb") as dst:
                    while True:
                        chunk = src.read(_ZIP_CHUNK_SIZE)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > max_bytes:
                            dst.close()
                            src.close()
                            _abort(
                                f"ZIP archive exceeds maximum decompressed size ({max_bytes} bytes)"
                            )
                        dst.write(chunk)
            except (zipfile.BadZipFile, zlib.error, RuntimeError) as exc:
                _abort(f"Corrupted or invalid ZIP member '{raw_name[:120]}': {exc}")

    return root


# ── PDF and unstructured reference text parsing ──────────────────────────────


def _page_edge(line: str, number: int) -> str:
    return re.sub(rf"^(?:{number})\s+|\s+(?:{number})$", "", line.strip())


def _clean_pdf_page(text: str, number: int, repeated_edges: set[str]) -> str:
    text = re.sub(r"(?m)(?:^[ \t]*\d+[ \t]*\n){5,}", "", text)
    lines = text.splitlines()
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and lines[first].strip() == str(number) and lines[first].startswith(" "):
        lines.pop(first)
        first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and _page_edge(lines[first], number) in repeated_edges:
        lines.pop(first)
    while lines and not lines[-1].strip():
        lines.pop()
    if lines and lines[-1].strip() == str(number):
        lines.pop()
    if lines and _page_edge(lines[-1], number) in repeated_edges:
        lines.pop()
        while lines and not lines[-1].strip():
            lines.pop()
        if lines and lines[-1].strip() == str(number):
            lines.pop()
    if len(lines) >= 2 and lines[-1].strip().isdigit() and re.fullmatch(r"_{10,}", lines[-2].strip()):
        # Some documents print their own folio below a horizontal divider.
        # The folio may differ from the physical PDF page index.
        del lines[-2:]
    return "\n".join(lines)


def _hanging_reference_breaks(section: str, anchors: list[tuple[int, float]]) -> str:
    counts = Counter(round(x) for _, x in anchors)
    margins = [x for x, count in counts.items() if count >= 2]
    if not margins:
        return section
    clusters: list[list[int]] = []
    for margin in sorted(margins):
        if not clusters or margin - clusters[-1][0] > 60:
            clusters.append([margin])
        else:
            clusters[-1].append(margin)
    lefts = [
        cluster[0]
        for cluster in clusters
        if any(4 <= x - cluster[0] <= 30 for x in cluster)
    ]
    if not lefts:
        return section
    starts = {
        position
        for position, x in anchors
        if any(abs(x - left) < 1.5 for left in lefts)
    }
    starts = {
        position
        for position in starts
        if not re.match(r"https?://", section[position:], re.I)
    }
    for position in sorted(starts, reverse=True):
        section = section[:position] + "\n" + section[position:]
    return section


def _apa_author_prefix(text: str) -> str:
    cursor = 0
    for match in _APA_PERSON_RE.finditer(text):
        if re.sub(r"[,;&\s]|\band\b", "", text[cursor : match.start()]):
            break
        cursor = match.end()
        tail = re.match(r"[,;\s]*(?:and\s+)?(?:et\s+al|others)\.?", text[cursor:], re.I)
        if tail:
            cursor += tail.end()
            break
    return text[:cursor].rstrip() if cursor else ""


_CHICAGO_AUTHOR_DATE_RE = re.compile(
    r'(?m)^[ \t]*(?P<authors>[A-ZÀ-ÖØ-Þ][^\d“”"/:\n]{1,240}'
    r'(?:\n[A-ZÀ-ÖØ-Þ][^\d“”"/:\n]{1,160}){0,2}?)'
    r'\.\s+(?P<date>(?:19|20)\d{2}[a-z]?\.|n\.d\.)\s+(?=[“"])'
)
_CHICAGO_TITLE_DATE_RE = re.compile(
    r'(?m)^[ \t]*[“"][^“”"\n]{4,250}[”"]\s+(?:n\.d\.|(?:19|20)\d{2}[a-z]?\.)'
)


def _reference_parts(raw: str) -> tuple[str, str, str, str]:
    text = " ".join(raw.split())
    text = re.sub(r"\b([A-Z])[ \t]+\.", r"\1.", text)
    text = re.sub(r"^(?:\[\d+\]|\d+[.)])\s+", "", text)
    # Author–date bibliographies also use '(year):' with full given names
    # and a first surname before a comma.
    colon_date = re.match(r"^(.{2,400}?)\s+(\((?:19|20)\d{2}[a-z]?\):)\s+", text)
    if colon_date and not re.search(r"[:/]", colon_date[1]):
        return text, colon_date[1], text[colon_date.end():], colon_date[2]
    chicago_date = _CHICAGO_AUTHOR_DATE_RE.match(text)
    if chicago_date:
        return text, chicago_date["authors"], text[chicago_date.end():], chicago_date["date"]
    chicago_title = _CHICAGO_TITLE_DATE_RE.match(text)
    if chicago_title:
        date = re.search(r"(?:n\.d\.|(?:19|20)\d{2}[a-z]?\.)$", chicago_title[0])
        return text, "", text, date[0] if date else ""
    dated = re.search(r"\((?:19|20)\d{2}[a-z]?\)\.\s+", text)
    apa_prefix = _apa_author_prefix(text)
    if (
        apa_prefix
        and not dated
        and not re.match(
            r"[A-Z][^.:]{0,50},\s*(?:and\s+)?[A-Z]", text[len(apa_prefix) :].lstrip()
        )
    ):
        rest = text[len(apa_prefix) :].lstrip(" :")
        return text, apa_prefix.rstrip(":"), rest, ""
    author_end = re.search(r"(?<!\b[A-Za-z])\.\s+(?!https?://)", text)
    if not author_end and "。" in text:
        author_end = re.search(r"。\s*(?!https?://)", text)
    if (
        dated
        and author_end
        and dated.start() > author_end.start()
        and text[author_end.end() : dated.start()].strip()
    ):
        dated = None
    colon = re.search(r"(?<!https)(?<!http):\s*", text)
    colon_prefix = text[: colon.start()] if colon else ""
    if (
        not dated
        and not author_end
        and colon
        and (_literal_authors(colon_prefix) or re.fullmatch(r"[A-Z][\w-]+", colon_prefix))
    ):
        return text, colon_prefix, text[colon.end() :], ""
    rest = (
        text[dated.end() :]
        if dated
        else text[author_end.end() :]
        if author_end
        else ""
    )
    prefix = (
        text[: dated.start()]
        if dated
        else text[: author_end.start()]
        if author_end
        else ""
    )
    return text, prefix, rest, dated.group() if dated else ""


def _looks_like_reference_line(line: str) -> bool:
    if re.match(
        r"(?:(?:[A-Z]\d*|\d+)(?:\.\d+)*\.?\s+)?(?:" + _POST_REF_HEADING_WORDS + r"|supplementary)\b",
        line,
        re.I,
    ):
        return False
    _, prefix, rest, _ = _reference_parts(line)
    return bool(prefix and rest and _literal_authors(prefix))


def _trim_token(value: str) -> str:
    value = value.rstrip(".,;")
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1]
    return value


def _literal_dois(raw: str) -> set[str]:
    resolver_urls = []
    for match in _URL_RE.finditer(raw):
        try:
            host = urllib.parse.urlsplit(match.group()).hostname
        except ValueError:
            continue
        if host in {"doi.org", "dx.doi.org"}:
            resolver_urls.append(match)
    values: set[str] = set()
    for match in _DOI_RE.finditer(raw):
        resolver = next(
            (url for url in resolver_urls if url.start() <= match.start() < url.end()),
            None,
        )
        token = resolver.group() if resolver else match.group()
        values.add(normalize_doi(_trim_token(token)).casefold())
    return values


def _literal_arxiv_ids(raw: str) -> set[str]:
    urls = list(_URL_RE.finditer(raw))
    values: set[str] = set()
    for match in _ARXIV_RE.finditer(raw):
        container = next(
            (url for url in urls if url.start() <= match.start() < url.end()), None
        )
        if container:
            try:
                parsed = urllib.parse.urlsplit(container.group())
            except ValueError:
                continue
            path_end = container.start() + len(
                re.split(r"[?#]", container.group(), maxsplit=1)[0]
            )
            if (
                parsed.hostname not in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}
                or match.start() >= path_end
            ):
                continue
        values.add(re.sub(r"\s+", "", match.group(1)))
    return values


_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_CJK_SINGLE_NAME_RE = re.compile(r"^[\u4e00-\u9fff]{2,6}(?:[·•][\u4e00-\u9fff]{1,6})*$")
_GBT7714_TYPE_RE = re.compile(r"\[(?P<doc_type>J|C|M|D|R|N|S|P|G|A|Z|EB)(?:/OL)?\]")
_FULL_AUTHOR_DATE_LINE_RE = re.compile(
    r"^[ \t]*[A-ZÀ-ÖØ-Þ][^\d\n:;/]{2,180}(?:\.[ \t]+(?:19|20)\d{2}[a-z]?\.[ \t]+|[ \t]+\((?:19|20)\d{2}[a-z]?\)\.[ \t]+)"
)
_CJK_REF_START_RE = re.compile(r"^[ \t]*[\u4e00-\u9fff]{2,6}(?:[，,、]\s*[\u4e00-\u9fff]{2,6}|[，,、\s]*等)*[。.]")


def _literal_authors(prefix: str) -> str:
    prefix = prefix.strip()
    prefix = re.sub(r"(?<=[a-z])\.$", "", prefix)
    prefix = re.sub(
        r"\s*´\s*([aeiouyıAEIOUY])",
        lambda m: m[1].replace("ı", "i") + "\u0301",
        prefix,
    )
    prefix = re.sub(r"([cCsS])\s*¸\s*", lambda m: m[1] + "\u0327", prefix)
    prefix = unicodedata.normalize("NFC", prefix)
    prefix = re.sub(r"\band(?=[A-Z])", "and ", prefix)
    prefix = re.sub(r"([A-Z]\.(?:-[A-Za-z]\.)?)(?=[A-ZÀ-ÖØ-Þ])", r"\1 ", prefix)
    prefix = re.sub(r"(?<=\w)-\s+(?=[a-z])", "", prefix)
    prefix = re.sub(r"(?<=\w)-\s+(?=[A-Z])", "-", prefix)
    truncated = bool(
        re.search(r"(?:\bet\s+al|\bothers)\.?$", prefix, re.I)
        or re.search(r"[,，、\s]*等\.?$", prefix)
    )
    if truncated:
        prefix = re.sub(
            r"[,;\s]*(?:and\s+)?(?:et\s+al|others)\.?$", "", prefix, flags=re.I
        ).strip()
        prefix = re.sub(r"[,，、\s]*等\.?$", "", prefix).strip()
    if _CJK_CHAR_RE.search(prefix) and not re.search(r"[:：/]", prefix):
        cjk_parts = [
            p.strip()
            for p in re.split(r"[,，、;；]\s*(?:和\s*|与\s*)?|\s+(?:and|和|与)\s+", prefix)
            if p.strip()
        ]
        if cjk_parts and all(_CJK_SINGLE_NAME_RE.fullmatch(p) for p in cjk_parts):
            if truncated:
                cjk_parts.append("others")
            return " and ".join(cjk_parts)
    if re.fullmatch(r"[A-Z][\w -]*Team,\s*[A-Z][\w -]+", prefix):
        return "{" + prefix + "}"
    apa = list(_APA_PERSON_RE.finditer(prefix))
    cursor = 0
    for match in apa:
        if re.sub(r"[,;&\s]|\band\b", "", prefix[cursor : match.start()]):
            apa = []
            break
        cursor = match.end()
    if apa and re.sub(r"[,;&\s]|\band\b", "", prefix[cursor:]):
        apa = []
    authors: list[str] = []
    if apa:
        cursor = 0
        for match in apa:
            if re.sub(r"[,;&\s]|\band\b", "", prefix[cursor : match.start()]):
                return ""
            authors.append(re.sub(r"^and\s+", "", match[1].strip()) + ", " + match[2].strip())
            cursor = match.end()
        if re.sub(r"[,;&\s]|\band\b", "", prefix[cursor:]):
            return ""
    else:
        parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s*&\s*", prefix)
        particles = {
            "de", "van", "von", "da", "di", "del", "den", "du", "la", "le",
            "bin", "al", "dos", "das", "do", "los", "el", "ibn", "ben",
        }
        for part in parts:
            part = part.strip()
            organization = bool(
                re.search(
                    r"\b(?:Team|Consortium|Institute|Organization|Protocol)(?:\s+\([A-Z]+\))?$",
                    part,
                )
            )
            if (
                not part
                or re.search(r"[:/]", part)
                or (re.search(r"\d", part) and not organization)
                or not part[0].isupper()
            ):
                return ""
            if len(part.split()) < 2 and not part.isupper():
                return ""
            part = re.sub(
                r"\b([A-Z])\s+(?!(?:de|van|von|da|di|del|den|du|la|le|bin|al)\b)(?=[a-z])",
                r"\1",
                part,
            )
            if len(part.split()) < 2 and not part.isupper():
                return ""
            if (
                not organization
                and not (len(part.split()) >= 3 and part.split()[-1][0].isupper())
                and any(
                    not word[0].isupper()
                    and word.lower() not in particles
                    and not re.match(r"^[dl]['’][A-Z]", word)
                    for word in part.split()
                )
            ):
                return ""
            authors.append("{" + part + "}" if organization else part)
    if not authors:
        return ""
    if truncated:
        authors.append("others")
    return " and ".join(authors)


def split_references(text: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    bracket_starts = list(re.finditer(r"(?m)^[ \t]*\[\d+\][ \t]+(?=\S)", text))
    if re.match(r"\[\d+\]", text) or len(bracket_starts) >= 2:
        starts = bracket_starts
    else:
        # A wrapped page range can end with a line such as "148. ".
        # Accept decimal labels at index 0, or after a short non-reference intro line
        # when the numbering clearly starts at 1, 2, ...
        starts = list(re.finditer(r"(?m)^[ \t]*(\d{1,3})[.)][ \t]+(?=\S)", text))
        if starts and starts[0].start() != 0:
            preamble = text[: starts[0].start()].strip()
            has_seq_one_two = (
                len(starts) >= 2
                and starts[0].group(1) == "1"
                and starts[1].group(1) == "2"
            )
            preamble_is_short_intro = (
                len(preamble) <= 200
                and not re.search(r"\((?:19|20)\d{2}[a-z]?\)", preamble)
            )
            if not (has_seq_one_two and preamble_is_short_intro):
                starts = []
    if starts:
        return [
            text[m.start() : starts[i + 1].start() if i + 1 < len(starts) else len(text)].strip()
            for i, m in enumerate(starts)
        ]
    chicago_starts = sorted(
        match.start() for pattern in (_CHICAGO_AUTHOR_DATE_RE, _CHICAGO_TITLE_DATE_RE)
        for match in pattern.finditer(text)
    )
    if len(chicago_starts) >= 2 and chicago_starts[0] == 0:
        return [
            text[start:end].strip()
            for start, end in zip(chicago_starts, chicago_starts[1:] + [len(text)], strict=True)
        ]
    author_start = re.compile(r"^[ \t]*[A-ZÀ-ÖØ-Þ][\w’' -]+,[ \t]+[A-Z]\.")
    blocks: list[str] = []
    for paragraph in re.split(r"\n[ \t]*\n", text):
        lines = paragraph.splitlines()
        current: list[str] = []
        for line_idx, line in enumerate(lines):
            if current:
                joined_cur = "\n".join(current)
                prev_trimmed = current[-1].rstrip()
                cur_has_apa_year = bool(re.search(r"\((?:19|20)\d{2}[a-z]?\)\.", joined_cur))
                cur_has_any_year = bool(re.search(r"(?:19|20)\d{2}[a-z]?\b", joined_cur))
                next_window = line if line_idx + 1 >= len(lines) else f"{line} {lines[line_idx + 1].strip()}"
                if author_start.match(line) and cur_has_apa_year:
                    blocks.append(joined_cur.strip())
                    current = []
                elif (
                    cur_has_any_year
                    and prev_trimmed.endswith((".", "。", ")"))
                    and not prev_trimmed.endswith(("et al.", "e.g.", "i.e."))
                    and (
                        _FULL_AUTHOR_DATE_LINE_RE.match(line)
                        or (
                            _FULL_AUTHOR_DATE_LINE_RE.match(next_window)
                            and re.match(r"^[ \t]*[A-ZÀ-ÖØ-Þ][\w’'-]+(?:\s+[A-ZÀ-ÖØ-Þ][\w’'.-]+|,)", line)
                        )
                    )
                ):
                    blocks.append(joined_cur.strip())
                    current = []
                elif (
                    _CJK_REF_START_RE.match(line)
                    and (
                        _GBT7714_TYPE_RE.search(joined_cur)
                        or (cur_has_any_year and prev_trimmed.endswith((".", "。")))
                    )
                ):
                    blocks.append(joined_cur.strip())
                    current = []
            current.append(line)
        if "\n".join(current).strip():
            blocks.append("\n".join(current).strip())
    return blocks


_TITLE_VENUE_SPLIT_RE = re.compile(
    r"(?:"
    # 1. Standard period + whitespace before known venue/identifier starters
    r"\.\s+(?="
    r"In(?=[A-Z\d :])|(?i:InProc(?:eedings)?\b|arXiv\b|ACM\b|Communications\b|"
    r"Proceedings\b|Advances\b|IEEE\b|International\b|Transactions\b|Official\b|"
    r"URL(?=https?://|\b)|doi\b|Research\s+Report\b|(?:The\s+)?(?:International\s+)?Journal\b)"
    r"|10\.\d{4,9}/|(?i:https?://)|(?:19|20)\d{2}\b"
    # Case-sensitive capitalized institution + Technical Report (never matches lowercase 'dots.tts Technical Report')
    r"|(?:[A-Z][\w-]*\s+){1,5}(?:Technical|Techni-\s*cal)\s+Report\b"
    # Capitalized journal followed by volume(issue), e.g. 'Science Advances, 9(13)'
    r"|[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,5},[ \t]*\d+\(\d+\)"
    r")"
    # 2. PDF glued period before capitalized venue/journal with no space:
    #    e.g. 'naturalistic conversation.Science Advances, 9(13):eadf3197, 2023.'
    #    NEVER matches word.lowercase like 'dots.tts', 'Node.js', or 'v2.5'!
    r"|(?<=[a-z]{2})\.(?=[A-Z][a-z]+[^\n]*?(?:,[ \t]*(?:\d+\(\d+\)|(?:19|20)\d{2}\b)"
    r"|\b(?:Proceedings|Journal|Advances|Science|Nature|Transactions|IEEE|ACM|arXiv|URL|doi)\b))"
    # 3. Glued period directly before explicit arXiv/DOI/URL/InProceedings token
    r"|(?<=[a-z0-9])\.(?=(?i:InProc(?:eedings)?\b|arXiv\b|URLhttps?://|https?://|doi:|10\.\d{4,9}/))"
    r")"
)

_SPACED_JOURNAL_TAIL_RE = re.compile(
    # Require a title boundary, capitalized venue, volume(issue), locator and year.
    # Keep terminal question marks and exclamation marks in the title.
    r"(?:\.|。|(?<=[?!？！]))\s+"
    r"(?=[A-Z][a-z]+(?:[ -]+[A-Z][a-z]+){0,5}\s*,\s*"
    r"\d+\s*\(\s*\d+\s*\)\s*[:,]\s*"
    r"[A-Za-z]?\d+(?:\s*[-–—]\s*\d+)?\s*,\s*(?:19|20)\d{2}[a-z]?\b)"
)


_APA_JOURNAL_TAIL_RE = re.compile(
    r"(?:\.|。|(?<=[?!？！]))\s+"
    r"(?=[A-Z][\w &'’()/–-]{1,95},\s*\d{1,5}\s*"
    r"(?:\(\s*\d{1,4}(?:\s*[–-]\s*\d{1,4})?\s*\))?\s*,\s*"
    r"[A-Za-z]?\d{1,9}(?:\s*[–—-]\s*\d{1,9})?\s*(?:\.|$))"
)

_COLON_DATE_TITLE_TAIL_RE = re.compile(
    r",\s+(?=(?:in:\s|\d{1,2}(?:st|nd|rd|th)?\.?\s+Ed\.|"
    r"available online\b|[A-Z][\w ]{1,60}\s+(?:Research|Discussion) Paper\b))",
    re.I,
)


# Require an explicit numbered series after a capitalized institution.
# A comma inside a title by itself does not establish a publisher boundary.
_SERIES_TAIL_RE = re.compile(
    r",\s+(?=[A-Z][\w&/-]*(?: [A-Z][\w&/-]*){1,7},\s+"
    r"(?:[A-Z]{2,9} \d{1,6} )?(?:Discussion|Working|Research) Paper (?:No\. )?\d[\d/-]*)"
)


def _parse_gbt7714(raw: str, index: int) -> dict[str, Any] | None:
    """Parse Chinese/English GB/T 7714 references marked with [J]/[C]/[M]/[D]/[R]/[EB/OL]."""
    text = " ".join(raw.split())
    body = re.sub(r"^(?:\[\d+\]|\d+[.)])\s+", "", text)
    marker = _GBT7714_TYPE_RE.search(body)
    if not marker:
        return None
    before_marker = body[: marker.start()].strip()
    after_marker = body[marker.end() :].lstrip(" .。/")
    split_m = re.search(r"(?:(?<!\b[A-Za-z])\.[ \t]+|。[ \t]*)", before_marker)
    if not split_m:
        return None
    author_raw = before_marker[: split_m.start()].strip()
    title = before_marker[split_m.end() :].strip(" .。:：")
    if not title:
        return None
    authors = _literal_authors(author_raw)
    doc_type = marker.group("doc_type")
    type_map = {
        "J": "article",
        "C": "inproceedings",
        "M": "book",
        "D": "phdthesis",
        "R": "techreport",
        "EB": "misc",
    }
    entry: dict[str, Any] = {
        "ID": f"ref-{index:03d}",
        "ENTRYTYPE": type_map.get(doc_type, "article"),
        "title": title,
        "_raw_reference": raw,
        "_extraction_review": True,
    }
    if authors:
        entry["author"] = authors

    # Parse venue, year, volume, number, pages from after_marker
    year_m = re.search(r"\b((?:19|20)\d{2})\b", after_marker)
    if year_m:
        entry["year"] = year_m.group(1)
    if doc_type in {"J", "C"} and after_marker:
        venue_seg = re.split(r"[,，.。]\s*(?:(?:19|20)\d{2}\b|北京|上海|天津|南京|武汉|西安|成都|杭州|广州|深圳)", after_marker, maxsplit=1)[0]
        venue_seg = venue_seg.strip(" .。,，/：:")
        if venue_seg:
            entry["journal" if doc_type == "J" else "booktitle"] = venue_seg
    loc_m = re.search(
        r"(?:(?:19|20)\d{2}[,，\s]+)?(?P<volume>\d+)\s*(?:\((?P<number>[^)\s]+)\))?\s*[:：]\s*(?P<pages>[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)",
        after_marker,
    )
    if loc_m:
        entry["volume"] = loc_m.group("volume")
        if loc_m.group("number"):
            entry["number"] = loc_m.group("number")
        entry["pages"] = loc_m.group("pages")
    else:
        yr_pg = re.search(r"(?:19|20)\d{2}\s*[:：]\s*(?P<pages>[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)", after_marker)
        if yr_pg:
            entry["pages"] = yr_pg.group("pages")

    dois = _literal_dois(raw)
    if len(dois) == 1:
        entry["doi"] = next(iter(dois))
    identifiers = _literal_arxiv_ids(raw)
    if len(identifiers) == 1:
        entry["eprint"] = next(iter(identifiers))
        entry["archiveprefix"] = "arXiv"
    urls = {_trim_token(m.group()) for m in _URL_RE.finditer(raw)}
    if len(urls) == 1:
        entry["url"] = next(iter(urls))
    entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
    return entry


def literal_fields(raw: str, index: int) -> dict[str, Any]:
    gbt_entry = _parse_gbt7714(raw, index)
    if gbt_entry is not None:
        return gbt_entry
    dois = _literal_dois(raw)
    quoted = re.search(r'(?<!\\)[“"]([^”"]{4,})(?<!\\)[”"]', raw)
    text, prefix, rest, explicit_date = _reference_parts(raw)
    if quoted and re.match(r"\s*:", raw[quoted.end() :]):
        quoted = None
    leading_year = re.match(r"^((?:19|20)\d{2}[a-z]?)\.\s+", rest)
    rest = re.sub(r"^(?:19|20)\d{2}[a-z]?\.\s+", "", rest)
    journal_tail = _SPACED_JOURNAL_TAIL_RE.search(rest)
    if explicit_date and not journal_tail:
        journal_tail = _APA_JOURNAL_TAIL_RE.search(rest)
    if explicit_date.endswith(":") and not journal_tail:
        journal_tail = _SERIES_TAIL_RE.search(rest) or _COLON_DATE_TITLE_TAIL_RE.search(rest)
    if explicit_date.endswith(":") and rest.startswith("“"):
        # Inner curly quotes must not end the title before the closing quotation.
        outer = re.match(r"“((?:[^“”]|“[^“”]*”)+)”(?=,|\.|$)", rest)
        if outer:
            quoted = outer
    title_text = rest[: journal_tail.start()] if journal_tail else rest
    title = (
        quoted.group(1).strip().rstrip("., ")
        if quoted
        else _TITLE_VENUE_SPLIT_RE.split(title_text, maxsplit=1)[0].strip().rstrip(".")
    )
    if quoted and explicit_date.endswith(":"):
        title = " ".join(title.split())
    if not quoted:
        title = re.sub(
            r"\s+\(arXiv\s*:\s*\d{4}\.\s*\d{4,5}(?:v\d+)?\)$",
            "",
            title,
            flags=re.I,
        )
    # If rest itself starts with an identifier/URL (e.g. 'arXiv:2606.07080'), avoid
    # using the identifier line as the title when prefix holds the actual title.
    if title and re.match(r"^(?:arXiv(?:\s+preprint)?[\s:]|https?://|doi\s*:|10\.\d{4,9}/)", title, re.I):
        title = ""
    dated_commas = list(
        re.finditer(
            r",\s*(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+)?"
            r"((?:19|20)\d{2}[a-z]?)(?=\.(?:\s|URL|http|$)|$)",
            rest,
            re.I,
        )
    )
    explicit_comma_date = dated_commas[-1] if dated_commas else None
    if explicit_comma_date and explicit_comma_date.start() < len(title):
        title = title[: explicit_comma_date.start()].strip().rstrip("., ")
    trailing_date = re.search(
        r"(?:,\s*|\()((?:19|20)\d{2}[a-z]?)(?:\))?\.?(?:\s+[\d, ]+)?$", rest
    )
    if trailing_date and trailing_date.start() < len(title):
        title = title[: trailing_date.start()].strip().rstrip("., ")
    title = re.sub(r",\s+(?:19|20)\d{2}[a-z]?\.?$", "", title)
    title_pos = rest.find(" ".join(title.split())) if title else -1
    year_tail = rest[title_pos + len(" ".join(title.split())) :] if title_pos >= 0 else ""
    year_text = _URL_RE.sub("", _ARXIV_RE.sub("", _DOI_RE.sub("", year_tail)))
    year_src = (
        explicit_date
        or (leading_year.group(1) if leading_year else "")
        or (trailing_date.group(1) if trailing_date else "")
        or (explicit_comma_date.group(1) if explicit_comma_date else "")
        or year_text
    )
    year = re.search(r"\b(?:19|20)\d{2}[a-z]?\b", year_src)
    authors = _literal_authors(prefix)
    if not authors and (explicit_date.endswith(":") or leading_year or _CHICAGO_AUTHOR_DATE_RE.match(text)) and "," in prefix:
        surname, _, remaining = prefix.partition(",")
        parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", remaining.strip(), maxsplit=1)
        given = parts[0]
        if surname.strip() and re.fullmatch(r"[A-ZÀ-ÖØ-Þ][\w’' .-]*", given):
            first = f"{given} {surname.strip()}"
            authors = _literal_authors(" and ".join([first, *parts[1:]]))
    single_truncated = re.fullmatch(r"([A-Z][\w-]{2,})\s+et\s+al\.?", prefix)
    if not authors and single_truncated:
        authors = single_truncated[1] + " and others"
    if not authors and re.fullmatch(r"[A-Z][\w-]{2,}", prefix):
        authors = "{" + prefix + "}"

    if not authors and not title and prefix and not explicit_date and not quoted:
        title = prefix.strip().rstrip(".")
    elif (
        not authors
        and not explicit_date
        and not quoted
        and re.fullmatch(r"[A-Z]\w*(?:\s+[a-z]\w*)+", prefix)
    ):
        title = (prefix + ". " + title).strip(". ")
    elif not title and not dois and len(raw.splitlines()) == 1:
        title = raw.strip()

    entry: dict[str, Any] = {
        "ID": f"ref-{index:03d}",
        "ENTRYTYPE": "article",
        "title": title,
        "_raw_reference": raw,
        "_extraction_review": True,
    }
    if authors:
        entry["author"] = authors

    identifiers = _literal_arxiv_ids(raw)
    if len(identifiers) == 1:
        entry["eprint"] = next(iter(identifiers))
        entry["archiveprefix"] = "arXiv"
    if len(dois) == 1:
        entry["doi"] = next(iter(dois))
    if year:
        entry["year"] = year.group()[:4]

    url_text = re.sub(r"(https?)\s*:\s*/\s*/", r"\1://", raw, flags=re.I)
    url_text = re.sub(
        r'(https?://[^\s<>"{}]*[/.])[ \t]*\n[ \t]*((?:[\w%-]+[/.])+[^\s<>"{}]+)',
        r"\1\2",
        url_text,
        flags=re.I,
    )
    urls = {_trim_token(m.group()) for m in _URL_RE.finditer(url_text)}
    if len(urls) == 1:
        entry["url"] = next(iter(urls))
    ambiguous = {
        field: sorted(values)
        for field, values in [("doi", dois), ("eprint", identifiers), ("url", urls)]
        if len(values) > 1
    }
    if ambiguous:
        entry["_ambiguous_identifiers"] = ambiguous
    entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
    return entry


def _reference_start(text: str) -> int | None:
    headings = list(_HEADING_RE.finditer(text))
    if headings:
        if len(headings) == 1:
            return headings[0].end()
        halfway = len(text) // 2
        back_half = [m for m in headings if m.start() >= halfway]
        if back_half:
            return back_half[0].end()
        return headings[-1].end()
    # Some journals start the bibliography directly with [1]. A list in
    # the body is insufficient: require a run of dated publication entries.
    markers = list(re.finditer(r"(?m)^[ \t]*\[(\d{1,4})\][ \t]+", text))
    for idx, first in enumerate(markers):
        if first[1] != "1":
            continue
        run = markers[idx:idx + 6]
        if [m[1] for m in run] != ["1", "2", "3", "4", "5", "6"]:
            continue
        if all(
            re.match(r"(?:[A-Z]\.\s*)+[^\W\d_]", text[m.end():m.end() + 80])
            and re.search(r"\d+\s*,\s*[A-Za-z]?\d+\s*\((?:19|20)\d{2}\)\.?\s*$",
                          text[m.end():n.start()])
            for m, n in zip(run, run[1:], strict=False)
        ):
            return first.start()
    return None


def _truncate_post_reference_section(section: str) -> str:
    """Stop reference extraction at the first post-reference top-level heading."""
    # A collaboration author roster may follow numbered references without
    # its own heading. Require repeated numbered affiliations on two lines.
    roster = re.search(r"(?m)^(?=[A-Z]\.)(?=(?:[^\n,\d]{2,60},\d+(?:,\d+)* ){3})[^\n]+\n"
                       r"(?=[A-Z]\.)(?:[^\n,\d]{2,60},\d+(?:,\d+)* ){2}", section)
    if roster:
        section = section[:roster.start()]
    section = re.split(r"(?im)^[ \t]*figure[ \t]+legends[ \t]*:?[ \t]*$", section, maxsplit=1)[0]
    end = next(
        (
            match
            for match in _SECTION_END_RE.finditer(section)
            if not section[: match.start()].rstrip().endswith((",", " and"))
            and not _looks_like_reference_line(match.group())
        ),
        None,
    )
    return section[: end.start()] if end else section


def _is_fragmented_pdf_section(section: str) -> bool:
    """Detect word-per-line PDF extraction where median non-empty line length is < 18 chars."""
    non_empty = [line.strip() for line in section.splitlines() if line.strip()]
    if len(non_empty) < 12:
        return False
    return float(statistics.median(len(line) for line in non_empty)) < 18.0


def _append_fragment(buf: list[str], piece: str) -> None:
    if not buf:
        buf.append(piece)
        return
    prev = buf[-1]
    if prev.endswith("-") and len(prev) >= 2 and prev[-2].isalpha() and piece and piece[0].islower():
        buf[-1] = prev[:-1] + piece
    else:
        buf.append(piece)


def _rejoin_fragmented_pdf_lines(section: str) -> str:
    """Join consecutive short non-entry lines in fragmented word-per-line PDF extractions."""
    raw_lines = section.splitlines()
    non_empty = [ln.strip() for ln in raw_lines if ln.strip()]
    num_start_re = re.compile(r"^(?:\[\d{1,4}\]|\d{1,3}[.)])(?:\s+|$)")
    heading_start_re = re.compile(
        r"^(?:(?:[A-Z]\d*|\d+)(?:\.\d+)*\.?\s+)?(?:appendix|appendices|supplementary|supporting|extended\s+data|附录)\b",
        re.I,
    )
    apa_start_re = re.compile(r"^[A-ZÀ-ÖØ-Þ][\w’' -]+,\s+[A-Z]\.")
    has_numbered = sum(1 for ln in non_empty if num_start_re.match(ln)) >= 2

    out: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            out.append(" ".join(current).strip())
            current.clear()

    blank_run = 0
    for raw in raw_lines:
        s = raw.strip()
        if not s:
            blank_run += 1
            if not has_numbered and blank_run >= 2 and current:
                joined = " ".join(current)
                if len(joined) >= 35 or re.search(r"(?:19|20)\d{2}\b", joined):
                    flush()
            continue
        blank_run = 0

        if heading_start_re.match(s):
            flush()
            current.append(s)
            continue

        if has_numbered and num_start_re.match(s):
            flush()
            current.append(s)
            continue

        if not has_numbered and current and apa_start_re.match(s):
            joined = " ".join(current)
            if re.search(r"(?:19|20)\d{2}[a-z]?[.)]|\.\s*$", joined) and len(joined) >= 30:
                flush()
                current.append(s)
                continue

        _append_fragment(current, s)

    flush()
    return "\n\n".join(out)


def _pdf_fields(raw: str, index: int) -> dict[str, Any]:
    """Preserve complete numeric locators when the printed entry has no title."""
    from citesieve.core.locator import locator_query
    from citesieve.project.bbl import _parse_titleless_physics
    from citesieve.project.numbered import parse_numbered_biomed

    fields = None
    if re.match(r"^\[\d+\]\s+", raw):
        body = re.sub(r"^\[\d+\]\s+", "", " ".join(raw.split()))
        fields = _parse_titleless_physics(body)
        if fields and not locator_query(fields):
            fields = None
    elif re.match(r"^\d{1,3}\.\s+", raw):
        fields = parse_numbered_biomed(raw)
    if not fields:
        # Wrapped URL continuations must not silently resolve to a root domain.
        normalized = re.sub(r"(https?://)\s*\n\s*(?=[\w-]+\.)", r"\1", raw)
        normalized = re.sub(r"(https?://[\w-]+)\s*\n\s*(?=\.[a-z]+\.)", r"\1", normalized)
        normalized = re.sub(r"(https?://\S+\?)\s*\n\s*(?=\w+=)", r"\1", normalized)
        normalized = re.sub(r"(https?://[^\s/]+/)\s*\n\s*(?=[\w‑-]+/[\w-]+/)", r"\1", normalized)
        normalized = re.sub(r"https?://\S+", lambda m: m[0].replace("‑", "-"), normalized)
        fields = literal_fields(normalized, index)
        if re.match(r"^\[\d+\]\s+", raw):
            # Reject a venue or arXiv ID mistaken for a title. Limit this to
            # initial-first signatures followed directly by publication data.
            signature = r"(?:[A-Z]\.\s*)+[\w’'-]+"
            authors = rf"{signature}(?:(?:,\s*(?:and\s+)?|\s+and\s+){signature})*(?:\s+et al\.)?"
            citation = re.fullmatch(rf"(?P<authors>{authors}),\s*(?P<tail>.+)", body)
            if citation:
                tail = citation["tail"]
                historical = re.fullmatch(
                    r"(?P<journal>Sitzungsber\. K\. Preuss\. Akad\. Wiss\.|Proc\. R\. Soc\. A)\s+"
                    r"(?P<volume>\d+),\s*(?P<pages>\d+)\s*\((?P<year>\d{4})\)\.", tail
                )
                if historical:
                    fields.update(author=citation["authors"], title="", **historical.groupdict())
                elif (fields.get("eprint") and tail.startswith("arXiv:")) or re.fullmatch(
                    r"(?:[A-Z][a-z]+\.? ){1,9}\d+,\s*\d+\s*\(\d{4}\)\.", tail
                ):
                    fields["title"] = ""
            # The generic sentence splitter can start a title at the final
            # "No." of a report or at a journal suffix after a bare URL.
            if fields.get("url"):
                title = fields.get("title", "")
                if (citation and re.match(r"https?://", citation["tail"])) or ("http" in title and re.search(
                    r"\bNo\.\s*[^,]+,\s*\d{4},\s*https?://", body
                )):
                    fields["title"] = ""
                elif "http://" in title or "https://" in title:
                    prefix = re.split(r"https?://", title, maxsplit=1)[0].rstrip(" ,.")
                    if prefix.startswith("[") or "available for download at" in prefix.lower():
                        fields.pop("author", None)
                        prefix = ""
                    fields["title"] = prefix
            elif lone := re.fullmatch(rf"({signature}) \(unpublished\)\.?", body):
                fields.update(author=lone[1], title="")
            elif re.fullmatch(rf"{signature} et al\. \([^()]+ Collaboration\), "
                              r"Living Rev\. Relativity \d+, \d+ \(\d{4}\)\.", body):
                fields["title"] = ""
            elif re.match(rf"{signature} et al\.,\s*in[A-Z]", body) and ", edited by " in body:
                fields["title"] = ""
        if not any(fields.get(key) for key in ("title", "url", "doi", "eprint")):
            fields["_unparsed_reference"] = True
        fields.pop("_declared_fields", None)
    entry = {"ID": f"ref-{index:03d}", **fields, "_raw_reference": raw, "_extraction_review": True}
    entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
    return entry


def _is_degenerate_pdf_entry(entry: dict[str, Any]) -> bool:
    """Return True if a PDF-extracted entry is a non-reference garbage/table fragment."""
    if entry.get("doi") or entry.get("eprint") or entry.get("url") or (entry.get("volume") and entry.get("pages")):
        return False
    raw_text = str(entry.get("_raw_reference") or "").strip()
    if (
        re.match(r"^\[\d+\]\s+(?:[A-Z]\.\s*)+[^\W\d_]", raw_text)
        and re.search(r"\b(?:19|20)\d{2}\b|\(unpublished\)", raw_text)
        and len(_ALPHA_WORD_RE.findall(raw_text)) >= 2
    ):
        return False
    if len(raw_text) < 25:
        return True
    text_for_words = f"{entry.get('title') or ''} {entry.get('author') or ''}"
    if len(_ALPHA_WORD_RE.findall(text_for_words)) < 3:
        return True
    return False


def _filter_pdf_entries(
    entries: list[dict[str, Any]],
    notes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Filter degenerate PDF fragments, renumber surviving entries, and update EXTRACTION_REVIEW."""
    kept: list[dict[str, Any]] = []
    dropped = 0
    for entry in entries:
        if _is_degenerate_pdf_entry(entry):
            dropped += 1
            continue
        kept.append(entry)

    for idx, entry in enumerate(kept, 1):
        new_id = f"ref-{idx:03d}"
        entry["ID"] = new_id
        if isinstance(entry.get("_declared_fields"), dict):
            entry["_declared_fields"]["ID"] = new_id

    if dropped > 0:
        msg = (
            f"PDF references extracted statically (filtered {dropped} non-reference/degenerate fragments); "
            "verify boundaries and field accuracy against the paper"
        )
        updated = False
        for note in notes:
            if note.get("code") == "EXTRACTION_REVIEW":
                note["message"] = msg
                updated = True
                break
        if not updated:
            notes.append(_diag("EXTRACTION_REVIEW", msg, "warning"))
    return kept


def _extract_reference_section_from_text(
    text: str,
    *,
    all_anchors: list[tuple[int, float]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    start = _reference_start(text)
    if start is None:
        return (
            "",
            [_diag("REFERENCE_SECTION_NOT_FOUND", "No References/Bibliography heading found in PDF")],
        )

    section = _truncate_post_reference_section(text[start :])
    if _is_fragmented_pdf_section(section):
        section = _rejoin_fragmented_pdf_lines(section)
        section = _truncate_post_reference_section(section)
    elif all_anchors and not re.match(r"\s*(?:\[\d+\]|\d+[.)])\s+", section):
        section = _hanging_reference_breaks(
            section,
            [
                (pos - start, x)
                for pos, x in all_anchors
                if start <= pos < start + len(section)
            ],
        )

    notes = [
        _diag(
            "EXTRACTION_REVIEW",
            "PDF references extracted statically; verify boundaries and field accuracy against the paper",
            "warning",
        )
    ]
    if len(section) > MAX_TEXT_CHARS:
        cut_pos = MAX_TEXT_CHARS
        boundary = section.rfind("\n", int(MAX_TEXT_CHARS * 0.8), MAX_TEXT_CHARS)
        if boundary > 0:
            cut_pos = boundary
        omitted = section[cut_pos:]
        truncated_chars = len(omitted)
        truncated_entries = len(split_references(omitted)) if omitted.strip() else 0
        section = section[:cut_pos]
        trunc_note = _diag(
            "TEXT_TRUNCATED",
            f"Extracted reference text truncated at {MAX_TEXT_CHARS} characters "
            f"({truncated_chars} characters / ~{truncated_entries} references omitted)",
            "warning",
        )
        trunc_note["truncated_chars"] = truncated_chars
        trunc_note["truncated_entries"] = truncated_entries
        notes.append(trunc_note)
    return section.strip(), notes


def _extract_pdf_references(data: bytes) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError(
            "PDF extraction requires optional dependency 'pypdf' (install with: pip install 'citesieve[pdf]')"
        ) from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF is encrypted; provide an unencrypted PDF or paste references")
        if len(reader.pages) > 200:
            raise ValueError("PDF exceeds 200-page limit")
        pages: list[dict[str, Any]] = []
        page_anchors: list[list[tuple[str, float]]] = []
        for idx, page in enumerate(reader.pages):
            anchors: list[tuple[str, float]] = []

            def visitor(chunk: str, cm: Any, tm: Any, _font: Any, _size: Any, _a: list[tuple[str, float]] = anchors) -> None:
                first = chunk.strip().splitlines()
                if first and len(first[0]) >= 3:
                    x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                    _a.append((first[0], float(x)))

            pages.append({"page": idx + 1, "text": page.extract_text(visitor_text=visitor) or ""})
            page_anchors.append(anchors)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Failed to read PDF: {exc}") from exc

    # In some PDFs a spacing glyph decodes to WHITE SQUARE throughout
    # words and headings. Only repair pages with systematic evidence.
    for page in pages:
        text = page["text"]
        if text.count("□") >= 12 and len(re.findall(r"(?<=\w)□(?=\w)", text)) >= 6:
            page["text"] = text.replace("□", " ")
    # Remove a repeated running journal footer only with a matching
    # article-number/page-number line at the very end of each page.
    footers = []
    for page in pages:
        match = re.search(r"(?m)^([^\n]{20,160})\n(\d{4,})-(\d{1,3})\s*\Z", page["text"])
        if match and int(match[3]) == page["page"] and match[2] in match[1]:
            footers.append((page, match))
    repeated = Counter(m[1] for _, m in footers)
    for page, match in footers:
        if repeated[match[1]] >= 3:
            page["text"] = page["text"][:match.start()]
    edges: Counter[str] = Counter()
    for page in pages:
        lines = [
            line.strip()
            for line in page["text"].splitlines()
            if line.strip() and not line.strip().isdigit()
        ]
        page_edges: set[str] = set()
        if lines:
            page_edges.add(_page_edge(lines[0], page["page"]))
        if len(lines) >= 2:
            bottom_edge = _page_edge(lines[-1], page["page"])
            # Guard against stripping short single-word/year lines (e.g. "2025.") in fragmented PDFs.
            if len(bottom_edge) >= 8 and re.search(r"[A-Za-z\u4e00-\u9fff]{3,}", bottom_edge):
                page_edges.add(bottom_edge)
        edges.update(page_edges)
    repeated_edges = {
        line for line, count in edges.items() if count >= 2 and not _HEADING_RE.fullmatch(line)
    }
    all_anchors: list[tuple[int, float]] = []
    offset = 0
    for page, chunks in zip(pages, page_anchors, strict=True):
        page["text"] = _clean_pdf_page(page["text"], page["page"], repeated_edges)
        cursor = 0
        for chunk, x in chunks:
            pos = page["text"].find(chunk, cursor)
            if pos >= 0:
                prefix = page["text"][page["text"].rfind("\n", 0, pos) + 1 : pos]
                if not prefix.strip():
                    all_anchors.append((offset + pos, x))
                cursor = pos + len(chunk)
        offset += len(page["text"]) + 1

    text = "\n".join(page["text"] for page in pages)
    if len(text.strip()) < 30:
        raise ValueError("PDF has insufficient extractable text (scanned PDFs require OCR)")

    section, notes = _extract_reference_section_from_text(text, all_anchors=all_anchors)
    if _FLATTENED_APA_HEADING_RE.search(text):
        # Some pypdf versions flatten positioned bibliography paragraphs onto
        # one line. Re-read their layout before assigning identifiers to rows.
        try:
            layout_pages = [
                {
                    "page": idx + 1,
                    "text": _clean_pdf_page(
                        page.extract_text(extraction_mode="layout") or "", idx + 1, repeated_edges
                    ),
                }
                for idx, page in enumerate(reader.pages)
            ]
        except Exception:
            notes.append(
                _diag(
                    "PDF_LAYOUT_FALLBACK",
                    "PDF layout extraction failed; retained plain text extraction. "
                    "Verify reference boundaries against the paper",
                    "warning",
                )
            )
        else:
            layout_text = "\n".join(page["text"] for page in layout_pages)
            layout_section, layout_notes = _extract_reference_section_from_text(layout_text)
            if len(split_references(layout_section)) > len(split_references(section)):
                return layout_section, layout_pages, layout_notes
    return section, pages, notes


def _locate_pdf_references(
    entries: list[dict[str, Any]], pages: list[dict[str, Any]]
) -> None:
    page_starts: list[int] = []
    offset = 0
    for page in pages:
        page_starts.append(offset)
        offset += len(page["text"]) + 1

    text = "\n".join(page["text"] for page in pages)
    offset_start = _reference_start(text)
    if offset_start is None:
        return
    section = _truncate_post_reference_section(text[offset_start :])

    # Match complete blocks in extraction order. Keep offsets into the text before
    # whitespace removal so wrapped references retain their original excerpt and start page.
    source_positions: list[int] = []
    cursor = 0
    for match in _PDF_REFERENCE_SPACING_RE.finditer(section):
        source_positions.extend(range(cursor, match.start()))
        cursor = match.end()
    source_positions.extend(range(cursor, len(section)))
    searchable = _PDF_REFERENCE_SPACING_RE.sub("", section)

    cursor = 0
    for entry in entries:
        needle = _PDF_REFERENCE_SPACING_RE.sub("", entry.get("_raw_reference") or "")
        start = searchable.find(needle, cursor) if needle else -1
        if start < 0:
            continue
        cursor = start + len(needle)
        source_start = source_positions[start]
        source_end = source_positions[cursor - 1] + 1
        page_index = bisect_right(page_starts, offset_start + source_start) - 1
        entry.setdefault("_source_page", pages[page_index]["page"])
        entry["_raw_reference"] = section[source_start:source_end]


# ── Optional pure-Python HTTP LLM grounded extraction ────────────────────────


def _ground_llm_records(
    blocks: list[str],
    proposed: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Verify every LLM-extracted field against literal source text so nothing is invented."""
    entries = [literal_fields(raw, i + 1) for i, raw in enumerate(blocks)]
    notes: list[dict[str, Any]] = []
    seen: set[int] = set()
    for record in proposed:
        if not isinstance(record, dict):
            continue
        index = record.get("index")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 1 <= index <= len(blocks)
            or index in seen
        ):
            continue
        seen.add(index)
        entry = entries[index - 1]
        raw = blocks[index - 1]
        norm_raw = normalize_title(raw)
        for field_name in ("title", "year", "journal", "doi"):
            value = record.get(field_name, "")
            if not isinstance(value, str) or not value.strip():
                continue
            value = value.strip()
            needle = (
                normalize_doi(value).casefold()
                if field_name == "doi"
                else normalize_title(value)
            )
            present = bool(needle) and needle in (
                raw.casefold() if field_name == "doi" else norm_raw
            )
            if field_name == "year":
                present = bool(re.fullmatch(r"(?:19|20)\d{2}", value)) and value in raw
            elif field_name == "doi":
                present = bool(needle) and needle in raw.casefold()
            if present:
                entry[field_name] = value
                entry.setdefault("_declared_fields", {})[field_name] = value
            else:
                notes.append(
                    _diag(
                        "UNGROUNDED_EXTRACTED_FIELD",
                        f"Discarded ungrounded LLM field '{field_name}' on ref-{index:03d}",
                        "warning",
                    )
                )
        authors = record.get("author", "")
        if isinstance(authors, str) and authors.strip():
            tokens = [
                tok
                for tok in normalize_title(authors).split()
                if tok not in {"and", "others", "et", "al"}
            ]
            raw_tokens = normalize_title(entry.get("author") or _reference_parts(raw)[1] or raw).split()
            if tokens and all(
                tok in raw_tokens or (len(tok) == 1 and any(w.startswith(tok) for w in raw_tokens))
                for tok in tokens
            ):
                literal_auth = entry.get("author", "")
                if literal_auth:
                    a_list = split_authors(literal_auth)
                    p_list = split_authors(authors)
                    if len(a_list) == len(p_list) and all(
                        same_person(left, right)
                        for left, right in zip(a_list, p_list, strict=True)
                    ):
                        entry["author"] = authors
                        entry.setdefault("_declared_fields", {})["author"] = authors
                else:
                    entry["author"] = authors
                    entry.setdefault("_declared_fields", {})["author"] = authors
            else:
                notes.append(
                    _diag(
                        "UNGROUNDED_EXTRACTED_AUTHOR",
                        f"Discarded ungrounded LLM author list on ref-{index:03d}",
                        "warning",
                    )
                )
    return entries, notes


def llm_extract_references(
    blocks: list[str],
    provider: dict[str, Any],
    *,
    allow_private_provider: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Optional pure-Python HTTP LLM grounded extraction with SSRF protection."""
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    model = str(provider.get("model") or "").strip()
    api_key = str(provider.get("api_key") or "").strip()
    if not base_url or not model:
        raise ValueError("Provider base_url and model are required for LLM extraction")
    if "\n" in api_key or "\r" in api_key:
        raise ValueError("Invalid API key header characters")
    _check_provider_url(base_url, allow_private_provider=allow_private_provider)

    endpoint = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    prompt = (
        "Extract verbatim bibliography fields from each supplied reference. "
        'Return JSON {"references":[{"index":1,"title":"","author":"","year":"","doi":"","journal":""}]}. '
        "Use 1-based indices. Never invent or complete missing fields."
    )
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {"references": [{"index": i + 1, "text": b} for i, b in enumerate(blocks[:120])]},
                    ensure_ascii=False,
                ),
            },
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, hdrs: Any, newurl: str) -> Any:
            _check_provider_url(newurl, allow_private_provider=allow_private_provider)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    handlers: list[Any] = []
    ep_host = (urllib.parse.urlsplit(endpoint).hostname or "").strip("[]").casefold()
    if ep_host in {"127.0.0.1", "localhost", "::1"}:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(_SafeRedirect())
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        endpoint, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with opener.open(req, timeout=60) as resp:
            raw_resp = resp.read(2 * 1024 * 1024 + 1)
            if len(raw_resp) > 2 * 1024 * 1024:
                raise ValueError("LLM provider response exceeded 2MB limit")
            payload = json.loads(raw_resp.decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(content).strip())
        proposed = json.loads(content)["references"]
        if not isinstance(proposed, list):
            raise ValueError("LLM response 'references' must be a list")
    except (urllib.error.URLError, OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError(f"LLM extraction failed: {exc}") from exc

    return _ground_llm_records(blocks, proposed)


# ── Unified preview_input entrypoint ─────────────────────────────────────────


def _decode_base64_payload(b64_text: str) -> bytes:
    try:
        data = base64.b64decode(b64_text, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Uploaded file_base64/content_base64 is not valid base64") from exc
    if not data or len(data) > MAX_PROJECT_BYTES:
        raise ValueError(f"Uploaded file is empty or exceeds {MAX_PROJECT_BYTES} bytes")
    return data


def _preview_zip(
    data: bytes,
    filename: str,
    requested_main: str,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="citesieve-zip-") as tmp:
        root = extract_project_zip(data, Path(tmp))
        candidates = list_tex_candidates(root)
        rel_candidates = [str(p.relative_to(root)) for p in candidates]
        all_tex = [
            str(p.relative_to(root))
            for p in sorted(root.rglob("*.tex"))
            if not any(part.startswith(".") or part == "__MACOSX" for part in p.relative_to(root).parts)
        ]
        tex_list = rel_candidates or all_tex

        chosen_main = requested_main.strip()
        if not chosen_main:
            if len(rel_candidates) == 1:
                chosen_main = rel_candidates[0]
            elif len(rel_candidates) > 1:
                named_main = [c for c in rel_candidates if Path(c).name.lower() == "main.tex"]
                if len(named_main) == 1:
                    chosen_main = named_main[0]
                else:
                    return {
                        "filename": filename,
                        "format": "zip",
                        "entries": [],
                        "diagnostics": [
                            _diag(
                                "MULTIPLE_MAIN_TEX",
                                "Multiple main .tex candidates found; please select one from the dropdown",
                                "warning",
                            )
                        ],
                        "tex_files": tex_list,
                        "selected_main": "",
                        "extraction_review_required": False,
                        "raw_bib": None,
                    }

        project = collect_latex_project(root, main=chosen_main, upload_root=root)

        def _rel(val: str) -> str:
            try:
                return str(Path(val).resolve().relative_to(root.resolve()))
            except (ValueError, OSError):
                return val

        diagnostics: list[dict[str, Any]] = []
        for note in project["diagnostics"]:
            item = dict(note)
            if "file" in item and isinstance(item["file"], str):
                item["file"] = _rel(item["file"])
            diagnostics.append(item)

        entries: list[dict[str, Any]] = []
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

        selected_rel = _rel(project["main_tex"]) if project["main_tex"] else chosen_main
        from citesieve.project.bbl import omit_ambiguous_bbl_contexts
        from citesieve.project.claims import extract_citation_contexts

        try:
            citation_contexts = omit_ambiguous_bbl_contexts(
                entries, extract_citation_contexts(root, main=selected_rel)
            )
        except Exception:
            citation_contexts = {}
        return {
            "filename": filename,
            "format": "zip",
            "entries": entries,
            "diagnostics": diagnostics,
            "tex_files": tex_list or [_rel(p) for p in project["tex_files"]],
            "selected_main": selected_rel,
            "extraction_review_required": any(entry.get("_extraction_review") for entry in entries),
            "raw_bib": project["raw_bib"] or None,
            "citation_contexts": citation_contexts,
        }


def _preview_bib_text(text: str, filename: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="citesieve-bib-") as tmp:
        bib_path = Path(tmp) / "input.bib"
        bib_path.write_text(text, encoding="utf-8")
        parsed = inspect_bib(bib_path)

    entries = [
        entry
        for entry in parsed.entries
        if str(entry.get("ENTRYTYPE", "")).lower() != "xdata"
    ]
    diagnostics = [dict(d) for d in parsed.diagnostics]
    for diag in diagnostics:
        if "file" in diag:
            diag["file"] = filename
    for entry in entries:
        entry["_source_file"] = filename
    if not entries and not diagnostics:
        diagnostics.append(_diag("NO_ENTRIES", "No BibTeX entries found in input"))
    return {
        "filename": filename,
        "format": "bib",
        "entries": entries,
        "diagnostics": diagnostics,
        "tex_files": [],
        "selected_main": "",
        "extraction_review_required": any(e.get("_extraction_review") for e in entries),
        "raw_bib": text,
    }


def _preview_bbl_text(text: str, filename: str) -> dict[str, Any]:
    from citesieve.project.bbl import inspect_bbl

    parsed = inspect_bbl(text, is_text=True, source_file=filename)
    entries = list(parsed.entries)
    diagnostics = [dict(d) for d in parsed.diagnostics]
    for entry in entries:
        entry["_source_file"] = filename
    return {
        "filename": filename,
        "format": "bbl",
        "entries": entries,
        "diagnostics": diagnostics,
        "tex_files": [],
        "selected_main": "",
        "extraction_review_required": any(entry.get("_extraction_review") for entry in entries),
        "raw_bib": None,
    }


def _preview_tex_text(text: str, filename: str) -> dict[str, Any]:
    from citesieve.project.bbl import inspect_bbl, omit_ambiguous_bbl_contexts

    entries: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    # Check for inline \bibitem entries via native .bbl parser
    if "\\bibitem" in text or "\\begin{thebibliography}" in text:
        parsed = inspect_bbl(text, is_text=True, source_file=filename)
        entries = list(parsed.entries)
        if entries:
            diagnostics.extend(parsed.diagnostics)
        for entry in entries:
            entry["_source_file"] = filename
    if not entries:
        cited = extract_cited_keys(text, file=filename)
        diagnostics.append(
            _diag(
                "MISSING_BIB",
                f"Standalone .tex file contains {len(cited)} cited keys but no .bib file; upload a .zip project or .bib file",
                "error",
            )
        )
    from citesieve.project.claims import extract_citation_contexts_from_tex

    return {
        "filename": filename,
        "format": "tex",
        "entries": entries,
        "diagnostics": diagnostics,
        "tex_files": [filename],
        "selected_main": filename,
        "extraction_review_required": any(entry.get("_extraction_review") for entry in entries),
        "raw_bib": None,
        "citation_contexts": omit_ambiguous_bbl_contexts(
            entries, extract_citation_contexts_from_tex(text, file=filename)
        ),
    }


def preview_input(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse uploaded or pasted input (.zip, .bib, .bbl, .tex, .pdf, .txt, arxiv_id, openreview_id, or pdf_url).

    Returns the locked preview schema defined in docs/architecture.md Section 5.
    """
    if not isinstance(payload, dict):
        raise ValueError("Preview payload must be a JSON object")

    payload_grobid_url = str(payload.get("grobid_url") or "").strip()
    env_grobid_url = str(os.environ.get("CITESIEVE_GROBID_URL") or "").strip()
    grobid_url = payload_grobid_url or env_grobid_url
    allow_private = bool(payload.get("allow_private_provider", False))
    # Server-configured CITESIEVE_GROBID_URL is trusted; request-supplied grobid_url obeys allow_private_provider.
    grobid_allow_private = allow_private if payload_grobid_url else True

    arxiv_spec = payload.get("arxiv_id")
    if isinstance(arxiv_spec, str) and arxiv_spec.strip():
        from citesieve.project.arxiv_source import fetch_arxiv_paper

        return fetch_arxiv_paper(
            arxiv_spec.strip(),
            grobid_url=grobid_url,
            allow_private_provider=grobid_allow_private,
        )

    openreview_spec = payload.get("openreview_id")
    if isinstance(openreview_spec, str) and openreview_spec.strip():
        from citesieve.project.remote_sources import fetch_openreview_paper

        return fetch_openreview_paper(
            openreview_spec.strip(),
            grobid_url=grobid_url,
            allow_private_provider=grobid_allow_private,
        )

    pdf_url_spec = payload.get("pdf_url")
    if isinstance(pdf_url_spec, str) and pdf_url_spec.strip():
        from citesieve.project.remote_sources import fetch_pdf_url_paper

        return fetch_pdf_url_paper(
            pdf_url_spec.strip(),
            grobid_url=grobid_url,
            allow_private_provider=grobid_allow_private,
        )

    filename = Path(str(payload.get("filename") or "references.txt")).name
    fmt_hint = str(payload.get("format") or "").strip().lower()
    suffix = Path(filename).suffix.lower()
    b64_data = payload.get("content_base64") or payload.get("file_base64") or ""
    raw_content = payload.get("content")
    if raw_content is None:
        raw_content = payload.get("text", "")
    main_tex = str(payload.get("main_tex") or "").strip()
    provider = payload.get("provider") or {}

    if b64_data:
        if not isinstance(b64_data, str):
            raise ValueError("content_base64 must be a string")
        raw_bytes = _decode_base64_payload(b64_data)
        if fmt_hint == "zip" or suffix == ".zip":
            return _preview_zip(raw_bytes, filename, main_tex)
        if fmt_hint == "pdf" or suffix == ".pdf":
            grobid_fallback_note: dict[str, Any] | None = None
            if grobid_url:
                from citesieve.project.grobid import extract_references_grobid

                try:
                    grobid_entries = extract_references_grobid(
                        raw_bytes,
                        grobid_url,
                        filename=filename,
                        allow_private_provider=grobid_allow_private,
                    )
                    for entry in grobid_entries:
                        entry["_source_file"] = filename
                    if any(
                        entry.get("_raw_reference") and not entry.get("_source_page")
                        for entry in grobid_entries
                    ):
                        try:
                            _, pages, _ = _extract_pdf_references(raw_bytes)
                        except ValueError:
                            # Structured extraction also works without local PDF text.
                            pass
                        else:
                            _locate_pdf_references(grobid_entries, pages)
                    return {
                        "filename": filename,
                        "format": "pdf",
                        "source_format": "grobid",
                        "entries": grobid_entries,
                        "diagnostics": [],
                        "tex_files": [],
                        "selected_main": "",
                        "extraction_review_required": any(
                            entry.get("_extraction_review") for entry in grobid_entries
                        ),
                        "raw_bib": None,
                    }
                except RuntimeError as exc:
                    grobid_fallback_note = _diag(
                        "GROBID_FALLBACK",
                        f"GROBID unavailable ({exc}); fell back to static PDF extraction",
                        "warning",
                    )
            text, pages, notes = _extract_pdf_references(raw_bytes)
            if grobid_fallback_note is not None:
                notes.insert(0, grobid_fallback_note)
            blocks = split_references(text) if text else []
            if provider and isinstance(provider, dict) and provider.get("enabled") and blocks:
                entries, llm_notes = llm_extract_references(
                    blocks, provider, allow_private_provider=allow_private
                )
                notes.extend(llm_notes)
            else:
                entries = [_pdf_fields(raw, i + 1) for i, raw in enumerate(blocks)]
            entries = _filter_pdf_entries(entries, notes)
            _locate_pdf_references(entries, pages)
            for entry in entries:
                entry["_source_file"] = filename
                entry.setdefault("_source_page", None)
            return {
                "filename": filename,
                "format": "pdf",
                "entries": entries,
                "diagnostics": notes,
                "tex_files": [],
                "selected_main": "",
                "extraction_review_required": True,
                "raw_bib": None,
            }
        text = raw_bytes.decode("utf-8", errors="replace").lstrip("\ufeff")
    else:
        if not isinstance(raw_content, str):
            raise ValueError("content must be a string")
        text = raw_content.lstrip("\ufeff")

    is_structured_bbl = (
        fmt_hint == "bbl"
        or suffix == ".bbl"
        or (
            fmt_hint not in {"bib", "tex", "txt"}
            and (
                "\\begin{thebibliography}" in text
                or "\\endentry" in text
                or bool(_BIBITEM_RE.search(text))
            )
        )
    )
    is_structured_bib = (
        fmt_hint == "bib"
        or suffix == ".bib"
        or (
            fmt_hint not in {"bbl", "tex", "txt"}
            and not is_structured_bbl
            and bool(_BIBTEX_SNIPPET_RE.search(text))
        )
    )

    text_limit = 500_000 if (is_structured_bib or is_structured_bbl) else MAX_TEXT_CHARS
    if len(text) > text_limit:
        raise ValueError(f"Input text exceeds {text_limit} characters")

    if is_structured_bbl:
        return _preview_bbl_text(text, filename)

    if is_structured_bib:
        return _preview_bib_text(text, filename)

    if fmt_hint == "tex" or suffix == ".tex":
        return _preview_tex_text(text, filename)

    # Plain reference text
    blocks = split_references(text)
    if len(blocks) > 300:
        raise ValueError("At most 300 references can be previewed at once")
    notes: list[dict[str, Any]] = []
    if provider and isinstance(provider, dict) and provider.get("enabled") and blocks:
        entries, llm_notes = llm_extract_references(
            blocks, provider, allow_private_provider=allow_private
        )
        notes.extend(llm_notes)
    else:
        entries = [literal_fields(raw, i + 1) for i, raw in enumerate(blocks)]

    for entry in entries:
        entry["_source_file"] = filename
    if entries:
        notes.append(
            _diag(
                "EXTRACTION_REVIEW",
                "Unstructured text references extracted; review fields before auditing",
                "warning",
            )
        )
    else:
        notes.append(_diag("NO_ENTRIES", "No references detected in input"))

    return {
        "filename": filename,
        "format": "txt",
        "entries": entries,
        "diagnostics": notes,
        "tex_files": [],
        "selected_main": "",
        "extraction_review_required": bool(entries),
        "raw_bib": None,
    }


__all__ = [
    "MAX_PROJECT_BYTES",
    "MAX_REQUEST_BYTES",
    "extract_project_zip",
    "literal_fields",
    "llm_extract_references",
    "preview_input",
    "split_references",
]
