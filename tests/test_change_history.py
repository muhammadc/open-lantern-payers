"""Unit and contract tests for longitudinal change history (pipeline/build_change_history.py)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.build_change_history import (
    WEB_DATASET_PATH,
    WEB_HISTORY_PATH,
    build_change_history,
    compute_run_diff,
    detect_flapping_payers,
)


def test_flapping_detection_identifies_oscillating_endpoints() -> None:
    runs = [
        {"run_id": "2026-12-05", "payers": {"flap-payer": {"posture": "A3", "http": 200}, "steady": {"posture": "A0", "http": 403}}},
        {"run_id": "2026-12-06", "payers": {"flap-payer": {"posture": "A0", "http": 403}, "steady": {"posture": "A0", "http": 403}}},
        {"run_id": "2026-12-07", "payers": {"flap-payer": {"posture": "A3", "http": 200}, "steady": {"posture": "A1", "http": 200}}},
    ]
    flapping = detect_flapping_payers(runs, window=6)
    assert "flap-payer" in flapping
    assert flapping["flap-payer"]["flips"] == 2
    assert "steady" not in flapping


def test_compute_run_diff_separates_same_cohort_and_cohort_expansion() -> None:
    run_a = {
        "run_id": "2026-12-08",
        "tracked_dimensions": ["plannet", "score", "epa", "hubs", "portal_hash"],
        "hub_rosters": {"availity_pa": ["org-1"], "onyx_epa": []},
        "payers": {
            "payer-a": {
                "score": 25,
                "epa": "undisclosed",
                "posture": "A0",
                "http": 403,
                "res": 0,
                "smart": False,
                "av_pa": False,
                "ox_pa": False,
                "ehr": False,
                "portal_sha": "aaaa1111",
                "portal_cats": [],
            }
        },
    }
    run_b = {
        "run_id": "2026-12-15",
        "tracked_dimensions": ["plannet", "score", "epa", "hubs", "portal_hash"],
        "hub_rosters": {"availity_pa": ["org-1", "org-2"], "onyx_epa": []},
        "payers": {
            "payer-a": {
                "score": 60,
                "epa": "fhir_documented",
                "posture": "A3",
                "http": 200,
                "res": 8,
                "smart": True,
                "av_pa": True,
                "ox_pa": False,
                "ehr": False,
                "portal_sha": "bbbb2222",
                "portal_cats": ["prior_auth_api"],
            },
            "payer-new": {
                "score": 10,
                "epa": "undisclosed",
                "posture": "A0",
                "http": None,
                "res": 0,
                "smart": False,
                "av_pa": False,
                "ox_pa": False,
                "ehr": False,
                "portal_sha": None,
                "portal_cats": [],
            },
        },
    }
    diff = compute_run_diff(run_a, run_b, flapping_map={})
    assert diff["common_payers"] == 1
    assert diff["cohort_added"] == ["payer-new"]
    assert diff["cohort_removed"] == []
    assert diff["mean_score_delta"] == 35.0
    kinds = {e["kind"] for e in diff["events"]}
    assert {"epa_tier", "smart_config", "availity_pa", "readiness_score", "posture", "portal_sha"} <= kinds
    # Universe-only hub add for org-2
    assert any(e.get("org_id") == "org-2" and e["kind"] == "availity_pa" for e in diff["events"])


def test_build_change_history_is_idempotent_on_same_day(tmp_path: Path) -> None:
    ts_path = tmp_path / "probe_timeseries.jsonl"
    ts_path.write_text(
        json.dumps({"probe_date": "2026-12-05", "probed_at_utc": "2026-12-05T10:00:00Z", "payer_id": "p1", "access_posture": "A0", "metadata_http_status": 403, "metadata_latency_ms": 100, "plannet_resources_declared": 0})
        + "\n",
        encoding="utf-8",
    )
    snapshots_path = tmp_path / "run_snapshots.jsonl"
    web_hist_path = tmp_path / "history.json"
    exports_dir = tmp_path / "exports"
    dataset = {
        "generated_at_utc": "2026-12-08T20:00:00Z",
        "payers": [
            {
                "payer_id": "p1",
                "access_posture": "A3",
                "metadata_http_status": 200,
                "metadata_latency_ms": 150,
                "plannet_resources_declared": 8,
                "open_lantern_score": 40,
                "epa_depth": {"disclosure_tier": "undisclosed"},
                "intermediary_hubs": [],
            }
        ],
        "payer_universe": [],
        "hubs_summary": {"hubs": []},
        "universe_summary": {"live_probes": {}},
    }

    b1 = build_change_history(
        dataset,
        ts_path=ts_path,
        snapshots_path=snapshots_path,
        portal_cache_path=tmp_path / "missing.json",
        web_history_path=web_hist_path,
        exports_dir=exports_dir,
    )
    b2 = build_change_history(
        dataset,
        ts_path=ts_path,
        snapshots_path=snapshots_path,
        portal_cache_path=tmp_path / "missing.json",
        web_history_path=web_hist_path,
        exports_dir=exports_dir,
    )
    assert b1["total_runs"] == 2
    assert b2["total_runs"] == 2
    assert len(snapshots_path.read_text(encoding="utf-8").splitlines()) == 2
    assert (exports_dir / "run_snapshots.jsonl").exists()


def test_live_web_history_contract() -> None:
    assert WEB_HISTORY_PATH.exists(), "Expected web/data/history.json to exist"
    hist = json.loads(WEB_HISTORY_PATH.read_text(encoding="utf-8"))
    ds = json.loads(WEB_DATASET_PATH.read_text(encoding="utf-8"))

    assert hist["total_runs"] >= 4
    assert len(hist["runs"]) == hist["total_runs"]
    assert "2026-12-06" in hist["snapshots"]
    run_06 = next(r for r in hist["runs"] if r["run_id"] == "2026-12-06")
    assert run_06["methodology_note"] and "100" in run_06["methodology_note"]
    assert "latest_changes" in ds
    assert ds["latest_changes"]["total_runs"] == hist["total_runs"]
