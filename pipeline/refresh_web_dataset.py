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

import csv
import json
import shutil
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
UNIVERSE_PROBES_PATH = DATA_DIR / "raw" / "universe_probes" / "universe_fhir_probes.json"
WEB_EXPORTS_DIR = WEB_DATA_DIR / "exports"
UNIVERSE_PARQUET_WEB_PATH = WEB_EXPORTS_DIR / "cms_0057_payer_universe.parquet"

SCORECARD_RUBRIC = [
    {"id": "epa_portal", "cat": "CMS-0057-F", "label": "Public Portal FHIR ePA Specs (CRD / DTR / PAS)", "max_pts": 35},
    {"id": "epa_external", "cat": "CMS-0057-F", "label": "Live Hub / EHR / Early Adopter Execution", "max_pts": 25},
    {"id": "fhir_live", "cat": "FHIR API", "label": "Live Public FHIR API (/metadata & Open Search)", "max_pts": 30},
    {"id": "dev_smart", "cat": "Dev & Auth", "label": "Developer Portal & Registration Discovery", "max_pts": 10},
]


def _score_org(
    o: dict[str, Any],
    deep: dict[str, Any] | None,
    probe: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compute transparent, deterministic 0-100 Open Lantern Readiness Score & 4-criterion 3-state checklist.

    Note: Plan-Net `/.well-known/smart-configuration` is kept as unscored telemetry only (0 pts),
    because Plan-Net Provider Directory APIs are unauthenticated by CMS rule and do not require OAuth/SMART.
    """
    checks: list[str] = []  # 'P' (pass), 'H' (partial/half), 'U' (undisclosed/fail)
    score = 0

    # Derive live telemetry fields from deep Plan-Net probe or universe SMA/QHP probe
    valid_cap = bool(
        (deep and deep.get("valid_capability_statement"))
        or (probe and probe.get("valid_capability_statement"))
    )
    fhir_ver = (deep.get("fhir_version") if deep else None) or (probe.get("fhir_version") if probe else None)
    plannet_res = int(
        (deep.get("plannet_resources_declared") or 0) if deep else (probe.get("plannet_resources_declared") or 0) if probe else 0
    )
    latency_ms = (
        deep.get("metadata_latency_ms")
        if (deep and deep.get("metadata_latency_ms") is not None)
        else probe.get("metadata_latency_ms")
        if (probe and probe.get("metadata_latency_ms") is not None)
        else probe.get("qhp_latency_ms")
        if (probe and probe.get("qhp_latency_ms") is not None)
        else None
    )
    http_status = (
        deep.get("metadata_http_status")
        if (deep and deep.get("metadata_http_status") is not None)
        else probe.get("metadata_http_status")
        if (probe and probe.get("metadata_http_status") is not None)
        else probe.get("qhp_http_status")
        if (probe and probe.get("qhp_http_status") is not None)
        else None
    )
    sw_name = (deep.get("software_name") if deep else None) or (probe.get("software_name") if probe else None)
    # SMART-on-FHIR discovery is retained as unscored telemetry (0 pts in open_lantern_score)
    smart_valid = bool(probe and probe.get("smart_valid"))
    sma_smart_valid = bool(probe and probe.get("probe_kind") == "cms_sma_medicaid" and probe.get("smart_valid"))
    qhp_valid = bool(probe and probe.get("qhp_valid_json"))
    posture = deep.get("access_posture") if deep else None
    dedicated_portal_url = (
        (deep.get("developer_portal_url") if deep else None)
        or o.get("sma_registration_url")
    )
    fallback_portal_url = (
        o.get("agency_url")
        or ((o.get("qhp_mr_urls") or [None])[0])
    )
    portal_url = dedicated_portal_url or fallback_portal_url

    # 1. epa_portal (35 pts): Public Portal FHIR ePA Specs (CRD / DTR / PAS)
    epa_tier = (deep.get("epa_depth") or {}).get("disclosure_tier") if deep else None
    if epa_tier == "fhir_documented":
        checks.append("P")
        score += 35
    elif epa_tier == "preview_documented":
        checks.append("H")
        score += 18
    else:
        checks.append("U")

    # 2. epa_external (25 pts): Live Hub / EHR / Early Adopter Execution
    if o.get("live_ehr_signal"):
        checks.append("P")
        score += 25
    elif o.get("availity_prior_auth") or o.get("onyx_prior_auth"):
        checks.append("H")
        score += 18
    elif o.get("cms_early_adopter"):
        checks.append("H")
        score += 12
    elif o.get("availity_payer_to_payer") or o.get("onyx_provider_access") or o.get("onyx_payer_to_payer"):
        checks.append("H")
        score += 5
    else:
        checks.append("U")

    # 3. fhir_live (30 pts): Live Public FHIR API (/metadata & Open Search)
    if valid_cap and (posture in ("A3", "A2") or (probe and probe.get("valid_capability_statement"))):
        checks.append("P")
        score += 30
    elif valid_cap or posture == "A2" or qhp_valid or http_status == 200:
        checks.append("H")
        score += 20
    else:
        checks.append("U")

    # 4. dev_smart (10 pts): Developer Portal & Registration Discovery
    # Plan-Net SMART-on-FHIR is intentionally unscored (0 pts) since Plan-Net is unauthenticated by CMS rule.
    if dedicated_portal_url:
        checks.append("P")
        score += 10
    elif fallback_portal_url:
        checks.append("H")
        score += 5
    else:
        checks.append("U")

    # Operational Status
    if posture in ("A3", "A2") or (probe and probe.get("valid_capability_statement")):
        status = "verified_fhir"
    elif o.get("live_ehr_signal") or o.get("availity_prior_auth") or o.get("onyx_prior_auth") or o.get("cms_early_adopter"):
        status = "hub_signal"
    elif posture == "A1" or sma_smart_valid or qhp_valid:
        status = "metadata_qhp"
    elif deep is not None or (probe and probe.get("probe_kind") == "cms_sma_medicaid"):
        status = "portal_gated"
    else:
        status = "registry_only"

    fhir_url = (
        (deep.get("plannet_base_url") if deep else None)
        or (probe.get("endpoint_url") if probe and probe.get("probe_kind") == "cms_sma_medicaid" else None)
        or o.get("sma_provider_dir_url")
        or o.get("sma_capability_url")
        or o.get("sma_patient_access_url")
    )

    return {
        "score": min(100, score),
        "status": status,
        "checks": "".join(checks),
        "fhir_url": fhir_url,
        "portal_url": portal_url,
        "http": http_status,
        "lat": latency_ms,
        "fver": fhir_ver,
        "sw": sw_name,
        "res": plannet_res,
        "smart": smart_valid,
        "qhp_ok": qhp_valid,
    }


def enrich_dataset_with_hubs_and_universe(dataset: dict[str, Any]) -> dict[str, Any]:
    """Attach live intermediary hubs, universe probes, scorecard, and CMS-0057-F payer universe into dataset dict in-place."""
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
        onyx_hub = next((h for h in hubs_snap.get("hubs", []) if h.get("hub_id") == "onyx-safhir"), None)
        if onyx_hub:
            onyx_merged: dict[str, dict[str, Any]] = {}
            for op in onyx_hub.get("payers", []):
                mpid = op.get("matched_payer_id")
                if not mpid:
                    continue
                cur = onyx_merged.get(mpid)
                if cur is None:
                    onyx_merged[mpid] = {
                        "hub_id": "onyx-safhir",
                        "hub_name": onyx_hub.get("hub_name"),
                        "raw_payer_name": op.get("raw_payer_name"),
                        "prior_auth": bool(op.get("prior_auth")),
                        "um_vendor": bool(op.get("um_vendor")),
                        "provider_access": bool(op.get("provider_access")),
                        "payer_to_payer": bool(op.get("payer_to_payer")),
                        "production_gateway_url": onyx_hub.get("production_gateway_url"),
                        "go_live_banner": onyx_hub.get("go_live_banner"),
                        "payer_list_url": onyx_hub.get("payer_list_url"),
                        "portal_url": onyx_hub.get("portal_url"),
                        "scraped_at_utc": onyx_hub.get("scraped_at_utc"),
                        "payer_list_sha256": onyx_hub.get("payer_list_sha256"),
                    }
                else:
                    cur["prior_auth"] = cur["prior_auth"] or bool(op.get("prior_auth"))
                    cur["um_vendor"] = cur["um_vendor"] or bool(op.get("um_vendor"))
                    cur["provider_access"] = cur["provider_access"] or bool(op.get("provider_access"))
                    cur["payer_to_payer"] = cur["payer_to_payer"] or bool(op.get("payer_to_payer"))
            for mpid, rec in onyx_merged.items():
                hubs_by_payer.setdefault(mpid, []).append(rec)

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

    # Load live universe probes (SMART + CMS SMA Medicaid + QHP MR URLs)
    uni_probes_by_org: dict[str, dict[str, Any]] = {}
    uni_probes_by_pid: dict[str, dict[str, Any]] = {}
    uni_probes_summary: dict[str, Any] = {}
    if UNIVERSE_PROBES_PATH.exists():
        up_doc = json.loads(UNIVERSE_PROBES_PATH.read_text(encoding="utf-8"))
        uni_probes_by_org = up_doc.get("probes_by_org") or {}
        uni_probes_by_pid = {
            rec["payer_id"]: rec for rec in uni_probes_by_org.values() if rec.get("payer_id")
        }
        uni_probes_summary = up_doc.get("summary") or {}

    deep_by_pid = {p.get("payer_id"): p for p in dataset.get("payers", [])}

    # 2. Load CMS-0057-F regulated US payer universe & compute 100-pt Scorecard
    universe_by_payer: dict[str, dict[str, Any]] = {}
    score_by_payer: dict[str, dict[str, Any]] = {}
    if UNIVERSE_JSON_PATH.exists():
        uni_doc = json.loads(UNIVERSE_JSON_PATH.read_text(encoding="utf-8"))
        orgs = uni_doc.get("organizations", [])
        compact_orgs = []
        status_counts: dict[str, int] = {}
        for o in orgs:
            mpid = o.get("payer_id") or o.get("matched_payer_id")
            deep = deep_by_pid.get(mpid) if mpid else None
            probe = uni_probes_by_org.get(o["org_id"]) or (uni_probes_by_pid.get(mpid) if mpid else None)
            sc = _score_org(o, deep, probe)
            status_counts[sc["status"]] = status_counts.get(sc["status"], 0) + 1
            if mpid:
                universe_by_payer[mpid] = o
                score_by_payer[mpid] = sc
            compact_orgs.append(
                {
                    "r": o["universe_rank"],
                    "id": o["org_id"],
                    "name": o["parent_org"],
                    "tier": o["audit_tier"],
                    "pid": mpid,
                    "progs": o["programs"],
                    "states": o["states"],
                    "aliases": (o.get("plan_aliases") or [])[:20],
                    "enr": o["regulated_enrollment"],
                    "enr_basis": o.get("enrollment_basis"),
                    "ma": o["ma_enrollment"],
                    "mco": o["medicaid_mco_enrollment"],
                    "ffs": o["medicaid_ffs_agency"],
                    "av_pa": o["availity_prior_auth"],
                    "av_prv": o["availity_provider_access"],
                    "av_p2p": o["availity_payer_to_payer"],
                    "ox_pa": bool(o.get("onyx_prior_auth")),
                    "ox_prv": bool(o.get("onyx_provider_access")),
                    "ox_p2p": bool(o.get("onyx_payer_to_payer")),
                    "ea": o["cms_early_adopter"],
                    "ehr": o["live_ehr_signal"],
                    "sig": o["external_signal_label"],
                    "cal": o["compliance_calendar"],
                    "score": sc["score"],
                    "status": sc["status"],
                    "checks": sc["checks"],
                    "fhir_url": sc["fhir_url"],
                    "portal_url": sc["portal_url"],
                    "http": sc["http"],
                    "lat": sc["lat"],
                    "fver": sc["fver"],
                    "sw": sc["sw"],
                    "res": sc["res"],
                    "smart": sc["smart"],
                    "qhp_ok": sc["qhp_ok"],
                }
            )
        summary_merged = dict(uni_doc.get("summary") or {})
        summary_merged["status_counts"] = status_counts
        summary_merged["live_probes"] = uni_probes_summary
        dataset["scorecard_rubric"] = SCORECARD_RUBRIC
        dataset["universe_summary"] = {
            "generated_at_utc": uni_doc.get("generated_at_utc"),
            "sources": uni_doc.get("sources", {}),
            "summary": summary_merged,
        }
        dataset["payer_universe"] = compact_orgs

    # Build-time join integrity assertions: 116/116 deep-audited payer_id values must join with zero drops
    expected_pids = {p.get("payer_id") for p in dataset.get("payers", []) if p.get("payer_id")}
    if UNIVERSE_JSON_PATH.exists():
        missing_uni = expected_pids - set(universe_by_payer.keys())
        if missing_uni:
            raise RuntimeError(
                f"Join drop between deep-audited payers and cms_0057_payer_universe.json: "
                f"{len(missing_uni)} missing payer_id(s): {sorted(missing_uni)}"
            )
    if UNIVERSE_PROBES_PATH.exists():
        missing_probes = expected_pids - set(uni_probes_by_pid.keys())
        if missing_probes:
            raise RuntimeError(
                f"Join drop between deep-audited payers and universe_fhir_probes.json: "
                f"{len(missing_probes)} missing payer_id(s): {sorted(missing_probes)}"
            )
    if UNIVERSE_PARQUET_WEB_PATH.exists():
        import duckdb

        con = duckdb.connect(":memory:")
        pq_pids = {
            row[0]
            for row in con.execute(
                f"SELECT payer_id FROM read_parquet('{UNIVERSE_PARQUET_WEB_PATH.as_posix()}') WHERE payer_id IS NOT NULL"
            ).fetchall()
        }
        con.close()
        missing_pq = expected_pids - pq_pids
        if missing_pq:
            raise RuntimeError(
                f"Join drop between deep-audited payers and cms_0057_payer_universe.parquet: "
                f"{len(missing_pq)} missing payer_id(s): {sorted(missing_pq)}"
            )

    # 3. Enrich every deep-audited payer entry with hubs + enrollment + scorecard + external signals
    for p in dataset.get("payers", []):
        pid = p.get("payer_id")
        p["intermediary_hubs"] = hubs_by_payer.get(pid, [])
        u = universe_by_payer.get(pid)
        sc = score_by_payer.get(pid)
        if sc:
            p["open_lantern_score"] = sc["score"]
            p["scorecard_checks"] = sc["checks"]
            p["operational_status"] = sc["status"]
            p["smart_config_valid"] = sc["smart"]
        if u:
            p["org_id"] = u.get("org_id")
            p["regulated_enrollment"] = u.get("regulated_enrollment", 0)
            p["enrollment_basis"] = u.get("enrollment_basis", "MA + Medicaid MCO")
            p["ma_enrollment"] = u.get("ma_enrollment", 0)
            p["medicaid_mco_enrollment"] = u.get("medicaid_mco_enrollment", 0)
            p["compliance_calendar"] = u.get("compliance_calendar")
            p["cms_early_adopter"] = bool(u.get("cms_early_adopter"))
            p["live_ehr_signal"] = u.get("live_ehr_signal")
            p["plan_aliases"] = (u.get("plan_aliases") or [])[:25]
        else:
            ea = early_adopter_by_payer.get(pid)
            p.setdefault("regulated_enrollment", 0)
            p.setdefault("enrollment_basis", "Unreported in CMS MA / Medicaid MCO")
            p.setdefault("ma_enrollment", 0)
            p.setdefault("medicaid_mco_enrollment", 0)
            p["cms_early_adopter"] = bool(ea)
            p["live_ehr_signal"] = ea.get("ehr_live") if ea else None

    # 4. Build ePA-focused CC BY 4.0 open_exports (dropping legacy Florida directory exports)
    WEB_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    n_payers = len(dataset.get("payers", []))
    epa_csv_filename = f"epa_readiness_{n_payers}_payers.csv"
    epa_csv_path = WEB_EXPORTS_DIR / epa_csv_filename
    # Clean up stale differently-numbered epa_readiness_*_payers.csv exports
    for old_csv in WEB_EXPORTS_DIR.glob("epa_readiness_*_payers.csv"):
        if old_csv.name != epa_csv_filename:
            old_csv.unlink(missing_ok=True)
    csv_cols = [
        "payer_id",
        "org_id",
        "display_name",
        "parent_org",
        "segment",
        "regulated_enrollment",
        "enrollment_basis",
        "open_lantern_score",
        "operational_status",
        "disclosure_tier",
        "crd",
        "dtr",
        "pas_submit",
        "pas_updates_push",
        "availity_prior_auth",
        "onyx_prior_auth",
        "cms_early_adopter",
        "live_ehr_signal",
        "delegated_um_carveouts",
        "access_posture",
        "metadata_latency_ms",
        "developer_portal_url",
        "plannet_base_url",
    ]
    with epa_csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_cols)
        writer.writeheader()
        for p in dataset.get("payers", []):
            epa = p.get("epa_depth") or {}
            wf = epa.get("workflows") or {}
            hubs = p.get("intermediary_hubs") or []
            av_pa = any(h.get("hub_id") == "availity" and h.get("prior_auth") for h in hubs)
            ox_pa = any(h.get("hub_id") == "onyx-safhir" and h.get("prior_auth") for h in hubs)
            writer.writerow(
                {
                    "payer_id": p.get("payer_id"),
                    "org_id": p.get("org_id") or p.get("payer_id"),
                    "display_name": p.get("display_name"),
                    "parent_org": p.get("parent_org"),
                    "segment": p.get("segment"),
                    "regulated_enrollment": p.get("regulated_enrollment", 0),
                    "enrollment_basis": p.get("enrollment_basis", ""),
                    "open_lantern_score": p.get("open_lantern_score", 0),
                    "operational_status": p.get("operational_status", ""),
                    "disclosure_tier": epa.get("disclosure_tier", ""),
                    "crd": wf.get("crd", ""),
                    "dtr": wf.get("dtr", ""),
                    "pas_submit": wf.get("pas_submit", ""),
                    "pas_updates_push": wf.get("pas_updates_push", ""),
                    "availity_prior_auth": av_pa,
                    "onyx_prior_auth": ox_pa,
                    "cms_early_adopter": bool(p.get("cms_early_adopter")),
                    "live_ehr_signal": p.get("live_ehr_signal") or "",
                    "delegated_um_carveouts": epa.get("delegated_um_carveouts") or "",
                    "access_posture": p.get("access_posture", ""),
                    "metadata_latency_ms": p.get("metadata_latency_ms") if p.get("metadata_latency_ms") is not None else "",
                    "developer_portal_url": p.get("developer_portal_url") or "",
                    "plannet_base_url": p.get("plannet_base_url") or "",
                }
            )

    exports: list[dict[str, Any]] = [
        {
            "filename": epa_csv_filename,
            "path": f"data/exports/{epa_csv_filename}",
            "format": "CSV (UTF-8)",
            "rows": n_payers,
            "size_kb": round(epa_csv_path.stat().st_size / 1024.0, 1),
        }
    ]
    if UNIVERSE_PARQUET_WEB_PATH.exists():
        exports.append(
            {
                "filename": "cms_0057_payer_universe.parquet",
                "path": "data/exports/cms_0057_payer_universe.parquet",
                "format": "Parquet (ZSTD)",
                "rows": len(dataset.get("payer_universe", [])),
                "size_kb": round(UNIVERSE_PARQUET_WEB_PATH.stat().st_size / 1024.0, 1),
            }
        )
    if HUBS_SNAPSHOT_PATH.exists():
        hubs_web_path = WEB_EXPORTS_DIR / "intermediary_hubs_snapshot.json"
        shutil.copy2(HUBS_SNAPSHOT_PATH, hubs_web_path)
        hub_rows = sum(len(h.get("payers") or []) for h in (dataset.get("hubs_summary") or {}).get("hubs", []))
        exports.append(
            {
                "filename": "intermediary_hubs_snapshot.json",
                "path": "data/exports/intermediary_hubs_snapshot.json",
                "format": "JSON",
                "rows": hub_rows,
                "size_kb": round(hubs_web_path.stat().st_size / 1024.0, 1),
            }
        )
    if UNIVERSE_PROBES_PATH.exists():
        probes_web_path = WEB_EXPORTS_DIR / "universe_fhir_probes.json"
        shutil.copy2(UNIVERSE_PROBES_PATH, probes_web_path)
        exports.append(
            {
                "filename": "universe_fhir_probes.json",
                "path": "data/exports/universe_fhir_probes.json",
                "format": "JSON",
                "rows": int(
                    uni_probes_summary.get("total_orgs_evaluated")
                    or uni_probes_summary.get("total_orgs_probed")
                    or 0
                ),
                "size_kb": round(probes_web_path.stat().st_size / 1024.0, 1),
            }
        )
    dataset["open_exports"] = exports

    # Drop legacy Florida 2-county / NPI discordance / standalone QHP payloads from web dataset
    for legacy_key in ("county_audit", "counties_config", "explorer_records", "federal_context", "qhp_state_coverage"):
        dataset.pop(legacy_key, None)
    if "headline" in dataset:
        dataset["headline"].pop("total_county_listings", None)
        dataset["headline"].pop("total_county_unique_npis", None)

    # 5. Rebuild provenance manifest directly from live ePA / Plan-Net / Hub / Registry .meta.json sidecars
    friendly_notes = {
        "CMS MA": "CMS Medicare Advantage Monthly Enrollment by Contract (Nov 2026)",
        "Medicaid MCO": "Medicaid.gov Managed Care Enrollment by Program and Plan (Table 4)",
        "QHP MR PUF": "CMS Exchange PY2027 Machine-Readable URL PUF",
        "CMS SMA": "CMS State Medicaid Agency (SMA) FHIR Endpoint Directory",
    }
    meta_candidates = [
        RAW_PLANNET_DIR / "all_payer_probes.json.meta.json",
        DATA_DIR / "audits" / "portal_audit_report.json.meta.json",
        Path(f"{UNIVERSE_JSON_PATH}.meta.json"),
        Path(f"{UNIVERSE_PROBES_PATH}.meta.json"),
        Path(f"{HUBS_SNAPSHOT_PATH}.meta.json"),
        DATA_DIR / "raw" / "hubs" / "availity_cms_0057_payer_list.html.meta.json",
        DATA_DIR / "raw" / "hubs" / "availity_companion_guide_env_urls.html.meta.json",
        DATA_DIR / "raw" / "hubs" / "onyx_safhir_data_providers.html.meta.json",
        DATA_DIR / "raw" / "registry" / "cms_ma_enrollment_by_contract.zip.meta.json",
        DATA_DIR / "raw" / "registry" / "medicaid_mco_enrollment_table4.csv.meta.json",
        DATA_DIR / "raw" / "registry" / "cms_py2027_qhp_mr_puf.xlsx.meta.json",
        DATA_DIR / "raw" / "registry" / "cms_py2027_plan_attributes_puf.zip.meta.json",
        DATA_DIR / "raw" / "registry" / "cms_sma_endpoint_directory.csv.meta.json",
    ]
    prov: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for meta_candidate in meta_candidates:
        if not meta_candidate.exists():
            continue
        m = json.loads(meta_candidate.read_text(encoding="utf-8"))
        apath = m.get("artifact_path")
        if not apath or apath in seen_paths:
            continue
        raw_notes = m.get("notes") or ""
        prov.append(
            {
                "artifact_path": apath,
                "source_url": m.get("source_url"),
                "fetched_at_utc": m.get("fetched_at_utc"),
                "http_status": m.get("http_status"),
                "content_length": m.get("content_length"),
                "sha256": m.get("sha256"),
                "notes": friendly_notes.get(raw_notes, raw_notes),
            }
        )
        seen_paths.add(apath)
    dataset["provenance_manifest"] = prov
    if "headline" in dataset:
        dataset["headline"]["total_provenance_artifacts"] = len(prov)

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
    # Snapshot timestamp reflects the last FULL live probe / hub extract, not a one-off config rebuild
    full_extract_timestamps = [
        p["probed_at_utc"] for p in ds.get("payers", []) if p.get("probed_at_utc")
    ]
    hubs_ts = (ds.get("hubs_summary") or {}).get("generated_at_utc")
    if hubs_ts:
        full_extract_timestamps.append(hubs_ts)
    ds["generated_at_utc"] = max(full_extract_timestamps) if full_extract_timestamps else utc_now_iso()
    ds["dataset_rebuilt_at_utc"] = utc_now_iso()

    # Build/upsert longitudinal run snapshots & web/data/history.json
    from pipeline.build_change_history import build_change_history

    ds["latest_changes"] = build_change_history(ds)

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
