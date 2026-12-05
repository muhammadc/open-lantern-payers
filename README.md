# Open Lantern for Payers

**An open-source, strictly EHR-vendor-neutral, primary-source telemetry monitor and ground-truth accuracy audit for public US Health Plan FHIR Plan-Net Provider Directory APIs (`CMS-9115-F`, `CMS-4208-F2`, `CMS-0057-F`).**

Live Interactive Explorer (GitHub Pages): **https://muhammadc.github.io/open-lantern-payers/**

---

## Why This Exists

While ASTP/ONC operates [Lantern](https://lantern.healthit.gov) to monitor *EHR* FHIR endpoints, no open-source public equivalent tracks **Health Plan (Payer) FHIR Plan-Net Provider Directory APIs**, even as **CMS-4208-F2** (Medicare Plan Finder Plan-Net / Bulk FHIR Publish) and **CMS-0057-F** interoperability requirements enter enforcement.

Open Lantern for Payers applies an objective, neutral technical telemetry posture modeled after ONC Lantern:

1. **Layer 1 — Live Plan-Net API Telemetry (`24` Major US Health Plans):** Direct unauthenticated probes of `/metadata` (`CapabilityStatement`), all 8 HL7 Da Vinci PDex Plan-Net resources, key search parameters, CMS-4208-F2 Bulk FHIR Publish declarations, HTTP latency, and pagination integrity — archived weekly via GitHub Actions with SHA-256 provenance.
2. **Layer 2 — Deep 2-County Florida Ground-Truth Reconciliation:** Complete overlapping captures across **7 open Florida payers** (`UnitedHealthcare/Optum`, `Humana`, `Cigna`, `Centene`, `Molina`, `Florida Blue`, `Devoted Health`) in **Miami-Dade County** (`FIPS 12086`, Urban Metro) and **Hendry County** (`FIPS 12051`, Rural HRSA Primary Care & Mental Health HPSA), normalized via **USPS Publication 28** street canonicalization and **E.164** phone parsing, and reconciled against authoritative raw federal registries:
   - **CMS NPPES V2 Full Dissemination** (`9,891,116` total NPIs; `9,531,103` active; `660,129` Florida primary NPIs) + Secondary Practice Locations (`pl_pfile`) + Deactivated NPI Report (`360,673` rows)
   - **CMS Public Reporting of Missing Digital Contact Info** (`4,033,711` unique NPIs)
   - **CMS PECOS PPEF Active Enrollment** (`2,576,755` unique NPIs), **Revalidation Reassignment** (`1,955,031` unique NPIs), and **Order & Referring** (`2,078,952` unique NPIs)
   - **HHS-OIG LEIE Exclusions** (`84,224` rows; `8,844` active excluded unique NPIs)
   - **CMS PY2027 QHP Machine-Readable URL PUF**, **NUCC Taxonomy v26.1**, **HRSA HPSA**, and **USDA 2020 RUCA**

> **Neutrality & Scope Guardrail:** Strictly zero EHR vendor comparisons, zero EHR FHIR API probing, and zero PHI. Every health-plan dossier includes a one-click **"Correct the Record"** GitHub Issue triage link so payer engineering teams can submit updated or corrected public Plan-Net URLs directly.

---

## Live Telemetry Snapshot (`2026-12-05 UTC`)

### Layer 1: 24 US Health Plans — Access Posture Breakdown

| Access Posture | Definition | Count |
| --- | --- | ---: |
| **A3 — Open Anonymous** | Live `/metadata` HTTP 200 (valid FHIR R4 `CapabilityStatement`) + unauthenticated HTTP 200/206 FHIR Bundles | **11** |
| **A2 — Open Data w/ Quirk** | Live unauthenticated HTTP 200 FHIR Bundles, but `/metadata` returns HTTP 400/404 | **2** |
| **A1 — Public `/metadata` Only** | Live `/metadata` HTTP 200, while unauthenticated resource search returns 401/404/500/502 or times out | **5** |
| **A0 — Gated / Unavailable** | Requires API key / OAuth2 portal registration or returns HTTP 500/503 on `/metadata` | **6** |

- **Open unauthenticated FHIR data:** `13 / 24` health plans (`11` A3 + `2` A2)
- **Median `/metadata` latency:** `377 ms`
- **Bulk FHIR / `$export` advertised in `/metadata`:** `4 / 24` (`CareSource`, `Aetna`, `St. Luke's Health Plan`, `UPMC Health Plan`)
- **Cryptographic provenance:** `94` SHA-256 verified artifacts tracked in `audit_provenance`

### Layer 2: 2-County Florida Ground-Truth Audit (Urban Metro vs. Rural HPSA)

| Metric | Miami-Dade County (`FIPS 12086`, Urban Metro) | Hendry County (`FIPS 12051`, Rural HRSA HPSA) |
| --- | ---: | ---: |
| Normalized Payer Listings (7 Open FL Payers) | `3,071` | `915` |
| Unique Public NPIs | `2,118` | `543` |
| Multi-Payer Overlapping NPIs (`>=2` payers) | `248` | `134` |
| **Deactivated NPIs Still Listed In-Network (`L0`)** | **2** | **3** |
| **Active HHS-OIG LEIE Excluded NPIs Still Listed (`L0`)** | **1** (`1128a1`) | **1** (`1128a1`) |
| Cross-Payer USPS Address Discordance (`%` of multi-payer) | `39.52%` (`98`) | `36.57%` (`49`) |
| Cross-Payer E.164 Phone Discordance (`%` of multi-payer) | `63.71%` (`158`) | `52.24%` (`70`) |
| Cross-Payer Specialty Group Discordance (`%` of multi-payer) | `6.85%` (`17`) | `11.19%` (`15`) |
| Payer vs. NPPES Primary+Secondary Location Mismatch | `74.27%` (`1,305`) | `86.58%` (`413`) |
| Composite Any-Discrepancy Flag | `65.68%` (`1,391`) | `80.48%` (`437`) |
| Uncorroborated `L1` (NPPES-Only) Share | `21.6%` (`457`) | `28.2%` (`153`) |

> **Transparency Note on CMS Care Compare:** `data.cms.gov/provider-data` returned `HTTP 403` (WAF) from cloud VM IPs. Practice Liveness tier `L3` is therefore anchored deterministically on CMS's upstream authoritative **PECOS PPEF Active Enrollment** and **Revalidation Reassignment** files (both `HTTP 200`).

---

## Repository Layout

```text
open-lantern-payers/
├── config/
│   ├── payers.json                 # 24 US health plans + query adapters
│   ├── testbed_counties.json       # Miami-Dade FL + Hendry FL definitions
│   └── canary_records.json         # 10 canary payers + 25 real FL canary NPIs
├── pipeline/
│   ├── common.py                   # SHA-256 sidecars, USPS Pub 28, E.164, Luhn NPI
│   ├── probe_plannet.py            # Async live /metadata + search + pagination prober
│   ├── capture_federal_oracles.py  # Out-of-core DuckDB federal registry ingestion
│   ├── capture_county_testbed.py   # 7-payer paginated Florida county capture
│   ├── build_warehouse.py          # 7-table DuckDB warehouse + triangulation + 50-row audit CSV
│   ├── export_webapp_data.py       # Compact web/data/dataset.json + Parquet exports
│   └── run_all.py                  # Full end-to-end orchestrator
├── data/
│   ├── raw/plannet/                # Live raw /metadata & smoke responses + .meta.json
│   ├── history/                    # Longitudinal weekly probe_timeseries.jsonl
│   ├── audits/                     # triangulation_report.json & stratified_audit_sample_50.csv
│   └── exports/                    # Open CC BY 4.0 ZSTD Parquet slices
├── web/                            # Zero-dependency static explorer (GitHub Pages)
├── tests/
│   ├── test_verification_suite.py  # 5 mandatory external verification gates (pytest)
│   └── test_webapp_ui.py           # Playwright Desktop (1440x900) & Mobile (390x844) checks
└── .github/
    ├── ISSUE_TEMPLATE/correct-the-record.yml
    └── workflows/
        ├── deploy_pages.yml        # Static GitHub Pages deploy
        └── weekly_probe.yml        # Weekly Monday 06:00 UTC longitudinal probe
```

---

## Reproducing Locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 1. Run live 24-payer Plan-Net probe (~15s)
PYTHONPATH=. python -m pipeline.probe_plannet

# 2. Download & transform authoritative federal registries out-of-core via DuckDB (~3-5 min)
PYTHONPATH=. python -m pipeline.capture_federal_oracles

# 3. Capture 2-county Florida Plan-Net listings across 7 open payers (~6-8 min)
PYTHONPATH=. python -m pipeline.capture_county_testbed

# 4. Build 7-table DuckDB warehouse, triangulation report & 50-record audit CSV
PYTHONPATH=. python -m pipeline.build_warehouse

# 5. Export static web JSON & CC BY 4.0 Parquet slices
PYTHONPATH=. python -m pipeline.export_webapp_data

# 6. Run 5-gate verification suite + Playwright desktop/mobile UI checks
PYTHONPATH=. pytest -v tests/test_verification_suite.py
PYTHONPATH=. python tests/test_webapp_ui.py
```

### Query Open Parquet Exports Directly with DuckDB

```sql
-- Rank payers by Access Posture & Plan-Net resource coverage
SELECT display_name, access_posture, plannet_resources_declared, metadata_latency_ms, pagination_status
FROM read_parquet('data/exports/payer_plannet_scorecard.parquet')
ORDER BY access_posture DESC, plannet_resources_declared DESC;

-- Compare urban Miami-Dade vs. rural Hendry cross-payer conflict rates
SELECT county_name,
       COUNT(*) AS multi_payer_npis,
       ROUND(100.0 * AVG(has_address_discordance::INT), 2) AS addr_conflict_pct,
       ROUND(100.0 * AVG(has_phone_discordance::INT), 2) AS phone_conflict_pct
FROM read_parquet('data/exports/county_cross_payer_discordance.parquet')
WHERE payer_count >= 2
GROUP BY county_name;
```

---

## Correct the Record Policy

Health plan endpoints migrate, change base paths, or open unauthenticated access as CMS deadlines take effect. If your organization operates one of the health plans monitored here and an endpoint URL, Bulk FHIR Publish path, or access posture needs updating, please open a **[Correct the Record](https://github.com/muhammadc/open-lantern-payers/issues/new?template=correct-the-record.yml&labels=correct-the-record,triage)** issue. Verified corrections are incorporated into `config/payers.json` and reflected in the next probe run.

---

## Licensing

- **Source Code (`pipeline/`, `web/`, `tests/`, `.github/`):** [Apache License 2.0](LICENSE-CODE)
- **Aggregated Telemetry Datasets, Parquet Exports & Audit Reports (`data/exports/`, `data/audits/`, `web/data/`):** [Creative Commons Attribution 4.0 International (CC BY 4.0)](LICENSE-DATA)
