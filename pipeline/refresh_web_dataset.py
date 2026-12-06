"""Safely refresh web/data/dataset.json with latest Plan-Net probes, ePA disclosures,
live-scraped intermediary hubs (Availity), and the full CMS-0057-F US payer universe.

Unlike the legacy inline script in weekly_probe.yml, this module:
  - Preserves epa_depth from config/epa_disclosures.json on every deep-audited payer
  - Preserves county_audit, explorer_records, federal_context, and existing open_exports
  - Enriches deep-audited payers with live Availity hub status, regulated enrollment,
    CMS Early Adopter flags, and verified live EHR signals
  - Attaches top-level hubs_summary, universe_summary, and compact payer_universe
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pipeline.common import (
    CONFIG_DIR,
    DATA_DIR,
    HISTORY_DIR,
    RAW_PLANNET_DIR,
    WEB_DATA_DIR,
    utc_now_iso,
    write_artifact_with_meta,
)

HUBS_SNAPSHOT_PATH = DATA_DIR / "raw" / "hubs" / "intermediary_hubs_snapshot.json"
UNIVERSE_JSON_PATH = DATA_DIR / "registry" / "cms_0057_payer_universe.json"
UNIVERSE_PARQUET_WEB_PATH = WEB_DATA_DIR / "exports" / "cms_0057_payer_universe.parquet"


def enrich_dataset_with_hubs_and_universe(dataset: dict[str, Any]) -> dict[str, Any]:
    """Attach live intermediary hubs and CMS-0057-F payer universe into dataset dict in-place."""
    # 1. Load live intermediary hubs snapshot
    hubs_by_payer: dict[str, list[dict[str, Any]]] = {}
    early_adopter_by_payer: dict[str, dict[str, Any]] = {}
    if HUBS_SNAPSHOT_PATH.exists():
        hubs_snap = json.loads(HUBS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        availity_hub = next((h for h in hubs_snap.get("hubs", []) if h.get("hub_id") == "availity"), None)
        if availity_hub:
            for ap in availity_hub.get("payers", []):
                mpid = ap.get("matched_payer_id")
                if mpid:
                    hubs_by_payer.setdefault(mpid, []).append(
                        {
                            "hub_id": "availity",
                            "hub_name": availity_hub.get("hub_name"),
                            "raw_payer_name": ap.get("raw_payer_name"),
                            "prior_auth": bool(ap.get("prior_auth")),
                            "provider_access": bool(ap.get("provider_access")),
                            "payer_to_payer": bool(ap.get("payer_to_payer")),
                            "production_gateway_url": availity_hub.get("production_gateway_url"),
                            "qa_gateway_url": availity_hub.get("qa_gateway_url"),
                            "production_ip_status": availity_hub.get("production_ip_status"),
                            "companion_guide_version": availity_hub.get("companion_guide_version"),
                            "as_of_label": availity_hub.get("as_of_label"),
                            "go_live_banner": availity_hub.get("go_live_banner"),
                            "payer_list_url": availity_hub.get("payer_list_url"),
                            "env_urls_page": availity_hub.get("env_urls_page"),
                            "scraped_at_utc": availity_hub.get("scraped_at_utc"),
                            "payer_list_sha256": availity_hub.get("payer_list_sha256"),
                        }
                    )
        ea_cohort = hubs_snap.get("cms_early_adopter_cohort") or {}
        for ea in ea_cohort.get("payers") or []:
            if ea.get("payer_id"):
                early_adopter_by_payer[ea["payer_id"]] = ea

        dataset["hubs_summary"] = {
            "generated_at_utc": hubs_snap.get("generated_at_utc"),
            "hubs": hubs_snap.get("hubs", []),
            "partner_gated_intermediaries": hubs_snap.get("partner_gated_intermediaries", []),
            "cms_early_adopter_cohort": ea_cohort,
        }

    # 2. Load CMS-0057-F regulated US payer universe
    universe_by_payer: dict[str, dict[str, Any]] = {}
    if UNIVERSE_JSON_PATH.exists():
        uni_doc = json.loads(UNIVERSE_JSON_PATH.read_text(encoding="utf-8"))
        orgs = uni_doc.get("organizations", [])
        compact_orgs = []
        for o in orgs:
            if o.get("matched_payer_id"):
                universe_by_payer[o["matched_payer_id"]] = o
            compact_orgs.append(
                {
                    "r": o["universe_rank"],
                    "id": o["org_id"],
                    "name": o["parent_org"],
                    "tier": o["audit_tier"],
                    "pid": o["matched_payer_id"],
                    "progs": o["programs"],
                    "states": o["states"],
                    "enr": o["regulated_enrollment"],
                    "ma": o["ma_enrollment"],
                    "mco": o["medicaid_mco_enrollment"],
                    "ffs": o["medicaid_ffs_agency"],
                    "av_pa": o["availity_prior_auth"],
                    "av_prv": o["availity_provider_access"],
                    "av_p2p": o["availity_payer_to_payer"],
                    "ea": o["cms_early_adopter"],
                    "ehr": o["live_ehr_signal"],
                    "sig": o["external_signal_label"],
                    "cal": o["compliance_calendar"],
                }
            )
        dataset["universe_summary"] = {
            "generated_at_utc": uni_doc.get("generated_at_utc"),
            "sources": uni_doc.get("sources", {}),
            "summary": uni_doc.get("summary", {}),
        }
        dataset["payer_universe"] = compact_orgs

    # 3. Enrich every deep-audited payer entry with hubs + enrollment + external signals
    for p in dataset.get("payers", []):
        pid = p.get("payer_id")
        p["intermediary_hubs"] = hubs_by_payer.get(pid, [])
        u = universe_by_payer.get(pid)
        if u:
            p["regulated_enrollment"] = u.get("regulated_enrollment", 0)
            p["ma_enrollment"] = u.get("ma_enrollment", 0)
            p["medicaid_mco_enrollment"] = u.get("medicaid_mco_enrollment", 0)
            p["compliance_calendar"] = u.get("compliance_calendar")
            p["cms_early_adopter"] = bool(u.get("cms_early_adopter"))
            p["live_ehr_signal"] = u.get("live_ehr_signal")
        else:
            ea = early_adopter_by_payer.get(pid)
            p.setdefault("regulated_enrollment", 0)
            p.setdefault("ma_enrollment", 0)
            p.setdefault("medicaid_mco_enrollment", 0)
            p["cms_early_adopter"] = bool(ea)
            p["live_ehr_signal"] = ea.get("ehr_live") if ea else None

    # 4. Ensure cms_0057_payer_universe.parquet is listed in open_exports
    if UNIVERSE_PARQUET_WEB_PATH.exists():
        exports = dataset.setdefault("open_exports", [])
        exports = [e for e in exports if e.get("filename") != "cms_0057_payer_universe.parquet"]
        row_count = len(dataset.get("payer_universe", []))
        exports.append(
            {
                "filename": "cms_0057_payer_universe.parquet",
                "path": "data/exports/cms_0057_payer_universe.parquet",
                "format": "Parquet (ZSTD)",
                "rows": row_count,
                "size_kb": round(UNIVERSE_PARQUET_WEB_PATH.stat().st_size / 1024.0, 1),
            }
        )
        dataset["open_exports"] = exports

    # 5. Append hub & universe provenance entries if their .meta.json sidecars exist
    prov = dataset.setdefault("provenance_manifest", [])
    existing_paths = {item.get("artifact_path") for item in prov}
    for meta_candidate in [
        Path(f"{HUBS_SNAPSHOT_PATH}.meta.json"),
        Path(f"{UNIVERSE_JSON_PATH}.meta.json"),
    ]:
        if meta_candidate.exists():
            m = json.loads(meta_candidate.read_text(encoding="utf-8"))
            if m.get("artifact_path") not in existing_paths:
                prov.append(
                    {
                        "artifact_path": m.get("artifact_path"),
                        "source_url": m.get("source_url"),
                        "fetched_at_utc": m.get("fetched_at_utc"),
                        "http_status": m.get("http_status"),
                        "content_length": m.get("content_length"),
                        "sha256": m.get("sha256"),
                        "notes": m.get("notes"),
                    }
                )
                existing_paths.add(m.get("artifact_path"))

    return dataset


def refresh_web_dataset() -> dict[str, Any]:
    ds_path = WEB_DATA_DIR / "dataset.json"
    if not ds_path.exists():
        raise FileNotFoundError(f"Expected existing {ds_path} to refresh")

    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    epa_cfg = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8"))
    epa_by_payer = epa_cfg.get("payers", {})

    # Refresh payers from latest Plan-Net probes if available, always preserving epa_depth
    probes_path = RAW_PLANNET_DIR / "all_payer_probes.json"
    if probes_path.exists():
        probes = json.loads(probes_path.read_text(encoding="utf-8"))
        posture_counts = {"A3": 0, "A2": 0, "A1": 0, "A0": 0}
        lats: list[int] = []
        merged_payers: list[dict[str, Any]] = []
        for p in probes:
            posture_counts[p["access_posture"]] = posture_counts.get(p["access_posture"], 0) + 1
            if p.get("metadata_latency_ms") is not None:
                lats.append(p["metadata_latency_ms"])
            rec = dict(p)
            rec["epa_depth"] = epa_by_payer.get(
                p["payer_id"],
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
                    "evidence_url": p.get("developer_portal_url"),
                    "evidence_notes": "No public CMS-0057-F CRD/DTR/PAS endpoint specification or machine-readable procedure list disclosed publicly.",
                },
            )
            merged_payers.append(rec)

        lats.sort()
        posture_rank = {"A3": 3, "A2": 2, "A1": 1, "A0": 0}
        merged_payers.sort(
            key=lambda x: (
                -posture_rank.get(x["access_posture"], 0),
                -int(x.get("plannet_resources_declared") or 0),
                x.get("metadata_latency_ms") if x.get("metadata_latency_ms") is not None else 999999,
                x["display_name"],
            )
        )
        ds["payers"] = merged_payers
        ds["headline"]["total_payers_audited"] = len(merged_payers)
        ds["headline"]["posture_counts"] = posture_counts
        ds["headline"]["open_data_payers"] = posture_counts["A3"] + posture_counts["A2"]
        ds["headline"]["median_metadata_latency_ms"] = lats[len(lats) // 2] if lats else None
        ds["headline"]["bulk_publish_ready_payers"] = sum(
            1 for p in merged_payers if p.get("bulk_publish_supported")
        )
        ds["epa_audit"] = {
            "audit_date_utc": epa_cfg["audit_date_utc"],
            "methodology_statement": epa_cfg["methodology_statement"],
            "workflows_catalog": epa_cfg["workflows_catalog"],
            "summary": {
                "total_payers": len(merged_payers),
                "fhir_docs_published": sum(
                    1 for p in merged_payers if p["epa_depth"]["disclosure_tier"] == "fhir_documented"
                ),
                "preview_coming_soon": sum(
                    1 for p in merged_payers if p["epa_depth"]["disclosure_tier"] == "preview_documented"
                ),
                "delegated_um_documented": sum(
                    1
                    for p in merged_payers
                    if any(
                        k in p["epa_depth"].get("delegated_um_carveouts", "").lower()
                        for k in ("evicore", "carelon", "evolent", "liberty dental", "ipa")
                    )
                ),
                "machine_readable_cpt_disclosed": 0,
                "lob_scope_disclosed_on_fhir": 0,
                "undisclosed_publicly": sum(
                    1
                    for p in merged_payers
                    if p["epa_depth"]["disclosure_tier"] in ("undisclosed", "delegated_only")
                ),
            },
        }

    # Refresh longitudinal timeseries if present
    ts_path = HISTORY_DIR / "probe_timeseries.jsonl"
    if ts_path.exists():
        ts_lines = [
            json.loads(line)
            for line in ts_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        by_dp: dict[tuple[str, str], list[int | None]] = {}
        for r in ts_lines:
            k = (str(r["probe_date"]), str(r["access_posture"]))
            by_dp.setdefault(k, []).append(r.get("metadata_latency_ms"))
        ds["timeseries"] = [
            {
                "probe_date": d,
                "access_posture": ap,
                "count": len(vals),
                "median_latency_ms": (
                    sorted([v for v in vals if v is not None])[
                        len([v for v in vals if v is not None]) // 2
                    ]
                    if any(v is not None for v in vals)
                    else None
                ),
            }
            for (d, ap), vals in sorted(by_dp.items())
        ]

    # Attach intermediary hubs & full CMS-0057-F payer universe
    enrich_dataset_with_hubs_and_universe(ds)
    ds["generated_at_utc"] = utc_now_iso()

    write_artifact_with_meta(
        ds_path,
        (json.dumps(ds, separators=(",", ":")) + "\n").encode("utf-8"),
        source_url="pipeline/refresh_web_dataset.py",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes="Compact static web explorer dataset (with live hubs & CMS-0057-F payer universe)",
    )
    print(
        f"[refresh] Updated {ds_path} ({ds_path.stat().st_size / 1024:.1f} KB) · "
        f"{len(ds['payers'])} deep audited · {len(ds.get('payer_universe', []))} universe orgs · "
        f"{len((ds.get('hubs_summary') or {}).get('hubs', []))} live hubs"
    )
    return ds


if __name__ == "__main__":
    refresh_web_dataset()
