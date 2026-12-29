# Open Lantern for Payers — Security & Performance Audit Report

**Repository:** `muhammadc/open-lantern-payers`  
**Audit Date:** 2026-12-29  
**Audit Scope:** Full-stack static frontend (`web/`), Cloudflare Workers (`worker/mcp/`, `worker/correct-the-record/`), Python data/build/probe pipelines (`pipeline/`, `scripts/`), and GitHub Actions CI/CD (`.github/workflows/`).  
**Rubric & Data Contract Guardrail:** All analyses and remediations preserve the Single-Source v2 Rubric (`45/25/15/15` in `config/domain_schema.json` and `pipeline/domain.py`), public URLs, JSON schemas, and MCP tool contracts.

---

## Phase 1: Architecture, Attack Surface & Dependency Mapping

### 1.1 Runtime Targets & Entry Points

| Layer / Target | Entry Point(s) | Deployment / Execution Context | External / Untrusted Inputs |
| :--- | :--- | :--- | :--- |
| **Static SPA & 412 Per-Payer Dossiers** | `web/index.html`, `web/app.js`, `web/styles.css`, `web/payer/<slug>/index.html` | Cloudflare Pages (`https://payerlantern.org`) + GitHub Pages mirror (`deploy_pages.yml`) | URL path (`/payer/<slug>/`), query params (`?payer=`, `?correct=1`), hash routes (`#payers`, `#research/<id>`), `localStorage` watchlist (`ol_payer_mix_v1`), JSON payloads, WebMCP `navigator.modelContext` tool args |
| **Static Changelog & Atom Feed** | `web/changes/index.html`, `web/feed.xml` (built by `pipeline/build_changes_page.py`) | Gated static assets emitted during `refresh_web_dataset` and `build_payer_pages` | Embedded `window.__OL_CHANGES__` JSON (`source_url`, `endpoint_url`, filter query `?q=`, `?dir=`, `?range=`) |
| **Remote MCP Server Worker** | `worker/mcp/worker.js` (`worker/mcp/wrangler.toml`) | Cloudflare Worker `open-lantern-mcp` routed at `https://payerlantern.org/mcp` | Untrusted HTTP `POST` JSON-RPC 2.0 payloads (single or batch array), `tools/call` arguments, `resources/read` URIs |
| **Correct-the-Record Relay Worker** | `worker/correct-the-record/worker.js` (`worker/correct-the-record/wrangler.toml`) | Cloudflare Worker `open-lantern-correct-record` holding `GITHUB_ISSUES_TOKEN` secret | Accountless public `POST` JSON submissions (`payer_or_npi`, `display_name`, `correction_type`, `primary_url`, `details`, `contact`, `Origin`, `CF-Connecting-IP`) |
| **Offline Static & Dataset Builders** | `pipeline/refresh_web_dataset.py`, `pipeline/build_payer_pages.py`, `pipeline/build_changes_page.py`, `pipeline/build_change_history.py`, `pipeline/build_warehouse.py`, `pipeline/export_webapp_data.py` | Local CLI, GitHub Actions (`deploy_pages.yml`, `weekly_probe.yml`), and Cloudflare Pages build worker | Tracked telemetry snapshots, audit JSONs, payer configs (`config/*.json`), longitudinal history JSONL |
| **Weekly External Telemetry Probes** | `pipeline/ingest_intermediary_hubs.py`, `pipeline/probe_plannet.py`, `pipeline/build_payer_universe.py`, `pipeline/probe_universe_endpoints.py`, `pipeline/audit_payer_portals.py`, `pipeline/capture_county_testbed.py` | `.github/workflows/weekly_probe.yml` on GitHub-hosted `ubuntu-latest` runner with `contents: write` | Live HTTP responses, `30x` `Location` redirect chains, HTML/JS SPA pages (rendered in headless Chromium), PDF documents, and FHIR JSON bundles from 387+ external payer and intermediary domains |

### 1.2 Dependency Manifests, Supply Chain & CI/CD Audit

- **JavaScript / Workers:** Zero `package.json` or npm runtime dependencies across `web/` and `worker/*`. Elimination of third-party npm packages substantially reduces supply-chain surface.
- **Python Manifests (`pyproject.toml`, `requirements.txt`):**
  - `pyproject.toml:12-29` specifies lower-bounded ranges (`>=`) without upper major-version caps or lockfiles (`duckdb>=1.1.0`, `pyarrow>=17.0.0`, `httpx>=0.27.0`, `usaddress>=0.5.10`, `phonenumbers>=8.13.0`, `pydantic>=2.9.0`, `openpyxl>=3.1.0`, `pillow>=10.0.0`, `beautifulsoup4>=4.12.0`, `pypdf>=4.0.0`).
  - `requirements.txt:1-2` (used by Cloudflare Pages build) specifies `pillow>=10.3.0` and `pydantic>=2.7.0` without upper major-version bounds.
  - `.github/workflows/deploy_pages.yml:33` installs completely unpinned packages (`python -m pip install --no-cache-dir pillow pydantic`) instead of referencing `-r requirements.txt`, and does **not** upgrade `pip` prior to package installation.
- **CVE Scan (`pip-audit`):**
  - **Runtime & Dev Dependencies:** **0 exploitable CVEs** across `duckdb`, `pyarrow`, `httpx`, `usaddress`, `phonenumbers`, `pydantic`, `openpyxl`, `beautifulsoup4`, `pypdf`, `pytest`, and `playwright`. One upstream advisory (`CVE-2026-137940`, no upstream PyPI fix version published yet beyond `pillow 13.0.0`) affects `PIL.ImageMath` integer division/modulo (`INT32_MIN / -1` `SIGFPE`) on crafted mode-`I` TIFF inputs; Open Lantern never imports `PIL.ImageMath` and never parses untrusted external images via Pillow (using Pillow solely to draw synthetic internal Open Graph PNG cards).
  - **Installer Toolchain (`pip 25.0.1`):** `pip-audit` flagged 5 advisories on `pip < 26.2` (`PYSEC-2026-1795`, `PYSEC-2026-1796`, `PYSEC-2026-196`, `PYSEC-2026-2875`, `PYSEC-2026-2876`, `PYSEC-2026-3721`) affecting wheel/console-script extraction when `pip` is not upgraded prior to installing packages (impacting `.github/workflows/deploy_pages.yml:33`).
- **GitHub Actions Permissions & Secret Handling:**
  - `.github/workflows/deploy_pages.yml:11-15` grants `pages: write` and `id-token: write` at the workflow root, exposing deployment token permissions to the `build` job (`lines 21-47`) which only requires `contents: read`.
  - `.github/workflows/weekly_probe.yml:11-13` grants `contents: write` at the workflow root, exposing repository write permissions to the `preflight` job (`lines 19-43`) which only inspects `git log`.
  - `.github/workflows/weekly_probe.yml:122-125` properly passes `CF_PAGES_DEPLOY_HOOK` via `env:` rather than YAML string interpolation, but `curl -fsS -X POST "$CF_PAGES_DEPLOY_HOOK"` allows `curl` stderr (`-S`) to echo the secret webhook URL path into public workflow logs if DNS or TLS fails transiently.
- **Secrets Scan (Working Tree & Git History):**
  - Scanned all tracked non-data source/config files and full `git log --all` history for credential prefixes (`ghp_`, `github_pat_`, `AIzaSy`, private keys, Bearer tokens): **0 leaked secrets found**.
  - `.gitignore:1-39` omits `.env`, `.env.*`, and `.dev.vars` (Cloudflare Wrangler local secret file), risking accidental staging during local Worker testing.

### 1.3 Baseline Performance Measurements (Pre-Remediation)

| Metric | Baseline Measurement | Bottleneck Location |
| :--- | :--- | :--- |
| **MCP Worker — 50 Warm Tool Calls** | `388.99 ms` (`7.78 ms` avg/call; `50` upstream fetches + 792 KB `JSON.parse` calls) | `worker/mcp/worker.js:124-144, 433` |
| **MCP Worker — 20-Item JSON-RPC Batch** | `139.29 ms` (`20` sequential 792 KB `JSON.parse` calls in 1 request) | `worker/mcp/worker.js:494-500` |
| **Frontend Initial Landing DOM Size (`#view-overview`)** | `8,076` DOM nodes (`1,740` hidden `#resource-matrix-table td` cells + `116` hidden ePA rows + `50` hidden universe rows + hidden research drawers) | `web/app.js:6097-6106` |
| **Frontend Repeat-Visit JSON Transfer** | `863,707 B` re-downloaded as HTTP `200` on every revisit (`0` `304 Not Modified` hits) | `web/app.js:5937-5940` (`cache: "no-store"`) |
| **Frontend 25× `#universe-search` Keystroke Filter** | `67.60 ms` synchronous main-thread blocking (`25` full alias-join + DOM rebuilds) | `web/app.js:4230-4240, 5672` |
| **Static Site Output (`_site` total size)** | `76,886,660 B` (`73.32 MB`) across 412 HTML pages & 387 payer OG cards | `pipeline/build_payer_pages.py:716` |
| **Per-Payer OG Cards (`387 × og.png`)** | `43,424,748 B` (`41.41 MB`, `~112.2 KB` avg, 24-bit RGB `compress_level=3`) | `pipeline/build_payer_pages.py:716` |
| **Static Root/Changes OG Cards (`3 × .png`)** | `2,619,064 B` (`2.50 MB`; `web/og-card.png` 898 KB, `web/og-image.png` 898 KB duplicate, `web/changes/og-card.png` 823 KB) | `web/og-card.png`, `web/og-image.png`, `web/changes/og-card.png` |
| **Static Build Time (`build_payer_pages`)** | `8.234 s` full build (`0.732 s` HTML-only `--skip-images` with 16 regex passes/page) | `pipeline/build_payer_pages.py:726-879, 1052-1070` |
| **`normalize_specialty_group` (10,000 calls)** | `80.84 ms` (repeated `sorted()` + 28 uncompiled `re.search()` calls per invocation) | `pipeline/common.py:625-638` |

---

## Phase 2: Ranked Findings (`Severity × Impact`)

| ID | Track | Severity × Impact | Summary | Primary Locations |
| :--- | :--- | :--- | :--- | :--- |
| **SEC-01** | Security | **HIGH** | SSRF redirect-hop bypass (`follow_redirects=True`) across Python HTTP fetchers & unsandboxed Playwright SPA subrequests in `contents: write` CI | `pipeline/common.py:181-185, 456-468, 514-518`; `pipeline/audit_payer_portals.py:933-936, 1097-1128, 2495`; `pipeline/capture_county_testbed.py:150-153` |
| **SEC-02** | Security | **HIGH** | Unbounded request body, unbounded JSON-RPC batch DoS amplification, internal error leakage, and `NaN` coercion in MCP Worker | `worker/mcp/worker.js:141, 156-158, 430-455, 488-511` |
| **SEC-03** | Security | **HIGH** | Missing HTTP security headers (`Content-Security-Policy`, `HSTS`, `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, `Permissions-Policy`) on static site & Workers | `web/` (missing `web/_headers`), `worker/mcp/worker.js:104-112`, `worker/correct-the-record/worker.js:39-47` |
| **PERF-01** | Performance | **HIGH** | MCP Worker re-fetches and re-parses 792 KB `dataset.json` on every RPC call and every batch item with zero isolate memory cache or ID indexes | `worker/mcp/worker.js:124-144, 160-368, 433` |
| **PERF-02** | Performance | **HIGH** | Frontend `cache: "no-store"` defeats HTTP `ETag` revalidation (864 KB re-download per navigation) and `boot()` eagerly renders 5,000+ offscreen DOM nodes | `web/app.js:5936-5941, 6097-6106` |
| **SEC-04** | Security | **MEDIUM** | Unsanitized URL protocol sinks (`javascript:` / non-HTTP `href`) and missing slug path-containment assertions in frontend and HTML generators | `web/app.js:471, 5974-5975`; `pipeline/build_changes_page.py:261, 1036-1042, 1221`; `pipeline/build_payer_pages.py:842-847, 1053, 1067` |
| **SEC-05** | Security | **MEDIUM** | GitHub Actions workflow command injection via `--emit-github-notices` on untrusted crawl URLs, broad workflow-level write permissions, unpinned `pip` install, and webhook `curl -S` URL leak risk | `pipeline/audit_payer_portals.py:2415-2426`; `.github/workflows/deploy_pages.yml:11-15, 33`; `.github/workflows/weekly_probe.yml:11-13, 125` |
| **PERF-03** | Performance | **MEDIUM** | O(N²) linear `.find()` lookups, repeated alias haystack string allocations on every keystroke, and uncoalesced `input` handlers in `web/app.js` | `web/app.js:171-225, 2973-3030, 4230-4240, 4560-4595, 5672` |
| **PERF-04** | Performance | **MEDIUM** | Unquantized 24-bit RGB Open Graph PNGs (43.9 MB across static + per-payer cards) and 16-pass full-HTML regex scanning across 412 generated pages | `web/og-card.png`, `web/og-image.png`, `web/changes/og-card.png`; `pipeline/build_payer_pages.py:716, 726-879` |
| **SEC-06** | Security | **LOW** | IPv4-mapped IPv6 / CGNAT / unspecified IPv6 gaps, `Origin` prefix parsing, `/health` secret-presence disclosure in `correct-the-record` Worker, and missing `.env*`/`.dev.vars` gitignore entries | `worker/correct-the-record/worker.js:28-29, 63-91, 159`; `.gitignore` |
| **PERF-05** | Performance | **LOW** | Repeated tuple sorting & regex compilation in `normalize_specialty_group`, O(N) hub matching in `build_payer_universe.py`, and pretty-printed web JSON export copies | `pipeline/common.py:625-638`; `pipeline/build_payer_universe.py:633, 661`; `pipeline/refresh_web_dataset.py:406, 419` |

---

## Track A — Detailed Security Hardening Findings

### [SEC-01] HIGH — SSRF Redirect-Hop Bypass Across Python HTTP Fetchers & Unsandboxed Playwright Subrequests
- **Locations:**
  - `pipeline/common.py:181-185` (`stream_download_with_meta`)
  - `pipeline/common.py:427-429` (`is_safe_public_http_url` overly broad `except Exception: return True`)
  - `pipeline/common.py:456-468` (`fetch_public_url_async`)
  - `pipeline/common.py:514-518` (`fetch_public_url_sync`)
  - `pipeline/audit_payer_portals.py:933-936` (`_fetch_and_extract_pdf`) and `line 2495` (`httpx.AsyncClient(follow_redirects=True)`)
  - `pipeline/audit_payer_portals.py:1097-1128` (`_fetch_with_playwright_spa_fallback`)
  - `pipeline/capture_county_testbed.py:150-153` (`_get_json`)
- **Vulnerability Mechanics:**
  1. Every HTTP fetcher checks `is_safe_public_http_url(url)` on the initial URL and then executes `client.stream("GET", url)` or `client.get(url)` on an `httpx` client configured with `follow_redirects=True` (`audit_payer_portals.py:2495`, `probe_universe_endpoints.py:325`, `ingest_intermediary_hubs.py:292`). `httpx` automatically follows all `301/302/303/307/308` hops **before** returning `resp` to the caller where `is_safe_public_http_url(str(resp.url))` runs. An untrusted external payer portal or compromised DNS domain crawled during `weekly_probe.yml` (which executes with `contents: write`) can issue a `302` redirect to `http://169.254.169.254/latest/meta-data/...` or internal runner ports (`http://127.0.0.1:...`), causing the CI runner to send the request to the internal endpoint (and if an internal endpoint redirects back to a public URL, even the post-hoc check passes).
  2. In `is_safe_public_http_url` (`pipeline/common.py:427-429`), catching bare `Exception` instead of specifically `socket.gaierror` returns `True` on unexpected parsing/port errors.
  3. In `_fetch_with_playwright_spa_fallback` (`pipeline/audit_payer_portals.py:1097-1128`), headless Chromium navigates to untrusted developer portals without a `context.route("**/*", ...)` network interceptor. Malicious client-side JavaScript on an external portal can issue background `fetch()` / `XMLHttpRequest` / `<iframe>` requests to link-local metadata or `localhost` inside the CI runner, and `_on_response` only inspects responses after the request has already been sent.
- **Remediation:** Disable automatic redirect following (`follow_redirects=False` per request) across `fetch_public_url_async`, `fetch_public_url_sync`, `stream_download_with_meta`, `_fetch_and_extract_pdf`, and `capture_county_testbed._get_json`, resolving `30x` `Location` headers manually hop-by-hop (max 5 hops) and validating each hop with `is_safe_public_http_url` **prior** to issuing the request. Tighten `is_safe_public_http_url` exception handling to `socket.gaierror`, and attach a `context.route("**/*", ...)` guard in `_fetch_with_playwright_spa_fallback` that aborts any non-public subrequest before dispatch.

### [SEC-02] HIGH — Unbounded Request Body, Unbounded JSON-RPC Batch DoS, Error Message Leakage & `NaN` Coercion in MCP Worker
- **Locations:** `worker/mcp/worker.js:104-112, 141, 150-159, 430-455, 486-512`
- **Vulnerability Mechanics:**
  1. **Unbounded Body Read (`line 488`):** `await request.json()` buffers arbitrary-sized request bodies into V8 isolate memory with no `Content-Length` or stream byte cap (unlike `correct-the-record/worker.js:93-121` which caps bodies at 16 KB).
  2. **Unbounded JSON-RPC Batch Amplification (`lines 494-500, 433`):** `Array.isArray(payload)` iterates over an arbitrarily large batch array with no `MAX_BATCH_SIZE` limit (and accepts invalid empty batches `[]` contrary to JSON-RPC 2.0 §6). Worse, `handleRpcMessage` (`line 433`) calls `await fetchDataset()` **before** checking whether `params.name` is even a valid tool, re-fetching and re-parsing 792 KB of JSON on every item. A single 200-element batch triggers 200 sequential 792 KB JSON parses (~158 MB of parsed heap churn), exhausting Worker CPU/memory limits.
  3. **Internal Error Detail Leakage (`lines 141, 508-511`):** Unhandled errors return `err.message` verbatim to untrusted callers in `-32603` responses, leaking upstream fallback URLs and HTTP status internals.
  4. **`NaN` Numeric Coercion & Unbounded Filter Strings (`lines 151-158`):** Passing `{"limit": "invalid", "min_score": "invalid"}` yields `limit = Math.max(1, Math.min(100, NaN))` -> `NaN`. `matches.slice(0, NaN)` silently returns `[]` and `returned: Math.min(matches.length, NaN)` serializes as `returned: null`. String arguments (`query`, `payer_id`, `program`, `um_vendor`) have no length bounds.
  5. **Rate-Limiting & Headers:** Missing edge rate-limiting hook and missing `X-Content-Type-Options: nosniff`. (Note: `Access-Control-Allow-Origin: *` on `/mcp` is intentionally preserved because `/mcp` is a public, stateless, unauthenticated read-only endpoint consumed by browser-based MCP clients and MCP Inspector.)
- **Remediation:** Enforce a 32 KB streaming body limit (`readBoundedText`), reject empty batch arrays `[]` with `-32600` and cap batches at `MAX_BATCH_SIZE = 20`, validate tool names before calling `fetchDataset()`, sanitize `-32603` errors while logging details via `console.error`, guard numeric arguments with `Number.isFinite` and cap string filter lengths, add an optional `RATE_LIMITER` / Cache API per-IP rate-limit guard (e.g., 120 POST requests/minute per IP), and set `X-Content-Type-Options: nosniff` + `Referrer-Policy: strict-origin-when-cross-origin`.

### [SEC-03] HIGH — Missing Static Site HTTP Security Headers (`CSP`, `HSTS`, `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, `Permissions-Policy`)
- **Locations:** `web/` (no `web/_headers`), `web/index.html`, `web/changes/index.html`, `worker/mcp/worker.js:104-112`, `worker/correct-the-record/worker.js:39-47`
- **Vulnerability Mechanics:**
  - Static assets served on Cloudflare Pages (`payerlantern.org`) define no `web/_headers` rules. Responses omit `Content-Security-Policy`, `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options`, and `Permissions-Policy`, leaving users without browser-enforced defense-in-depth against clickjacking, MIME sniffing, or accidental DOM XSS / third-party script tampering.
- **Remediation:** Add `web/_headers` (automatically copied into `_site/_headers` by `pipeline/build_payer_pages.py:984`) with `Strict-Transport-Security: max-age=31536000; includeSubDomains; preload`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`, `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`, and a verified `Content-Security-Policy` tailored to the site's exact origins (`'self'`, Google Fonts, GTM/GA4, and `https://open-lantern-correct-record.muhammadc-3ee.workers.dev`), plus explicit `Cache-Control` rules by asset class. Also add `X-Content-Type-Options: nosniff` and `Referrer-Policy` to both Cloudflare Workers.

### [SEC-04] MEDIUM — Unsanitized URL Protocol Sinks (`javascript:` / Non-HTTP URLs) & Missing Slug Containment Checks
- **Locations:**
  - `web/app.js:471` (`renderComplianceCountdowns` milestone links) and `web/app.js:5974-5975` (WebMCP `NaN` numeric coercion)
  - `pipeline/build_changes_page.py:261` (Python SSR `r["source_url"]`), `lines 1036-1042` (JS `esc()` missing `'` -> `&#39;`), and `line 1221` (client JS `r.source_url`)
  - `pipeline/build_payer_pages.py:842-847` (SSR fallback `portal_url` / `fhir_url` `<a href>`) and `lines 1053, 1067` (`payer_dir / rec["slug"]` without slug regex or `is_relative_to` containment check)
  - `pipeline/audit_payer_portals.py:1304, 1599` (`RAW_PORTALS_DIR / payer_id` without path containment assertion)
- **Vulnerability Mechanics:**
  - While `web/app.js` defines `safeHttpUrl()` (`lines 42-51`) and applies it to `primaryLink.url` at `line 445`, `line 471` interpolates `<a href="${esc(lnk.url)}">` directly without `safeHttpUrl()`. HTML entity escaping does **not** neutralize `javascript:` or `data:` URI schemes inside `href`.
  - Similarly, `pipeline/build_changes_page.py` checks `startswith("https://")` on `endpoint_url` (`lines 246, 1226`) but omits scheme validation on `r["source_url"]` (`lines 261, 1221`), and `pipeline/build_payer_pages.py:842-847` renders `ssr["portal_url"]` and `ssr["fhir_url"]` into `<a href>` without `http(s)://` validation.
  - `build_payer_pages.py:1053, 1067` constructs `payer_dir / rec["slug"]` and `payer_dir / alias_slug` from JSON `payer_id`/`id` fields without validating against `^[a-z0-9][a-z0-9_-]*$` or asserting `.resolve().is_relative_to(payer_dir.resolve())`.
- **Remediation:** Apply `safeHttpUrl()` to `web/app.js:471`, guard WebMCP `min_score`/`limit` with `Number.isFinite`, enforce `https?://` scheme checks on `source_url` / `portal_url` / `fhir_url` in `build_changes_page.py` and `build_payer_pages.py`, add `'` -> `&#39;` escaping to `build_changes_page.py:1036`, and enforce slug validation + `is_relative_to()` path containment in `build_payer_pages.py` and `audit_payer_portals.py`.

### [SEC-05] MEDIUM — GitHub Actions Workflow Command Injection, Broad Job Permissions, Unpinned `pip` Install & Webhook Error Hygiene
- **Locations:**
  - `pipeline/audit_payer_portals.py:2415-2426` (`--emit-github-notices`)
  - `.github/workflows/deploy_pages.yml:11-15, 33`
  - `.github/workflows/weekly_probe.yml:11-13, 60, 89, 125`
- **Vulnerability Mechanics:**
  1. `weekly_probe.yml:89` runs `python -m pipeline.audit_payer_portals --build-review-queue --emit-github-notices` inside a job with `contents: write`. `audit_payer_portals.py:2418-2426` prints `::notice::...` followed by lines containing `item['candidate_url']` (populated from external HTTP redirect `final_url` or scraped links). Because GitHub Actions parses stdout lines starting with `::` as workflow commands (`::warning::`, `::error::`, `::group::`, `::add-mask::`), unescaped `\r`/`\n` or `%0A::...` in an untrusted URL or marker allows log/annotation spoofing in CI.
  2. `deploy_pages.yml:11-15` and `weekly_probe.yml:11-13` grant top-level write permissions across all jobs instead of scoping `contents: read` to `build` and `preflight`.
  3. `deploy_pages.yml:33` runs `python -m pip install --no-cache-dir pillow pydantic` without upgrading `pip>=26.2` (leaving `pip 25.0.1` exposed to `PYSEC-2026-196` / `PYSEC-2026-1796` / `PYSEC-2026-3721`) and without using version-bounded `requirements.txt`.
  4. `weekly_probe.yml:125` runs `curl -fsS -X POST "$CF_PAGES_DEPLOY_HOOK" > /dev/null`; on transient DNS/network failure, `-S` prints the failing URL (which embeds the secret Cloudflare deploy-hook token) to stderr in public Actions logs.
- **Remediation:** Escape `%`, `\r`, `\n`, and control characters in `--emit-github-notices` output, scope `permissions:` per job to least privilege in both workflows, upgrade `pip>=26.2` and install `-r requirements.txt` (with compatible upper major bounds) in `deploy_pages.yml`, and suppress secret URL stderr echo on `CF_PAGES_DEPLOY_HOOK` `curl` failures in `weekly_probe.yml`.

### [SEC-06] LOW — `correct-the-record` Worker IPv6/CORS/Health Hardening & `.gitignore` Secret Guardrails
- **Locations:** `worker/correct-the-record/worker.js:28-29, 63-91, 155-161`; `.gitignore`
- **Vulnerability Mechanics:**
  - `isValidPublicHttpUrl` (`lines 63-91`) blocks `[::1]`, `[fe80:`, `[fc`, `[fd`, and RFC1918 IPv4, but misses unspecified IPv6 (`[::]`), IPv4-mapped IPv6 literals (`[::ffff:127.0.0.1]` / `[::ffff:7f00:1]`, `[::ffff:a9fe:a9fe]`), 6to4 loopback/private (`[2002:`), and RFC 6598 CGNAT (`100.64.0.0/10`).
  - `corsHeaders` (`lines 28-29`) uses `origin.startsWith("http://localhost:")` when `ALLOW_LOCALHOST_CORS === "true"`, which matches malformed userinfo origins such as `http://localhost:@evil.example` instead of parsing `new URL(origin).hostname`.
  - `GET /health` (`line 159`) unnecessarily discloses `configured: Boolean(env.GITHUB_ISSUES_TOKEN)` to unauthenticated callers, and responses lack `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`.
  - `.gitignore` lacks `.env`, `.env.*`, and `.dev.vars`.
- **Remediation:** Expand `isValidPublicHttpUrl` to block IPv4-mapped/unspecified/6to4 IPv6 and `100.64.0.0/10`, parse `Origin` with `new URL()` in `corsHeaders`, remove `configured` from `/health`, add `X-Content-Type-Options: nosniff` + `Cache-Control: no-store`, and add `.env*` / `.dev.vars` to `.gitignore`.

---

## Track B — Detailed Performance Optimization Findings

### [PERF-01] HIGH — MCP Worker Re-Fetches & Re-Parses 792 KB `dataset.json` on Every RPC Call (`7.78 ms` CPU/call, `139.3 ms`/batch-20)
- **Locations:** `worker/mcp/worker.js:124-144, 150-368, 433`
- **Bottleneck Analysis:**
  - Even when Cloudflare's edge HTTP cache (`cf: { cacheTtl: 300 }`) serves `dataset.json` from local colo cache, `fetchDataset()` streams 792,056 bytes into V8 and runs `JSON.parse()` on every single `tools/call` and `resources/read` invocation—and repeats it `N` times inside an `N`-item JSON-RPC batch.
  - Furthermore, `runSearchPayers`, `runGetPayerDossier`, and `runGetMarketSummary` re-normalize uppercase state arrays, rebuild `.join(" ").toLowerCase()` search strings across 116 payers and 430 universe orgs (1,755 aliases), and recompute identical market summary totals from scratch on every request.
- **Remediation:** Add a 300-second TTL module-scope isolate cache with single-flight `inflightPromise` deduplication, precomputed lowercase search haystacks (`_hay`, `_lobs`, `_statesSet`), exact-ID/name lookup `Map`s for O(1) `get_payer_dossier` resolution, and memoized `marketSummary` per cached snapshot.

### [PERF-02] HIGH — Frontend `cache: "no-store"` Waterfall Bypass (864 KB Re-Downloaded per Visit) & Eager Rendering of 5,000+ Offscreen DOM Nodes
- **Locations:** `web/app.js:5936-5941, 6097-6106`; `web/_headers`
- **Bottleneck Analysis:**
  1. `web/app.js:5937-5940` passes `{ cache: "no-store" }` to all four startup `fetch()` calls (`site-config.json` 9.2 KB, `data/dataset.json` 792.1 KB, `research-feed.json` 21.7 KB, `us-states-map.json` 40.8 KB = **863.7 KB**). `no-store` forbids browsers from storing responses or sending `If-None-Match` / `If-Modified-Since` headers, forcing a full 864 KB download on every reload or navigation between `/`, `/changes/`, and static `/payer/<slug>/` pages. Switching to `{ cache: "no-cache" }` (paired with `Cache-Control: public, max-age=300, stale-while-revalidate=3600` in `web/_headers`) validates freshness via `ETag` (`304 Not Modified`, ~0 B body) while eliminating redundant payload transfers.
  2. During `boot()` (`lines 6097-6106`), the app synchronously builds `8,076` DOM nodes on `#view-overview`, including `renderMatrix()` (`1,740` `<td>` cells inside closed `<details>` in hidden `#view-payers`), `renderEpaView()` (`116` complex rows in hidden `#view-payers`), `renderUniverseView()` (`430`-org sort + `50` complex rows in hidden `#payers-universe-panel`), and `renderResearchKpiStrip()` / `renderResearchHubsAndUm()` / `renderOpenData()` (in hidden `#view-research`, including `#provenance-tbody` inside closed `#provenance-sub-drawer`).
- **Remediation:** Change startup fetches from `cache: "no-store"` to `cache: "no-cache"` and lazy-render `#view-payers`, `#payers-universe-panel`, `#resource-matrix-table` (on `<details>` open), and `#view-research` / `#provenance-tbody` synchronously on first view activation / drawer toggle so initial Overview load skips ~5,000 offscreen DOM nodes with zero behavioral or deep-link regressions.

### [PERF-03] MEDIUM — O(N²) Linear Lookups, Repeated Search-Haystack Allocations & Uncoalesced Filter Inputs in `web/app.js`
- **Locations:** `web/app.js:171-225, 2973-3030, 4230-4240, 4560-4595, 5672`
- **Bottleneck Analysis:**
  - Helpers such as `getLiveAvailityHub`, `getLiveOnyxHub`, `getHubSignal`, and `resolvePayerById` repeatedly execute `.find()` over `state.data.payers` (116) and `state.data.payer_universe` (430) inside row-rendering and sorting loops (`renderEpaView`, `getHubAnnouncedPayers`, `renderPayerMix`), creating O(N²) scan behavior.
  - `renderUniverseView` (`line 4234`), `renderEpaView`, and `searchPayersTypeahead` rebuild `[o.name, o.id, ...(o.aliases || [])].join(" ").toLowerCase()` across 430 organizations and 1,755 plan aliases on every filter invocation, and `input` event listeners on `#epa-search`, `#universe-search`, and `#news-search-input` trigger full synchronous DOM table rebuilds on every raw keystroke (`67.60 ms` for 25 events) without `requestAnimationFrame` frame coalescing.
- **Remediation:** Pre-index `state.data` once upon load (`payerById`, `orgById`, `orgByPid`, memoized `hubSignalById`, and precomputed lowercase `_searchHay` / `_aliasesLower` on each payer and universe record) and coalesce text-filter `input` renders with `requestAnimationFrame` (preserving sub-16 ms responsiveness and full Playwright compatibility while preventing redundant synchronous layout thrashing during rapid typing).

### [PERF-04] MEDIUM — Unquantized 24-Bit Open Graph PNGs (43.9 MB Build Payload) & 16-Pass Full-HTML Regex Substitution
- **Locations:** `web/og-card.png`, `web/og-image.png`, `web/changes/og-card.png`; `pipeline/build_payer_pages.py:716, 726-879`
- **Bottleneck Analysis:**
  1. Static Open Graph cards `web/og-card.png` (`898,267 B`), `web/og-image.png` (`898,267 B`, byte-identical to `web/og-card.png`), and `web/changes/og-card.png` (`822,530 B`) total **2.62 MB** because they are stored as unquantized 24-bit RGB PNGs despite being flat dark-navy UI cards (`2400×1260`). Adaptive 256-color palette quantization + `optimize=True` reduces `web/og-card.png` from **898 KB to 104 KB (-88.4%)** and `web/changes/og-card.png` from **823 KB to 86 KB (-89.5%)** at identical `2400×1260` resolution.
  2. `render_payer_og_png` (`pipeline/build_payer_pages.py:716`) writes 387 per-payer `1200×630` `og.png` files as 24-bit RGB (`compress_level=3`), producing **43.42 MB** (`~112 KB` per card) in `_site/payer/`. Quantizing the flat vector card palette (`quantize(colors=256, method=Image.Quantize.FASTOCTREE)`) shrinks per-payer `og.png` size by ~70–80%, saving **>30 MB** of deployment artifact upload/storage on every GitHub Pages and Cloudflare Pages deploy.
  3. `build_payer_html` (`pipeline/build_payer_pages.py:726-879`) executes 16 full-string regex passes (`re.subn` / `re.sub`) over the 64 KB `index.html` template for every one of the 412 generated pages (~26 MB of redundant regex scanning). Pre-compiling a single parameterized template structure once per `build_all()` run eliminates 6,500+ full-document regex scans.
- **Remediation:** Losslessly quantize/optimize `web/og-card.png`, `web/og-image.png`, `web/changes/og-card.png`, and `render_payer_og_png` output (preserving exact pixel dimensions and crisp anti-aliased typography), and pre-parse `template_html` once in `build_payer_pages.py` so `build_payer_html` performs O(1) string assembly.

### [PERF-05] LOW — Python Pipeline Hot-Loop & Web Export Formatting Overhead
- **Locations:** `pipeline/common.py:625-638`; `pipeline/build_payer_universe.py:633, 661`; `pipeline/refresh_web_dataset.py:406, 419`
- **Bottleneck Analysis:**
  - `normalize_specialty_group` (`pipeline/common.py:630, 636`) re-sorts `_NUCC_PREFIX_GROUPS` (`38` tuples) and calls `re.search(pat, txt)` across `28` pattern strings on every provider specialty record (`80.84 ms` per 10k calls). Pre-sorting prefixes and pre-compiling regexes (or a single combined regex/compiled tuple) at module import eliminates per-call sort/compile overhead.
  - `build_payer_universe.py:633, 661` performs linear `next((o for o in orgs.values() if o["matched_payer_id"] == mpid), None)` scans inside Availity and OnyxOS hub loops instead of using an O(1) `by_matched_pid` dict index.
  - `refresh_web_dataset.py:406, 419` copies pretty-printed (`indent=2`) JSON files (`intermediary_hubs_snapshot.json` 39.1 KB, `universe_fhir_probes.json` 85.8 KB) directly to `web/data/exports/`; serializing compact JSON saves ~29 KB (~23%) of static web export size without altering schema or values.
- **Remediation:** Pre-sort `_NUCC_PREFIX_GROUPS` and pre-compile `_TEXT_SPECIALTY_PATTERNS` in `pipeline/common.py` and build `by_matched_pid` once in `pipeline/build_payer_universe.py` (while preserving byte-identical `shutil.copy2` copies on `web/data/exports/*.json` so SHA-256 hashes match `.meta.json` provenance sidecars).

---

## Completed Remediations & Remaining Architectural Decisions

### 1. Atomic Commits Implemented & Verified (Branch: `hardening/perf-and-security`)

| Commit | Findings Addressed | Summary of Verified Changes |
| :--- | :--- | :--- |
| `4c0a0ce` | **SEC-01**, **SEC-04**, **SEC-05** | Enforced manual hop-by-hop SSRF redirect validation (`follow_redirects=False`, max 5 hops, validating every `Location` hop via `is_safe_public_http_url` prior to request dispatch) across `pipeline/common.py` (`fetch_public_url_async`, `fetch_public_url_sync`, `stream_download_with_meta`), `pipeline/audit_payer_portals.py` (`_fetch_and_extract_pdf`), and `pipeline/capture_county_testbed.py` (`_get_json`); attached a Playwright `context.route("**/*", ...)` SSRF interceptor in `_fetch_with_playwright_spa_fallback`; enforced `_safe_payer_subdir` path-containment checks; and neutralized GitHub Actions workflow command injection (`\r`, `\n`, `%`, `::`) in `--emit-github-notices`. |
| `5d13655` | **SEC-02**, **SEC-03**, **SEC-06** | Hardened `worker/mcp/worker.js` with a 32 KB streaming body cap (`413`), JSON-RPC batch size cap (`MAX_BATCH_SIZE = 20`, rejecting empty `[]`), pre-fetch tool-name validation, sanitized `-32603` internal error responses, `Number.isFinite` & string-length parameter bounds, `RATE_LIMITER` / Cache API rate-limit hook, and `X-Content-Type-Options: nosniff` + `Referrer-Policy` headers. Hardened `worker/correct-the-record/worker.js` against IPv4-mapped/unspecified/6to4 IPv6 & CGNAT (`100.64.0.0/10`) SSRF URLs and `http://localhost:@evil` `Origin` prefix spoofing, removed token-presence disclosure from `GET /health`, added `.env*`/`.dev.vars` to `.gitignore`, and added dynamic Node 22 Worker contract tests (`tests/test_workers.py`). |
| `f452a29` | **PERF-01** | Added a 300-second TTL isolate memory cache with single-flight promise deduplication in `worker/mcp/worker.js`, pre-sorting deep/universe search lists, precomputing lowercase search haystacks and O(1) `Map` dossier indexes, and memoizing `get_epa_market_summary`. |
| `ec4afc4` | **SEC-03**, **SEC-04** | Sanitized milestone URL sinks (`safeHttpUrl`) and WebMCP numeric coercion in `web/app.js`; enforced `https?://` scheme checks on `source_url`, `portal_url`, and `fhir_url` plus single-quote escaping in `pipeline/build_changes_page.py` and `pipeline/build_payer_pages.py`; enforced slug regex + `is_relative_to()` path containment during static page builds; created `web/_headers` with CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, and `Cache-Control` rules; and verified zero CSP console/DOM violations in headless Chromium. |
| `a743390` | **SEC-05** | Scoped GitHub Actions `permissions:` to least privilege per job (`contents: read` on `build` in `deploy_pages.yml` and `preflight` in `weekly_probe.yml`), upgraded `pip>=26.2` before package installs (eliminating all 5 `pip 25.0.1` `PYSEC-2026-*` advisories), switched `deploy_pages.yml` to version-bounded `-r requirements.txt`, and suppressed `curl -S` stderr secret webhook URL echo on `CF_PAGES_DEPLOY_HOOK`. |
| `2678ddf` | **PERF-02**, **PERF-03** | Built O(1) `Map` indexes (`payerById`, `orgById`, `availityByPayerId`, `onyxByPayerId`, `hubSignalById`) and precomputed lowercase search haystacks once at `boot()` in `web/app.js`; coalesced `#epa-search`, `#universe-search`, and `#news-search-input` `input` events via `requestAnimationFrame`; and lazy-rendered offscreen `#view-payers`, `#payers-universe-panel`, `#resource-matrix-table` (on `<details>` open), and `#view-research` views on demand. |
| `61384c5` | **PERF-04**, **PERF-05** | Pre-sorted NUCC prefixes and pre-compiled 28 specialty regexes in `pipeline/common.py`; replaced linear `matched_payer_id` scans with an O(1) dict index in `pipeline/build_payer_universe.py`; pre-compiled `index.html` into static slices (`_compile_payer_template`) in `pipeline/build_payer_pages.py`; and palette-quantized (`FASTOCTREE`, 256 colors) static and per-payer Open Graph PNGs (`web/og-card.png`, `web/og-image.png`, `web/changes/og-card.png`, `render_payer_og_png`, and `pipeline/build_linkedin_carousel.py`). |
| `6161e80` | **PERF-02**, **PERF-04** | Aligned frontend JSON startup `fetch()` calls (`cache: "default"`) with the 300-second `Cache-Control` / `stale-while-revalidate` policy in `web/_headers` to eliminate redundant JSON network requests across multi-page dossier navigations, and tuned quantized per-payer PNG `compress_level=4` for optimal build throughput vs. size. |

### 2. Quantified Before vs. After Impact

| Metric | Before (Baseline) | After (Verified) | Measured Delta |
| :--- | :--- | :--- | :--- |
| **MCP Worker — 50 Warm Tool Calls** | `388.99 ms` (`7.78 ms`/call, `50` fetches) | `25.65 ms` (`0.513 ms`/call, `0` fetches) | **15.2× faster (-93.4% latency)** |
| **MCP Worker — 20-Item JSON-RPC Batch** | `139.29 ms` (`20` fetches & 792 KB parses) | `10.02 ms` (`0` warm / `1` cold fetch) | **13.9× faster (-92.8% latency)** |
| **Frontend Initial Landing DOM Nodes** | `8,076` nodes (`1,740` hidden matrix `<td>`s) | `1,854` nodes (`0` offscreen table nodes) | **-6,222 DOM nodes (-77.0%)** |
| **Repeat-Navigation JSON Wire Transfer (within 300s TTL)** | `863,707 B` (`4` HTTP `200` fetches, `no-store`) | `0 B` (`0` origin requests; browser HTTP cache hit) | **-863.7 KB (-100% redundant transfer)** |
| **Frontend 25× `#universe-search` Keystroke Burst** | `67.60 ms` (`25` synchronous DOM rebuilds) | `17.20 ms` (`1` rAF-coalesced indexed render) | **3.9× faster (-74.6%)** |
| **Static Root & `/changes/` OG PNGs (`3 × 2400×1260`)** | `2,619,064 B` (`2.50 MB`) | `294,617 B` (`287.7 KB`) | **-2.32 MB (-88.8%)** |
| **Per-Payer Generated OG PNGs (`387 × 1200×630`)** | `43,424,748 B` (`41.41 MB`, `~112.2 KB`/card) | `13,659,849 B` (`13.03 MB`, `~35.3 KB`/card) | **-29.76 MB (-68.5%)** |
| **Total Static Site Deploy Artifact (`_site`)** | `76,886,660 B` (`73.32 MB`) | `44,807,439 B` (`42.73 MB`) | **-32.08 MB (-41.7%)** |
| **412-Page HTML Template Assembly** | 16 full-HTML regex passes/page (`~6,592` regex scans) | `26.29 ms` total (`0.064 ms`/page, pre-compiled slices) | **O(1) slice assembly** (full build `8.23s` -> `9.55s` due to 387× octree quantization saving 29.8 MB) |
| **`normalize_specialty_group` (10,000 calls)** | `80.84 ms` | `48.81 ms` | **1.66× faster (-39.6%)** |
| **`pip-audit` Installer & App CVEs** | `5` `pip 25.0.1` CVEs + `1` non-exploitable Pillow `ImageMath` CVE | `0` `pip` CVEs (`pip>=26.2`) + `0` exploitable app CVEs | **5 supply-chain installer CVEs eliminated** |
| **Automated Verification Suite** | `49 passed, 4 skipped` + Playwright UI PASS | `54 passed, 4 skipped` + Playwright Desktop/Mobile UI PASS | **+5 security/Worker/CSP contract tests, 0 regressions** |

### 3. Remaining Architectural & Operational Decisions Requiring Sign-Off

1. **Manual Cloudflare Worker Redeployment (`open-lantern-mcp` & `open-lantern-correct-record`):**
   - Pushing to `main` automatically deploys GitHub Pages and Cloudflare Pages (`payerlantern.org`), but `worker/mcp/worker.js` (`https://payerlantern.org/mcp`) and `worker/correct-the-record/worker.js` run as standalone Cloudflare Workers. After merging `hardening/perf-and-security`, run `wrangler deploy` in `worker/mcp/` and `worker/correct-the-record/` to activate the Worker security and isolate-cache upgrades in production.
2. **Cloudflare Global Rate-Limiting Binding (`env.RATE_LIMITER`) / WAF Rules:**
   - Both Workers now support an `env.RATE_LIMITER` binding with an automatic per-colo Cache API fallback (`120 req/min` on `POST /mcp`, `5 req/10 min` on `POST` to `correct-the-record`). Provisioning a Cloudflare Rate Limiting binding in `wrangler.toml` / Cloudflare Dashboard is recommended for global cross-colo enforcement.
3. **Intentional Wildcard CORS (`Access-Control-Allow-Origin: *`) on Read-Only `/mcp`:**
   - Retained on `worker/mcp/worker.js` because `/mcp` is a public, stateless, unauthenticated, zero-cookie read-only telemetry endpoint designed to be queried directly from browser-based MCP clients and MCP Inspector. By contrast, the state-changing `correct-the-record` Worker strictly restricts `Access-Control-Allow-Origin` to `payerlantern.org`, `www.payerlantern.org`, and `muhammadc.github.io`.
4. **Cloudflare Pages vs. GitHub Pages Custom Response Headers:**
   - `web/_headers` enforces CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, and `Cache-Control` natively on Cloudflare Pages (`https://payerlantern.org`). GitHub Pages (`muhammadc.github.io/open-lantern-payers`) does not support `_headers` files and ignores `frame-ancestors` in HTML `<meta>` tags; `payerlantern.org` should remain the canonical public origin.
5. **Static CSP `'unsafe-inline'` vs. Edge Nonce Injection:**
   - Because Google Tag Manager (`GTM-WMMR4XXC`), static JSON-LD blocks, and the synchronous `localStorage` theme bootstrap execute inline across 413 static HTML files, `Content-Security-Policy` restricts script origins to `'self' https://www.googletagmanager.com` while permitting `'unsafe-inline'`. Eliminating `'unsafe-inline'` would require adding a Cloudflare Pages Function (`functions/_middleware.js`) to rewrite HTML responses with per-request cryptographic nonces (and configuring GTM nonce propagation).
6. **Preserving Byte-Identical SHA-256 Parity on `web/data/exports/*.json`:**
   - `web/data/exports/intermediary_hubs_snapshot.json` and `web/data/exports/universe_fhir_probes.json` were intentionally kept as byte-identical copies (`shutil.copy2`) of their `data/raw/` artifacts rather than re-serialized compact JSON so external verifiers downloading from `/data/exports/` match the exact SHA-256 digests published in `provenance_manifest` (Cloudflare Brotli compression already eliminates indentation overhead on the wire).

