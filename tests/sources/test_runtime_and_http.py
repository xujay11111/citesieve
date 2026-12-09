"""Offline tests for Runtime, SourceCoordinator, disk cache, context propagation, and SSRF-hardened HTTP."""

from __future__ import annotations

import contextvars
import email.message
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

import citeguard.sources as sources_pkg
from citeguard.sources import http as http_mod
from citeguard.sources.http import (
    ApiRequestError,
    SourceNotFound,
    fetch_text,
    http_get,
    private_address_reason,
)
from citeguard.sources.runtime import (
    Runtime,
    SourceCoordinator,
    bind_context,
    cache_get,
    cache_key,
    cache_set,
    current_runtime,
    run_in_context,
    submit_in_context,
    use_runtime,
)


class _FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        url: str = "https://example.org/data",
        status: int = 200,
        headers: dict[str, str] | None = None,
        chunk_size: int | None = None,
    ) -> None:
        self._buf = io.BytesIO(body)
        self._url = url
        self.status = status
        self.code = status
        self.msg = "OK"
        self._chunk_size = chunk_size
        msg = email.message.Message()
        for k, v in (headers or {"Content-Type": "application/json; charset=utf-8"}).items():
            msg[k] = v
        self.headers = msg

    def info(self) -> email.message.Message:
        return self.headers

    def close(self) -> None:
        self._buf.close()

    def read(self, amt: int = -1) -> bytes:
        if self._chunk_size is not None and (amt < 0 or amt > self._chunk_size):
            amt = self._chunk_size
        return self._buf.read(amt)

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


def _http_error(
    url: str,
    code: int,
    headers: dict[str, str] | None = None,
    body: bytes = b"{}",
) -> urllib.error.HTTPError:
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(url, code, f"HTTP {code}", msg, io.BytesIO(body))


def test_credential_isolation_and_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENALEX_API_KEY", "env-oa-key")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "env-s2-key")
    monkeypatch.setenv("GITHUB_TOKEN", "env-gh-token")

    rt_empty = Runtime(openalex_key="", semantic_scholar_key="", github_token="")
    assert rt_empty.credential_for("api.openalex.org") == "env-oa-key"
    assert rt_empty.credential_for("api.semanticscholar.org") == "env-s2-key"
    assert rt_empty.credential_for("api.github.com") == "env-gh-token"
    assert rt_empty.credential_for("raw.githubusercontent.com") == "env-gh-token"
    assert rt_empty.credential_for("api.crossref.org") == ""

    rt_explicit = Runtime(
        openalex_key="explicit-oa",
        semantic_scholar_key="explicit-s2",
        github_token="explicit-gh",
    )
    assert rt_explicit.credential_for("api.openalex.org") == "explicit-oa"
    assert rt_explicit.credential_for("api.semanticscholar.org") == "explicit-s2"
    assert rt_explicit.credential_for("api.github.com") == "explicit-gh"
    assert rt_explicit.credential_for("api.datacite.org") == ""


def test_semantic_scholar_multi_key_cooldown_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEMANTIC_SCHOLAR_API_KEY", raising=False)
    coord = SourceCoordinator()
    rt_a = Runtime(semantic_scholar_key="s2-A", source_coordinator=coord)
    rt_b = Runtime(semantic_scholar_key="s2-B", source_coordinator=coord)
    rt_anon = Runtime(semantic_scholar_key="", source_coordinator=coord)

    # Simulate 429 rate-limit on key s2-A
    rt_a.pause_source("api.semanticscholar.org", 120.0, "HTTP 429 for s2-A")

    assert rt_a.paused_source("api.semanticscholar.org") is not None
    assert rt_b.paused_source("api.semanticscholar.org") is None
    assert rt_anon.paused_source("api.semanticscholar.org") is None

    # Another runtime sharing the SAME key s2-A DOES see the shared cooldown
    rt_a_clone = Runtime(semantic_scholar_key="s2-A", source_coordinator=coord)
    assert rt_a_clone.paused_source("api.semanticscholar.org") is not None


def test_cache_key_strips_api_key_and_never_persists_secret(tmp_path: Path) -> None:
    url_a = "https://api.openalex.org/works?search=attention&per-page=5&api_key=TOP_SECRET_A"
    url_b = "https://api.openalex.org/works?search=attention&per-page=5&api_key=TOP_SECRET_B"
    url_plain = "https://api.openalex.org/works?search=attention&per-page=5"

    assert cache_key(url_a) == cache_key(url_b) == cache_key(url_plain)
    assert "TOP_SECRET" not in cache_key(url_a)

    rt = Runtime(cache_dir=tmp_path)
    with use_runtime(rt):
        cache_set(url_a, {"results": [{"title": "Attention Is All You Need"}]})
        hit, value = cache_get(url_b)
        assert hit is True
        assert value == {"results": [{"title": "Attention Is All You Need"}]}
        assert rt.cache_hits == 1

    cache_files = list(tmp_path.glob("*.json"))
    assert len(cache_files) == 1
    assert "TOP_SECRET" not in cache_files[0].name
    assert "TOP_SECRET" not in cache_files[0].read_text(encoding="utf-8")


def test_run_in_context_and_threadpool_propagation() -> None:
    rt1 = Runtime(openalex_key="oa-worker-1", email="w1@example.org")
    rt2 = Runtime(openalex_key="oa-worker-2", email="w2@example.org")

    def inspect_worker(tag: str) -> tuple[str, str]:
        rt = current_runtime()
        assert rt is not None
        return tag, rt.email

    # Direct isolated execution via run_in_context
    with use_runtime(rt1):
        def mutate_inside() -> str:
            with use_runtime(rt2):
                assert current_runtime() is rt2
                return current_runtime().email  # type: ignore[union-attr]

        assert run_in_context(mutate_inside) == "w2@example.org"
        assert current_runtime() is rt1

    # Propagation across ThreadPoolExecutor workers (via copy_context, bind_context, submit_in_context)
    with ThreadPoolExecutor(max_workers=4) as pool:
        with use_runtime(rt1):
            f1 = submit_in_context(pool, inspect_worker, "submit-1")
            f2 = pool.submit(bind_context(inspect_worker), "bind-1")
            ctx1 = contextvars.copy_context()
            f3 = pool.submit(ctx1.run, run_in_context, inspect_worker, "copy-1")
        with use_runtime(rt2):
            f4 = submit_in_context(pool, inspect_worker, "submit-2")
            f5 = pool.submit(bind_context(inspect_worker), "bind-2")

        assert f1.result() == ("submit-1", "w1@example.org")
        assert f2.result() == ("bind-1", "w1@example.org")
        assert f3.result() == ("copy-1", "w1@example.org")
        assert f4.result() == ("submit-2", "w2@example.org")
        assert f5.result() == ("bind-2", "w2@example.org")


def test_circuit_breaker_and_thread_safe_counters() -> None:
    rt = Runtime()
    rt.source_failed("api.example.org", "HTTP 503")
    rt.source_failed("api.example.org", "HTTP 503")
    assert rt.paused_source("api.example.org") is None
    rt.source_succeeded("api.example.org")
    assert rt.source_failures.get("api.example.org") is None

    for _ in range(3):
        rt.source_failed("api.example.org", "HTTP 503")
    paused = rt.paused_source("api.example.org")
    assert paused is not None
    assert "consecutive failures" in paused[1]

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(rt.record_cache_hit) for _ in range(200)]
        for fut in futures:
            fut.result()
    assert rt.cache_hits == 200


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "::1",
        "localhost",
        "sub.localhost",
        "metadata.internal",
        "printer.local",
        "169.254.169.254",
        "10.0.0.1",
        "172.16.5.4",
        "192.168.1.1",
        "0.0.0.0",
        "224.0.0.1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
    ],
)
def test_private_address_reason_blocks_non_public_hosts(
    host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITEGUARD_ALLOW_PRIVATE_SOURCES", raising=False)
    monkeypatch.delenv("CITATION_ALLOW_PRIVATE_SOURCES", raising=False)
    reason = private_address_reason(host)
    assert reason is not None
    assert "Blocked" in reason


def test_ssrf_blocked_on_initial_request_and_global_opener_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CITEGUARD_ALLOW_PRIVATE_SOURCES", raising=False)
    monkeypatch.delenv("CITATION_ALLOW_PRIVATE_SOURCES", raising=False)

    opener_before = urllib.request._opener
    for bad_url in (
        "http://127.0.0.1:8080/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "ftp://example.org/pub/paper.pdf",
        "file:///etc/passwd",
        "https://user:pass@example.org/data",
    ):
        with pytest.raises(ApiRequestError):
            http_get(bad_url)
        with pytest.raises(ApiRequestError):
            fetch_text(bad_url)

    assert urllib.request._opener is opener_before


@pytest.mark.parametrize(
    "redirect_target",
    [
        "ftp://example.org/resource",
        "file:///etc/passwd",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/internal",
    ],
)
def test_redirect_handler_blocks_unsafe_targets(
    redirect_target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITEGUARD_ALLOW_PRIVATE_SOURCES", raising=False)
    monkeypatch.delenv("CITATION_ALLOW_PRIVATE_SOURCES", raising=False)

    class _FakeHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            headers = email.message.Message()
            headers["Location"] = redirect_target
            return self.parent.error("https", req, io.BytesIO(b""), 302, "Found", headers)

    safe_redirect = http_mod._SafeRedirectHandler(allow_private=False)
    opener = urllib.request.build_opener(_FakeHTTPSHandler(), safe_redirect)
    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: opener)

    with pytest.raises(ApiRequestError):
        http_get("https://public.example.org/start", retries=1)


def test_redirect_strips_auth_headers_across_hosts() -> None:
    handler = http_mod._SafeRedirectHandler(allow_private=False)
    req = urllib.request.Request(
        "https://api.github.com/repos/foo/bar",
        headers={"Authorization": "Bearer secret", "x-api-key": "k1", "User-Agent": "CiteGuard"},
    )
    redirected = handler.redirect_request(
        req, io.BytesIO(b""), 302, "Found", {}, "https://other.example.org/file"
    )
    assert redirected is not None
    header_keys = {k.casefold() for k in redirected.headers}
    assert "authorization" not in header_keys
    assert "x-api-key" not in header_keys


def test_http_308_permanent_redirect_follows_safe_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visited_urls: list[str] = []

    class _Fake308HTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            visited_urls.append(req.full_url)
            if req.full_url == "https://modelcontextprotocol.io":
                # Return a real 308 response so stdlib HTTPErrorProcessor dispatches http_error_308
                return _FakeResponse(
                    b"",
                    url=req.full_url,
                    status=308,
                    headers={"Location": "/introduction"},
                )
            if req.full_url == "https://modelcontextprotocol.io/introduction":
                return _FakeResponse(
                    b"<html><head><title>Model Context Protocol</title></head></html>",
                    url=req.full_url,
                    headers={"Content-Type": "text/html; charset=utf-8"},
                )
            raise AssertionError(f"Unexpected URL: {req.full_url}")

    safe_redirect = http_mod._SafeRedirectHandler(allow_private=False)
    opener = urllib.request.build_opener(_Fake308HTTPSHandler(), safe_redirect)
    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: opener)

    html = fetch_text("https://modelcontextprotocol.io")
    assert "Model Context Protocol" in html
    assert visited_urls == [
        "https://modelcontextprotocol.io",
        "https://modelcontextprotocol.io/introduction",
    ]


@pytest.mark.parametrize(
    "redirect_target",
    [
        "http://127.0.0.1/secret",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/internal",
        "ftp://example.org/pub/file",
        "file:///etc/passwd",
    ],
)
def test_http_308_permanent_redirect_blocks_unsafe_targets(
    redirect_target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CITEGUARD_ALLOW_PRIVATE_SOURCES", raising=False)
    monkeypatch.delenv("CITATION_ALLOW_PRIVATE_SOURCES", raising=False)

    class _FakeUnsafe308Handler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            headers = email.message.Message()
            headers["Location"] = redirect_target
            return self.parent.error(
                "https", req, io.BytesIO(b""), 308, "Permanent Redirect", headers
            )

    safe_redirect = http_mod._SafeRedirectHandler(allow_private=False)
    opener = urllib.request.build_opener(_FakeUnsafe308Handler(), safe_redirect)
    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: opener)

    with pytest.raises(ApiRequestError):
        fetch_text("https://modelcontextprotocol.io")


def test_max_bytes_enforced_in_http_get_and_fetch_text(monkeypatch: pytest.MonkeyPatch) -> None:
    large_json = json.dumps({"payload": "x" * 4096}).encode("utf-8")

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> _FakeResponse:
            return _FakeResponse(
                large_json,
                url=req.full_url,
                headers={"Content-Type": "application/json"},
                chunk_size=128,
            )

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _FakeOpener())

    with pytest.raises(ApiRequestError, match="size limit"):
        http_get("https://public.example.org/huge", max_bytes=512, retries=1)

    with pytest.raises(ApiRequestError, match="size limit"):
        fetch_text("https://public.example.org/huge.txt", max_bytes=512)


def test_http_get_404_and_429_quota_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> Any:
            nonlocal calls
            calls += 1
            if "not-found" in req.full_url:
                raise _http_error(req.full_url, 404)
            raise _http_error(
                req.full_url,
                429,
                headers={"X-RateLimit-Remaining": "0", "Retry-After": "120"},
            )

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _FakeOpener())

    rt = Runtime()
    with use_runtime(rt):
        assert http_get("https://api.example.org/not-found") is None
        with pytest.raises(SourceNotFound):
            fetch_text("https://api.example.org/not-found")

        calls = 0
        with pytest.raises(ApiRequestError, match="HTTP 429"):
            http_get("https://api.example.org/limited", retries=3)
        # Should NOT retry when X-RateLimit-Remaining == "0"
        assert calls == 1
        assert rt.paused_source("api.example.org") is not None


def test_sources_package_exports_and_no_core_dependency() -> None:
    required_exports = [
        "SourceCoordinator",
        "Runtime",
        "use_runtime",
        "current_runtime",
        "run_in_context",
        "ApiRequestError",
        "SourceNotFound",
        "private_address_reason",
        "http_get",
        "fetch_text",
        "fetch_crossref_doi",
        "search_crossref_title",
        "fetch_datacite_doi",
        "search_datacite_title",
        "search_openalex_title",
        "fetch_arxiv_metadata",
        "search_arxiv_candidates",
        "arxiv_history_metadata",
        "search_openreview",
        "search_acl_anthology",
        "update_acl_index",
        "search_dblp",
        "search_semantic_scholar",
        "repository_records",
        "webpage_metadata",
        "fetch_pdf_front_matter",
        "check_sources_health",
        "summarize_source_failures",
    ]
    for symbol in required_exports:
        assert hasattr(sources_pkg, symbol), f"Missing export: {symbol}"

    # Verify citeguard.sources stays independent of citeguard.core in a clean Python process
    src_dir = str(Path(__file__).resolve().parents[2] / "src")
    env = dict(os.environ)
    existing_py_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_py_path}" if existing_py_path else src_dir
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, citeguard.sources; assert 'citeguard.core' not in sys.modules",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected citeguard.core import: {proc.stderr}"
