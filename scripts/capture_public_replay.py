#!/usr/bin/env python3
"""Record one full pass over public benchmark inputs for offline source replay.

Run as a standalone process. Only opt-in public references should be used. The
input bibliography is preserved, including unverified and failed lookups.
Unlike a final-result snapshot, the tape includes rejected search candidates.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import benchmark_runner as runner  # noqa: E402

ADAPTERS = {
    "crossref_doi": "fetch_crossref_doi",
    "datacite_doi": "fetch_datacite_doi",
    "arxiv": "fetch_arxiv_metadata",
    "arxiv_history": "arxiv_history_metadata",
    "crossref_title": "search_crossref_title",
    "crossref_bibliographic": "search_crossref_locator",
    "openalex_title": "search_openalex_title",
    "arxiv_title": "search_arxiv_candidates",
    "openreview_title": "search_openreview",
    "datacite_title": "search_datacite_title",
    "acl_title": "search_acl_anthology",
    "dblp_title": "search_dblp",
    "semantic_scholar_title": "search_semantic_scholar",
    "github": "repository_records",
    "webpage": "webpage_metadata",
    "europe_pmc_title": "search_europe_pmc",
    "openlibrary_title": "search_openlibrary_books",
}

# Retain bibliographic comparison fields, never response bodies, abstracts,
# request URLs, credential-bearing headers, contact details or exception text.
RECORD_FIELDS = frozenset(
    "source title authors author_names year doi venue url retracted retractions "
    "arxiv_id entry_type metadata_route publication_dates date_basis publisher "
    "editors editor_names returned_identifier requested_identifier requested_version "
    "returned_version volume number pages article_number first_page isbn edition crossref_type version "
    "openreview_venue submission_only linked_registry_doi raw_id eprint "
    "authors_incomplete authors_truncated author_list_truncated authors_complete "
    "metadata_conflicts identifier_conflicts version_conflicts retraction_notice conflicts".split()
)


def compact_record(data: Any) -> Any:
    if isinstance(data, list):
        return [compact_record(item) for item in data]
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ValueError("Expected a normalized source record")
    record = {k: v for k, v in data.items() if k in RECORD_FIELDS and v not in ("", None, [], {})}
    # Some providers put a bare URL in the title field of a search result.
    for field in ("url", "title"):
        if field not in record or (field == "title" and not re.match(r"^https?://", str(record[field]), re.I)):
            continue
        url = urlsplit(record.pop(field))
        if url.scheme in {"http", "https"} and url.hostname and not (url.username or url.password):
            query = ""
            # OpenReview uses the forum id to distinguish records at the same path.
            if url.hostname == "openreview.net" and url.path == "/forum":
                ids = parse_qs(url.query).get("id", [])
                if len(ids) == 1 and re.fullmatch(r"[A-Za-z0-9_-]+", ids[0]):
                    query = "id=" + ids[0]
            record[field] = url._replace(query=query, fragment="").geturl()
    if not record:
        raise ValueError("Source record would become empty during compaction")
    return record


def compact_locator_lookup(result: dict[str, Any]) -> dict[str, Any]:
    lookup = result.get("locator_lookup") or {}
    return {"state": lookup.get("state"), "records": compact_record(lookup.get("records", []))}


def _failure_code(exc: Exception) -> str:
    text = str(exc).casefold()
    # A deferred lookup may include the HTTP code from a previous request.
    if "source paused" in text:
        return "source_paused"
    http = re.search(r"\bhttp\s+(\d{3})\b", text)
    if http:
        return f"HTTP {http[1]}"
    if "paused" in text:
        return "source_paused"
    if "timed out" in text or "timeout" in text or "deadline" in text:
        return "timeout"
    return "upstream_error"


def capture_case(case: dict[str, Any]) -> dict[str, Any]:
    """Observe the exact adapters called for one entry, including parallel title searches."""
    responses: dict[str, Any] = {}
    errors: dict[str, str] = {}
    calls: Counter[str] = Counter()
    history_calls: Counter[str] = Counter()
    history: dict[str, dict[str, Any]] = {}
    lock = Lock()
    sources = runner.sources

    def wrap(adapter: str, original: Any) -> Any:
        def observe(*args: Any, **kwargs: Any) -> Any:
            base = str(args[0]) if adapter == "arxiv_history" else ""
            with lock:
                if adapter == "arxiv_history":
                    history_calls[base] += 1
                else:
                    calls[adapter] += 1
            try:
                value = original(*args, **kwargs)
            except sources.SourceNotFound:
                if adapter == "arxiv_history":
                    history[base] = {"response": []}
                else:
                    responses[adapter] = [] if adapter.endswith("_title") or adapter == "crossref_bibliographic" else None
                raise
            except sources.ApiRequestError as exc:
                if adapter == "arxiv_history":
                    history[base] = {"error": _failure_code(exc)}
                else:
                    errors[adapter] = _failure_code(exc)
                raise
            if adapter == "arxiv_history":
                history[base] = {"response": compact_record(value)}
            else:
                responses[adapter] = value
            return value

        return observe

    with ExitStack() as stack:
        for adapter, name in ADAPTERS.items():
            stack.enter_context(patch.object(sources, name, wrap(adapter, getattr(sources, name))))
        result = runner.verify_reference(dict(case["entry"]), lang="en")
    # A one-response-per-adapter tape cannot safely replay several requests
    # to the same adapter with different arguments. Fail loudly in this case.
    ambiguous = [k for k, n in calls.items() if n > 1 or k not in errors.keys() | responses.keys()]
    ambiguous.extend(
        f"arxiv_history:{base}"
        for base, n in history_calls.items() if n > 1 or base not in history
    )
    if ambiguous:
        raise ValueError(f"{case['id']} requires additional adapter evidence for {ambiguous}")
    trace = [
        {
            "source": tr["source"],
            "outcome": tr["outcome"],
            **({"reason": "source_paused"} if tr.get("reason") == "source_paused" else {}),
        }
        for tr in result.get("source_trace", [])
    ]
    return {
        **{k: case[k] for k in ("id", "paper", "discipline", "category", "source_kind", "label", "entry") if k in case},
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "recorded_sources": {
            **{k: compact_record(responses[k]) for k in sorted(responses)},
            **({"arxiv_history": {"by_base": dict(sorted(history.items()))}} if history else {}),
        },
        "source_trace": sorted(trace, key=lambda tr: tr["source"]),
        "api_errors": dict(sorted(errors.items())),
        "source": result.get("source"),
        "status": result["status"],
        "predicted_risk": result["hallucination_risk"]["level"],
        **({"locator_lookup": compact_locator_lookup(result)} if "locator_lookup" in result else {}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "benchmarks/real_public_replay.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Choose an output file separate from the original snapshot")
    cases = runner.load_jsonl(args.input)
    if not cases or any(not row.get("paper") or row.get("label") != "negative" for row in cases):
        parser.error("Expected a non-empty public paper reference snapshot")
    runtime = runner.sources.Runtime(
        cache_dir=args.cache_dir, source_coordinator=runner.sources.SourceCoordinator()
    )
    recorded = []
    with runner.sources.use_runtime(runtime):
        for index, case in enumerate(cases, 1):
            snapshot = capture_case(case)
            replay = runner._run_offline_single(snapshot)
            if replay["replay_status"] != "evaluated" or any(
                snapshot[key] != replay[key] for key in ("status", "predicted_risk", "source")
            ):
                raise ValueError(f"Replay mismatch for {case['id']}")
            if "locator_lookup" in snapshot and snapshot["locator_lookup"] != compact_locator_lookup(replay):
                raise ValueError(f"Locator replay mismatch for {case['id']}")
            print(index, case["id"], snapshot["status"], snapshot["predicted_risk"], flush=True)
            recorded.append(snapshot)
    runner.write_jsonl(args.output, recorded)


if __name__ == "__main__":
    main()
