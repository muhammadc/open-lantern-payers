"""External Verification & Quality Harness for Open Lantern for Payers (5 Mandatory Gates)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import duckdb
import pytest

from pipeline.common import (
    AUDITS_DIR,
    CONFIG_DIR,
    DB_PATH,
    EXPORTS_DIR,
    RAW_FEDERAL_DIR,
    REPO_ROOT,
    WEB_DATA_DIR,
    canonicalize_address,
    normalize_phone_e164,
    sha256_file,
    valid_npi,
)


@pytest.fixture(scope="module")
def db() -> duckdb.DuckDBPyConnection:
    if not DB_PATH.exists():
        pytest.skip(f"Local gitignored DuckDB warehouse not built at {DB_PATH}")
    con = duckdb.connect(str(DB_PATH), read_only=True)
    yield con
    con.close()


# --- Unit Invariants: Deterministic Normalizers ---

def test_usps_address_canonicalizer_prevents_formatting_false_positives() -> None:
    a1 = canonicalize_address("1611 Northwest 12th Avenue", "Suite 200", "Miami", "FL", "33136-1005")
    a2 = canonicalize_address("1611 NW 12TH AVE STE #200", None, "MIAMI", "FL", "33136")
    assert a1.street_core_norm == a2.street_core_norm
    assert a1.full_street_norm == a2.full_street_norm
    assert a1.canonical_key == a2.canonical_key == f"{a1.street_core_norm}|33136"


def test_e164_phone_normalizer_and_junk_filter() -> None:
    assert normalize_phone_e164("(305) 585-1111 ext. 42") == "+13055851111"
    assert normalize_phone_e164("1-305-585-1111") == "+13055851111"
    assert normalize_phone_e164("000-000-0000") is None
    assert normalize_phone_e164("999-999-9999") is None
    assert normalize_phone_e164("305-555-1212") is None


def test_npi_luhn_validator() -> None:
    assert valid_npi("1003000126") == "1003000126"
    assert valid_npi("1003000127") is None
    assert valid_npi("0000000000") is None


# --- Gate 1: Schema Completeness, Zero Duplicate Keys & 100% SHA-256 Provenance ---

def test_gate1_seven_tables_zero_duplicate_keys(db: duckdb.DuckDBPyConnection) -> None:
    required_tables = {
        "payers": "payer_id",
        "plannet_probes": "payer_id",
        "federal_npi_truth": "npi",
        "county_directory_listings": "listing_key",
        "cross_payer_discordance": "record_key",
        "probe_timeseries": "probe_date || '|' || payer_id",
        "audit_provenance": "artifact_path",
    }
    for tbl, pk_expr in required_tables.items():
        total, distinct = db.execute(f"SELECT COUNT(*), COUNT(DISTINCT {pk_expr}) FROM {tbl}").fetchone()
        assert total > 0, f"Table {tbl} is empty"
        assert total == distinct, f"Duplicate primary keys in {tbl}: total={total}, distinct={distinct}"

    assert db.execute("SELECT COUNT(*) FROM payers").fetchone()[0] >= 20


def test_gate1_hundred_percent_sha256_provenance(db: duckdb.DuckDBPyConnection) -> None:
    rows = db.execute("SELECT artifact_path, source_url, fetched_at_utc, sha256 FROM audit_provenance").fetchall()
    assert len(rows) >= 35, f"Expected >=35 tracked artifacts in audit_provenance, got {len(rows)}"
    for ap, src, ts, digest in rows:
        assert src and ts and len(digest) == 64, f"Incomplete provenance for {ap}"
        fpath = REPO_ROOT / ap
        if fpath.exists() and fpath.stat().st_size < 15 * 1024 * 1024:
            # Verify live cryptographic SHA-256 match on non-multi-GB files
            assert sha256_file(fpath) == digest, f"SHA-256 mismatch on {ap}"


# --- Gate 2: Federal Count Reconciliation (CMS Official Benchmarks) ---

def test_gate2_federal_reconciliation(db: duckdb.DuckDBPyConnection) -> None:
    fed = json.loads((RAW_FEDERAL_DIR / "federal_oracles_summary.json").read_text(encoding="utf-8"))

    # National NPPES sanity (US NPPES has >8.0M total NPIs and >6.0M active)
    assert fed["nppes_national"]["total_npis"] >= 8_000_000
    assert fed["nppes_national"]["active_npis"] >= 6_000_000

    # Reconcile CMS Official Missing Digital Contact Info (Q3 2026 published = 4,034,057)
    official_mdc = fed["cms_missing_digital_contact_official"]["total_rows"]
    assert 3_500_000 <= official_mdc <= 4_500_000, f"Unexpected CMS Missing Digital Contact row count: {official_mdc}"

    # Reconcile PECOS PPEF national & state totals
    assert fed["pecos_national"]["ppef_unique_npis"] >= 1_500_000
    assert fed["pecos_national"]["order_referring_unique_npis"] >= 1_200_000

    # Reconcile FL warehouse federal_npi_truth against NPPES state count
    fl_truth_total = db.execute("SELECT COUNT(*) FROM federal_npi_truth").fetchone()[0]
    assert fl_truth_total >= fed["nppes_national"]["state_total_npis"] * 0.99

    # Reconcile OIG LEIE exclusions
    assert fed["oig_leie"]["active_excluded_unique_npis"] >= 5_000


# --- Gate 3: Canary Ground-Truth Suite (10 Payers + 25 NPIs) ---

def test_gate3_canary_ground_truth_suite(db: duckdb.DuckDBPyConnection) -> None:
    canary_path = CONFIG_DIR / "canary_records.json"
    assert canary_path.exists(), "config/canary_records.json missing"
    canaries = json.loads(canary_path.read_text(encoding="utf-8"))

    canary_payers = canaries["canary_payers"]
    canary_npis = canaries["canary_npis"]
    assert len(canary_payers) == 10, f"Expected 10 canary payers, got {len(canary_payers)}"
    assert len(canary_npis) == 25, f"Expected 25 canary NPIs, got {len(canary_npis)}"

    for cp in canary_payers:
        row = db.execute(
            "SELECT access_posture FROM payers WHERE payer_id = ?", [cp["payer_id"]]
        ).fetchone()
        assert row is not None, f"Canary payer {cp['payer_id']} missing"
        assert row[0] in cp["expected_postures"], (
            f"Canary payer {cp['payer_id']} posture={row[0]}, expected in {cp['expected_postures']}"
        )

    for cn in canary_npis:
        row = db.execute(
            "SELECT liveness_tier FROM federal_npi_truth WHERE npi = ?", [cn["npi"]]
        ).fetchone()
        assert row is not None, f"Canary NPI {cn['npi']} missing from federal_npi_truth"
        assert row[0] == cn["expected_liveness_tier"], (
            f"Canary NPI {cn['npi']} ({cn['category']}) tier={row[0]}, expected {cn['expected_liveness_tier']}"
        )


# --- Gate 4: External Literature & CMS Audit Triangulation ---

def test_gate4_cms_benchmark_triangulation() -> None:
    tri_path = AUDITS_DIR / "triangulation_report.json"
    assert tri_path.exists(), "triangulation_report.json missing"
    tri = json.loads(tri_path.read_text(encoding="utf-8"))

    counties = tri["measured_counties"]
    assert len(counties) == 2, f"Expected 2 contrasting counties, got {len(counties)}"
    for c in counties:
        assert c["unique_npis"] >= 50, f"Too few NPIs captured for {c['county_name']}: {c['unique_npis']}"
        assert c["multi_payer_npis"] >= 10, f"Too few multi-payer NPIs for {c['county_name']}"

    sc = tri["summary_comparison"]
    assert sc["normalizer_plausibility_pass"] is True, f"Plausibility check failed: {sc}"
    assert 5.0 <= sc["mean_any_discrepancy_pct"] <= 95.0


# --- Gate 5: 50-Record Stratified Manual Audit CSV & Web Dataset Exports ---

def test_gate5_stratified_audit_csv_and_exports() -> None:
    csv_path = AUDITS_DIR / "stratified_audit_sample_50.csv"
    assert csv_path.exists(), "stratified_audit_sample_50.csv missing"
    with csv_path.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 50, f"Expected exactly 50 stratified audit rows, got {len(rows)}"

    ids = set()
    strata = set()
    for r in rows:
        assert r["audit_id"] and r["identifier"] and r["classification"] and r["independent_verification_url_or_cmd"]
        ids.add((r["record_type"], r["identifier"]))
        strata.add(r["stratum"])
    assert len(ids) == 50, "Duplicate identifiers in stratified_audit_sample_50.csv"
    assert len(strata) >= 6, f"Expected >=6 distinct audit strata, got {strata}"

    # Verify compact web dataset & Parquet exports exist and are non-empty
    ds_path = WEB_DATA_DIR / "dataset.json"
    assert ds_path.exists() and ds_path.stat().st_size > 10_000
    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    assert ds["headline"]["total_payers_audited"] >= 100
    assert len(ds["payer_universe"]) >= 300
    assert len(ds["regulatory_deadlines"]["milestones"]) >= 3
    assert len(ds["epa_audit"]["workflows_catalog"]) == 6
    assert all("epa_depth" in p and len(p["epa_depth"]["workflows"]) == 6 for p in ds["payers"])
    for exp in ("payer_plannet_scorecard.parquet", "county_cross_payer_discordance.parquet"):
        assert (EXPORTS_DIR / exp).exists()
