"""Per-run Runtime configuration, thread-safe coordination, context propagation, and disk cache."""

from __future__ import annotations

import contextvars
import hashlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from citeguard.sources._text import strip_api_key_from_url

T = TypeVar("T")

FAILURE_BREAKER_THRESHOLD: int = 3
FAILURE_BREAKER_PAUSE: float = 60.0

CORE_REGISTRY_HOSTS: frozenset[str] = frozenset({"api.crossref.org", "api.datacite.org"})
CORE_FAILURE_BREAKER_THRESHOLD: int = 6
CORE_FAILURE_BREAKER_PAUSE: float = 20.0

DEFAULT_HOST_CONCURRENCY: int = 4
STRICT_SERIAL_HOSTS: frozenset[str] = frozenset(
    {"export.arxiv.org", "dblp.org", "api.semanticscholar.org"}
)
POLITE_HOST_CONCURRENCY: dict[str, int] = {
    "api.crossref.org": 2,
}

CACHE_MAX_RECORDS: int = 1000
CACHE_PRUNE_EVERY: int = 50
_cache_writes: int = 0
_cache_prune_lock = threading.Lock()


class SourceCoordinator:
    """Share per-host concurrency slots and credential-scoped cooldowns across jobs, never raw secrets."""

    def __init__(
        self,
        host_concurrency: dict[str, int] | None = None,
        *,
        default_concurrency: int = DEFAULT_HOST_CONCURRENCY,
    ) -> None:
        self._lock = threading.RLock()
        self._default_concurrency = max(1, int(default_concurrency))
        self._host_concurrency: dict[str, int] = {
            (k or "").strip().casefold(): max(1, int(v))
            for k, v in (host_concurrency or {}).items()
            if (k or "").strip()
        }
        self._slots: dict[str, threading.BoundedSemaphore] = {}
        self._pauses: dict[tuple[str, str], tuple[float, str]] = {}
        self._last_request: dict[str, float] = {}

    def concurrency_for(self, host: str) -> int:
        """Return the configured max concurrent in-flight requests for ``host``."""
        normalized_host = (host or "").strip().casefold()
        if normalized_host in self._host_concurrency:
            return self._host_concurrency[normalized_host]
        if normalized_host in STRICT_SERIAL_HOSTS:
            return 1
        if normalized_host in POLITE_HOST_CONCURRENCY:
            return POLITE_HOST_CONCURRENCY[normalized_host]
        return self._default_concurrency

    def scope(self, host: str, key: str) -> tuple[str, str]:
        normalized_host = (host or "").strip().casefold()
        key_hash = hashlib.sha256((key or "").encode("utf-8")).hexdigest()
        return (normalized_host, key_hash)

    def slot(self, host: str) -> threading.BoundedSemaphore:
        normalized_host = (host or "").strip().casefold()
        with self._lock:
            sem = self._slots.get(normalized_host)
            if sem is None:
                sem = threading.BoundedSemaphore(self.concurrency_for(normalized_host))
                self._slots[normalized_host] = sem
            return sem

    def paused(self, host: str, key: str) -> tuple[float, str] | None:
        scope = self.scope(host, key)
        with self._lock:
            pause = self._pauses.get(scope)
            if pause and pause[0] > time.time():
                return pause
            self._pauses.pop(scope, None)
            return None

    def pause(self, host: str, key: str, value: tuple[float, str]) -> None:
        scope = self.scope(host, key)
        with self._lock:
            existing = self._pauses.get(scope)
            if existing is None or value[0] > existing[0]:
                self._pauses[scope] = value

    def pace_delay(self, host: str, min_interval: float) -> float:
        """Reserve the next request timestamp for a host and return any wait needed."""
        if min_interval <= 0:
            return 0.0
        normalized_host = (host or "").strip().casefold()
        with self._lock:
            now = time.monotonic()
            last = self._last_request.get(normalized_host)
            if last is None:
                self._last_request[normalized_host] = now
                return 0.0
            wait = (last + min_interval) - now
            if wait > 0:
                self._last_request[normalized_host] = last + min_interval
                return wait
            self._last_request[normalized_host] = now
            return 0.0


@dataclass
class Runtime:
    """Thread-safe per-run configuration, credentials, cache, and circuit-breaker state."""

    openalex_key: str = field(default="", repr=False)
    semantic_scholar_key: str = field(default="", repr=False)
    github_token: str = field(default="", repr=False)
    email: str = ""
    cache_dir: Path | None = None
    cache_ttl: int = 86400
    cache_hits: int = 0
    rate_limit: float = 0.0
    source_pauses: dict[str, tuple[float, str]] = field(default_factory=dict, repr=False)
    source_coordinator: SourceCoordinator | None = field(default=None, repr=False)
    source_failures: dict[str, int] = field(default_factory=dict, repr=False)
    _lock: threading.RLock = field(
        default_factory=threading.RLock, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if isinstance(self.cache_dir, str):
            self.cache_dir = Path(self.cache_dir) if self.cache_dir.strip() else None

    def credential_for(self, host: str) -> str:
        """Return the isolated credential for ``host``, falling back to env vars when blank."""
        normalized = (host or "").strip().casefold()
        if normalized == "api.openalex.org":
            return self.openalex_key.strip() or os.environ.get("OPENALEX_API_KEY", "").strip()
        if normalized == "api.semanticscholar.org":
            return (
                self.semantic_scholar_key.strip()
                or os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
            )
        if normalized in {"api.github.com", "raw.githubusercontent.com"}:
            return self.github_token.strip() or os.environ.get("GITHUB_TOKEN", "").strip()
        return ""

    def effective_email(self) -> str:
        """Return the polite contact email configured on this runtime or environment."""
        return (
            self.email.strip()
            or os.environ.get("CITEGUARD_EMAIL", "").strip()
            or os.environ.get("CROSSREF_MAILTO", "").strip()
        )

    def paused_source(self, host: str) -> tuple[float, str] | None:
        """Return an active ``(until_epoch, reason)`` pause for ``host``, or ``None``."""
        normalized = (host or "").strip().casefold()
        now = time.time()
        with self._lock:
            local = self.source_pauses.get(normalized)
            if local is not None and local[0] <= now:
                self.source_pauses.pop(normalized, None)
                local = None
            if local is None and host != normalized:
                alt = self.source_pauses.get(host)
                if alt is not None and alt[0] <= now:
                    self.source_pauses.pop(host, None)
                else:
                    local = alt
        shared = (
            self.source_coordinator.paused(normalized, self.credential_for(normalized))
            if self.source_coordinator is not None
            else None
        )
        pauses = [pause for pause in (local, shared) if pause is not None and pause[0] > now]
        return max(pauses, key=lambda pause: pause[0]) if pauses else None

    def source_succeeded(self, host: str) -> None:
        """Reset consecutive failure count after a completed request."""
        normalized = (host or "").strip().casefold()
        with self._lock:
            self.source_failures.pop(normalized, None)
            if host != normalized:
                self.source_failures.pop(host, None)

    def source_failed(self, host: str, reason: str) -> None:
        """Record a transient failure and open the circuit breaker after a run of them."""
        normalized = (host or "").strip().casefold()
        is_core = normalized in CORE_REGISTRY_HOSTS
        threshold = CORE_FAILURE_BREAKER_THRESHOLD if is_core else FAILURE_BREAKER_THRESHOLD
        pause_seconds = CORE_FAILURE_BREAKER_PAUSE if is_core else FAILURE_BREAKER_PAUSE
        should_pause = False
        count = 0
        with self._lock:
            count = self.source_failures.get(normalized, 0) + 1
            if count >= threshold:
                self.source_failures.pop(normalized, None)
                should_pause = True
            else:
                self.source_failures[normalized] = count
        if should_pause:
            self.pause_source(
                normalized,
                pause_seconds,
                f"{reason}; {count} consecutive failures, paused for {int(pause_seconds)}s",
            )

    def pause_source(self, host: str, seconds: float, reason: str) -> None:
        """Pause requests to ``host`` locally and in any shared credential-scoped coordinator."""
        normalized = (host or "").strip().casefold()
        pause = (time.time() + max(0.0, float(seconds)), reason)
        with self._lock:
            existing = self.source_pauses.get(normalized)
            if existing is None or pause[0] > existing[0]:
                self.source_pauses[normalized] = pause
        if self.source_coordinator is not None:
            self.source_coordinator.pause(normalized, self.credential_for(normalized), pause)

    def record_cache_hit(self) -> int:
        """Increment ``cache_hits`` atomically and return the updated total."""
        with self._lock:
            self.cache_hits += 1
            return self.cache_hits


_current: ContextVar[Runtime | None] = ContextVar("citeguard_runtime", default=None)


def current_runtime() -> Runtime | None:
    """Return the active ``Runtime`` in the current context, or ``None``."""
    return _current.get()


@contextmanager
def use_runtime(runtime: Runtime) -> Iterator[Runtime]:
    """Activate ``runtime`` for the duration of the ``with`` block."""
    token = _current.set(runtime)
    try:
        yield runtime
    finally:
        _current.reset(token)


def run_in_context(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Execute ``fn(*args, **kwargs)`` inside a copy of the current ``contextvars`` context."""
    ctx = contextvars.copy_context()
    return ctx.run(fn, *args, **kwargs)


def bind_context(fn: Callable[..., T]) -> Callable[..., T]:
    """Capture the current context on the calling thread for safe worker-thread execution."""
    ctx = contextvars.copy_context()

    @wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> T:
        return ctx.run(fn, *args, **kwargs)

    return wrapped


def submit_in_context(
    executor: Executor,
    fn: Callable[..., T],
    /,
    *args: Any,
    **kwargs: Any,
) -> Future[T]:
    """Submit ``fn(*args, **kwargs)`` to ``executor`` while propagating the active ``Runtime``."""
    ctx = contextvars.copy_context()
    return executor.submit(ctx.run, fn, *args, **kwargs)


@contextmanager
def source_slot(url: str) -> Iterator[None]:
    """Serialize live network exchanges per host; keep cache reads and back-off outside."""
    rt = current_runtime()
    if rt is not None and rt.source_coordinator is not None:
        host = urlsplit(url).hostname or ""
        with rt.source_coordinator.slot(host):
            yield
    else:
        yield


def cache_key(url: str) -> str:
    """Return the SHA-256 disk-cache key for ``url`` with ``api_key`` query params stripped."""
    sanitized = strip_api_key_from_url(url)
    return hashlib.sha256(sanitized.encode("utf-8")).hexdigest()


def cache_get(url: str) -> tuple[bool, Any]:
    """Look up ``url`` in the active runtime's disk cache using UTF-8 encoding."""
    rt = current_runtime()
    if rt is None or rt.cache_dir is None:
        return False, None
    key = cache_key(url)
    target = rt.cache_dir / f"{key}.json"
    try:
        raw = target.read_text(encoding="utf-8")
        record = json.loads(raw)
        stored_at = float(record["stored_at"])
        age = time.time() - stored_at
        if 0.0 <= age < rt.cache_ttl:
            rt.record_cache_hit()
            return True, record["data"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return False, None


def cache_set(url: str, data: Any) -> None:
    """Persist ``data`` for ``url`` atomically in UTF-8 JSON, stripping ``api_key`` from keys."""
    global _cache_writes
    rt = current_runtime()
    if rt is None or rt.cache_dir is None:
        return
    temporary: Path | None = None
    try:
        rt.cache_dir.mkdir(parents=True, exist_ok=True)
        key = cache_key(url)
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=rt.cache_dir,
            delete=False,
            encoding="utf-8",
            prefix=".tmp-cg-",
            suffix=".json",
        ) as handle:
            temporary = Path(handle.name)
            json.dump({"stored_at": time.time(), "data": data}, handle, ensure_ascii=False)
        temporary.replace(rt.cache_dir / f"{key}.json")
        temporary = None
        with _cache_prune_lock:
            _cache_writes += 1
            should_prune = _cache_writes % CACHE_PRUNE_EVERY == 1
        if should_prune:
            _prune_cache_dir(rt.cache_dir)
    except OSError:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _prune_cache_dir(cache_dir: Path) -> None:
    """Keep at most ``CACHE_MAX_RECORDS`` most-recently-modified JSON files."""
    entries: list[tuple[float, Path]] = []
    for path in cache_dir.glob("*.json"):
        if path.name.startswith(".tmp-"):
            continue
        try:
            entries.append((path.stat().st_mtime, path))
        except OSError:
            continue
    if len(entries) <= CACHE_MAX_RECORDS:
        return
    entries.sort(key=lambda item: item[0], reverse=True)
    for _, old_path in entries[CACHE_MAX_RECORDS:]:
        old_path.unlink(missing_ok=True)
