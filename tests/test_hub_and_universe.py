"""Unit & contract tests for intermediary hubs, CMS-0057-F payer universe, and web dataset integrity."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
HUBS_PATH = REPO_ROOT / "data" / "raw" / "hubs" / "intermediary_hubs_snapshot.json"
UNIVERSE_JSON_PATH = REPO_ROOT / "data" / "registry" / "cms_0057_payer_universe.json"
UNIVERSE_PQ_PATH = REPO_ROOT / "web" / "data" / "exports" / "cms_0057_payer_universe.parquet"
DATASET_PATH = REPO_ROOT / "web" / "data" / "dataset.json"
RESEARCH_FEED_PATH = REPO_ROOT / "web" / "research-feed.json"
PORTAL_REPORT_PATH = REPO_ROOT / "data" / "audits" / "portal_audit_report.json"


def test_availity_hub_snapshot_contract() -> None:
    assert HUBS_PATH.exists(), "Missing intermediary_hubs_snapshot.json"
    assert Path(f"{HUBS_PATH}.meta.json").exists(), "Missing SHA-256 .meta.json sidecar"

    snap = json.loads(HUBS_PATH.read_text(encoding="utf-8"))
    hubs = snap.get("hubs") or []
    av = next((h for h in hubs if h.get("hub_id") == "availity"), None)
    assert av is not None, "Availity hub entry missing"
    assert av["production_gateway_url"] == "https://api.availity.com"
    assert av["qa_gateway_url"] == "https://qua.api.availity.com"
    assert av["companion_guide_version"], "Missing companion guide version"

    payers = av["payers"]
    assert len(payers) >= 20, f"Expected >= 20 Availity payers, got {len(payers)}"
    assert av["summary"]["prior_auth_count"] >= 18

    matched_ids = {p["matched_payer_id"] for p in payers if p.get("matched_payer_id")}
    for expected in ("horizon-bcbsnj", "hcsc", "bcbs-mi", "regence", "oscar-health", "premera-bc"):
        assert expected in matched_ids, f"Expected Availity match for {expected}"

    ox = next((h for h in hubs if h.get("hub_id") == "onyx-safhir"), None)
    assert ox is not None, "OnyxOS/Safhir hub entry missing"
    assert ox["summary"]["total_listed_payers"] >= 40
    assert ox["summary"]["prior_auth_count"] >= 20
    ox_matched = {p["matched_payer_id"] for p in ox["payers"] if p.get("matched_payer_id") and p.get("prior_auth")}
    for expected in ("wellmark-bcbs", "scan-group", "point32health", "nhpri", "medstar-family-choice"):
        assert expected in ox_matched, f"Expected OnyxOS/Safhir ePA match for {expected}"

    partners = snap.get("partner_gated_intermediaries") or []
    partner_ids = {x["hub_id"] for x in partners}
    assert {
        "bcbsa-hub",
        "optum-real",
        "cohere-health",
        "ehr-networks",
        "waystar",
        "experian-health",
        "covermymeds-medical",
        "trizetto-ssi-inovalon",
        "rhyme-fhir-gateways",
    }.issubset(partner_ids)


def test_cms_0057_payer_universe_contract() -> None:
    assert UNIVERSE_JSON_PATH.exists(), "Missing cms_0057_payer_universe.json"
    assert Path(f"{UNIVERSE_JSON_PATH}.meta.json").exists(), "Missing universe .meta.json sidecar"
    assert UNIVERSE_PQ_PATH.exists(), "Missing web/data/exports/cms_0057_payer_universe.parquet"

    uni = json.loads(UNIVERSE_JSON_PATH.read_text(encoding="utf-8"))
    orgs = uni["organizations"]
    assert 300 <= len(orgs) <= 600, f"Unexpected universe size: {len(orgs)}"

    org_ids = [o["org_id"] for o in orgs]
    assert len(org_ids) == len(set(org_ids)), "Duplicate org_id detected in payer universe"

    deep = [o for o in orgs if o["audit_tier"] == "deep_audited"]
    assert len(deep) == 109, f"Expected all 109 deep-audited payers linked, got {len(deep)}"

    ffs = [o for o in orgs if o["medicaid_ffs_agency"]]
    assert len(ffs) == 56, f"Expected 56 state/territory Medicaid FFS agencies, got {len(ffs)}"

    # Verify key national & fixed regional/subsidiary enrollment rollups
    by_id = {o["org_id"]: o for o in orgs}
    assert by_id["unitedhealth-group"]["regulated_enrollment"] > 10_000_000
    assert by_id["centene"]["regulated_enrollment"] > 13_000_000
    assert by_id["molina-healthcare"]["regulated_enrollment"] > 3_500_000
    assert by_id["amerihealth-caritas"]["regulated_enrollment"] > 2_000_000
    assert by_id["healthspring"]["regulated_enrollment"] > 600_000
    assert by_id["triple-s-pr"]["regulated_enrollment"] > 500_000
    assert by_id["cencal-health"]["regulated_enrollment"] > 200_000
    assert by_id["driscoll-health-plan"]["regulated_enrollment"] > 150_000
    assert by_id["arkansas-bcbs"]["regulated_enrollment"] > 10_000
    assert by_id["wellmark-bcbs"]["regulated_enrollment"] > 30_000
    assert by_id["medica-health-plans"]["regulated_enrollment"] > 600_000
    assert by_id["hcsc"]["availity_prior_auth"] is True
    assert by_id["horizon-bcbs-of-new-jersey"]["availity_prior_auth"] is True

    # Verify every org carries a non-empty enrollment_basis indicator
    for o in orgs:
        assert o.get("enrollment_basis"), f"Missing enrollment_basis on {o['org_id']}"

    # Verify Parquet file is readable via DuckDB and matches JSON row count
    con = duckdb.connect(":memory:")
    pq_count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{UNIVERSE_PQ_PATH.as_posix()}')").fetchone()[0]
    con.close()
    assert pq_count == len(orgs)


def test_web_dataset_and_research_feed_integrity() -> None:
    ds = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert len(ds["payers"]) == 109
    valid_segments = {
        "National Diversified",
        "Blue Cross Blue Shield",
        "Medicaid & Public MCO",
        "Provider-Sponsored / IDN",
        "Regional & Specialty",
    }
    payer_ids = {p["payer_id"] for p in ds["payers"]}
    for retired in ("mdwise", "ucare-mn", "cigna"):
        assert retired not in payer_ids, f"Retired payer should be removed: {retired}"
    for added in (
        "amerihealth-caritas",
        "healthspring",
        "bcbs-rhode-island",
        "blue-kc",
        "bcbs-mississippi",
        "parkland-community-hp",
        "mgb-health-plan",
        "fallon-health",
        "cook-childrens-hp",
        "vns-health",
        "sutter-health-plan",
        "sharp-health-plan",
    ):
        assert added in payer_ids, f"Expected newly added payer: {added}"

    for p in ds["payers"]:
        assert "epa_depth" in p and p["epa_depth"], f"Missing epa_depth on {p['payer_id']}"
        assert "intermediary_hubs" in p
        assert p.get("segment") in valid_segments, f"Unexpected segment on {p['payer_id']}: {p.get('segment')}"
        assert p.get("enrollment_basis"), f"Missing enrollment_basis on {p['payer_id']}"

    assert "hubs_summary" in ds and len(ds["hubs_summary"]["hubs"]) >= 1
    assert "universe_summary" in ds
    uni_sum = ds["universe_summary"]["summary"]
    assert len(ds["payer_universe"]) == uni_sum["total_parent_orgs"]
    assert uni_sum.get("total_plan_aliases", 0) >= 1500, f"Expected >=1500 plan aliases, got {uni_sum.get('total_plan_aliases')}"
    assert uni_sum.get("sma_endpoints_linked", 0) >= 30, f"Expected >=30 SMA endpoints linked, got {uni_sum.get('sma_endpoints_linked')}"
    export_names = {e["filename"] for e in ds.get("open_exports", [])}
    assert {"epa_readiness_109_payers.csv", "cms_0057_payer_universe.parquet", "intermediary_hubs_snapshot.json"}.issubset(export_names)
    assert "county_audit" not in ds and "explorer_records" not in ds, "Legacy Florida payloads should be excluded from web dataset"

    # Verify deterministic 100-point scorecard rubric & per-org checks
    rubric = ds.get("scorecard_rubric") or []
    assert len(rubric) == 4, f"Expected 4 scorecard criteria, got {len(rubric)}"
    assert sum(c["max_pts"] for c in rubric) == 100, "Scorecard rubric points must sum to 100"
    valid_statuses = {"verified_fhir", "hub_signal", "metadata_qhp", "portal_gated", "registry_only"}
    for org in ds["payer_universe"]:
        assert 0 <= org["score"] <= 100, f"Invalid score on {org['id']}: {org['score']}"
        assert org["status"] in valid_statuses, f"Invalid status on {org['id']}: {org['status']}"
        assert isinstance(org["checks"], str) and len(org["checks"]) == 4 and set(org["checks"]).issubset({"P", "H", "U"}), (
            f"Invalid checks string on {org['id']}: {org['checks']}"
        )

    # Verify every payerId referenced in research-feed.json exists in dataset.json
    rf = json.loads(RESEARCH_FEED_PATH.read_text(encoding="utf-8"))
    valid_ids = {p["payer_id"] for p in ds["payers"]}
    for pid in rf.get("announcedPriorAuthSignals", {}):
        assert pid in valid_ids, f"Unknown payer_id in announcedPriorAuthSignals: {pid}"
    for art in rf.get("articles", []):
        for pid in art.get("payerIds", []):
            assert pid in valid_ids, f"Unknown payer_id '{pid}' in article {art['id']}"


def test_universe_fhir_probes_contract() -> None:
    probes_path = REPO_ROOT / "data" / "raw" / "universe_probes" / "universe_fhir_probes.json"
    assert probes_path.exists(), "Missing universe_fhir_probes.json"
    assert Path(f"{probes_path}.meta.json").exists(), "Missing universe_fhir_probes .meta.json sidecar"
    data = json.loads(probes_path.read_text(encoding="utf-8"))
    summary = data.get("summary") or {}
    assert summary.get("total_orgs_probed", 0) >= 150, f"Expected >=150 orgs probed, got {summary}"
    assert summary.get("sma_valid_capability_statements", 0) >= 5
    assert summary.get("qhp_mr_urls_valid_json", 0) >= 18


def test_portal_audit_report_contract() -> None:
    assert PORTAL_REPORT_PATH.exists(), "Missing portal_audit_report.json"
    rep = json.loads(PORTAL_REPORT_PATH.read_text(encoding="utf-8"))
    assert rep["total_portals"] == 109
    assert rep["http_200_count"] >= 65
