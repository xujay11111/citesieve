# CiteGuard Deployment, API Keys & Security Guide

CiteGuard runs **locally out-of-the-box with zero configuration** against public scholarly APIs. This guide covers optional API keys for higher rate limits on large manuscripts, building the optional local ACL Anthology index, running the Web Workbench on shared lab servers, and CiteGuard's security boundaries.

---

## 1. Environment Variables & API Quotas

Credentials are isolated per host inside `citeguard.sources.Runtime.credential_for(host)`. When using the Web Workbench, **leaving key fields blank in the Settings modal automatically falls back to server environment variables** rather than shadowing them.

| Variable | Target Host | Why Configure It |
| --- | --- | --- |
| `OPENALEX_API_KEY` | `api.openalex.org` | Avoids shared public rate limits (`HTTP 429`) when auditing 30+ references or running on shared lab IP addresses. |
| `CITEGUARD_EMAIL` (or `CROSSREF_MAILTO`) | `api.crossref.org` / `api.openalex.org` | Routes Crossref & OpenAlex queries into the faster **Polite Pool** via `mailto` / `User-Agent`. |
| `SEMANTIC_SCHOLAR_API_KEY` | `api.semanticscholar.org` | Raises Semantic Scholar Graph API throughput; per-key cooldown isolation ensures one rate-limited key never blocks another. |
| `GITHUB_TOKEN` | `api.github.com` / `raw.githubusercontent.com` | Raises GitHub REST API limit from 60 req/hr to 5,000 req/hr when auditing `@software` repositories (`CITATION.cff` & releases). |

### Example Shell Configuration (Linux / macOS)

```bash
export OPENALEX_API_KEY="your-openalex-key"
export SEMANTIC_SCHOLAR_API_KEY="your-s2-key"
export GITHUB_TOKEN="ghp_your_token"
export CITEGUARD_EMAIL="researcher@university.edu"

# Verify configuration and probe reachability across all sources
citeguard doctor --timeout 5
```

> **Cache Hygiene**: Disk cache keys strip `api_key` query parameters before hashing, so API keys are never written into cache filenames or cached metadata records.

---

## 2. Optional Local ACL Anthology Index (`citeguard index update`)

CiteGuard **never downloads bulk indices silently** during normal `check` or `serve` startup. If your manuscripts heavily cite ACL / EMNLP / NAACL / EACL / TACL papers and you want millisecond offline matching, build the local SQLite FTS5 index explicitly:

```bash
citeguard index update
```

- By default the index is stored at `~/.cache/citeguard/acl_anthology.sqlite3` (or inside your configured cache directory).
- If the index is absent, `search_acl_anthology` returns `[]` cleanly without making network calls, and other sources (Crossref, OpenAlex, Semantic Scholar, DBLP) still cover ACL venues.
- Run `citeguard doctor` or click **Check Sources Health** in the Web Workbench Settings modal to verify `ACL Anthology FTS5` readiness.

---

## 3. Running the Web Workbench on Remote / Lab Servers

For privacy and CSRF safety, `citeguard serve` binds strictly to loopback (`127.0.0.1`) by default:

```bash
citeguard serve --host 127.0.0.1 --port 8765
```

### Option A: SSH Local Port Forwarding (Recommended)

From your laptop, forward remote `127.0.0.1:8765` to your local browser:

```bash
ssh -N -L 8765:127.0.0.1:8765 user@lab-server.example.edu
```

Then open `http://127.0.0.1:8765` on your laptop.

### Option B: VS Code / Cursor Remote-SSH Port Forwarding

1. Connect to the lab server via Remote-SSH.
2. Start `citeguard serve --port 8765` in the integrated terminal.
3. Open the **Ports** panel, confirm port `8765` is forwarded to `localhost:8765`, and click **Open in Browser**.

### Useful Server Flags

```bash
# Disable local disk query cache (always fetch fresh metadata)
citeguard serve --no-cache

# Allow optional AI assist HTTP provider hosted on an internal lab RFC1918 subnet
citeguard serve --allow-private-provider
```

---

## 4. Security Boundaries & Hardening

CiteGuard is designed to handle untrusted `.zip` archives, external bibliography URLs, and optional local HTTP services safely:

1. **Loopback-Only Workbench & Token Auth**:
   - Default binding is `127.0.0.1`. `Host` validation accepts only `127.0.0.1`, `localhost`, and `::1`, and `Origin` (when sent by browsers) must match `http://<Host>`.
   - All mutating `POST` endpoints and job-scoped `GET` endpoints (`/api/jobs/<id>`, `/api/jobs/<id>/export/<fmt>`) require the per-session `X-CiteGuard-Token` issued by `GET /api/bootstrap`.
   - Strict `Content-Security-Policy` and `Cache-Control: no-store` headers are applied, and the Web Workbench loads **zero external CDN scripts, stylesheets, or fonts**.
   - API keys entered in the Settings modal remain in page memory only and are never saved to `localStorage`.
2. **SSRF & Redirect Protection (`citeguard.sources.http`)**:
   - Uses per-call `urllib.request.build_opener(...)` (never mutates global `urllib` openers).
   - Restricts schemes strictly to `http` / `https` and blocks loopback, RFC1918 private networks, link-local / cloud metadata (`169.254.0.0/16`), multicast, and unspecified addresses on **both initial requests and every redirect hop**.
   - Enforces bounded chunked response reads (`max_bytes`, 5 MB default for JSON/API calls, 2 MB for HTML/text).
   - Optional AI assist provider URLs permit loopback (`127.0.0.1` / `localhost` / `::1`) and public HTTPS endpoints by default, always block `169.254.0.0/16`, and block private RFC1918 subnets unless `--allow-private-provider` is explicitly enabled.
3. **Safe Streaming ZIP Extraction & Path Containment (`citeguard.project.intake`)**:
   - `.zip` uploads are streamed in 64 KB chunks while counting **actual decompressed bytes** (immune to spoofed `ZipInfo.file_size`), aborting and cleaning up immediately if `MAX_PROJECT_BYTES` (50 MB) or `max_files` (500) is exceeded.
   - Rejects symlinks, absolute paths, and `..` path traversal, and enforces `upload_root` containment during LaTeX `\input`/`\include`/`\subfile`/`\import` traversal.
4. **Hardened Metadata Parsing & CSV Export**:
   - `CITATION.cff` YAML parsing enforces strict node/depth caps and rejects YAML aliases/merge keys.
   - CSV review-plan exports sanitize leading formula characters (`=`, `+`, `-`, `@`, `\t`, `\r`, `\n`) against spreadsheet formula injection.
