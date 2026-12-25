"""Duplicate citation detector across BibTeX entries and verification results."""

from __future__ import annotations

import re
from typing import Any

from rapidfuzz import fuzz

from citesieve.core.compare.identifiers import extract_arxiv_id, normalize_doi
from citesieve.core.compare.title import extract_title_numbers, normalize_title
from citesieve.core.names import (
    east_asian_order_swap,
    given_name_variant,
    normalize_name,
    parse_author,
    same_person,
    split_authors,
    umlaut_name_variant,
)
from citesieve.i18n import normalize_lang

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_VERSION_TOKEN_RE = re.compile(
    r"(?:^|[\s_\-/(\[{])(v\d+(?:\.\d+)*(?:[-.]?(?:alpha|beta|rc|preview|dev)\d*|[a-z])?)(?=$|[\s_\-/.,:;)\]}])",
    re.I,
)
_TITLE_STOPWORDS = frozenset(
    {"a", "an", "the", "of", "in", "on", "to", "for", "and", "or", "with", "by", "from", "at", "via"}
)
_BASIS_PRIORITY: dict[str, int] = {"doi": 0, "arxiv": 1, "title_author": 2}
_PREPRINT_VENUES = frozenset({"arxiv", "arxiv preprint", "corr", "biorxiv", "medrxiv"})

_REASONS: dict[str, dict[str, str]] = {
    "zh": {
        "doi": "多条引用共享相同的 DOI（{detail}），建议合并为规范条目 `{canonical}`。",
        "arxiv": "多条引用共享相同的 arXiv 编号（{detail}），建议合并为规范条目 `{canonical}`。",
        "title_author": "多条引用题名高度一致且年份或第一作者重合，疑似重复引用，建议合并为 `{canonical}`。",
    },
    "en": {
        "doi": "Multiple entries share the identical DOI ({detail}); merge into canonical key `{canonical}`.",
        "arxiv": "Multiple entries share the identical arXiv ID ({detail}); merge into canonical key `{canonical}`.",
        "title_author": "Multiple entries have nearly identical titles with matching year or first author; merge into `{canonical}`.",
    },
}


def _reason(basis: str, lang: str, *, canonical: str, detail: str = "") -> str:
    resolved = normalize_lang(lang)
    template = _REASONS.get(resolved, _REASONS["zh"]).get(basis, "")
    return template.format(canonical=canonical, detail=detail)


def _valid_year(value: Any) -> str:
    text = str(value or "").strip()
    match = re.match(r"^([1-9]\d{3})(?:[-/]|$)", text)
    return match.group(1) if match else ""


def _versionless_arxiv(value: str) -> str:
    return re.sub(r"v\d+$", "", value.strip()).casefold() if value else ""


def _trusted_api_data(result: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {}
    api_data = result.get("api_data")
    if not isinstance(api_data, dict):
        return {}
    checks = result.get("checks") or {}
    title_state = checks.get("title", {}).get("state")
    if title_state == "matched" or (
        result.get("status") in {"OK", "WARNING"} and title_state != "mismatch"
    ):
        return api_data
    return {}


def _is_meaningful_title(norm_title: str) -> bool:
    if not norm_title:
        return False
    if len(_CJK_CHAR_RE.findall(norm_title)) >= 8:
        return True
    meaningful_words = [
        w for w in norm_title.split() if len(w) >= 2 and w not in _TITLE_STOPWORDS
    ]
    return len(meaningful_words) >= 4


def _extract_version_tokens(title: str) -> list[str]:
    """Extract explicit version tokens (e.g. 'v1', 'v3', 'v2.1', 'v1a') in lowercase."""
    if not isinstance(title, str) or not title:
        return []
    cleaned = title.replace("{", "").replace("}", "")
    return [match.group(1).lower() for match in _VERSION_TOKEN_RE.finditer(cleaned)]


def _entry_signals(
    entry: dict[str, Any],
    result: dict[str, Any] | None,
) -> dict[str, Any]:
    api_data = _trusted_api_data(result)
    entry_doi = normalize_doi(str(entry.get("doi") or "")).casefold()
    api_doi = normalize_doi(str(api_data.get("doi") or "")).casefold()
    doi = entry_doi or api_doi

    entry_arxiv = _versionless_arxiv(extract_arxiv_id(entry))
    api_arxiv = _versionless_arxiv(extract_arxiv_id(api_data))
    arxiv = entry_arxiv or api_arxiv

    raw_title = str(entry.get("title") or api_data.get("title") or "").strip()
    unbraced_title = raw_title.replace("{", "").replace("}", "")
    norm_title = normalize_title(raw_title)
    title_numbers = extract_title_numbers(unbraced_title)
    title_versions = _extract_version_tokens(unbraced_title)
    year = (
        _valid_year(entry.get("year"))
        or _valid_year(entry.get("date"))
        or _valid_year(api_data.get("year"))
    )

    declared_authors = [
        name
        for name in split_authors(str(entry.get("author") or ""))
        if name and normalize_name(name) not in {"others", "et al", "等"}
    ]
    if not declared_authors and isinstance(api_data.get("authors"), list):
        declared_authors = [
            str(name).strip()
            for name in api_data["authors"]
            if isinstance(name, str)
            and name.strip()
            and normalize_name(name) not in {"others", "et al", "等"}
        ]
    first_author = declared_authors[0] if declared_authors else ""
    first_family = parse_author(first_author).family if first_author else ""

    return {
        "key": str(entry.get("ID") or ""),
        "entry": entry,
        "result": result,
        "doi": doi,
        "entry_doi": entry_doi,
        "arxiv": arxiv,
        "raw_title": raw_title,
        "norm_title": norm_title,
        "title_numbers": title_numbers,
        "title_versions": title_versions,
        "meaningful": _is_meaningful_title(norm_title),
        "year": year,
        "authors": declared_authors,
        "first_author": first_author,
        "first_family": first_family,
    }


def _canonical_richness(sig: dict[str, Any]) -> tuple[int, int]:
    """Higher score wins as canonical_key; ties favor earlier entries."""
    entry = sig["entry"]
    result = sig["result"] or {}
    score = 0
    if sig["entry_doi"]:
        score += 10 if sig["entry_doi"].startswith("10.48550/arxiv.") else 12
    venue = str(entry.get("journal") or entry.get("booktitle") or "").strip()
    if venue and normalize_title(venue) not in _PREPRINT_VENUES:
        score += 6
    status = str(result.get("status") or "")
    if status == "OK":
        score += 4
    elif status == "WARNING":
        score += 2
    for field in ("title", "author", "year", "pages", "volume", "number", "publisher", "eprint", "url"):
        if str(entry.get(field) or "").strip():
            score += 2
    return (score, 0)


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.basis: dict[int, str] = {}
        self.detail: dict[int, str] = {}

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int, basis: str, detail: str = "") -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            self._upgrade_basis(ra, basis, detail)
            return
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra
        # Merge basis priority from both roots plus the new edge.
        candidates = [(basis, detail)]
        if ra in self.basis:
            candidates.append((self.basis[ra], self.detail.get(ra, "")))
        if rb in self.basis:
            candidates.append((self.basis[rb], self.detail.get(rb, "")))
        best_basis, best_detail = min(candidates, key=lambda item: _BASIS_PRIORITY.get(item[0], 9))
        self.basis[ra] = best_basis
        self.detail[ra] = best_detail

    def _upgrade_basis(self, root: int, basis: str, detail: str) -> None:
        current = self.basis.get(root)
        if current is None or _BASIS_PRIORITY.get(basis, 9) < _BASIS_PRIORITY.get(current, 9):
            self.basis[root] = basis
            self.detail[root] = detail


def _authors_match(left: str, right: str) -> bool:
    return (
        same_person(left, right)
        or east_asian_order_swap(left, right)
        or given_name_variant(left, right)
        or umlaut_name_variant(left, right)
    )


def _authors_or_year_overlap(sig_a: dict[str, Any], sig_b: dict[str, Any]) -> bool:
    authors_a = sig_a.get("authors") or []
    authors_b = sig_b.get("authors") or []
    if authors_a and authors_b:
        return any(_authors_match(left, right) for left in authors_a for right in authors_b)
    return bool(sig_a["year"] and sig_b["year"] and sig_a["year"] == sig_b["year"])


def _has_number_or_version_conflict(sig_a: dict[str, Any], sig_b: dict[str, Any]) -> bool:
    """Prevent distinct numbered/versioned releases from clustering by title similarity."""
    return (
        sig_a["title_numbers"] != sig_b["title_numbers"]
        or sig_a["title_versions"] != sig_b["title_versions"]
    )


def find_duplicate_entries(
    entries: list[dict[str, Any]],
    results: list[dict[str, Any]] | None = None,
    *,
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Detect duplicate citations by DOI, versionless arXiv ID, or title+year/first-author."""
    resolved_lang = normalize_lang(lang)
    result_by_key = {
        str(r.get("key") or ""): r
        for r in (results or [])
        if isinstance(r, dict) and r.get("key")
    }

    signals: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("ENTRYTYPE") or "").casefold() == "xdata":
            continue
        key = str(entry.get("ID") or "").strip()
        if not key:
            continue
        signals.append(_entry_signals(entry, result_by_key.get(key)))

    n = len(signals)
    if n < 2:
        return []

    uf = _UnionFind(n)

    # (a) Identical normalized DOI
    by_doi: dict[str, list[int]] = {}
    for idx, sig in enumerate(signals):
        if sig["doi"]:
            by_doi.setdefault(sig["doi"], []).append(idx)
    for doi, idxs in by_doi.items():
        for other in idxs[1:]:
            uf.union(idxs[0], other, "doi", doi)

    # (b) Identical versionless arXiv ID
    by_arxiv: dict[str, list[int]] = {}
    for idx, sig in enumerate(signals):
        if sig["arxiv"]:
            by_arxiv.setdefault(sig["arxiv"], []).append(idx)
    for arxiv_id, idxs in by_arxiv.items():
        for other in idxs[1:]:
            uf.union(idxs[0], other, "arxiv", arxiv_id)

    # (c) Normalized title similarity >= 94 + matching year or first-author overlap
    for i in range(n):
        if not signals[i]["meaningful"]:
            continue
        for j in range(i + 1, n):
            if not signals[j]["meaningful"] or uf.find(i) == uf.find(j):
                continue
            if not _authors_or_year_overlap(signals[i], signals[j]):
                continue
            if _has_number_or_version_conflict(signals[i], signals[j]):
                continue
            if fuzz.token_sort_ratio(signals[i]["norm_title"], signals[j]["norm_title"]) >= 94:
                uf.union(i, j, "title_author", "")

    clusters: dict[int, list[int]] = {}
    for idx in range(n):
        clusters.setdefault(uf.find(idx), []).append(idx)

    groups: list[dict[str, Any]] = []
    for root in sorted(clusters):
        members = clusters[root]
        if len(members) < 2:
            continue
        keys = list(dict.fromkeys(signals[idx]["key"] for idx in members))
        if len(keys) < 2:
            continue
        best_idx = max(members, key=lambda idx: (_canonical_richness(signals[idx])[0], -idx))
        canonical_key = signals[best_idx]["key"]
        basis = uf.basis.get(root, "title_author")
        detail = uf.detail.get(root, "")
        groups.append(
            {
                "group_id": f"dup-{len(groups) + 1}",
                "keys": keys,
                "canonical_key": canonical_key,
                "match_basis": basis,
                "title": signals[best_idx]["raw_title"],
                "reason": _reason(basis, resolved_lang, canonical=canonical_key, detail=detail),
            }
        )
    return groups


__all__ = ["find_duplicate_entries"]
