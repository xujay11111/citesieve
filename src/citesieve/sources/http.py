"""SSRF-hardened, bounded, thread-safe HTTP helpers for CiteSieve sources.

Uses per-call ``urllib.request.build_opener(...)`` handlers and NEVER mutates
global ``urllib.request.install_opener(...)``.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from typing import Any

from citesieve import __version__
from citesieve.sources._text import strip_api_key_from_url
from citesieve.sources.runtime import cache_get, cache_set, current_runtime, source_slot

DEFAULT_USER_AGENT = f"CiteSieve/{__version__} (https://github.com/xujay11111/citesieve)"
TRANSIENT_HTTP_CODES = frozenset({500, 502, 503, 504})
_KEY_GATED_HOSTS = frozenset({"api.semanticscholar.org", "api.openalex.org"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# 198.18.0.0/15 is reserved for benchmarking and used by some TUN proxies as fake-IPs.
_PROXY_FAKE_IPS = ipaddress.ip_network("198.18.0.0/15")
_MAX_REDIRECTS = 5
_READ_CHUNK_BYTES = 65536


class ApiRequestError(Exception):
    """An external source could not be checked; absence of a match is not established."""


class SourceNotFound(ApiRequestError):
    """A completed request established that the supplied identifier/URL has no record."""


def private_address_reason(host: str) -> str | None:
    """Return a refusal reason if ``host`` resolves to a non-public address, else ``None``.

    Blocks loopback, RFC1918 private, link-local (including cloud metadata 169.254.169.254),
    multicast, reserved, and unspecified addresses. Set ``CITESIEVE_ALLOW_PRIVATE_SOURCES=1``
    to override for private intranet repositories.
    """
    if (
        os.environ.get("CITESIEVE_ALLOW_PRIVATE_SOURCES") == "1"
        or os.environ.get("CITATION_ALLOW_PRIVATE_SOURCES") == "1"
    ):
        return None
    cleaned = (host or "").strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    cleaned = cleaned.rstrip(".").casefold()
    if not cleaned:
        return "Blocked request to empty host"
    if cleaned == "localhost" or cleaned.endswith((".localhost", ".local", ".internal")):
        return f"Blocked request to local or internal host: {cleaned}"

    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    zone_stripped = cleaned.split("%", 1)[0]
    try:
        addresses = [ipaddress.ip_address(zone_stripped)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(cleaned, None, proto=socket.IPPROTO_TCP)
            for info in infos:
                raw_ip = str(info[4][0]).split("%", 1)[0]
                addresses.append(ipaddress.ip_address(raw_ip))
        except (OSError, UnicodeError, ValueError):
            return None

    for address in addresses:
        candidate = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped else address
        if isinstance(candidate, ipaddress.IPv4Address) and candidate in _PROXY_FAKE_IPS:
            continue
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
        raise ApiRequestError(f"Invalid URL for {context_label}: {exc}") from exc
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


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforce scheme and SSRF validation on every redirect hop without global state."""

    def __init__(self, *, allow_private: bool = False, max_redirects: int = _MAX_REDIRECTS) -> None:
        super().__init__()
        self._allow_private = allow_private
        self._max_redirects = max_redirects
        self._redirect_count = 0

    def _validate_target(self, req: Any, newurl: str) -> tuple[str, str]:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        new_host = validate_http_url(
            resolved,
            allow_private=self._allow_private,
            context_label="redirect target",
        )
        rt = current_runtime()
        if rt is not None:
            paused = rt.paused_source(new_host)
            if paused and paused[0] > time.time():
                raise ApiRequestError(f"{paused[1]} (redirect target paused)")
        return resolved, new_host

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
        resolved, new_host = self._validate_target(req, newurl)
        # Python < 3.12 HTTPRedirectHandler.redirect_request only allows 301/302/303/307;
        # map 308 Permanent Redirect to 307 semantics for GET/HEAD after our SSRF check.
        effective_code = 307 if code == 308 else code
        redirected = super().redirect_request(req, fp, effective_code, msg, headers, resolved)
        if redirected is not None:
            if req.get_method() == "HEAD":
                redirected.method = "HEAD"
            old_host = (urllib.parse.urlsplit(req.full_url).hostname or "").casefold()
            if new_host.casefold() != old_host:
                for name in list(redirected.headers.keys()):
                    if name.casefold() in {"authorization", "x-api-key"}:
                        redirected.remove_header(name)
        return redirected


def build_opener(*, allow_private: bool = False, host: str = "") -> urllib.request.OpenerDirector:
    """Build a fresh per-call opener with safe redirect validation (never installs globally)."""
    handlers: list[Any] = []
    if (host or "").strip().casefold() in _LOOPBACK_HOSTS:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(_SafeRedirectHandler(allow_private=allow_private))
    return urllib.request.build_opener(*handlers)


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


def _pace_host(host: str) -> None:
    rt = current_runtime()
    if rt is None or rt.rate_limit <= 0:
        return
    if rt.source_coordinator is not None:
        delay = rt.source_coordinator.pace_delay(host, rt.rate_limit)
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
def _source_request(url: str, host: str, *, allow_rate_retry: bool = False) -> Iterator[None]:
    with source_slot(url):
        _raise_if_paused(host)
        _pace_host(host)
        _raise_if_paused(host)
        try:
            yield
        except urllib.error.HTTPError as exc:
            rt = current_runtime()
            unavailable_host = (urllib.parse.urlsplit(exc.url or url).hostname or host).casefold()
            if exc.code == 429:
                delay, reason, retry = _rate_limit_policy(
                    exc.headers or {}, unavailable_host,
                    allow_retry=allow_rate_retry and unavailable_host == host.casefold(),
                )
                if rt is not None:
                    rt.pause_source(unavailable_host, delay, reason)
                if not retry:
                    raise ApiRequestError(reason) from exc
                raise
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

    Returns ``None`` only for an HTTP 404. Raises ``ApiRequestError`` on rate limits,
    SSRF blocks, oversized payloads, invalid JSON, or transport failures.
    """
    full_url = _append_query_params(url, params)
    host = validate_http_url(full_url, allow_private=allow_private, context_label="request")
    effective_cache_url = strip_api_key_from_url(cache_url if cache_url is not None else full_url)

    cached, cached_value = cache_get(effective_cache_url)
    if cached and cached_value is not None:
        return cached_value

    rt = current_runtime()
    req_headers: dict[str, str] = {
        "User-Agent": _user_agent(),
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)

    attempts = max(1, int(retries))
    transport_attempts = min(attempts, 2)

    for attempt in range(attempts):
        _raise_if_paused(host)
        delay: float | None = None
        retrying_rate_limit = False
        req = urllib.request.Request(full_url, headers=req_headers)
        opener = build_opener(allow_private=allow_private, host=host)
        try:
            with _source_request(full_url, host, allow_rate_retry=attempt < min(attempts - 1, 1)):
                deadline = time.monotonic() + float(timeout)
                with opener.open(req, timeout=timeout) as resp:
                    final_url = getattr(resp, "geturl", lambda: full_url)() or full_url
                    validate_http_url(final_url, allow_private=allow_private, context_label="final URL")
                    raw = _read_bounded(resp, max_bytes=max_bytes, deadline=deadline)
            data = json.loads(raw.decode("utf-8"))
            if data is None:
                raise ApiRequestError("Unexpected null JSON response")
            cache_set(effective_cache_url, data)
            if rt is not None:
                rt.source_succeeded(host)
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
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
                raise ApiRequestError(f"{type(exc).__name__}: {exc}") from exc
        except ValueError as exc:
            raise ApiRequestError(f"Invalid JSON response: {exc}") from exc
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
    host = validate_http_url(url, allow_private=allow_private, context_label="request")
    rt = current_runtime()
    req_headers: dict[str, str] = {"User-Agent": _user_agent()}
    if headers:
        req_headers.update(headers)

    attempts = max(1, int(retries))
    for attempt in range(attempts):
        _raise_if_paused(host)
        req = urllib.request.Request(url, headers=req_headers)
        opener = build_opener(allow_private=allow_private, host=host)
        failure_reason = ""
        error_to_raise: ApiRequestError | None = None
        try:
            with _source_request(url, host):
                deadline = time.monotonic() + float(timeout)
                with opener.open(req, timeout=timeout) as resp:
                    final_url = getattr(resp, "geturl", lambda: url)() or url
                    validate_http_url(final_url, allow_private=allow_private, context_label="final URL")
                    raw = _read_bounded(resp, max_bytes=max_bytes, deadline=deadline)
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
            if exc.code not in TRANSIENT_HTTP_CODES:
                raise ApiRequestError(f"HTTP {exc.code}") from exc
            failure_reason = f"HTTP {exc.code}"
            error_to_raise = ApiRequestError(f"HTTP {exc.code}")
            error_to_raise.__cause__ = exc
        except ApiRequestError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failure_reason = type(exc).__name__
            error_to_raise = ApiRequestError(f"{type(exc).__name__}: {exc}")
            error_to_raise.__cause__ = exc

        if attempt < attempts - 1:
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
