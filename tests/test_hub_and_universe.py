"""Unit & contract tests for intermediary hubs, CMS-0057-F payer universe, and web dataset integrity."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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
    assert len(deep) == 116, f"Expected all 116 deep-audited payers linked, got {len(deep)}"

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
    # Excludes CMS-0057-F-exempt 1876 Cost contracts (H2450, H5264) removed in b9207bf
    assert by_id["medica-health-plans"]["regulated_enrollment"] > 500_000
    assert by_id["colorado-access"]["regulated_enrollment"] > 300_000
    # BSWHP exited TX Medicaid STAR Aug 31, 2026 -> MA only (~47.9k)
    assert 40_000 < by_id["baylor-scott-white-hp"]["regulated_enrollment"] < 60_000
    assert by_id["baylor-scott-white-hp"]["enrollment_basis"] == "MA only"
    # CHRISTUS ended MA Dec 31, 2026 -> ACA QHP only (FFE)
    assert by_id["christus-health-plan"]["regulated_enrollment"] == 0
    assert by_id["christus-health-plan"]["enrollment_basis"] == "ACA QHP only (FFE)"
    # Horizon ended Braven Health MA Dec 31, 2026 -> NJ FamilyCare Medicaid MCO only
    assert by_id["horizon-bcbs-of-new-jersey"]["ma_enrollment"] == 0
    assert by_id["horizon-bcbs-of-new-jersey"]["medicaid_mco_enrollment"] > 800_000
    assert by_id["cdphp"]["regulated_enrollment"] > 150_000
    assert by_id["security-health-plan"]["regulated_enrollment"] > 120_000
    assert by_id["careoregon"]["regulated_enrollment"] > 100_000
    assert by_id["medical-mutual-of-ohio"]["regulated_enrollment"] > 80_000
    assert by_id["university-of-utah-health-plans"]["regulated_enrollment"] > 50_000
    assert by_id["alliance-health"]["regulated_enrollment"] > 140_000
    assert by_id["vaya-partners"]["regulated_enrollment"] > 220_000
    assert by_id["commonwealth-care-alliance"]["regulated_enrollment"] > 55_000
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
    assert len(ds["payers"]) == 116
    valid_segments = {
        "National Diversified",
        "Blue Cross Blue Shield",
        "Medicaid & Public MCO",
        "Provider-Sponsored / IDN",
        "Regional & Specialty",
    }
    by_pid = {p["payer_id"]: p for p in ds["payers"]}
    payer_ids = set(by_pid.keys())
    for retired in ("mdwise", "ucare-mn", "cigna", "bcbs-vermont", "sutter-health-plan", "bcbs-mississippi"):
        assert retired not in payer_ids, f"Retired payer should be removed: {retired}"
    for added in (
        "amerihealth-caritas",
        "healthspring",
        "bcbs-rhode-island",
        "blue-kc",
        "parkland-community-hp",
        "mgb-health-plan",
        "fallon-health",
        "cook-childrens-hp",
        "vns-health",
        "sharp-health-plan",
        "medical-mutual-of-ohio",
        "careoregon",
        "baylor-scott-white-hp",
        "colorado-access",
        "university-of-utah-health-plans",
        "cdphp",
        "security-health-plan",
        "alliance-health",
        "vaya-partners",
        "commonwealth-care-alliance",
    ):
        assert added in payer_ids, f"Expected newly added payer: {added}"

    # Normalized parent_org strings for clean GROUP BY rollups
    assert by_pid["hcsc"]["parent_org"] == by_pid["healthspring"]["parent_org"]
    assert by_pid["highmark"]["parent_org"] == by_pid["blue-kc"]["parent_org"]
    assert by_pid["kaiser-permanente"]["parent_org"] == by_pid["geisinger"]["parent_org"]
    assert by_pid["mvp-health-care"]["parent_org"] == by_pid["independent-health-ny"]["parent_org"]
    assert by_pid["mgb-health-plan"]["parent_org"] == by_pid["fallon-health"]["parent_org"]
    assert by_pid["excellus-bcbs"]["parent_org"] == by_pid["cdphp"]["parent_org"]
    assert by_pid["sanford-health-plan"]["parent_org"] == by_pid["security-health-plan"]["parent_org"]
    assert by_pid["regence"]["parent_org"] == by_pid["bcbs-north-dakota"]["parent_org"] == by_pid["arkansas-bcbs"]["parent_org"]
    assert by_pid["caresource"]["parent_org"] == by_pid["commonwealth-care-alliance"]["parent_org"]
    assert "Braven" not in by_pid["horizon-bcbsnj"]["parent_org"]

    # Verified A2 live-search payers earn Criterion 3 credit (A2=10 + subpage portal=3 => >=13 pts; plus hub/scope signals where applicable).
    # Sentara's live Plan-Net endpoint can return HTTP 500 during outages, dropping access_posture to A0 (portal-only >= 3 pts).
    sentara = by_pid["sentara-health-plans"]
    assert sentara["access_posture"] in {"A0", "A1", "A2", "A3"}
    assert sentara["open_lantern_score"] >= (13 if sentara["access_posture"] == "A2" else 3)
    assert by_pid["florida-blue"]["open_lantern_score"] >= 15
    assert by_pid["ibx"]["open_lantern_score"] >= 15
    assert by_pid["bcbs-rhode-island"]["open_lantern_score"] >= 50
    assert by_pid["bcbs-rhode-island"]["operational_status"] in {"epa_documented", "verified_fhir"}
    assert by_pid["bcbs-rhode-island"]["access_posture"] in {"U", "A1", "A2", "A3"}
    assert "ACA QHP" not in by_pid["bcbs-rhode-island"]["epa_depth"]["mandated_lobs"]
    assert by_pid["bcbs-rhode-island"]["epa_depth"]["voluntary_sbe_lobs"] == [
        "ACA QHP (State-Based Exchange — exempt from FFM mandate)"
    ]
    assert "evicore" in by_pid["bcbs-rhode-island"]["epa_depth"]["delegated_um_carveouts"].lower()

    # Clean enrollment_basis on 0-enrollment rows
    assert by_pid["premera-bc"]["enrollment_basis"] == "ACA QHP only (FFE)"
    assert by_pid["blue-kc"]["enrollment_basis"] == "ACA QHP only (FFE)"
    assert by_pid["christus-health-plan"]["enrollment_basis"] == "ACA QHP only (FFE)"
    assert "2027 MA" in by_pid["st-lukes-health-plan"]["enrollment_basis"]

    for p in ds["payers"]:
        assert "epa_depth" in p and p["epa_depth"], f"Missing epa_depth on {p['payer_id']}"
        assert "intermediary_hubs" in p
        assert p.get("segment") in valid_segments, f"Unexpected segment on {p['payer_id']}: {p.get('segment')}"
        assert p.get("enrollment_basis"), f"Missing enrollment_basis on {p['payer_id']}"
        assert p["open_lantern_score"] == (
            p["score_epa_specs"] + p["score_hub_ehr"] + p["score_fhir_baseline"] + p["score_dev_portal"]
        )
        if not p.get("plannet_base_url"):
            assert p["operational_status"] != "portal_gated", f"Null URL payer {p['payer_id']} marked portal_gated"
            assert p["access_posture"] == "U", f"Null URL payer {p['payer_id']} posture={p['access_posture']}"

    assert "hubs_summary" in ds and len(ds["hubs_summary"]["hubs"]) >= 1
    assert "universe_summary" in ds
    uni_sum = ds["universe_summary"]["summary"]
    assert len(ds["payer_universe"]) == uni_sum["total_parent_orgs"]
    assert uni_sum.get("total_plan_aliases", 0) >= 1500, f"Expected >=1500 plan aliases, got {uni_sum.get('total_plan_aliases')}"
    assert uni_sum.get("sma_endpoints_linked", 0) >= 30, f"Expected >=30 SMA endpoints linked, got {uni_sum.get('sma_endpoints_linked')}"
    export_names = {e["filename"] for e in ds.get("open_exports", [])}
    assert {"epa_readiness_116_payers.csv", "cms_0057_payer_universe.parquet", "intermediary_hubs_snapshot.json"}.issubset(export_names)
    assert "county_audit" not in ds and "explorer_records" not in ds, "Legacy Florida payloads should be excluded from web dataset"

    # Verify deterministic 100-point scorecard rubric (45/25/15/15) & per-org checks
    rubric = ds.get("scorecard_rubric") or []
    assert len(rubric) == 4, f"Expected 4 scorecard criteria, got {len(rubric)}"
    assert sum(c["max_pts"] for c in rubric) == 100, "Scorecard rubric points must sum to 100"
    assert [c["max_pts"] for c in rubric] == [45, 25, 15, 15]
    valid_statuses = {
        "verified_fhir",
        "epa_documented",
        "hub_signal",
        "metadata_qhp",
        "portal_gated",
        "unmapped",
        "registry_only",
    }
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

    # Verify CSV export keeps availity_prior_auth and onyx_prior_auth separate & matches universe
    import csv

    epa_csv_path = REPO_ROOT / "web" / "data" / "exports" / "epa_readiness_116_payers.csv"
    assert epa_csv_path.exists(), f"Missing {epa_csv_path}"
    with epa_csv_path.open("r", encoding="utf-8") as f:
        csv_rows = {r["payer_id"]: r for r in csv.DictReader(f)}
    assert len(csv_rows) == 116
    sample_row = next(iter(csv_rows.values()))
    assert "availity_prior_auth" in sample_row and "onyx_prior_auth" in sample_row
    uni_by_pid = {o["pid"]: o for o in ds["payer_universe"] if o.get("pid")}
    for pid, row in csv_rows.items():
        u = uni_by_pid.get(pid)
        if u is not None:
            assert (row["availity_prior_auth"] == "True") == bool(u["av_pa"]), f"availity_prior_auth mismatch on {pid}"
            assert (row["onyx_prior_auth"] == "True") == bool(u["ox_pa"]), f"onyx_prior_auth mismatch on {pid}"
    for onyx_only in ("wellmark-bcbs", "scan-group", "point32health", "nhpri", "medstar-family-choice", "community-health-group-ca"):
        assert csv_rows[onyx_only]["availity_prior_auth"] == "False", f"{onyx_only} should not be flagged as Availity PA"
        assert csv_rows[onyx_only]["onyx_prior_auth"] == "True", f"{onyx_only} should be flagged as OnyxOS PA"
    assert csv_rows["bcbs-wyoming"]["availity_prior_auth"] == "True"
    assert csv_rows["bcbs-wyoming"]["onyx_prior_auth"] == "True"

    # Verify provenance_manifest reflects live .meta.json digests without stale Dec 5-6 counts
    prov = ds.get("provenance_manifest") or []
    assert len(prov) >= 8, f"Expected >=8 provenance artifacts, got {len(prov)}"
    prov_by_path = {p["artifact_path"]: p for p in prov}
    for rel_path in (
        "data/raw/plannet/all_payer_probes.json",
        "data/registry/cms_0057_payer_universe.json",
        "data/raw/universe_probes/universe_fhir_probes.json",
        "data/raw/hubs/intermediary_hubs_snapshot.json",
    ):
        assert rel_path in prov_by_path, f"Missing {rel_path} from provenance_manifest"
        meta_disk = json.loads((REPO_ROOT / f"{rel_path}.meta.json").read_text(encoding="utf-8"))
        assert prov_by_path[rel_path]["sha256"] == meta_disk["sha256"], f"Stale sha256 for {rel_path}"
        assert prov_by_path[rel_path]["fetched_at_utc"] == meta_disk["fetched_at_utc"], f"Stale timestamp for {rel_path}"


def test_universe_fhir_probes_contract() -> None:
    probes_path = REPO_ROOT / "data" / "raw" / "universe_probes" / "universe_fhir_probes.json"
    assert probes_path.exists(), "Missing universe_fhir_probes.json"
    assert Path(f"{probes_path}.meta.json").exists(), "Missing universe_fhir_probes .meta.json sidecar"
    data = json.loads(probes_path.read_text(encoding="utf-8"))
    summary = data.get("summary") or {}
    assert summary.get("total_orgs_evaluated", 0) >= 150, f"Expected >=150 orgs evaluated, got {summary}"
    assert summary.get("total_orgs_http_probed", 0) < summary.get("total_orgs_evaluated", 0), (
        f"Expected total_orgs_http_probed < total_orgs_evaluated (excluding smart_url=None): {summary}"
    )
    assert summary.get("deep_smart_urls_probed", 0) + summary.get("deep_smart_skipped_no_url", 0) == 116
    assert summary.get("sma_agencies_listed") == 37
    assert summary.get("sma_valid_capability_statements", 0) >= 12
    assert summary.get("sma_metadata_http_200", 0) >= 12
    assert summary.get("sma_dns_failures", 0) >= 10
    assert summary.get("qhp_mr_urls_probed", 0) >= 15
    assert summary.get("qhp_mr_urls_valid_json", 0) >= 12

    probes = data.get("probes_by_org") or {}
    pa = probes.get("medicaid-ffs-pa")
    assert pa is not None, "Missing medicaid-ffs-pa probe"
    assert pa["metadata_url"] == "https://fite.pa-prd.gw03.abacusinsights.ai/provider-directory/metadata"
    assert pa["smart_url"] == "https://fite.pa-prd.gw03.abacusinsights.ai/carin-bb/.well-known/smart-configuration"


def test_normalize_fhir_base_url_and_sma_selection() -> None:
    from pipeline.probe_universe_endpoints import (
        _select_sma_metadata_url,
        _select_sma_smart_candidates,
        normalize_fhir_base_url,
    )

    cases = [
        (
            "https://fite.ia-prd.gw03.abacusinsights.ai/provider-directory/Organization?_format=json",
            "https://fite.ia-prd.gw03.abacusinsights.ai/provider-directory",
        ),
        (
            "https://pd.fhir.scdhhs.online/fhir/providerdirectory/Practitioner?name=&_pretty=true#top",
            "https://pd.fhir.scdhhs.online/fhir/providerdirectory",
        ),
        (
            "https://api.esante.us/provider/fhir/Practitioner/metadata",
            "https://api.esante.us/provider/fhir",
        ),
        (
            "https://md-medicaid.convergent-pd.com/fhir/{resource}",
            "https://md-medicaid.convergent-pd.com/fhir",
        ),
        (
            "https://api-crsp-prd.safhir.io/v1/api/carin-bb/openapi.json",
            "https://api-crsp-prd.safhir.io/v1/api/carin-bb",
        ),
        (
            "https://iox.mohealthnet.conduent.com/providerDirectory/api/R4/[parameters]",
            "https://iox.mohealthnet.conduent.com/providerDirectory/api/R4",
        ),
        (
            "https://iox.sddss.apps.conduent.com/patientAccess/api/R4/ExplanationOfBenefit?patient=[patientSysID]",
            "https://iox.sddss.apps.conduent.com/patientAccess/api/R4",
        ),
        (
            "https://dhhs-api.ne.gov/dhhs/trading-partner/api/cmsi/patient-access-api/1.0.0/Patient",
            "https://dhhs-api.ne.gov/dhhs/trading-partner/api/cmsi/patient-access-api/1.0.0",
        ),
        (
            "https://api.alaskafhir.com/r4/Explanationofbenefits",
            "https://api.alaskafhir.com/r4",
        ),
        (
            "https://wa.fhir.mhbapp.com/pd/api/v1/metadata?_format=json&_pretty=true",
            "https://wa.fhir.mhbapp.com/pd/api/v1",
        ),
    ]
    for raw, expected in cases:
        assert normalize_fhir_base_url(raw) == expected, f"normalize_fhir_base_url({raw!r})"

    pa_org = {
        "org_id": "medicaid-ffs-pa",
        "sma_provider_dir_url": "https://fite.pa-prd.gw03.abacusinsights.ai/provider-directory/Organization?_format=json",
        "sma_capability_url": "https://fite.pa-prd.gw03.abacusinsights.ai/carin-bb/metadata",
        "sma_patient_access_url": "https://fite.pa-prd.gw03.abacusinsights.ai/",
        "sma_patient_access_capability_url": "https://fite.pa-prd.gw03.abacusinsights.ai/carin-bb/metadata",
    }
    assert _select_sma_metadata_url(pa_org) == "https://fite.pa-prd.gw03.abacusinsights.ai/provider-directory/metadata"
    assert _select_sma_smart_candidates(pa_org)[0] == "https://fite.pa-prd.gw03.abacusinsights.ai/carin-bb"


def test_canonical_payer_id_116_join_and_qhp_cleanup() -> None:
    import csv

    epa_csv_path = REPO_ROOT / "web" / "data" / "exports" / "epa_readiness_116_payers.csv"
    with epa_csv_path.open("r", encoding="utf-8") as f:
        csv_pids = {r["payer_id"] for r in csv.DictReader(f)}
    assert len(csv_pids) == 116

    uni = json.loads(UNIVERSE_JSON_PATH.read_text(encoding="utf-8"))
    uni_pids = {o["payer_id"] for o in uni["organizations"] if o.get("payer_id")}
    assert uni_pids == csv_pids, f"Universe JSON payer_id mismatch: {csv_pids ^ uni_pids}"

    con = duckdb.connect(":memory:")
    pq_pids = {
        r[0]
        for r in con.execute(
            f"SELECT payer_id FROM read_parquet('{UNIVERSE_PQ_PATH.as_posix()}') WHERE payer_id IS NOT NULL"
        ).fetchall()
    }
    con.close()
    assert pq_pids == csv_pids, f"Universe Parquet payer_id mismatch: {csv_pids ^ pq_pids}"

    probes = json.loads((REPO_ROOT / "web" / "data" / "exports" / "universe_fhir_probes.json").read_text(encoding="utf-8"))
    probe_pids = {rec["payer_id"] for rec in probes["probes_by_org"].values() if rec.get("payer_id")}
    assert probe_pids == csv_pids, f"Probes JSON payer_id mismatch: {csv_pids ^ probe_pids}"

    # Verify QHP cleanup: zero SADPs, zero CDN-misnamed issuers, zero deep-audited duplicates
    org_ids = {o["org_id"] for o in uni["organizations"]}
    for forbidden in (
        "dencap-ffm-qhp-issuer",
        "insuringsmiles-ffm-qhp-issuer",
        "caremark-ffm-qhp-issuer",
        "pfpdata-ffm-qhp-issuer",
        "communityfirsthealthplans-ffm-qhp-issuer",
        "harvardpilgrim-ffm-qhp-issuer",
        "lablue-ffm-qhp-issuer",
        "mclaren-ffm-qhp-issuer",
    ):
        assert forbidden not in org_ids, f"Stale/duplicate/SADP QHP org still present: {forbidden}"
        assert forbidden not in probes["probes_by_org"], f"Stale QHP probe still present: {forbidden}"
    assert not [oid for oid in org_ids if "ffm-qhp-issuer" in oid]


def test_plannet_smart_is_unscored_telemetry() -> None:
    from pipeline.refresh_web_dataset import _score_org

    base_org = {
        "org_id": "test-payer",
        "live_ehr_signal": None,
        "availity_prior_auth": False,
        "onyx_prior_auth": False,
        "cms_early_adopter": False,
        "availity_payer_to_payer": False,
        "onyx_provider_access": False,
        "onyx_payer_to_payer": False,
        "sma_registration_url": None,
        "agency_url": None,
        "qhp_mr_urls": [],
    }
    base_deep = {
        "access_posture": "A3",
        "plannet_base_url": "https://fhir.example.org/r4",
        "valid_capability_statement": True,
        "developer_portal_url": "https://developer.example.org",
        "epa_depth": {"disclosure_tier": "undisclosed"},
    }
    sc_no_smart = _score_org(base_org, base_deep, {"probe_kind": "deep_smart", "smart_valid": False})
    sc_with_smart = _score_org(base_org, base_deep, {"probe_kind": "deep_smart", "smart_valid": True})
    assert sc_no_smart["score"] == sc_with_smart["score"] == 20
    assert sc_with_smart["smart"] is True and sc_no_smart["smart"] is False


def test_portal_audit_report_contract() -> None:
    assert PORTAL_REPORT_PATH.exists(), "Missing portal_audit_report.json"
    rep = json.loads(PORTAL_REPORT_PATH.read_text(encoding="utf-8"))
    assert rep["total_portals"] == 116
    assert rep["http_200_count"] >= 70


def _build_synthetic_availity_html(as_of: str = "December 28th, 2026", count: int = 12) -> bytes:
    known_rows = [
        ("Horizon Blue Cross Blue Shield of New Jersey", "✓", "✓", "✓"),
        ("Health Care Service Corporation (HCSC)", "✓", "✓", "✓"),
        ("Blue Cross Blue Shield of Michigan", "✓", "✓", "✓"),
        ("Regence", "✓", "✓", "✓"),
        ("Oscar Health", "", "✓", "✓"),
        ("Premera Blue Cross", "✓", "✓", "✓"),
    ]
    while len(known_rows) < count:
        idx = len(known_rows) + 1
        known_rows.append((f"Regional Health Plan {idx}", "", "✓", "✓"))
    trs = "\n".join(
        f"<tr><td>{name}</td><td>{p2p}</td><td>{prov}</td><td>{pa}</td></tr>"
        for name, p2p, prov, pa in known_rows[:count]
    )
    html = f"""<!doctype html>
    <html><body>
      <p>As of {as_of}</p>
      <p>Expected rolling go-lives across H1 2027.</p>
      <table>
        <tr><th>Payer</th><th>Payer-to-Payer</th><th>Provider Access</th><th>Prior Auth</th></tr>
        {trs}
      </table>
    </body></html>"""
    return html.encode("utf-8")


def _build_synthetic_availity_env_html(version: str = "12.16.2026.1", prod_ip: str = "To be determined") -> bytes:
    html = f"""<!doctype html>
    <html><body>
      <h1>DaVinci Prior Authorization Companion Guide Version {version}</h1>
      <table>
        <tr><th>Environment</th><th>URL</th><th>IP Address</th></tr>
        <tr><td>Production Environment</td><td>https://api.availity.com</td><td>{prod_ip}</td></tr>
        <tr><td>Non-Production Environment</td><td>https://qua.api.availity.com</td><td>198.51.100.10</td></tr>
      </table>
    </body></html>"""
    return html.encode("utf-8")


def _build_synthetic_onyx_html(count: int = 26) -> bytes:
    seed = [
        ("Wellmark Blue Cross and Blue Shield", "Patient Access (PAA), Electronic Prior Authorization (ePA)", "Active"),
        ("SCAN Health Plan", "Electronic Prior Authorization (ePA), Provider Access (PVA)", "Active"),
        ("Point32Health", "Electronic Prior Authorization (ePA)", "Active"),
        ("Neighborhood Health Plan of Rhode Island", "Electronic Prior Authorization (ePA)", "Active"),
        ("MedStar Family Choice", "Electronic Prior Authorization (ePA)", "Active"),
    ]
    while len(seed) < count:
        idx = len(seed) + 1
        seed.append((f"Active Medicaid Plan {idx}", "Patient Access (PAA), Electronic Prior Authorization (ePA)", "Active"))
    trs = "\n".join(f"<tr><td>{n}</td><td>{apps}</td><td>{st}</td></tr>" for n, apps, st in seed[:count])
    html = f"""<!doctype html>
    <html><body>
      <table>
        <tr><th>Organization</th><th>Applications</th><th>Status</th></tr>
        {trs}
      </table>
    </body></html>"""
    return html.encode("utf-8")


def test_availity_cloudflare_403_preserves_cache_updates_essentials_and_onyx(
    tmp_path: Path,
    monkeypatch: Any,
    capsys: Any,
) -> None:
    import httpx
    import pytest

    import pipeline.common as common_mod
    from pipeline.ingest_intermediary_hubs import (
        AVAILITY_ENV_URLS_PAGE,
        AVAILITY_PAYER_LIST_URL,
        ONYX_SAFHIR_PROVIDERS_URL,
        ingest_all_hubs,
    )

    allowed = {AVAILITY_PAYER_LIST_URL, AVAILITY_ENV_URLS_PAGE, ONYX_SAFHIR_PROVIDERS_URL}
    monkeypatch.setattr(common_mod, "is_safe_public_http_url", lambda url, allow_http=False: url in allowed)

    # 1. Seed initial clean live snapshot at T0 (2026-12-28)
    t0_availity_html = _build_synthetic_availity_html(as_of="December 28th, 2026", count=14)
    t0_env_html = _build_synthetic_availity_env_html(version="12.16.2026.1", prod_ip="To be determined")
    t0_onyx_html = _build_synthetic_onyx_html(count=26)

    def _t0_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u == AVAILITY_PAYER_LIST_URL:
            return httpx.Response(200, content=t0_availity_html, headers={"Content-Type": "text/html"})
        if u == AVAILITY_ENV_URLS_PAGE:
            return httpx.Response(200, content=t0_env_html, headers={"Content-Type": "text/html"})
        if u == ONYX_SAFHIR_PROVIDERS_URL:
            return httpx.Response(200, content=t0_onyx_html, headers={"Content-Type": "text/html"})
        raise AssertionError(f"Unexpected URL: {u}")

    with httpx.Client(transport=httpx.MockTransport(_t0_handler)) as c0:
        snap0 = ingest_all_hubs(
            raw_hubs_dir=tmp_path,
            client=c0,
            emit_github_notices=True,
            now_iso="2026-12-28T11:46:55Z",
        )
    av0 = next(h for h in snap0["hubs"] if h["hub_id"] == "availity")
    assert av0["fetch_status"] == "live"
    assert av0["summary"]["total_listed_payers"] == 14
    orig_html_bytes = (tmp_path / "availity_cms_0057_payer_list.html").read_bytes()
    orig_meta_text = (tmp_path / "availity_cms_0057_payer_list.html.meta.json").read_text(encoding="utf-8")

    # 2. Simulate Cloudflare HTTP 403 (cf-mitigated: challenge) on www.availity.com at T1 (20 days later -> STALE)
    #    while essentials.availity.com publishes Guide v01.15.2027.1 and OnyxOS adds 2 new active orgs.
    t1_env_html = _build_synthetic_availity_env_html(version="01.15.2027.1", prod_ip="203.0.113.44")
    t1_onyx_html = _build_synthetic_onyx_html(count=28)

    def _t1_cf_challenge_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u == AVAILITY_PAYER_LIST_URL:
            return httpx.Response(
                403,
                content=b"<html><title>Just a moment...</title></html>",
                headers={"Content-Type": "text/html", "cf-mitigated": "challenge"},
            )
        if u == AVAILITY_ENV_URLS_PAGE:
            return httpx.Response(200, content=t1_env_html, headers={"Content-Type": "text/html"})
        if u == ONYX_SAFHIR_PROVIDERS_URL:
            return httpx.Response(200, content=t1_onyx_html, headers={"Content-Type": "text/html"})
        raise AssertionError(f"Unexpected URL: {u}")

    capsys.readouterr()
    with httpx.Client(transport=httpx.MockTransport(_t1_cf_challenge_handler)) as c1:
        snap1 = ingest_all_hubs(
            raw_hubs_dir=tmp_path,
            client=c1,
            stale_days=14,
            emit_github_notices=True,
            now_iso="2027-01-17T12:45:00Z",
        )

    out = capsys.readouterr().out
    assert "::warning title=Availity Payer List Stale Cache (>14d)::" in out
    assert "cf-mitigated: challenge" in out
    assert "--availity-html" in out

    av1 = next(h for h in snap1["hubs"] if h["hub_id"] == "availity")
    ox1 = next(h for h in snap1["hubs"] if h["hub_id"] == "onyx-safhir")

    # Payer list & raw HTML sidecar preserved intact; essentials.availity.com + OnyxOS updated live!
    assert av1["fetch_status"] == "cached_waf_fallback"
    assert av1["env_urls_fetch_status"] == "live"
    assert av1["scraped_at_utc"] == "2026-12-28T11:46:55Z"
    assert av1["last_attempt_at_utc"] == "2027-01-17T12:45:00Z"
    assert av1["summary"]["total_listed_payers"] == 14
    assert av1["payer_list_sha256"] == av0["payer_list_sha256"]
    assert av1["companion_guide_version"] == "01.15.2027.1"
    assert av1["production_ip_status"] == "203.0.113.44"
    assert ox1["fetch_status"] == "live"
    assert ox1["summary"]["total_listed_payers"] == 28
    assert (tmp_path / "availity_cms_0057_payer_list.html").read_bytes() == orig_html_bytes
    assert (tmp_path / "availity_cms_0057_payer_list.html.meta.json").read_text(encoding="utf-8") == orig_meta_text

    # 3. Simulate HTTP 200 OK WAF JS interstitial (<10 payers): raw HTML sidecar MUST NOT be clobbered
    def _t2_200_interstitial_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u == AVAILITY_PAYER_LIST_URL:
            return httpx.Response(200, content=b"<html><body>Enable JavaScript and cookies to continue</body></html>")
        if u == AVAILITY_ENV_URLS_PAGE:
            return httpx.Response(200, content=t1_env_html)
        if u == ONYX_SAFHIR_PROVIDERS_URL:
            return httpx.Response(200, content=t1_onyx_html)
        raise AssertionError(f"Unexpected URL: {u}")

    with httpx.Client(transport=httpx.MockTransport(_t2_200_interstitial_handler)) as c2:
        snap2 = ingest_all_hubs(
            raw_hubs_dir=tmp_path,
            client=c2,
            emit_github_notices=False,
            now_iso="2027-01-18T12:45:00Z",
        )
    av2 = next(h for h in snap2["hubs"] if h["hub_id"] == "availity")
    assert av2["fetch_status"] == "cached_waf_fallback"
    assert (tmp_path / "availity_cms_0057_payer_list.html").read_bytes() == orig_html_bytes

    # 4. --strict mode fails closed instead of falling back
    with httpx.Client(transport=httpx.MockTransport(_t1_cf_challenge_handler)) as c_strict:
        with pytest.raises(httpx.HTTPStatusError):
            ingest_all_hubs(raw_hubs_dir=tmp_path, client=c_strict, strict=True)

    # 5. Offline --availity-html refresh updates roster & sidecar without hitting www.availity.com
    saved_html_path = tmp_path / "browser_saved_availity.html"
    saved_html_path.write_bytes(_build_synthetic_availity_html(as_of="January 19th, 2027", count=19))

    requested_urls: list[str] = []

    def _t3_offline_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        requested_urls.append(u)
        if u == AVAILITY_PAYER_LIST_URL:
            raise AssertionError("www.availity.com should not be fetched when --availity-html is supplied")
        if u == AVAILITY_ENV_URLS_PAGE:
            return httpx.Response(200, content=t1_env_html)
        if u == ONYX_SAFHIR_PROVIDERS_URL:
            return httpx.Response(200, content=t1_onyx_html)
        raise AssertionError(f"Unexpected URL: {u}")

    with httpx.Client(transport=httpx.MockTransport(_t3_offline_handler)) as c3:
        snap3 = ingest_all_hubs(
            raw_hubs_dir=tmp_path,
            client=c3,
            availity_html_path=saved_html_path,
            now_iso="2027-01-19T15:00:00Z",
        )
    av3 = next(h for h in snap3["hubs"] if h["hub_id"] == "availity")
    assert AVAILITY_PAYER_LIST_URL not in requested_urls
    assert av3["fetch_status"] == "offline_html"
    assert av3["as_of_label"] == "January 19th, 2027"
    assert av3["summary"]["total_listed_payers"] == 19
    assert av3["scraped_at_utc"] == "2027-01-19T15:00:00Z"
    assert av3["payer_list_sha256"] != av0["payer_list_sha256"]

