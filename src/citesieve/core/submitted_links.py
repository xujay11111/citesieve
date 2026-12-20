"""Locate explicitly submitted HTTPS links for manual review, without fetching them."""

from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import unquote, urlsplit

_FIELDS = ("note", "howpublished")
_URL_TOKEN = re.compile(r"(?<![\w./:@%+-])(?:URL:\s*)?(https://\S+)", re.I)
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.I | re.ASCII)
_TLD = re.compile(r"(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})", re.I | re.ASCII)
_AUTHORITY = re.compile(r"[a-z0-9.-]+(?::[0-9]{1,5})?", re.I | re.ASCII)
_NONPUBLIC_SUFFIXES = {
    "localhost", "local", "localdomain", "lan", "home", "internal", "intranet",
    "private", "corp", "test", "invalid", "example", "onion", "arpa",
}
_DANGEROUS = frozenset("<>\"'\\|{}[]" + chr(96))


def _unsafe_characters(text: str, *, allow_space: bool = False) -> bool:
    return any(
        character in _DANGEROUS
        or unicodedata.category(character).startswith("C")
        or (character.isspace() and not (allow_space and character == " "))
        for character in text
    )


def safe_submitted_url(value: Any) -> str:
    """Accept only explicit HTTPS URLs with a syntactically public domain."""
    if not isinstance(value, str) or not value or _unsafe_characters(value):
        return ""
    if re.search(r"%(?![0-9a-fA-F]{2})", value):
        return ""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        port = parsed.port
        decoded = unquote(value, errors="strict")
    except (ValueError, UnicodeDecodeError):
        return ""
    if _unsafe_characters(decoded, allow_space=True):
        return ""
    if parsed.scheme != "https" or not _AUTHORITY.fullmatch(parsed.netloc):
        return ""
    if parsed.username is not None or parsed.password is not None or port == 0:
        return ""

    labels = host.split(".")
    if (
        len(host) > 253 or len(labels) < 2
        or not all(_LABEL.fullmatch(label) for label in labels)
        or not _TLD.fullmatch(labels[-1])
        or labels[-1].lower() in _NONPUBLIC_SUFFIXES
    ):
        return ""
    return value


_GITHUB_RESERVED = {
    "about", "account", "apps", "collections", "contact", "customer-stories", "events",
    "explore", "features", "issues", "join", "login", "marketplace", "new", "notifications",
    "orgs", "organizations", "pricing", "pulls", "search", "security", "settings",
    "site", "sponsors", "topics", "trending", "users",
}
_HF_RESERVED = {
    "api", "blog", "collections", "datasets", "docs", "enterprise", "inference", "join",
    "learn", "login", "models", "organizations", "papers", "pricing", "security", "settings",
    "spaces", "tasks", "users",
}
_GITHUB_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
_REPO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
_REVISION = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")
_COMMIT = re.compile(r"[a-fA-F0-9]{7,64}")
_CVE = re.compile(r"CVE-(?:19|20)\d{2}-\d{4,}", re.I)


def _valid_revision(value: str) -> bool:
    return bool(_REVISION.fullmatch(value) and ".." not in value and all(
        part not in {".", ".."} and not part.endswith(".lock")
        for part in value.split("/")
    ))


def _github_resource(parts: list[str]) -> dict[str, str]:
    if len(parts) < 2:
        return {}
    owner, repo, *tail = parts
    repo = repo.removesuffix(".git")
    if (
        not _GITHUB_OWNER.fullmatch(owner)
        or "--" in owner
        or owner.lower() in _GITHUB_RESERVED
        or not _REPO_NAME.fullmatch(repo)
        or ".." in repo
    ):
        return {}
    resource = {"kind": "github_repository", "identifier": f"{owner}/{repo}"}
    if not tail or tail in (["releases"], ["releases", "latest"], ["tags"]):
        return resource
    if len(tail) >= 3 and tail[:2] == ["releases", "tag"]:
        tag = "/".join(tail[2:])
        if _valid_revision(tag):
            return {**resource, "revision_kind": "tag", "revision": tag}
    elif len(tail) == 2 and tail[0] == "commit" and _COMMIT.fullmatch(tail[1]):
        return {**resource, "revision_kind": "commit", "revision": tail[1]}
    elif len(tail) >= 2 and tail[0] == "tree" and _valid_revision(tail[1]):
        # A longer branch/folder path is ambiguous without visiting GitHub.
        if len(tail) == 2:
            return {**resource, "revision_kind": "ref", "revision": tail[1]}
        return resource
    elif len(tail) >= 3 and tail[0] == "blob" and _valid_revision(tail[1]):
        # Only an explicitly full hash avoids branch/path ambiguity here.
        if len(tail[1]) in {40, 64} and _COMMIT.fullmatch(tail[1]):
            return {**resource, "revision_kind": "commit", "revision": tail[1]}
        return resource
    return {}


def _huggingface_resource(parts: list[str]) -> dict[str, str]:
    dataset = parts[:1] == ["datasets"]
    if dataset:
        parts = parts[1:]
    if len(parts) < 2:
        return {}
    owner, repo, *tail = parts
    if (
        (not dataset and owner.lower() in _HF_RESERVED)
        or not all(
            _REPO_NAME.fullmatch(name) and len(name) <= 96
            and ".." not in name and "--" not in name and not name.endswith((".", "-"))
            for name in (owner, repo)
        )
    ):
        return {}
    resource = {
        "kind": "huggingface_dataset" if dataset else "huggingface_model",
        "identifier": f"{owner}/{repo}",
    }
    if not tail or tail == ["revisions"]:
        return resource
    if len(tail) == 2 and tail[0] == "commit" and _COMMIT.fullmatch(tail[1]):
        return {**resource, "revision_kind": "commit", "revision": tail[1]}
    if (
        (len(tail) == 2 and tail[0] == "tree")
        or (len(tail) >= 3 and tail[0] in {"blob", "resolve"})
    ) and _valid_revision(tail[1]):
        return {**resource, "revision_kind": "ref", "revision": tail[1]}
    return {}


def submitted_resource(url: Any, fields: dict[str, Any]) -> dict[str, str]:
    """Describe an explicit resource identifier and revision from a submitted URL.

    Repository paths are syntax-level evidence only; no resource existence,
    ownership, release or version has been confirmed.
    """
    if not safe_submitted_url(url):
        return {}
    parsed = urlsplit(url)
    if parsed.port not in (None, 443) or parsed.query:
        return {}
    parts = [unquote(part) for part in parsed.path.removeprefix("/").removesuffix("/").split("/")]
    if any(segment in {"", ".", ".."} for part in parts for segment in part.split("/")):
        return {}
    if parsed.hostname in {"github.com", "www.github.com"}:
        resource = _github_resource(parts)
    elif parsed.hostname in {"huggingface.co", "www.huggingface.co"}:
        resource = _huggingface_resource(parts)
    elif (
        parsed.hostname == "nvd.nist.gov"
        and len(parts) == 3 and parts[:2] == ["vuln", "detail"] and _CVE.fullmatch(parts[2])
    ):
        resource = {"kind": "nvd_cve", "identifier": parts[2].upper()}
    else:
        return {}
    version = fields.get("version")
    if resource and isinstance(version, str) and version.strip() and not any(
        unicodedata.category(character).startswith("C") for character in version
    ):
        resource["declared_version"] = version.strip()
    return resource


def _add_unique(
    links: list[dict[str, Any]], seen: set[tuple], field: str, url: Any, fields: dict[str, Any],
) -> None:
    safe = safe_submitted_url(url)
    if not safe:
        return
    parsed = urlsplit(safe)
    identity = (
        parsed.hostname, parsed.port or 443, parsed.path or "/", parsed.query, parsed.fragment,
    )
    if identity not in seen:
        seen.add(identity)
        link: dict[str, Any] = {"field": field, "url": safe}
        resource = submitted_resource(safe, fields)
        if resource:
            link["resource"] = resource
        links.append(link)


def submitted_links(fields: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract distinct links from explicitly declared note/howpublished text."""
    links: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for field in _FIELDS:
        text = fields.get(field)
        if not isinstance(text, str) or any(unicodedata.category(c).startswith("C") for c in text):
            continue
        for match in _URL_TOKEN.finditer(text):
            url = match[1]
            # Allow explicit textual wrappers and conventional trailing prose
            # punctuation, but never discard dangerous characters within a URL.
            opener = text[match.start(1) - 1] if match.start(1) else ""
            closer = {"(": ")", "<": ">", '"': '"', "'": "'"}.get(opener)
            if closer and url.rstrip(".,;").endswith(closer):
                url = url.rstrip(".,;")[:-1]
            elif text.strip() != url or not safe_submitted_url(url):
                url = url.rstrip(".,;")
            _add_unique(links, seen, field, url, fields)
    return links


def attach_submitted_links(ref: dict[str, Any]) -> None:
    """Attach manual links to an unresolved result, using its declared fields."""
    if ref.get("api_data") or ref.get("status") not in {"NOT_FOUND", "UNVERIFIED"}:
        return
    fields = ref.get("original_fields")
    if not isinstance(fields, dict):
        return
    links = submitted_links(fields)
    if links:
        ref["submitted_links"] = links


def visible_submitted_links(ref: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate report data again and expose links only for unresolved references."""
    if ref.get("api_data") or ref.get("status") not in {"NOT_FOUND", "UNVERIFIED"}:
        return []
    links: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    fields = ref.get("original_fields")
    fields = fields if isinstance(fields, dict) else {}
    records = ref.get("submitted_links")
    if not isinstance(records, list):
        return links
    for record in records:
        if isinstance(record, dict) and record.get("field") in _FIELDS:
            _add_unique(links, seen, record["field"], record.get("url"), fields)
    return links
