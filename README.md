# Open Lantern for Payers

**An open, primary-source tracker for US health plan CMS-0057-F electronic prior authorization (ePA) readiness, federal compliance milestones, and local payer lookup for providers and health systems.**

Live Interactive Explorer: **https://payerlantern.org/**  
Weekly Changes & Atom Feed: **https://payerlantern.org/changes/** · **`https://payerlantern.org/feed.xml`**  
GitHub Pages Mirror: **https://muhammadc.github.io/open-lantern-payers/**  
Remote MCP Server (`streamable-http`): **`https://payerlantern.org/mcp`**  
Process & Crawler Architecture: **[`docs/DATA_COLLECTION_AND_PIPELINE.md`](docs/DATA_COLLECTION_AND_PIPELINE.md)**

---

## Why This Exists

Healthcare providers and health systems face federal prior authorization deadlines under **CMS-0057-F**. Medicare Advantage and Medicaid/CHIP FFS FHIR APIs are due **January 1, 2027**, Medicaid MCOs align to 2027 rating periods, and mandatory clinician ePA reporting begins **January 1, 2028**.

ONC operates [Lantern](https://lantern.healthit.gov) to monitor *EHR* FHIR endpoints, but providers and health systems have had no open way to check which health plans in their state are actually ready for FHIR ePA, which ones route through clearinghouse hubs or EHR partnerships, and where delegated UM carve-outs apply.

Open Lantern for Payers brings ONC Lantern's public telemetry model to US health plans:

1. **Local Market & Plan-Level Lookup (`387` Regulated Parent Orgs · `1,500+` Plan / Brand Aliases):** Search by insurance card brand name (e.g., *WellCare*, *Ambetter*, *Peoples Health*), filter by US state or program, and inspect local payer ePA status, delegated UM carve-outs (EviCore, Carelon, Evolent, Cohere, TurningPoint), prerendered `/payer/<slug>/` dossiers, and a deterministic **100-point Open Lantern Readiness Scorecard (`45 / 25 / 15 / 15`)**.
2. **Deep Multi-Surface Primary-Source Audits (`116` Major US Health Plans, `92.4%` of Regulated Lives):** Weekly automated probing of public developer portals, affiliated provider-news/bulletin websites & blogs, XML sitemaps & RSS/Atom feeds, headless Chromium thin-SPA catalogs, PDF companion guides & provider newsletters (`pypdf`), live FHIR R4 Plan-Net `/metadata` & search endpoints, unscored SMART-on-FHIR telemetry, and **CMS-0057-F ePA workflow disclosure** across CRD, DTR, PAS Submit, and PAS Subscription.
3. **Live Intermediary Hub & Clearinghouse Telemetry:** Automated weekly scraping of **both open CMS-0057-F FHIR hub rosters** — **Availity's CMS-0057-F Payer List** (`24` listed payers, `21` Prior Auth API) and **OnyxOS / Safhir's Data Providers Roster** (`61` production active orgs, `32` active ePA incl. `19` State Medicaid FFS agencies and `10` deep-audited health plans) — alongside structured tracking of **9 partner-gated hubs & legacy EDI clearinghouses** (**BCBSA Interoperability Hub**, **Optum Real / Change Healthcare**, **Cohere Health**, **Waystar**, **Experian Health**, **CoverMyMeds Medical PA**, **Cognizant TriZetto / SSI / Inovalon**, **Rhyme / 1upHealth / Opala / MCG**, and **Bilateral EHR Networks**), plus CMS's official **State Medicaid Agency (SMA) Endpoint Directory** (`37` listed agencies), **PY2027 FFM QHP** medical machine-readable URLs (joined with CMS Plan Attributes PUF to exclude SADPs and Cost/PACE plans), and **CMS MA / Medicaid.gov** enrollment registries.

> **Transparency & Provenance:** Zero PHI. Every live probe and federal registry download is archived with a cryptographic **SHA-256 `.meta.json` sidecar**. Multi-surface crawler discoveries populate a human-reviewed triage queue (`data/disclosures_review_queue.json`) rather than auto-inflating scores from marketing copy. Every health-plan dossier includes a one-click **"Correct the Record"** submission flow so payer engineering teams can submit updated public FHIR endpoints or documentation directly. `operational_status` (`verified_fhir`, `epa_documented`, `hub_signal`, `metadata_qhp`, `portal_gated`, `unmapped`, `registry_only`) reflects the highest live verification signal across FHIR Plan-Net reachability, intermediary hub listings, and public ePA developer-portal disclosures.

---

## Live Telemetry Snapshot (`2026-12-31 UTC`)

### CMS-0057-F ePA Readiness & Live FHIR Telemetry (`116` Deep-Audited Health Plans)

| Metric | Live Finding |
| --- | ---: |
| **Deep-Audited US Health Plans** | **116** (`103.2M` regulated lives · `92.4%` of `111.7M` US MA + Medicaid MCO enrollment) |
| **Full CMS-0057-F Regulated Universe** | **387** parent organizations (`116` deep-audited + `271` registry-tracked) · **1,569** plan/brand aliases · **56** State Medicaid FFS agencies |
| **Public Developer Portal FHIR ePA Specs (`fhir_documented`)** | **11 / 116** (`Devoted Health`, `BCBS Rhode Island`, `UHC / Optum`, `Community Health Group`, `Blue KC`, `Aetna / CVS Health`, `CHRISTUS Health Plan`, `Florida Blue`, `Blue Shield of California`, `Blue Cross NC`, `BCBS South Carolina`) |
| **Portal Preview / Companion Guide / Coming-Soon (`preview_documented`)** | **30 / 116** (`BCBS Michigan`, `Humana`, `Elevance / Anthem`, `Horizon BCBSNJ`, `Network Health`, `HCSC`, `Kaiser Permanente`, `Highmark`, `AmeriHealth Caritas`, `CareSource`, `Wellmark`, `HealthSpring`, `Sharp`, `UPMC`, `Healthfirst`, + `15` regional plans) |
| **Hub / EHR / CMS Early Adopter Signals (No Open Portal Spec)** | **18 / 116** (`59 / 116` total plans with active public specs, previews, or hub/EHR/Early Adopter signals · `57 / 116` completely unannounced · `75 / 116` without portal ePA docs [`10` `delegated_only` + `65` `undisclosed`]) |
| **Delegated Specialty UM Carve-Outs Documented** | **35 / 116** (`EviCore`, `Carelon MBM`, `Evolent`, `Cohere Health`, `TurningPoint`, `CA Capitated IPAs`) |
| **Tracked Clearinghouses & Multi-Payer Hubs** | **11** (`2` open FHIR PA rosters: **Availity** `24` plans / `21` PA & **OnyxOS / Safhir** `61` active / `32` ePA [`31` matched orgs] + `9` partner-gated & legacy EDI 278 hubs) |
| **Machine-Readable FHIR CPT / Prior-Auth Procedure Lists** | **0 / 116** |
| **Open Unauthenticated FHIR Plan-Net APIs (`A3` + `A2`)** | **17 / 116** (`13` A3 Open Anonymous · `4` A2 Open w/ Quirk · `9` A1 Metadata Only · `9` A0 Gated/Unavail · `81` U Not Cataloged · `599 ms` median `/metadata` latency) |
| **Live Universe Probes (Evaluated vs. HTTP-Probed)** | **173** orgs evaluated / **92** HTTP-probed (`72` FHIR: `35` Plan-Net SMART telemetry [`81` skipped no URL, `5` valid SMART] + `13/37` SMA valid CapabilityStatements [`17` DNS failures, `7` SMART valid] · `20` separate QHP MR JSON checks [`17/20` valid]) |
| **Multi-Surface Portal, News & PDF Discovery Coverage** | **116** primary portals + **80 / 116** payers verified on secondary/affiliated web & news surfaces + **11** shared hub/UM/EHR surfaces (`278` triaged candidates incl. `96` PDFs & `96` off-domain pages) |

### Deterministic 100-Point v2 Readiness Rubric (`45 / 25 / 15 / 15`)

| Category | Max Points | What Is Measured |
| --- | ---: | --- |
| **1. Public Portal ePA Workflow Specs** | **45 pts** | Verifiable HL7 Da Vinci **CRD**, **DTR**, **PAS Submit** (`Claim/$submit`), and **PAS Subscription / `$inquire`** specifications published on the payer's public developer portal or companion guide (graduated across open, auth-gated, hub-preview, and coming-soon states). |
| **2. Live EHR & Open PA Hub Execution** | **25 pts** | Confirmed live EHR FHIR ePA production rollouts (Epic CRD, athenahealth CRD/DTR/PAS), open **Availity** or **OnyxOS / Safhir** Prior Authorization hub listings, and **CMS Health Tech Ecosystem ePA Early Adopter** pledges. |
| **3. Live Public FHIR R4 Plan-Net Baseline** | **15 pts** | Unauthenticated live HTTP reachability, valid FHIR R4 `CapabilityStatement` (`/metadata`), and resource bundle search conformance (`A3 / A2 / A1` access postures). |
| **4. Portal Quality & Scope Transparency** | **15 pts** | Reachable developer documentation (zero-signal bare homepages score `0`), explicit CMS-0057-F line-of-business scope disclosure, delegated specialty UM carve-out transparency, and structured CPT/procedure scope. *(Plan-Net SMART discovery is unscored telemetry — `0 pts`.)* |

---

## How Weekly Data Collection & Multi-Surface Crawling Works

Every Monday morning (`3:45 AM America/Los_Angeles` / `6:45 AM ET`, after overnight payer and state MMIS maintenance windows close, with a `12:45 UTC` self-healing backup cron), [`.github/workflows/weekly_probe.yml`](.github/workflows/weekly_probe.yml) executes a 6-stage, zero-PHI primary-source pipeline. See **[`docs/DATA_COLLECTION_AND_PIPELINE.md`](docs/DATA_COLLECTION_AND_PIPELINE.md)** for full technical specifications:

1. **Intermediary Hub Roster Harvesting (`pipeline/ingest_intermediary_hubs.py`):** Scrapes **Availity** (`availity.com/cms-0057-f-payer-list/` + Companion Guide environment URLs) and **OnyxOS / Safhir** (`developer.safhir.io/portal/data-providers/list`), resolves raw plan strings to canonical `payer_id` / `org_id` entries via `config/entity_resolution.json`, isolates per-hub Cloudflare `403` WAF challenges behind a 14-day freshness guard without corrupting `.meta.json` provenance sidecars, and joins 9 partner-gated hubs from `config/external_signals.json`.
2. **Live 116-Payer FHIR R4 Plan-Net Probing (`pipeline/probe_plannet.py`):** Issues bounded async unauthenticated requests (`OpenLanternForPayers/0.1`) against `/metadata` and all 8 Da Vinci PDex Plan-Net resource types, testing search parameters, `next`-link pagination, CMS-4208-F2 bulk export signals, and `A3`–`U` access postures.
3. **CMS-0057-F Regulated Universe Assembly (`pipeline/build_payer_universe.py`):** Joins CMS Medicare Advantage Monthly Enrollment, Medicaid.gov Managed Care Enrollment (Table 4), `56` State/Territory Medicaid FFS agencies (`config/medicaid_ffs_agencies.json`), CMS's `37`-agency State Medicaid Agency (SMA) Endpoint Directory, and CMS PY2027 FFM QHP Machine-Readable PUF (cross-joined with Plan Attributes PUF to exclude SADPs and Cost/PACE contracts) into **`387` parent organizations** and **`1,569` plan/brand aliases**.
4. **Universe SMART, SMA Medicaid & QHP Endpoint Probing (`pipeline/probe_universe_endpoints.py`):** Evaluates `173` candidate universe organizations (`92` live HTTP probes across `35` Plan-Net `.well-known/smart-configuration` URLs, `37` State Medicaid Agency FHIR endpoints, and `20` FFM QHP `index.json` machine-readable files).
5. **Multi-Surface Portal, Website, Blog, Feed, SPA & PDF Discovery (`pipeline/audit_payer_portals.py`):**
   - **Affiliated Surfaces Map (`config/affiliated_surfaces.json`):** Scans each plan's primary developer portal alongside mapped parent/sister domains, provider-bulletin hubs, newsrooms, blogs, and `11` shared clearinghouse/UM/EHR surfaces (`availity`, `onyx-safhir`, `carelon`, `evicore-evernorth`, `evolent`, `cohere-health`, `1uphealth`, `bcbsa-opala`, `epic-ehr`, `athenahealth-ehr`, `smile-digital`).
   - **Sitemaps, `robots.txt` & RSS/Atom Feeds:** Parses `/sitemap.xml`, `<sitemapindex>` trees, `robots.txt` `Sitemap:` directives, RSS 2.0, Atom, and HTML `<link rel="alternate">` feeds for ePA/FHIR slugs (`prior-auth`, `crd`, `dtr`, `pas`, `cms-0057`, `companion-guide`) and provider news (`/providers/.../news`, `bulletins`, `alerts`, `newsletters`, `press-releases`, `our-blog`).
   - **1-Hop Catalog/News Crawl, Embedded JSON & DOM Section Scoping:** Follows 1-hop API catalog and provider-news links (preserving query parameters such as `?tag=clinical`), extracts inline OpenAPI/Swagger, Next.js/Drupal JSON state, and JSON-LD article metadata from `<script>` tags, and segments HTML sections so Drug Formulary / Part D Rx cards cannot false-trigger medical ePA markers.
   - **Sandboxed Playwright Thin-SPA Fallback:** Renders thin client-side React/Angular/Apigee/MuleSoft developer portals in headless Chromium (capturing rendered DOM + XHR catalog JSON) behind a strict `context.route("**/*", ...)` SSRF subrequest blocker.
   - **Gated PDF Companion-Guide & Provider-Bulletin Extraction (`pypdf`):** Streams positive-gated `.pdf` documents and `application/pdf` responses (12 MB / 25-page cap, `ETag`/`Last-Modified` + SHA-256 cached), extracting body text, embedded PDF link annotations, concrete FHIR base URLs, release dates, production vs. sandbox availability, LOB exclusions, and Da Vinci IG markers (`$questionnaire-package`, `Claim/$submit`, `Claim/$inquire`, CDS Hooks, R5 Backport Subscriptions).
   - **Human-in-the-Loop Triage Queue (`data/disclosures_review_queue.json`):** Flags uncovered or partial-gap candidates via GitHub Actions `::notice::` annotations without auto-modifying scores. Reviewed false-positive dismissals (`review_dismissed` in `config/epa_disclosures.json`) are scoped to exact canonical URLs and marker fingerprints so newly added specs automatically re-enter triage.
6. **Dataset Enrichment, Longitudinal Changelog & Static SSR Build (`refresh_web_dataset.py`, `build_change_history.py`, `build_changes_page.py`, `build_payer_pages.py`):** Computes deterministic v2 (`45/25/15/15`) scores, verifies zero-drop `116/116` join & score-decomposition contracts, appends weekly snapshots to `data/history/run_snapshots.jsonl` (suppressing single-run network flapping and retroactively rescoring historical runs under v2), emits `/changes/` + `/feed.xml` + `llms.txt` / `llms-full.txt` + `dataset.schema.json`, runs `pytest` contract gates before committing, and triggers static builds of `387+` `/payer/<slug>/` dossiers and quantized Open Graph PNGs on Cloudflare Pages and GitHub Pages.

---

## AI Agents, `llms.txt` & Remote MCP Server

Open Lantern for Payers exposes a public, accountless **Model Context Protocol (MCP)** server over Streamable HTTP alongside static machine-readable discovery artifacts—requiring zero API keys, zero OAuth setup, and zero local `npm` packages.

* **Remote MCP Endpoint (`streamable-http`):** `https://payerlantern.org/mcp`
* **MCP Server Card Discovery:** [`https://payerlantern.org/.well-known/mcp/server-card.json`](https://payerlantern.org/.well-known/mcp/server-card.json)
* **Single-Fetch LLM Context (`llmstxt.org`):** [`llms.txt`](https://payerlantern.org/llms.txt) (concise index) · [`llms-full.txt`](https://payerlantern.org/llms-full.txt) (complete v2 rubric + all 116 payers in one Markdown table)
* **Dataset JSON Schema:** [`https://payerlantern.org/data/dataset.schema.json`](https://payerlantern.org/data/dataset.schema.json)
* **Browser WebMCP:** Pages automatically register `search_payers` and `get_payer_dossier` via `navigator.modelContext` in WebMCP-capable agentic browsers.

### Quick Connect (MCP Clients)

**Claude Code CLI:**
```bash
claude mcp add --transport http payerlantern https://payerlantern.org/mcp
```

**Gemini CLI / Antigravity CLI:**
```bash
gemini mcp add --transport http payerlantern https://payerlantern.org/mcp
```

**`.mcp.json` / Cursor / VS Code / Claude Desktop (HTTP):**
```json
{
  "mcpServers": {
    "payerlantern": {
      "type": "http",
      "url": "https://payerlantern.org/mcp"
    }
  }
}
```

### Available MCP Tools & Resources

| Tool / Resource | Type | Arguments / URI | Returns |
| --- | --- | --- | --- |
| `search_payers` | Tool | `query`, `state` (2-letter), `disclosure_tier` (`fhir_documented`, `preview_documented`, `delegated_only`, `undisclosed`), `program`, `um_vendor` (`evicore`, `carelon`, `evolent`, etc.), `min_score` (`0-100`), `include_universe` (`bool`), `limit` (`1-100`) | Ranked health plans (`116` deep-audited by default, or all `387` regulated orgs when `include_universe: true`) with v2 sub-scores, workflows, and dossier URLs |
| `get_payer_dossier` | Tool | `payer_id` *(required — canonical `payer_id`, `org_id`, display name, or brand alias like `"Ambetter"` or `"uhc-optum"`)* | Full primary-source payer dossier + deterministic 4-part v2 score breakdown (`45 / 25 / 15 / 15`) |
| `get_epa_market_summary` | Tool | *(none)* | Snapshot timestamp, v2 rubric definitions, disclosure tier & workflow counts, regulated lives coverage, and live Availity / OnyxOS hub totals |
| `dataset.json` / `llms.txt` / `llms-full.txt` | Resources | `https://payerlantern.org/data/dataset.json` · `.../llms.txt` · `.../llms-full.txt` | Raw JSON telemetry dataset or pre-rendered Markdown context via `resources/read` |

### Sample Direct JSON-RPC 2.0 Calls (`curl`)

**1. List available MCP tools (`tools/list`):**
```bash
curl -sS https://payerlantern.org/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

**2. Fetch a full payer dossier & 4-part score breakdown (`get_payer_dossier`):**
```bash
curl -sS https://payerlantern.org/mcp \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": 2,
    "method": "tools/call",
    "params": {
      "name": "get_payer_dossier",
      "arguments": { "payer_id": "uhc-optum" }
    }
  }'
```

**3. Filter plans in a specific state by Delegated UM vendor or score (`search_payers`):**
```bash
curl -sS https://payerlantern.org/mcp \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": 3,
    "method": "tools/call",
    "params": {
      "name": "search_payers",
      "arguments": {
        "state": "NJ",
        "um_vendor": "evicore",
        "limit": 10
      }
    }
  }'
```

**4. Pull national CMS-0057-F readiness & clearinghouse hub totals (`get_epa_market_summary`):**
```bash
curl -sS https://payerlantern.org/mcp \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": 4,
    "method": "tools/call",
    "params": {
      "name": "get_epa_market_summary",
      "arguments": {}
    }
  }'
```

---

## Repository Layout

```text
open-lantern-payers/
├── config/
│   ├── domain_schema.json          # Single-source taxonomy & deterministic 45/25/15/15 scoring weights
│   ├── payers.json                 # 116 deep-audited US health plans + query adapters (5 mutually exclusive segments)
│   ├── epa_disclosures.json        # Curated CMS-0057-F ePA workflow, UM carve-out & scoped dismissal records
│   ├── affiliated_surfaces.json    # Sister/parent domains, provider-news/blog URLs & 11 shared hub/UM/EHR surfaces
│   ├── entity_resolution.json      # Declarative parent-org rules, brand aliases & SADP/Cost/PACE exclusion filters
│   ├── external_signals.json       # CMS Early Adopters, confirmed EHR launches & 9 partner-gated hubs
│   ├── methodology_changelog.json  # Dated platform & methodology changelog for /changes/ and /feed.xml
│   ├── regulatory_deadlines.json   # Federal Register CFR citations & statutory milestones
│   └── medicaid_ffs_agencies.json  # 56 US state & territory Medicaid FFS agencies
├── docs/
│   └── DATA_COLLECTION_AND_PIPELINE.md # Full technical guide to weekly probes, multi-surface crawlers & scoring
├── pipeline/
│   ├── domain.py                   # Shared domain models & deterministic 100-pt v2 scoring engine
│   ├── ingest_intermediary_hubs.py # Live Availity & OnyxOS/Safhir CMS-0057-F hub harvester (with WAF isolation)
│   ├── probe_plannet.py            # Async live /metadata + 8-resource search + pagination prober (116 payers)
│   ├── build_payer_universe.py     # 387-org CMS-0057-F registry + 1,569 plan aliases + CMS SMA directory
│   ├── probe_universe_endpoints.py # Live SMART-on-FHIR, 37 SMA Medicaid & PY2027 QHP MR prober
│   ├── audit_payer_portals.py      # Multi-surface portal, sitemap, RSS/Atom, news/blog, SPA & PDF crawler + review queue
│   ├── refresh_web_dataset.py      # Dataset enricher, contract verifier, llms.txt / llms-full.txt & JSON Schema builder
│   ├── build_change_history.py     # Per-run snapshots, retroactive v2 rescoring, run diffs & flapping suppression
│   ├── build_changes_page.py       # Static /changes/ weekly log & /feed.xml Atom syndication builder
│   ├── build_payer_pages.py        # Static SSR /payer/<slug>/ dossiers, 387 quantized 1200x630 OG cards & sitemap
│   ├── build_og_cards.py           # Root and /changes/ social preview PNG generator
│   └── common.py                   # Hop-by-hop SSRF guards, SHA-256 sidecars, USPS Pub 28, E.164 & NPI helpers
├── scripts/
│   ├── backfill_change_signals.py  # Offline git-history signal backfill for longitudinal run_snapshots.jsonl
│   └── inspect_cms_ndh.py          # Read-only streaming empirical audit of CMS Preview National Provider Directory
├── data/
│   ├── raw/plannet/                # Live raw /metadata & smoke responses + .meta.json
│   ├── raw/hubs/                   # Live Availity & OnyxOS/Safhir hub snapshots + .meta.json
│   ├── raw/universe_probes/        # Live SMART, SMA Medicaid & QHP MR probe results + .meta.json
│   ├── audits/                     # portal_audit_report.json (+ .meta.json) & SHA-256 portal_hash_cache.json
│   ├── disclosures_review_queue.json # Human-in-the-loop triage queue for newly detected web/blog/PDF signals
│   ├── registry/                   # 387-org CMS-0057-F payer universe JSON & ZSTD Parquet
│   └── history/                    # probe_timeseries.jsonl + run_snapshots.jsonl (one full snapshot per run)
├── web/                            # Zero-dependency static explorer, /changes/, feed.xml, llms.txt, _headers & .well-known/mcp
├── worker/
│   ├── mcp/                        # Stateless Cloudflare Worker serving Streamable HTTP MCP JSON-RPC 2.0 at payerlantern.org/mcp
│   └── correct-the-record/         # Accountless GitHub Issue triage relay Worker
├── tests/
│   ├── test_architecture_contracts.py # Cross-layer config, SSRF redirect & path-containment contract tests
│   ├── test_hub_and_universe.py    # Universe joins, WAF fallback & 100-pt v2 scorecard rubric tests
│   ├── test_change_history.py      # Snapshot backfill, run-diff & flapping suppression tests
│   ├── test_changes_page.py        # /changes/ SSR HTML, XSS escaping & Atom feed contract tests
│   ├── test_payer_pages.py         # Static SSR per-payer HTML, quantized OG image, CSP & routing tests
│   ├── test_workers.py             # Node 22 dynamic contract tests for MCP & Correct-the-Record Workers
│   └── test_webapp_ui.py           # Playwright Desktop (1440x900) & Mobile (390x844) end-to-end UI verification
└── .github/
    ├── ISSUE_TEMPLATE/correct-the-record.yml
    └── workflows/
        ├── deploy_pages.yml        # Static GitHub Pages build & deploy
        └── weekly_probe.yml        # Weekly Monday automated live probe, crawler, contract test & commit workflow
```

---

## Reproducing Locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade "pip>=26.2"
pip install -e ".[dev]"
playwright install chromium

# Offline rebuild (recommended — zero external network requests; rebuilds dataset.json, history.json,
# /changes/, feed.xml, llms.txt, llms-full.txt, dataset.schema.json, and disclosures_review_queue.json):
PYTHONPATH=. python3 -m pipeline.audit_payer_portals --build-review-queue
PYTHONPATH=. python3 -m pipeline.refresh_web_dataset

# Optional full static site build (emits _site/ with 387+ prerendered /payer/<slug>/ pages & OG cards):
PYTHONPATH=. python3 -m pipeline.build_payer_pages --web-dir web --output-dir _site --base-url https://payerlantern.org

# Full live network refresh (executed weekly in CI via .github/workflows/weekly_probe.yml):
PYTHONPATH=. python3 -m pipeline.ingest_intermediary_hubs
PYTHONPATH=. python3 -m pipeline.probe_plannet
PYTHONPATH=. python3 -m pipeline.build_payer_universe
PYTHONPATH=. python3 -m pipeline.probe_universe_endpoints
PYTHONPATH=. python3 -m pipeline.audit_payer_portals
PYTHONPATH=. python3 -m pipeline.refresh_web_dataset

# Run contract, Worker, SSR & Playwright Desktop/Mobile UI verification:
pytest -v
PYTHONPATH=. python3 tests/test_webapp_ui.py
```

---

## Suggested Citation

If you reference Open Lantern for Payers, its readiness scorecard, or its open datasets in articles, briefings, or research, please cite:

> Chebli, Muhammad ([@muhammadc](https://x.com/muhammadc)). *Open Lantern for Payers: CMS-0057-F ePA Readiness & FHIR Telemetry*. 2026. https://payerlantern.org/ (GitHub: https://github.com/muhammadc/open-lantern-payers). Licensed under CC BY 4.0.

```bibtex
@misc{chebli2026payerlantern,
  author       = {Chebli, Muhammad},
  title        = {Open Lantern for Payers: CMS-0057-F ePA Readiness \& FHIR Telemetry},
  year         = {2026},
  howpublished = {\url{https://payerlantern.org/}},
  note         = {X: @muhammadc; GitHub: https://github.com/muhammadc/open-lantern-payers; CC BY 4.0}
}
```

---

## License

This project (source code, configuration, telemetry snapshots, and open Parquet/JSON/CSV datasets) is licensed under **Creative Commons Attribution 4.0 International ([CC BY 4.0](LICENSE))**.

---

## Data & Trademarks Notice

Data was accessed exclusively from publicly available sources, regulatory registries, and vendor websites for independent research and informational comparison. All product names, company names, logos, trademarks, service marks, and copyrights are the property of their respective owners; their inclusion does not imply endorsement, affiliation, or sponsorship.
