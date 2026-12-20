"""Optional GROBID PDF reference extraction (TEI-XML -> BibTeX entries) with SSRF guard."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from typing import Any

from citesieve.core.compare.identifiers import normalize_doi

_TEI_NS = {"tei": "http://www.tei-c.org/ns/1.0"}
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_ARXIV_ID_RE = re.compile(
    r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
    re.I,
)
_MAX_GROBID_RESPONSE_BYTES: int = 16 * 1024 * 1024


def validate_grobid_url(grobid_url: str) -> str:
    """Validate GROBID base URL, blocking cloud metadata / link-local addresses."""
    raw = str(grobid_url or "").strip().rstrip("/")
    if not raw:
        raise ValueError("GROBID URL is empty")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("GROBID URL must be an http:// or https:// URL")
    host = parsed.hostname.strip("[]")
    if host.lower() in {"metadata.google.internal", "metadata"}:
        raise ValueError("Blocked cloud metadata host for GROBID URL")
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        addresses.append(ipaddress.ip_address(host))
    except ValueError:
        try:
            infos = socket.getaddrinfo(
                host,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            for info in infos:
                addr_str = info[4][0].split("%")[0]
                addresses.append(ipaddress.ip_address(addr_str))
        except OSError:
            return raw

    for addr in addresses:
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        if addr.is_link_local or addr.is_unspecified or addr.is_multicast:
            raise ValueError(f"Blocked link-local or reserved GROBID address: {addr}")
    return raw


def _el_text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return " ".join("".join(node.itertext()).split()).strip()


def _parse_author_node(author_el: ET.Element) -> str:
    pers = author_el.find("tei:persName", _TEI_NS)
    if pers is None:
        pers = author_el.find("persName")
    if pers is not None:
        forenames = [
            _el_text(fn)
            for fn in (pers.findall("tei:forename", _TEI_NS) or pers.findall("forename"))
            if _el_text(fn)
        ]
        surname_el = pers.find("tei:surname", _TEI_NS)
        if surname_el is None:
            surname_el = pers.find("surname")
        surname = _el_text(surname_el)
        full = " ".join([*forenames, surname]).strip()
        if full:
            return full
    org = author_el.find("tei:orgName", _TEI_NS)
    if org is None:
        org = author_el.find("orgName")
    if org is not None:
        org_txt = _el_text(org)
        if org_txt:
            return "{" + org_txt + "}"
    return _el_text(author_el)


def _find_all(parent: ET.Element, tag: str) -> list[ET.Element]:
    found = parent.findall(f"tei:{tag}", _TEI_NS)
    return found if found else parent.findall(tag)


def _find_one(parent: ET.Element, tag: str) -> ET.Element | None:
    el = parent.find(f"tei:{tag}", _TEI_NS)
    return el if el is not None else parent.find(tag)


def parse_grobid_tei_xml(tei_xml: str, *, source_file: str = "") -> list[dict[str, Any]]:
    """Parse GROBID TEI-XML (<biblStruct>) into clean BibTeX-compatible entry dicts."""
    if not tei_xml or not tei_xml.strip():
        return []
    if "<!DOCTYPE" in tei_xml.upper() or "<!ENTITY" in tei_xml.upper():
        raise ValueError("Refusing XML payload containing DOCTYPE/ENTITY declarations")
    try:
        root = ET.fromstring(tei_xml)
    except ET.ParseError as exc:
        raise RuntimeError(f"Failed to parse GROBID TEI-XML: {exc}") from exc

    structs = root.findall(".//tei:biblStruct", _TEI_NS)
    if not structs:
        structs = root.findall(".//biblStruct")

    entries: list[dict[str, Any]] = []
    for idx, bibl in enumerate(structs, 1):
        xml_id = bibl.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or bibl.attrib.get("id") or ""
        analytic = _find_one(bibl, "analytic")
        monogr = _find_one(bibl, "monogr")

        # Title
        title = ""
        if analytic is not None:
            for t_el in _find_all(analytic, "title"):
                if t_el.attrib.get("type") == "main" and _el_text(t_el):
                    title = _el_text(t_el)
                    break
            if not title:
                for t_el in _find_all(analytic, "title"):
                    if _el_text(t_el):
                        title = _el_text(t_el)
                        break

        venue = ""
        venue_level = ""
        if monogr is not None:
            for t_el in _find_all(monogr, "title"):
                txt = _el_text(t_el)
                if not txt:
                    continue
                lvl = t_el.attrib.get("level", "")
                if not title:
                    title = txt
                    venue_level = lvl
                elif not venue:
                    venue = txt
                    venue_level = lvl

        # Authors
        authors: list[str] = []
        author_container = analytic if (analytic is not None and _find_all(analytic, "author")) else monogr
        if author_container is not None:
            for a_el in _find_all(author_container, "author"):
                parsed_name = _parse_author_node(a_el)
                if parsed_name:
                    authors.append(parsed_name)

        # Imprint: year, volume, issue, pages, publisher
        year = ""
        volume = ""
        number = ""
        pages = ""
        publisher = ""
        imprint = _find_one(monogr, "imprint") if monogr is not None else None
        if imprint is not None:
            for d_el in _find_all(imprint, "date"):
                when = d_el.attrib.get("when", "") or _el_text(d_el)
                ym = _YEAR_RE.search(when)
                if ym:
                    year = ym.group(1)
                    break
            pub_el = _find_one(imprint, "publisher")
            if pub_el is not None:
                publisher = _el_text(pub_el)
            for scope in _find_all(imprint, "biblScope"):
                unit = scope.attrib.get("unit", "").lower()
                if unit == "volume" and not volume:
                    volume = _el_text(scope)
                elif unit == "issue" and not number:
                    number = _el_text(scope)
                elif unit == "page" and not pages:
                    pg_from = scope.attrib.get("from", "").strip()
                    pg_to = scope.attrib.get("to", "").strip()
                    if pg_from and pg_to:
                        pages = f"{pg_from}--{pg_to}"
                    else:
                        pages = pg_from or _el_text(scope)

        # Identifiers: DOI, arXiv, URL
        doi = ""
        arxiv_id = ""
        url = ""
        for idno in bibl.findall(".//tei:idno", _TEI_NS) or bibl.findall(".//idno"):
            id_type = idno.attrib.get("type", "").lower()
            val = _el_text(idno)
            if not val:
                continue
            if id_type == "doi" and not doi:
                doi = normalize_doi(val)
            elif id_type == "arxiv" and not arxiv_id:
                m = _ARXIV_ID_RE.search(val)
                if m:
                    arxiv_id = m.group(1)
        for ptr in bibl.findall(".//tei:ptr", _TEI_NS) or bibl.findall(".//ptr"):
            target = ptr.attrib.get("target", "").strip()
            if target.startswith(("http://", "https://")) and not url:
                url = target
                if not arxiv_id and "arxiv.org" in target.lower():
                    m = _ARXIV_ID_RE.search(target)
                    if m:
                        arxiv_id = m.group(1)

        if not title and not doi and not arxiv_id and not url:
            continue

        if venue_level == "j" or (venue and not venue_level and analytic is not None):
            entry_type = "article"
            venue_field = "journal"
        elif venue_level == "m" and analytic is not None and venue:
            entry_type = "inproceedings"
            venue_field = "booktitle"
        elif analytic is None and publisher:
            entry_type = "book"
            venue_field = ""
        elif arxiv_id and not venue:
            entry_type = "misc"
            venue_field = ""
        else:
            entry_type = "article"
            venue_field = "journal" if venue else ""

        key = xml_id.strip() if xml_id.strip() else f"grobid-{idx:03d}"
        entry: dict[str, Any] = {
            "ID": key,
            "ENTRYTYPE": entry_type,
            "title": title,
            "_source_file": source_file,
            "_source_format": "grobid",
            "_extraction_review": False,
        }
        raw_reference = next(
            (_el_text(note) for note in _find_all(bibl, "note") if note.get("type") == "raw_reference"),
            "",
        )
        if raw_reference:
            entry["_raw_reference"] = raw_reference
        first_coordinate = bibl.get("coords", "").split(";", 1)[0]
        page = re.fullmatch(r"([1-9][0-9]{0,5}),(?:[^,]+,){3}[^,]+", first_coordinate.strip())
        if page:
            entry["_source_page"] = int(page[1])
        if authors:
            entry["author"] = " and ".join(authors)
        if year:
            entry["year"] = year
        if venue and venue_field:
            entry[venue_field] = venue
        if volume:
            entry["volume"] = volume
        if number:
            entry["number"] = number
        if pages:
            entry["pages"] = pages
        if publisher:
            entry["publisher"] = publisher
        if doi:
            entry["doi"] = doi
        if arxiv_id:
            entry["eprint"] = arxiv_id
            entry["archiveprefix"] = "arXiv"
        if url:
            entry["url"] = url
        entry["_declared_fields"] = {k: v for k, v in entry.items() if not k.startswith("_")}
        entries.append(entry)

    return entries


def extract_references_grobid(
    pdf_bytes: bytes,
    grobid_url: str | None = None,
    *,
    filename: str = "paper.pdf",
    timeout: float = 45.0,
) -> list[dict[str, Any]]:
    """POST PDF bytes to GROBID /api/processReferences and return parsed BibTeX entry dicts.

    Raises RuntimeError if GROBID is unreachable, returns a non-2xx error, or yields no entries.
    """
    resolved_url = str(grobid_url or os.environ.get("CITESIEVE_GROBID_URL") or "").strip()
    if not resolved_url:
        raise RuntimeError("GROBID URL not configured")
    try:
        base = validate_grobid_url(resolved_url)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc

    endpoint = f"{base}/api/processReferences"
    boundary = f"----CiteSieveBoundary{uuid.uuid4().hex}"
    safe_name = re.sub(r'["\r\n\\]', "_", filename or "paper.pdf")
    parts = [
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="consolidateCitations"\r\n\r\n0\r\n'
        ).encode(),
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="includeRawCitations"\r\n\r\n1\r\n'
        ).encode(),
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="input"; filename="{safe_name}"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode(),
        pdf_bytes,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    body = b"".join(parts)

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, hdrs: Any, newurl: str) -> Any:
            validate_grobid_url(newurl)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/xml",
        },
        method="POST",
    )
    handlers: list[Any] = []
    ep_host = (urllib.parse.urlsplit(endpoint).hostname or "").strip("[]").casefold()
    if ep_host in {"127.0.0.1", "localhost", "::1"}:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(_SafeRedirect())
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(_MAX_GROBID_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_GROBID_RESPONSE_BYTES:
                raise RuntimeError("GROBID response exceeded maximum allowed size")
            tei_xml = raw.decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GROBID request failed ({endpoint}): {exc}") from exc

    entries = parse_grobid_tei_xml(tei_xml, source_file=safe_name)
    if not entries:
        raise RuntimeError("GROBID returned zero bibliographic entries")
    return entries


__all__ = [
    "extract_references_grobid",
    "parse_grobid_tei_xml",
    "validate_grobid_url",
]
