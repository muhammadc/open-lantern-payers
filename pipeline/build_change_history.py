"""Build append-only longitudinal run snapshots and static web/data/history.json.

Produces:
  1. data/history/run_snapshots.jsonl  — canonical, idempotent per-day run archive
  2. web/data/history.json (+ .meta.json) — lazy-loaded payload for the #changes view
  3. web/data/exports/run_snapshots.jsonl — CC BY 4.0 downloadable run history export

Backfills existing Plan-Net-only dates from data/history/probe_timeseries.jsonl so the
Changes Over Time view has immediate longitudinal depth, while full-schema runs record
100-pt scores, ePA tiers, Availity/OnyxOS hub rosters, portal SHA-256 hashes, and
477-org universe aggregates.
"""

from __future__ import annotations

import json
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

from pipeline.common import (
    AUDITS_DIR,
    DATA_DIR,
    HISTORY_DIR,
    WEB_DATA_DIR,
    utc_now_iso,
    write_artifact_with_meta,
)

PROBE_TIMESERIES_PATH = HISTORY_DIR / "probe_timeseries.jsonl"
RUN_SNAPSHOTS_PATH = HISTORY_DIR / "run_snapshots.jsonl"
PORTAL_HASH_CACHE_PATH = AUDITS_DIR / "portal_hash_cache.json"
WEB_DATASET_PATH = WEB_DATA_DIR / "dataset.json"
WEB_HISTORY_PATH = WEB_DATA_DIR / "history.json"
WEB_EXPORTS_DIR = WEB_DATA_DIR / "exports"

POSTURE_RANK = {"A3": 4, "A2": 3, "A1": 2, "A0": 1, "U": 0}
EPA_TIER_RANK = {
    "fhir_documented": 3,
    "preview_documented": 2,
    "hub_announced": 1,
    "delegated_only": 0,
    "undisclosed": 0,
}


def _median_int(values: list[int | None]) -> int | None:
    clean = sorted(int(v) for v in values if v is not None)
    if not clean:
        return None
    return clean[len(clean) // 2]


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _save_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + ("\n" if rows else "")
    path.write_text(content, encoding="utf-8")


def _build_backfill_snapshots(ts_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build schema_version=1 Plan-Net-only snapshots from probe_timeseries.jsonl."""
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ts_rows:
        d = str(row.get("probe_date") or "").strip()
        if d:
            by_date[d].append(row)

    snapshots: dict[str, dict[str, Any]] = {}
    prev_count: int | None = None
    for run_id in sorted(by_date.keys()):
        rows = by_date[run_id]
        posture_counts = {"A3": 0, "A2": 0, "A1": 0, "A0": 0}
        lats: list[int | None] = []
        timestamps: list[str] = []
        payers: dict[str, dict[str, Any]] = {}
        for r in rows:
            pid = str(r["payer_id"])
            posture = str(r.get("access_posture") or "A0")
            posture_counts[posture] = posture_counts.get(posture, 0) + 1
            lats.append(r.get("metadata_latency_ms"))
            if r.get("probed_at_utc"):
                timestamps.append(str(r["probed_at_utc"]))
            payers[pid] = {
                "posture": posture,
                "http": r.get("metadata_http_status"),
                "smoke_http": r.get("smoke_http_status"),
                "lat": r.get("metadata_latency_ms"),
                "res": int(r.get("plannet_resources_declared") or 0),
                "pag": r.get("pagination_status"),
                "bulk": bool(r.get("bulk_publish_supported")),
            }

        note = None
        if prev_count is not None and len(payers) != prev_count:
            if prev_count == 40 and len(payers) == 100:
                note = "Expanded deep-audited cohort from 40 to 100 US health plans (87.8% of regulated lives)."
            else:
                note = f"Tracked deep-audited cohort changed from {prev_count} to {len(payers)} health plans."
        prev_count = len(payers)

        snapshots[run_id] = {
            "run_id": run_id,
            "snapshot_utc": max(timestamps) if timestamps else f"{run_id}T00:00:00Z",
            "schema_version": 1,
            "tracked_dimensions": ["plannet"],
            "methodology_note": note,
            "aggregates": {
                "deep_payers": len(payers),
                "posture": posture_counts,
                "open_plannet": posture_counts["A3"] + posture_counts["A2"],
                "median_latency_ms": _median_int(lats),
            },
            "payers": payers,
        }
    return snapshots


def build_current_snapshot(
    dataset: dict[str, Any],
    portal_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract a compact schema_version=2 snapshot from the current web/data/dataset.json."""
    snapshot_utc = str(dataset.get("generated_at_utc") or utc_now_iso())
    run_id = snapshot_utc[:10]
    portal_cache = portal_cache or {}

    deep_payers = dataset.get("payers") or []
    universe = dataset.get("payer_universe") or []
    uni_by_pid = {o["pid"]: o for o in universe if o.get("pid")}

    posture_counts = {"A3": 0, "A2": 0, "A1": 0, "A0": 0, "U": 0}
    lats: list[int | None] = []
    scores: list[int] = []
    fhir_docs = 0
    preview_docs = 0
    hub_ehr_signal = 0
    lives_active = 0
    payers_map: dict[str, dict[str, Any]] = {}

    for p in deep_payers:
        pid = str(p["payer_id"])
        posture = str(p.get("access_posture") or "A0")
        posture_counts[posture] = posture_counts.get(posture, 0) + 1
        lats.append(p.get("metadata_latency_ms"))

        epa_tier = str(((p.get("epa_depth") or {}).get("disclosure_tier")) or "undisclosed")
        if epa_tier == "fhir_documented":
            fhir_docs += 1
        elif epa_tier == "preview_documented":
            preview_docs += 1

        hubs = p.get("intermediary_hubs") or []
        av_pa = any(h.get("hub_id") == "availity" and h.get("prior_auth") for h in hubs)
        ox_pa = any(h.get("hub_id") == "onyx-safhir" and h.get("prior_auth") for h in hubs)
        ehr = bool(p.get("live_ehr_signal"))
        ea = bool(p.get("cms_early_adopter"))
        smart = bool(p.get("smart_config_valid"))

        has_external = av_pa or ox_pa or ehr or ea
        if epa_tier not in ("fhir_documented", "preview_documented") and has_external:
            hub_ehr_signal += 1

        enr = int(p.get("regulated_enrollment") or 0)
        if epa_tier in ("fhir_documented", "preview_documented") or has_external:
            lives_active += enr

        score_val = p.get("open_lantern_score")
        if score_val is None and pid in uni_by_pid:
            score_val = uni_by_pid[pid].get("score")
        score_int = int(score_val) if score_val is not None else 0
        scores.append(score_int)

        pc = portal_cache.get(pid) or {}
        text_sha = pc.get("text_sha256")
        matched_cats = ((pc.get("prescreen") or {}).get("matched_categories")) or []

        payers_map[pid] = {
            "org_id": p.get("org_id"),
            "score": score_int,
            "checks": p.get("scorecard_checks") or (uni_by_pid.get(pid, {}).get("checks")),
            "status": p.get("operational_status") or (uni_by_pid.get(pid, {}).get("status")),
            "epa": epa_tier,
            "posture": posture,
            "http": p.get("metadata_http_status"),
            "smoke_http": p.get("smoke_http_status"),
            "lat": p.get("metadata_latency_ms"),
            "res": int(p.get("plannet_resources_declared") or 0),
            "pag": p.get("pagination_status"),
            "bulk": bool(p.get("bulk_publish_supported")),
            "smart": smart,
            "av_pa": av_pa,
            "ox_pa": ox_pa,
            "ehr": ehr,
            "ea": ea,
            "portal_sha": str(text_sha)[:12] if text_sha else None,
            "portal_cats": matched_cats[:6] if matched_cats else [],
        }

    # Universe-wide hub rosters & aggregates
    availity_pa_orgs = sorted(o["id"] for o in universe if o.get("av_pa"))
    onyx_epa_orgs = sorted(o["id"] for o in universe if o.get("ox_pa"))
    hubs_list = (dataset.get("hubs_summary") or {}).get("hubs") or []
    av_hub = next((h for h in hubs_list if h.get("hub_id") == "availity"), {})
    ox_hub = next((h for h in hubs_list if h.get("hub_id") == "onyx-safhir"), {})
    av_sum = av_hub.get("summary") or {}
    ox_sum = ox_hub.get("summary") or {}
    uni_outer = dataset.get("universe_summary") or {}
    uni_sum = uni_outer.get("summary") or uni_outer
    uni_probes = uni_sum.get("live_probes") or {}

    mean_score = round(sum(scores) / len(scores), 1) if scores else 0.0

    return {
        "run_id": run_id,
        "snapshot_utc": snapshot_utc,
        "schema_version": 2,
        "tracked_dimensions": ["plannet", "score", "epa", "hubs", "portal_hash", "universe"],
        "methodology_note": None,
        "aggregates": {
            "deep_payers": len(payers_map),
            "universe_orgs": len(universe),
            "mean_score": mean_score,
            "fhir_docs": fhir_docs,
            "preview_docs": preview_docs,
            "hub_ehr_signal": hub_ehr_signal,
            "posture": posture_counts,
            "open_plannet": posture_counts["A3"] + posture_counts["A2"],
            "median_latency_ms": _median_int(lats),
            "availity_pa": int(av_sum.get("prior_auth_count") or av_hub.get("prior_auth_count") or len(availity_pa_orgs)),
            "onyx_epa": int(ox_sum.get("prior_auth_count") or ox_hub.get("prior_auth_count") or len(onyx_epa_orgs)),
            "sma_valid_fhir": int(
                uni_probes.get("sma_valid_capability_statements")
                or uni_probes.get("sma_valid_fhir_count")
                or 0
            ),
            "qhp_valid_json": int(
                uni_probes.get("qhp_mr_urls_valid_json")
                or uni_probes.get("qhp_valid_json_count")
                or 0
            ),
            "lives_with_active_signal": lives_active,
        },
        "hub_rosters": {
            "availity_pa": availity_pa_orgs,
            "onyx_epa": onyx_epa_orgs,
        },
        "payers": payers_map,
    }


def detect_flapping_payers(
    runs: list[dict[str, Any]],
    window: int = 6,
) -> dict[str, dict[str, Any]]:
    """Identify payers whose Plan-Net posture oscillated >= 2 times across recent runs."""
    recent = runs[-window:] if window > 0 else runs
    seq_by_payer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in recent:
        run_id = run["run_id"]
        for pid, rec in (run.get("payers") or {}).items():
            posture = rec.get("posture")
            if posture is not None:
                seq_by_payer[pid].append(
                    {
                        "run_id": run_id,
                        "posture": posture,
                        "http": rec.get("http"),
                    }
                )

    flapping: dict[str, dict[str, Any]] = {}
    for pid, seq in seq_by_payer.items():
        if len(seq) < 3:
            continue
        flips = 0
        for i in range(1, len(seq)):
            if seq[i]["posture"] != seq[i - 1]["posture"]:
                flips += 1
        # Flapping = at least 2 transitions in the recent window
        if flips >= 2:
            flapping[pid] = {
                "flips": flips,
                "sequence": seq,
            }
    return flapping


def compute_run_diff(
    run_a: dict[str, Any],
    run_b: dict[str, Any],
    flapping_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute structured same-cohort and cohort-shift diffs between two run snapshots."""
    flapping_map = flapping_map or {}
    payers_a = run_a.get("payers") or {}
    payers_b = run_b.get("payers") or {}
    dims_a = set(run_a.get("tracked_dimensions") or ["plannet"])
    dims_b = set(run_b.get("tracked_dimensions") or ["plannet"])
    shared_dims = dims_a & dims_b

    common_ids = sorted(set(payers_a.keys()) & set(payers_b.keys()))
    added_ids = sorted(set(payers_b.keys()) - set(payers_a.keys()))
    removed_ids = sorted(set(payers_a.keys()) - set(payers_b.keys()))

    events: list[dict[str, Any]] = []
    score_deltas: list[int] = []

    for pid in common_ids:
        a = payers_a[pid]
        b = payers_b[pid]
        is_flapping = pid in flapping_map

        # 1. Compliance Milestones (ePA tier, SMART, EHR, Early Adopter)
        if "epa" in shared_dims and a.get("epa") != b.get("epa"):
            ra = EPA_TIER_RANK.get(str(a.get("epa")), 0)
            rb = EPA_TIER_RANK.get(str(b.get("epa")), 0)
            events.append(
                {
                    "payer_id": pid,
                    "category": "compliance",
                    "kind": "epa_tier",
                    "direction": "up" if rb > ra else ("down" if rb < ra else "neutral"),
                    "before": a.get("epa"),
                    "after": b.get("epa"),
                    "flapping": False,
                }
            )
        if "score" in shared_dims:
            if a.get("smart") is not None and b.get("smart") is not None and bool(a.get("smart")) != bool(b.get("smart")):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "compliance",
                        "kind": "smart_config",
                        "direction": "up" if b.get("smart") else "down",
                        "before": bool(a.get("smart")),
                        "after": bool(b.get("smart")),
                        "flapping": False,
                    }
                )
            if a.get("ehr") is not None and b.get("ehr") is not None and bool(a.get("ehr")) != bool(b.get("ehr")):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "compliance",
                        "kind": "live_ehr",
                        "direction": "up" if b.get("ehr") else "down",
                        "before": bool(a.get("ehr")),
                        "after": bool(b.get("ehr")),
                        "flapping": False,
                    }
                )

        # 2. Hub Roster Moves (deep-audited payers)
        if "hubs" in shared_dims:
            for hub_key, label in (("av_pa", "availity_pa"), ("ox_pa", "onyx_epa")):
                if bool(a.get(hub_key)) != bool(b.get(hub_key)):
                    events.append(
                        {
                            "payer_id": pid,
                            "category": "hubs",
                            "kind": label,
                            "direction": "up" if b.get(hub_key) else "down",
                            "before": bool(a.get(hub_key)),
                            "after": bool(b.get(hub_key)),
                            "flapping": False,
                        }
                    )

        # 3. Score Movers
        if "score" in shared_dims and a.get("score") is not None and b.get("score") is not None:
            sa, sb = int(a["score"]), int(b["score"])
            score_deltas.append(sb - sa)
            if sa != sb:
                events.append(
                    {
                        "payer_id": pid,
                        "category": "score",
                        "kind": "readiness_score",
                        "direction": "up" if sb > sa else "down",
                        "before": sa,
                        "after": sb,
                        "delta": sb - sa,
                        "flapping": is_flapping,
                    }
                )

        # 4. Plan-Net Endpoint Telemetry
        if "plannet" in shared_dims:
            pa, pb = str(a.get("posture") or "A0"), str(b.get("posture") or "A0")
            if pa != pb:
                is_uncataloged_reclass = (
                    {pa, pb} == {"A0", "U"}
                    and a.get("http") is None
                    and b.get("http") is None
                )
                direction = (
                    "neutral"
                    if is_uncataloged_reclass
                    else ("up" if POSTURE_RANK.get(pb, 0) > POSTURE_RANK.get(pa, 0) else "down")
                )
                events.append(
                    {
                        "payer_id": pid,
                        "category": "endpoint",
                        "kind": "posture",
                        "direction": direction,
                        "before": pa,
                        "after": pb,
                        "http_before": a.get("http"),
                        "http_after": b.get("http"),
                        "res_before": a.get("res"),
                        "res_after": b.get("res"),
                        "flapping": is_flapping,
                    }
                )
            elif int(a.get("res") or 0) != int(b.get("res") or 0):
                ra_cnt, rb_cnt = int(a.get("res") or 0), int(b.get("res") or 0)
                events.append(
                    {
                        "payer_id": pid,
                        "category": "endpoint",
                        "kind": "plannet_resources",
                        "direction": "up" if rb_cnt > ra_cnt else "down",
                        "before": ra_cnt,
                        "after": rb_cnt,
                        "flapping": is_flapping,
                    }
                )

        # 5. Portal Text SHA-256 Diffs
        if "portal_hash" in shared_dims and a.get("portal_sha") and b.get("portal_sha"):
            if a["portal_sha"] != b["portal_sha"]:
                events.append(
                    {
                        "payer_id": pid,
                        "category": "portal",
                        "kind": "portal_sha",
                        "direction": "neutral",
                        "before": a["portal_sha"],
                        "after": b["portal_sha"],
                        "matched_cats": b.get("portal_cats") or [],
                        "flapping": False,
                    }
                )

    # Universe-level hub roster adds/removes (for non-deep-audited orgs too)
    if "hubs" in shared_dims and run_a.get("hub_rosters") and run_b.get("hub_rosters"):
        deep_oids_a = set(payers_a.keys()) | {
            str(r["org_id"]) for r in payers_a.values() if r.get("org_id")
        }
        deep_oids_b = set(payers_b.keys()) | {
            str(r["org_id"]) for r in payers_b.values() if r.get("org_id")
        }
        for hub_key in ("availity_pa", "onyx_epa"):
            set_a = set(run_a["hub_rosters"].get(hub_key) or [])
            set_b = set(run_b["hub_rosters"].get(hub_key) or [])
            for oid in sorted(set_b - set_a):
                if oid not in deep_oids_b:
                    events.append(
                        {
                            "org_id": oid,
                            "category": "hubs",
                            "kind": hub_key,
                            "direction": "up",
                            "before": False,
                            "after": True,
                            "flapping": False,
                        }
                    )
            for oid in sorted(set_a - set_b):
                if oid not in deep_oids_a:
                    events.append(
                        {
                            "org_id": oid,
                            "category": "hubs",
                            "kind": hub_key,
                            "direction": "down",
                            "before": True,
                            "after": False,
                            "flapping": False,
                        }
                    )

    compliance_cnt = sum(1 for e in events if e["category"] == "compliance")
    hub_cnt = sum(1 for e in events if e["category"] == "hubs")
    score_cnt = sum(1 for e in events if e["category"] == "score")
    endpoint_up = sum(1 for e in events if e["category"] == "endpoint" and e["direction"] == "up" and not e["flapping"])
    endpoint_down = sum(1 for e in events if e["category"] == "endpoint" and e["direction"] == "down" and not e["flapping"])
    flapping_cnt = sum(1 for e in events if e["flapping"])
    portal_cnt = sum(1 for e in events if e["category"] == "portal")
    high_signal_cnt = compliance_cnt + hub_cnt + endpoint_up + endpoint_down + portal_cnt

    return {
        "from_run": run_a["run_id"],
        "to_run": run_b["run_id"],
        "shared_dimensions": sorted(shared_dims),
        "common_payers": len(common_ids),
        "cohort_added": added_ids,
        "cohort_removed": removed_ids,
        "counts": {
            "total_events": len(events),
            "high_signal": high_signal_cnt,
            "compliance": compliance_cnt,
            "hubs": hub_cnt,
            "score": score_cnt,
            "endpoint_up": endpoint_up,
            "endpoint_down": endpoint_down,
            "flapping": flapping_cnt,
            "portal": portal_cnt,
        },
        "mean_score_delta": round(sum(score_deltas) / len(score_deltas), 2) if score_deltas else None,
        "events": events,
    }


def build_change_history(
    dataset: dict[str, Any] | None = None,
    *,
    ts_path: Path = PROBE_TIMESERIES_PATH,
    snapshots_path: Path = RUN_SNAPSHOTS_PATH,
    portal_cache_path: Path = PORTAL_HASH_CACHE_PATH,
    web_history_path: Path = WEB_HISTORY_PATH,
    exports_dir: Path = WEB_EXPORTS_DIR,
) -> dict[str, Any]:
    """Backfill + upsert run snapshots, write web/data/history.json, and return latest_changes badge."""
    if dataset is None:
        dataset = json.loads(WEB_DATASET_PATH.read_text(encoding="utf-8"))

    portal_cache: dict[str, Any] = {}
    if portal_cache_path.exists():
        portal_cache = json.loads(portal_cache_path.read_text(encoding="utf-8"))

    # 1. Load existing run snapshots (keyed by run_id)
    existing_by_id: dict[str, dict[str, Any]] = {
        str(r["run_id"]): r for r in _load_jsonl(snapshots_path) if r.get("run_id")
    }

    # 2. Backfill any missing dates from probe_timeseries.jsonl
    ts_rows = _load_jsonl(ts_path)
    backfilled = _build_backfill_snapshots(ts_rows)
    for rid, snap in backfilled.items():
        if rid not in existing_by_id:
            existing_by_id[rid] = snap
        elif snap.get("methodology_note") and not existing_by_id[rid].get("methodology_note"):
            existing_by_id[rid]["methodology_note"] = snap["methodology_note"]

    # 3. Upsert current full-schema snapshot from dataset.json
    current_snap = build_current_snapshot(dataset, portal_cache=portal_cache)
    cur_id = current_snap["run_id"]
    if cur_id in existing_by_id and existing_by_id[cur_id].get("methodology_note"):
        current_snap["methodology_note"] = existing_by_id[cur_id]["methodology_note"]
    existing_by_id[cur_id] = current_snap

    ordered_runs = [existing_by_id[k] for k in sorted(existing_by_id.keys())]
    _save_jsonl(snapshots_path, ordered_runs)

    # Copy downloadable JSONL to web/data/exports/
    exports_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(snapshots_path, exports_dir / "run_snapshots.jsonl")

    # 4. Compute flapping & consecutive run summary counts
    flapping_map = detect_flapping_payers(ordered_runs, window=6)
    run_summaries: list[dict[str, Any]] = []
    snapshots_payload: dict[str, dict[str, Any]] = {}

    for idx, run in enumerate(ordered_runs):
        diff_from_prev = (
            compute_run_diff(ordered_runs[idx - 1], run, flapping_map) if idx > 0 else None
        )
        run_summaries.append(
            {
                "run_id": run["run_id"],
                "snapshot_utc": run["snapshot_utc"],
                "schema_version": run.get("schema_version", 1),
                "tracked_dimensions": run.get("tracked_dimensions", ["plannet"]),
                "methodology_note": run.get("methodology_note"),
                "aggregates": run.get("aggregates", {}),
                "changes_from_prev": diff_from_prev["counts"] if diff_from_prev else None,
                "cohort_added_count": len(diff_from_prev["cohort_added"]) if diff_from_prev else 0,
                "cohort_removed_count": len(diff_from_prev["cohort_removed"]) if diff_from_prev else 0,
            }
        )
        snapshots_payload[run["run_id"]] = {
            "tracked_dimensions": run.get("tracked_dimensions", ["plannet"]),
            "hub_rosters": run.get("hub_rosters"),
            "payers": run.get("payers", {}),
        }

    latest_diff = (
        compute_run_diff(ordered_runs[-2], ordered_runs[-1], flapping_map)
        if len(ordered_runs) >= 2
        else None
    )

    latest_badge = {
        "total_runs": len(ordered_runs),
        "latest_run": ordered_runs[-1]["run_id"] if ordered_runs else None,
        "prev_run": ordered_runs[-2]["run_id"] if len(ordered_runs) >= 2 else None,
        "high_signal_count": latest_diff["counts"]["high_signal"] if latest_diff else 0,
        "total_changes": latest_diff["counts"]["total_events"] if latest_diff else 0,
        "flapping_count": len(flapping_map),
    }

    history_payload = {
        "generated_at_utc": utc_now_iso(),
        "total_runs": len(ordered_runs),
        "latest_summary": latest_badge,
        "flapping_payers": flapping_map,
        "runs": run_summaries,
        "snapshots": snapshots_payload,
    }

    write_artifact_with_meta(
        web_history_path,
        (json.dumps(history_payload, separators=(",", ":")) + "\n").encode("utf-8"),
        source_url="pipeline/build_change_history.py",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes="Longitudinal run snapshots & change history payload for #changes view",
    )
    print(
        f"[history] Wrote {web_history_path} ({web_history_path.stat().st_size / 1024:.1f} KB) · "
        f"{len(ordered_runs)} runs · {len(flapping_map)} flapping · "
        f"latest {latest_badge['prev_run']}->{latest_badge['latest_run']} "
        f"({latest_badge['total_changes']} events, {latest_badge['high_signal_count']} high-signal)"
    )
    return latest_badge


if __name__ == "__main__":
    build_change_history()
