"""Local HTTP workbench server implementing the /api/* endpoints."""

from __future__ import annotations

import importlib.util
import json
import mimetypes
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from citesieve import __version__, sources
from citesieve.i18n import DEFAULT_LANG, SUPPORTED_LANGS, normalize_lang, risk_label, status_label
from citesieve.project.intake import (
    MAX_PROJECT_BYTES,
    MAX_REQUEST_BYTES,
    _check_provider_url,
    preview_input,
)
from citesieve.workflow.claims import extract_first_json_object, is_reasoning_model
from citesieve.workflow.jobs import (
    AuditJobs,
    JobActiveError,
    JobNotCompletedError,
    RevisionConflictError,
)

MAX_CONTROL_BODY_BYTES: int = 1 * 1024 * 1024
MAX_JOB_BODY_BYTES: int = 10 * 1024 * 1024
REQUEST_SOCKET_TIMEOUT: float = 30.0
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_WILDCARD_BIND_HOSTS: frozenset[str] = frozenset({"", "0.0.0.0", "::"})

_CSP_HEADER = (
    "default-src 'self'; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
)


def _capabilities() -> dict[str, bool]:
    return {
        "pdf": importlib.util.find_spec("pypdf") is not None,
        "mcp": importlib.util.find_spec("mcp") is not None,
        "assist": True,
    }


def _deterministic_investigation(
    key: str,
    entry: dict[str, Any],
    result: dict[str, Any],
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Generate deterministic evidence-grounded investigation guidance without an LLM."""
    lang = normalize_lang(lang)
    title = str(result.get("bib_title") or entry.get("title") or "").strip()
    authors = str(result.get("bib_authors") or entry.get("author") or "").strip()
    year = str(result.get("bib_year") or entry.get("year") or "").strip()
    doi = str(result.get("bib_doi") or entry.get("doi") or "").strip()
    status = str(result.get("status") or "UNVERIFIED")
    risk = result.get("hallucination_risk") or {}
    risk_lvl = str(risk.get("level") or "unknown")
    issue_codes = [str(i.get("code") or "") for i in (result.get("issue_details") or [])]

    first_author = authors.split(" and ")[0].strip() if authors else ""
    queries: list[str] = []
    if title:
        queries.append(f'"{title}"')
    if title and first_author:
        queries.append(f'"{title}" {first_author}')
    if doi:
        queries.append(doi)

    links: list[dict[str, str]] = []
    if result.get("evidence_url"):
        links.append(
            {
                "label": "Matched Source Record" if lang == "en" else "当前命中来源记录",
                "url": str(result["evidence_url"]),
            }
        )
    if doi:
        links.append(
            {
                "label": f"DOI ({doi})",
                "url": f"https://doi.org/{quote(doi, safe='/')}",
            }
        )
    if title:
        q = quote(title)
        links.extend(
            [
                {"label": "Google Scholar", "url": f"https://scholar.google.com/scholar?q={q}"},
                {"label": "arXiv", "url": f"https://arxiv.org/search/?query={q}&searchtype=title"},
                {"label": "DBLP", "url": f"https://dblp.org/search?q={q}"},
                {"label": "OpenAlex", "url": f"https://openalex.org/works?search={q}"},
                {"label": "Crossref", "url": f"https://search.crossref.org/search/works?q={q}&from_ui=yes"},
            ]
        )

    steps: list[str] = []
    if result.get("retracted") or "RETRACTED" in issue_codes:
        steps.append(
            "Verify the retraction notice via the publisher DOI and replace or remove this citation."
            if lang == "en"
            else "立即通过出版商 DOI 核实撤稿声明，决定移除或替换该引用。"
        )
    if "ARXIV_NOT_FOUND" in issue_codes or "ARXIV_MISMATCH" in issue_codes:
        steps.append(
            "Verify the exact arXiv identifier on arxiv.org; do not keep an unverified or mismatched eprint ID."
            if lang == "en"
            else "前往 arxiv.org 核实精确的 arXiv 编号，切勿保留不存在或指向他文的编号。"
        )
    if "AUTHOR_MISMATCH" in issue_codes or "AUTHOR_ORDER_VARIANT" in issue_codes:
        steps.append(
            "Compare the full author roster on the publisher/PDF cover page against the BibTeX author list."
            if lang == "en"
            else "对照论文官方页面或 PDF 首页，逐一核对完整作者名单及姓名拼写顺序。"
        )
    if "TITLE_MISMATCH" in issue_codes or status == "NOT_FOUND":
        steps.append(
            "Search the exact quoted title and first author in Google Scholar / DBLP to confirm the work actually exists."
            if lang == "en"
            else "使用精确题名与第一作者在 Google Scholar / DBLP 检索，确认该文献是否真实存在。"
        )
    if "YEAR_DIFFERENCE" in issue_codes:
        steps.append(
            "Check whether the BibTeX entry mixes preprint submission year with formal conference/journal publication year."
            if lang == "en"
            else "检查是否混用了 arXiv 预印本年份与正式会议/期刊出版年份，统一选定引用版本。"
        )
    if not steps:
        steps.append(
            "Inspect the linked registry records and confirm title, authors, venue, and publication year match the cited PDF."
            if lang == "en"
            else "打开上方权威库链接，对照原始 PDF 核实题名、作者、发表场所与年份。"
        )

    if lang == "zh":
        summary = (
            f"条目 `{key}` 当前状态为「{status_label(status, lang)}」，风险等级「{risk_label(risk_lvl, lang)}」"
            + (f"（年份 {year}）" if year else "")
            + (f"；涉及问题：{', '.join(c for c in issue_codes if c)}。" if issue_codes else "。")
        )
    else:
        summary = (
            f"Entry `{key}` has status '{status_label(status, lang)}' and risk level '{risk_label(risk_lvl, lang)}'"
            + (f" (year {year})" if year else "")
            + (f"; issue codes: {', '.join(c for c in issue_codes if c)}." if issue_codes else ".")
        )

    return {
        "key": key,
        "mode": "deterministic",
        "summary": summary,
        "evidence_links": links,
        "next_steps": steps,
        "suggested_queries": queries,
    }


def investigate_reference(
    payload: dict[str, Any],
    *,
    jobs: AuditJobs | None = None,
    allow_private_provider: bool = False,
) -> dict[str, Any]:
    """Investigate an entry deterministically, or via an optional SSRF-guarded HTTP LLM."""
    lang = normalize_lang(payload.get("lang"))
    key = str(payload.get("key") or "").strip()
    entry = payload.get("entry") if isinstance(payload.get("entry"), dict) else {}
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}

    job_id = str(payload.get("job_id") or "").strip()
    if job_id and jobs is not None:
        snap = jobs.get(job_id)
        refs = (snap.get("report") or {}).get("references") or []
        if key:
            matched_ref = next((r for r in refs if r.get("key") == key), None)
            if matched_ref is not None:
                result = matched_ref
                if not entry:
                    entry = dict(matched_ref.get("original_fields") or {})
        elif refs:
            result = refs[0]
            key = str(result.get("key") or "")
            entry = dict(result.get("original_fields") or {})

    if not key:
        key = str(result.get("key") or entry.get("ID") or "unknown")

    base = _deterministic_investigation(key, entry, result, lang=lang)
    provider = payload.get("provider")
    if not (
        isinstance(provider, dict)
        and provider.get("enabled", True) is not False
        and provider.get("base_url")
        and provider.get("model")
    ):
        return base

    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    model = str(provider.get("model") or "").strip()
    api_key = str(provider.get("api_key") or "").strip()
    if "\n" in api_key or "\r" in api_key:
        raise ValueError("Invalid provider API key")
    _check_provider_url(base_url, allow_private_provider=allow_private_provider)

    endpoint = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    sys_prompt = (
        "You assist researchers auditing a suspicious citation. Use ONLY the provided evidence JSON. "
        'Never claim a paper is real or fabricated without evidence. Return JSON {"summary":"...","next_steps":["..."]}. '
        f"Respond in {'Chinese' if lang == 'zh' else 'English'}."
    )
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "key": key,
                        "entry": {k: v for k, v in entry.items() if not k.startswith("_")},
                        "status": result.get("status"),
                        "risk": result.get("hallucination_risk"),
                        "issues": result.get("issues"),
                        "checks": result.get("checks"),
                        "api_data": result.get("api_data"),
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    if not is_reasoning_model(model):
        body["temperature"] = 0
    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"CiteSieve/{__version__}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, hdrs: Any, newurl: str) -> Any:
            _check_provider_url(newurl, allow_private_provider=allow_private_provider)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    parsed_ep = urlsplit(endpoint)
    handlers: list[Any] = []
    if (parsed_ep.hostname or "").strip("[]").casefold() in _LOOPBACK_HOSTS:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(_SafeRedirect())
    opener = urllib.request.build_opener(*handlers)

    def _post_llm(req_body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            endpoint, data=json.dumps(req_body).encode("utf-8"), headers=headers, method="POST"
        )
        with opener.open(req, timeout=45) as resp:
            raw = resp.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("LLM response too large")
            return json.loads(raw.decode("utf-8"))

    try:
        try:
            data = _post_llm(body)
        except urllib.error.HTTPError as exc:
            if exc.code == 400 and "temperature" in body:
                data = _post_llm({k: v for k, v in body.items() if k != "temperature"})
            else:
                raise
        content = str(data["choices"][0]["message"]["content"]).strip()
        parsed_llm = extract_first_json_object(content)
        summary_txt = str(parsed_llm.get("summary") or base["summary"])
        llm_steps = parsed_llm.get("next_steps")
        steps = (
            [str(s) for s in llm_steps if str(s).strip()][:6]
            if isinstance(llm_steps, list) and llm_steps
            else base["next_steps"]
        )
        return {
            **base,
            "mode": "llm",
            "summary": summary_txt,
            "next_steps": steps,
        }
    except (urllib.error.URLError, OSError, KeyError, IndexError, TypeError, ValueError):
        # Fall back cleanly to deterministic guidance if external LLM fails
        return base


def _content_disposition_header(download_name: str) -> str:
    """Build an RFC 5987 safe, pure-ASCII Content-Disposition header for any UTF-8 filename."""
    cleaned = re.sub(r"[\r\n\x00]+", "", str(download_name or "citesieve-export")).strip()
    cleaned = cleaned.replace("/", "_").replace("\\", "_") or "citesieve-export"
    ascii_safe = re.sub(r'[^A-Za-z0-9._-]+', "_", cleaned).strip("._-")
    if not ascii_safe:
        suffix = Path(cleaned).suffix
        suffix_ascii = re.sub(r"[^A-Za-z0-9.]+", "", suffix)
        ascii_safe = f"citesieve-export{suffix_ascii}"
    if ascii_safe == cleaned and cleaned.isascii():
        return f'attachment; filename="{ascii_safe}"'
    encoded = quote(cleaned, safe="")
    return f"attachment; filename=\"{ascii_safe}\"; filename*=UTF-8''{encoded}"


def _normalize_allowed_origins(origins: list[str] | tuple[str, ...] | None) -> frozenset[str]:
    cleaned: set[str] = set()
    for raw in origins or ():
        val = str(raw or "").strip().rstrip("/")
        if not val:
            continue
        parsed = urlsplit(val)
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
            cleaned.add(f"{parsed.scheme.lower()}://{parsed.netloc.lower()}")
    return frozenset(cleaned)


class WorkbenchServer(ThreadingHTTPServer):
    """Multi-threaded local HTTP workbench server."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        cache_dir: Path | None = None,
        state_dir: Path | None = None,
        allow_private_provider: bool = False,
        web_dir: Path | None = None,
        allowed_origins: list[str] | tuple[str, ...] | None = None,
        request_timeout: float = REQUEST_SOCKET_TIMEOUT,
    ) -> None:
        self.token: str = secrets.token_urlsafe(32)
        self.allow_private_provider: bool = bool(allow_private_provider)
        self.cache_dir: Path | None = Path(cache_dir) if cache_dir is not None else None
        self.web_dir: Path = web_dir or (Path(__file__).resolve().parent.parent / "web")
        self.bind_host: str = str(address[0] or "127.0.0.1").strip("[]").casefold()
        self.allowed_origins: frozenset[str] = _normalize_allowed_origins(allowed_origins)
        hosts = set(_LOOPBACK_HOSTS)
        if self.bind_host not in _WILDCARD_BIND_HOSTS:
            hosts.add(self.bind_host)
        for origin in self.allowed_origins:
            parsed = urlsplit(origin)
            if parsed.hostname:
                hosts.add(parsed.hostname.strip("[]").casefold())
        self.allowed_hosts: frozenset[str] = frozenset(hosts)
        self.request_timeout: float = max(1.0, float(request_timeout))
        self.jobs = AuditJobs(cache_dir=self.cache_dir, state_dir=state_dir)
        super().__init__(address, _WorkbenchHandler)

    def server_close(self) -> None:
        super().server_close()
        self.jobs.close()


class _WorkbenchHandler(BaseHTTPRequestHandler):
    server: WorkbenchServer  # type: ignore[assignment]

    def setup(self) -> None:
        self.timeout = getattr(self.server, "request_timeout", REQUEST_SOCKET_TIMEOUT)
        super().setup()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(
        self,
        status: int,
        data: Any,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if status == 304:
            try:
                self.send_response(304)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", _CSP_HEADER)
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            return

        if isinstance(data, (dict, list)):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        elif isinstance(data, str):
            body = data.encode("utf-8")
        elif isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        else:
            body = str(data).encode("utf-8")

        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", _CSP_HEADER)
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Suppress client disconnect cleanly without sending duplicate 500 headers
            return

    def _send_error_json(self, status: int, message: str, code: str = "") -> None:
        payload: dict[str, Any] = {"error": message}
        if code:
            payload["code"] = code
        self._send(status, payload)

    def local_request(self) -> bool:
        """Verify Host and Origin against configured bind host and allowed origins.

        Preserves strict loopback-only checks when bound to 127.0.0.1 / localhost / ::1
        without explicit ``allowed_origins``.
        """
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return False
        try:
            parsed = urlsplit("http://" + host)
            hostname = parsed.hostname
            _ = parsed.port
        except ValueError:
            return False
        if not hostname:
            return False
        norm_hostname = hostname.strip("[]").casefold()
        bind_host = getattr(self.server, "bind_host", "127.0.0.1")
        allowed_hosts = getattr(self.server, "allowed_hosts", _LOOPBACK_HOSTS)
        allowed_origins = getattr(self.server, "allowed_origins", frozenset())

        if bind_host not in _WILDCARD_BIND_HOSTS and norm_hostname not in allowed_hosts:
            return False

        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            norm_origin = origin.rstrip("/").casefold()
            if origin == f"http://{host}" or norm_origin in allowed_origins:
                return True
            if bind_host not in _LOOPBACK_HOSTS and origin == f"https://{host}":
                return True
            return False
        return True

    def _check_token(self) -> bool:
        supplied = self.headers.get("X-CiteSieve-Token") or ""
        return bool(supplied) and secrets.compare_digest(supplied, self.server.token)

    def _read_json_body(
        self,
        *,
        allow_empty: bool = False,
        preview: bool = False,
        max_bytes: int | None = None,
    ) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or raw_len.strip() == "" or raw_len.strip() == "0":
            if allow_empty:
                return {}
            raise ValueError("Request body is required")
        try:
            size = int(raw_len)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header") from exc
        # Uploaded PDFs and archives expand by 4/3 when encoded for JSON.
        # Keep the decoded limit in intake and enforce tighter limits on other routes.
        envelope = 64 * 1024
        max_encoded = 4 * ((MAX_PROJECT_BYTES + 2) // 3)
        if preview:
            limit = max_encoded + envelope
        elif max_bytes is not None:
            limit = min(int(max_bytes), MAX_REQUEST_BYTES)
        else:
            limit = MAX_REQUEST_BYTES
        if size < 0 or size > limit:
            raise ValueError(f"Request body exceeds maximum size ({limit} bytes)")
        if size == 0:
            if allow_empty:
                return {}
            raise ValueError("Request body is empty")
        ctype = self.headers.get("Content-Type") or ""
        if "application/json" not in ctype.lower():
            raise ValueError("Content-Type must be application/json")
        raw = self.rfile.read(size)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Request body is not valid UTF-8 JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("Request JSON payload must be an object")
        if preview and size > MAX_REQUEST_BYTES:
            encoded = parsed.get("content_base64") or parsed.get("file_base64")
            if (
                not isinstance(encoded, str)
                or len(encoded) > max_encoded
                or size - len(encoded) > envelope
            ):
                raise ValueError("Oversized preview requires a bounded base64 upload")
        return parsed

    @staticmethod
    def _etag_matches(if_none_match: str, etag: str) -> bool:
        if not if_none_match:
            return False
        target = etag.strip()
        if target.startswith("W/"):
            target = target[2:].strip()
        for candidate in if_none_match.split(","):
            token = candidate.strip()
            if token == "*":
                return True
            if token.startswith("W/"):
                token = token[2:].strip()
            if token == target:
                return True
        return False

    def do_GET(self) -> None:
        try:
            if not self.local_request():
                self._send_error_json(403, "Localhost access only", code="FORBIDDEN_HOST")
                return
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except KeyError:
            self._send_error_json(404, "Job or resource not found", code="NOT_FOUND")
        except JobNotCompletedError as exc:
            self._send_error_json(409, str(exc), code="JOB_NOT_COMPLETED")
        except ValueError as exc:
            self._send_error_json(400, str(exc)[:400], code="BAD_REQUEST")
        except Exception:
            self._send_error_json(500, "Internal server error", code="INTERNAL_ERROR")

    def _handle_get(self) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/bootstrap":
            sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sec_fetch_site == "cross-site":
                self._send_error_json(
                    403,
                    "Cross-site bootstrap requests are forbidden",
                    code="FORBIDDEN_CROSS_SITE",
                )
                return
            self._send(
                200,
                {
                    "token": self.server.token,
                    "version": __version__,
                    "lang": DEFAULT_LANG,
                    "supported_langs": list(SUPPORTED_LANGS),
                    "capabilities": _capabilities(),
                    "recent_jobs": self.server.jobs.list_recent(limit=20),
                },
            )
            return

        if path == "/api/jobs" or path.startswith("/api/jobs/"):
            if not self._check_token():
                self._send_error_json(403, "Missing or invalid X-CiteSieve-Token", code="INVALID_TOKEN")
                return
            if path == "/api/jobs":
                self._send(200, {"jobs": self.server.jobs.list_recent(limit=None)})
                return
            parts = path.strip("/").split("/")
            # /api/jobs/<id>
            if len(parts) == 3:
                job_id = parts[2]
                cur_version = self.server.jobs.get_version(job_id)
                etag = f'"{job_id}-v{cur_version}"'
                if_none_match = self.headers.get("If-None-Match") or ""
                if self._etag_matches(if_none_match, etag):
                    self._send(304, b"", extra_headers={"ETag": etag})
                    return
                since_raw = (query.get("since_version") or [""])[0].strip()
                if since_raw:
                    try:
                        since_ver = int(since_raw)
                    except ValueError as exc:
                        raise ValueError("since_version must be an integer") from exc
                    if cur_version <= since_ver:
                        self._send(304, b"", extra_headers={"ETag": etag})
                        return
                snap = self.server.jobs.get(job_id)
                snap_etag = f'"{job_id}-v{snap.get("version", cur_version)}"'
                self._send(200, snap, extra_headers={"ETag": snap_etag})
                return
            # /api/jobs/<id>/compare/<other_id>
            if len(parts) == 5 and parts[3] == "compare":
                parent_id = parts[2]
                child_id = parts[4]
                self._send(200, self.server.jobs.compare_jobs(parent_id, child_id))
                return
            # /api/jobs/<id>/export/<fmt>
            if len(parts) == 5 and parts[3] == "export":
                job_id = parts[2]
                fmt = parts[4]
                lang = normalize_lang((query.get("lang") or [DEFAULT_LANG])[0])
                payload_bytes, content_type, download_name = self.server.jobs.export(
                    job_id, fmt, lang=lang
                )
                self._send(
                    200,
                    payload_bytes,
                    content_type=content_type,
                    extra_headers={
                        "Content-Disposition": _content_disposition_header(download_name)
                    },
                )
                return
            self._send_error_json(404, "Endpoint not found", code="NOT_FOUND")
            return

        if path == "/api/sources/health":
            if not self._check_token():
                self._send_error_json(403, "Missing or invalid X-CiteSieve-Token", code="INVALID_TOKEN")
                return
            timeout = float((query.get("timeout") or ["5.0"])[0])
            timeout = max(1.0, min(timeout, 30.0))
            grobid_url = str(
                (query.get("grobid_url") or [""])[0] or os.environ.get("CITESIEVE_GROBID_URL") or ""
            ).strip()
            rt = sources.Runtime(cache_dir=self.server.cache_dir)
            self._send(
                200,
                sources.check_sources_health(timeout=timeout, runtime=rt, grobid_url=grobid_url),
            )
            return

        static_map = {
            "/": "index.html",
            "/index.html": "index.html",
            "/i18n.js": "i18n.js",
            "/helpers.js": "helpers.js",
            "/app.js": "app.js",
            "/batch.js": "batch.js",
            "/review.js": "review.js",
            "/pdf.js": "pdf.js",
            "/pdf.min.mjs": "pdf.min.mjs",
            "/pdf.worker.min.mjs": "pdf.worker.min.mjs",
            "/style.css": "style.css",
            "/demo.json": "demo.json",
        }
        if path in static_map:
            asset = self.server.web_dir / static_map[path]
            if not asset.is_file():
                self._send_error_json(404, "Static asset not found", code="NOT_FOUND")
                return
            mime = (
                "text/javascript"
                if asset.suffix == ".mjs"
                else mimetypes.guess_type(str(asset))[0] or "application/octet-stream"
            )
            if mime.startswith("text/") or mime in {"application/javascript", "text/javascript"}:
                mime = f"{mime}; charset=utf-8"
            self._send(200, asset.read_bytes(), content_type=mime)
            return

        self._send_error_json(404, "Page or endpoint not found", code="NOT_FOUND")

    def do_POST(self) -> None:
        try:
            if not self.local_request():
                self._send_error_json(403, "Localhost access only", code="FORBIDDEN_HOST")
                return
            if not self._check_token():
                self._send_error_json(403, "Missing or invalid X-CiteSieve-Token", code="INVALID_TOKEN")
                return
            self._handle_post()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except KeyError:
            self._send_error_json(404, "Job or key not found", code="NOT_FOUND")
        except (sources.ApiRequestError, sources.SourceNotFound) as exc:
            self._send_error_json(502, str(exc)[:400], code="BAD_GATEWAY")
        except RevisionConflictError as exc:
            self._send_error_json(409, str(exc), code="REVISION_CONFLICT")
        except JobNotCompletedError as exc:
            self._send_error_json(409, str(exc), code="JOB_NOT_COMPLETED")
        except JobActiveError as exc:
            self._send_error_json(409, str(exc), code="JOB_ACTIVE")
        except (ValueError, TypeError, UnicodeError) as exc:
            self._send_error_json(400, str(exc)[:400], code="BAD_REQUEST")
        except Exception:
            self._send_error_json(500, "Internal server error", code="INTERNAL_ERROR")

    def _handle_post(self) -> None:
        path = urlsplit(self.path).path

        if path == "/api/preview":
            payload = self._read_json_body(preview=True)
            payload["allow_private_provider"] = self.server.allow_private_provider
            if payload.get("arxiv_id") or payload.get("openreview_id") or payload.get("pdf_url"):
                rt = sources.Runtime(cache_dir=self.server.cache_dir)
                try:
                    with sources.use_runtime(rt):
                        self._send(200, preview_input(payload))
                except (OSError, RuntimeError) as exc:
                    self._send_error_json(502, str(exc)[:400], code="BAD_GATEWAY")
            else:
                self._send(200, preview_input(payload))
            return

        if path == "/api/jobs":
            payload = self._read_json_body(allow_empty=False, max_bytes=MAX_JOB_BODY_BYTES)
            job_id = self.server.jobs.start(payload)
            snap = self.server.jobs.get(job_id)
            self._send(202, {"id": job_id, "status": snap["status"], "job": snap})
            return

        if path == "/api/sources/health":
            payload = self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
            timeout = float(payload.get("timeout", 5.0))
            timeout = max(1.0, min(timeout, 30.0))
            settings = payload.get("settings") or {}
            grobid_url = str(
                payload.get("grobid_url")
                or settings.get("grobid_url")
                or os.environ.get("CITESIEVE_GROBID_URL")
                or ""
            ).strip()
            rt = sources.Runtime(
                openalex_key=str(settings.get("openalex_key") or ""),
                semantic_scholar_key=str(settings.get("semantic_scholar_key") or ""),
                github_token=str(settings.get("github_token") or ""),
                email=str(settings.get("email") or ""),
                cache_dir=self.server.cache_dir,
            )
            self._send(
                200,
                sources.check_sources_health(timeout=timeout, runtime=rt, grobid_url=grobid_url),
            )
            return

        if path == "/api/assist/investigate":
            payload = self._read_json_body(allow_empty=False, max_bytes=MAX_CONTROL_BODY_BYTES)
            result = investigate_reference(
                payload,
                jobs=self.server.jobs,
                allow_private_provider=self.server.allow_private_provider,
            )
            self._send(200, result)
            return

        if path.startswith("/api/jobs/"):
            parts = path.strip("/").split("/")
            if len(parts) == 4:
                job_id, action = parts[2], parts[3]
                if action == "delete":
                    self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(200, self.server.jobs.delete(job_id))
                    return
                if action == "cancel":
                    self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(200, self.server.jobs.cancel(job_id))
                    return
                if action == "continue":
                    payload = self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(202, self.server.jobs.continue_followup(job_id, payload))
                    return
                if action == "resume":
                    payload = self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(202, self.server.jobs.resume(job_id, payload))
                    return
                if action == "revise":
                    payload = self._read_json_body(allow_empty=False, max_bytes=MAX_CONTROL_BODY_BYTES)
                    outcome = self.server.jobs.revise(job_id, payload)
                    status_code = 202 if outcome.get("child_job_id") else 200
                    self._send(status_code, outcome)
                    return
                if action == "ack":
                    payload = self._read_json_body(allow_empty=False, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(200, self.server.jobs.acknowledge(job_id, payload))
                    return
                if action == "enrich":
                    payload = self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(200, self.server.jobs.enrich(job_id, payload))
                    return
                if action == "claims":
                    payload = self._read_json_body(allow_empty=True, max_bytes=MAX_CONTROL_BODY_BYTES)
                    self._send(
                        200,
                        self.server.jobs.check_claims(
                            job_id,
                            payload,
                            allow_private_provider=self.server.allow_private_provider,
                        ),
                    )
                    return

        self._send_error_json(404, "Endpoint not found", code="NOT_FOUND")


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    cache_dir: Path | None = None,
    state_dir: Path | None = None,
    allow_private_provider: bool = False,
    allowed_origins: list[str] | tuple[str, ...] | None = None,
    request_timeout: float = REQUEST_SOCKET_TIMEOUT,
) -> ThreadingHTTPServer:
    """Create a configured local WorkbenchServer (does NOT trigger network index downloads)."""
    return WorkbenchServer(
        (host, int(port)),
        cache_dir=cache_dir,
        state_dir=state_dir,
        allow_private_provider=allow_private_provider,
        allowed_origins=allowed_origins,
        request_timeout=request_timeout,
    )


__all__ = [
    "MAX_CONTROL_BODY_BYTES",
    "MAX_JOB_BODY_BYTES",
    "REQUEST_SOCKET_TIMEOUT",
    "WorkbenchServer",
    "create_server",
    "investigate_reference",
]
