"""Build append-only longitudinal run snapshots and static web/data/history.json.

Produces:
  1. data/history/run_snapshots.jsonl  — canonical, idempotent per-day run archive
  2. web/data/history.json (+ .meta.json) — lazy-loaded payload for the #changes view
     and the prerendered /changes/ page (`changes_digest`)
  3. web/data/exports/run_snapshots.jsonl — CC BY 4.0 downloadable run history export

Backfills existing Plan-Net-only dates from data/history/probe_timeseries.jsonl so the
Changes Over Time view has immediate longitudinal depth, while full-schema runs record
100-pt scores, ePA tiers, Availity/OnyxOS hub rosters, portal SHA-256 hashes, and
477-org universe aggregates.

Noise-free field/signal-level diffing (schema_version >= 2 with the `signals` dimension):
  * Da Vinci workflow states (`crd`, `dtr`, `pas_submit`, `pas_updates_push`), developer
    portal URL, Plan-Net FHIR base URL, evidence/spec URL, delegated UM carve-outs and
    PA hub routing are compared per payer.
  * Every snapshot carries `score_v2`, a rescore of the payer record under the CURRENT
    v2 (45/25/15/15) rubric, so v1 -> v2 formula shifts never appear as payer movement.
    Raw historical scores are only compared when both runs share the same rubric.
  * Endpoint posture flips caused by a transient no-response (timeout / connect error /
    5xx / 429) while the configured FHIR base URL is unchanged are flagged `transient`
    and excluded from the "What Moved" groups.
  * `first_visible` records the first archived snapshot in which each payer's public
    ePA signal (tier and per-workflow) became visible; it is recomputed from the
    persistent archive on every run, so it never moves forward.

This module is strictly offline: it reads only local snapshot/archive files.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

from pipeline.common import (
    AUDITS_DIR,
    CONFIG_DIR,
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
VERIFIED_CORRECTIONS_PATH = CONFIG_DIR / "verified_corrections.json"
METHODOLOGY_CHANGELOG_PATH = CONFIG_DIR / "methodology_changelog.json"

from pipeline.domain import EPA_TIER_RANK, POSTURE_RANK, score_org

# Rubric identifier stamped on every newly captured snapshot. Raw `score` values are only
# diffed between runs that share this identifier; otherwise the v2 rescore (`score_v2`) is used.
RUBRIC_VERSION = "v2-45/25/15/15"

SIGNAL_WORKFLOW_KEYS: tuple[str, ...] = ("crd", "dtr", "pas_submit", "pas_updates_push")
WORKFLOW_LABELS: dict[str, str] = {
    "crd": "CRD",
    "dtr": "DTR",
    "pas_submit": "PAS Submit",
    "pas_updates_push": "PAS Subscription",
}
WORKFLOW_VALUE_RANK: dict[str, int] = {
    "documented_ig": 5,
    "documented_auth_gated": 4,
    "preview_hub": 3,
    "inquire_only": 2,
    "coming_soon": 1,
    "partial_deferred": 1,
    "undisclosed": 0,
}
WORKFLOW_VALUE_LABELS: dict[str, str] = {
    "documented_ig": "Public IG spec",
    "documented_auth_gated": "Auth-gated spec",
    "preview_hub": "Preview / hub",
    "inquire_only": "$inquire only",
    "coming_soon": "Coming soon",
    "partial_deferred": "Partial / deferred",
    "undisclosed": "Undisclosed",
}
PUBLIC_EPA_TIERS = frozenset({"fhir_documented", "preview_documented"})
EPA_TIER_LABELS: dict[str, str] = {
    "fhir_documented": "Public FHIR ePA specs",
    "preview_documented": "Portal FHIR ePA preview",
    "hub_announced": "Hub / EHR / early adopter",
    "delegated_only": "Delegated UM only",
    "undisclosed": "ePA specs undisclosed",
}
POSTURE_LABELS: dict[str, str] = {
    "A3": "Open FHIR (A3)",
    "A2": "Open FHIR (A2)",
    "A1": "Metadata only (A1)",
    "A0": "Gated / unavailable (A0)",
    "U": "Not cataloged (U)",
}
HUB_LABELS: dict[str, str] = {
    "availity": "Availity PA hub",
    "availity_pa": "Availity PA hub",
    "onyx-safhir": "OnyxOS ePA hub",
    "onyx_epa": "OnyxOS ePA hub",
}
# HTTP outcomes treated as transient no-response jitter (None/0 = timeout or connect error)
TRANSIENT_HTTP = frozenset({None, 0, 408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})

# Event kinds mapped to the three public "What Moved" groups on /changes/
GROUP_EPA_SPECS = "epa_specs"
GROUP_REACHABILITY = "reachability"
GROUP_ATTRIBUTION = "attribution"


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


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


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


def hubs_tracked_count(dataset: dict[str, Any]) -> int:
    """Live-scraped PA hubs (Availity, OnyxOS) + partner-gated clearinghouses / multi-payer hubs."""
    hs = dataset.get("hubs_summary") or {}
    return len(hs.get("hubs") or []) + len(hs.get("partner_gated_intermediaries") or [])


def _pa_hub_ids(p: dict[str, Any]) -> list[str]:
    return sorted(
        {
            str(h.get("hub_id"))
            for h in (p.get("intermediary_hubs") or [])
            if h.get("hub_id") and h.get("prior_auth")
        }
    )


def rescore_payer_v2(p: dict[str, Any]) -> tuple[int, list[int]]:
    """Rescore a deep-audited payer record under the CURRENT v2 rubric (config/domain_schema.json).

    Uses only fields that exist in every archived web/data/dataset.json (workflows, caveats,
    posture, portal URL, delegated UM text, hub/EHR/early-adopter signals) so historical and
    current snapshots are scored by the identical formula. Universe-only probe signals (SMA,
    QHP) are intentionally excluded because deep payers are scored on Plan-Net posture.
    """
    hub_ids = set(_pa_hub_ids(p))
    org_like = {
        "live_ehr_signal": p.get("live_ehr_signal"),
        "availity_prior_auth": "availity" in hub_ids,
        "onyx_prior_auth": bool(hub_ids & {"onyx-safhir", "onyx", "onyxos", "safhir"}),
        "cms_early_adopter": bool(p.get("cms_early_adopter")),
    }
    try:
        sc = score_org(org_like, p, None)
    except Exception:  # pragma: no cover - defensive against malformed archive rows
        return 0, [0, 0, 0, 0]
    subs = [
        int(sc["score_epa_specs"]),
        int(sc["score_hub_ehr"]),
        int(sc["score_fhir_baseline"]),
        int(sc["score_dev_portal"]),
    ]
    return int(sc["score"]), subs


def is_no_response(http_status: Any) -> bool:
    """True when an HTTP outcome reflects transient no-response jitter (timeout/connect/5xx/429)."""
    if http_status is None:
        return True
    try:
        return int(http_status) in TRANSIENT_HTTP
    except (TypeError, ValueError):
        return True


def extract_payer_signals(p: dict[str, Any]) -> dict[str, Any]:
    """Extract field/signal-level change-tracking attributes from a deep-audited payer record."""
    epa = p.get("epa_depth") or {}
    wf = epa.get("workflows") or {}
    um_txt = str(epa.get("delegated_um_carveouts") or "").strip()
    score_v2, sub_v2 = rescore_payer_v2(p)
    return {
        "wf": {k: str(wf.get(k) or "undisclosed") for k in SIGNAL_WORKFLOW_KEYS},
        "portal_url": p.get("developer_portal_url") or None,
        "fhir_url": p.get("plannet_base_url") or None,
        "ev_url": epa.get("evidence_url") or None,
        "um_sha": hashlib.sha256(um_txt.encode("utf-8")).hexdigest()[:10] if um_txt else None,
        "um_short": [str(x) for x in (epa.get("delegated_um_short") or []) if x][:4],
        "pa_hubs": _pa_hub_ids(p),
        "score_v2": score_v2,
        "sub_v2": sub_v2,
    }


def build_current_snapshot(
    dataset: dict[str, Any],
    portal_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract a compact schema_version=2 snapshot from the current web/data/dataset.json."""
    snapshot_utc = str(
        dataset.get("telemetry_snapshot_utc") or dataset.get("generated_at_utc") or utc_now_iso()
    )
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

        rec = {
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
        rec.update(extract_payer_signals(p))
        payers_map[pid] = rec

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
        "rubric": RUBRIC_VERSION,
        "tracked_dimensions": ["plannet", "score", "epa", "hubs", "portal_hash", "universe", "signals"],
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
            "hubs_tracked": hubs_tracked_count(dataset),
        },
        "hub_rosters": {
            "availity_pa": availity_pa_orgs,
            "onyx_epa": onyx_epa_orgs,
        },
        "payers": payers_map,
    }


def enrich_snapshot_with_signals(
    snapshot: dict[str, Any],
    dataset: dict[str, Any],
    *,
    source_label: str,
) -> int:
    """Backfill `signals` fields (+ v2 rescore) into an archived snapshot from an archived dataset.

    Used by scripts/backfill_change_signals.py to enrich pre-`signals` runs from the local git
    archive of web/data/dataset.json. Returns the number of payers enriched.
    """
    by_pid = {str(p.get("payer_id")): p for p in (dataset.get("payers") or []) if p.get("payer_id")}
    enriched = 0
    for pid, rec in (snapshot.get("payers") or {}).items():
        src = by_pid.get(pid)
        if not src:
            continue
        rec.update(extract_payer_signals(src))
        enriched += 1
    if enriched:
        dims = list(snapshot.get("tracked_dimensions") or ["plannet"])
        if "signals" not in dims:
            dims.append("signals")
        snapshot["tracked_dimensions"] = dims
        snapshot["signals_source"] = source_label
        n_hubs = hubs_tracked_count(dataset)
        if n_hubs:
            snapshot.setdefault("aggregates", {})["hubs_tracked"] = n_hubs
    return enriched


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


def _rank_dir(before_rank: int, after_rank: int) -> str:
    return "up" if after_rank > before_rank else ("down" if after_rank < before_rank else "neutral")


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
    same_rubric = run_a.get("rubric") == run_b.get("rubric")

    common_ids = sorted(set(payers_a.keys()) & set(payers_b.keys()))
    added_ids = sorted(set(payers_b.keys()) - set(payers_a.keys()))
    removed_ids = sorted(set(payers_a.keys()) - set(payers_b.keys()))

    events: list[dict[str, Any]] = []
    score_deltas: list[int] = []
    methodology_score_shifts = 0

    for pid in common_ids:
        a = payers_a[pid]
        b = payers_b[pid]
        is_flapping = pid in flapping_map
        has_signals = "signals" in shared_dims and isinstance(a.get("wf"), dict) and isinstance(b.get("wf"), dict)

        # 1. Compliance Milestones (ePA tier, SMART, EHR, Early Adopter)
        if "epa" in shared_dims and a.get("epa") != b.get("epa"):
            ra = EPA_TIER_RANK.get(str(a.get("epa")), 0)
            rb = EPA_TIER_RANK.get(str(b.get("epa")), 0)
            events.append(
                {
                    "payer_id": pid,
                    "category": "compliance",
                    "group": GROUP_EPA_SPECS,
                    "kind": "epa_tier",
                    "direction": _rank_dir(ra, rb),
                    "before": a.get("epa"),
                    "after": b.get("epa"),
                    "flapping": False,
                }
            )
        if has_signals:
            wa, wb = a["wf"], b["wf"]
            for wf_key in SIGNAL_WORKFLOW_KEYS:
                va = str(wa.get(wf_key) or "undisclosed")
                vb = str(wb.get(wf_key) or "undisclosed")
                if va != vb:
                    events.append(
                        {
                            "payer_id": pid,
                            "category": "compliance",
                            "group": GROUP_EPA_SPECS,
                            "kind": "epa_workflow",
                            "workflow": wf_key,
                            "direction": _rank_dir(WORKFLOW_VALUE_RANK.get(va, 0), WORKFLOW_VALUE_RANK.get(vb, 0)),
                            "before": va,
                            "after": vb,
                            "flapping": False,
                        }
                    )
            public_either = a.get("epa") in PUBLIC_EPA_TIERS or b.get("epa") in PUBLIC_EPA_TIERS
            if public_either and (a.get("ev_url") or None) != (b.get("ev_url") or None):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "compliance",
                        "group": GROUP_EPA_SPECS,
                        "kind": "spec_url",
                        "direction": "neutral",
                        "before": a.get("ev_url"),
                        "after": b.get("ev_url"),
                        "flapping": False,
                    }
                )
        if "score" in shared_dims:
            if a.get("smart") is not None and b.get("smart") is not None and bool(a.get("smart")) != bool(b.get("smart")):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "compliance",
                        "group": GROUP_REACHABILITY,
                        "kind": "smart_config",
                        "direction": "up" if b.get("smart") else "down",
                        "before": bool(a.get("smart")),
                        "after": bool(b.get("smart")),
                        "fhir_url": b.get("fhir_url") or a.get("fhir_url"),
                        "flapping": False,
                    }
                )
            if a.get("ehr") is not None and b.get("ehr") is not None and bool(a.get("ehr")) != bool(b.get("ehr")):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "compliance",
                        "group": GROUP_ATTRIBUTION,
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
                            "group": GROUP_ATTRIBUTION,
                            "kind": label,
                            "direction": "up" if b.get(hub_key) else "down",
                            "before": bool(a.get(hub_key)),
                            "after": bool(b.get(hub_key)),
                            "flapping": False,
                        }
                    )
        if has_signals:
            # Other (non-Availity / non-OnyxOS) PA hub routing, e.g. Cohere, Infinitus, vendor hubs
            hubs_a = set(a.get("pa_hubs") or []) - {"availity", "onyx-safhir"}
            hubs_b = set(b.get("pa_hubs") or []) - {"availity", "onyx-safhir"}
            for hub_id in sorted(hubs_b - hubs_a):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "hubs",
                        "group": GROUP_ATTRIBUTION,
                        "kind": "hub_routing",
                        "hub_id": hub_id,
                        "direction": "up",
                        "before": False,
                        "after": True,
                        "flapping": False,
                    }
                )
            for hub_id in sorted(hubs_a - hubs_b):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "hubs",
                        "group": GROUP_ATTRIBUTION,
                        "kind": "hub_routing",
                        "hub_id": hub_id,
                        "direction": "down",
                        "before": True,
                        "after": False,
                        "flapping": False,
                    }
                )
            if (a.get("um_sha") or None) != (b.get("um_sha") or None):
                events.append(
                    {
                        "payer_id": pid,
                        "category": "hubs",
                        "group": GROUP_ATTRIBUTION,
                        "kind": "delegated_um",
                        "direction": "neutral",
                        "before": list(a.get("um_short") or []),
                        "after": list(b.get("um_short") or []),
                        "flapping": False,
                    }
                )

        # 3. Score Movers — v2-normalized whenever both runs carry a v2 rescore, so rubric
        #    rebalances (v1 -> v2) never masquerade as payer movement.
        if "score" in shared_dims:
            sa = sb = None
            basis = None
            if a.get("score_v2") is not None and b.get("score_v2") is not None:
                sa, sb, basis = int(a["score_v2"]), int(b["score_v2"]), "v2_normalized"
            elif same_rubric and a.get("score") is not None and b.get("score") is not None:
                sa, sb, basis = int(a["score"]), int(b["score"]), "raw_same_rubric"
            elif a.get("score") is not None and b.get("score") is not None and int(a["score"]) != int(b["score"]):
                methodology_score_shifts += 1
            if sa is not None and sb is not None:
                score_deltas.append(sb - sa)
                if sa != sb:
                    events.append(
                        {
                            "payer_id": pid,
                            "category": "score",
                            "group": None,
                            "kind": "readiness_score",
                            "direction": "up" if sb > sa else "down",
                            "before": sa,
                            "after": sb,
                            "delta": sb - sa,
                            "basis": basis,
                            "flapping": is_flapping,
                        }
                    )

        # 4. Plan-Net Endpoint Telemetry
        url_a = a.get("fhir_url") if has_signals else None
        url_b = b.get("fhir_url") if has_signals else None
        endpoint_config_changed = has_signals and (url_a or None) != (url_b or None)
        if endpoint_config_changed:
            events.append(
                {
                    "payer_id": pid,
                    "category": "endpoint",
                    "group": GROUP_REACHABILITY,
                    "kind": "fhir_url",
                    "direction": "up" if (url_b and not url_a) else ("down" if (url_a and not url_b) else "neutral"),
                    "before": url_a,
                    "after": url_b,
                    "flapping": False,
                }
            )
        if has_signals and (a.get("portal_url") or None) != (b.get("portal_url") or None):
            events.append(
                {
                    "payer_id": pid,
                    "category": "endpoint",
                    "group": GROUP_REACHABILITY,
                    "kind": "portal_url",
                    "direction": "neutral",
                    "before": a.get("portal_url"),
                    "after": b.get("portal_url"),
                    "flapping": False,
                }
            )
        if "plannet" in shared_dims:
            pa, pb = str(a.get("posture") or "A0"), str(b.get("posture") or "A0")
            if pa != pb:
                is_uncataloged_reclass = (
                    {pa, pb} == {"A0", "U"}
                    and a.get("http") is None
                    and b.get("http") is None
                )
                # Transient single-run jitter: unchanged endpoint configuration + no-response
                # (timeout / connect error / 5xx / 429) on either side of the transition.
                is_transient = (
                    not is_uncataloged_reclass
                    and not endpoint_config_changed
                    and (is_no_response(a.get("http")) or is_no_response(b.get("http")))
                )
                direction = (
                    "neutral"
                    if (is_uncataloged_reclass or is_transient)
                    else ("up" if POSTURE_RANK.get(pb, 0) > POSTURE_RANK.get(pa, 0) else "down")
                )
                events.append(
                    {
                        "payer_id": pid,
                        "category": "endpoint",
                        "group": GROUP_REACHABILITY,
                        "kind": "posture",
                        "direction": direction,
                        "before": pa,
                        "after": pb,
                        "http_before": a.get("http"),
                        "http_after": b.get("http"),
                        "smoke_before": a.get("smoke_http"),
                        "smoke_after": b.get("smoke_http"),
                        "smart_before": a.get("smart"),
                        "smart_after": b.get("smart"),
                        "res_before": a.get("res"),
                        "res_after": b.get("res"),
                        "fhir_url": b.get("fhir_url") or a.get("fhir_url"),
                        "flapping": is_flapping,
                        "transient": is_transient,
                        "reclassified": is_uncataloged_reclass,
                    }
                )
            elif int(a.get("res") or 0) != int(b.get("res") or 0):
                ra_cnt, rb_cnt = int(a.get("res") or 0), int(b.get("res") or 0)
                events.append(
                    {
                        "payer_id": pid,
                        "category": "endpoint",
                        "group": GROUP_REACHABILITY,
                        "kind": "plannet_resources",
                        "direction": "up" if rb_cnt > ra_cnt else "down",
                        "before": ra_cnt,
                        "after": rb_cnt,
                        "fhir_url": b.get("fhir_url") or a.get("fhir_url"),
                        "flapping": is_flapping,
                        "transient": is_no_response(a.get("http")) or is_no_response(b.get("http")),
                    }
                )

        # 5. Portal Text SHA-256 Diffs (content revision telemetry; not a "What Moved" group)
        if "portal_hash" in shared_dims and a.get("portal_sha") and b.get("portal_sha"):
            if a["portal_sha"] != b["portal_sha"]:
                events.append(
                    {
                        "payer_id": pid,
                        "category": "portal",
                        "group": None,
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
                            "group": GROUP_ATTRIBUTION,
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
                            "group": GROUP_ATTRIBUTION,
                            "kind": hub_key,
                            "direction": "down",
                            "before": True,
                            "after": False,
                            "flapping": False,
                        }
                    )

    def _visible(e: dict[str, Any]) -> bool:
        return not e.get("transient") and not e.get("reclassified")

    compliance_cnt = sum(1 for e in events if e["category"] == "compliance")
    hub_cnt = sum(1 for e in events if e["category"] == "hubs")
    score_cnt = sum(1 for e in events if e["category"] == "score")
    endpoint_up = sum(
        1 for e in events if e["category"] == "endpoint" and e["direction"] == "up" and not e["flapping"] and _visible(e)
    )
    endpoint_down = sum(
        1 for e in events if e["category"] == "endpoint" and e["direction"] == "down" and not e["flapping"] and _visible(e)
    )
    flapping_cnt = sum(1 for e in events if e["flapping"])
    transient_cnt = sum(1 for e in events if e.get("transient"))
    portal_cnt = sum(1 for e in events if e["category"] == "portal")
    high_signal_cnt = compliance_cnt + hub_cnt + endpoint_up + endpoint_down + portal_cnt
    group_counts = {
        g: sum(1 for e in events if e.get("group") == g and not e["flapping"] and _visible(e))
        for g in (GROUP_EPA_SPECS, GROUP_REACHABILITY, GROUP_ATTRIBUTION)
    }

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
            "transient": transient_cnt,
            "portal": portal_cnt,
            "methodology_score_shifts": methodology_score_shifts,
            **group_counts,
        },
        "mean_score_delta": round(sum(score_deltas) / len(score_deltas), 2) if score_deltas else None,
        "events": events,
    }


def compute_first_visible(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Return persistent first-visible dates for public ePA signals derived from the run archive.

    For each payer: `epa` = first run with a public tier (fhir_documented / preview_documented),
    plus one key per Da Vinci workflow = first run where that workflow was not 'undisclosed'.
    Signals already visible in a payer's first observed ePA-tracked run (the archive baseline, or
    the run where the payer joined the deep-audit cohort) are flagged `on_or_before` because the
    archive cannot prove an earlier date.
    """
    epa_runs = [r for r in runs if "epa" in (r.get("tracked_dimensions") or [])]
    baseline = epa_runs[0]["run_id"] if epa_runs else None
    out: dict[str, dict[str, Any]] = {}
    first_seen: dict[str, str] = {}
    for run in epa_runs:
        rid = run["run_id"]
        for pid, rec in (run.get("payers") or {}).items():
            first_seen.setdefault(pid, rid)
            entry = out.setdefault(pid, {})
            if rec.get("epa") in PUBLIC_EPA_TIERS and "epa" not in entry:
                entry["epa"] = rid
            wf = rec.get("wf") if isinstance(rec.get("wf"), dict) else {}
            for wf_key in SIGNAL_WORKFLOW_KEYS:
                if str(wf.get(wf_key) or "undisclosed") != "undisclosed" and wf_key not in entry:
                    entry[wf_key] = rid
    payers = {pid: v for pid, v in out.items() if v}
    for pid, v in payers.items():
        seen = first_seen.get(pid)
        v["on_or_before"] = sorted(k for k, d in v.items() if d == seen)
    return {"baseline_run": baseline, "payers": payers}


def _load_corrections(path: Path = VERIFIED_CORRECTIONS_PATH) -> list[dict[str, Any]]:
    doc = _load_json(path, {})
    rows = doc.get("corrections") if isinstance(doc, dict) else None
    return [r for r in (rows or []) if isinstance(r, dict) and r.get("verified_utc") and r.get("payer_id")]


def _load_changelog(path: Path = METHODOLOGY_CHANGELOG_PATH) -> list[dict[str, Any]]:
    doc = _load_json(path, {})
    rows = doc.get("entries") if isinstance(doc, dict) else None
    clean = [r for r in (rows or []) if isinstance(r, dict) and r.get("date") and r.get("title")]
    return sorted(clean, key=lambda r: (str(r["date"]), str(r.get("id") or "")), reverse=True)


def _short_url(u: Any) -> str:
    s = str(u or "").strip()
    for prefix in ("https://", "http://"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s.rstrip("/") or "—"


def _endpoint_host(u: Any) -> str | None:
    s = str(u or "").strip()
    if not s:
        return None
    if "://" in s:
        s = s.split("://", 1)[1]
    host = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].strip()
    return host or None


def _fmt_http_val(v: Any) -> str:
    return str(v) if v is not None else "no response"


def _posture_probe_detail(e: dict[str, Any]) -> str:
    """Explain the probe stage that actually changed — never emit 'HTTP 404 → 404'."""
    hb, ha = e.get("http_before"), e.get("http_after")
    sb, sa = e.get("smoke_before"), e.get("smoke_after")
    rb, ra = e.get("res_before"), e.get("res_after")
    smb, sma = e.get("smart_before"), e.get("smart_after")

    parts: list[str] = []
    if hb != ha:
        parts.append(f"/metadata HTTP {_fmt_http_val(hb)} → {_fmt_http_val(ha)}")
    if sb != sa:
        if sb is None and sa is not None:
            parts.append(f"search smoke test HTTP {sa}")
        elif sb is not None and sa is None:
            parts.append(f"search smoke test dropped (was HTTP {sb})")
        else:
            parts.append(f"search smoke test HTTP {sb} → {sa}")
    if not parts and rb is not None and ra is not None and int(rb) != int(ra):
        parts.append(f"declared resources {rb} → {ra}")
    if not parts and smb is not None and sma is not None and bool(smb) != bool(sma):
        parts.append(
            "SMART .well-known/smart-configuration valid"
            if sma
            else "SMART .well-known/smart-configuration invalid"
        )
    if not parts and ha is not None and hb is not None and ha != 200:
        parts.append(f"/metadata HTTP {ha}")
    return f" ({'; '.join(parts)})" if parts else ""


def _event_endpoint_url(e: dict[str, Any]) -> str | None:
    kind = e.get("kind")
    if kind in ("posture", "smart_config", "plannet_resources"):
        return e.get("fhir_url") or None
    if kind == "fhir_url":
        return e.get("after") or e.get("before") or None
    if kind in ("spec_url", "portal_url"):
        return e.get("after") or e.get("before") or None
    return None


TIER_SHORT_LABELS: dict[str, str] = {
    "fhir_documented": "FHIR Spec",
    "preview_documented": "Portal Preview",
    "hub_announced": "Hub / EHR",
    "delegated_only": "UM-Only",
    "undisclosed": "Undisclosed",
}


def describe_event(e: dict[str, Any]) -> str:
    """Plain-language one-line description of a change event for the /changes/ page and feed."""
    kind = e.get("kind")
    before, after = e.get("before"), e.get("after")
    if kind == "epa_workflow":
        lbl = WORKFLOW_LABELS.get(str(e.get("workflow")), str(e.get("workflow")))
        return f"{lbl}: {WORKFLOW_VALUE_LABELS.get(str(before), before)} → {WORKFLOW_VALUE_LABELS.get(str(after), after)}"
    if kind == "epa_tier":
        return f"ePA disclosure tier: {EPA_TIER_LABELS.get(str(before), before)} → {EPA_TIER_LABELS.get(str(after), after)}"
    if kind == "spec_url":
        return f"Spec / evidence URL: {_short_url(before)} → {_short_url(after)}"
    if kind == "posture":
        return (
            f"Plan-Net posture: {POSTURE_LABELS.get(str(before), before)} → "
            f"{POSTURE_LABELS.get(str(after), after)}{_posture_probe_detail(e)}"
        )
    if kind == "plannet_resources":
        return f"Plan-Net resources declared: {before} → {after}"
    if kind == "fhir_url":
        return f"Plan-Net FHIR base URL: {_short_url(before)} → {_short_url(after)}"
    if kind == "portal_url":
        return f"Developer portal URL: {_short_url(before)} → {_short_url(after)}"
    if kind == "smart_config":
        return (
            "SMART .well-known/smart-configuration valid"
            if after
            else "SMART .well-known/smart-configuration invalid"
        )
    if kind == "live_ehr":
        return "Live EHR ePA signal " + ("added" if after else "removed")
    if kind in ("availity_pa", "onyx_epa"):
        return f"{HUB_LABELS.get(kind, kind)} " + ("listing added" if after else "listing removed")
    if kind == "hub_routing":
        hub = str(e.get("hub_id") or "hub")
        return f"PA hub routing via {HUB_LABELS.get(hub, hub)} " + ("added" if after else "removed")
    if kind == "delegated_um":
        b = ", ".join(before or []) or "unmapped"
        a = ", ".join(after or []) or "unmapped"
        return f"Delegated UM carve-outs updated: {b} → {a}" if b != a else "Delegated UM carve-out disclosure text updated"
    if kind == "readiness_score":
        return f"Score (v2-normalized): {before} → {after}"
    if kind == "verified_correction":
        return f"Verified correction: {e.get('summary') or e.get('correction_type') or 'record updated'}"
    return f"{kind}: {before} → {after}"


def _name_maps(dataset: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    deep = {str(p["payer_id"]): str(p.get("display_name") or p["payer_id"]) for p in dataset.get("payers") or [] if p.get("payer_id")}
    orgs = {str(o["id"]): str(o.get("name") or o["id"]) for o in dataset.get("payer_universe") or [] if o.get("id")}
    return deep, orgs


def _group_rows(
    events: list[dict[str, Any]],
    group: str,
    deep_names: dict[str, str],
    org_names: dict[str, str],
    score_by_pid: dict[str, dict[str, Any]],
    *,
    all_scores_by_pid: dict[str, dict[str, Any]] | None = None,
    snapshot_scores_by_pid: dict[str, int] | None = None,
    org_scores_by_id: dict[str, int] | None = None,
    run_date: str | None = None,
    from_run: str | None = None,
) -> list[dict[str, Any]]:
    """Collapse visible events of one group into one row per payer (sorted by name)."""
    all_scores_by_pid = all_scores_by_pid or score_by_pid
    snapshot_scores_by_pid = snapshot_scores_by_pid or {}
    org_scores_by_id = org_scores_by_id or {}

    rows: dict[str, dict[str, Any]] = {}
    for e in events:
        if e.get("group") != group or e.get("flapping") or e.get("transient") or e.get("reclassified"):
            continue
        slug = str(e.get("payer_id") or e.get("org_id") or "")
        if not slug:
            continue
        is_deep = bool(e.get("payer_id"))
        name = deep_names.get(slug) if is_deep else org_names.get(slug)
        row = rows.setdefault(
            slug,
            {
                "slug": slug,
                "name": name or slug,
                "kind": "deep" if is_deep else "registry",
                "direction": "neutral",
                "run_date": run_date,
                "from_run": from_run,
                "changes": [],
            },
        )
        ep_url = _event_endpoint_url(e)
        ep_host = _endpoint_host(ep_url)
        change_item: dict[str, Any] = {
            "kind": e.get("kind"),
            "workflow": e.get("workflow"),
            "direction": e.get("direction"),
            "text": describe_event(e),
        }
        if ep_url:
            change_item["endpoint_url"] = ep_url
        if ep_host:
            change_item["endpoint_host"] = ep_host
        row["changes"].append(change_item)
        if ep_host and not row.get("endpoint_host"):
            row["endpoint_host"] = ep_host
        if ep_url and not row.get("endpoint_url"):
            row["endpoint_url"] = ep_url

    for slug, row in rows.items():
        dirs = {c["direction"] for c in row["changes"]}
        row["direction"] = "up" if dirs == {"up"} or (dirs >= {"up"} and "down" not in dirs) else (
            "down" if "down" in dirs and "up" not in dirs else ("mixed" if {"up", "down"} <= dirs else "neutral")
        )
        sc = score_by_pid.get(slug) or all_scores_by_pid.get(slug)
        if sc:
            row["score_before"], row["score_after"] = sc["before"], sc["after"]
            if sc.get("flapping"):
                row["score_flapping"] = True
        elif slug in snapshot_scores_by_pid:
            s_cur = snapshot_scores_by_pid[slug]
            row["score_before"] = s_cur
            row["score_after"] = s_cur
        elif slug in org_scores_by_id:
            s_cur = org_scores_by_id[slug]
            row["score_before"] = s_cur
            row["score_after"] = s_cur
    return sorted(rows.values(), key=lambda r: r["name"].lower())


def _readiness_tier_totals(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    counts = {k: 0 for k in ("fhir_documented", "preview_documented", "hub_announced", "delegated_only", "undisclosed")}
    for p in dataset.get("payers") or []:
        tier = str((p.get("epa_depth") or {}).get("disclosure_tier") or "undisclosed")
        if tier in PUBLIC_EPA_TIERS:
            counts[tier] += 1
            continue
        hubs = p.get("intermediary_hubs") or []
        has_ext = bool(p.get("live_ehr_signal") or p.get("cms_early_adopter") or any(h.get("prior_auth") for h in hubs))
        if has_ext:
            counts["hub_announced"] += 1
        elif tier == "delegated_only":
            counts["delegated_only"] += 1
        else:
            counts["undisclosed"] += 1
    return [{"tier": k, "label": EPA_TIER_LABELS[k], "count": v} for k, v in counts.items()]


def _corrections_in_window(
    corrections: list[dict[str, Any]],
    after_exclusive: str | None,
    until_inclusive: str,
) -> list[dict[str, Any]]:
    out = []
    for c in corrections:
        d = str(c.get("verified_utc"))[:10]
        if d <= until_inclusive and (after_exclusive is None or d > after_exclusive):
            out.append(c)
    return out


def _correction_rows(
    corrections: list[dict[str, Any]],
    deep_names: dict[str, str],
    org_names: dict[str, str],
    *,
    snapshot_scores_by_pid: dict[str, int] | None = None,
    org_scores_by_id: dict[str, int] | None = None,
    run_date: str | None = None,
    from_run: str | None = None,
) -> list[dict[str, Any]]:
    snapshot_scores_by_pid = snapshot_scores_by_pid or {}
    org_scores_by_id = org_scores_by_id or {}
    rows = []
    for c in corrections:
        slug = str(c["payer_id"])
        ev = {"kind": "verified_correction", "summary": c.get("summary"), "correction_type": c.get("correction_type")}
        row: dict[str, Any] = {
            "slug": slug,
            "name": deep_names.get(slug) or org_names.get(slug) or slug,
            "kind": "deep" if slug in deep_names else "registry",
            "direction": "neutral",
            "run_date": run_date,
            "from_run": from_run,
            "verified_utc": c.get("verified_utc"),
            "source_url": c.get("source_url"),
            "issue_url": c.get("issue_url"),
            "changes": [{"kind": "verified_correction", "direction": "neutral", "text": describe_event(ev)}],
        }
        if slug in snapshot_scores_by_pid:
            s_cur = snapshot_scores_by_pid[slug]
            row["score_before"] = s_cur
            row["score_after"] = s_cur
        elif slug in org_scores_by_id:
            s_cur = org_scores_by_id[slug]
            row["score_before"] = s_cur
            row["score_after"] = s_cur
        rows.append(row)
    return rows


def _snapshot_score_map(run: dict[str, Any] | None) -> dict[str, int]:
    out: dict[str, int] = {}
    if not run:
        return out
    for pid, rec in (run.get("payers") or {}).items():
        val = rec.get("score_v2")
        if val is None:
            val = rec.get("score")
        if val is not None:
            out[str(pid)] = int(val)
    return out


def _diff_section(
    diff: dict[str, Any],
    deep_names: dict[str, str],
    org_names: dict[str, str],
    corrections: list[dict[str, Any]],
    *,
    snapshot_scores_by_pid: dict[str, int] | None = None,
    org_scores_by_id: dict[str, int] | None = None,
) -> dict[str, Any]:
    events = diff["events"]
    score_by_pid = {
        str(e["payer_id"]): {"before": e["before"], "after": e["after"], "flapping": False}
        for e in events
        if e.get("kind") == "readiness_score" and e.get("payer_id") and not e.get("flapping")
    }
    all_scores_by_pid = {
        str(e["payer_id"]): {"before": e["before"], "after": e["after"], "flapping": bool(e.get("flapping"))}
        for e in events
        if e.get("kind") == "readiness_score" and e.get("payer_id")
    }
    window_corr = _corrections_in_window(corrections, diff["from_run"], diff["to_run"])
    kw = dict(
        all_scores_by_pid=all_scores_by_pid,
        snapshot_scores_by_pid=snapshot_scores_by_pid,
        org_scores_by_id=org_scores_by_id,
        run_date=diff["to_run"],
        from_run=diff["from_run"],
    )
    epa_rows = _group_rows(events, GROUP_EPA_SPECS, deep_names, org_names, score_by_pid, **kw)
    reach_rows = _group_rows(events, GROUP_REACHABILITY, deep_names, org_names, score_by_pid, **kw)
    attr_rows = _group_rows(events, GROUP_ATTRIBUTION, deep_names, org_names, score_by_pid, **kw) + _correction_rows(
        window_corr,
        deep_names,
        org_names,
        snapshot_scores_by_pid=snapshot_scores_by_pid,
        org_scores_by_id=org_scores_by_id,
        run_date=diff["to_run"],
        from_run=diff["from_run"],
    )
    epa_posture_changed = sorted(
        {
            str(e["payer_id"])
            for e in events
            if e.get("payer_id") and e.get("kind") in ("epa_tier", "epa_workflow") and not e.get("flapping")
        }
    )
    total_visible = len(epa_rows) + len(reach_rows) + len(attr_rows)
    signal_level = "signals" in diff["shared_dimensions"]
    is_bootstrap = diff["from_run"] == diff["to_run"] or (not signal_level and total_visible == 0)
    return {
        "from_run": diff["from_run"],
        "to_run": diff["to_run"],
        "shared_dimensions": diff["shared_dimensions"],
        "signal_level": signal_level,
        "cohort_added": len(diff["cohort_added"]),
        "cohort_removed": len(diff["cohort_removed"]),
        "epa_posture_changed_count": len(epa_posture_changed),
        "is_quiet": total_visible == 0,
        "is_bootstrap": is_bootstrap,
        "groups": {
            GROUP_EPA_SPECS: epa_rows,
            GROUP_REACHABILITY: reach_rows,
            GROUP_ATTRIBUTION: attr_rows,
        },
        "suppressed": {
            "transient": diff["counts"].get("transient", 0),
            "flapping": diff["counts"].get("flapping", 0),
            "methodology_score_shifts": diff["counts"].get("methodology_score_shifts", 0),
            "portal_text_revisions": diff["counts"].get("portal", 0),
        },
        "score_movers": len(score_by_pid),
        "verified_corrections": len(window_corr),
    }


def _build_readiness_series(ordered_runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compact per-snapshot series driving the 4-card sparklines and window deltas."""
    series: list[dict[str, Any]] = []
    for run in ordered_runs:
        agg = run.get("aggregates") or {}
        dims = set(run.get("tracked_dimensions") or ["plannet"])
        posture = agg.get("posture") or {}
        series.append(
            {
                "run_id": run["run_id"],
                "deep_payers": agg.get("deep_payers"),
                "universe_orgs": agg.get("universe_orgs"),
                "fhir_docs": agg.get("fhir_docs") if "epa" in dims else None,
                "preview_docs": agg.get("preview_docs") if "epa" in dims else None,
                "hub_ehr_signal": agg.get("hub_ehr_signal") if "epa" in dims else None,
                "open_plannet": agg.get("open_plannet"),
                "metadata_only": posture.get("A1"),
                "has_epa": "epa" in dims,
                "has_signals": "signals" in dims,
            }
        )
    return series


def build_changes_digest(
    ordered_runs: list[dict[str, Any]],
    dataset: dict[str, Any],
    flapping_map: dict[str, dict[str, Any]],
    *,
    corrections: list[dict[str, Any]] | None = None,
    changelog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble the render-ready digest consumed by pipeline/build_changes_page.py."""
    deep_names, org_names = _name_maps(dataset)
    corrections = corrections if corrections is not None else _load_corrections()
    changelog = changelog if changelog is not None else _load_changelog()
    latest = ordered_runs[-1] if ordered_runs else None
    prev = ordered_runs[-2] if len(ordered_runs) >= 2 else None

    headline = dataset.get("headline") or {}
    posture = headline.get("posture_counts") or {}
    payers = dataset.get("payers") or []
    payer_by_pid = {str(p["payer_id"]): p for p in payers if p.get("payer_id")}
    org_scores_by_id = {
        str(o["id"]): int(o["score"])
        for o in (dataset.get("payer_universe") or [])
        if o.get("id") and o.get("score") is not None
    }
    hs = dataset.get("hubs_summary") or {}
    deadline_utc = "2027-01-01T00:00:00Z"
    for m in (dataset.get("regulatory_deadlines") or {}).get("milestones") or []:
        if m.get("id") == "cms-0057-f-apis" and m.get("target_utc"):
            deadline_utc = str(m["target_utc"])

    tier_totals = _readiness_tier_totals(dataset)
    hub_ehr_total = next((t["count"] for t in tier_totals if t["tier"] == "hub_announced"), 0)

    pulse = {
        "latest_run": latest["run_id"] if latest else None,
        "latest_snapshot_utc": latest["snapshot_utc"] if latest else None,
        "prev_run": prev["run_id"] if prev else None,
        "deadline_utc": deadline_utc,
        "deadline_label": "Jan 1, 2027",
        "deep_payers": len(payers),
        "public_fhir_epa_specs": sum(
            1 for p in payers if (p.get("epa_depth") or {}).get("disclosure_tier") == "fhir_documented"
        ),
        "preview_epa": sum(
            1 for p in payers if (p.get("epa_depth") or {}).get("disclosure_tier") == "preview_documented"
        ),
        "hub_ehr_signal": hub_ehr_total,
        "open_plannet": int(posture.get("A3", 0)) + int(posture.get("A2", 0)),
        "metadata_only_plannet": int(posture.get("A1", 0)),
        "hubs_tracked": hubs_tracked_count(dataset),
        "hubs_live_rosters": len(hs.get("hubs") or []),
        "hubs_partner_gated": len(hs.get("partner_gated_intermediaries") or []),
        "regulated_orgs": len(dataset.get("payer_universe") or []),
        "tier_totals": tier_totals,
    }

    latest_section = None
    if prev and latest:
        latest_section = _diff_section(
            compute_run_diff(prev, latest, flapping_map),
            deep_names,
            org_names,
            corrections,
            snapshot_scores_by_pid=_snapshot_score_map(latest),
            org_scores_by_id=org_scores_by_id,
        )

    prior_runs: list[dict[str, Any]] = []
    for idx in range(len(ordered_runs) - 2, 0, -1):
        run_a, run_b = ordered_runs[idx - 1], ordered_runs[idx]
        sec = _diff_section(
            compute_run_diff(run_a, run_b, flapping_map),
            deep_names,
            org_names,
            corrections,
            snapshot_scores_by_pid=_snapshot_score_map(run_b),
            org_scores_by_id=org_scores_by_id,
        )
        sec["methodology_note"] = run_b.get("methodology_note")
        sec["aggregates"] = {
            k: run_b.get("aggregates", {}).get(k)
            for k in ("deep_payers", "fhir_docs", "preview_docs", "open_plannet", "universe_orgs")
        }
        prior_runs.append(sec)

    first_visible = compute_first_visible(ordered_runs)
    baseline_run = first_visible["baseline_run"]
    plannet_baseline_run = ordered_runs[0]["run_id"] if ordered_runs else baseline_run
    tier_sort_rank = {"fhir_documented": 0, "preview_documented": 1, "hub_announced": 2, "delegated_only": 3, "undisclosed": 4}
    fv_rows = []
    for pid, fv in first_visible["payers"].items():
        if pid not in deep_names:
            continue
        p = payer_by_pid.get(pid) or {}
        cur_tier = str((p.get("epa_depth") or {}).get("disclosure_tier") or "undisclosed")
        if cur_tier not in PUBLIC_EPA_TIERS:
            hubs = p.get("intermediary_hubs") or []
            if p.get("live_ehr_signal") or p.get("cms_early_adopter") or any(h.get("prior_auth") for h in hubs):
                cur_tier = "hub_announced"
        oob = set(fv.get("on_or_before") or [])
        all_dates = [str(fv.get(k)) for k in ("epa", *SIGNAL_WORKFLOW_KEYS) if fv.get(k)]
        post_dates = [str(fv.get(k)) for k in ("epa", *SIGNAL_WORKFLOW_KEYS) if fv.get(k) and k not in oob]
        latest_date = max(post_dates) if post_dates else (max(all_dates) if all_dates else "")
        fv_rows.append(
            {
                "slug": pid,
                "name": deep_names[pid],
                **fv,
                "current_tier": cur_tier,
                "current_tier_short": TIER_SHORT_LABELS.get(cur_tier, cur_tier),
                "latest_milestone_date": latest_date or None,
                "has_post_baseline": bool(post_dates),
                "is_baseline_only": not bool(post_dates),
            }
        )
    # Default sort: most recent post-baseline milestone descending, then tier rank, then name
    fv_rows.sort(
        key=lambda r: (
            0 if r["has_post_baseline"] else 1,
            -int((r["latest_milestone_date"] or "0000-00-00").replace("-", "")),
            tier_sort_rank.get(r["current_tier"], 9),
            r["name"].lower(),
        )
    )

    return {
        "schema_version": 1,
        "pulse": pulse,
        "series": _build_readiness_series(ordered_runs),
        "latest": latest_section,
        "prior_runs": prior_runs,
        "first_visible": {
            "baseline_run": baseline_run,
            "plannet_baseline_run": plannet_baseline_run,
            "payers": fv_rows,
        },
        "changelog": changelog,
        "total_runs": len(ordered_runs),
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
        "epa_spec_changes": latest_diff["counts"].get(GROUP_EPA_SPECS, 0) if latest_diff else 0,
        "transient_suppressed": latest_diff["counts"].get("transient", 0) if latest_diff else 0,
    }

    digest = build_changes_digest(ordered_runs, dataset, flapping_map)

    history_payload = {
        "generated_at_utc": utc_now_iso(),
        "total_runs": len(ordered_runs),
        "latest_summary": latest_badge,
        "flapping_payers": flapping_map,
        "first_visible": compute_first_visible(ordered_runs),
        "changes_digest": digest,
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
        notes="Longitudinal run snapshots & change history payload for #changes view and /changes/",
    )
    print(
        f"[history] Wrote {web_history_path} ({web_history_path.stat().st_size / 1024:.1f} KB) · "
        f"{len(ordered_runs)} runs · {len(flapping_map)} flapping · "
        f"latest {latest_badge['prev_run']}->{latest_badge['latest_run']} "
        f"({latest_badge['total_changes']} events, {latest_badge['high_signal_count']} high-signal, "
        f"{latest_badge['epa_spec_changes']} ePA spec, {latest_badge['transient_suppressed']} transient suppressed)"
    )
    return latest_badge


if __name__ == "__main__":
    build_change_history()
