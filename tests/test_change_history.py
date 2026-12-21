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


# ---------------------------------------------------------------------------
# Signal-level diffs, v2 normalization, transient jitter, first_visible, digest
# ---------------------------------------------------------------------------

_SIG_DIMS = ["plannet", "score", "epa", "hubs", "portal_hash", "signals"]


def _sig_payer(**overrides):
    base = {
        "score": 30,
        "score_v2": 30,
        "epa": "undisclosed",
        "posture": "A3",
        "http": 200,
        "res": 8,
        "smart": False,
        "av_pa": False,
        "ox_pa": False,
        "ehr": False,
        "portal_sha": None,
        "portal_cats": [],
        "wf": {"crd": "undisclosed", "dtr": "undisclosed", "pas_submit": "undisclosed", "pas_updates_push": "undisclosed"},
        "portal_url": "https://dev.example.com/",
        "fhir_url": "https://fhir.example.com/plannet",
        "ev_url": None,
        "um_sha": None,
        "um_short": [],
        "pa_hubs": [],
    }
    base.update(overrides)
    return base


def _sig_run(run_id, payers, rubric="v2-45/25/15/15"):
    return {"run_id": run_id, "snapshot_utc": f"{run_id}T06:23:00Z", "rubric": rubric, "tracked_dimensions": _SIG_DIMS, "payers": payers}


def test_transient_timeout_with_unchanged_endpoint_is_suppressed() -> None:
    a = _sig_run("2026-12-14", {"p": _sig_payer()})
    b = _sig_run("2026-12-19", {"p": _sig_payer(posture="A0", http=None, res=0)})
    diff = compute_run_diff(a, b, {})
    posture = [e for e in diff["events"] if e["kind"] == "posture"]
    assert posture and posture[0]["transient"] is True and posture[0]["direction"] == "neutral"
    assert diff["counts"]["transient"] == 1
    assert diff["counts"]["reachability"] == 0
    assert diff["counts"]["endpoint_down"] == 0


def test_endpoint_url_change_is_not_treated_as_transient() -> None:
    a = _sig_run("2026-12-14", {"p": _sig_payer()})
    b = _sig_run("2026-12-19", {"p": _sig_payer(posture="A0", http=None, res=0, fhir_url="https://new.example.com/fhir")})
    diff = compute_run_diff(a, b, {})
    kinds = {e["kind"]: e for e in diff["events"]}
    assert "fhir_url" in kinds
    assert kinds["posture"]["transient"] is False and kinds["posture"]["direction"] == "down"
    assert diff["counts"]["reachability"] == 2


def test_v2_normalized_scores_ignore_rubric_rebalance() -> None:
    # Raw score shifted only because the rubric changed; v2 rescore of identical signals is equal.
    a = _sig_run("2026-12-14", {"p": _sig_payer(score=35, score_v2=40)}, rubric=None)
    b = _sig_run("2026-12-19", {"p": _sig_payer(score=40, score_v2=40)})
    diff = compute_run_diff(a, b, {})
    assert not [e for e in diff["events"] if e["kind"] == "readiness_score"]
    assert diff["mean_score_delta"] == 0.0

    # Without a v2 rescore on both sides and different rubrics, the shift is counted as methodology.
    a2 = _sig_run("2026-12-14", {"p": {k: v for k, v in _sig_payer(score=35).items() if k != "score_v2"}}, rubric=None)
    diff2 = compute_run_diff(a2, b, {})
    assert not [e for e in diff2["events"] if e["kind"] == "readiness_score"]
    assert diff2["counts"]["methodology_score_shifts"] == 1


def test_signal_events_are_grouped() -> None:
    wf_after = {"crd": "documented_ig", "dtr": "undisclosed", "pas_submit": "documented_ig", "pas_updates_push": "undisclosed"}
    a = _sig_run("2026-12-14", {"p": _sig_payer()})
    b = _sig_run(
        "2026-12-19",
        {
            "p": _sig_payer(
                epa="fhir_documented",
                wf=wf_after,
                ev_url="https://dev.example.com/pas-ig",
                portal_url="https://developer.example.com/",
                um_sha="abc123",
                um_short=["EviCore"],
                pa_hubs=["cohere"],
                score_v2=70,
            )
        },
    )
    diff = compute_run_diff(a, b, {})
    by_kind: dict[str, list[dict]] = {}
    for e in diff["events"]:
        by_kind.setdefault(e["kind"], []).append(e)
    assert {e["workflow"] for e in by_kind["epa_workflow"]} == {"crd", "pas_submit"}
    assert all(e["group"] == "epa_specs" and e["direction"] == "up" for e in by_kind["epa_workflow"])
    assert by_kind["spec_url"][0]["group"] == "epa_specs"
    assert by_kind["portal_url"][0]["group"] == "reachability"
    assert by_kind["delegated_um"][0]["group"] == "attribution"
    assert by_kind["hub_routing"][0]["hub_id"] == "cohere"
    assert by_kind["readiness_score"][0]["basis"] == "v2_normalized"


def test_first_visible_dates_and_on_or_before() -> None:
    from pipeline.build_change_history import compute_first_visible

    wf_crd = {"crd": "documented_ig", "dtr": "undisclosed", "pas_submit": "undisclosed", "pas_updates_push": "undisclosed"}
    runs = [
        _sig_run("2026-12-08", {"early": _sig_payer(epa="fhir_documented", wf=wf_crd), "late": _sig_payer()}),
        _sig_run("2026-12-13", {"early": _sig_payer(epa="fhir_documented", wf=wf_crd), "late": _sig_payer(), "joined": _sig_payer(epa="preview_documented")}),
        _sig_run("2026-12-19", {"early": _sig_payer(epa="fhir_documented", wf=wf_crd), "late": _sig_payer(epa="preview_documented", wf=wf_crd), "joined": _sig_payer(epa="preview_documented")}),
    ]
    fv = compute_first_visible(runs)
    assert fv["baseline_run"] == "2026-12-08"
    assert fv["payers"]["early"]["epa"] == "2026-12-08" and "epa" in fv["payers"]["early"]["on_or_before"]
    assert fv["payers"]["late"]["epa"] == "2026-12-19" and fv["payers"]["late"]["crd"] == "2026-12-19"
    assert fv["payers"]["late"]["on_or_before"] == []
    # Payer that entered the cohort already disclosing: date is a ceiling, not a first sighting.
    assert fv["payers"]["joined"]["on_or_before"] == ["epa"]


def test_digest_zero_epa_movement_reports_empirical_summary() -> None:
    from pipeline.build_change_history import build_changes_digest

    a = _sig_run("2026-12-19", {"p": _sig_payer()})
    b = _sig_run("2026-12-21", {"p": _sig_payer(posture="A0", http=504, res=0)})
    dataset = {
        "payers": [{"payer_id": "p", "display_name": "Plan P", "epa_depth": {"disclosure_tier": "undisclosed"}}],
        "payer_universe": [],
        "headline": {"posture_counts": {"A3": 0, "A2": 0, "A1": 0}},
        "hubs_summary": {"hubs": [{"hub_id": "availity"}], "partner_gated_intermediaries": [{}, {}]},
    }
    digest = build_changes_digest([a, b], dataset, {}, corrections=[], changelog=[])
    latest = digest["latest"]
    assert latest["epa_posture_changed_count"] == 0
    assert latest["groups"]["epa_specs"] == []
    assert latest["groups"]["reachability"] == []  # 504 with unchanged endpoint is transient
    assert latest["suppressed"]["transient"] == 1
    assert digest["pulse"]["hubs_tracked"] == 3
    assert {t["tier"] for t in digest["pulse"]["tier_totals"]} >= {"fhir_documented", "undisclosed"}


def test_live_history_carries_changes_digest_and_first_visible() -> None:
    history = json.loads(WEB_HISTORY_PATH.read_text(encoding="utf-8"))
    digest = history["changes_digest"]
    assert digest["pulse"]["regulated_orgs"] >= 350
    assert digest["pulse"]["latest_run"] == history["runs"][-1]["run_id"]
    assert set(digest["latest"]["groups"]) == {"epa_specs", "reachability", "attribution"}
    assert history["first_visible"]["baseline_run"]
    assert digest.get("series") and len(digest["series"]) == history["total_runs"]


def test_posture_probe_detail_never_emits_identical_http_pair() -> None:
    from pipeline.build_change_history import describe_event

    # Sentara-style: /metadata stayed 404 while search smoke test flipped 200 -> 500
    ev_smoke = {
        "kind": "posture",
        "before": "A2",
        "after": "A0",
        "http_before": 404,
        "http_after": 404,
        "smoke_before": 200,
        "smoke_after": 500,
        "res_before": 4,
        "res_after": 0,
    }
    txt = describe_event(ev_smoke)
    assert "404 → 404" not in txt
    assert "search smoke test HTTP 200 → 500" in txt

    # BCBS-MI-style: /metadata stayed 200 while search smoke test gained HTTP 200
    ev_up = {
        "kind": "posture",
        "before": "A1",
        "after": "A3",
        "http_before": 200,
        "http_after": 200,
        "smoke_before": None,
        "smoke_after": 200,
        "res_before": 8,
        "res_after": 8,
    }
    txt_up = describe_event(ev_up)
    assert "200 → 200" not in txt_up
    assert "search smoke test HTTP 200" in txt_up


def test_digest_attaches_zero_delta_score_and_sorts_milestones_desc() -> None:
    from pipeline.build_change_history import build_changes_digest

    wf_crd = {"crd": "coming_soon", "dtr": "undisclosed", "pas_submit": "undisclosed", "pas_updates_push": "undisclosed"}
    a = _sig_run(
        "2026-12-08",
        {
            "early": _sig_payer(epa="fhir_documented", wf=wf_crd, score_v2=50),
            "late": _sig_payer(epa="undisclosed", av_pa=True, score_v2=12),
        },
    )
    b = _sig_run(
        "2026-12-19",
        {
            "early": _sig_payer(epa="fhir_documented", wf=wf_crd, score_v2=50),
            "late": _sig_payer(epa="preview_documented", wf=wf_crd, av_pa=True, ox_pa=True, score_v2=12),
        },
    )
    dataset = {
        "payers": [
            {"payer_id": "early", "display_name": "Early Plan", "epa_depth": {"disclosure_tier": "fhir_documented"}},
            {"payer_id": "late", "display_name": "Late Plan", "epa_depth": {"disclosure_tier": "preview_documented"}},
        ],
        "payer_universe": [],
        "headline": {"posture_counts": {"A3": 2, "A2": 0, "A1": 0}},
        "hubs_summary": {"hubs": [], "partner_gated_intermediaries": []},
    }
    digest = build_changes_digest([a, b], dataset, {}, corrections=[], changelog=[])
    attr_row = next(r for r in digest["latest"]["groups"]["attribution"] if r["slug"] == "late")
    # Signal added without score change still carries explicit score_before == score_after
    assert attr_row["score_before"] == 12 and attr_row["score_after"] == 12
    fv_rows = digest["first_visible"]["payers"]
    assert fv_rows[0]["slug"] == "late" and fv_rows[0]["has_post_baseline"] is True
    assert fv_rows[0]["current_tier"] == "preview_documented"
    assert fv_rows[1]["slug"] == "early" and fv_rows[1]["has_post_baseline"] is False

