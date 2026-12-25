"""External source health checks, configuration diagnostics, and failure summaries."""

from __future__ import annotations

import ipaddress
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from citesieve.i18n import normalize_lang
from citesieve.sources._text import sanitize_secrets
from citesieve.sources.cs import inspect_acl_index
from citesieve.sources.http import (
    DEFAULT_USER_AGENT,
    ApiRequestError,
    build_opener,
    resolve_validated_ips,
    validate_http_url,
)
from citesieve.sources.runtime import Runtime, current_runtime, submit_in_context, use_runtime

_GROBID_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata.goog"})
_GROBID_MAX_REDIRECTS = 5
_GROBID_STRIP_HEADERS = frozenset(
    {"authorization", "x-api-key", "cookie", "proxy-authorization"}
)

_HEALTH_PROBES: dict[str, dict[str, str]] = {
    "crossref": {
        "host": "api.crossref.org",
        "url": "https://api.crossref.org/works?rows=0",
        "method": "HEAD",
    },
    "datacite": {
        "host": "api.datacite.org",
        "url": "https://api.datacite.org/heartbeat",
        "method": "GET",
    },
    "openalex": {
        "host": "api.openalex.org",
        "url": "https://api.openalex.org/works?per-page=1",
        "method": "HEAD",
    },
    "arxiv": {
        "host": "export.arxiv.org",
        "url": "https://export.arxiv.org/api/query?id_list=1706.03762",
        "method": "HEAD",
    },
    "openreview": {
        "host": "api2.openreview.net",
        "url": "https://api2.openreview.net/notes/search?term=attention&limit=1&source=forum",
        "method": "GET",
        "fallback_host": "api.openreview.net",
        "fallback_url": "https://api.openreview.net/notes/search?term=attention&limit=1&source=forum",
    },
    "dblp": {
        "host": "dblp.org",
        "url": "https://dblp.org/search/publ/api?q=attention&format=json&h=1",
        "method": "HEAD",
    },
    "semantic_scholar": {
        "host": "api.semanticscholar.org",
        "url": "https://api.semanticscholar.org/graph/v1/paper/search?query=attention&limit=1",
        "method": "HEAD",
    },
    "github": {
        "host": "api.github.com",
        "url": "https://api.github.com/rate_limit",
        "method": "GET",
    },
    "europe_pmc": {
        "host": "www.ebi.ac.uk",
        "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=TITLE:attention&format=json&pageSize=1",
        "method": "GET",
    },
    "openlibrary": {
        "host": "openlibrary.org",
        "url": "https://openlibrary.org/search.json?title=negotiation&limit=1",
        "method": "GET",
    },
}


def _scrub_health_error(exc: Exception, runtime: Runtime | None = None) -> str:
    rt = runtime if runtime is not None else current_runtime()
    secrets = rt.active_secrets() if rt is not None else ()
    return sanitize_secrets(f"{type(exc).__name__}: {exc}", extra_secrets=secrets)[:200]


def _validate_grobid_url(url: str) -> str:
    """Validate a GROBID URL: allow RFC1918/loopback while blocking cloud metadata/link-local/DNS errors."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise ApiRequestError(f"Invalid GROBID URL: {exc}") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ApiRequestError("GROBID URL must use http or https with a valid hostname")
    if parsed.username or parsed.password:
        raise ApiRequestError("GROBID URL must not include embedded credentials")

    host = parsed.hostname.strip("[]").rstrip(".").casefold()
    if host in _GROBID_METADATA_HOSTS:
        raise ApiRequestError(f"Blocked GROBID probe to cloud metadata host: {host}")

    zone_stripped = host.split("%", 1)[0]
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        addresses = [ipaddress.ip_address(zone_stripped)]
    except ValueError:
        try:
            for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP):
                addresses.append(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ApiRequestError(
                f"Blocked GROBID probe to unresolvable host {host} (DNS resolution failed)"
            ) from exc

    if not addresses:
        raise ApiRequestError(
            f"Blocked GROBID probe to unresolvable host {host} (no DNS records)"
        )

    for addr in addresses:
        candidate = (
            addr.ipv4_mapped
            if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped
            else addr
        )
        if candidate.is_link_local or candidate.is_multicast or candidate.is_unspecified:
            raise ApiRequestError(
                f"Blocked GROBID probe to link-local/non-routable address {host} ({candidate})"
            )
    return host


class _GrobidRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every GROBID redirect hop before following (allows RFC1918/loopback, blocks link-local/metadata)."""

    def __init__(
        self,
        *,
        max_redirects: int = _GROBID_MAX_REDIRECTS,
        deadline: float | None = None,
    ) -> None:
        super().__init__()
        self._max_redirects = max_redirects
        self._deadline = deadline
        self._redirect_count = 0
        self._last_validated: tuple[str, str, list[str]] | None = None

    def _validate_target(self, req: Any, newurl: str) -> tuple[str, str, list[str]]:
        if self._deadline is not None and time.monotonic() >= self._deadline:
            raise ApiRequestError("GROBID probe deadline exceeded")
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        if self._last_validated is not None and self._last_validated[0] == resolved:
            return self._last_validated
        new_host = _validate_grobid_url(resolved)
        ips = resolve_validated_ips(
            new_host,
            allow_private=True,
            allow_link_local=False,
            context_label="GROBID redirect target",
        )
        self._last_validated = (resolved, new_host, ips)
        return resolved, new_host, ips

    def http_error_302(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        location = headers.get("location") or headers.get("uri") if headers is not None else None
        if location:
            self._validate_target(req, str(location))
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        self._redirect_count += 1
        if self._redirect_count > self._max_redirects:
            raise ApiRequestError(
                f"Exceeded maximum GROBID redirect limit ({self._max_redirects})"
            )
        resolved, new_host, ips = self._validate_target(req, newurl)
        self._last_validated = None
        effective_code = 307 if code == 308 else code
        redirected = super().redirect_request(req, fp, effective_code, msg, headers, resolved)
        if redirected is not None:
            if req.get_method() == "HEAD":
                redirected.method = "HEAD"
            if self._deadline is not None:
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    raise ApiRequestError("GROBID probe deadline exceeded")
                redirected.timeout = remaining  # type: ignore[attr-defined]
            if ips:
                redirected._citesieve_pinned_ips = ips  # type: ignore[attr-defined]
                redirected._citesieve_pinned_host = new_host.casefold()  # type: ignore[attr-defined]
            old_host = (urllib.parse.urlsplit(req.full_url).hostname or "").casefold()
            if new_host.casefold() != old_host:
                for header_map in (redirected.headers, redirected.unredirected_hdrs):
                    for name in list(header_map.keys()):
                        if name.casefold() in _GROBID_STRIP_HEADERS:
                            header_map.pop(name, None)
        return redirected


def _probe_grobid(grobid_url: str, *, timeout: float) -> dict[str, Any]:
    base = grobid_url.strip().rstrip("/")
    alive_url = f"{base}/api/isalive"
    started = time.monotonic()
    deadline = started + float(timeout)
    try:
        host = _validate_grobid_url(alive_url)
        req = urllib.request.Request(alive_url, headers={"User-Agent": DEFAULT_USER_AGENT}, method="GET")
        opener = build_opener(
            allow_private=True,
            allow_link_local=False,
            host=host,
            deadline=deadline,
            redirect_handler=_GrobidRedirectHandler(deadline=deadline),
        )
        with opener.open(req, timeout=timeout) as resp:
            final_url = getattr(resp, "geturl", lambda: alive_url)() or alive_url
            _validate_grobid_url(final_url)
            status_code = int(getattr(resp, "status", 200) or 200)
            body = resp.read(256).decode("utf-8", errors="replace").strip().lower()
        elapsed_ms = int((time.monotonic() - started) * 1000)
        alive = status_code == 200 and body != "false"
        return {
            "host": host,
            "url": alive_url,
            "configured": True,
            "paused": False,
            "pause_reason": "",
            "reachable": alive,
            "http_status": status_code,
            "latency_ms": elapsed_ms,
            "status": "ok" if alive else "degraded",
            "error": "" if alive else f"GROBID isalive returned {body!r}",
        }
    except urllib.error.HTTPError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "host": urllib.parse.urlsplit(alive_url).hostname or "",
            "url": alive_url,
            "configured": True,
            "paused": False,
            "pause_reason": "",
            "reachable": False,
            "http_status": exc.code,
            "latency_ms": elapsed_ms,
            "status": "degraded",
            "error": f"HTTP {exc.code}",
        }
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "host": urllib.parse.urlsplit(alive_url).hostname or "",
            "url": alive_url,
            "configured": True,
            "paused": False,
            "pause_reason": "",
            "reachable": False,
            "http_status": None,
            "latency_ms": elapsed_ms,
            "status": "unreachable",
            "error": _scrub_health_error(exc),
        }


def _probe_url_once(
    name: str,
    *,
    host: str,
    url: str,
    method: str,
    timeout: float,
    runtime: Runtime,
) -> dict[str, Any]:
    headers: dict[str, str] = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/json",
    }
    probe_url = url
    cred = runtime.credential_for(host)
    if name == "semantic_scholar" and cred:
        headers["x-api-key"] = cred
    elif name == "github":
        headers["Accept"] = "application/vnd.github+json"
        if cred:
            headers["Authorization"] = f"Bearer {cred}"
    elif name == "openalex":
        extra_params: dict[str, str] = {}
        if cred:
            extra_params["api_key"] = cred
        email = runtime.effective_email()
        if email:
            extra_params["mailto"] = email
        if extra_params:
            sep = "&" if "?" in probe_url else "?"
            probe_url = f"{probe_url}{sep}{urllib.parse.urlencode(extra_params)}"

    started = time.monotonic()
    deadline = started + float(timeout)
    try:
        validate_http_url(probe_url, allow_private=False, context_label=f"health probe ({name})")
        req = urllib.request.Request(probe_url, headers=headers, method=method)
        opener = build_opener(allow_private=False, host=host, deadline=deadline)
        with opener.open(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", 200) or 200
            resp.read(1024)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "reachable": True,
            "http_status": int(status_code),
            "latency_ms": elapsed_ms,
            "status": "ok",
            "error": "",
        }
    except urllib.error.HTTPError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        # 405 Method Not Allowed on HEAD still proves the endpoint is reachable.
        if exc.code == 405:
            return {
                "reachable": True,
                "http_status": exc.code,
                "latency_ms": elapsed_ms,
                "status": "ok",
                "error": "",
            }
        status = "rate_limited" if exc.code == 429 else ("auth_error" if exc.code in {401, 403} else "degraded")
        return {
            "reachable": False,
            "http_status": exc.code,
            "latency_ms": elapsed_ms,
            "status": status,
            "error": f"HTTP {exc.code}",
        }
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "reachable": False,
            "http_status": None,
            "latency_ms": elapsed_ms,
            "status": "unreachable",
            "error": _scrub_health_error(exc, runtime),
        }


def _probe_single_source(
    name: str,
    spec: dict[str, str],
    *,
    timeout: float,
    runtime: Runtime,
) -> dict[str, Any]:
    primary = _probe_url_once(
        name,
        host=spec["host"],
        url=spec["url"],
        method=spec["method"],
        timeout=timeout,
        runtime=runtime,
    )
    fallback_url = spec.get("fallback_url")
    fallback_host = spec.get("fallback_host")
    if not primary["reachable"] and fallback_url and fallback_host:
        remaining = max(1.0, float(timeout) - (primary.get("latency_ms") or 0) / 1000.0)
        fallback = _probe_url_once(
            name,
            host=fallback_host,
            url=fallback_url,
            method=spec["method"],
            timeout=remaining,
            runtime=runtime,
        )
        if fallback["reachable"]:
            fallback["probed_url"] = fallback_url
            return fallback
    return primary


def check_sources_health(
    *,
    timeout: float = 5.0,
    runtime: Runtime | None = None,
    probe: bool = True,
    grobid_url: str = "",
) -> dict[str, Any]:
    """Return per-source credential/index configuration status and optional reachability probes."""
    rt = runtime or current_runtime() or Runtime()
    env_grobid_url = os.environ.get("CITESIEVE_GROBID_URL", "").strip()
    effective_grobid_url = (grobid_url or "").strip() or env_grobid_url
    env_configured = {
        "openalex_api_key": bool(os.environ.get("OPENALEX_API_KEY", "").strip()),
        "semantic_scholar_api_key": bool(os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()),
        "github_token": bool(os.environ.get("GITHUB_TOKEN", "").strip()),
        "email": bool(
            os.environ.get("CITESIEVE_EMAIL", "").strip()
            or os.environ.get("CROSSREF_MAILTO", "").strip()
        ),
        "grobid_url": bool(env_grobid_url),
    }

    openalex_configured = bool(rt.credential_for("api.openalex.org"))
    s2_configured = bool(rt.credential_for("api.semanticscholar.org"))
    github_configured = bool(rt.credential_for("api.github.com"))

    with use_runtime(rt):
        acl_info = inspect_acl_index()
        probe_results: dict[str, dict[str, Any]] = {}
        grobid_probe_result: dict[str, Any] | None = None
        run_probes = bool(probe and timeout > 0)
        if run_probes:
            bounded_timeout = min(float(timeout), 15.0)
            max_workers = len(_HEALTH_PROBES) + (1 if effective_grobid_url else 0)
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {
                    name: submit_in_context(
                        pool,
                        _probe_single_source,
                        name,
                        spec,
                        timeout=bounded_timeout,
                        runtime=rt,
                    )
                    for name, spec in _HEALTH_PROBES.items()
                }
                grobid_future = (
                    submit_in_context(
                        pool,
                        _probe_grobid,
                        effective_grobid_url,
                        timeout=bounded_timeout,
                    )
                    if effective_grobid_url
                    else None
                )
                for name, future in futures.items():
                    try:
                        probe_results[name] = future.result(timeout=bounded_timeout + 1.0)
                    except Exception as exc:
                        probe_results[name] = {
                            "reachable": False,
                            "http_status": None,
                            "latency_ms": None,
                            "status": "unreachable",
                            "error": _scrub_health_error(exc, rt),
                        }
                if grobid_future is not None:
                    try:
                        grobid_probe_result = grobid_future.result(timeout=bounded_timeout + 1.0)
                    except Exception as exc:
                        grobid_probe_result = {
                            "host": urllib.parse.urlsplit(effective_grobid_url).hostname or "",
                            "url": f"{effective_grobid_url.rstrip('/')}/api/isalive",
                            "configured": True,
                            "paused": False,
                            "pause_reason": "",
                            "reachable": False,
                            "http_status": None,
                            "latency_ms": None,
                            "status": "unreachable",
                            "error": _scrub_health_error(exc, rt),
                        }

    sources_status: dict[str, dict[str, Any]] = {}
    for name, spec in _HEALTH_PROBES.items():
        host = spec["host"]
        paused = rt.paused_source(host)
        entry: dict[str, Any] = {
            "host": host,
            "configured": True,
            "paused": paused is not None,
            "pause_reason": paused[1] if paused is not None else "",
        }
        if name == "openalex":
            entry["key_configured"] = openalex_configured
        elif name == "semantic_scholar":
            entry["key_configured"] = s2_configured
        elif name == "github":
            entry["token_configured"] = github_configured
        if name in probe_results:
            entry.update(probe_results[name])
        else:
            entry.update({"reachable": None, "status": "not_probed", "error": ""})
        sources_status[name] = entry

    sources_status["acl_anthology"] = {
        "host": "local",
        "configured": acl_info["ready"],
        "index_ready": acl_info["ready"],
        "index_path": acl_info["path"],
        "record_count": acl_info["count"],
        "paused": False,
        "pause_reason": "",
        "reachable": acl_info["ready"],
        "status": "ready" if acl_info["ready"] else "index_missing",
        "error": "" if acl_info["ready"] else "Local SQLite FTS5 index not built; run 'citesieve index update'",
    }

    if grobid_probe_result is not None:
        sources_status["grobid"] = grobid_probe_result
    elif effective_grobid_url:
        sources_status["grobid"] = {
            "host": urllib.parse.urlsplit(effective_grobid_url).hostname or "",
            "url": f"{effective_grobid_url.rstrip('/')}/api/isalive",
            "configured": True,
            "paused": False,
            "pause_reason": "",
            "reachable": None,
            "status": "not_probed",
            "error": "",
        }
    else:
        sources_status["grobid"] = {
            "host": "",
            "url": "",
            "configured": False,
            "paused": False,
            "pause_reason": "",
            "reachable": None,
            "status": "not_configured",
            "error": "",
        }

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "env_configured": env_configured,
        "openalex_key_configured": openalex_configured,
        "semantic_scholar_key_configured": s2_configured,
        "github_token_configured": github_configured,
        "grobid_configured": bool(effective_grobid_url),
        "acl_index_ready": acl_info["ready"],
        "acl_index_path": acl_info["path"],
        "acl_index_count": acl_info["count"],
        "probes_run": run_probes,
        "sources": sources_status,
    }


def _failure_kind(reason: str | None, *, lang: str = "zh") -> tuple[str, bool, str]:
    value = (reason or "").casefold()
    resolved = normalize_lang(lang)
    is_en = resolved == "en"

    if "额度为 0" in value or "quota" in value or "remaining is 0" in value:
        return (
            "quota_exhausted",
            False,
            "Check source API quota; rely on other sources until quota resets."
            if is_en
            else "检查来源额度；恢复前使用其他来源，不承诺立即重试有效",
        )
    if "429" in value or "限流" in value or "rate limit" in value:
        return (
            "rate_limited",
            True,
            "Wait for the cooldown window before retrying; configure an API key if available."
            if is_en
            else "等待来源允许的时间后再补查；可先查其他来源或配置 API Key",
        )
    if "byte limit" in value or "size limit" in value or "exceeds" in value or "too large" in value:
        return (
            "document_limit",
            False,
            "Inspect a smaller official version or local file; retrying the same oversized payload will not help."
            if is_en
            else "使用官方较小文档或本地文件核对；重复下载同一超限文档不会补足证据",
        )
    if any(
        token in value
        for token in (
            "timeout", "timed out", "deadline exceeded", "urlerror", "network", "网络",
            "http 500", "http 502", "http 503", "http 504",
        )
    ):
        return (
            "transient_access",
            True,
            "Retry after the external source recovers; existing evidence is preserved."
            if is_en
            else "来源恢复后再补查，保留现有证据",
        )
    if "403" in value or "401" in value or "anti-bot" in value or "人机验证" in value:
        return (
            "access_denied",
            False,
            "Check source access credentials/network exit or verify via an alternate registry."
            if is_en
            else "检查来源访问条件或改用同文献的其他官方来源",
        )
    return (
        "source_failure",
        False,
        "Inspect per-source traces and verify the submitted metadata manually."
        if is_en
        else "查看逐条来源记录，核对输入或补充明确来源",
    )


def summarize_source_failures(
    results: list[dict[str, Any]],
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Summarize failed external source lookups without equating failures to non-existence."""
    resolved = normalize_lang(lang)
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    for row in results:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "")
        follow_up = row.get("follow_up") if isinstance(row.get("follow_up"), dict) else {}
        traces = list(row.get("source_trace") or []) + list(follow_up.get("source_trace") or [])
        for trace in traces:
            if not isinstance(trace, dict) or trace.get("outcome") != "failed":
                continue
            kind, retryable, action = _failure_kind(trace.get("reason"), lang=resolved)
            source_name = str(trace.get("source") or "unknown")
            dedupe_key = (key, source_name, kind)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            issues.append(
                {
                    "key": key,
                    "source": source_name,
                    "kind": kind,
                    "reason": str(trace.get("reason") or ""),
                    "potentially_retryable": retryable,
                    "action": action,
                    "unresolved": row.get("status") != "OK" and follow_up.get("outcome") != "SUPPORTED",
                }
            )

    note = (
        "Source failures do not prove that a reference does not exist, nor does recovery guarantee a match."
        if resolved == "en"
        else "记录来源失败原因；失败不代表文献不存在，恢复访问也不保证字段匹配。"
    )
    return {
        "counts": dict(Counter(item["kind"] for item in issues)),
        "items": issues,
        "affected_entries": len({item["key"] for item in issues}),
        "unresolved_entries": len({item["key"] for item in issues if item["unresolved"]}),
        "note": note,
    }
