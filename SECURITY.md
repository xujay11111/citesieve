# Security & Privacy Policy

CiteSieve is built for unpublished academic manuscripts under peer review. Protecting manuscript confidentiality, preventing server-side request forgery (SSRF), and safely parsing untrusted archives are first-class architectural invariants.

---

## 1. Local-First, Zero-Telemetry Guarantee

- **No central relay server or telemetry**: CiteSieve runs 100% locally in pure Python on your workstation or lab server. It collects zero analytics, crash reports, or usage telemetry.
- **Minimal outbound data**:
  - Core metadata verification sends **only bibliographic metadata queries** (titles, DOIs, arXiv IDs, ISBNs, or citation URLs) directly to public scholarly APIs (Crossref, DataCite, OpenAlex, arXiv, OpenReview, DBLP, Semantic Scholar, Europe PMC, Open Library, GitHub).
  - Full manuscript `.tex` prose is **never transmitted** to external registries.
  - Optional features that transmit manuscript snippets or PDFs — specifically user-configured HTTP LLM endpoints (optional PDF extraction / `--check-claims` / investigation) and user-configured GROBID servers (`--grobid-url` / `CITESIEVE_GROBID_URL`) — are **opt-in and disabled by default**.
- **Zero API-key persistence on disk**:
  - Keys entered in the Web Workbench Settings modal live strictly in browser page memory and are **never** persisted to `localStorage` or job snapshot files.
  - Disk query cache keys (`citesieve.sources.runtime.cache_key`) strip `api_key` query parameters prior to hashing so secrets never appear in cache paths or cached payloads.
  - Credentials are isolated per host via `Runtime.credential_for(host)` and stripped on cross-host HTTP redirects.

---

## 2. Implemented Security Boundaries

| Attack Surface | Implemented Defense | Location |
| --- | --- | --- |
| **Local Workbench CSRF / Drive-By Access** | Binds to `127.0.0.1` by default; enforces `Host ∈ {127.0.0.1, localhost, ::1}` and matching `Origin` inside `try/except`; requires per-session `X-CiteSieve-Token` (constant-time `secrets.compare_digest`) on all `POST` and job-scoped `GET` routes; enforces `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`. | `src/citesieve/workflow/server.py` |
| **XSS / Content Injection** | Strict `Content-Security-Policy` (`default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'`), zero external CDN assets, zero inline `style=` / script handlers, safe DOM construction (`textContent`), and `http:`/`https:`-only URL validation. | `src/citesieve/web/`, `src/citesieve/workflow/html_report.py` |
| **SSRF & Malicious Redirects** | Per-call `urllib.request.build_opener(...)` (never mutates global openers); restricts schemes to `http`/`https`; resolves and blocks loopback, RFC1918 private networks, link-local / cloud metadata (`169.254.0.0/16`), multicast, and unspecified addresses on **both initial requests and every redirect hop** (including HTTP `301`/`302`/`303`/`307`/`308`). Enforces bounded chunked response reads (`max_bytes`). | `src/citesieve/sources/http.py` |
| **Optional LLM & GROBID Provider URLs** | Always blocks cloud metadata / link-local (`169.254.0.0/16`), multicast, and unspecified addresses. LLM provider URLs permit loopback (`127.0.0.1`/`localhost`/`::1`) and public HTTPS by default, blocking private RFC1918 subnets unless `--allow-private-provider` is explicitly passed. | `src/citesieve/project/intake.py`, `src/citesieve/project/grobid.py`, `src/citesieve/workflow/claims.py` |
| **ZIP / Tar Bombs & Path Traversal** | Streaming 64 KB chunked decompression accounting **actual extracted bytes** (immune to spoofed `ZipInfo.file_size` or tar headers); immediate abort + `shutil.rmtree` cleanup on exceeding `MAX_PROJECT_BYTES` (50 MB) or `max_files` (500); rejects symlinks, hardlinks, device files, absolute paths, and `..` traversal; enforces `upload_root` containment during LaTeX `\input`/`\include`/`\subfile`/`\import` traversal. | `src/citesieve/project/intake.py`, `src/citesieve/project/arxiv_source.py`, `src/citesieve/project/latex.py` |
| **XML External Entities (XXE)** | Rejects `<!DOCTYPE` / entity declarations before parsing GROBID TEI-XML responses. | `src/citesieve/project/grobid.py` |
| **YAML Bombs (`CITATION.cff`)** | Custom hardened `_CffLoader` enforcing strict node/depth caps and rejecting YAML aliases, merge keys, and duplicate keys. | `src/citesieve/sources/software.py` |
| **CSV Formula Injection** | Prefixes cells starting with `=`, `+`, `-`, `@`, `\t`, `\r`, or `\n` with `'` in CSV exports. | `src/citesieve/core/review_plan.py`, `src/citesieve/workflow/batch.py` |
| **LLM Hallucinated Claim Quotes** | Mandatory verbatim or ≥88% fuzzy substring grounding verification against the fetched public abstract; ungrounded quotes are automatically downgraded to `UNVERIFIED` (`GROUNDING_FAILED`). | `src/citesieve/workflow/claims.py` |

---

## 3. Supported Versions

| Version | Supported |
| --- | --- |
| `0.3.x` | Yes (current beta) |
| `0.2.x` | Yes |
| `0.1.x` | Security fixes backported for critical issues |

---

## 4. Reporting a Vulnerability

If you discover a security vulnerability (SSRF bypass, archive extraction escape, XSS in HTML reports or the Web Workbench, token bypass, or secret leakage):

1. **Please do NOT open a public GitHub issue** with exploit details before maintainers have had a chance to patch it.
2. Report privately via **GitHub Security Advisories** (`Security` → `Advisories` → `Report a vulnerability`) on [`https://github.com/xujay11111/citesieve`](https://github.com/xujay11111/citesieve), or contact the maintainer privately with:
   - Affected version and component (e.g., `sources/http.py`, `project/arxiv_source.py`, `web/app.js`);
   - Minimal offline reproduction steps or proof-of-concept;
   - Impact assessment and suggested remediation (if known).
3. We aim to acknowledge vulnerability reports within **72 hours** and coordinate a fix and disclosure timeline promptly.
