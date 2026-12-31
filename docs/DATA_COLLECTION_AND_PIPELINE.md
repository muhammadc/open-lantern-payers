# Open Lantern for Payers — Data Collection, Multi-Surface Crawler & Scoring Process

This document specifies how Open Lantern for Payers collects, verifies, caches, scores, and publishes primary-source **CMS-0057-F** electronic prior authorization (ePA) and **FHIR R4 Plan-Net** telemetry across `116` deep-audited US health plans and `387` regulated parent organizations.

---

## 1. Guiding Principles & Guardrails

1. **Primary-Source Public Evidence Only:** Every metric, URL, workflow status, and score traces directly to an unauthenticated live HTTP probe, an open public developer portal, a public companion guide or provider bulletin, an open intermediary FHIR roster, or an official federal enrollment/endpoint registry. No private login credentials, NDA-gated portals, or Protected Health Information (PHI) are ever accessed or stored.
2. **Cryptographic Provenance (`SHA-256`):** Every live probe snapshot, hub scrape, portal audit report, and federal registry download writes a companion `.meta.json` sidecar (`source_url`, `fetched_at_utc`, `http_status`, `content_length`, `sha256`, `notes`), surfaced in `dataset.json` (`provenance_manifest`) and downloadable open exports.
3. **Human-in-the-Loop Scoring Separation:** Automated discovery crawlers across payer websites, provider-news blogs, RSS/Atom feeds, and PDFs **never auto-inflate readiness scores**. Instead, newly detected signals populate a persistent review queue (`data/disclosures_review_queue.json`) so false positives (such as pharmacy Part D formulary APIs, general regulatory summaries, or legacy EDI 278 portals) are filtered before curation in `config/epa_disclosures.json`.
4. **SSRF & CI Hardening:** All HTTP fetchers (`pipeline/common.py`, `pipeline/audit_payer_portals.py`, `pipeline/capture_county_testbed.py`) disable automatic redirect following (`follow_redirects=False`) and validate every `30x` `Location` hop against `is_safe_public_http_url` (blocking loopback, RFC1918, link-local `169.254.169.254`, CGNAT, and private IPv6 targets) prior to dispatch. Headless Chromium SPA renders enforce a `context.route("**/*", ...)` network interceptor blocking non-public subrequests.

---

## 2. Weekly Execution Schedule & Orchestration

Automated weekly telemetry runs execute on GitHub Actions via [`.github/workflows/weekly_probe.yml`](../.github/workflows/weekly_probe.yml):

* **Schedule:** Primary Monday morning run at **`3:45 AM America/Los_Angeles` (`6:45 AM ET`)**—timed after overnight health-plan and state MMIS maintenance windows close—backed by a self-healing **`12:45 UTC` (`cron: "45 12 * * 1"`)** schedule.
* **Preflight Deduplication (`preflight` job, `contents: read`):** Checks the last 25 commits on `main`; if today's `chore(telemetry): weekly Plan-Net & hub conformance snapshot YYYY-MM-DD` commit already landed, the backup cron exits in ~3 seconds.
* **Execution Sequence (`weekly-probe` job, `contents: write`):**
  1. `python -m pipeline.ingest_intermediary_hubs --emit-github-notices`
  2. `python -m pipeline.probe_plannet`
  3. `python -m pipeline.build_payer_universe`
  4. `python -m pipeline.probe_universe_endpoints`
  5. `python -m pipeline.audit_payer_portals`
  6. `python -m pipeline.audit_payer_portals --build-review-queue --emit-github-notices`
  7. `python -m pipeline.refresh_web_dataset`
  8. **Pre-Commit Contract Gate:** Runs `pytest` across `tests/test_architecture_contracts.py`, `tests/test_hub_and_universe.py`, `tests/test_change_history.py`, and `tests/test_changes_page.py`. Nothing is committed if any schema, join-integrity, or score-decomposition invariant fails.
  9. **Deployment:** Commits updated snapshots to `main`, automatically triggering static builds (`pipeline.build_payer_pages`) on both **Cloudflare Pages** (`https://payerlantern.org`) and **GitHub Pages** ([`.github/workflows/deploy_pages.yml`](../.github/workflows/deploy_pages.yml)).

---

## 3. Pipeline Stages & What Each Script Collects

### Stage 1 — Intermediary Hub & Clearinghouse Harvester (`pipeline/ingest_intermediary_hubs.py`)

Scrapes the two clearinghouse/intermediary platforms that publish **open, verifiable CMS-0057-F FHIR payer rosters**, and joins structured metadata for nine partner-gated hubs:

* **Availity CMS-0057-F Payer List:** Scrapes `https://www.availity.com/cms-0057-f-payer-list/` plus Availity's open Prior Authorization Connectivity Hub Companion Guide environment documentation (`essentials.availity.com`), extracting per-payer checkmarks across **Prior Authorization**, **Provider Access**, and **Payer-to-Payer** APIs, gateway URLs (`https://api.availity.com`), companion-guide version labels, and production IP status.
* **OnyxOS / Safhir Data Providers Roster:** Scrapes `https://developer.safhir.io/portal/data-providers/list`, extracting active production health plans and State Medicaid FFS agencies across Prior Authorization (`ePA` / UM vendor), Provider Access, and Payer-to-Payer capabilities.
* **Entity Resolution (`config/entity_resolution.json`):** Maps raw scraped strings to canonical `payer_id` (deep-audited plans) and `org_id` (universe parent orgs and `medicaid-ffs-<state>` agencies).
* **Per-Hub WAF Isolation & Freshness Guard:** If an upstream marketing CDN returns an intermittent Cloudflare `403` (`cf-mitigated`) challenge in CI, the harvester isolates that hub, preserves its previously verified snapshot if within `DEFAULT_STALE_DAYS = 14` without overwriting raw HTML `.meta.json` provenance sidecars, emits a sanitized GitHub Actions `::warning::`, and supports `--availity-html <path>` for offline HTML capture verification.
* **Partner-Gated Hubs (`config/external_signals.json`):** Catalogs 9 partner-gated FHIR intermediaries and legacy X12 278 clearinghouses (`BCBSA Interoperability Hub`, `Optum Real / Change Healthcare`, `Cohere Health`, `Waystar`, `Experian Health`, `CoverMyMeds Medical PA`, `Cognizant TriZetto / SSI / Inovalon`, `Rhyme / 1upHealth / Opala / MCG`, and `Bilateral EHR Networks`) without awarding FHIR hub points for legacy EDI 278 lists.
* **Outputs:** `data/raw/hubs/intermediary_hubs_snapshot.json` (+ `.meta.json`) and raw HTML snapshots.

---

### Stage 2 — Live 116-Payer FHIR R4 Plan-Net Prober (`pipeline/probe_plannet.py`)

Runs bounded asynchronous, unauthenticated HTTP probes (`User-Agent: OpenLanternForPayers/0.1`) against every cataloged FHIR R4 Plan-Net base URL in `config/payers.json`:

* **`CapabilityStatement` (`/metadata`):** Measures HTTP status, TLS/DNS errors, response latency (`metadata_latency_ms`), `fhirVersion`, server software identifier, declared REST resources, and search parameters.
* **8 Da Vinci PDex Plan-Net Resource Smoke Searches:** Queries `HealthcareService`, `InsurancePlan`, `Location`, `Network`, `Organization`, `OrganizationAffiliation`, `Practitioner`, and `PractitionerRole` (`_count=1` and payer-specific query adapters where required), validating valid FHIR `Bundle` payloads and `link[relation="next"]` pagination support.
* **CMS-4208-F2 Bulk Publish Signals:** Detects `$export` / bulk-publish operations advertised in `CapabilityStatement`.
* **Access Posture Classification (`A3`–`U`):**
  * `A3` (**Open Anonymous**): Valid `/metadata` HTTP 200 + live unauthenticated FHIR resource `Bundle`s.
  * `A2` (**Open w/ Quirk**): Live unauthenticated FHIR `Bundle`s, while `/metadata` returns HTTP 400/404.
  * `A1` (**Metadata Only**): Public `/metadata` HTTP 200, while resource searches return 401/403/404/5xx.
  * `A0` (**Portal-Gated / Unavailable**): Known Plan-Net base URL returning 401/403 auth challenge, 5xx, or transport error.
  * `U` (**Not Cataloged**): No public Plan-Net FHIR base URL currently published or indexed.
* **Outputs:** `data/raw/plannet/all_payer_probes.json` (+ `.meta.json`) and per-payer raw metadata/bundle responses.

---

### Stage 3 — CMS-0057-F Regulated Payer Universe Builder (`pipeline/build_payer_universe.py`)

Joins official federal enrollment and endpoint datasets into the canonical **`387`-parent-organization** CMS-0057-F universe (`116` deep-audited + `271` registry-tracked, `1,569` plan/brand aliases):

* **CMS Medicare Advantage Monthly Enrollment by Contract:** Aggregates contract-level MA lives up to parent organizations, explicitly excluding non-CMS-0057-F **Cost (`1876`)** and **PACE** contracts via `config/entity_resolution.json`.
* **Medicaid.gov Managed Care Enrollment (Table 4):** Resolves state-level Medicaid MCO plan names and brand aliases (e.g., *WellCare*, *Ambetter*, *Simply Healthcare*, *Amerigroup*, *Sunshine Health*) to canonical parent organizations using state+plan overrides and regex routing rules.
* **State Medicaid & CHIP FFS Agencies (`config/medicaid_ffs_agencies.json` + CMS SMA Endpoint Directory):** Integrates all `56` US state and territory Medicaid FFS agencies and links the `37` agencies listed in CMS's official State Medicaid Agency (SMA) FHIR Endpoint Directory.
* **CMS Exchange PY2027 QHP Machine-Readable PUF:** Cross-joins issuer `index.json` URLs with the **CMS PY2027 Plan Attributes PUF** to exclude Stand-Alone Dental Plans (SADPs) so only regulated medical QHP issuers enter the universe.
* **Compliance Calendar Assignment:** Assigns statutory CMS-0057-F compliance calendars (`Jan 1, 2027` for MA, Medicaid/CHIP FFS, and FFM QHP; `2027 State Rating Period` for Medicaid MCOs; voluntary state alignment notes for State-Based Exchange QHPs).
* **Outputs:** `data/registry/cms_0057_payer_universe.json` (+ `.meta.json`), `data/registry/cms_0057_payer_universe.parquet`, and `web/data/exports/cms_0057_payer_universe.parquet`.

---

### Stage 4 — Universe SMART-on-FHIR, SMA Medicaid & QHP Prober (`pipeline/probe_universe_endpoints.py`)

Extends live HTTP probing beyond the 116 deep-audited Plan-Net endpoints across `173` candidate universe organizations (`92` HTTP-probed):

* **SMART-on-FHIR Discovery (`.well-known/smart-configuration`):** Probes all reachable Plan-Net and SMA FHIR base URLs for valid JSON OAuth2/SMART discovery documents (`authorization_endpoint`, `token_endpoint`, `capabilities`). Recorded as **unscored telemetry (`0 pts`)** because public directory APIs do not require SMART user-launch auth.
* **State Medicaid Agency (SMA) FHIR Endpoints:** Tests `/metadata` across all `37` CMS-listed SMA endpoints, recording valid `CapabilityStatement` responses vs. DNS failures, TLS errors, and HTTP 4xx/5xx statuses.
* **PY2027 FFM QHP Machine-Readable Index Files:** Validates HTTP reachability and JSON structure (`plan_urls` / `provider_urls`) across medical QHP `index.json` endpoints for registry-tracked issuers.
* **Outputs:** `data/raw/universe_probes/universe_fhir_probes.json` (+ `.meta.json`).

---

### Stage 5 — Multi-Surface Portal, Website, Blog, Feed, SPA & PDF Discovery Crawler (`pipeline/audit_payer_portals.py`)

Because many health plans publish CMS-0057-F technical disclosures outside their primary developer homepage—on corporate interoperability pages, provider-bulletin hubs, newsrooms, blogs, affiliated parent/vendor domains, client-rendered SPAs, or PDF companion guides—`audit_payer_portals.py` executes a 6-layer incremental discovery sweep:

#### 5.1 Affiliated Domains & Shared Surfaces (`config/affiliated_surfaces.json`)
* Resolves each of the `116` plans' primary `developer_portal_url` alongside declarative `affiliated_domains` (parent/sister developer portals, corporate provider portals, newsrooms, and blogs), explicit `watch_urls`, and `11` multi-payer shared surfaces (`availity`, `onyx-safhir`, `carelon`, `evicore-evernorth`, `evolent`, `cohere-health`, `1uphealth`, `bcbsa-opala`, `epic-ehr`, `athenahealth-ehr`, `smile-digital`).
* Enforces strict host allowlisting (`allowed_hosts`) per payer so off-domain links are followed only when pointing to mapped affiliated hosts, while unmapped third-party links containing ePA markers are recorded as off-domain review candidates.

#### 5.2 XML Sitemaps, `robots.txt` & RSS/Atom Feed Discovery
* Fetches sub-path and root `/sitemap.xml`, parses `robots.txt` `Sitemap:` directives, traverses prioritized `<sitemapindex>` child sitemaps, and discovers RSS 2.0 (`<pubDate>`), Atom (`<updated>`), and HTML `<link rel="alternate" type="application/rss+xml|application/atom+xml">` feeds.
* Prioritizes URLs matching two target families while filtering out dental, pharmacy/formulary, and legacy 837/835/270/276 X12 guide slugs:
  * **Technical ePA & Companion-Guide Slugs:** `prior-auth`, `epa`, `crd`, `coverage-requirement`, `dtr`, `documentation-templates`, `pas`, `questionnaire`, `cdex`, `cms-0057`, `davinci`, `interoperability`, `companion-guide`, `access-playbook`.
  * **Provider News, Bulletins, Blogs & Press Releases:** `/providers/.../(news|alerts|bulletins|updates|communications|newsletters|office-visit)`, `/provider-news`, `/news-education/news`, `/alerts-and-updates`, `/newsroom/`, `/press-releases/`, `/our-blog/` (filtered by title/summary ePA & FHIR context on RSS/Atom and Google News `<news:title>` items).

#### 5.3 1-Hop Catalog & News Crawling, Embedded `<script>` JSON & DOM Scoping
* **1-Hop Link Following:** Extracts and crawls prioritized API catalog, documentation, companion-guide, and provider-news/bulletin links (`_extract_same_host_catalog_links`), preserving query parameters (e.g., `?tag=clinical`) required by filtered API catalogs.
* **Embedded Script Extraction (`extract_embedded_script_signals`):** Parses `<script>` tags for inline OpenAPI/Swagger definitions, Next.js `__NEXT_DATA__` / Drupal `drupal-settings-json` state trees, and `application/ld+json` article bodies that are invisible to plain text scraping.
* **DOM Section Segmentation (`_extract_dom_sections` & `_is_drug_formulary_section`):** Splits HTML into logical heading/card blocks and excludes strictly Pharmacy / Drug Formulary / Part D sections unless overridden by explicit medical Da Vinci CRD/DTR/PAS or CMS-0057-F terms—preventing retail Rx PA references from polluting medical ePA detection.
* **SHA-256 Diff Caching:** Hashes normalized visible + embedded text against `data/audits/portal_hash_cache.json` so unchanged primary portals skip redundant downstream processing (`--force` overrides cache).

#### 5.4 Sandboxed Playwright Headless Chromium Thin-SPA Fallback
* When a dedicated developer portal (`developer.*`, `apix.*`, `devportal*`, `/developers`, etc.) returns a thin JavaScript shell (`< 500` chars of visible text with SPA root markers), `_fetch_with_playwright_spa_fallback` renders the page in a shared headless Chromium browser.
* Captures both the post-hydration DOM text and intercepted API-catalog `XHR` / `fetch` JSON responses while blocking all non-public subrequests via `context.route("**/*", ...)`.

#### 5.5 Gated PDF Companion-Guide & Provider-Bulletin Extraction (`pypdf`)
* **Candidate Gate (`_extract_gated_pdf_links` & `_is_pdf_response`):** Detects `.pdf` anchors (including AEM DAM `.pdf.coredownload.inline.pdf` paths and HTTP `application/pdf` responses served at `.html` URLs). Requires positive slug, anchor-text, or surrounding card/row context (e.g., `companion-guide`, `supplement`, `implementation`, `release`, `changelog`, `0057`, `prior-auth`, `crd/dtr/pas`, or `2026–2028` provider newsletters/bulletins) while rejecting member handbooks, formularies, drug lists, and Evidence of Coverage (EOC) PDFs.
* **Bounded Streaming & Caching (`_fetch_and_extract_pdf`):** Streams up to `12 MB` (`18s` read timeout) and parses up to `25` pages via `pypdf`, using conditional `If-None-Match` (`ETag`) / `If-Modified-Since` headers plus SHA-256 content caching so unchanged PDFs incur zero re-downloads or re-parses.
* **Technical Marker & Release-Note Synthesis:** Extracts body text **and** embedded PDF `/URI` link annotations (`extract_pdf_text_and_links`), concrete non-documentation FHIR endpoint URLs (`extract_fhir_base_urls`), release dates, production vs. sandbox proximity, LOB exclusions, and Da Vinci technical markers (`CRD`, `DTR`, `PAS`, `$questionnaire-package`, `Claim/$submit`, `Claim/$inquire`, CDS Hooks `order-select`/`order-sign`, R5 Backport Subscriptions).

#### 5.6 Optional Tier 2 Gemini Structured Pre-Extraction (`--use-gemini`)
* Disabled by default (`$0` weekly CI cost). When invoked manually with `--use-gemini` and `$GEMINI_API_KEY`, queries `gemini-2.5-flash` **only** on portals whose SHA-256 hash changed and matched deterministic ePA regexes, returning structured JSON with verbatim supporting quotes.

#### 5.7 Persistent Disclosures Review Queue & Scoped Dismissals
* Every run (or offline `--build-review-queue`) writes `data/disclosures_review_queue.json`, comparing all detected portal, secondary-page, PDF, and off-domain candidates against `config/epa_disclosures.json`.
* Candidates are classified as `uncovered_candidate`, `partial_gap` (e.g., a `preview_documented` payer whose portal or PDF now exposes concrete OAS3 / `$submit` spec markers), or `already_covered`.
* Reviewed false positives recorded under `review_dismissed` in `config/epa_disclosures.json` are scoped to the **canonical URL + detected marker set**: if a previously dismissed provider bulletin or portal later adds a new spec URL or a new Da Vinci workflow marker, `match_review_dismissal` automatically resurfaces it in the review queue and emits a sanitized `::notice::` in GitHub Actions.

---

### Stage 6 — Dataset Enrichment, Deterministic v2 Scoring, Longitudinal History & Static Builds

1. **`pipeline/domain.py` & `config/domain_schema.json` (Single-Source v2 Rubric — `45 / 25 / 15 / 15`):**
   * **`score_epa_specs` (`0–45 pts`):** Scores curated Da Vinci CRD, DTR, PAS Submit, and PAS Subscription workflow states (`live_published`, `documented_open`, `documented_auth_gated`, `inquire_only`, `preview_hub`, `coming_soon`).
   * **`score_hub_ehr` (`0–25 pts`):** Scores confirmed live EHR FHIR ePA rollouts, open Availity / OnyxOS Prior Auth hub listings, and CMS Early Adopter pledges.
   * **`score_fhir_baseline` (`0–15 pts`):** Scores live unauthenticated FHIR R4 Plan-Net `/metadata` and search conformance (`A3`, `A2`, `A1`, or verified SMA `CapabilityStatement`).
   * **`score_dev_portal` (`0–15 pts`):** Scores developer portal reachability/documentation depth (zero-signal bare corporate homepages score `0`), explicit CMS-0057-F line-of-business scope disclosure, delegated UM carve-out transparency, and structured CPT/procedure scope.
2. **`pipeline/refresh_web_dataset.py` (Offline Dataset & AI Discovery Builder):**
   * Joins `all_payer_probes.json`, `epa_disclosures.json`, `intermediary_hubs_snapshot.json`, `cms_0057_payer_universe.json`, and `universe_fhir_probes.json` into `web/data/dataset.json` (+ `.meta.json`).
   * Enforces build-time `116/116` zero-drop join assertions across JSON and Parquet artifacts and verifies `open_lantern_score == score_epa_specs + score_hub_ehr + score_fhir_baseline + score_dev_portal` (`0 <= score <= 100`) on every payer.
   * Emits `web/data/exports/epa_readiness_116_payers.csv`, `web/llms.txt`, `web/llms-full.txt`, and `web/data/dataset.schema.json`.
3. **`pipeline/build_change_history.py` & `pipeline/build_changes_page.py` (Longitudinal History, `/changes/` & `/feed.xml`):**
   * Appends each run's full per-payer signal state to `data/history/run_snapshots.jsonl` and generates `web/data/history.json`.
   * **Retroactive v2 Rescoring:** Historical snapshots are rescored under the active v2 (`45/25/15/15`) formula so methodology updates never appear as artificial payer score movement (`config/methodology_changelog.json` tracks platform/rubric updates separately).
   * **Single-Run Flapping Suppression:** Transient single-run network timeouts that revert on the next run are suppressed from headline movement digests.
   * Emits static `web/changes/index.html` (`/changes/`) and `web/feed.xml` (Atom 1.0 syndication feed).
4. **`pipeline/build_payer_pages.py` & `pipeline/build_og_cards.py` (Static SSR Dossiers & Social Cards):**
   * Prerenders crawlable `/payer/<slug>/index.html` pages with embedded JSON-LD and palette-quantized `1200×630` `og.png` cards across all `387` universe organizations (plus alias redirect pages and `sitemap.xml`), while `build_og_cards.py` renders root `web/og-card.png` and `web/changes/og-card.png`.

---

## 4. Reference-Only & Excluded External Sources

* **CMS Preview National Provider Directory (`scripts/inspect_cms_ndh.py`):** Streaming read-only `.ndjson.zst` audit script used to evaluate CMS's Dec 2026 Preview NPD (`93/116` audited payers present, `2/116` populating ePA endpoints, `0` NDH IG prior-auth extensions). Tracked as research context and **not used in scoring** pending CMS-0062-P finalization.
* **HL7 Da Vinci Confluence Implementations Wiki:** Linked in Research & Data for transparency only and **excluded from datasets and scores** because it is login/WAF-gated and relies on unverified voluntary self-reporting without public FHIR base URLs.
* **Legacy DuckDB County Testbed Modules (`capture_county_testbed.py`, `capture_federal_oracles.py`, `build_warehouse.py`, `export_webapp_data.py`, `run_all.py`):** Retained for reproducible local technical-appendix Parquet builds (`data/exports/*.parquet`); excluded from weekly CMS-0057-F web dataset payloads.
