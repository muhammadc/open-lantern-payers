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
import re
import shutil
from pathlib import Path
from typing import Any

from pipeline.common import (
    CONFIG_DIR,
    DATA_DIR,
    HISTORY_DIR,
    RAW_PLANNET_DIR,
    WEB_DATA_DIR,
    sanitize_csv_cell,
    utc_now_iso,
    write_artifact_with_meta,
)

from pipeline.domain import (
    POSTURE_RANK,
    SBE_QHP_VOLUNTARY_LABEL,
    SBE_STATES,
    SCORECARD_RUBRIC,
    build_epa_audit_summary,
    default_epa_depth,
    export_client_domain_schema,
    load_external_signals,
    normalize_sbe_qhp_lobs,
    resolve_live_telemetry_snapshot_utc,
    score_org,
)

HUBS_SNAPSHOT_PATH = DATA_DIR / "raw" / "hubs" / "intermediary_hubs_snapshot.json"
UNIVERSE_JSON_PATH = DATA_DIR / "registry" / "cms_0057_payer_universe.json"
UNIVERSE_PROBES_PATH = DATA_DIR / "raw" / "universe_probes" / "universe_fhir_probes.json"
WEB_EXPORTS_DIR = WEB_DATA_DIR / "exports"
UNIVERSE_PARQUET_WEB_PATH = WEB_EXPORTS_DIR / "cms_0057_payer_universe.parquet"

# Backward-compatible aliases for callers/tests importing private helpers
_normalize_sbe_qhp_lobs = normalize_sbe_qhp_lobs
_score_org = score_org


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
                    "s_epa": sc["score_epa_specs"],
                    "s_hub": sc["score_hub_ehr"],
                    "s_fhir": sc["score_fhir_baseline"],
                    "s_dev": sc["score_dev_portal"],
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
        dataset["domain_schema"] = export_client_domain_schema()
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

    live_ehr_by_pid = {
        sig.payer_id: sig.label
        for sig in load_external_signals().live_ehr_signals.values()
        if sig.payer_id
    }

    # 3. Enrich every deep-audited payer entry with hubs + enrollment + scorecard + external signals
    for p in dataset.get("payers", []):
        pid = p.get("payer_id")
        p["intermediary_hubs"] = hubs_by_payer.get(pid, [])
        u = universe_by_payer.get(pid)
        sc = score_by_payer.get(pid)
        if sc:
            p["open_lantern_score"] = sc["score"]
            p["score_epa_specs"] = sc["score_epa_specs"]
            p["score_hub_ehr"] = sc["score_hub_ehr"]
            p["score_fhir_baseline"] = sc["score_fhir_baseline"]
            p["score_dev_portal"] = sc["score_dev_portal"]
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
            if isinstance(p.get("epa_depth"), dict):
                p["epa_depth"] = _normalize_sbe_qhp_lobs(p["epa_depth"], states=u.get("states"))
        else:
            ea = early_adopter_by_payer.get(pid)
            p.setdefault("regulated_enrollment", 0)
            p.setdefault("enrollment_basis", "Unreported in CMS MA / Medicaid MCO")
            p.setdefault("ma_enrollment", 0)
            p.setdefault("medicaid_mco_enrollment", 0)
            p["cms_early_adopter"] = bool(ea)
            p["live_ehr_signal"] = live_ehr_by_pid.get(pid) or (ea.get("ehr_live") if ea else None)
            if isinstance(p.get("epa_depth"), dict):
                p["epa_depth"] = _normalize_sbe_qhp_lobs(p["epa_depth"])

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
        "score_epa_specs",
        "score_hub_ehr",
        "score_fhir_baseline",
        "score_dev_portal",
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
            s_total = int(p.get("open_lantern_score", 0))
            s_epa = int(p.get("score_epa_specs", 0))
            s_hub = int(p.get("score_hub_ehr", 0))
            s_fhir = int(p.get("score_fhir_baseline", 0))
            s_dev = int(p.get("score_dev_portal", 0))
            if s_total != s_epa + s_hub + s_fhir + s_dev or not (0 <= s_total <= 100):
                raise RuntimeError(
                    f"Score decomposition mismatch on {p.get('payer_id')}: "
                    f"open_lantern_score={s_total} != {s_epa}+{s_hub}+{s_fhir}+{s_dev}"
                )
            row_dict = {
                "payer_id": p.get("payer_id"),
                "org_id": p.get("org_id") or p.get("payer_id"),
                "display_name": p.get("display_name"),
                "parent_org": p.get("parent_org"),
                "segment": p.get("segment"),
                "regulated_enrollment": p.get("regulated_enrollment", 0),
                "enrollment_basis": p.get("enrollment_basis", ""),
                "open_lantern_score": s_total,
                "score_epa_specs": s_epa,
                "score_hub_ehr": s_hub,
                "score_fhir_baseline": s_fhir,
                "score_dev_portal": s_dev,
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
            writer.writerow({k: sanitize_csv_cell(v) for k, v in row_dict.items()})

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


def write_ai_discovery_artifacts(ds: dict[str, Any]) -> None:
    """Deterministically generate web/llms.txt, web/llms-full.txt, and web/data/dataset.schema.json."""
    web_root = WEB_DATA_DIR.parent
    base = "https://payerlantern.org"
    snap_utc = str(ds.get("telemetry_snapshot_utc") or ds.get("generated_at_utc") or "")
    snap_date = snap_utc[:10] if len(snap_utc) >= 10 else "unknown"
    payers = list(ds.get("payers") or [])
    universe = list(ds.get("payer_universe") or [])
    epa_sum = (ds.get("epa_audit") or {}).get("summary") or {}
    rubric = list(ds.get("scorecard_rubric") or SCORECARD_RUBRIC)
    hubs = list((ds.get("hubs_summary") or {}).get("hubs") or [])

    n_payers = len(payers)
    n_uni = len(universe)
    n_docs = int(epa_sum.get("fhir_docs_published") or 0)
    n_preview = int(epa_sum.get("preview_coming_soon") or 0)
    n_um = int(epa_sum.get("delegated_um_documented") or 0)
    n_undisclosed = int(epa_sum.get("undisclosed_publicly") or 0)

    top_payers = sorted(
        payers,
        key=lambda p: (-int(p.get("open_lantern_score") or 0), -int(p.get("regulated_enrollment") or 0), str(p.get("display_name") or "")),
    )[:15]

    # 1. web/llms.txt (llmstxt.org format)
    llms_lines = [
        "# Open Lantern for Payers",
        "",
        f"> Independent CMS-0057-F electronic prior authorization (ePA) readiness telemetry for {n_payers} major US health plans and {n_uni} regulated parent organizations (snapshot {snap_date}, CC BY 4.0).",
        "",
        f"As of {snap_date}, **{n_docs} of {n_payers}** deep-audited US health plans publish public FHIR ePA specifications, **{n_preview}** publish preview/coming-soon docs, **{n_um}** document delegated specialty UM carve-outs, and **{n_undisclosed}** remain undisclosed publicly. Every organization is scored on a deterministic 100-point rubric (`45` ePA workflow specs / `25` live EHR & open PA hub execution / `15` live public Plan-Net FHIR baseline / `15` portal quality & scope transparency).",
        "",
        "## Datasets & Schemas",
        "",
        f"- [Live Telemetry Dataset (JSON)]({base}/data/dataset.json): Full structured dataset covering {n_payers} deep-audited payers, {n_uni} universe organizations, hubs summary, and SHA-256 provenance manifest.",
        f"- [Dataset JSON Schema (Draft 2020-12)]({base}/data/dataset.schema.json): Machine-readable schema documenting `dataset.json`.",
        f"- [116-Payer ePA Readiness Table (CSV)]({base}/data/exports/epa_readiness_{n_payers}_payers.csv): Flat UTF-8 CSV export with 4-part scores, workflow statuses, hub flags, and delegated UM carve-outs.",
        f"- [CMS-0057-F Payer Universe (Parquet)]({base}/data/exports/cms_0057_payer_universe.parquet): ZSTD Parquet table of all {n_uni} regulated parent organizations.",
        f"- [Intermediary Hubs Snapshot (JSON)]({base}/data/exports/intermediary_hubs_snapshot.json): Live-scraped Availity and OnyxOS/Safhir rosters plus partner-gated intermediary metadata.",
        f"- [Full Single-Fetch Reference (llms-full.txt)]({base}/llms-full.txt): Complete Markdown reference containing the rubric table, hub summary, and all {n_payers} deep-audited payers.",
        "",
        "## Agent & MCP Endpoints",
        "",
        f"- [MCP Server Card]({base}/.well-known/mcp/server-card.json): Discovery metadata and tool schemas for the stateless Streamable HTTP MCP endpoint.",
        f"- [MCP Endpoint]({base}/mcp): Stateless JSON-RPC 2.0 MCP server exposing `search_payers`, `get_payer_dossier`, and `get_epa_market_summary`.",
        "",
        "## Top Readiness Payer Dossiers",
        "",
    ]
    for p in top_payers:
        pid = p.get("payer_id")
        name = p.get("display_name") or pid
        sc = int(p.get("open_lantern_score") or 0)
        tier = ((p.get("epa_depth") or {}).get("disclosure_tier") or "undisclosed")
        llms_lines.append(
            f"- [{name}]({base}/payer/{pid}/): Score {sc}/100 (ePA {p.get('score_epa_specs', 0)}/45, Hub/EHR {p.get('score_hub_ehr', 0)}/25, Plan-Net {p.get('score_fhir_baseline', 0)}/15, Portal/Scope {p.get('score_dev_portal', 0)}/15) · tier `{tier}`."
        )
    (web_root / "llms.txt").write_text("\n".join(llms_lines) + "\n", encoding="utf-8")

    # 2. web/llms-full.txt (complete single-fetch reference)
    def _md_cell(val: Any) -> str:
        return str(val if val is not None else "").replace("|", "\\|").replace("\n", " ").strip()

    full_lines = [
        "# Open Lantern for Payers — Full Telemetry Reference",
        "",
        f"- **Canonical URL:** {base}/",
        f"- **Telemetry Snapshot (UTC):** {snap_utc}",
        "- **License:** CC BY 4.0",
        f"- **Scope:** {n_payers} deep-audited US health plans · {n_uni} regulated CMS-0057-F parent organizations",
        "",
        "## 100-Point Scoring Rubric (45 / 25 / 15 / 15)",
        "",
        "| ID | Category | Criterion | Max Points |",
        "| --- | --- | --- | ---: |",
    ]
    for r in rubric:
        full_lines.append(f"| `{r['id']}` | {_md_cell(r['cat'])} | {_md_cell(r['label'])} | {r['max_pts']} |")

    full_lines.extend([
        "",
        "## Key Field Definitions",
        "",
        "- `open_lantern_score`: Sum of `score_epa_specs` (0–45) + `score_hub_ehr` (0–25) + `score_fhir_baseline` (0–15) + `score_dev_portal` (0–15).",
        "- `disclosure_tier`: `fhir_documented`, `preview_documented`, `delegated_only`, or `undisclosed`.",
        "- `workflows`: Da Vinci Burden Reduction statuses for `crd`, `dtr`, `pas_submit`, and `pas_updates_push`.",
        "- `access_posture`: Live Plan-Net FHIR R4 probe posture (`A3` open anonymous, `A2` open w/ quirk, `A1` metadata only, `A0` portal-gated/unavailable, `U` not cataloged).",
        "",
        "## Intermediary Hubs Summary",
        "",
        "| Hub | Listed Payers | Prior Auth Count | Production Gateway |",
        "| --- | ---: | ---: | --- |",
    ])
    for h in hubs:
        h_sum = h.get("summary") or {}
        full_lines.append(
            f"| {_md_cell(h.get('hub_name') or h.get('hub_id'))} | {h_sum.get('total_listed_payers', len(h.get('payers') or []))} | "
            f"{h_sum.get('prior_auth_count', 0)} | {_md_cell(h.get('production_gateway_url') or '')} |"
        )

    full_lines.extend([
        "",
        f"## All {n_payers} Deep-Audited Payers",
        "",
        "| ID | Name | Regulated Lives | Score | s_epa/45 | s_hub/25 | s_fhir/15 | s_dev/15 | Tier | CRD | DTR | PAS | Push | Hub/EHR Signals | Delegated UM | Plan-Net Posture | Portal URL |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for p in sorted(payers, key=lambda x: (-int(x.get("open_lantern_score") or 0), -int(x.get("regulated_enrollment") or 0), str(x.get("payer_id") or ""))):
        epa = p.get("epa_depth") or {}
        wf = epa.get("workflows") or {}
        sigs: list[str] = []
        for h in p.get("intermediary_hubs") or []:
            if h.get("prior_auth"):
                sigs.append(str(h.get("hub_id") or h.get("hub_name")))
        if p.get("live_ehr_signal"):
            sigs.append(str(p.get("live_ehr_signal")))
        if p.get("cms_early_adopter"):
            sigs.append("CMS Early Adopter")
        full_lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(p.get("payer_id")),
                    _md_cell(p.get("display_name")),
                    str(int(p.get("regulated_enrollment") or 0)),
                    str(int(p.get("open_lantern_score") or 0)),
                    str(int(p.get("score_epa_specs") or 0)),
                    str(int(p.get("score_hub_ehr") or 0)),
                    str(int(p.get("score_fhir_baseline") or 0)),
                    str(int(p.get("score_dev_portal") or 0)),
                    _md_cell(epa.get("disclosure_tier") or ""),
                    _md_cell(wf.get("crd") or ""),
                    _md_cell(wf.get("dtr") or ""),
                    _md_cell(wf.get("pas_submit") or ""),
                    _md_cell(wf.get("pas_updates_push") or ""),
                    _md_cell("; ".join(sigs)),
                    _md_cell(epa.get("delegated_um_carveouts") or ""),
                    _md_cell(p.get("access_posture") or ""),
                    _md_cell(p.get("developer_portal_url") or ""),
                ]
            )
            + " |"
        )
    (web_root / "llms-full.txt").write_text("\n".join(full_lines) + "\n", encoding="utf-8")

    # 3. web/data/dataset.schema.json (JSON Schema Draft 2020-12)
    schema_doc = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"{base}/data/dataset.schema.json",
        "title": "Open Lantern for Payers Dataset",
        "description": "Schema for web/data/dataset.json containing CMS-0057-F ePA readiness telemetry, Plan-Net FHIR probes, intermediary hub snapshots, and the regulated US payer universe.",
        "type": "object",
        "required": ["payers", "payer_universe", "scorecard_rubric", "epa_audit", "telemetry_snapshot_utc"],
        "properties": {
            "telemetry_snapshot_utc": {"type": "string", "format": "date-time"},
            "generated_at_utc": {"type": "string", "format": "date-time"},
            "dataset_rebuilt_at_utc": {"type": "string", "format": "date-time"},
            "headline": {"type": "object"},
            "epa_audit": {
                "type": "object",
                "properties": {
                    "audit_date_utc": {"type": "string"},
                    "methodology_statement": {"type": "string"},
                    "summary": {"type": "object"},
                },
            },
            "scorecard_rubric": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["id", "cat", "label", "max_pts"],
                    "properties": {
                        "id": {"type": "string"},
                        "cat": {"type": "string"},
                        "label": {"type": "string"},
                        "max_pts": {"type": "integer", "minimum": 0, "maximum": 100},
                    },
                },
            },
            "payers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["payer_id", "display_name", "open_lantern_score", "score_epa_specs", "score_hub_ehr", "score_fhir_baseline", "score_dev_portal"],
                    "properties": {
                        "payer_id": {"type": "string"},
                        "org_id": {"type": ["string", "null"]},
                        "display_name": {"type": "string"},
                        "parent_org": {"type": ["string", "null"]},
                        "segment": {"type": ["string", "null"]},
                        "regulated_enrollment": {"type": "integer", "minimum": 0},
                        "open_lantern_score": {"type": "integer", "minimum": 0, "maximum": 100},
                        "score_epa_specs": {"type": "integer", "minimum": 0, "maximum": 45},
                        "score_hub_ehr": {"type": "integer", "minimum": 0, "maximum": 25},
                        "score_fhir_baseline": {"type": "integer", "minimum": 0, "maximum": 15},
                        "score_dev_portal": {"type": "integer", "minimum": 0, "maximum": 15},
                        "scorecard_checks": {"type": "string"},
                        "operational_status": {"type": "string"},
                        "access_posture": {"type": "string"},
                        "developer_portal_url": {"type": ["string", "null"]},
                        "plannet_base_url": {"type": ["string", "null"]},
                        "epa_depth": {"type": "object"},
                        "intermediary_hubs": {"type": "array"},
                    },
                },
            },
            "payer_universe": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["id", "name", "score", "s_epa", "s_hub", "s_fhir", "s_dev", "status", "checks"],
                    "properties": {
                        "id": {"type": "string"},
                        "pid": {"type": ["string", "null"]},
                        "name": {"type": "string"},
                        "score": {"type": "integer", "minimum": 0, "maximum": 100},
                        "s_epa": {"type": "integer", "minimum": 0, "maximum": 45},
                        "s_hub": {"type": "integer", "minimum": 0, "maximum": 25},
                        "s_fhir": {"type": "integer", "minimum": 0, "maximum": 15},
                        "s_dev": {"type": "integer", "minimum": 0, "maximum": 15},
                        "status": {"type": "string"},
                        "checks": {"type": "string"},
                    },
                },
            },
            "hubs_summary": {"type": "object"},
            "universe_summary": {"type": "object"},
            "open_exports": {"type": "array"},
            "provenance_manifest": {"type": "array"},
            "domain_schema": {"type": "object"},
            "latest_changes": {"type": "object"},
        },
    }
    (WEB_DATA_DIR / "dataset.schema.json").write_text(
        json.dumps(schema_doc, indent=2) + "\n", encoding="utf-8"
    )

    # 4. web/.well-known/mcp.json and web/.well-known/mcp/server-card.json
    mcp_card = {
        "serverInfo": {
            "name": "open-lantern-payers-mcp",
            "version": "1.0.0",
            "title": "Open Lantern for Payers MCP Server",
            "description": (
                f"Read-only CMS-0057-F electronic prior authorization (ePA) readiness telemetry "
                f"from the latest weekly snapshot across {n_payers} major US health plans and "
                f"{n_uni} regulated parent organizations (CC BY 4.0)."
            ),
        },
        "transport": {
            "type": "streamable-http",
            "endpoint": f"{base}/mcp",
        },
        "protocolVersion": "2025-03-26",
        "protocolVersions": ["2026-07-28", "2025-03-26"],
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
        },
        "tools": [
            {
                "name": "search_payers",
                "description": (
                    "Search CMS-0057-F ePA readiness records from the latest weekly telemetry snapshot "
                    "across deep-audited US health plans (default) or the full regulated parent-organization universe."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Payer name, alias, or UM vendor keyword"},
                        "state": {"type": "string", "description": "Two-letter US state or territory code (e.g. CA, TX)"},
                        "disclosure_tier": {
                            "type": "string",
                            "enum": ["fhir_documented", "preview_documented", "delegated_only", "undisclosed"],
                            "description": "Filter by disclosure tier (fhir_documented, preview_documented, delegated_only, undisclosed)",
                        },
                        "program": {
                            "type": "string",
                            "description": "Filter by regulated program (e.g. Medicare Advantage, Medicaid MCO, Medicaid FFS, FFM QHP)",
                        },
                        "um_vendor": {
                            "type": "string",
                            "description": "Filter by delegated UM vendor keyword (e.g. evicore, carelon, evolent)",
                        },
                        "min_score": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 100,
                            "description": "Minimum Open Lantern readiness score (0-100)",
                        },
                        "include_universe": {
                            "type": "boolean",
                            "description": "When true, search the full regulated CMS-0057-F parent-organization universe instead of only deep-audited health plans",
                        },
                        "limit": {
                            "type": "number",
                            "minimum": 1,
                            "maximum": 100,
                            "description": "Maximum number of results to return (1-100, default 20)",
                        },
                    },
                },
            },
            {
                "name": "get_payer_dossier",
                "description": (
                    "Return the full payer readiness dossier and deterministic 4-part score breakdown "
                    "(45/25/15/15) by payer_id, org_id, name, or alias."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "payer_id": {"type": "string", "description": "Canonical payer_id, org_id, display name, or plan alias"},
                    },
                    "required": ["payer_id"],
                },
            },
            {
                "name": "get_epa_market_summary",
                "description": (
                    "Return aggregate CMS-0057-F market summary including snapshot date, disclosure tier counts, "
                    "workflow counts, regulated lives share, and Availity & OnyxOS hub counts."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {},
                },
            },
        ],
        "resources": [
            {
                "uri": f"{base}/data/dataset.json",
                "name": "dataset.json",
                "mimeType": "application/json",
                "description": "Latest weekly telemetry dataset snapshot for Open Lantern for Payers",
            },
            {
                "uri": f"{base}/llms.txt",
                "name": "llms.txt",
                "mimeType": "text/markdown",
                "description": "Concise llmstxt.org index and top payer dossiers",
            },
            {
                "uri": f"{base}/llms-full.txt",
                "name": "llms-full.txt",
                "mimeType": "text/markdown",
                "description": "Single-fetch Markdown reference with rubric and deep-audited payer table",
            },
        ],
        "license": "CC-BY-4.0",
        "documentationUrl": f"{base}/llms.txt",
    }
    well_known_mcp_dir = web_root / ".well-known" / "mcp"
    well_known_mcp_dir.mkdir(parents=True, exist_ok=True)
    mcp_card_json = json.dumps(mcp_card, indent=2) + "\n"
    (web_root / ".well-known" / "mcp.json").write_text(mcp_card_json, encoding="utf-8")
    (well_known_mcp_dir / "server-card.json").write_text(mcp_card_json, encoding="utf-8")


def refresh_web_dataset() -> dict[str, Any]:
    ds_path = WEB_DATA_DIR / "dataset.json"
    if not ds_path.exists():
        raise FileNotFoundError(f"Expected existing {ds_path} to refresh")

    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    epa_cfg = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8"))
    epa_by_payer = epa_cfg.get("payers", {})

    # Refresh payers from latest Plan-Net probes if available, always preserving epa_depth
    # and syncing canonical developer_portal_url from config/payers.json
    probes_path = RAW_PLANNET_DIR / "all_payer_probes.json"
    if probes_path.exists():
        probes = json.loads(probes_path.read_text(encoding="utf-8"))
        payers_cfg_path = CONFIG_DIR / "payers.json"
        portal_url_by_pid: dict[str, str] = {}
        if payers_cfg_path.exists():
            for cp in json.loads(payers_cfg_path.read_text(encoding="utf-8")):
                if cp.get("payer_id") and cp.get("developer_portal_url"):
                    portal_url_by_pid[cp["payer_id"]] = cp["developer_portal_url"]
        posture_counts = {"A3": 0, "A2": 0, "A1": 0, "A0": 0, "U": 0}
        lats: list[int] = []
        merged_payers: list[dict[str, Any]] = []
        for p in probes:
            rec = dict(p)
            if p.get("payer_id") in portal_url_by_pid:
                rec["developer_portal_url"] = portal_url_by_pid[p["payer_id"]]
            if not rec.get("plannet_base_url"):
                rec["access_posture"] = "U"
                rec["access_posture_label"] = "Not Cataloged"
                rec["posture_reason"] = "Plan-Net FHIR base URL not yet cataloged by Open Lantern."
            elif rec.get("access_posture") == "A0":
                rec["access_posture_label"] = "Portal-Gated / Unavailable"
            posture_counts[rec["access_posture"]] = posture_counts.get(rec["access_posture"], 0) + 1
            if rec.get("metadata_latency_ms") is not None:
                lats.append(rec["metadata_latency_ms"])
            raw_epa = epa_by_payer.get(p["payer_id"]) or default_epa_depth(rec.get("developer_portal_url"))
            rec["epa_depth"] = _normalize_sbe_qhp_lobs(raw_epa)
            merged_payers.append(rec)

        lats.sort()
        merged_payers.sort(
            key=lambda x: (
                -POSTURE_RANK.get(x["access_posture"], 0),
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
            "summary": build_epa_audit_summary(merged_payers),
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

    # Attach intermediary hubs, full CMS-0057-F payer universe, CSV/Parquet/JSON exports & SHA-256 manifest
    enrich_dataset_with_hubs_and_universe(ds)

    # Snapshot UTC strictly reflects the latest full/near-full live HTTP telemetry probe run
    # (Plan-Net, universe FHIR/SMA/QHP, and portal audit), never code/config/registry-only rebuilds.
    live_snap_utc = (
        resolve_live_telemetry_snapshot_utc(ds.get("provenance_manifest"), ds.get("payers"))
        or utc_now_iso()
    )
    ds["telemetry_snapshot_utc"] = live_snap_utc
    ds["generated_at_utc"] = live_snap_utc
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
    write_ai_discovery_artifacts(ds)

    # Static /changes/ page + Atom feed (gated on CHANGES_MIN_SNAPSHOT_DATE / FORCE_CHANGES=1)
    from pipeline.build_changes_page import DEFAULT_BASE_URL, emit_changes_artifacts, write_root_sitemap

    web_dir = WEB_DATA_DIR.parent
    changes_on = emit_changes_artifacts(web_dir, DEFAULT_BASE_URL)
    write_root_sitemap(web_dir, DEFAULT_BASE_URL, live_snap_utc[:10], changes_on)
    print(
        f"[refresh] Updated {ds_path} ({ds_path.stat().st_size / 1024:.1f} KB) · "
        f"{len(ds['payers'])} deep audited · {len(ds.get('payer_universe', []))} universe orgs · "
        f"{len((ds.get('hubs_summary') or {}).get('hubs', []))} live hubs"
    )
    return ds


if __name__ == "__main__":
    refresh_web_dataset()
