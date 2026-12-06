# Open Lantern for Payers

**An open, primary-source tracker for US health plan CMS-0057-F electronic prior authorization (ePA) readiness, federal compliance milestones, and local payer lookup for providers and health systems.**

Live Interactive Explorer (GitHub Pages): **https://muhammadc.github.io/open-lantern-payers/**

---

## Why This Exists

Healthcare providers and health systems face sweeping federal prior authorization deadlines under **CMS-0057-F** — with Medicare Advantage and Medicaid/CHIP FFS FHIR APIs due **January 1, 2027**, Medicaid MCOs aligned to 2027 rating periods, and mandatory clinician ePA reporting beginning **January 1, 2028**.

While ONC operates [Lantern](https://lantern.healthit.gov) to monitor *EHR* FHIR endpoints, providers and health systems have had no open, primary-source way to answer a basic operational question: **which health plans in my state are actually ready for FHIR ePA, which ones are routing through clearinghouse hubs or EHR partnerships, and where do delegated UM carve-outs still apply?**

Open Lantern for Payers brings ONC Lantern's transparent telemetry model to US health plans:

1. **Local Market & Plan-Level Lookup (`477` Regulated Parent Orgs · `1,672+` Plan / Brand Aliases):** Search by insurance card brand name (e.g., *WellCare*, *Ambetter*, *Peoples Health*), filter by US state or program, and immediately inspect local payer ePA status, delegated UM carve-outs (EviCore, Carelon, Evolent), and a deterministic **100-point Open Lantern Readiness Scorecard**.
2. **Deep Primary-Source Audits (`100` Major US Health Plans — `87.8%` of Regulated Lives):** Weekly automated probing of public developer portals, live FHIR R4 Plan-Net `/metadata` & search endpoints, `/.well-known/smart-configuration` discovery, and **CMS-0057-F ePA workflow disclosure** across CRD, DTR, PAS Submit, and PAS Push.
3. **Live Intermediary Hub & Federal Registry Telemetry:** Automated scraping of **Availity's CMS-0057-F Payer List** (`24` listed payers, `21` Prior Auth API), CMS's official **State Medicaid Agency (SMA) Endpoint Directory** (`37` SMA FHIR URLs probed live), **PY2027 FFM QHP** machine-readable URLs, and **CMS MA / Medicaid.gov** enrollment registries.

> **Transparency & Provenance:** Zero PHI. Every live probe and federal registry download is archived with a cryptographic **SHA-256 `.meta.json` sidecar**. Every health-plan dossier includes a one-click **"Correct the Record"** GitHub Issue link so payer engineering teams can submit updated public FHIR endpoints or documentation directly.

---

## Live Telemetry Snapshot (`2026-12-06 UTC`)

### CMS-0057-F ePA Readiness & Live FHIR Telemetry (`100` Deep-Audited Health Plans)

| Metric | Live Finding |
| --- | ---: |
| **Deep-Audited US Health Plans** | **100** (`98.5M` regulated lives · `87.8%` of US MA + Medicaid MCO enrollment) |
| **Full CMS-0057-F Regulated Universe** | **477** parent organizations · **1,672** plan/brand aliases · **56** State Medicaid FFS agencies |
| **Public Developer Portal FHIR ePA Specs (CRD/DTR/PAS)** | **2 / 100** (`CareSource`, `Humana`) |
| **Hub / EHR / CMS Early Adopter Signals (No Open Portal Spec)** | **23 / 100** (Availity PA Hub, live EHR CRD/PAS rollouts, CMS Early Adopters) |
| **Machine-Readable FHIR CPT / Prior-Auth Procedure Lists** | **0 / 100** |
| **Open Unauthenticated FHIR Plan-Net APIs (`A3` + `A2`)** | **16 / 100** (`13` A3 Open Anonymous · `3` A2 Open w/ Quirk · `7` A1 Metadata Only · `77` A0 Gated/Unavail) |
| **Live Universe Probes (Deep SMART + 37 SMAs + QHP MR)** | **172** organizations probed independently (`11/37` SMA valid FHIR CapabilityStatements) |

---

## Repository Layout

```text
open-lantern-payers/
├── config/
│   ├── payers.json                 # 100 deep-audited US health plans + query adapters
│   ├── epa_disclosures.json        # Primary-source CMS-0057-F ePA workflow & UM disclosures
│   ├── regulatory_deadlines.json   # Federal Register CFR citations & statutory milestones
│   ├── medicaid_ffs_agencies.json  # 56 US state & territory Medicaid FFS agencies
│   └── testbed_counties.json       # Technical appendix: 2-county Florida testbed config
├── pipeline/
│   ├── probe_plannet.py            # Async live /metadata + search + pagination prober (100 payers)
│   ├── ingest_intermediary_hubs.py # Live Availity CMS-0057-F payer list & companion guide harvester
│   ├── build_payer_universe.py     # 477-org CMS-0057-F registry + 1,672 plan aliases + CMS SMA directory
│   ├── probe_universe_endpoints.py # Live SMART-on-FHIR, 37 SMA Medicaid & PY2027 QHP MR prober
│   ├── audit_payer_portals.py      # SHA-256 diff-cached developer portal ePA keyword auditor
│   ├── refresh_web_dataset.py      # Deterministic 100-pt scorecard & web/data/dataset.json builder
│   └── common.py                   # SHA-256 sidecars, USPS Pub 28, E.164, Luhn NPI helpers
├── data/
│   ├── raw/plannet/                # Live raw /metadata & smoke responses + .meta.json
│   ├── raw/hubs/                   # Live Availity hub snapshots + .meta.json
│   ├── raw/universe_probes/        # Live SMART, SMA Medicaid & QHP MR probe results
│   ├── registry/                   # 477-org CMS-0057-F payer universe JSON & Parquet
│   └── history/                    # Longitudinal weekly probe_timeseries.jsonl
├── web/                            # Zero-dependency static explorer (GitHub Pages)
├── tests/
│   ├── test_hub_and_universe.py    # Data contract & 100-pt scorecard rubric tests
│   └── test_webapp_ui.py           # Playwright Desktop (1440x900) & Mobile (390x844) checks
└── .github/
    ├── ISSUE_TEMPLATE/correct-the-record.yml
    └── workflows/
        ├── deploy_pages.yml        # Static GitHub Pages deploy
        └── weekly_probe.yml        # Weekly Monday 06:00 UTC automated live refresh
```

---

## Reproducing Locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 1. Run live 100-payer Plan-Net probe
PYTHONPATH=. python3 -m pipeline.probe_plannet

# 2. Scrape live Availity CMS-0057-F intermediary hub roster
PYTHONPATH=. python3 -m pipeline.ingest_intermediary_hubs

# 3. Build 477-org CMS-0057-F regulated payer universe & 1,672+ plan aliases
PYTHONPATH=. python3 -m pipeline.build_payer_universe

# 4. Run live SMART-on-FHIR, CMS SMA Medicaid & QHP MR endpoint probes
PYTHONPATH=. python3 -m pipeline.probe_universe_endpoints

# 5. Audit all 100 developer portals (SHA-256 diff-cached) & refresh web dataset
PYTHONPATH=. python3 -m pipeline.audit_payer_portals
PYTHONPATH=. python3 -m pipeline.refresh_web_dataset

# 6. Run contract tests & Playwright Desktop/Mobile UI verification
pytest -v tests/test_hub_and_universe.py
PYTHONPATH=. python3 tests/test_webapp_ui.py
```

---

## Technical Appendix: 2-County Florida Directory Ground-Truth Audit

In addition to national ePA readiness and Plan-Net endpoint telemetry, the **Research & Data** tab archives a deeper technical reconciliation of **7 open Florida Plan-Net APIs** across **Miami-Dade County** (`FIPS 12086`, Urban Metro: `3,071` listings, `2,118` unique NPIs, `65.7%` composite discrepancy) and **Hendry County** (`FIPS 12051`, Rural HRSA HPSA: `915` listings, `543` unique NPIs, `80.5%` composite discrepancy), reconciled against raw CMS NPPES V2, CMS PECOS PPEF, CMS Order & Referring, and HHS-OIG LEIE exclusion registries (`pipeline/capture_federal_oracles.py`, `pipeline/capture_county_testbed.py`, `pipeline/build_warehouse.py`).

---

## License

This entire project — including source code, configuration, telemetry snapshots, and open Parquet/JSON/CSV datasets — is licensed under **Creative Commons Attribution 4.0 International ([CC BY 4.0](LICENSE))**.
