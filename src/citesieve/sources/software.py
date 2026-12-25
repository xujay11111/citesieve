"""Explicit software citations from bounded GitHub files and release context.

Preserves hardened YAML CFF parsing (anti-bomb node/depth/alias/merge/duplicate-key guards),
Git blob SHA-1 verification, and optional ``GITHUB_TOKEN`` Bearer authentication.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from collections.abc import Callable
from datetime import date
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

import yaml
from bibtexparser.bparser import BibTexParser
from bibtexparser.latexenc import latex_to_unicode

from citesieve.models import SourceRecord
from citesieve.sources._text import (
    clean_text,
    github_repository,
    normalize_doi,
    normalize_title,
    split_authors,
)
from citesieve.sources.http import ApiRequestError, SourceNotFound, fetch_text_with_url
from citesieve.sources.runtime import (
    cache_get_entry,
    cache_set,
    cache_set_not_found,
    current_runtime,
)

MAX_FILE_BYTES = 200_000
MAX_RECORDS = 20
_MAX_CFF_NODES = 10_000
_MAX_CFF_NESTING = 40


def _year(value: Any) -> str:
    cleaned = clean_text(value)
    return cleaned if re.fullmatch(r"[1-9]\d{3}", cleaned) else ""


def _iso_date(value: Any) -> str | None:
    cleaned = clean_text(value)
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
            return date.fromisoformat(cleaned).isoformat()
    except ValueError:
        pass
    return None


class _CffLoader(yaml.BaseLoader):
    """Hardened YAML loader: string scalars only, no aliases, merge keys, duplicates, or bombs."""

    def __init__(self, stream: Any) -> None:
        super().__init__(stream)
        self.nodes_seen = 0
        self.nesting = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        self.nodes_seen += 1
        self.nesting += 1
        try:
            if (
                self.check_event(yaml.AliasEvent)
                or self.nodes_seen > _MAX_CFF_NODES
                or self.nesting > _MAX_CFF_NESTING
            ):
                raise ValueError("CFF aliases or excessive nesting/size are not supported")
            return super().compose_node(parent, index)
        finally:
            self.nesting -= 1

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result or key == "<<":
                raise ValueError("CFF duplicate, merged, or non-string mapping keys are rejected")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _build_record(
    *,
    title: str,
    authors: list[str],
    year: str,
    repository: str,
    url: str,
    route: str,
    role: str = "software",
    doi: str = "",
    venue: str = "",
    entry_type: str = "software",
    software_version: str = "",
    publication_dates: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged_extra: dict[str, Any] = {
        "repository_url": f"https://github.com/{repository}",
        "citation_role": role,
        "field_provenance": [],
    }
    if extra:
        merged_extra.update(extra)
    return SourceRecord(
        source="github_citation",
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        venue=venue,
        url=url,
        entry_type=entry_type,
        software_version=software_version,
        metadata_route=route,
        publication_dates=publication_dates or {},
        extra=merged_extra,
    ).to_dict()


def parse_cff(text: str, *, repository: str, url: str) -> list[dict[str, Any]]:
    """Parse a CITATION.cff 1.2.0 file using the hardened ``_CffLoader``."""
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError("CFF file exceeds the extraction limit")
    try:
        raw = yaml.load(text, Loader=_CffLoader)
    except yaml.YAMLError as exc:
        raise ValueError("Invalid CFF YAML") from exc
    if not isinstance(raw, dict) or raw.get("cff-version") != "1.2.0":
        raise ValueError("Only CFF 1.2.0 metadata is supported")

    records: list[dict[str, Any]] = []
    for role, item in [("software", raw), ("preferred_work", raw.get("preferred-citation"))]:
        if not isinstance(item, dict) or not clean_text(item.get("title")):
            continue
        people = item.get("authors", [])
        if not isinstance(people, list) or len(people) > 1000:
            raise ValueError("Invalid CFF author list")
        authors: list[str] = []
        author_names: list[dict[str, str]] = []
        for person in people:
            if not isinstance(person, dict):
                continue
            given = clean_text(person.get("given-names"))
            family = clean_text(person.get("family-names"))
            entity = clean_text(person.get("name"))
            display = entity or clean_text(f"{given} {family}")
            if display:
                authors.append(display)
                author_names.append({"given": given, "family": family})

        released = _iso_date(item.get("date-released"))
        published = _iso_date(item.get("date-published")) if role != "software" else None
        declared_year = _year(item.get("year")) if role != "software" else ""
        year = (
            released[:4]
            if released
            else (published[:4] if published else declared_year)
        )

        pub_dates: dict[str, str] = {}
        if released:
            pub_dates["released"] = released
        if published:
            pub_dates["published"] = published

        conflicts: list[str] = []
        claimed_repo = clean_text(item.get("repository-code"))
        if claimed_repo and github_repository(claimed_repo) != repository:
            conflicts.append("page_identity")

        date_years = {d[:4] for d in (released, published) if d}
        if declared_year:
            date_years.add(declared_year)
        if len(date_years) > 1:
            conflicts.append("year")
            year = ""

        cff_type = clean_text(item.get("type")) or ("software" if role == "software" else "")
        effective_role = "related_work" if (role == "software" and cff_type != "software") else role
        raw_doi = normalize_doi(clean_text(item.get("doi")))
        doi = raw_doi if re.fullmatch(r"10\.\d{4,9}/\S+", raw_doi, re.I) else ""

        provenance: list[dict[str, Any]] = []
        for field_name, literal in [
            ("title", item.get("title")),
            ("authors", people),
            (
                "year",
                {k: item[k] for k in ("date-released", "date-published", "year") if k in item},
            ),
            ("software_version", item.get("version")),
        ]:
            if literal:
                provenance.append(
                    {
                        "field": field_name,
                        "url": url,
                        "method": f"CFF {role}",
                        "source_value": literal,
                    }
                )

        extra: dict[str, Any] = {
            "author_names": author_names,
            "cff_type": cff_type,
            "field_provenance": provenance,
        }
        if conflicts:
            extra["metadata_conflicts"] = sorted(set(conflicts))

        entry_type = "software" if cff_type == "software" else ("article" if cff_type == "article" else "misc")
        records.append(
            _build_record(
                title=clean_text(item["title"]),
                authors=authors,
                year=year,
                repository=repository,
                url=url,
                route="citation_cff",
                role=effective_role,
                doi=doi,
                entry_type=entry_type,
                software_version=clean_text(item.get("version")),
                publication_dates=pub_dates,
                extra=extra,
            )
        )
    return records


def parse_bibtex(
    text: str,
    *,
    repository: str,
    url: str,
    route: str = "citation_bibtex",
) -> list[dict[str, Any]]:
    """Parse explicit BibTeX citation records from a repository file or README fence."""
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError("BibTeX file exceeds the extraction limit")
    parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
    entries = parser.parse(text).entries
    if len(entries) > MAX_RECORDS:
        raise ValueError("Too many software citation records")

    records: list[dict[str, Any]] = []
    for entry in entries:
        raw_title = str(entry.get("title") or "")
        title = clean_text(latex_to_unicode(raw_title).replace("{", "").replace("}", ""))
        if not title:
            continue
        authors = [
            clean_text(latex_to_unicode(name).strip("{} "))
            for name in split_authors(str(entry.get("author") or ""))
            if clean_text(name)
        ]
        claimed_url = str(entry.get("url") or "")
        entry_type = str(entry.get("ENTRYTYPE") or "misc").lower()
        role = "software" if github_repository(claimed_url) == repository else "recommended_work"
        if (
            not claimed_url
            and entry_type in {"misc", "software"}
            and not entry.get("doi")
            and not entry.get("eprint")
        ):
            role = "software"

        year = _year(entry.get("year"))
        pub_dates = {"bibtex_year": year} if year else {}
        provenance = [
            {"field": field_name, "source_value": val, "url": url, "method": route}
            for field_name, val in [
                ("title", entry.get("title")),
                ("authors", entry.get("author")),
                ("year", entry.get("year")),
                ("software_version", entry.get("version")),
            ]
            if val
        ]
        extra: dict[str, Any] = {
            "literal_year": str(entry.get("year") or ""),
            "bibliographic_entry_id": entry.get("ID"),
            "bibliographic_type": entry_type,
            "cited_url": claimed_url,
            "field_provenance": provenance,
        }
        if entry.get("eprint"):
            extra["eprint"] = str(entry["eprint"])
            extra["archiveprefix"] = str(entry.get("archiveprefix") or "arXiv")

        records.append(
            _build_record(
                title=title,
                authors=authors,
                year=year,
                repository=repository,
                url=url,
                route=route,
                role=role,
                doi=normalize_doi(str(entry.get("doi") or "")),
                venue=clean_text(str(entry.get("journal") or entry.get("booktitle") or "")),
                entry_type=entry_type,
                software_version=clean_text(entry.get("version")),
                publication_dates=pub_dates,
                extra=extra,
            )
        )
    return records


def readme_citations(text: str, *, repository: str, url: str) -> list[dict[str, Any]]:
    """Extract only fenced BibTeX inside explicit citation sections/instructions."""
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError("README exceeds the extraction limit")
    cleaned = re.sub(r"<!--.*?(?:-->|$)", "", text, flags=re.S)
    records: list[dict[str, Any]] = []
    in_citation_section = False
    pending = ""
    lines = cleaned.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r"^#{1,6}\s", line):
            in_citation_section = bool(
                re.search(r"\b(citation|citations|citing|cite|references?)\b", line, re.I)
            )
        pending = (pending + "\n" + line)[-800:]
        fence = re.match(r"^\s*(`{3,}|~{3,})\s*([\w-]*)\s*$", line)
        if fence:
            marker, language = fence.groups()
            instructed = in_citation_section or bool(
                re.search(r"\b(?:please cite|cite (?:it|us|this)|citing them|citation)\b", pending, re.I)
            )
            block: list[str] = []
            i += 1
            close_pat = re.compile(rf"^\s*{re.escape(marker[0])}{{{len(marker)},}}\s*$")
            while i < len(lines) and not close_pat.fullmatch(lines[i]):
                block.append(lines[i])
                i += 1
            if i < len(lines) and instructed and language.casefold() in {"", "bib", "bibtex", "latex"}:
                records.extend(
                    parse_bibtex(
                        "\n".join(block),
                        repository=repository,
                        url=url,
                        route="readme_citation_bibtex",
                    )
                )
            pending = ""
        i += 1
    if len(records) > MAX_RECORDS:
        raise ValueError("Too many README citations")
    return records


def _github_headers() -> dict[str, str]:
    headers: dict[str, str] = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    rt = current_runtime()
    token = (
        rt.credential_for("api.github.com")
        if rt is not None
        else os.environ.get("GITHUB_TOKEN", "").strip()
    )
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_json(repository: str, route: str, params: dict[str, Any] | None = None) -> Any:
    endpoint = f"https://api.github.com/repos/{repository}/{route}"
    if params:
        endpoint = f"{endpoint}?{urlencode(params)}"
    cache_id = f"software-github-json-v1:{endpoint}"
    cache_status, cached_value = cache_get_entry(cache_id)
    if cache_status == "ok":
        return cached_value
    if cache_status == "not_found":
        return None
    try:
        text, final_url = fetch_text_with_url(endpoint, headers=_github_headers())
    except SourceNotFound:
        cache_set_not_found(cache_id)
        return None
    parsed = urlsplit(final_url)
    requested = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or parsed.netloc.casefold() != "api.github.com"
        or parsed.path.casefold() != requested.path.casefold()
        or parsed.query != requested.query
    ):
        raise ApiRequestError("GitHub API returned a different repository/resource identity")
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ApiRequestError("GitHub did not return JSON metadata") from exc
    cache_set(cache_id, value)
    return value


def _fetch_verified_blob(
    repository: str,
    route: str,
    expected_path: str,
    version: str = "",
) -> tuple[str, str, str] | None:
    """Fetch a GitHub content file and verify its Git blob SHA-1 integrity."""
    value = _github_json(repository, route, {"ref": version} if version else None)
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("type") != "file" or value.get("encoding") != "base64":
        raise ValueError("Invalid GitHub citation file response")
    size = value.get("size")
    content = value.get("content")
    path = value.get("path")
    sha = value.get("sha")
    if (
        not isinstance(size, int)
        or isinstance(size, bool)
        or not 0 <= size <= MAX_FILE_BYTES
        or not isinstance(content, str)
        or len(content) > 2 * MAX_FILE_BYTES
        or not isinstance(path, str)
        or not isinstance(sha, str)
        or not re.fullmatch(r"[0-9a-f]{40}", sha)
    ):
        raise ValueError("Invalid or oversized GitHub citation file")
    if (expected_path and path != expected_path) or (
        not expected_path and not re.fullmatch(r"README(?:\.[A-Za-z]+)?", path, re.I)
    ):
        raise ValueError("GitHub returned a different citation file path")

    link = str(value.get("html_url") or "")
    parsed = urlsplit(link)
    blob_prefix = f"/{repository}/blob/"
    if (
        parsed.scheme != "https"
        or parsed.netloc.casefold() != "github.com"
        or not parsed.path.casefold().startswith(blob_prefix)
        or not unquote(parsed.path).endswith(f"/{path}")
        or (version and unquote(parsed.path[len(blob_prefix):]) != f"{version}/{path}")
    ):
        raise ValueError("GitHub citation file URL belongs to a different source/ref")

    raw = base64.b64decode("".join(content.split()), validate=True)
    blob_header = b"blob " + str(size).encode("ascii") + b"\0"
    if len(raw) != size or hashlib.sha1(blob_header + raw).hexdigest() != sha:
        raise ValueError("GitHub citation file content/hash mismatch")
    return raw.decode("utf-8"), link, sha


def repository_records_with_trace(
    url: str,
    *,
    cancelled: Callable[[], bool] | None = None,
    version: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch bounded citation files and release context from a GitHub repository root."""
    is_cancelled = cancelled if cancelled is not None else (lambda: False)
    repository = github_repository(url)
    if not repository:
        raise ValueError("An explicit GitHub repository root is required")
    if not isinstance(version, str) or len(version) > 200 or any(c in version for c in "\r\n\0"):
        raise ValueError("Invalid software version/ref")

    records: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []

    sources_plan: list[tuple[str, str, Callable[..., list[dict[str, Any]]]]] = [
        ("contents/CITATION.cff", "CITATION.cff", parse_cff),
        ("contents/CITATION.bib", "CITATION.bib", parse_bibtex),
        ("readme", "", readme_citations),
    ]
    for route, expected_path, parser in sources_plan:
        if is_cancelled():
            return records[:MAX_RECORDS], trace
        name = "github_" + (expected_path or "readme")
        try:
            fetched = _fetch_verified_blob(repository, route, expected_path, version)
            if fetched is None:
                trace.append(
                    {
                        "source": name,
                        "outcome": "no_match",
                        "reason": "Citation file not present at requested ref",
                    }
                )
                continue
            text, file_url, sha = fetched
            found = parser(text, repository=repository, url=file_url)
            doc_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
            for record in found:
                record["citation_document_sha256"] = doc_sha256
                record["git_blob_sha"] = sha
                record["retrieved_ref"] = version or "default_branch"
                record["metadata_url"] = file_url
                for proof in record.get("field_provenance", []):
                    if isinstance(proof, dict):
                        proof["git_blob_sha"] = sha
            records.extend(found)
            trace.append(
                {
                    "source": name,
                    "outcome": "found" if found else "no_citation_metadata",
                    "url": file_url,
                    "record_count": len(found),
                }
            )
        except (ApiRequestError, ValueError, TypeError, KeyError, UnicodeError) as exc:
            trace.append({"source": name, "outcome": "failed", "reason": str(exc)[:300]})

    releases: list[dict[str, Any]] = []
    if not is_cancelled():
        try:
            raw_releases = _github_json(repository, "releases", {"per_page": 5})
            if raw_releases is not None:
                if not isinstance(raw_releases, list) or len(raw_releases) > 5:
                    raise ValueError("Invalid bounded GitHub release listing")
                prefix = f"/{repository}/releases/tag/"
                for rel in raw_releases:
                    if not isinstance(rel, dict) or rel.get("draft") is not False:
                        continue
                    link = str(rel.get("html_url") or "")
                    tag = clean_text(rel.get("tag_name"))
                    parsed = urlsplit(link)
                    if (
                        not tag
                        or parsed.scheme != "https"
                        or parsed.netloc.casefold() != "github.com"
                        or not parsed.path.casefold().startswith(prefix)
                        or unquote(parsed.path[len(prefix):]) != tag
                    ):
                        continue
                    published = rel.get("published_at")
                    if not isinstance(published, str) or not _iso_date(published[:10]):
                        continue
                    releases.append(
                        {
                            "tag": tag,
                            "published_at": published,
                            "url": link,
                            "prerelease": rel.get("prerelease"),
                            "scope": "release_context_only_not_bibliography_year",
                        }
                    )
            trace.append(
                {
                    "source": "github_releases",
                    "outcome": "context_only",
                    "release_count": len(releases),
                    "releases": releases,
                    "reason": "Release dates are kept per tag; not merged into citation author/year",
                }
            )
        except (ApiRequestError, ValueError, TypeError) as exc:
            trace.append({"source": "github_releases", "outcome": "failed", "reason": str(exc)[:300]})

    for record in records:
        record["repository_releases"] = releases

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in records:
        if record.get("citation_role") == "software":
            ver = str(record.get("software_version") or "").lstrip("vV")
            groups.setdefault((normalize_title(record["title"]), ver), []).append(record)
    for group in groups.values():
        conflicts = {
            field_name
            for field_name in ("authors", "year", "doi")
            if len({json.dumps(r[field_name], ensure_ascii=False) for r in group if r.get(field_name)}) > 1
        }
        if conflicts:
            for record in group:
                existing = set(record.get("metadata_conflicts") or [])
                record["metadata_conflicts"] = sorted(existing | conflicts)

    return records[:MAX_RECORDS], trace


def repository_records(
    url: str,
    *,
    cancelled: Callable[[], bool] | None = None,
    version: str = "",
) -> list[dict[str, Any]]:
    """Fetch bounded, SHA-1-verified software citation records from a GitHub repository root."""
    records, _trace = repository_records_with_trace(url, cancelled=cancelled, version=version)
    return records
