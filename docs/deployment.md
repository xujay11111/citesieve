# CiteSieve Deployment, API Keys, GROBID & Security Guide

CiteSieve runs **locally out-of-the-box with zero configuration** against public scholarly APIs. This guide covers optional API keys for higher rate limits on large manuscripts, building the optional local ACL Anthology index, optional self-hosted GROBID PDF extraction, running the Web Workbench on shared lab servers, pre-commit integration, and CiteSieve's security boundaries.

---

## 1. Environment Variables & API Quotas

Credentials are isolated per host inside `citesieve.sources.Runtime.credential_for(host)`. When using the Web Workbench, **leaving key fields blank in the Settings modal automatically falls back to server environment variables** rather than shadowing them.

| Variable | Target Host | Why Configure It |
| --- | --- | --- |
| `OPENALEX_API_KEY` | `api.openalex.org` | Avoids shared public rate limits (`HTTP 429`) when auditing 30+ references or running on shared lab IP addresses (cuts 77-ref cold runs from ~1m52s to under 60s). |
| `CITESIEVE_EMAIL` (or `CROSSREF_MAILTO`) | `api.crossref.org` / `api.openalex.org` | Routes Crossref & OpenAlex queries into the faster **Polite Pool** via `mailto` / `User-Agent`. |
| `SEMANTIC_SCHOLAR_API_KEY` | `api.semanticscholar.org` | Raises Semantic Scholar Graph API throughput; per-key cooldown isolation ensures one rate-limited key never blocks another. |
| `GITHUB_TOKEN` | `api.github.com` / `raw.githubusercontent.com` | Raises GitHub REST API limit from 60 req/hr to 5,000 req/hr when auditing `@software` repositories (`CITATION.cff` & releases). |
| `CITESIEVE_GROBID_URL` | User-hosted GROBID | Optional URL (e.g. `http://127.0.0.1:8070`) for high-accuracy TEI-XML PDF reference parsing when LaTeX `.bib`/`.bbl` source is unavailable. |

### Example Shell Configuration (Linux / macOS)

```bash
export OPENALEX_API_KEY="your-openalex-key"
export SEMANTIC_SCHOLAR_API_KEY="your-s2-key"
export GITHUB_TOKEN="ghp_your_token"
export CITESIEVE_EMAIL="researcher@university.edu"
# Optional high-accuracy PDF parser:
export CITESIEVE_GROBID_URL="http://127.0.0.1:8070"

# Verify configuration and probe reachability across all 11 sources (+ optional GROBID)
citesieve doctor --timeout 5
```

> **Cache Hygiene**: Disk cache keys strip `api_key` query parameters before hashing, so API keys are never written into cache filenames or cached metadata records.

---

## 2. Optional Self-Hosted GROBID for High-Accuracy PDF Parsing

For manuscripts with `.zip` / `.bib` / `.bbl` or `arxiv:<id>` source packages, CiteSieve parses structured citations directly without needing GROBID. If you frequently audit **PDF-only submissions** (e.g. OpenReview camera-ready PDFs or journal proofs), running a local GROBID container significantly improves reference splitting and field extraction:

```bash
docker run --rm --init -p 127.0.0.1:8070:8070 lfoppiano/grobid:0.8.1
```

Then either pass `--grobid-url http://127.0.0.1:8070`, set `CITESIEVE_GROBID_URL`, or enter the URL in the Web Workbench **Settings** modal. If GROBID is unreachable or omitted, CiteSieve seamlessly falls back to built-in static PDF extraction with a clear diagnostic note.

You can also run the Web Workbench (with an optional GROBID sidecar) via the included `Dockerfile` and `docker-compose.yml`:

```bash
# Workbench only (bound to 127.0.0.1:8765)
docker compose up --build

# Workbench + optional GROBID sidecar
docker compose --profile grobid up --build
```

---

## 3. Optional Local ACL Anthology Index (`citesieve index update`)

CiteSieve **never downloads bulk indices silently** during normal `check` or `serve` startup. If your manuscripts heavily cite ACL / EMNLP / NAACL / EACL / TACL papers and you want millisecond offline matching, build the local SQLite FTS5 index explicitly:

```bash
citesieve index update
```

- By default the index is stored at `~/.cache/citesieve/acl_anthology.sqlite3` (or inside your configured cache directory).
- If the index is absent, `search_acl_anthology` returns `[]` cleanly without making network calls, and other sources (Crossref, OpenAlex, Semantic Scholar, DBLP) still cover ACL venues.
- Run `citesieve doctor` or click **Check Sources Health** in the Web Workbench Settings modal to verify `ACL Anthology FTS5`, `Europe PMC (BioMed)`, `Open Library (Books)`, and optional `GROBID PDF` readiness.

---

## 4. Running the Web Workbench on Remote / Lab Servers

For privacy and CSRF safety, `citesieve serve` binds strictly to loopback (`127.0.0.1`) by default:

```bash
citesieve serve --host 127.0.0.1 --port 8765
```

### Option A: SSH Local Port Forwarding (Recommended)

From your laptop, forward remote `127.0.0.1:8765` to your local browser:

```bash
ssh -N -L 8765:127.0.0.1:8765 user@lab-server.example.edu
```

Then open `http://127.0.0.1:8765` on your laptop.

### Option B: VS Code / Cursor Remote-SSH Port Forwarding

1. Connect to the lab server via Remote-SSH.
2. Start `citesieve serve --port 8765` in the integrated terminal.
3. Open the **Ports** panel, confirm port `8765` is forwarded to `localhost:8765`, and click **Open in Browser**.

### Useful Server Flags

```bash
# Disable local disk query cache (always fetch fresh metadata)
citesieve serve --no-cache

# Allow optional AI assist HTTP provider hosted on an internal lab RFC1918 subnet
citesieve serve --allow-private-provider
```

---

## 5. Pre-commit Hook & GitHub Action Integration

### Pre-commit Hook

To catch broken or fabricated citations before they are committed to a LaTeX repository, add `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/xujay11111/citesieve
    rev: 1e31db4713c6d08770de86afd9971aab506ddd39
    hooks:
      - id: citesieve-changed
```

This invokes `citesieve check --changed-only --fail-on high` strictly on BibTeX entries modified in the staged commit.

### GitHub Action

```yaml
jobs:
  citesieve:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0  # Required when changed-only: true diffs against GITHUB_BASE_REF
      - uses: xujay11111/citesieve@1e31db4713c6d08770de86afd9971aab506ddd39
        with:
          path: main.tex
          lang: en
          fail-on: high
          changed-only: "true"
```

> **Note**: Always set `fetch-depth: 0` on `actions/checkout@v4` whenever `changed-only: true` is enabled so `git diff` can resolve the pull request base commit (`GITHUB_BASE_REF`). To pin a specific PyPI release inside the action, pass `citesieve-version: "==0.3.0b1"`; leaving it empty installs from the checked-out action repository.

---

## 6. Security Boundaries & Hardening

CiteSieve is designed to handle untrusted `.zip`/`.tar.gz` archives, external bibliography URLs, and optional local HTTP services safely:

1. **Loopback-Only Workbench & Token Auth**:
   - Default binding is `127.0.0.1`. `Host` validation accepts only `127.0.0.1`, `localhost`, and `::1`, and `Origin` (when sent by browsers) must match `http://<Host>`.
   - All mutating `POST` endpoints and job-scoped `GET` endpoints (`/api/jobs/<id>`, `/api/jobs/<id>/export/<fmt>`, `/api/jobs/<id>/enrich`, `/api/jobs/<id>/claims`, `/api/jobs/<id>/compare/<other>`) require the per-session `X-CiteSieve-Token` issued by `GET /api/bootstrap`.
   - Strict `Content-Security-Policy` (`style-src 'self'; script-src 'self'`, zero inline `style=` attributes) and `Cache-Control: no-store` headers are applied, and the Web Workbench loads **zero external CDN scripts, stylesheets, or fonts**.
   - API keys entered in the Settings modal remain in page memory only and are never saved to `localStorage`.
2. **SSRF & Redirect Protection (`citesieve.sources.http`)**:
   - Uses per-call `urllib.request.build_opener(...)` (never mutates global `urllib` openers) with HTTP `301`/`302`/`303`/`307`/`308` redirect validation.
   - Restricts schemes strictly to `http` / `https` and blocks loopback, RFC1918 private networks, link-local / cloud metadata (`169.254.0.0/16`), multicast, and unspecified addresses on **both initial requests and every redirect hop**.
   - Enforces bounded chunked response reads (`max_bytes`, 5 MB default for JSON/API calls, 2 MB for HTML/text, 50 MB for archive/PDF downloads).
   - Optional AI assist provider URLs and GROBID endpoints always block `169.254.0.0/16` cloud metadata; AI assist URLs allow loopback and public HTTPS by default and block private RFC1918 subnets unless `--allow-private-provider` is explicitly enabled.
   - LLM claim-consistency checks enforce mandatory quote grounding against the fetched public abstract, automatically downgrading ungrounded quotes to `UNVERIFIED` (`GROUNDING_FAILED`).
3. **Safe Streaming Archive Extraction & Path Containment (`citesieve.project`)**:
   - `.zip` uploads and arXiv `.tar.gz` source bundles are streamed in 64 KB chunks while counting **actual decompressed bytes** (immune to spoofed archive headers), aborting and cleaning up immediately if `MAX_PROJECT_BYTES` (50 MB) or `max_files` (500) is exceeded.
   - Rejects symlinks, hardlinks, device files, absolute paths, and `..` path traversal, and enforces `upload_root` containment during LaTeX `\input`/`\include`/`\subfile`/`\import` traversal.
4. **Hardened Metadata Parsing & CSV Export**:
   - `CITATION.cff` YAML parsing enforces strict node/depth caps and rejects YAML aliases/merge keys.
   - CSV review-plan exports sanitize leading formula characters (`=`, `+`, `-`, `@`, `\t`, `\r`, `\n`) against spreadsheet formula injection.
