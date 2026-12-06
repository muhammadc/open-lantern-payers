"""Export compact web/data/dataset.json and open-source CC BY 4.0 Parquet/CSV slices."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from pipeline.common import (
    AUDITS_DIR,
    CONFIG_DIR,
    DB_PATH,
    EXPORTS_DIR,
    KEY_SEARCH_PARAMS,
    PLANNET_RESOURCES,
    RAW_COUNTIES_DIR,
    RAW_FEDERAL_DIR,
    WEB_DATA_DIR,
    load_counties,
    utc_now_iso,
    write_artifact_with_meta,
)


def export_all() -> dict[str, Any]:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH), read_only=True)

    # 1. Export clean open-source Parquet slices (CC BY 4.0)
    exports_sql = {
        "payer_plannet_scorecard.parquet": """
            SELECT
                p.payer_id, p.display_name, p.parent_org, p.segment,
                p.lines_of_business_json, p.developer_portal_url, p.plannet_base_url,
                p.access_posture, p.access_posture_label, p.posture_reason,
                pr.probed_at_utc, pr.metadata_http_status, pr.metadata_latency_ms,
                pr.valid_capability_statement, pr.fhir_version, pr.software_name,
                pr.plannet_resources_declared, pr.resource_matrix_json, pr.search_param_matrix_json,
                pr.ig_versions_json, pr.bulk_publish_supported, pr.bulk_publish_evidence,
                pr.smoke_http_status, pr.smoke_latency_ms, pr.pagination_status
            FROM payers p JOIN plannet_probes pr ON p.payer_id = pr.payer_id
            ORDER BY p.access_posture DESC, pr.plannet_resources_declared DESC, p.display_name
        """,
        "county_cross_payer_discordance.parquet": """
            SELECT
                record_key, county_id, county_name, fips, npi, provider_name,
                nppes_taxonomy, nppes_state, nppes_zip5, nppes_last_update,
                liveness_tier, is_deactivated_in_network, is_oig_excluded_in_network,
                oig_excl_type, payer_count, payers_listing_json,
                distinct_streets_across_payers, distinct_phones_across_payers,
                distinct_primary_specialties, has_address_discordance,
                has_phone_discordance, has_specialty_discordance,
                matches_nppes_location, has_any_directory_discrepancy
            FROM cross_payer_discordance
            ORDER BY county_id, payer_count DESC, npi
        """,
        "probe_timeseries.parquet": "SELECT * FROM probe_timeseries ORDER BY probe_date, payer_id",
        "audit_provenance.parquet": "SELECT * FROM audit_provenance ORDER BY artifact_path",
    }

    web_exports_dir = WEB_DATA_DIR / "exports"
    web_exports_dir.mkdir(parents=True, exist_ok=True)
    export_files_meta = []
    for fname, sql in exports_sql.items():
        out_pq = EXPORTS_DIR / fname
        con.execute(f"COPY ({sql}) TO '{out_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        web_pq = web_exports_dir / fname
        web_pq.write_bytes(out_pq.read_bytes())
        row_count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{out_pq.as_posix()}')").fetchone()[0]
        export_files_meta.append(
            {
                "filename": fname,
                "path": f"data/exports/{fname}",
                "format": "Parquet (ZSTD)",
                "rows": row_count,
                "size_kb": round(out_pq.stat().st_size / 1024.0, 1),
            }
        )

    # Also copy 50-record audit CSV into web/data/ for direct static download on GitHub Pages
    audit_csv_src = AUDITS_DIR / "stratified_audit_sample_50.csv"
    audit_csv_web = WEB_DATA_DIR / "stratified_audit_sample_50.csv"
    audit_csv_web.write_bytes(audit_csv_src.read_bytes())

    # 2. Assemble web/data/dataset.json
    payer_rows = con.execute(
        """
        SELECT
            p.payer_id, p.display_name, p.parent_org, p.segment, p.lines_of_business_json,
            p.developer_portal_url, p.plannet_base_url, p.bulk_publish_url,
            p.access_posture, p.access_posture_label, p.posture_reason, p.access_notes,
            pr.probed_at_utc, pr.metadata_http_status, pr.metadata_latency_ms, pr.metadata_sha256,
            pr.valid_capability_statement, pr.fhir_version, pr.software_name, pr.software_version,
            pr.total_resources_declared, pr.plannet_resources_declared,
            pr.resource_matrix_json, pr.search_param_matrix_json, pr.ig_versions_json,
            pr.bulk_publish_supported, pr.bulk_publish_evidence,
            pr.smoke_http_status, pr.smoke_latency_ms, pr.smoke_bundle_entries, pr.smoke_bundle_total,
            pr.smoke_sha256, pr.pagination_status
        FROM payers p
        JOIN plannet_probes pr ON p.payer_id = pr.payer_id
        ORDER BY p.access_posture DESC, pr.plannet_resources_declared DESC, pr.metadata_latency_ms ASC NULLS LAST, p.display_name
        """
    ).fetchall()

    reg_deadlines = json.loads((CONFIG_DIR / "regulatory_deadlines.json").read_text(encoding="utf-8"))
    epa_cfg = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8"))
    epa_by_payer = epa_cfg.get("payers", {})

    payers_data = []
    posture_counts = {"A3": 0, "A2": 0, "A1": 0, "A0": 0}
    latencies = []
    for r in payer_rows:
        posture_counts[r[8]] = posture_counts.get(r[8], 0) + 1
        if r[14] is not None:
            latencies.append(r[14])
        epa_rec = epa_by_payer.get(
            r[0],
            {
                "disclosure_tier": "undisclosed",
                "disclosure_tier_label": "Undisclosed Publicly",
                "workflows": {
                    "crd": "undisclosed",
                    "dtr": "undisclosed",
                    "pas_submit": "undisclosed",
                    "pas_updates_push": "undisclosed",
                    "portal_x12_fallback": "active_portal",
                    "pharmacy_rx_epa": "separate_pbm_ncpdp",
                },
                "mandated_lobs": [],
                "exempt_lobs": ["Commercial / ERISA", "Rx Drugs (NCPDP SCRIPT)"],
                "lob_scope_disclosure": "Undisclosed Publicly",
                "specialty_procedure_disclosure": "Undisclosed Publicly",
                "delegated_um_carveouts": "Undisclosed in public FHIR docs",
                "evidence_url": r[5],
                "evidence_notes": "No public CMS-0057-F CRD/DTR/PAS endpoint specification or machine-readable procedure list disclosed publicly.",
            },
        )
        payers_data.append(
            {
                "payer_id": r[0],
                "display_name": r[1],
                "parent_org": r[2],
                "segment": r[3],
                "lines_of_business": json.loads(r[4]),
                "developer_portal_url": r[5],
                "plannet_base_url": r[6],
                "bulk_publish_url": r[7],
                "access_posture": r[8],
                "access_posture_label": r[9],
                "posture_reason": r[10],
                "access_notes": r[11],
                "probed_at_utc": r[12],
                "metadata_http_status": r[13],
                "metadata_latency_ms": r[14],
                "metadata_sha256": r[15],
                "valid_capability_statement": r[16],
                "fhir_version": r[17],
                "software_name": r[18],
                "software_version": r[19],
                "total_resources_declared": r[20],
                "plannet_resources_declared": r[21],
                "resource_matrix": json.loads(r[22]),
                "search_param_matrix": json.loads(r[23]),
                "ig_versions": json.loads(r[24]),
                "bulk_publish_supported": r[25],
                "bulk_publish_evidence": r[26],
                "smoke_http_status": r[27],
                "smoke_latency_ms": r[28],
                "smoke_bundle_entries": r[29],
                "smoke_bundle_total": r[30],
                "smoke_sha256": r[31],
                "pagination_status": r[32],
                "epa_depth": epa_rec,
            }
        )

    latencies.sort()
    median_latency_ms = latencies[len(latencies) // 2] if latencies else None

    # Federal summary + FL Liveness distribution
    fed_summary = json.loads((RAW_FEDERAL_DIR / "federal_oracles_summary.json").read_text(encoding="utf-8"))
    fl_liveness = dict(
        con.execute("SELECT liveness_tier, COUNT(*) FROM federal_npi_truth GROUP BY liveness_tier").fetchall()
    )

    # County testbed telemetry & per-payer county breakdown
    triangulation = json.loads((AUDITS_DIR / "triangulation_report.json").read_text(encoding="utf-8"))
    counties_cfg = load_counties()
    capture_tel = json.loads((RAW_COUNTIES_DIR / "county_capture_telemetry.json").read_text(encoding="utf-8"))

    payer_county_rows = con.execute(
        """
        SELECT
            l.county_id,
            l.payer_id,
            any_value(l.payer_name) AS payer_name,
            COUNT(*) AS total_listings,
            COUNT(DISTINCT l.npi) FILTER (WHERE l.npi IS NOT NULL) AS unique_npis,
            COUNT(DISTINCT l.npi) FILTER (WHERE d.is_deactivated_in_network) AS deactivated_npis,
            COUNT(DISTINCT l.npi) FILTER (WHERE d.is_oig_excluded_in_network) AS oig_excluded_npis,
            COUNT(DISTINCT l.npi) FILTER (WHERE d.liveness_tier = 'L1') AS l1_only_npis,
            COUNT(DISTINCT l.npi) FILTER (WHERE d.liveness_tier = 'L3') AS l3_verified_npis,
            COUNT(DISTINCT l.npi) FILTER (WHERE d.found_in_fl_nppes AND NOT d.matches_nppes_location) AS nppes_mismatch_npis
        FROM county_directory_listings l
        LEFT JOIN cross_payer_discordance d ON l.county_id = d.county_id AND l.npi = d.npi
        GROUP BY l.county_id, l.payer_id
        ORDER BY l.county_id, unique_npis DESC
        """
    ).fetchall()

    payer_county_breakdown = [
        {
            "county_id": r[0],
            "payer_id": r[1],
            "payer_name": r[2],
            "total_listings": r[3],
            "unique_npis": r[4],
            "deactivated_npis": r[5],
            "oig_excluded_npis": r[6],
            "l1_only_npis": r[7],
            "l3_verified_npis": r[8],
            "nppes_mismatch_npis": r[9],
        }
        for r in payer_county_rows
    ]

    # Top searchable NPI Discordance Explorer slice (up to 450 high-signal public NPIs spanning both counties & all classes)
    explorer_rows = con.execute(
        """
        SELECT
            record_key, county_id, county_name, npi, provider_name,
            nppes_taxonomy, nppes_street, nppes_city, nppes_state, nppes_zip5, nppes_phone, nppes_last_update,
            liveness_tier, is_deactivated_in_network, is_oig_excluded_in_network, oig_excl_type,
            payer_count, payers_listing_json, distinct_streets_across_payers, distinct_phones_across_payers,
            distinct_primary_specialties, has_address_discordance, has_phone_discordance,
            has_specialty_discordance, matches_nppes_location, has_any_directory_discrepancy,
            payer_details_json
        FROM cross_payer_discordance
        ORDER BY
            is_oig_excluded_in_network DESC,
            is_deactivated_in_network DESC,
            (has_address_discordance AND has_phone_discordance) DESC,
            payer_count DESC,
            county_id DESC,
            npi
        LIMIT 450
        """
    ).fetchall()

    explorer_records = [
        {
            "record_key": r[0],
            "county_id": r[1],
            "county_name": r[2],
            "npi": r[3],
            "provider_name": r[4],
            "nppes_taxonomy": r[5],
            "nppes_street": r[6],
            "nppes_city": r[7],
            "nppes_state": r[8],
            "nppes_zip5": r[9],
            "nppes_phone": r[10],
            "nppes_last_update": r[11],
            "liveness_tier": r[12],
            "is_deactivated_in_network": r[13],
            "is_oig_excluded_in_network": r[14],
            "oig_excl_type": r[15],
            "payer_count": r[16],
            "payers_listing": json.loads(r[17]),
            "distinct_streets": r[18],
            "distinct_phones": r[19],
            "distinct_specialties": r[20],
            "has_address_discordance": r[21],
            "has_phone_discordance": r[22],
            "has_specialty_discordance": r[23],
            "matches_nppes_location": r[24],
            "has_any_discrepancy": r[25],
            "payer_details": json.loads(r[26]),
        }
        for r in explorer_rows
    ]

    timeseries_rows = con.execute(
        """
        SELECT probe_date, access_posture, COUNT(*) AS n, CAST(median(metadata_latency_ms) AS INTEGER) AS med_ms
        FROM probe_timeseries
        GROUP BY probe_date, access_posture
        ORDER BY probe_date, access_posture
        """
    ).fetchall()

    prov_count = con.execute("SELECT COUNT(*) FROM audit_provenance").fetchone()[0]
    prov_sample = [
        {
            "artifact_path": r[0],
            "source_url": r[1],
            "fetched_at_utc": r[2],
            "http_status": r[3],
            "content_length": r[4],
            "sha256": r[5],
            "notes": r[6],
        }
        for r in con.execute(
            """
            SELECT artifact_path, source_url, fetched_at_utc, http_status, content_length, sha256, notes
            FROM audit_provenance
            WHERE artifact_path LIKE 'data/raw/federal/%'
               OR artifact_path LIKE 'data/raw/counties/%'
               OR artifact_path LIKE 'data/audits/%'
               OR artifact_path = 'data/raw/plannet/all_payer_probes.json'
            ORDER BY artifact_path
            """
        ).fetchall()
    ]

    epa_summary = {
        "total_payers": len(payers_data),
        "fhir_docs_published": sum(1 for p in payers_data if p["epa_depth"]["disclosure_tier"] == "fhir_documented"),
        "preview_coming_soon": sum(1 for p in payers_data if p["epa_depth"]["disclosure_tier"] == "preview_documented"),
        "delegated_um_documented": sum(
            1
            for p in payers_data
            if any(
                k in p["epa_depth"].get("delegated_um_carveouts", "").lower()
                for k in ("evicore", "carelon", "evolent", "liberty dental", "ipa")
            )
        ),
        "machine_readable_cpt_disclosed": 0,
        "lob_scope_disclosed_on_fhir": 0,
        "undisclosed_publicly": sum(
            1 for p in payers_data if p["epa_depth"]["disclosure_tier"] in ("undisclosed", "delegated_only")
        ),
    }

    dataset = {
        "generated_at_utc": utc_now_iso(),
        "repo_slug": "muhammadc/open-lantern-payers",
        "regulatory_deadlines": reg_deadlines,
        "epa_audit": {
            "audit_date_utc": epa_cfg["audit_date_utc"],
            "methodology_statement": epa_cfg["methodology_statement"],
            "workflows_catalog": epa_cfg["workflows_catalog"],
            "summary": epa_summary,
        },
        "headline": {
            "total_payers_audited": len(payers_data),
            "posture_counts": posture_counts,
            "open_data_payers": posture_counts["A3"] + posture_counts["A2"],
            "median_metadata_latency_ms": median_latency_ms,
            "bulk_publish_ready_payers": sum(1 for p in payers_data if p["bulk_publish_supported"]),
            "total_provenance_artifacts": prov_count,
            "total_county_listings": sum(c["total_listings"] for c in triangulation["measured_counties"]),
            "total_county_unique_npis": sum(c["unique_npis"] for c in triangulation["measured_counties"]),
        },
        "plannet_resources": PLANNET_RESOURCES,
        "key_search_params": KEY_SEARCH_PARAMS,
        "payers": payers_data,
        "federal_context": {
            "nppes_national": fed_summary["nppes_national"],
            "cms_missing_digital_contact_official": fed_summary["cms_missing_digital_contact_official"],
            "pecos_national": fed_summary["pecos_national"],
            "oig_leie": fed_summary["oig_leie"],
            "fl_liveness_distribution": fl_liveness,
            "qhp_mr_puf_states_count": fed_summary["auxiliary"]["qhp_mr_puf_states_count"],
            "qhp_mr_puf_py2027_rows": fed_summary["auxiliary"]["qhp_mr_puf_py2027_rows"],
            "qhp_mr_puf_by_state": fed_summary["auxiliary"]["qhp_mr_puf_by_state"],
            "care_compare_note": fed_summary["care_compare_note"],
        },
        "counties_config": counties_cfg,
        "county_audit": {
            "triangulation": triangulation,
            "payer_county_breakdown": payer_county_breakdown,
            "capture_telemetry": capture_tel,
        },
        "explorer_records": explorer_records,
        "timeseries": [
            {"probe_date": r[0], "access_posture": r[1], "count": r[2], "median_latency_ms": r[3]}
            for r in timeseries_rows
        ],
        "open_exports": export_files_meta
        + [
            {
                "filename": "stratified_audit_sample_50.csv",
                "path": "data/stratified_audit_sample_50.csv",
                "format": "CSV (50 Stratified Records)",
                "rows": 50,
                "size_kb": round(audit_csv_web.stat().st_size / 1024.0, 1),
            }
        ],
        "provenance_manifest": prov_sample,
    }

    from pipeline.refresh_web_dataset import enrich_dataset_with_hubs_and_universe

    enrich_dataset_with_hubs_and_universe(dataset)

    out_json = WEB_DATA_DIR / "dataset.json"
    write_artifact_with_meta(
        out_json,
        (json.dumps(dataset, separators=(",", ":")) + "\n").encode("utf-8"),
        source_url="data/db/open_lantern_payers.duckdb",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes="Compact static web explorer dataset for Open Lantern for Payers",
    )
    con.close()
    print(f"[export] Wrote {out_json} ({out_json.stat().st_size / 1024:.1f} KB) + {len(export_files_meta)} Parquet exports")
    return dataset


if __name__ == "__main__":
    export_all()
