"""Offline tests for Runtime, SourceCoordinator, disk cache, context propagation, and SSRF-hardened HTTP."""

from __future__ import annotations

import contextvars
import email.message
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import citesieve.sources as sources_pkg
from citesieve.sources import http as http_mod
from citesieve.sources.http import (
    ApiRequestError,
    SourceNotFound,
    fetch_bytes,
    fetch_text,
    http_get,
    private_address_reason,
)
from citesieve.sources.runtime import (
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


def test_source_coordinator_per_host_concurrency_slots() -> None:
    coord = SourceCoordinator()

    # Default concurrency policy: 1 for strict rate-limited hosts, 2 for Crossref, 4 for others
    for serial_host in ("export.arxiv.org", "dblp.org", "api.semanticscholar.org"):
        assert coord.concurrency_for(serial_host) == 1
    assert coord.concurrency_for("api.crossref.org") == 2
    for parallel_host in (
        "api.datacite.org",
        "api.openalex.org",
        "api2.openreview.net",
        "api.openreview.net",
        "arxiv.org",
        "api.github.com",
        "raw.githubusercontent.com",
        "huggingface.co",
        "example.org",
    ):
        assert coord.concurrency_for(parallel_host) == 4

    # Prove api.crossref.org permits 2 concurrent threads simultaneously and caps peak at 2
    cr_barrier = threading.Barrier(2, timeout=2.0)

    def crossref_pair_worker() -> int:
        with coord.slot("api.crossref.org"):
            return cr_barrier.wait()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(crossref_pair_worker) for _ in range(2)]
        assert sorted(f.result(timeout=3.0) for f in futs) == [0, 1]

    cr_lock = threading.Lock()
    cr_active = 0
    cr_peak = 0

    def crossref_cap_worker() -> None:
        nonlocal cr_active, cr_peak
        with coord.slot("api.crossref.org"):
            with cr_lock:
                cr_active += 1
                cr_peak = max(cr_peak, cr_active)
            time.sleep(0.02)
            with cr_lock:
                cr_active -= 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        for fut in [pool.submit(crossref_cap_worker) for _ in range(4)]:
            fut.result(timeout=3.0)
    assert cr_peak == 2

    # Prove 4-slot hosts (e.g. api.datacite.org) allow >= 3 threads simultaneously
    dc_barrier = threading.Barrier(3, timeout=2.0)

    def parallel_worker() -> int:
        with coord.slot("api.datacite.org"):
            return dc_barrier.wait()

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(parallel_worker) for _ in range(3)]
        arrivals = [f.result(timeout=3.0) for f in futs]
    assert sorted(arrivals) == [0, 1, 2]

    # Prove export.arxiv.org stays strictly serialized (peak concurrency == 1)
    state_lock = threading.Lock()
    active = 0
    peak_active = 0

    def serial_worker() -> None:
        nonlocal active, peak_active
        with coord.slot("export.arxiv.org"):
            with state_lock:
                active += 1
                peak_active = max(peak_active, active)
            time.sleep(0.02)
            with state_lock:
                active -= 1

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(serial_worker) for _ in range(3)]
        for f in futs:
            f.result(timeout=3.0)
    assert peak_active == 1

    # Custom host_concurrency override is respected deterministically
    custom = SourceCoordinator(host_concurrency={"api.crossref.org": 3, "export.arxiv.org": 2})
    assert custom.concurrency_for("api.crossref.org") == 3
    assert custom.concurrency_for("export.arxiv.org") == 2
    custom_barrier = threading.Barrier(2, timeout=2.0)

    def custom_worker() -> int:
        with custom.slot("export.arxiv.org"):
            return custom_barrier.wait()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(custom_worker) for _ in range(2)]
        assert sorted(f.result(timeout=3.0) for f in futs) == [0, 1]


def test_core_registry_circuit_breaker_threshold_and_recovery_pause() -> None:
    rt = Runtime()
    for core_host in ("api.crossref.org", "api.datacite.org"):
        for _ in range(5):
            rt.source_failed(core_host, "TimeoutError")
            assert rt.paused_source(core_host) is None
        before = time.time()
        rt.source_failed(core_host, "TimeoutError")
        paused = rt.paused_source(core_host)
        assert paused is not None
        remaining = paused[0] - before
        assert 18.0 <= remaining <= 22.0
        assert "6 consecutive failures" in paused[1]
        assert "20s" in paused[1]

    # Non-core hosts keep the 3-failure / 60s breaker
    for _ in range(2):
        rt.source_failed("api.example.org", "HTTP 503")
        assert rt.paused_source("api.example.org") is None
    before = time.time()
    rt.source_failed("api.example.org", "HTTP 503")
    paused_other = rt.paused_source("api.example.org")
    assert paused_other is not None
    assert 58.0 <= (paused_other[0] - before) <= 62.0
    assert "60s" in paused_other[1]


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
    monkeypatch.delenv("CITESIEVE_ALLOW_PRIVATE_SOURCES", raising=False)
    monkeypatch.delenv("CITATION_ALLOW_PRIVATE_SOURCES", raising=False)
    reason = private_address_reason(host)
    assert reason is not None
    assert "Blocked" in reason


def test_ssrf_blocked_on_initial_request_and_global_opener_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CITESIEVE_ALLOW_PRIVATE_SOURCES", raising=False)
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
    monkeypatch.delenv("CITESIEVE_ALLOW_PRIVATE_SOURCES", raising=False)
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
        headers={"Authorization": "Bearer secret", "x-api-key": "k1", "User-Agent": "CiteSieve"},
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
    monkeypatch.delenv("CITESIEVE_ALLOW_PRIVATE_SOURCES", raising=False)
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

    with pytest.raises(ApiRequestError, match="size limit"):
        fetch_bytes("https://public.example.org/huge.bin", max_bytes=512)


def test_fetch_bytes_returns_payload_and_content_type_with_ssrf_and_308(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CITESIEVE_ALLOW_PRIVATE_SOURCES", raising=False)
    monkeypatch.delenv("CITATION_ALLOW_PRIVATE_SOURCES", raising=False)

    # SSRF and unsupported schemes blocked before any opener call
    for bad_url in (
        "http://127.0.0.1/e-print/2612.13684",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/archive.tar.gz",
        "ftp://arxiv.org/e-print/2612.13684",
        "file:///etc/passwd",
    ):
        with pytest.raises(ApiRequestError):
            fetch_bytes(bad_url)

    # Safe HTTP 308 redirect returns raw bytes + Content-Type header
    binary_payload = b"\x1f\x8b\x08\x00fake-gzip-tar-bytes"
    visited: list[str] = []

    class _Fake308BytesHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            visited.append(req.full_url)
            if req.full_url == "https://arxiv.org/e-print/2612.13684":
                return _FakeResponse(
                    b"",
                    url=req.full_url,
                    status=308,
                    headers={"Location": "https://export.arxiv.org/e-print/2612.13684"},
                )
            if req.full_url == "https://export.arxiv.org/e-print/2612.13684":
                return _FakeResponse(
                    binary_payload,
                    url=req.full_url,
                    status=200,
                    headers={"Content-Type": "application/x-eprint-tar"},
                )
            raise AssertionError(f"Unexpected URL: {req.full_url}")

    opener = urllib.request.build_opener(
        _Fake308BytesHandler(),
        http_mod._SafeRedirectHandler(allow_private=False),
    )
    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: opener)

    data, content_type = fetch_bytes("https://arxiv.org/e-print/2612.13684", max_bytes=1024)
    assert data == binary_payload
    assert content_type == "application/x-eprint-tar"
    assert visited == [
        "https://arxiv.org/e-print/2612.13684",
        "https://export.arxiv.org/e-print/2612.13684",
    ]

    # Unsafe 308 redirect to private IP blocked
    class _FakeUnsafe308BytesHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            return _FakeResponse(
                b"",
                url=req.full_url,
                status=308,
                headers={"Location": "http://169.254.169.254/latest/meta-data"},
            )

    unsafe_opener = urllib.request.build_opener(
        _FakeUnsafe308BytesHandler(),
        http_mod._SafeRedirectHandler(allow_private=False),
    )
    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: unsafe_opener)

    with pytest.raises(ApiRequestError):
        fetch_bytes("https://arxiv.org/e-print/2612.13684")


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


def test_unauthenticated_key_gated_429_pauses_immediately_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SEMANTIC_SCHOLAR_API_KEY", raising=False)
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)

    sleep_calls: list[float] = []
    monkeypatch.setattr(http_mod.time, "sleep", lambda secs: sleep_calls.append(secs))

    calls = 0

    class _Always429Opener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> Any:
            nonlocal calls
            calls += 1
            raise _http_error(req.full_url, 429)

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _Always429Opener())

    rt = Runtime(openalex_key="", semantic_scholar_key="")
    with use_runtime(rt):
        for host, url in (
            ("api.semanticscholar.org", "https://api.semanticscholar.org/graph/v1/paper/search?query=test"),
            ("api.openalex.org", "https://api.openalex.org/works?search=test"),
        ):
            calls = 0
            with pytest.raises(ApiRequestError, match="HTTP 429"):
                http_get(url, retries=3)
            assert calls == 1
            assert sleep_calls == []
            assert rt.paused_source(host) is not None


def test_authenticated_429_caps_retries_and_respects_short_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep_calls: list[float] = []
    now = 1000.0
    coordinator = SourceCoordinator()
    monkeypatch.setattr(http_mod.time, "time", lambda: now)

    def sleep(secs: float) -> None:
        nonlocal now
        sleep_calls.append(secs)
        assert coordinator.paused("api.semanticscholar.org", "s2-valid") == (
            now + 1.0, "HTTP 429 rate limited on api.semanticscholar.org"
        )
        now += secs

    monkeypatch.setattr(http_mod.time, "sleep", sleep)

    calls = 0
    retry_after_header = "1"

    class _RateLimitedOpener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> Any:
            nonlocal calls
            calls += 1
            raise _http_error(req.full_url, 429, headers={"Retry-After": retry_after_header})

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _RateLimitedOpener())

    # With an API key and Retry-After <= 5s, cap to at most 1 retry (2 attempts total)
    rt_short = Runtime(semantic_scholar_key="s2-valid", source_coordinator=coordinator)
    with use_runtime(rt_short):
        with pytest.raises(ApiRequestError, match="HTTP 429"):
            http_get("https://api.semanticscholar.org/graph/v1/paper/search?query=test", retries=5)
        assert calls == 2
        assert len(sleep_calls) == 1
        assert rt_short.paused_source("api.semanticscholar.org") is not None

    # With Retry-After > 5s, pause immediately on 1st 429 with zero sleep
    calls = 0
    sleep_calls.clear()
    retry_after_header = "10"
    rt_long = Runtime(semantic_scholar_key="s2-valid-2")
    with use_runtime(rt_long):
        with pytest.raises(ApiRequestError, match="HTTP 429"):
            http_get("https://api.semanticscholar.org/graph/v1/paper/search?query=test", retries=5)
        assert calls == 1
        assert sleep_calls == []
        assert rt_long.paused_source("api.semanticscholar.org") is not None


def test_http_get_retry_short_circuits_when_peer_pauses_host_between_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    rt = Runtime()

    class _Transient503Opener:
        def open(self, req: urllib.request.Request, timeout: float = 8.0) -> Any:
            nonlocal calls
            calls += 1
            raise _http_error(req.full_url, 503)

    def fake_sleep(_secs: float) -> None:
        # Simulate another concurrent worker pausing the host while this thread backs off
        rt.pause_source("api.example.org", 60.0, "paused by peer worker")

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: _Transient503Opener())
    monkeypatch.setattr(http_mod.time, "sleep", fake_sleep)

    with use_runtime(rt):
        with pytest.raises(ApiRequestError, match="paused by peer worker"):
            http_get("https://api.example.org/works", retries=3)
    # Must abort immediately after sleep without making a 2nd network request
    assert calls == 1


@pytest.mark.parametrize("fetch", [http_get, fetch_text])
def test_rate_limit_shared_cooldown_expires_and_requests_recover(
    monkeypatch: pytest.MonkeyPatch, fetch: Any
) -> None:
    now = 1000.0
    calls = 0
    host = "api.example.org"
    coordinator = SourceCoordinator(default_concurrency=1)
    original_slot = http_mod.source_slot

    @contextmanager
    def observe_slot(url: str):
        with original_slot(url):
            try:
                yield
            finally:
                if calls == 1:
                    assert coordinator.paused(host, "") == (now + 8, f"HTTP 429 rate limited on {host}")

    class Opener:
        def open(self, req: urllib.request.Request, timeout: float) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _http_error(req.full_url, 429, headers={"Retry-After": "8"})
            return _FakeResponse(b'{"title":"Recovered"}', url=req.full_url)

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: Opener())
    monkeypatch.setattr(http_mod, "source_slot", observe_slot)
    monkeypatch.setattr(http_mod.time, "time", lambda: now)
    with use_runtime(Runtime(source_coordinator=coordinator)):
        with pytest.raises(ApiRequestError, match="HTTP 429"):
            fetch(f"https://{host}/record")
    assert coordinator.paused(host, "") == (now + 8, f"HTTP 429 rate limited on {host}")
    with use_runtime(Runtime(source_coordinator=coordinator)):
        with pytest.raises(ApiRequestError, match="source paused"):
            fetch(f"https://{host}/other-record")
    assert calls == 1

    now += 8
    with use_runtime(Runtime(source_coordinator=coordinator)):
        assert fetch(f"https://{host}/other-record")
    assert calls == 2
    assert coordinator.paused(host, "") is None


@pytest.mark.parametrize("fetch", [http_get, fetch_text])
def test_rate_limit_of_redirect_destination_does_not_pause_origin(
    monkeypatch: pytest.MonkeyPatch, fetch: Any
) -> None:
    destination = "https://publisher.example.org/final"

    class Opener:
        def open(self, req: urllib.request.Request, timeout: float) -> _FakeResponse:
            raise _http_error(destination, 429, headers={"X-RateLimit-Remaining": "0"})

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: Opener())
    rt = Runtime(source_coordinator=SourceCoordinator())
    with use_runtime(rt):
        with pytest.raises(ApiRequestError, match="HTTP 429 rate limited on publisher.example.org"):
            fetch("https://doi.org/10.1000/example")
    assert rt.paused_source("publisher.example.org") is not None
    assert rt.paused_source("doi.org") is None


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
        "fetch_bytes",
        "fetch_text",
        "fetch_crossref_doi",
        "search_crossref_title",
        "fetch_datacite_doi",
        "search_datacite_title",
        "search_openalex_title",
        "fetch_arxiv_batch",
        "fetch_arxiv_metadata",
        "search_arxiv_candidates",
        "arxiv_history_metadata",
        "search_openreview",
        "search_acl_anthology",
        "update_acl_index",
        "search_dblp",
        "search_semantic_scholar",
        "search_europe_pmc",
        "fetch_pmid",
        "search_openlibrary_books",
        "fetch_abstract_for_result",
        "repository_records",
        "webpage_metadata",
        "fetch_pdf_front_matter",
        "check_sources_health",
        "summarize_source_failures",
    ]
    for symbol in required_exports:
        assert hasattr(sources_pkg, symbol), f"Missing export: {symbol}"

    # Verify citesieve.sources stays independent of citesieve.core in a clean Python process
    src_dir = str(Path(__file__).resolve().parents[2] / "src")
    env = dict(os.environ)
    existing_py_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_py_path}" if existing_py_path else src_dir
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, citesieve.sources; assert 'citesieve.core' not in sys.modules",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected citesieve.core import: {proc.stderr}"


@pytest.mark.parametrize("fetch", [http_get, fetch_text])
def test_service_unavailable_retry_after_pauses_peer_requests(
    monkeypatch: pytest.MonkeyPatch, fetch: Any
) -> None:
    now = 1000.0
    calls = 0

    class UnavailableOpener:
        def open(self, req: urllib.request.Request, timeout: float) -> _FakeResponse:
            nonlocal calls
            calls += 1
            raise _http_error(req.full_url, 503, headers={"Retry-After": "120"})

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: UnavailableOpener())
    monkeypatch.setattr(http_mod.time, "time", lambda: now)
    monkeypatch.setattr(http_mod.time, "sleep", lambda delay: pytest.fail(f"Unexpected sleep: {delay}"))
    coordinator = SourceCoordinator()
    with use_runtime(Runtime(source_coordinator=coordinator)):
        with pytest.raises(ApiRequestError, match="HTTP 503"):
            fetch("https://api.example.org/unavailable")
    assert coordinator.paused("api.example.org", "") == (now + 120, "HTTP 503")
    with use_runtime(Runtime(source_coordinator=coordinator)):
        with pytest.raises(ApiRequestError, match="source paused"):
            fetch("https://api.example.org/another-query")
    assert calls == 1


def test_json_null_response_does_not_cache_a_false_absence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "https://api.example.org/record"
    responses = iter([b"null", b'{"title": "Recovered"}'])

    class Opener:
        def open(self, req: urllib.request.Request, timeout: float) -> _FakeResponse:
            return _FakeResponse(next(responses), url=req.full_url)

    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: Opener())
    with use_runtime(Runtime(cache_dir=tmp_path)):
        # Previous versions could persist JSON null for a full cache TTL.
        cache_set(url, None)
        with pytest.raises(ApiRequestError, match="Unexpected null JSON response"):
            http_get(url)
        assert http_get(url) == {"title": "Recovered"}
        assert http_get(url) == {"title": "Recovered"}


@pytest.mark.parametrize("fetch", [http_get, fetch_text])
def test_body_read_deadline_rejects_a_late_eof(
    monkeypatch: pytest.MonkeyPatch, fetch: Any
) -> None:
    now = 0.0

    class SlowResponse(_FakeResponse):
        def read(self, amt: int = -1) -> bytes:
            nonlocal now
            chunk = super().read(amt)
            if not chunk:
                now += 3.0
            return chunk

    class Opener:
        def open(self, req: urllib.request.Request, timeout: float) -> _FakeResponse:
            return SlowResponse(b"{}", url=req.full_url)

    monkeypatch.setattr(http_mod.time, "monotonic", lambda: now)
    monkeypatch.setattr(http_mod, "build_opener", lambda **kwargs: Opener())
    with pytest.raises(ApiRequestError, match="HTTP response read deadline exceeded"):
        fetch("https://api.example.org/data", timeout=2.0)
