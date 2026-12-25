"""Per-run Runtime configuration, thread-safe coordination, context propagation, and SQLite WAL cache."""

from __future__ import annotations

import contextvars
import hashlib
import json
import os
import sqlite3
import threading
import time
import weakref
import zlib
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from citesieve.sources._text import strip_api_key_from_url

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
DEFAULT_HOST_MIN_INTERVALS: dict[str, float] = {
    "export.arxiv.org": 1.0,
    "dblp.org": 1.0,
    "api.semanticscholar.org": 1.0,
    "api.crossref.org": 0.5,
    "api.openalex.org": 0.1,
}

CACHE_DB_FILENAME: str = "cache.sqlite3"
CACHE_MAX_RECORDS: int = 50_000
CACHE_PRUNE_EVERY: int = 100
NEGATIVE_CACHE_TTL: int = 3600
CACHE_NOT_FOUND = object()


class SourceCoordinator:
    """Share per-host concurrency slots, pacing, and credential-scoped cooldowns across jobs."""

    def __init__(
        self,
        host_concurrency: dict[str, int] | None = None,
        *,
        default_concurrency: int = DEFAULT_HOST_CONCURRENCY,
        host_min_intervals: dict[str, float] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._default_concurrency = max(1, int(default_concurrency))
        self._host_concurrency: dict[str, int] = {
            (k or "").strip().casefold(): max(1, int(v))
            for k, v in (host_concurrency or {}).items()
            if (k or "").strip()
        }
        self._host_min_intervals: dict[str, float] = {
            (k or "").strip().casefold(): max(0.0, float(v))
            for k, v in (host_min_intervals or {}).items()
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

    def min_interval_for(
        self,
        host: str,
        *,
        authenticated: bool = False,
        polite: bool = False,
    ) -> float:
        """Return the default polite minimum pacing interval (seconds) for ``host``."""
        normalized_host = (host or "").strip().casefold()
        if normalized_host in self._host_min_intervals:
            return self._host_min_intervals[normalized_host]
        if normalized_host == "api.semanticscholar.org" and authenticated:
            return 0.1
        if normalized_host == "api.crossref.org" and polite:
            return 0.1
        return DEFAULT_HOST_MIN_INTERVALS.get(normalized_host, 0.0)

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
            if pause and pause[0] > time.monotonic():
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
        normalized_host = (host or "").strip().casefold()
        interval = max(0.0, float(min_interval))
        with self._lock:
            now = time.monotonic()
            last = self._last_request.get(normalized_host)
            if last is None:
                if interval > 0:
                    self._last_request[normalized_host] = now
                return 0.0
            target = last + interval
            wait = target - now
            if wait > 0:
                self._last_request[normalized_host] = target
                return wait
            if interval > 0:
                self._last_request[normalized_host] = now
            return 0.0

    def advance_pace(self, host: str, delay: float) -> None:
        """Push the host's next-request pacing window forward without pausing concurrent callers."""
        normalized_host = (host or "").strip().casefold()
        wait = max(0.0, float(delay))
        if wait <= 0:
            return
        with self._lock:
            target = time.monotonic() + wait
            existing = self._last_request.get(normalized_host, 0.0)
            if target > existing:
                self._last_request[normalized_host] = target


def _close_resources(
    conn_box: list[sqlite3.Connection | None],
    pool_box: list[Any],
) -> None:
    conn = conn_box[0]
    conn_box[0] = None
    if conn is not None:
        try:
            conn.close()
        except sqlite3.Error:
            pass
    pool = pool_box[0]
    pool_box[0] = None
    if pool is not None:
        close_fn = getattr(pool, "close_all", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass


@dataclass
class Runtime:
    """Thread-safe per-run configuration, credentials, SQLite cache, connection pool, and breaker state."""

    openalex_key: str = field(default="", repr=False)
    semantic_scholar_key: str = field(default="", repr=False)
    github_token: str = field(default="", repr=False)
    email: str = ""
    cache_dir: Path | None = None
    cache_ttl: int = 86400
    cache_hits: int = 0
    rate_limit: float = 0.0
    offline: bool = False
    source_pauses: dict[str, tuple[float, str]] = field(default_factory=dict, repr=False)
    source_coordinator: SourceCoordinator | None = field(
        default_factory=SourceCoordinator, repr=False
    )
    source_failures: dict[str, int] = field(default_factory=dict, repr=False)
    _lock: threading.RLock = field(
        default_factory=threading.RLock, init=False, repr=False, compare=False
    )
    _cache_lock: threading.RLock = field(
        default_factory=threading.RLock, init=False, repr=False, compare=False
    )
    _cache_conn_box: list[sqlite3.Connection | None] = field(
        default_factory=lambda: [None], init=False, repr=False, compare=False
    )
    _cache_conn_dir: Path | None = field(default=None, init=False, repr=False, compare=False)
    _cache_writes: int = field(default=0, init=False, repr=False, compare=False)
    _http_pool_box: list[Any] = field(
        default_factory=lambda: [None], init=False, repr=False, compare=False
    )
    _finalizer: Any = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if isinstance(self.cache_dir, str):
            self.cache_dir = Path(self.cache_dir) if self.cache_dir.strip() else None
        self._finalizer = weakref.finalize(
            self, _close_resources, self._cache_conn_box, self._http_pool_box
        )

    def close(self) -> None:
        """Close the SQLite cache connection and any pooled HTTP keep-alive connections."""
        with self._cache_lock:
            _close_resources(self._cache_conn_box, self._http_pool_box)
            self._cache_conn_dir = None

    def get_http_pool(self, factory: Callable[[], T]) -> T:
        """Return this runtime's persistent HTTP connection pool, creating it via ``factory``."""
        with self._lock:
            pool = self._http_pool_box[0]
            if pool is None:
                pool = factory()
                self._http_pool_box[0] = pool
            return pool

    def _get_cache_conn(self) -> sqlite3.Connection | None:
        if self.cache_dir is None:
            return None
        with self._cache_lock:
            target_dir = self.cache_dir
            conn = self._cache_conn_box[0]
            if conn is not None and self._cache_conn_dir == target_dir:
                return conn
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
                self._cache_conn_box[0] = None
            target_dir.mkdir(parents=True, exist_ok=True)
            db_path = target_dir / CACHE_DB_FILENAME
            conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'ok',
                    stored_at REAL NOT NULL,
                    last_accessed REAL NOT NULL,
                    ttl REAL NOT NULL,
                    payload BLOB NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_last_accessed ON cache(last_accessed)"
            )
            conn.commit()
            self._cache_conn_box[0] = conn
            self._cache_conn_dir = target_dir
            return conn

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

    def active_secrets(self) -> tuple[str, ...]:
        """Return all non-empty API keys/tokens configured on this runtime or env for scrubbing."""
        candidates = (
            self.openalex_key.strip(),
            self.semantic_scholar_key.strip(),
            self.github_token.strip(),
            os.environ.get("OPENALEX_API_KEY", "").strip(),
            os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip(),
            os.environ.get("GITHUB_TOKEN", "").strip(),
        )
        return tuple(dict.fromkeys(val for val in candidates if val))

    def effective_email(self) -> str:
        """Return the polite contact email configured on this runtime or environment."""
        return (
            self.email.strip()
            or os.environ.get("CITESIEVE_EMAIL", "").strip()
            or os.environ.get("CROSSREF_MAILTO", "").strip()
        )

    def paused_source(self, host: str) -> tuple[float, str] | None:
        """Return an active ``(until_monotonic, reason)`` pause for ``host``, or ``None``."""
        normalized = (host or "").strip().casefold()
        now = time.monotonic()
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
        pause = (time.monotonic() + max(0.0, float(seconds)), reason)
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


_current: ContextVar[Runtime | None] = ContextVar("citesieve_runtime", default=None)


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
    """Return the SHA-256 disk-cache key for ``url`` with secret query params stripped."""
    sanitized = strip_api_key_from_url(url)
    return hashlib.sha256(sanitized.encode("utf-8")).hexdigest()


def cache_get_entry(url: str) -> tuple[str, Any]:
    """Look up ``url`` in the SQLite WAL disk cache, returning ``(status, data)``.

    ``status`` is one of ``"ok"``, ``"not_found"``, or ``"miss"``.
    In ``Runtime.offline`` mode, cached entries are served regardless of TTL expiration.
    """
    rt = current_runtime()
    if rt is None or rt.cache_dir is None:
        return "miss", None
    key = cache_key(url)
    now = time.time()
    try:
        conn = rt._get_cache_conn()
        if conn is None:
            return "miss", None
        with rt._cache_lock:
            row = conn.execute(
                "SELECT status, stored_at, ttl, payload FROM cache WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return "miss", None
            status, stored_at, row_ttl, payload = row
            effective_ttl = float(row_ttl) if float(row_ttl) > 0 else float(rt.cache_ttl)
            if status == "ok":
                effective_ttl = min(effective_ttl, float(rt.cache_ttl)) if rt.cache_ttl > 0 else effective_ttl
            age = now - float(stored_at)
            if not rt.offline and not (0.0 <= age < effective_ttl):
                return "miss", None
            conn.execute("UPDATE cache SET last_accessed = ? WHERE key = ?", (now, key))
            conn.commit()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return "miss", None

    if status == "not_found":
        rt.record_cache_hit()
        return "not_found", None
    if status != "ok":
        return "miss", None
    try:
        raw_bytes = zlib.decompress(payload) if isinstance(payload, (bytes, bytearray)) else bytes(payload)
        data = json.loads(raw_bytes.decode("utf-8"))
    except (zlib.error, ValueError, TypeError, UnicodeDecodeError):
        return "miss", None
    rt.record_cache_hit()
    return "ok", data


def cache_get(url: str) -> tuple[bool, Any]:
    """Look up a positive entry for ``url`` in the active runtime's disk cache."""
    status, data = cache_get_entry(url)
    if status == "ok":
        return True, data
    return False, None


def _cache_put(url: str, *, status: str, payload: bytes, ttl: float) -> None:
    rt = current_runtime()
    if rt is None or rt.cache_dir is None:
        return
    key = cache_key(url)
    now = time.time()
    try:
        conn = rt._get_cache_conn()
        if conn is None:
            return
        with rt._cache_lock:
            conn.execute(
                """
                INSERT INTO cache (key, status, stored_at, last_accessed, ttl, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    status = excluded.status,
                    stored_at = excluded.stored_at,
                    last_accessed = excluded.last_accessed,
                    ttl = excluded.ttl,
                    payload = excluded.payload
                """,
                (key, status, now, now, float(ttl), sqlite3.Binary(payload)),
            )
            rt._cache_writes += 1
            if rt._cache_writes % max(1, CACHE_PRUNE_EVERY) == 0:
                _prune_cache_conn(conn)
            conn.commit()
    except (sqlite3.Error, OSError):
        pass


def cache_set(url: str, data: Any, *, ttl: float | None = None) -> None:
    """Persist ``data`` for ``url`` in the SQLite WAL cache (zlib-compressed JSON)."""
    rt = current_runtime()
    if rt is None or rt.cache_dir is None:
        return
    effective_ttl = float(ttl) if ttl is not None else float(rt.cache_ttl)
    try:
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = zlib.compress(encoded, level=6)
    except (TypeError, ValueError):
        return
    _cache_put(url, status="ok", payload=compressed, ttl=effective_ttl)


def cache_set_not_found(url: str, *, ttl: float = NEGATIVE_CACHE_TTL) -> None:
    """Persist an explicit negative-cache sentinel for HTTP 404 / SourceNotFound."""
    rt = current_runtime()
    if rt is None or rt.cache_dir is None:
        return
    effective_ttl = min(float(ttl), float(rt.cache_ttl)) if rt.cache_ttl > 0 else float(ttl)
    _cache_put(url, status="not_found", payload=b"", ttl=max(1.0, effective_ttl))


def _prune_cache_conn(conn: sqlite3.Connection) -> None:
    """Keep at most ``CACHE_MAX_RECORDS`` most-recently-accessed entries."""
    limit = max(1, int(CACHE_MAX_RECORDS))
    conn.execute(
        """
        DELETE FROM cache
        WHERE key IN (
            SELECT key FROM cache ORDER BY last_accessed DESC LIMIT -1 OFFSET ?
        )
        """,
        (limit,),
    )
