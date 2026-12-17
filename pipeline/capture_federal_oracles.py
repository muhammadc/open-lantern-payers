"""Out-of-core DuckDB ingestion of raw federal provider directory truth oracles."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import httpx
import openpyxl

from pipeline.common import (
    RAW_FEDERAL_DIR,
    TMP_DIR,
    USER_AGENT,
    load_counties,
    stream_download_with_meta,
    utc_now_iso,
    write_artifact_with_meta,
)

# Verified Dec 2026 fallback URLs (used if dynamic catalog discovery fails)
FALLBACK_URLS = {
    "nppes_full_zip": "https://download.cms.gov/nppes/NPPES_Data_Dissemination_November_2026_V2.zip",
    "nppes_deactivated_zip": "https://download.cms.gov/nppes/NPPES_Deactivated_NPI_Report_110926_V2.zip",
    "cms_missing_digital_csv": "https://data.cms.gov/sites/default/files/2026-09/490847e8-382d-4a0a-a5d1-bfdf7bc1ed41/Q3_2026_Providers%20without%20Endpoints%20-30Sep2026%2003-01-16.csv",
    "pecos_ppef_csv": "https://data.cms.gov/sites/default/files/2026-09/b840a66b-6781-4630-9238-d056ecd633ce/PPEF_Enrollment_Extract_2026.09.29.csv",
    "pecos_reassignment_csv": "https://data.cms.gov/sites/default/files/2026-11/d28a1c32-6cdf-4f32-bbee-94836e5db5e0/revalidation_group_reassignment_pa_xref.csv",
    "order_referring_csv": "https://data.cms.gov/sites/default/files/2026-12/907baca0-cf6d-4001-851c-36676e1dc4c5/OrderReferring_20261203.csv",
    "oig_leie_csv": "https://oig.hhs.gov/exclusions/downloadables/UPDATED.csv",
    "qhp_mr_puf_xlsx": "https://data.healthcare.gov/datafile/py2027/machine_readable_PUF.xlsx",
    "nucc_taxonomy_csv": "https://www.nucc.org/images/stories/CSV/nucc_taxonomy_261.csv",
    "hrsa_hpsa_pc_csv": "https://data.hrsa.gov/DataDownload/DD_Files/BCD_HPSA_FCT_DET_PC.csv",
    "usda_ruca_2020_xlsx": "https://www.ers.usda.gov/media/5442/2020-rural-urban-commuting-area-codes-zip-codes.xlsx",
}


def discover_latest_federal_urls() -> dict[str, str]:
    """Dynamically resolve latest official CMS NPPES & data.cms.gov download URLs with safe fallbacks."""
    urls = dict(FALLBACK_URLS)
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(follow_redirects=True, timeout=20.0, headers=headers) as client:
        # 1. NPPES V2 index
        try:
            html = client.get("https://download.cms.gov/nppes/NPI_Files.html").text
            zips = re.findall(r'href=["\']([^"\']*\.zip)["\']', html, re.I)
            full_zips = [z for z in zips if "V2.zip" in z and "Weekly" not in z and "Deactivated" not in z]
            deact_zips = [z for z in zips if "Deactivated" in z and "V2.zip" in z]
            if full_zips:
                z = full_zips[0].lstrip("./")
                urls["nppes_full_zip"] = f"https://download.cms.gov/nppes/{z}" if not z.startswith("http") else z
            if deact_zips:
                z = deact_zips[0].lstrip("./")
                urls["nppes_deactivated_zip"] = f"https://download.cms.gov/nppes/{z}" if not z.startswith("http") else z
        except Exception:
            pass

        # 2. CMS data.json catalog
        try:
            cat = client.get("https://data.cms.gov/data.json").json()
            target_map = {
                "cms_missing_digital_csv": "Public Reporting of Missing Digital Contact Information",
                "pecos_ppef_csv": "Medicare Fee-For-Service Public Provider Enrollment",
                "pecos_reassignment_csv": "Revalidation Reassignment List",
                "order_referring_csv": "Order and Referring",
            }
            best: dict[str, tuple[str, str]] = {}
            for ds in cat.get("dataset", []):
                title = ds.get("title", "")
                mod = ds.get("modified", "")
                for key, needle in target_map.items():
                    if needle.lower() in title.lower():
                        csv_urls = [
                            d["downloadURL"]
                            for d in ds.get("distribution", [])
                            if d.get("downloadURL", "").lower().endswith(".csv")
                        ]
                        if csv_urls and (key not in best or mod > best[key][0]):
                            best[key] = (mod, csv_urls[0])
            for key, (_, resolved) in best.items():
                urls[key] = resolved
        except Exception:
            pass

        # 3. Healthcare.gov PY2027 QHP MR-PUF
        try:
            meta = client.get(
                "https://data.healthcare.gov/api/1/metastore/schemas/dataset/items/7db96372-70d8-4d7d-8019-9c50b496ac8c"
            ).json()
            for dist in meta.get("distribution", []):
                u = (dist.get("data") or {}).get("downloadURL") or dist.get("downloadURL")
                if u:
                    urls["qhp_mr_puf_xlsx"] = u
                    break
        except Exception:
            pass

    return urls


def _duckdb_conn() -> duckdb.DuckDBPyConnection:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    con.execute("SET memory_limit='4GB'")
    con.execute("SET threads=2")
    con.execute(f"SET temp_directory='{TMP_DIR.as_posix()}'")
    return con


def _extract_nppes_csvs(zip_path: Path, out_dir: Path) -> dict[str, Path]:
    """Extract core NPPES V2 CSVs (npidata, pl, endpoint) without loading ZIP into memory."""
    out_dir.mkdir(parents=True, exist_ok=True)
    found: dict[str, Path] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for name in zf.namelist():
            low = name.lower()
            if not low.endswith(".csv") or "fileheader" in low:
                continue
            target_key = None
            if "npidata_pfile" in low:
                target_key = "npidata"
            elif "pl_pfile" in low:
                target_key = "pl"
            elif "endpoint_pfile" in low:
                target_key = "endpoint"
            if target_key:
                dest = out_dir / Path(name).name
                if not dest.exists() or dest.stat().st_size != zf.getinfo(name).file_size:
                    with zf.open(name) as src, dest.open("wb") as dst:
                        while True:
                            buf = src.read(4 * 1024 * 1024)
                            if not buf:
                                break
                            dst.write(buf)
                found[target_key] = dest
    return found


def _extract_deactivated_file(zip_path: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for name in zf.namelist():
            if name.lower().endswith((".xlsx", ".csv")):
                dest = out_dir / Path(name).name
                if not dest.exists():
                    with zf.open(name) as src, dest.open("wb") as dst:
                        dst.write(src.read())
                return dest
    raise RuntimeError(f"No CSV/XLSX found inside {zip_path}")


def _xlsx_to_parquet(
    con: duckdb.DuckDBPyConnection,
    xlsx_path: Path,
    parquet_path: Path,
    header_row_hint: str | None = None,
    sheet_name_hint: str | None = None,
) -> int:
    """Convert an Excel workbook's target data sheet to Parquet via openpyxl streaming."""
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    sheet_candidates = list(wb.sheetnames)
    if sheet_name_hint:
        preferred = [s for s in sheet_candidates if sheet_name_hint.lower() in s.lower()]
        sheet_candidates = preferred + [s for s in sheet_candidates if s not in preferred]

    headers: list[str] | None = None
    data_rows: list[list[str]] = []
    for sname in sheet_candidates:
        ws = wb[sname]
        cand_headers: list[str] | None = None
        cand_rows: list[list[str]] = []
        for row in ws.iter_rows(values_only=True):
            vals = [("" if v is None else str(v).strip()) for v in row]
            if not any(vals):
                continue
            non_empty = [v for v in vals if v]
            if cand_headers is None:
                joined = " ".join(vals).lower()
                if header_row_hint and (header_row_hint.lower() not in joined or len(non_empty) < 2):
                    continue
                raw_headers = [re.sub(r"[^a-zA-Z0-9_]+", "_", c).strip("_").lower() or f"col_{i}" for i, c in enumerate(vals)]
                seen: dict[str, int] = {}
                deduped = []
                for h in raw_headers:
                    seen[h] = seen.get(h, 0) + 1
                    deduped.append(h if seen[h] == 1 else f"{h}_{seen[h]}")
                cand_headers = deduped
                continue
            padded = (vals + [""] * len(cand_headers))[: len(cand_headers)]
            cand_rows.append(padded)
        if cand_headers and cand_rows:
            headers = cand_headers
            data_rows = cand_rows
            break
    wb.close()

    if not headers:
        raise RuntimeError(f"Could not find header row in {xlsx_path}")

    import csv
    tmp_csv = TMP_DIR / (parquet_path.stem + ".csv")
    with tmp_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(data_rows)

    con.execute(
        f"""
        COPY (SELECT * FROM read_csv_auto('{tmp_csv.as_posix()}', all_varchar=true, header=true))
        TO '{parquet_path.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    tmp_csv.unlink(missing_ok=True)
    return len(data_rows)


def run_capture(force_download: bool = False) -> dict[str, Any]:
    RAW_FEDERAL_DIR.mkdir(parents=True, exist_ok=True)
    counties_cfg = load_counties()
    state_code = counties_cfg["state_code"]

    urls = discover_latest_federal_urls()
    print(f"[federal] Discovered {len(urls)} official federal source URLs (testbed state={state_code})")

    # 1. Download all raw files with SHA-256 provenance sidecars
    downloads: dict[str, tuple[Path, str]] = {
        "oig_leie_csv": (RAW_FEDERAL_DIR / "oig_leie_updated.csv", "HHS-OIG LEIE monthly exclusions"),
        "cms_missing_digital_csv": (RAW_FEDERAL_DIR / "cms_missing_digital_contact.csv", "CMS Public Reporting of Missing Digital Contact Info"),
        "pecos_ppef_csv": (RAW_FEDERAL_DIR / "pecos_ppef_enrollment.csv", "CMS PECOS PPEF Active Enrollment"),
        "pecos_reassignment_csv": (RAW_FEDERAL_DIR / "pecos_reassignment.csv", "CMS PECOS Revalidation Reassignment List"),
        "order_referring_csv": (RAW_FEDERAL_DIR / "cms_order_referring.csv", "CMS Order and Referring Eligibility"),
        "qhp_mr_puf_xlsx": (RAW_FEDERAL_DIR / "cms_qhp_mr_puf_py2027.xlsx", "CMS Exchange PY2027 Machine-Readable URL PUF"),
        "nucc_taxonomy_csv": (RAW_FEDERAL_DIR / "nucc_taxonomy_261.csv", "NUCC Provider Taxonomy v26.1"),
        "hrsa_hpsa_pc_csv": (RAW_FEDERAL_DIR / "hrsa_hpsa_primary_care.csv", "HRSA HPSA Primary Care Designations"),
        "usda_ruca_2020_xlsx": (RAW_FEDERAL_DIR / "usda_ruca_2020_zips.xlsx", "USDA ERS 2020 RUCA ZIP Codes"),
        "nppes_deactivated_zip": (RAW_FEDERAL_DIR / "nppes_deactivated_v2.zip", "CMS NPPES Deactivated NPI Report V2"),
        "nppes_full_zip": (RAW_FEDERAL_DIR / "nppes_full_v2.zip", "CMS NPPES Full Monthly Dissemination V2"),
    }

    provenance_summary: dict[str, Any] = {}
    for key, (dest, note) in downloads.items():
        url = urls[key]
        print(f"  -> Downloading {key} ({dest.name}) ...")
        meta = stream_download_with_meta(url, dest, force=force_download, timeout=600.0, notes=note)
        provenance_summary[key] = meta.model_dump()
        print(f"     OK {meta.content_length / (1024*1024):.1f} MB | sha256={meta.sha256[:12]}...")

    con = _duckdb_conn()

    # 2. Extract and process NPPES V2 out-of-core via DuckDB
    print("[federal] Extracting NPPES V2 CSVs and running out-of-core DuckDB transforms ...")
    nppes_dir = RAW_FEDERAL_DIR / "nppes_extracted"
    nppes_files = _extract_nppes_csvs(RAW_FEDERAL_DIR / "nppes_full_v2.zip", nppes_dir)
    npidata_csv = nppes_files["npidata"].as_posix()
    pl_csv = nppes_files["pl"].as_posix()
    ep_csv = nppes_files["endpoint"].as_posix()

    # Compute exact national NPPES counts & endpoint presence out-of-core
    nat_row = con.execute(
        f"""
        WITH ep_npis AS (
            SELECT DISTINCT "NPI" AS npi FROM read_csv_auto('{ep_csv}', all_varchar=true, header=true)
            WHERE "NPI" IS NOT NULL AND trim("NPI") <> ''
        ),
        base AS (
            SELECT
                "NPI" AS npi,
                "Entity Type Code" AS entity_type,
                "NPI Deactivation Date" AS deact_dt,
                "NPI Reactivation Date" AS react_dt,
                (
                    "NPI Deactivation Date" IS NULL
                    OR trim("NPI Deactivation Date") = ''
                    OR (
                        "NPI Reactivation Date" IS NOT NULL
                        AND trim("NPI Reactivation Date") <> ''
                        AND try_strptime(trim("NPI Reactivation Date"), '%m/%d/%Y')
                            >= try_strptime(trim("NPI Deactivation Date"), '%m/%d/%Y')
                    )
                ) AS is_active,
                "Provider Business Practice Location Address State Name" AS prac_state
            FROM read_csv_auto('{npidata_csv}', all_varchar=true, header=true)
        )
        SELECT
            COUNT(*) AS total_npis,
            COUNT(*) FILTER (WHERE is_active) AS active_npis,
            COUNT(*) FILTER (WHERE NOT is_active) AS deactivated_npis,
            COUNT(*) FILTER (WHERE entity_type = '1' AND is_active) AS active_type1_individuals,
            COUNT(*) FILTER (WHERE entity_type = '2' AND is_active) AS active_type2_orgs,
            COUNT(*) FILTER (WHERE is_active AND npi IN (SELECT npi FROM ep_npis)) AS active_with_endpoint,
            COUNT(*) FILTER (WHERE is_active AND npi NOT IN (SELECT npi FROM ep_npis)) AS active_without_endpoint,
            COUNT(*) FILTER (WHERE prac_state = '{state_code}') AS state_total_npis,
            COUNT(*) FILTER (WHERE prac_state = '{state_code}' AND is_active) AS state_active_npis
        FROM base
        """
    ).fetchone()

    # Extract state-bounded NPPES Parquet (both primary-state and secondary-location-state NPIs)
    fl_nppes_pq = RAW_FEDERAL_DIR / f"nppes_{state_code.lower()}.parquet"
    con.execute(
        f"""
        COPY (
            WITH pl_state_npis AS (
                SELECT DISTINCT "NPI" AS npi
                FROM read_csv_auto('{pl_csv}', all_varchar=true, header=true)
                WHERE upper(trim("Provider Secondary Practice Location Address - State Name")) = '{state_code}'
            ),
            ep_counts AS (
                SELECT "NPI" AS npi, COUNT(*) AS endpoint_count
                FROM read_csv_auto('{ep_csv}', all_varchar=true, header=true)
                GROUP BY "NPI"
            )
            SELECT
                n."NPI" AS npi,
                n."Entity Type Code" AS entity_type,
                n."Provider Organization Name (Legal Business Name)" AS org_name,
                n."Provider Last Name (Legal Name)" AS last_name,
                n."Provider First Name" AS first_name,
                n."Provider Credential Text" AS credential,
                n."Provider First Line Business Practice Location Address" AS prac_line1,
                n."Provider Second Line Business Practice Location Address" AS prac_line2,
                n."Provider Business Practice Location Address City Name" AS prac_city,
                upper(trim(n."Provider Business Practice Location Address State Name")) AS prac_state,
                left(regexp_replace(coalesce(n."Provider Business Practice Location Address Postal Code", ''), '[^0-9]', '', 'g'), 5) AS prac_zip5,
                n."Provider Business Practice Location Address Telephone Number" AS prac_phone,
                n."Provider Enumeration Date" AS enumeration_date,
                n."Last Update Date" AS last_update_date,
                n."NPI Deactivation Date" AS deactivation_date,
                n."NPI Reactivation Date" AS reactivation_date,
                n."Healthcare Provider Taxonomy Code_1" AS primary_taxonomy,
                coalesce(e.endpoint_count, 0) AS endpoint_count
            FROM read_csv_auto('{npidata_csv}', all_varchar=true, header=true) n
            LEFT JOIN ep_counts e ON n."NPI" = e.npi
            WHERE upper(trim(n."Provider Business Practice Location Address State Name")) = '{state_code}'
               OR n."NPI" IN (SELECT npi FROM pl_state_npis)
        ) TO '{fl_nppes_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    fl_pl_pq = RAW_FEDERAL_DIR / f"nppes_pl_{state_code.lower()}.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                "NPI" AS npi,
                "Provider Secondary Practice Location Address- Address Line 1" AS line1,
                "Provider Secondary Practice Location Address-  Address Line 2" AS line2,
                "Provider Secondary Practice Location Address - City Name" AS city,
                upper(trim("Provider Secondary Practice Location Address - State Name")) AS state,
                left(regexp_replace(coalesce("Provider Secondary Practice Location Address - Postal Code", ''), '[^0-9]', '', 'g'), 5) AS zip5,
                "Provider Secondary Practice Location Address - Telephone Number" AS phone
            FROM read_csv_auto('{pl_csv}', all_varchar=true, header=true)
            WHERE upper(trim("Provider Secondary Practice Location Address - State Name")) = '{state_code}'
        ) TO '{fl_pl_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    # 3. Deactivated NPI Report V2
    deact_file = _extract_deactivated_file(RAW_FEDERAL_DIR / "nppes_deactivated_v2.zip", nppes_dir / "deactivated")
    deact_pq = RAW_FEDERAL_DIR / "nppes_deactivated_report.parquet"
    if deact_file.suffix.lower() == ".xlsx":
        deact_count = _xlsx_to_parquet(con, deact_file, deact_pq, header_row_hint="npi")
    else:
        con.execute(
            f"""
            COPY (SELECT * FROM read_csv_auto('{deact_file.as_posix()}', all_varchar=true, header=true))
            TO '{deact_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        deact_count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{deact_pq.as_posix()}')").fetchone()[0]

    # 4. CMS Missing Digital Contact Info CSV (Q3 2026 reconciliation)
    mdc_csv = (RAW_FEDERAL_DIR / "cms_missing_digital_contact.csv").as_posix()
    mdc_opts = "delim=',', header=true, all_varchar=true, strict_mode=false, ignore_errors=true"
    mdc_stats = con.execute(
        f"""
        SELECT COUNT(*) AS total_rows, COUNT(DISTINCT "NPI") AS unique_npis
        FROM read_csv('{mdc_csv}', {mdc_opts})
        """
    ).fetchone()
    mdc_fl_pq = RAW_FEDERAL_DIR / f"cms_missing_digital_{state_code.lower()}.parquet"
    con.execute(
        f"""
        COPY (
            SELECT DISTINCT m."NPI" AS npi
            FROM read_csv('{mdc_csv}', {mdc_opts}) m
            INNER JOIN read_parquet('{fl_nppes_pq.as_posix()}') f ON m."NPI" = f.npi
        ) TO '{mdc_fl_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    # 5. PECOS PPEF Enrollment, Revalidation Reassignment, Order & Referring, OIG LEIE
    ppef_csv = (RAW_FEDERAL_DIR / "pecos_ppef_enrollment.csv").as_posix()
    ppef_pq = RAW_FEDERAL_DIR / "pecos_ppef_npis.parquet"
    con.execute(
        f"""
        COPY (
            SELECT DISTINCT trim("NPI") AS npi,
                   any_value("PROVIDER_TYPE_DESC") AS provider_type_desc,
                   any_value("STATE_CD") AS state_cd
            FROM read_csv('{ppef_csv}', {mdc_opts})
            WHERE "NPI" IS NOT NULL AND length(trim("NPI")) = 10
            GROUP BY trim("NPI")
        ) TO '{ppef_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    ppef_total = con.execute(f"SELECT COUNT(*) FROM read_parquet('{ppef_pq.as_posix()}')").fetchone()[0]
    ppef_fl = con.execute(
        f"SELECT COUNT(*) FROM read_parquet('{ppef_pq.as_posix()}') WHERE upper(trim(state_cd)) = '{state_code}'"
    ).fetchone()[0]

    reas_csv = (RAW_FEDERAL_DIR / "pecos_reassignment.csv").as_posix()
    reas_pq = RAW_FEDERAL_DIR / "pecos_reassignment_npis.parquet"
    # Detect NPI column dynamically (usually 'Individual NPI')
    reas_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_csv('{reas_csv}', {mdc_opts}) LIMIT 1").fetchall()]
    ind_npi_col = next((c for c in reas_cols if "individual" in c.lower() and "npi" in c.lower()), reas_cols[0])
    con.execute(
        f"""
        COPY (
            SELECT DISTINCT trim("{ind_npi_col}") AS npi
            FROM read_csv('{reas_csv}', {mdc_opts})
            WHERE "{ind_npi_col}" IS NOT NULL AND length(trim("{ind_npi_col}")) = 10
        ) TO '{reas_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    reas_total = con.execute(f"SELECT COUNT(*) FROM read_parquet('{reas_pq.as_posix()}')").fetchone()[0]

    or_csv = (RAW_FEDERAL_DIR / "cms_order_referring.csv").as_posix()
    or_pq = RAW_FEDERAL_DIR / "cms_order_referring_npis.parquet"
    con.execute(
        f"""
        COPY (
            SELECT DISTINCT trim("NPI") AS npi
            FROM read_csv('{or_csv}', {mdc_opts})
            WHERE "NPI" IS NOT NULL AND length(trim("NPI")) = 10
        ) TO '{or_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    or_total = con.execute(f"SELECT COUNT(*) FROM read_parquet('{or_pq.as_posix()}')").fetchone()[0]

    leie_csv = (RAW_FEDERAL_DIR / "oig_leie_updated.csv").as_posix()
    leie_pq = RAW_FEDERAL_DIR / "oig_leie_exclusions.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                trim("NPI") AS npi,
                "LASTNAME" AS last_name,
                "FIRSTNAME" AS first_name,
                "BUSNAME" AS bus_name,
                "SPECIALTY" AS specialty,
                "STATE" AS state,
                left(regexp_replace(coalesce("ZIP", ''), '[^0-9]', '', 'g'), 5) AS zip5,
                "EXCLTYPE" AS excl_type,
                "EXCLDATE" AS excl_date,
                "REINDATE" AS rein_date
            FROM read_csv('{leie_csv}', {mdc_opts})
        ) TO '{leie_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    leie_stats = con.execute(
        f"""
        SELECT
            COUNT(*) AS total_rows,
            COUNT(DISTINCT npi) FILTER (WHERE npi <> '0000000000' AND length(npi) = 10 AND (rein_date IS NULL OR trim(rein_date) IN ('', '0', '00000000'))) AS active_excluded_unique_npis
        FROM read_parquet('{leie_pq.as_posix()}')
        """
    ).fetchone()

    # 6. NUCC Taxonomy v26.1, HRSA HPSA PC, USDA RUCA 2020, PY2027 QHP MR-PUF
    nucc_csv = (RAW_FEDERAL_DIR / "nucc_taxonomy_261.csv").as_posix()
    nucc_pq = RAW_FEDERAL_DIR / "nucc_taxonomy.parquet"
    con.execute(
        f"""
        COPY (
            SELECT "Code" AS code, "Grouping" AS grouping, "Classification" AS classification,
                   "Specialization" AS specialization, "Display Name" AS display_name
            FROM read_csv('{nucc_csv}', {mdc_opts})
        ) TO '{nucc_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    hpsa_csv = (RAW_FEDERAL_DIR / "hrsa_hpsa_primary_care.csv").as_posix()
    hpsa_fl_pq = RAW_FEDERAL_DIR / f"hrsa_hpsa_{state_code.lower()}.parquet"
    con.execute(
        f"""
        COPY (
            SELECT *
            FROM read_csv('{hpsa_csv}', {mdc_opts})
            WHERE upper(trim("Primary State Abbreviation")) = '{state_code}'
        ) TO '{hpsa_fl_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    ruca_pq = RAW_FEDERAL_DIR / "usda_ruca_2020_zips.parquet"
    ruca_rows = _xlsx_to_parquet(
        con,
        RAW_FEDERAL_DIR / "usda_ruca_2020_zips.xlsx",
        ruca_pq,
        header_row_hint="zipcode",
        sheet_name_hint="RUCA 2020 ZIP Code Data",
    )

    qhp_pq = RAW_FEDERAL_DIR / "cms_qhp_mr_puf_py2027.parquet"
    qhp_rows = _xlsx_to_parquet(con, RAW_FEDERAL_DIR / "cms_qhp_mr_puf_py2027.xlsx", qhp_pq, header_row_hint="state")

    qhp_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{qhp_pq.as_posix()}')").fetchall()]
    st_col = next((c for c in qhp_cols if "state" in c), qhp_cols[0])
    url_col = next((c for c in qhp_cols if "url" in c), qhp_cols[-1])
    issuer_col = next((c for c in qhp_cols if "issuer" in c and "id" in c), qhp_cols[1])
    qhp_by_state = con.execute(
        f"""
        SELECT
            upper(trim("{st_col}")) AS state,
            COUNT(*) AS issuer_records,
            COUNT(DISTINCT "{issuer_col}") AS unique_issuers,
            COUNT(*) FILTER (WHERE "{url_col}" IS NOT NULL AND trim("{url_col}") LIKE 'http%') AS with_mr_url
        FROM read_parquet('{qhp_pq.as_posix()}')
        WHERE "{st_col}" IS NOT NULL AND length(trim("{st_col}")) = 2
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchall()

    summary = {
        "captured_at_utc": utc_now_iso(),
        "testbed_state": state_code,
        "resolved_urls": urls,
        "nppes_national": {
            "total_npis": nat_row[0],
            "active_npis": nat_row[1],
            "deactivated_npis": nat_row[2],
            "active_type1_individuals": nat_row[3],
            "active_type2_orgs": nat_row[4],
            "active_with_endpoint": nat_row[5],
            "active_without_endpoint": nat_row[6],
            "state_total_npis": nat_row[7],
            "state_active_npis": nat_row[8],
            "deactivated_report_rows": deact_count,
        },
        "cms_missing_digital_contact_official": {
            "total_rows": mdc_stats[0],
            "unique_npis": mdc_stats[1],
        },
        "pecos_national": {
            "ppef_unique_npis": ppef_total,
            "ppef_state_unique_npis": ppef_fl,
            "revalidation_reassignment_unique_npis": reas_total,
            "order_referring_unique_npis": or_total,
        },
        "oig_leie": {
            "total_rows": leie_stats[0],
            "active_excluded_unique_npis": leie_stats[1],
        },
        "auxiliary": {
            "usda_ruca_2020_zip_rows": ruca_rows,
            "qhp_mr_puf_py2027_rows": qhp_rows,
            "qhp_mr_puf_states_count": len(qhp_by_state),
            "qhp_mr_puf_by_state": [
                {"state": r[0], "issuer_records": r[1], "unique_issuers": r[2], "with_mr_url": r[3]}
                for r in qhp_by_state
            ],
        },
        "care_compare_note": (
            "CMS Provider Data Catalog (data.cms.gov/provider-data) returned HTTP 403 WAF from cloud VM IPs. "
            "L3 liveness is anchored deterministically on CMS's upstream authoritative PECOS PPEF Active Enrollment "
            "and Revalidation Reassignment files (HTTP 200)."
        ),
        "provenance": provenance_summary,
    }

    write_artifact_with_meta(
        RAW_FEDERAL_DIR / "federal_oracles_summary.json",
        (json.dumps(summary, indent=2) + "\n").encode("utf-8"),
        source_url="https://data.cms.gov/data.json",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes="Out-of-core DuckDB federal oracle summary & national reconciliation totals",
    )
    con.close()
    print("[federal] Done! Summary:")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("provenance", "auxiliary", "resolved_urls")}, indent=2))
    return summary


if __name__ == "__main__":
    run_capture()
