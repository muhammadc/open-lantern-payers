# Open Lantern for Payers

**An open, primary-source tracker for US health plan CMS-0057-F electronic prior authorization (ePA) readiness, federal compliance milestones, and local payer lookup for providers and health systems.**

Live Interactive Explorer: **https://muhammadc.github.io/open-lantern-payers/** 
Alt domain: **https://payerlantern.org/**

---

## Why This Exists

Healthcare providers and health systems face federal prior authorization deadlines under **CMS-0057-F**. Medicare Advantage and Medicaid/CHIP FFS FHIR APIs are due **January 1, 2027**, Medicaid MCOs align to 2027 rating periods, and mandatory clinician ePA reporting begins **January 1, 2028**.

ONC operates [Lantern](https://lantern.healthit.gov) to monitor *EHR* FHIR endpoints, but providers and health systems have had no open way to check which health plans in their state are actually ready for FHIR ePA, which ones route through clearinghouse hubs or EHR partnerships, and where delegated UM carve-outs apply.

Open Lantern for Payers brings ONC Lantern's public telemetry model to US health plans:

1. **Local Market & Plan-Level Lookup (`430` Regulated Parent Orgs · `1,700+` Plan / Brand Aliases):** Search by insurance card brand name (e.g., *WellCare*, *Ambetter*, *Peoples Health*), filter by US state or program, and inspect local payer ePA status, delegated UM carve-outs (EviCore, Carelon, Evolent), and a deterministic **100-point Open Lantern Readiness Scorecard**.
2. **Deep Primary-Source Audits (`116` Major US Health Plans, `92.3%` of Regulated Lives):** Weekly automated probing of public developer portals, live FHIR R4 Plan-Net `/metadata` & search endpoints, unscored SMART-on-FHIR telemetry, and **CMS-0057-F ePA workflow disclosure** across CRD, DTR, PAS Submit, and PAS Subscription.
3. **Live Intermediary Hub & Clearinghouse Telemetry:** Automated weekly scraping of **both open CMS-0057-F FHIR hub rosters** — **Availity's CMS-0057-F Payer List** (`24` listed payers, `21` Prior Auth API) and **OnyxOS / Safhir's Data Providers Roster** (`61` production active orgs, `29` active ePA incl. `19` State Medicaid FFS agencies and `8` deep-audited health plans) — alongside structured tracking of **9 partner-gated hubs & legacy EDI clearinghouses** (**BCBSA Interoperability Hub**, **Optum Real / Change Healthcare**, **Cohere Health**, **Waystar**, **Experian Health**, **CoverMyMeds Medical PA**, **Cognizant TriZetto / SSI / Inovalon**, **Rhyme / 1upHealth / Opala / MCG**, and **Bilateral EHR Networks**), plus CMS's official **State Medicaid Agency (SMA) Endpoint Directory** (`37` listed agencies), **PY2027 FFM QHP** medical machine-readable URLs (joined with CMS Plan Attributes PUF to exclude SADPs), and **CMS MA / Medicaid.gov** enrollment registries.

> **Transparency & Provenance:** Zero PHI. Every live probe and federal registry download is archived with a cryptographic **SHA-256 `.meta.json` sidecar**. Every health-plan dossier includes a one-click **"Correct the Record"** GitHub Issue link so payer engineering teams can submit updated public FHIR endpoints or documentation directly. `operational_status` (`verified_fhir`, `hub_signal`, `epa_documented`, `metadata_qhp`, `portal_gated`, `registry_only`) reflects the highest live verification signal across FHIR Plan-Net reachability, intermediary hub listings, and public ePA developer-portal disclosures.

---

## Live Telemetry Snapshot (`2026-12-17 UTC`)

### CMS-0057-F ePA Readiness & Live FHIR Telemetry (`116` Deep-Audited Health Plans)

| Metric | Live Finding |
| --- | ---: |
| **Deep-Audited US Health Plans** | **116** (`103.3M` regulated lives · `92.3%` of US MA + Medicaid MCO enrollment) |
| **Full CMS-0057-F Regulated Universe** | **430** parent organizations · **1,755** plan/brand aliases · **56** State Medicaid FFS agencies |
| **Public Developer Portal FHIR ePA Specs (CRD/DTR/PAS)** | **3 / 116** (`CareSource`, `Blue Cross NC`, `BCBS Rhode Island`) · **7 / 116** Portal Preview (`UHC`, `Aetna`, `Wellmark`, `HealthSpring`, `Sharp`, `Alliance Health`, `CCA`) |
| **Hub / EHR / CMS Early Adopter Signals (No Open Portal Spec)** | **27 / 116** (Availity PA Hub, OnyxOS / Safhir active ePA hub, live EHR rollouts, CMS Early Adopters) |
| **Tracked Clearinghouses & Multi-Payer Hubs** | **11** (`2` open FHIR PA rosters: **Availity** `24` plans / `21` PA & **OnyxOS / Safhir** `61` active / `29` ePA + `9` partner-gated & legacy EDI 278 hubs) |
| **Machine-Readable FHIR CPT / Prior-Auth Procedure Lists** | **0 / 116** |
| **Open Unauthenticated FHIR Plan-Net APIs (`A3` + `A2`)** | **19 / 116** (`14` A3 Open Anonymous · `5` A2 Open w/ Quirk · `9` A1 Metadata Only · `7` A0 Gated/Unavail · `81` U No Public Endpoint) |
| **Live Universe Probes (Evaluated vs. HTTP-Probed)** | **173** orgs evaluated / **91** HTTP-probed (`71` FHIR: `34` Plan-Net SMART telemetry [`82` skipped no URL] + `14/37` SMA valid CapabilityStatements [`17` DNS failures, `6` SMART valid] · `20` separate QHP MR JSON checks [`17/20` valid]) |

---

## Repository Layout

```text
open-lantern-payers/
├── config/
│   ├── payers.json                 # 116 deep-audited US health plans + query adapters (5 mutually exclusive segments)
│   ├── epa_disclosures.json        # Primary-source CMS-0057-F ePA workflow & UM disclosures
│   ├── regulatory_deadlines.json   # Federal Register CFR citations & statutory milestones
│   ├── medicaid_ffs_agencies.json  # 56 US state & territory Medicaid FFS agencies
│   └── testbed_counties.json       # Technical appendix: 2-county Florida testbed config
├── pipeline/
│   ├── probe_plannet.py            # Async live /metadata + search + pagination prober (116 payers)
│   ├── ingest_intermediary_hubs.py # Live Availity & OnyxOS/Safhir CMS-0057-F hub roster harvester
│   ├── build_payer_universe.py     # 430-org CMS-0057-F registry + 1,755 plan aliases + CMS SMA directory
│   ├── probe_universe_endpoints.py # Live SMART-on-FHIR, 37 SMA Medicaid & PY2027 QHP MR prober
│   ├── audit_payer_portals.py      # SHA-256 diff-cached developer portal ePA keyword auditor
│   ├── refresh_web_dataset.py      # Deterministic 100-pt scorecard & web/data/dataset.json builder
│   ├── build_change_history.py     # Per-run snapshots, run-to-run diffs & flapping detection (Changes tab)
│   ├── build_linkedin_carousel.py  # Data-driven 6-slide 4:5 LinkedIn carousel PDF & OG card generator
│   └── common.py                   # SHA-256 sidecars, USPS Pub 28, E.164, Luhn NPI helpers
├── data/
│   ├── raw/plannet/                # Live raw /metadata & smoke responses + .meta.json
│   ├── raw/hubs/                   # Live Availity & OnyxOS/Safhir hub snapshots + .meta.json
│   ├── raw/universe_probes/        # Live SMART, SMA Medicaid & QHP MR probe results
│   ├── registry/                   # 430-org CMS-0057-F payer universe JSON & Parquet
│   └── history/                    # probe_timeseries.jsonl + run_snapshots.jsonl (one full snapshot per run)
├── web/                            # Zero-dependency static explorer (GitHub Pages); data/history.json is collected for a future Changes view (archived on branch archive/changes-tab)
├── tests/
│   ├── test_hub_and_universe.py    # Data contract & 100-pt scorecard rubric tests
│   ├── test_change_history.py      # Snapshot backfill, run-diff & flapping detection tests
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

# 1. Run live 116-payer Plan-Net probe
PYTHONPATH=. python3 -m pipeline.probe_plannet

# 2. Scrape live Availity & OnyxOS/Safhir CMS-0057-F intermediary hub rosters
PYTHONPATH=. python3 -m pipeline.ingest_intermediary_hubs

# 3. Build 430-org CMS-0057-F regulated payer universe & 1,755 plan aliases
PYTHONPATH=. python3 -m pipeline.build_payer_universe

# 4. Run live SMART-on-FHIR, CMS SMA Medicaid & QHP MR endpoint probes
PYTHONPATH=. python3 -m pipeline.probe_universe_endpoints

# 5. Audit all 116 developer portals (SHA-256 diff-cached) & refresh web dataset
PYTHONPATH=. python3 -m pipeline.audit_payer_portals
PYTHONPATH=. python3 -m pipeline.refresh_web_dataset

# 6. Run contract tests & Playwright Desktop/Mobile UI verification
pytest -v tests/test_hub_and_universe.py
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
