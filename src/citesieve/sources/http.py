"""SSRF-hardened, IP-pinned, keep-alive-pooled, bounded, thread-safe HTTP helpers for CiteSieve.

Uses per-call ``urllib.request.build_opener(...)`` handlers backed by per-Runtime
``http.client`` keep-alive pooling and NEVER mutates global ``urllib.request.install_opener(...)``.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import math
import os
import select
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from typing import Any

from citesieve import __version__
from citesieve.sources._text import sanitize_secrets, strip_api_key_from_url
from citesieve.sources.runtime import (
    Runtime,
    cache_get_entry,
    cache_set,
    cache_set_not_found,
    current_runtime,
    source_slot,
)

DEFAULT_USER_AGENT = f"CiteSieve/{__version__} (https://github.com/xujay11111/citesieve)"
TRANSIENT_HTTP_CODES = frozenset({500, 502, 503, 504})
_KEY_GATED_HOSTS = frozenset({"api.semanticscholar.org", "api.openalex.org"})
# 198.18.0.0/15 is reserved for benchmarking and used by some TUN proxies as fake-IPs;
# gated behind explicit CITESIEVE_ALLOW_FAKE_IP_PROXY=1 opt-in.
_PROXY_FAKE_IPS = ipaddress.ip_network("198.18.0.0/15")
_METADATA_HOSTNAMES = frozenset({"metadata.google.internal", "metadata.goog"})
_CROSS_HOST_STRIP_HEADERS = frozenset(
    {"authorization", "x-api-key", "cookie", "proxy-authorization"}
)
_MAX_REDIRECTS = 5
_READ_CHUNK_BYTES = 65536
_POOL_MAX_PER_ORIGIN = 8
_POOL_MAX_ORIGINS = 32
_POOL_IDLE_TIMEOUT = 60.0


class ApiRequestError(Exception):
    """An external source could not be checked; absence of a match is not established."""


class SourceNotFound(ApiRequestError):
    """A completed request established that the supplied identifier/URL has no record."""


def _private_sources_allowed() -> bool:
    return (
        os.environ.get("CITESIEVE_ALLOW_PRIVATE_SOURCES") == "1"
        or os.environ.get("CITATION_ALLOW_PRIVATE_SOURCES") == "1"
    )


def _fake_ip_proxy_allowed() -> bool:
    return os.environ.get("CITESIEVE_ALLOW_FAKE_IP_PROXY") == "1"


def _proxy_dns_allowed() -> bool:
    has_proxy = any(
        os.environ.get(var, "").strip()
        for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")
    )
    allow_flag = (
        os.environ.get("CITESIEVE_ALLOW_PROXY_DNS") == "1"
        or os.environ.get("CITESIEVE_TRUSTED_PROXY") == "1"
    )
    return has_proxy and allow_flag


def is_loopback_host(host: str) -> bool:
    """Return True if ``host`` is localhost or any IP in 127.0.0.0/8 or ::1."""
    cleaned = (host or "").strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    cleaned = cleaned.rstrip(".").casefold()
    if not cleaned:
        return False
    if cleaned == "localhost" or cleaned.endswith(".localhost"):
        return True
    zone_stripped = cleaned.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(zone_stripped)
    except ValueError:
        return False
    candidate = (
        addr.ipv4_mapped
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped
        else addr
    )
    return bool(candidate.is_loopback)


def _scrub_error(text: str, runtime: Runtime | None = None) -> str:
    rt = runtime if runtime is not None else current_runtime()
    secrets = rt.active_secrets() if rt is not None else ()
    return sanitize_secrets(text, extra_secrets=secrets)


def _normalize_host(host: str) -> str:
    cleaned = (host or "").strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    return cleaned.rstrip(".").casefold()


def _resolve_host_addresses(
    cleaned: str,
) -> tuple[list[ipaddress.IPv4Address | ipaddress.IPv6Address], str | None]:
    zone_stripped = cleaned.split("%", 1)[0]
    try:
        return [ipaddress.ip_address(zone_stripped)], None
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(cleaned, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError, ValueError) as exc:
        return [], f"{type(exc).__name__}: {exc}"
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    seen: set[str] = set()
    for info in infos:
        raw_ip = str(info[4][0]).split("%", 1)[0]
        if raw_ip in seen:
            continue
        try:
            addresses.append(ipaddress.ip_address(raw_ip))
            seen.add(raw_ip)
        except ValueError:
            continue
    if not addresses:
        return [], "no addresses returned"
    return addresses, None


def _check_address_public(
    cleaned: str,
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_private: bool = False,
    allow_link_local: bool = False,
) -> str | None:
    candidate = (
        address.ipv4_mapped
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped
        else address
    )
    if allow_private:
        if not allow_link_local and (
            candidate.is_link_local or candidate.is_multicast or candidate.is_unspecified
        ):
            return f"Blocked request to link-local/non-routable address {cleaned} ({candidate})"
        return None

    if (
        isinstance(candidate, ipaddress.IPv4Address)
        and candidate in _PROXY_FAKE_IPS
        and _fake_ip_proxy_allowed()
    ):
        return None
    if (
        candidate.is_private
        or candidate.is_loopback
        or candidate.is_link_local
        or candidate.is_reserved
        or candidate.is_multicast
        or candidate.is_unspecified
    ):
        return f"Blocked request to non-public address {cleaned} ({candidate})"
    return None


def private_address_reason(host: str) -> str | None:
    """Return a refusal reason if ``host`` resolves to a non-public address, else ``None``.

    Blocks loopback, RFC1918 private, link-local (including cloud metadata 169.254.169.254),
    multicast, reserved, unspecified addresses, and fails closed on DNS errors unless
    ``CITESIEVE_ALLOW_PRIVATE_SOURCES=1`` or an allow-listed proxy DNS configuration is set.
    """
    if _private_sources_allowed():
        return None
    cleaned = _normalize_host(host)
    if not cleaned:
        return "Blocked request to empty host"
    if (
        cleaned == "localhost"
        or cleaned in _METADATA_HOSTNAMES
        or cleaned.endswith((".localhost", ".local", ".internal"))
    ):
        return f"Blocked request to local or internal host: {cleaned}"

    addresses, dns_error = _resolve_host_addresses(cleaned)
    if dns_error is not None:
        if _proxy_dns_allowed():
            return None
        return f"Blocked request to unresolvable host {cleaned} (DNS resolution failed)"

    for address in addresses:
        reason = _check_address_public(cleaned, address, allow_private=False)
        if reason:
            return reason
    return None


def resolve_validated_ips(
    host: str,
    *,
    allow_private: bool = False,
    allow_link_local: bool = False,
    context_label: str = "request",
) -> list[str]:
    """Resolve ``host`` once, validate every IP against SSRF policy, and return IP strings."""
    cleaned = _normalize_host(host)
    if not cleaned:
        raise ApiRequestError(f"Blocked request to empty host ({context_label})")

    if not allow_private and not _private_sources_allowed():
        if (
            cleaned == "localhost"
            or cleaned in _METADATA_HOSTNAMES
            or cleaned.endswith((".localhost", ".local", ".internal"))
        ):
            raise ApiRequestError(
                f"Blocked request to local or internal host: {cleaned} ({context_label})"
            )
    elif not allow_link_local and cleaned in _METADATA_HOSTNAMES:
        raise ApiRequestError(
            f"Blocked request to cloud metadata host: {cleaned} ({context_label})"
        )

    addresses, dns_error = _resolve_host_addresses(cleaned)
    if dns_error is not None:
        if _private_sources_allowed() or (not allow_private and _proxy_dns_allowed()):
            return []
        raise ApiRequestError(
            f"Blocked request to unresolvable host {cleaned} (DNS resolution failed; {context_label})"
        )

    effective_allow_private = allow_private or _private_sources_allowed()
    for address in addresses:
        reason = _check_address_public(
            cleaned,
            address,
            allow_private=effective_allow_private,
            allow_link_local=allow_link_local or _private_sources_allowed(),
        )
        if reason:
            raise ApiRequestError(f"{reason} ({context_label})")
    return [str(addr) for addr in addresses]


def validate_http_url(
    url: str,
    *,
    allow_private: bool = False,
    context_label: str = "request",
) -> str:
    """Validate URL scheme, credentials, and host SSRF rules; return the hostname."""
    if not isinstance(url, str) or not url.strip():
        raise ApiRequestError(f"Empty URL for {context_label}")
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise ApiRequestError(
            _scrub_error(f"Invalid URL for {context_label}: {exc}")
        ) from exc
    if parsed.scheme not in {"http", "https"}:
        raise ApiRequestError(
            f"Unsupported URL scheme '{parsed.scheme}' for {context_label}; only http and https are allowed"
        )
    if not parsed.hostname:
        raise ApiRequestError(f"Missing hostname in URL for {context_label}")
    if parsed.username or parsed.password:
        raise ApiRequestError(f"Embedded URL credentials are not allowed for {context_label}")
    if not allow_private:
        reason = private_address_reason(parsed.hostname)
        if reason:
            raise ApiRequestError(f"{reason} ({context_label})")
    return parsed.hostname


def create_ssl_context() -> ssl.SSLContext:
    """Create a hardened TLS >= 1.2 SSLContext honoring CITESIEVE_CA_BUNDLE / REQUESTS_CA_BUNDLE."""
    ca_bundle = (
        os.environ.get("CITESIEVE_CA_BUNDLE", "").strip()
        or os.environ.get("REQUESTS_CA_BUNDLE", "").strip()
    )
    if ca_bundle:
        if os.path.isdir(ca_bundle):
            ctx = ssl.create_default_context(capath=ca_bundle)
        else:
            ctx = ssl.create_default_context(cafile=ca_bundle)
    else:
        ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that connects directly to a pre-validated IP while preserving Host."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        timeout: float | None = None,
        *,
        pinned_ip: str | None = None,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        target_host = self._pinned_ip or self.host
        self.sock = socket.create_connection(
            (target_host, self.port), self.timeout, self.source_address
        )
        if self._tunnel_host:
            self._tunnel()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that connects to a pre-validated IP while preserving Host and TLS SNI."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        timeout: float | None = None,
        *,
        context: ssl.SSLContext | None = None,
        pinned_ip: str | None = None,
        server_hostname: str | None = None,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._server_hostname = server_hostname or host

    def connect(self) -> None:
        target_host = self._pinned_ip or self.host
        sock = socket.create_connection(
            (target_host, self.port), self.timeout, self.source_address
        )
        if self._tunnel_host:
            self.sock = sock
            self._tunnel()
            sni_host = self._tunnel_host
        else:
            sni_host = self._server_hostname
        self.sock = self._context.wrap_socket(sock, server_hostname=sni_host)


def _socket_is_reusable(conn: http.client.HTTPConnection) -> bool:
    sock = getattr(conn, "sock", None)
    if sock is None:
        return False
    try:
        if sock.fileno() < 0:
            return False
        # If the idle socket is already readable, the peer sent FIN/data; discard it.
        readable, _, errored = select.select([sock], [], [sock], 0.0)
        return not readable and not errored
    except (OSError, ValueError):
        return False


class HTTPConnectionPool:
    """Thread-safe per-Runtime HTTP/HTTPS keep-alive connection pool with IP pinning."""

    def __init__(
        self,
        *,
        max_per_origin: int = _POOL_MAX_PER_ORIGIN,
        max_origins: int = _POOL_MAX_ORIGINS,
        idle_timeout: float = _POOL_IDLE_TIMEOUT,
    ) -> None:
        self._lock = threading.Lock()
        self._max_per_origin = max(1, int(max_per_origin))
        self._max_origins = max(1, int(max_origins))
        self._idle_timeout = max(1.0, float(idle_timeout))
        self._buckets: dict[
            tuple[str, str, int, str], deque[tuple[float, http.client.HTTPConnection]]
        ] = {}

    def acquire(
        self,
        scheme: str,
        host: str,
        port: int,
        *,
        pinned_ip: str | None,
        timeout: float | None,
        ssl_context: ssl.SSLContext | None,
    ) -> tuple[http.client.HTTPConnection, tuple[str, str, int, str], bool]:
        key = (scheme, host.casefold(), port, pinned_ip or "")
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(key)
            while bucket:
                stored_at, conn = bucket.pop()
                if now - stored_at <= self._idle_timeout and _socket_is_reusable(conn):
                    if conn.sock is not None:
                        conn.sock.settimeout(timeout)
                    conn.timeout = timeout
                    return conn, key, True
                try:
                    conn.close()
                except OSError:
                    pass
        conn = self._create(
            scheme, host, port, pinned_ip=pinned_ip, timeout=timeout, ssl_context=ssl_context
        )
        return conn, key, False

    def _create(
        self,
        scheme: str,
        host: str,
        port: int,
        *,
        pinned_ip: str | None,
        timeout: float | None,
        ssl_context: ssl.SSLContext | None,
    ) -> http.client.HTTPConnection:
        if scheme == "https":
            return _PinnedHTTPSConnection(
                host,
                port=port,
                timeout=timeout,
                context=ssl_context or create_ssl_context(),
                pinned_ip=pinned_ip,
                server_hostname=host,
            )
        return _PinnedHTTPConnection(host, port=port, timeout=timeout, pinned_ip=pinned_ip)

    def release(
        self,
        key: tuple[str, str, int, str],
        conn: http.client.HTTPConnection,
    ) -> None:
        if conn.sock is None:
            try:
                conn.close()
            except OSError:
                pass
            return
        now = time.monotonic()
        with self._lock:
            if key not in self._buckets and len(self._buckets) >= self._max_origins:
                oldest_key = next(iter(self._buckets))
                old_bucket = self._buckets.pop(oldest_key, None)
                if old_bucket:
                    for _, old_conn in old_bucket:
                        try:
                            old_conn.close()
                        except OSError:
                            pass
            bucket = self._buckets.setdefault(key, deque())
            if len(bucket) >= self._max_per_origin:
                try:
                    conn.close()
                except OSError:
                    pass
                return
            bucket.append((now, conn))

    def close_all(self) -> None:
        with self._lock:
            buckets = list(self._buckets.values())
            self._buckets.clear()
        for bucket in buckets:
            for _, conn in bucket:
                try:
                    conn.close()
                except OSError:
                    pass


class _PooledHTTPResponse:
    """urllib-compatible wrapper over http.client.HTTPResponse returning keep-alive sockets to pool."""

    def __init__(
        self,
        response: http.client.HTTPResponse,
        *,
        url: str,
        conn: http.client.HTTPConnection,
        pool: HTTPConnectionPool | None,
        pool_key: tuple[str, str, int, str] | None,
    ) -> None:
        self._resp = response
        self._url = url
        self._conn = conn
        self._pool = pool
        self._pool_key = pool_key
        self._closed = False
        self.status = response.status
        self.code = response.status
        self.msg = response.reason
        self.headers = response.headers

    def info(self) -> Any:
        return self.headers

    def geturl(self) -> str:
        return self._url

    def read(self, amt: int | None = None) -> bytes:
        return self._resp.read(amt) if amt is not None else self._resp.read()

    def read1(self, amt: int = -1) -> bytes:
        return self._resp.read1(amt)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        body_drained = self._resp.isclosed() or (
            not getattr(self._resp, "chunked", False) and getattr(self._resp, "length", None) == 0
        )
        can_reuse = (
            self._pool is not None
            and self._pool_key is not None
            and body_drained
            and not self._resp.will_close
            and "close" not in str(self.headers.get("Connection") or "").casefold()
            and self._conn.sock is not None
        )
        try:
            self._resp.close()
        except OSError:
            can_reuse = False
        if can_reuse and self._pool is not None and self._pool_key is not None:
            self._pool.release(self._pool_key, self._conn)
        else:
            try:
                self._conn.close()
            except OSError:
                pass

    def __enter__(self) -> _PooledHTTPResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class _PinnedHandlerMixin:
    """Shared IP-pinned, keep-alive-pooled transport logic for urllib HTTP/HTTPS handlers."""

    _allow_private: bool
    _allow_link_local: bool
    _deadline: float | None
    _ssl_context: ssl.SSLContext | None

    def _open_pinned(self, scheme: str, req: urllib.request.Request) -> Any:
        parsed = urllib.parse.urlsplit(req.full_url)
        host = parsed.hostname or ""
        default_port = 443 if scheme == "https" else 80
        port = parsed.port or default_port
        selector = parsed.path or "/"
        if parsed.query:
            selector = f"{selector}?{parsed.query}"

        req_timeout = getattr(req, "timeout", None)
        timeout = float(req_timeout) if isinstance(req_timeout, (int, float)) else 10.0
        if self._deadline is not None:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise ApiRequestError("HTTP request deadline exceeded")
            timeout = min(timeout, remaining)

        pre_resolved = getattr(req, "_citesieve_pinned_ips", None)
        pre_host = getattr(req, "_citesieve_pinned_host", None)
        if pre_resolved is not None and pre_host == host.casefold():
            ips = list(pre_resolved)
        else:
            ips = resolve_validated_ips(
                host,
                allow_private=self._allow_private,
                allow_link_local=self._allow_link_local,
                context_label="request",
            )
        pinned_ip = ips[0] if ips else None

        send_headers: dict[str, str] = {}
        for k, v in req.header_items():
            send_headers[k] = v
        if not any(k.casefold() == "host" for k in send_headers):
            host_header = host if ":" not in host else f"[{host}]"
            if port != default_port:
                host_header = f"{host_header}:{port}"
            send_headers["Host"] = host_header

        rt = current_runtime()
        pool = rt.get_http_pool(HTTPConnectionPool) if rt is not None else None
        # urllib's AbstractHTTPHandler.do_request_ injects "Connection: close";
        # override it to "keep-alive" when using the per-Runtime connection pool.
        for existing_key in [k for k in send_headers if k.casefold() == "connection"]:
            send_headers.pop(existing_key, None)
        send_headers["Connection"] = "keep-alive" if pool is not None else "close"

        method = req.get_method()
        body = req.data

        for attempt in range(2):
            if pool is not None:
                conn, pool_key, reused = pool.acquire(
                    scheme,
                    host,
                    port,
                    pinned_ip=pinned_ip,
                    timeout=timeout,
                    ssl_context=self._ssl_context,
                )
            else:
                reused = False
                pool_key = None
                if scheme == "https":
                    conn = _PinnedHTTPSConnection(
                        host,
                        port=port,
                        timeout=timeout,
                        context=self._ssl_context or create_ssl_context(),
                        pinned_ip=pinned_ip,
                        server_hostname=host,
                    )
                else:
                    conn = _PinnedHTTPConnection(
                        host, port=port, timeout=timeout, pinned_ip=pinned_ip
                    )
            try:
                conn.request(method, selector, body=body, headers=send_headers)
                raw_resp = conn.getresponse()
                return _PooledHTTPResponse(
                    raw_resp,
                    url=req.full_url,
                    conn=conn,
                    pool=pool,
                    pool_key=pool_key,
                )
            except (
                http.client.RemoteDisconnected,
                http.client.BadStatusLine,
                BrokenPipeError,
                ConnectionResetError,
            ) as exc:
                try:
                    conn.close()
                except OSError:
                    pass
                if reused and attempt == 0:
                    continue
                raise urllib.error.URLError(exc) from exc
            except (http.client.HTTPException, OSError) as exc:
                try:
                    conn.close()
                except OSError:
                    pass
                raise urllib.error.URLError(exc) from exc

        raise urllib.error.URLError("HTTP connection failed")


class _PinnedHTTPHandler(_PinnedHandlerMixin, urllib.request.HTTPHandler):
    def __init__(
        self,
        *,
        allow_private: bool = False,
        allow_link_local: bool = False,
        deadline: float | None = None,
    ) -> None:
        super().__init__()
        self._allow_private = allow_private
        self._allow_link_local = allow_link_local
        self._deadline = deadline
        self._ssl_context = None

    def http_open(self, req: urllib.request.Request) -> Any:
        if req.has_proxy():
            return super().http_open(req)
        return self._open_pinned("http", req)


class _PinnedHTTPSHandler(_PinnedHandlerMixin, urllib.request.HTTPSHandler):
    def __init__(
        self,
        *,
        allow_private: bool = False,
        allow_link_local: bool = False,
        context: ssl.SSLContext | None = None,
        deadline: float | None = None,
    ) -> None:
        ssl_ctx = context or create_ssl_context()
        super().__init__(context=ssl_ctx)
        self._allow_private = allow_private
        self._allow_link_local = allow_link_local
        self._deadline = deadline
        self._ssl_context = ssl_ctx

    def https_open(self, req: urllib.request.Request) -> Any:
        if req.has_proxy():
            return super().https_open(req)
        return self._open_pinned("https", req)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforce scheme, SSRF validation, header hygiene, and deadline budget on every redirect hop."""

    def __init__(
        self,
        *,
        allow_private: bool = False,
        max_redirects: int = _MAX_REDIRECTS,
        deadline: float | None = None,
    ) -> None:
        super().__init__()
        self._allow_private = allow_private
        self._max_redirects = max_redirects
        self._deadline = deadline
        self._redirect_count = 0
        self._last_validated: tuple[str, str, list[str]] | None = None

    def _validate_target(self, req: Any, newurl: str) -> tuple[str, str, list[str]]:
        if self._deadline is not None and time.monotonic() >= self._deadline:
            raise ApiRequestError("HTTP request deadline exceeded")
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        if self._last_validated is not None and self._last_validated[0] == resolved:
            return self._last_validated
        new_host = validate_http_url(
            resolved,
            allow_private=self._allow_private,
            context_label="redirect target",
        )
        ips = (
            resolve_validated_ips(
                new_host,
                allow_private=self._allow_private,
                context_label="redirect target",
            )
            if not self._allow_private
            else []
        )
        rt = current_runtime()
        if rt is not None:
            paused = rt.paused_source(new_host)
            if paused is not None:
                raise ApiRequestError(f"{paused[1]} (redirect target paused)")
        self._last_validated = (resolved, new_host, ips)
        return resolved, new_host, ips

    def http_error_302(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        location = headers.get("location") or headers.get("uri") if headers is not None else None
        if location:
            self._validate_target(req, str(location))
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        self._redirect_count += 1
        if self._redirect_count > self._max_redirects:
            raise ApiRequestError(f"Exceeded maximum redirect limit ({self._max_redirects})")
        resolved, new_host, ips = self._validate_target(req, newurl)
        self._last_validated = None
        # Python < 3.12 HTTPRedirectHandler.redirect_request only allows 301/302/303/307;
        # map 308 Permanent Redirect to 307 semantics for GET/HEAD after our SSRF check.
        effective_code = 307 if code == 308 else code
        redirected = super().redirect_request(req, fp, effective_code, msg, headers, resolved)
        if redirected is not None:
            if req.get_method() == "HEAD":
                redirected.method = "HEAD"
            if self._deadline is not None:
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    raise ApiRequestError("HTTP request deadline exceeded")
                redirected.timeout = remaining  # type: ignore[attr-defined]
            if ips:
                redirected._citesieve_pinned_ips = ips  # type: ignore[attr-defined]
                redirected._citesieve_pinned_host = new_host.casefold()  # type: ignore[attr-defined]
            old_host = (urllib.parse.urlsplit(req.full_url).hostname or "").casefold()
            if new_host.casefold() != old_host:
                for header_map in (redirected.headers, redirected.unredirected_hdrs):
                    for name in list(header_map.keys()):
                        if name.casefold() in _CROSS_HOST_STRIP_HEADERS:
                            header_map.pop(name, None)
        return redirected


def build_opener(
    *,
    allow_private: bool = False,
    host: str = "",
    deadline: float | None = None,
    redirect_handler: urllib.request.HTTPRedirectHandler | None = None,
    allow_link_local: bool = False,
) -> urllib.request.OpenerDirector:
    """Build a fresh per-call opener with IP-pinned pooled handlers and safe redirect validation."""
    handlers: list[Any] = []
    if is_loopback_host(host):
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(
        _PinnedHTTPHandler(
            allow_private=allow_private,
            allow_link_local=allow_link_local,
            deadline=deadline,
        )
    )
    handlers.append(
        _PinnedHTTPSHandler(
            allow_private=allow_private,
            allow_link_local=allow_link_local,
            context=create_ssl_context(),
            deadline=deadline,
        )
    )
    handlers.append(
        redirect_handler
        if redirect_handler is not None
        else _SafeRedirectHandler(allow_private=allow_private, deadline=deadline)
    )
    return urllib.request.build_opener(*handlers)


_DEFAULT_BUILD_OPENER = build_opener


def _user_agent() -> str:
    rt = current_runtime()
    email = rt.effective_email() if rt is not None else (
        os.environ.get("CITESIEVE_EMAIL", "").strip()
        or os.environ.get("CROSSREF_MAILTO", "").strip()
    )
    if email:
        return f"{DEFAULT_USER_AGENT}; mailto:{email}"
    return DEFAULT_USER_AGENT


def _parse_retry_after(raw_value: str | None) -> float:
    if not raw_value:
        return 0.0
    try:
        seconds = float(raw_value)
        return max(0.0, seconds) if math.isfinite(seconds) else 0.0
    except (TypeError, ValueError):
        pass
    try:
        dt = parsedate_to_datetime(raw_value)
        return max(0.0, dt.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _read_bounded(
    response: Any,
    *,
    max_bytes: int,
    deadline: float | None = None,
) -> bytes:
    """Read an HTTP response in bounded chunks, aborting if ``max_bytes`` is exceeded."""
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
        raise ApiRequestError("max_bytes must be a positive integer")
    headers = getattr(response, "headers", None)
    if headers is not None:
        raw_len = headers.get("Content-Length")
        if raw_len is not None:
            try:
                if int(raw_len) > max_bytes:
                    raise ApiRequestError(
                        f"Response Content-Length ({raw_len}) exceeds limit ({max_bytes} bytes)"
                    )
            except ValueError:
                pass
    chunks: list[bytes] = []
    total = 0
    # HTTPResponse.read1 returns after one buffered/raw read instead of
    # waiting to fill a whole chunk when the server sends data slowly.
    read_chunk = getattr(response, "read1", response.read)
    if deadline is not None and time.monotonic() >= deadline:
        raise ApiRequestError("HTTP response read deadline exceeded")
    while True:
        remaining = max_bytes + 1 - total
        chunk = read_chunk(min(_READ_CHUNK_BYTES, remaining))
        if deadline is not None and time.monotonic() >= deadline:
            raise ApiRequestError("HTTP response read deadline exceeded")
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise ApiRequestError(f"Response exceeds size limit ({max_bytes} bytes)")
    return b"".join(chunks)


def _pace_host(host: str, *, live_network: bool = False) -> None:
    rt = current_runtime()
    if rt is None or rt.source_coordinator is None:
        return
    min_interval = rt.rate_limit
    if min_interval <= 0 and live_network:
        min_interval = rt.source_coordinator.min_interval_for(
            host,
            authenticated=bool(rt.credential_for(host)),
            polite=bool(rt.effective_email()),
        )
    delay = rt.source_coordinator.pace_delay(host, min_interval)
    if delay > 0:
        time.sleep(delay)


def _raise_if_paused(host: str) -> None:
    rt = current_runtime()
    paused = rt.paused_source(host) if rt is not None else None
    if paused is not None:
        raise ApiRequestError(
            f"{paused[1]} (source paused; cached and other sources remain available)"
        )


def _rate_limit_policy(
    headers: Any, host: str, *, allow_retry: bool
) -> tuple[float, str, bool]:
    retry_after = _parse_retry_after(headers.get("Retry-After"))
    exhausted = str(headers.get("X-RateLimit-Remaining") or "").strip() == "0"
    rt = current_runtime()
    authenticated = host not in _KEY_GATED_HOSTS or bool(
        rt.credential_for(host) if rt is not None else os.environ.get(
            "SEMANTIC_SCHOLAR_API_KEY" if host == "api.semanticscholar.org" else "OPENALEX_API_KEY",
            "",
        ).strip()
    )
    retry = allow_retry and authenticated and not exhausted and retry_after <= 5.0
    message = f"HTTP 429 rate limited on {host}"
    if retry:
        return max(1.0, retry_after), message, True
    # Honour an explicit cooldown. Use a conservative default only when the server
    # supplies neither a usable Retry-After nor a quota reset.
    cooldown = retry_after
    if exhausted:
        message += "; X-RateLimit-Remaining is 0 (quota exhausted)"
        try:
            reset = float(headers.get("X-RateLimit-Reset", 0))
            if math.isfinite(reset):
                reset = reset - time.time() if reset > 1_000_000_000 else reset
                cooldown = max(cooldown, reset)
        except (TypeError, ValueError):
            pass
    return cooldown if cooldown > 0 else 60.0, message, False


@contextmanager
def _source_request(
    url: str,
    host: str,
    *,
    allow_rate_retry: bool = False,
    live_network: bool = False,
) -> Iterator[None]:
    with source_slot(url):
        _raise_if_paused(host)
        _pace_host(host, live_network=live_network)
        _raise_if_paused(host)
        try:
            yield
        except urllib.error.HTTPError as exc:
            rt = current_runtime()
            unavailable_host = (urllib.parse.urlsplit(exc.url or url).hostname or host).casefold()
            if exc.code == 429:
                delay, reason, retry = _rate_limit_policy(
                    exc.headers or {},
                    unavailable_host,
                    allow_retry=allow_rate_retry and unavailable_host == host.casefold(),
                )
                if retry:
                    # Advance host pacing window instead of pausing the source,
                    # so concurrent workers wait cleanly instead of failing immediately.
                    if rt is not None and rt.source_coordinator is not None:
                        rt.source_coordinator.advance_pace(unavailable_host, delay)
                    raise
                if rt is not None:
                    rt.pause_source(unavailable_host, delay, reason)
                raise ApiRequestError(reason) from exc
            retry_after = (
                _parse_retry_after((exc.headers or {}).get("Retry-After"))
                if exc.code == 503
                else 0.0
            )
            if retry_after <= 0:
                raise
            if rt is not None:
                rt.pause_source(unavailable_host, retry_after, "HTTP 503")
            if exc.code == 503:
                raise ApiRequestError("HTTP 503; retry deferred per Retry-After") from exc
            raise


def _append_query_params(url: str, params: dict[str, Any] | None) -> str:
    if not params:
        return url
    encoded = urllib.parse.urlencode(params)
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{encoded}"


def _compute_read_deadline(request_deadline: float, timeout: float) -> float:
    """Give body reads a distinct budget after slow TTFB without exceeding small timeouts."""
    body_budget = min(float(timeout), max(2.0, float(timeout) * 0.5))
    return max(request_deadline, time.monotonic() + body_budget)


def http_get(
    url: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 8.0,
    retries: int = 3,
    headers: dict[str, str] | None = None,
    max_bytes: int = 5 * 1024 * 1024,
    cache_url: str | None = None,
    allow_private: bool = False,
) -> Any:
    """Send a safe, bounded GET request and return parsed JSON.

    Returns ``None`` only for an HTTP 404 (cached negatively with a short TTL).
    Raises ``ApiRequestError`` on rate limits, offline cache misses, SSRF blocks,
    oversized payloads, invalid JSON, or transport failures.
    """
    full_url = _append_query_params(url, params)
    effective_cache_url = strip_api_key_from_url(cache_url if cache_url is not None else full_url)

    cache_status, cached_value = cache_get_entry(effective_cache_url)
    if cache_status == "ok" and cached_value is not None:
        return cached_value
    if cache_status == "not_found":
        return None

    rt = current_runtime()
    if rt is not None and rt.offline:
        raise ApiRequestError("Offline mode enabled; network request blocked (cache miss)")

    host = validate_http_url(full_url, allow_private=allow_private, context_label="request")
    req_headers: dict[str, str] = {
        "User-Agent": _user_agent(),
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)

    attempts = max(1, int(retries))
    transport_attempts = min(attempts, 2)
    live_network = build_opener is _DEFAULT_BUILD_OPENER

    for attempt in range(attempts):
        _raise_if_paused(host)
        delay: float | None = None
        retrying_rate_limit = False
        request_deadline = time.monotonic() + float(timeout)
        req = urllib.request.Request(full_url, headers=req_headers)
        opener = build_opener(
            allow_private=allow_private, host=host, deadline=request_deadline
        )
        try:
            with _source_request(
                full_url,
                host,
                allow_rate_retry=attempt < min(attempts - 1, 1),
                live_network=live_network,
            ):
                with opener.open(req, timeout=timeout) as resp:
                    final_url = getattr(resp, "geturl", lambda: full_url)() or full_url
                    if final_url != full_url:
                        validate_http_url(
                            final_url, allow_private=allow_private, context_label="final URL"
                        )
                    read_deadline = _compute_read_deadline(request_deadline, timeout)
                    raw = _read_bounded(resp, max_bytes=max_bytes, deadline=read_deadline)
            data = json.loads(raw.decode("utf-8"))
            if data is None:
                raise ApiRequestError("Unexpected null JSON response")
            cache_set(effective_cache_url, data)
            if rt is not None:
                rt.source_succeeded(host)
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                cache_set_not_found(effective_cache_url)
                if rt is not None:
                    rt.source_succeeded(host)
                return None
            error_headers = exc.headers or {}
            if exc.code == 429:
                retry_after = _parse_retry_after(error_headers.get("Retry-After"))
                retrying_rate_limit = True
                delay = max(1.0, retry_after)
            elif exc.code in TRANSIENT_HTTP_CODES and attempt < attempts - 1:
                delay = float(2**attempt)
            else:
                if rt is not None and 500 <= exc.code < 600:
                    rt.source_failed(host, f"HTTP {exc.code}")
                raise ApiRequestError(f"HTTP {exc.code}") from exc
        except ApiRequestError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < transport_attempts - 1:
                delay = float(2**attempt)
            else:
                if rt is not None:
                    rt.source_failed(host, f"{type(exc).__name__} network failure")
                raise ApiRequestError(
                    _scrub_error(f"{type(exc).__name__}: {exc}", rt)
                ) from exc
        except ValueError as exc:
            raise ApiRequestError(
                _scrub_error(f"Invalid JSON response: {exc}", rt)
            ) from exc
        if delay is not None:
            if not retrying_rate_limit:
                _raise_if_paused(host)
            time.sleep(delay)

    raise ApiRequestError("API request failed")


def fetch_bytes_with_meta(
    url: str,
    *,
    timeout: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    allow_private: bool = False,
    retries: int = 2,
) -> tuple[bytes, str, dict[str, str]]:
    """Fetch bounded raw bytes plus ``(final_url, lowercased_headers)`` with SSRF guards."""
    rt = current_runtime()
    if rt is not None and rt.offline:
        raise ApiRequestError("Offline mode enabled; network request blocked (cache miss)")

    host = validate_http_url(url, allow_private=allow_private, context_label="request")
    req_headers: dict[str, str] = {"User-Agent": _user_agent()}
    if headers:
        req_headers.update(headers)

    attempts = max(1, int(retries))
    live_network = build_opener is _DEFAULT_BUILD_OPENER
    for attempt in range(attempts):
        _raise_if_paused(host)
        request_deadline = time.monotonic() + float(timeout)
        req = urllib.request.Request(url, headers=req_headers)
        opener = build_opener(
            allow_private=allow_private, host=host, deadline=request_deadline
        )
        failure_reason = ""
        error_to_raise: ApiRequestError | None = None
        retry_delay: float | None = None
        retrying_rate_limit = False
        try:
            with _source_request(
                url,
                host,
                allow_rate_retry=attempt < min(attempts - 1, 1),
                live_network=live_network,
            ):
                with opener.open(req, timeout=timeout) as resp:
                    final_url = getattr(resp, "geturl", lambda: url)() or url
                    if final_url != url:
                        validate_http_url(
                            final_url, allow_private=allow_private, context_label="final URL"
                        )
                    read_deadline = _compute_read_deadline(request_deadline, timeout)
                    raw = _read_bounded(resp, max_bytes=max_bytes, deadline=read_deadline)
                    resp_headers: dict[str, str] = {}
                    if getattr(resp, "headers", None) is not None:
                        for key, value in resp.headers.items():
                            resp_headers[str(key).casefold()] = str(value)
                        charset = resp.headers.get_content_charset()
                        if charset:
                            resp_headers["_charset"] = charset
            if rt is not None:
                rt.source_succeeded(host)
            return raw, final_url, resp_headers
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                if rt is not None:
                    rt.source_succeeded(host)
                raise SourceNotFound("HTTP 404") from exc
            if exc.code == 429:
                retry_after = _parse_retry_after((exc.headers or {}).get("Retry-After"))
                retrying_rate_limit = True
                retry_delay = max(1.0, retry_after)
            elif exc.code not in TRANSIENT_HTTP_CODES:
                raise ApiRequestError(f"HTTP {exc.code}") from exc
            else:
                failure_reason = f"HTTP {exc.code}"
                error_to_raise = ApiRequestError(f"HTTP {exc.code}")
                error_to_raise.__cause__ = exc
        except ApiRequestError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failure_reason = type(exc).__name__
            error_to_raise = ApiRequestError(
                _scrub_error(f"{type(exc).__name__}: {exc}", rt)
            )
            error_to_raise.__cause__ = exc

        if retrying_rate_limit and retry_delay is not None:
            time.sleep(retry_delay)
            continue
        if attempt < attempts - 1:
            _raise_if_paused(host)
            time.sleep(float(2**attempt))
            continue
        if rt is not None:
            rt.source_failed(host, failure_reason)
        assert error_to_raise is not None
        raise error_to_raise

    raise ApiRequestError("HTTP fetch failed")


def fetch_bytes(
    url: str,
    *,
    timeout: float = 30.0,
    max_bytes: int = 50 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    allow_private: bool = False,
) -> tuple[bytes, str]:
    """Fetch bounded raw bytes and return ``(raw_bytes, content_type_header)``.

    Uses the SSRF-hardened, HTTP-308-capable local opener (``_SafeRedirectHandler``)
    and reads bounded chunks up to ``max_bytes``, raising ``ApiRequestError`` if exceeded.
    """
    raw, _final_url, resp_headers = fetch_bytes_with_meta(
        url,
        timeout=timeout,
        max_bytes=max_bytes,
        headers=headers,
        allow_private=allow_private,
    )
    return raw, resp_headers.get("content-type", "")


def fetch_text_with_url(
    url: str,
    *,
    timeout: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    allow_private: bool = False,
    retries: int = 2,
) -> tuple[str, str]:
    """Fetch bounded UTF-8/declared-charset text and return ``(text, final_url)``."""
    raw, final_url, resp_headers = fetch_bytes_with_meta(
        url,
        timeout=timeout,
        max_bytes=max_bytes,
        headers=headers,
        allow_private=allow_private,
        retries=retries,
    )
    charset = resp_headers.get("_charset") or "utf-8"
    try:
        text = raw.decode(charset, errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    return text, final_url


def fetch_text(
    url: str,
    *,
    timeout: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    allow_private: bool = False,
) -> str:
    """Fetch bounded text from an HTTP(S) URL with SSRF and redirect protection."""
    text, _final_url = fetch_text_with_url(
        url,
        timeout=timeout,
        max_bytes=max_bytes,
        headers=headers,
        allow_private=allow_private,
    )
    return text
