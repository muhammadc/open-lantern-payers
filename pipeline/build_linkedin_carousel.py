#!/usr/bin/env python3
"""Generate the 4-slide 4:5 LinkedIn carousel PDF from live Open Lantern telemetry.

Reads web/data/dataset.json, web/research-feed.json, and web/data/history.json so all
metrics, longitudinal acceleration charts, segment silence breakdowns, and snapshot dates
stay synchronized with payerlantern.org. Renders web/media/open-lantern-linkedin-carousel.pdf
via Headless Chromium (Playwright) with clickable hyperlinks and Editorial Minimalist typography.
"""

from __future__ import annotations

import html
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET_PATH = ROOT / "web" / "data" / "dataset.json"
RESEARCH_FEED_PATH = ROOT / "web" / "research-feed.json"
HISTORY_PATH = ROOT / "web" / "data" / "history.json"
OUTPUT_PDF_PATH = ROOT / "web" / "media" / "open-lantern-linkedin-carousel.pdf"


def _fmt_int(n: int) -> str:
    return f"{int(n):,}"


def _fmt_millions(n: int) -> str:
    return f"{n / 1_000_000:.1f}M"


def _fmt_short_date(run_id: str) -> str:
    months = {
        "01": "Jan",
        "02": "Feb",
        "03": "Mar",
        "04": "Apr",
        "05": "May",
        "06": "Jun",
        "07": "Jul",
        "08": "Aug",
        "09": "Sep",
        "10": "Oct",
        "11": "Nov",
        "12": "Dec",
    }
    if len(run_id) >= 10 and run_id[4] == "-" and run_id[7] == "-":
        mm = months.get(run_id[5:7], run_id[5:7])
        dd = str(int(run_id[8:10]))
        return f"{mm} {dd}"
    return run_id


def _short_payer_name(display_name: str, payer_id: str) -> str:
    short_map = {
        "devoted-health": "Devoted Health",
        "uhc-optum": "UnitedHealthcare",
        "aetna": "Aetna",
        "wellmark-bcbs": "Wellmark",
        "healthspring": "HealthSpring",
        "sharp-health-plan": "Sharp",
        "alliance-health": "Alliance",
        "commonwealth-care-alliance": "CCA",
        "caresource": "CareSource",
        "bcbs-nc": "Blue Cross NC",
        "bcbs-rhode-island": "BCBS Rhode Island",
        "blue-kc": "Blue KC",
        "blue-shield-ca": "Blue Shield CA",
        "humana": "Humana",
        "horizon-bcbsnj": "Horizon BCBS NJ",
        "community-health-group-ca": "Community Health Group",
        "christus-health-plan": "CHRISTUS Health Plan",
        "florida-blue": "Florida Blue",
        "bcbs-sc": "BCBS South Carolina",
    }
    return short_map.get(payer_id, display_name)


def _leader_caption(payer: dict) -> str:
    pid = payer["payer_id"]
    custom = {
        "devoted-health": "MA plan · Open CRD/DTR/PAS + unified delegated UM gateway",
        "bcbs-rhode-island": "Regional Blue · Open Da Vinci IGs + live Plan-Net API",
        "uhc-optum": "National carrier · Portal ePA specs + Epic CRD live + Plan-Net",
        "community-health-group-ca": "San Diego Medi-Cal · Live OnyxOS /epa/metadata + OpenAPI",
        "blue-kc": "Regional Blue · 27-page ePA config guide + Availity PA + Plan-Net",
        "aetna": "National carrier · Auth-gated portal specs + Epic & Availity PA",
        "christus-health-plan": "Provider-sponsored · 7-page Edifecs ePA guide + live Plan-Net",
        "florida-blue": "State Blue · Embedded OpenAPI ePA specs + Plan-Net API",
    }
    if pid in custom:
        return custom[pid]
    seg = payer.get("segment") or "Audited plan"
    return f"{seg} · v2 rubric ({payer.get('score_epa_specs', 0)}/{payer.get('score_hub_ehr', 0)}/{payer.get('score_fhir_baseline', 0)}/{payer.get('score_dev_portal', 0)})"


def load_metrics() -> dict:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    research_feed = json.loads(RESEARCH_FEED_PATH.read_text(encoding="utf-8"))
    history = (
        json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if HISTORY_PATH.is_file()
        else {}
    )

    payers = dataset["payers"]
    payer_universe = dataset.get("payer_universe") or []
    headline = dataset["headline"]
    epa_summary = dataset["epa_audit"]["summary"]
    uni_summary = dataset["universe_summary"]["summary"]
    hubs_summary = dataset["hubs_summary"]
    announced = research_feed.get("announcedPriorAuthSignals", {})

    def has_hub_signal(payer: dict) -> bool:
        pid = payer["payer_id"]
        if pid in announced:
            return True
        for hub in payer.get("intermediary_hubs") or []:
            if hub.get("hub_id") in ("availity", "onyx-safhir") and hub.get("prior_auth"):
                return True
        if payer.get("live_ehr_signal") or payer.get("cms_early_adopter"):
            return True
        return False

    def readiness_bucket(payer: dict) -> str:
        tier = (payer.get("epa_depth") or {}).get("disclosure_tier")
        if tier == "fhir_documented":
            return "doc"
        if tier == "preview_documented":
            return "prev"
        if has_hub_signal(payer):
            return "hub"
        return "silent"

    doc_payers = [p for p in payers if readiness_bucket(p) == "doc"]
    prev_payers = [p for p in payers if readiness_bucket(p) == "prev"]
    hub_payers = [p for p in payers if readiness_bucket(p) == "hub"]
    silent_payers = [p for p in payers if readiness_bucket(p) == "silent"]

    total_audited = int(headline["total_payers_audited"])
    doc_count = len(doc_payers)
    prev_count = len(prev_payers)
    hub_count = len(hub_payers)
    active_signals = doc_count + prev_count + hub_count
    undisclosed_count = max(0, total_audited - active_signals)
    own_site_silent = undisclosed_count + hub_count

    deep_enr_total = int(uni_summary["deep_audited_enrollment"])
    doc_enr = sum(int(p.get("regulated_enrollment") or 0) for p in doc_payers)
    prev_enr = sum(int(p.get("regulated_enrollment") or 0) for p in prev_payers)
    hub_enr = sum(int(p.get("regulated_enrollment") or 0) for p in hub_payers)
    silent_enr = sum(int(p.get("regulated_enrollment") or 0) for p in silent_payers)
    active_enr = doc_enr + prev_enr + hub_enr
    active_lives_pct = round((active_enr / max(1, deep_enr_total)) * 100)

    posture = headline["posture_counts"]
    open_plannet = int(headline["open_data_payers"])
    cpt_count = int(epa_summary["machine_readable_cpt_disclosed"])
    delegated_um_count = int(epa_summary.get("delegated_um_documented", 35))

    # Delegated UM vendor counts across deep-audited plans (word-boundary matched)
    def count_um_vendor(pattern: str) -> int:
        rx = re.compile(pattern, re.IGNORECASE)
        count = 0
        for p in payers:
            ed = p.get("epa_depth") or {}
            blob = f"{ed.get('delegated_um_carveouts') or ''} {' '.join(ed.get('delegated_um_short') or [])}"
            if rx.search(blob):
                count += 1
        return count

    carelon_count = count_um_vendor(r"\bcarelon\b")
    evicore_count = count_um_vendor(r"\bevicore\b")
    evolent_count = count_um_vendor(r"\b(evolent|nia|magellan)\b")

    # Hub stats
    availity_hub = next((h for h in hubs_summary["hubs"] if h["hub_id"] == "availity"), {})
    onyx_hub = next((h for h in hubs_summary["hubs"] if h["hub_id"] == "onyx-safhir"), {})
    av_sum = availity_hub.get("summary", {})
    ox_sum = onyx_hub.get("summary", {})

    total_hubs = len(hubs_summary.get("hubs", [])) + len(
        hubs_summary.get("partner_gated_intermediaries", [])
    )

    # Top 5 v2 Readiness Score leaderboard
    ranked_payers = sorted(
        payers,
        key=lambda p: (
            -int(p.get("open_lantern_score") or 0),
            -int(p.get("regulated_enrollment") or 0),
            p.get("display_name") or "",
        ),
    )
    top_leaders = [
        {
            "name": _short_payer_name(p["display_name"], p["payer_id"]),
            "caption": _leader_caption(p),
            "score": int(p["open_lantern_score"]),
            "payer_id": p["payer_id"],
        }
        for p in ranked_payers[:5]
    ]

    # Legacy illustrative_scores key retained for backwards compatibility
    illustrative = [
        (row["name"], row["caption"], row["score"], "#2563EB")
        for row in top_leaders[:4]
    ]

    # Longitudinal same-cohort (116-plan) series from history.json
    digest = history.get("changes_digest") or {}
    raw_series = digest.get("series") or []
    latest_diff = digest.get("latest") or {}
    series_cohort = [
        s
        for s in raw_series
        if s.get("has_epa") and int(s.get("deep_payers") or 0) == total_audited
    ]
    if not series_cohort:
        series_cohort = [s for s in raw_series if s.get("has_epa")]

    if series_cohort:
        first_pt = series_cohort[0]
        last_pt = series_cohort[-1]
        prev_pt = series_cohort[-2] if len(series_cohort) >= 2 else first_pt
    else:
        first_pt = {
            "run_id": "2026-12-13",
            "fhir_docs": doc_count,
            "preview_docs": prev_count,
            "hub_ehr_signal": hub_count,
        }
        prev_pt = first_pt
        last_pt = first_pt

    base_doc = int(first_pt.get("fhir_docs") or 0)
    base_prev = int(first_pt.get("preview_docs") or 0)
    base_hub = int(first_pt.get("hub_ehr_signal") or 0)
    base_signals = base_doc + base_prev + base_hub
    base_date_short = _fmt_short_date(str(first_pt.get("run_id") or "2026-12-13"))
    latest_date_short = _fmt_short_date(
        str(last_pt.get("run_id") or str(dataset.get("generated_at_utc", ""))[:10])
    )
    prev_date_short = _fmt_short_date(str(prev_pt.get("run_id") or "2026-12-28"))

    sprint_new_specs = max(0, doc_count - int(prev_pt.get("fhir_docs") or 0))
    sprint_new_previews = max(0, prev_count - int(prev_pt.get("preview_docs") or 0))
    prev_total_signals = (
        int(prev_pt.get("fhir_docs") or 0)
        + int(prev_pt.get("preview_docs") or 0)
        + int(prev_pt.get("hub_ehr_signal") or 0)
    )
    sprint_net_signals = max(0, active_signals - prev_total_signals)
    posture_changed_latest = int(latest_diff.get("epa_posture_changed_count") or 0)

    doc_mult_str = f"{doc_count / base_doc:.1f}×" if base_doc > 0 else f"+{doc_count}"
    prev_mult_str = f"{prev_count / base_prev:.1f}×" if base_prev > 0 else f"+{prev_count}"

    # Universe silence across all 387 regulated parent orgs
    total_parent_orgs = int(uni_summary["total_parent_orgs"])
    if payer_universe:
        uni_silent_orgs = sum(
            1
            for u in payer_universe
            if int(u.get("s_epa") or 0) == 0 and int(u.get("s_hub") or 0) == 0
        )
    else:
        uni_silent_orgs = max(0, total_parent_orgs - active_signals)
    uni_active_orgs = max(0, total_parent_orgs - uni_silent_orgs)
    uni_silent_pct = round((uni_silent_orgs / max(1, total_parent_orgs)) * 100)
    own_site_silent_pct = round((own_site_silent / max(1, total_audited)) * 100)
    undisclosed_pct = round((undisclosed_count / max(1, total_audited)) * 100)

    # Segment silence & readiness rows across the 5 audited payer segments
    segment_order = [
        ("National Diversified", "National carriers"),
        ("Blue Cross Blue Shield", "BCBS plans"),
        ("Regional & Specialty", "Regional & MA plans"),
        ("Provider-Sponsored / IDN", "Provider-sponsored / IDNs"),
        ("Medicaid & Public MCO", "Medicaid & public MCOs"),
    ]
    segment_rows = []
    mco_idn_silent = 0
    for seg_key, seg_label in segment_order:
        sp = [p for p in payers if p.get("segment") == seg_key]
        if not sp:
            continue
        s_tot = len(sp)
        s_doc = sum(1 for p in sp if readiness_bucket(p) == "doc")
        s_prev = sum(1 for p in sp if readiness_bucket(p) == "prev")
        s_hub = sum(1 for p in sp if readiness_bucket(p) == "hub")
        s_sil = sum(1 for p in sp if readiness_bucket(p) == "silent")
        if seg_key in ("Provider-Sponsored / IDN", "Medicaid & Public MCO"):
            mco_idn_silent += s_sil
        segment_rows.append(
            {
                "key": seg_key,
                "label": seg_label,
                "total": s_tot,
                "doc": s_doc,
                "prev": s_prev,
                "hub": s_hub,
                "silent": s_sil,
                "active": s_tot - s_sil,
                "silent_pct": round((s_sil / s_tot) * 100),
            }
        )
    mco_idn_silent_share_pct = round((mco_idn_silent / max(1, undisclosed_count)) * 100)

    snapshot_date = str(dataset.get("generated_at_utc", ""))[:10]
    live_probes = uni_summary.get("live_probes", {})
    payer_by_id = {p["payer_id"]: p for p in payers}

    doc_order = [
        "devoted-health",
        "bcbs-rhode-island",
        "uhc-optum",
        "community-health-group-ca",
        "blue-kc",
        "aetna",
        "christus-health-plan",
        "florida-blue",
        "blue-shield-ca",
        "bcbs-nc",
        "bcbs-sc",
    ]
    doc_names = [
        _short_payer_name(payer_by_id[pid]["display_name"], pid)
        for pid in doc_order
        if pid in payer_by_id and readiness_bucket(payer_by_id[pid]) == "doc"
    ]
    for p in doc_payers:
        sn = _short_payer_name(p["display_name"], p["payer_id"])
        if sn not in doc_names:
            doc_names.append(sn)

    prev_names = [_short_payer_name(p["display_name"], p["payer_id"]) for p in prev_payers]

    return {
        "total_audited": total_audited,
        "doc_count": doc_count,
        "prev_count": prev_count,
        "hub_count": hub_count,
        "active_signals": active_signals,
        "active_pct": round((active_signals / max(1, total_audited)) * 100),
        "undisclosed_count": undisclosed_count,
        "undisclosed_pct": undisclosed_pct,
        "own_site_silent": own_site_silent,
        "own_site_silent_pct": own_site_silent_pct,
        "doc_names": ", ".join(doc_names),
        "prev_names": ", ".join(prev_names),
        "deep_enrollment_str": _fmt_millions(deep_enr_total),
        "deep_share_pct": uni_summary["deep_audited_enrollment_share_pct"],
        "active_lives_str": _fmt_millions(active_enr),
        "active_lives_pct": active_lives_pct,
        "silent_lives_str": _fmt_millions(silent_enr),
        "doc_lives_str": _fmt_millions(doc_enr),
        "prev_lives_str": _fmt_millions(prev_enr),
        "hub_lives_str": _fmt_millions(hub_enr),
        "total_parent_orgs": total_parent_orgs,
        "total_plan_aliases": int(uni_summary["total_plan_aliases"]),
        "uni_silent_orgs": uni_silent_orgs,
        "uni_active_orgs": uni_active_orgs,
        "uni_silent_pct": uni_silent_pct,
        "open_plannet": open_plannet,
        "a3_count": int(posture["A3"]),
        "a2_count": int(posture["A2"]),
        "a1_count": int(posture["A1"]),
        "a0_count": int(posture["A0"]),
        "u_count": int(posture.get("U", 0)),
        "cpt_count": cpt_count,
        "delegated_um_count": delegated_um_count,
        "total_hubs": total_hubs,
        "av_total": int(av_sum.get("total_listed_payers", 24)),
        "av_pa": int(av_sum.get("prior_auth_count", 21)),
        "ox_total": int(ox_sum.get("total_listed_payers", 61)),
        "ox_pa": int(ox_sum.get("prior_auth_count", 28)),
        "ox_medicaid_ffs": int(ox_sum.get("matched_medicaid_ffs_epa", 18)),
        "carelon_count": carelon_count,
        "evicore_count": evicore_count,
        "evolent_count": evolent_count,
        "total_orgs_probed": int(
            live_probes.get("total_orgs_evaluated", live_probes.get("total_orgs_probed", 173))
        ),
        "total_orgs_http_probed": int(live_probes.get("total_orgs_http_probed", 92)),
        "medicaid_ffs_count": int(uni_summary.get("medicaid_ffs_agencies_count", 56)),
        "sma_endpoints_linked": int(uni_summary.get("sma_endpoints_linked", 37)),
        "top_leaders": top_leaders,
        "illustrative_scores": illustrative,
        "series_cohort": series_cohort,
        "base_doc": base_doc,
        "base_prev": base_prev,
        "base_hub": base_hub,
        "base_signals": base_signals,
        "base_date_short": base_date_short,
        "prev_date_short": prev_date_short,
        "latest_date_short": latest_date_short,
        "doc_mult_str": doc_mult_str,
        "prev_mult_str": prev_mult_str,
        "sprint_new_specs": sprint_new_specs,
        "sprint_new_previews": sprint_new_previews,
        "sprint_net_signals": sprint_net_signals,
        "posture_changed_latest": posture_changed_latest,
        "segment_rows": segment_rows,
        "mco_idn_silent": mco_idn_silent,
        "mco_idn_silent_share_pct": mco_idn_silent_share_pct,
        "snapshot_date": snapshot_date,
    }


def lantern_logo_svg(bg_fill: str) -> str:
    return f"""<svg viewBox="0 0 32 32" width="32" height="32" fill="none" xmlns="http://www.w3.org/2000/svg">
  <rect width="32" height="32" rx="7" fill="{bg_fill}" />
  <circle cx="16" cy="5.2" r="1.7" stroke="#93C5FD" stroke-width="1.4" />
  <path d="M11 10.2C11 7.6 13.2 6.6 16 6.6C18.8 6.6 21 7.6 21 10.2" stroke="#E2E8F0" stroke-width="1.35" stroke-linecap="round" />
  <path d="M12.2 10.5C12.8 8.7 14.2 8 16 8C17.8 8 19.2 8.7 19.8 10.5H12.2Z" fill="#F8FAFC" />
  <rect x="10.2" y="10.3" width="11.6" height="1.8" rx="0.9" fill="#F8FAFC" />
  <path d="M11.6 12.1H20.4C21.2 15 21.2 18.4 20.4 21.3H11.6C10.8 18.4 10.8 15 11.6 12.1Z" fill="#1E3A8A" stroke="#93C5FD" stroke-width="1.15" />
  <path d="M16 13.7C17.4 15.4 18 16.7 18 17.9C18 19.1 17.1 20 16 20C14.9 20 14 19.1 14 17.9C14.6 15.4 16 13.7 16 13.7Z" fill="#FBBF24" />
  <path d="M16 15.6C16.7 16.5 17 17.2 17 17.9C17 18.5 16.6 19 16 19C15.4 19 15 18.5 15 17.9C15 17.2 15.3 16.5 16 15.6Z" fill="#FEF3C7" />
  <line x1="10.4" y1="12.1" x2="10.4" y2="21.3" stroke="#E2E8F0" stroke-width="1.2" stroke-linecap="round" />
  <line x1="21.6" y1="12.1" x2="21.6" y2="21.3" stroke="#E2E8F0" stroke-width="1.2" stroke-linecap="round" />
  <rect x="10" y="21.3" width="12" height="2" rx="0.9" fill="#F8FAFC" />
  <path d="M11.2 23.3H20.8L22 25.8H10L11.2 23.3Z" fill="#93C5FD" />
  <rect x="9" y="25.6" width="14" height="1.7" rx="0.85" fill="#F8FAFC" />
</svg>"""


def beacon_ring_svg(m: dict) -> str:
    tot = max(1, m["total_audited"])
    r = 94.0
    c = 2.0 * math.pi * r
    seg_doc = (m["doc_count"] / tot) * c
    seg_prev = (m["prev_count"] / tot) * c
    seg_hub = (m["hub_count"] / tot) * c
    off_doc = 0.0
    off_prev = -seg_doc
    off_hub = -(seg_doc + seg_prev)

    return f"""<svg viewBox="0 0 236 236" width="224" height="224" xmlns="http://www.w3.org/2000/svg">
  <circle cx="118" cy="118" r="{r:.0f}" fill="none" stroke="#242C3D" stroke-width="17" />
  <circle cx="118" cy="118" r="{r:.0f}" fill="none" stroke="#10B981" stroke-width="17" stroke-linecap="butt"
    stroke-dasharray="{seg_doc:.2f} {c:.2f}" stroke-dashoffset="{off_doc:.2f}" transform="rotate(-90 118 118)" />
  <circle cx="118" cy="118" r="{r:.0f}" fill="none" stroke="#F59E0B" stroke-width="17" stroke-linecap="butt"
    stroke-dasharray="{seg_prev:.2f} {c:.2f}" stroke-dashoffset="{off_prev:.2f}" transform="rotate(-90 118 118)" />
  <circle cx="118" cy="118" r="{r:.0f}" fill="none" stroke="#60A5FA" stroke-width="17" stroke-linecap="butt"
    stroke-dasharray="{seg_hub:.2f} {c:.2f}" stroke-dashoffset="{off_hub:.2f}" transform="rotate(-90 118 118)" />
  <circle cx="118" cy="118" r="74" fill="#101727" stroke="rgba(148,163,184,0.16)" stroke-width="1.2" />
  <g transform="translate(103, 64) scale(0.94)">
    <circle cx="16" cy="4.2" r="2.1" fill="none" stroke="#93C5FD" stroke-width="1.5" />
    <path d="M10.5 10.2C10.5 7.2 12.8 6 16 6C19.2 6 21.5 7.2 21.5 10.2" fill="none" stroke="#CBD5E1" stroke-width="1.5" stroke-linecap="round" />
    <path d="M11.5 11H20.5L21.5 13H10.5L11.5 11Z" fill="#F8FAFC" />
    <path d="M11.2 13H20.8C21.8 16.8 21.8 21.2 20.8 25H11.2C10.2 21.2 10.2 16.8 11.2 13Z" fill="#1E3A8A" stroke="#93C5FD" stroke-width="1.2" />
    <path d="M16 15.1C17.7 17.3 18.4 18.9 18.4 20.4C18.4 21.9 17.3 23.1 16 23.1C14.7 23.1 13.6 21.9 13.6 20.4C13.6 18.9 14.3 17.3 16 15.1Z" fill="#FBBF24" />
    <path d="M16 17.6C16.8 18.7 17.2 19.5 17.2 20.4C17.2 21.2 16.7 21.8 16 21.8C15.3 21.8 14.8 21.2 14.8 20.4C14.8 19.5 15.2 18.7 16 17.6Z" fill="#FEF3C7" />
    <line x1="9.8" y1="13" x2="9.8" y2="25" stroke="#E2E8F0" stroke-width="1.25" stroke-linecap="round" />
    <line x1="22.2" y1="13" x2="22.2" y2="25" stroke="#E2E8F0" stroke-width="1.25" stroke-linecap="round" />
    <rect x="9.8" y="25" width="12.4" height="2.3" rx="1" fill="#F8FAFC" />
    <path d="M11 27.3H21L22.3 30.2H9.7L11 27.3Z" fill="#93C5FD" />
  </g>
  <text x="118" y="131" text-anchor="middle" fill="#F8FAFC" font-family="'JetBrains Mono', monospace" font-size="28" font-weight="600" letter-spacing="-0.8">{m['active_signals']}/{m['total_audited']}</text>
  <text x="118" y="153" text-anchor="middle" fill="#94A3B8" font-family="'Plus Jakarta Sans', sans-serif" font-size="14.5" font-weight="500">{m['active_pct']}% active</text>
</svg>"""


def _build_carousel_sprint_chart_svg(series_cohort: list[dict], total_audited: int) -> str:
    """Render a wide, crisp stacked-column SVG showing the December year-end acceleration across 116 plans."""
    pts = (series_cohort or [])[-6:]
    if not pts:
        return ""

    width = 876
    height = 202
    pad_left = 38
    pad_right = 14
    pad_top = 30
    pad_bottom = 30
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    totals = [
        int(s.get("fhir_docs") or 0)
        + int(s.get("preview_docs") or 0)
        + int(s.get("hub_ehr_signal") or 0)
        for s in pts
    ]
    y_max = max(65, int(math.ceil(max(totals) / 10.0) * 10) + 5)

    n = len(pts)
    slot_w = plot_w / max(1, n)
    bar_w = min(74.0, slot_w * 0.56)
    y_base = pad_top + plot_h

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
    ]

    for tick in (0, 20, 40, 60):
        if tick > y_max:
            continue
        gy = y_base - (tick / y_max) * plot_h
        parts.append(
            f'<line x1="{pad_left}" y1="{gy:.1f}" x2="{width - pad_right}" y2="{gy:.1f}" '
            f'stroke="#E2E8F0" stroke-width="1" />'
        )
        parts.append(
            f'<text x="{pad_left - 10}" y="{gy + 4:.1f}" text-anchor="end" fill="#94A3B8" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="12" font-weight="500">{tick}</text>'
        )

    for i, s in enumerate(pts):
        doc_n = int(s.get("fhir_docs") or 0)
        prev_n = int(s.get("preview_docs") or 0)
        hub_n = int(s.get("hub_ehr_signal") or 0)
        tot = doc_n + prev_n + hub_n

        cx = pad_left + slot_w * i + slot_w / 2.0
        bx = cx - bar_w / 2.0
        is_latest = i == n - 1

        h_hub = (hub_n / y_max) * plot_h
        h_prev = (prev_n / y_max) * plot_h
        h_doc = (doc_n / y_max) * plot_h

        y_hub = y_base - h_hub
        y_prev = y_hub - h_prev
        y_doc = y_prev - h_doc

        if is_latest:
            halo_top = max(3.0, y_doc - 25.0)
            parts.append(
                f'<rect x="{bx - 11:.1f}" y="{halo_top:.1f}" width="{bar_w + 22:.1f}" '
                f'height="{y_base - halo_top:.1f}" rx="10" fill="#EFF6FF" '
                f'stroke="#93C5FD" stroke-width="1.3" />'
            )

        op = "1" if is_latest else "0.82"
        if h_hub > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_hub:.1f}" width="{bar_w:.1f}" height="{h_hub:.1f}" '
                f'fill="#2563EB" fill-opacity="{op}" />'
            )
            if h_hub >= 18:
                parts.append(
                    f'<text x="{cx:.1f}" y="{y_hub + h_hub / 2 + 4.5:.1f}" text-anchor="middle" fill="#FFFFFF" '
                    f'font-family="\'JetBrains Mono\', monospace" font-size="12" font-weight="600">{hub_n}</text>'
                )
        if h_prev > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_prev:.1f}" width="{bar_w:.1f}" height="{h_prev:.1f}" '
                f'fill="#F59E0B" fill-opacity="{op}" />'
            )
            if h_prev >= 17:
                parts.append(
                    f'<text x="{cx:.1f}" y="{y_prev + h_prev / 2 + 4.5:.1f}" text-anchor="middle" fill="#0F172A" '
                    f'font-family="\'JetBrains Mono\', monospace" font-size="12" font-weight="700">{prev_n}</text>'
                )
        if h_doc > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_doc:.1f}" width="{bar_w:.1f}" height="{max(4.0, h_doc):.1f}" '
                f'rx="3" fill="#10B981" fill-opacity="{op}" />'
            )
            if h_doc >= 17:
                parts.append(
                    f'<text x="{cx:.1f}" y="{y_doc + h_doc / 2 + 4.5:.1f}" text-anchor="middle" fill="#FFFFFF" '
                    f'font-family="\'JetBrains Mono\', monospace" font-size="12" font-weight="700">{doc_n}</text>'
                )

        tot_label = f"{tot}/{total_audited}" if is_latest else str(tot)
        tot_fill = "#0F172A" if is_latest else "#475569"
        tot_wt = "700" if is_latest else "600"
        tot_sz = "14.5" if is_latest else "13.5"
        parts.append(
            f'<text x="{cx:.1f}" y="{y_doc - 7:.1f}" text-anchor="middle" fill="{tot_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="{tot_sz}" font-weight="{tot_wt}">{tot_label}</text>'
        )

        dt_str = _fmt_short_date(str(s.get("run_id") or ""))
        dt_fill = "#1D4ED8" if is_latest else "#64748B"
        dt_wt = "700" if is_latest else "500"
        parts.append(
            f'<text x="{cx:.1f}" y="{height - 8}" text-anchor="middle" fill="{dt_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="12.5" font-weight="{dt_wt}">{dt_str}</text>'
        )

    parts.append("</svg>")
    return "\n        ".join(parts)


def build_html(m: dict) -> str:
    e = html.escape

    leader_rows_html = []
    for idx, row in enumerate(m["top_leaders"], start=1):
        score = row["score"]
        leader_rows_html.append(
            f"""<div class="leader-row">
              <div class="leader-rank">0{idx}</div>
              <div class="leader-meta">
                <div class="leader-name">{e(row['name'])}</div>
                <div class="leader-sub">{e(row['caption'])}</div>
              </div>
              <div class="leader-track">
                <div class="leader-fill" style="width: {score}%;"></div>
              </div>
              <div class="leader-score">{score}<span>/100</span></div>
            </div>"""
        )

    segment_rows_html = []
    for seg in m["segment_rows"]:
        tot = max(1, seg["total"])
        w_doc = (seg["doc"] / tot) * 100.0
        w_prev = (seg["prev"] / tot) * 100.0
        w_hub = (seg["hub"] / tot) * 100.0
        w_sil = max(0.0, 100.0 - w_doc - w_prev - w_hub)
        badge_cls = "seg-pct-high" if seg["silent_pct"] >= 50 else "seg-pct-low"
        spec_word = "spec" if seg["doc"] == 1 else "specs"
        prev_word = "preview" if seg["prev"] == 1 else "previews"
        segment_rows_html.append(
            f"""<div class="seg-row">
              <div class="seg-meta">
                <div class="seg-name">{e(seg['label'])} <span class="seg-count">({seg['total']})</span></div>
                <div class="seg-detail">{seg['doc']} {spec_word} · {seg['prev']} {prev_word} · {seg['hub']} hub · {seg['silent']} silent</div>
              </div>
              <div class="seg-bar">
                <div style="width:{w_doc:.2f}%; background:#10B981;"></div>
                <div style="width:{w_prev:.2f}%; background:#F59E0B;"></div>
                <div style="width:{w_hub:.2f}%; background:#2563EB;"></div>
                <div style="width:{w_sil:.2f}%; background:#CBD5E1;"></div>
              </div>
              <div class="seg-pct {badge_cls}">{seg['silent_pct']}% silent</div>
            </div>"""
        )

    sprint_chart_svg = _build_carousel_sprint_chart_svg(m["series_cohort"], m["total_audited"])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Open Lantern for Payers — CMS-0057-F ePA Readiness Findings</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,500;0,6..72,600;1,6..72,500&family=Plus+Jakarta+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    @page {{
      size: 1080px 1350px;
      margin: 0;
    }}

    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}

    html, body {{
      width: 1080px;
      margin: 0;
      padding: 0;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
      font-family: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, sans-serif;
    }}

    .slide {{
      width: 1080px;
      height: 1350px;
      padding: 46px 68px 40px 68px;
      display: flex;
      flex-direction: column;
      position: relative;
      overflow: hidden;
      page-break-after: always;
      break-after: page;
    }}

    .slide:last-child {{
      page-break-after: auto;
      break-after: auto;
    }}

    .slide-dark {{
      background: #0B0F19;
      color: #F8FAFC;
    }}

    .slide-light {{
      background: #FAFAFA;
      color: #0F172A;
    }}

    /* Header bar */
    .top-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-bottom: 16px;
      border-bottom: 1px solid rgba(148, 163, 184, 0.16);
      margin-bottom: 26px;
    }}

    .slide-light .top-bar {{
      border-bottom-color: #E2E8F0;
    }}

    .brand {{
      display: flex;
      align-items: center;
      gap: 13px;
      font-size: 20px;
      letter-spacing: -0.01em;
    }}

    .brand-strong {{
      font-weight: 600;
      color: #F8FAFC;
    }}

    .brand-muted {{
      font-weight: 400;
      color: #94A3B8;
    }}

    .slide-light .brand-strong {{
      color: #0F172A;
    }}

    .slide-light .brand-muted {{
      color: #64748B;
    }}

    .top-right {{
      display: flex;
      align-items: center;
      gap: 18px;
    }}

    .top-domain {{
      font-family: "JetBrains Mono", monospace;
      font-size: 15px;
      font-weight: 600;
      color: #93C5FD;
      text-decoration: none;
    }}

    .slide-light .top-domain {{
      color: #2563EB;
    }}

    .page-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 15.5px;
      font-weight: 500;
      color: #64748B;
      letter-spacing: 0.02em;
    }}

    /* Eyebrow, Headline, Subhead */
    .eyebrow {{
      font-family: "JetBrains Mono", monospace;
      font-size: 15px;
      font-weight: 600;
      color: #60A5FA;
      margin-bottom: 11px;
      letter-spacing: 0.02em;
      text-transform: uppercase;
    }}

    .slide-light .eyebrow {{
      color: #2563EB;
    }}

    .headline {{
      font-family: "Newsreader", Georgia, serif;
      font-size: 46px;
      font-weight: 500;
      line-height: 1.09;
      letter-spacing: -0.02em;
      margin-bottom: 12px;
      color: #F8FAFC;
    }}

    .slide-light .headline {{
      color: #0F172A;
    }}

    .subhead {{
      font-size: 19px;
      line-height: 1.4;
      font-weight: 400;
      color: #94A3B8;
      max-width: 936px;
    }}

    .slide-light .subhead {{
      color: #475569;
    }}

    .body-area {{
      flex: 1;
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 16px;
      margin: 14px 0 14px 0;
    }}

    /* Cards */
    .card-dark {{
      background: #111726;
      border: 1px solid rgba(148, 163, 184, 0.15);
      border-radius: 18px;
      padding: 25px 32px;
    }}

    .card-light {{
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 22px 30px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
    }}

    .card-head-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 16px;
    }}

    .card-title-dark {{
      font-size: 19px;
      font-weight: 600;
      color: #F8FAFC;
      white-space: nowrap;
    }}

    .card-title-light {{
      font-size: 18.5px;
      font-weight: 600;
      color: #0F172A;
      white-space: nowrap;
    }}

    .card-pill-dark {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13px;
      font-weight: 600;
      color: #34D399;
      background: rgba(16, 185, 129, 0.12);
      border: 1px solid rgba(52, 211, 153, 0.28);
      padding: 5px 12px;
      border-radius: 999px;
      white-space: nowrap;
      flex-shrink: 0;
    }}

    .card-pill-light {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13px;
      font-weight: 600;
      color: #166534;
      background: #F0FDF4;
      border: 1px solid #BBF7D0;
      padding: 5px 12px;
      border-radius: 999px;
      white-space: nowrap;
      flex-shrink: 0;
    }}

    .card-meta-nowrap {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13px;
      color: #94A3B8;
      white-space: nowrap;
      flex-shrink: 0;
    }}

    /* Slide 1 Beacon + Leaderboard */
    .beacon-grid {{
      display: flex;
      align-items: center;
      gap: 38px;
    }}

    .beacon-legend {{
      flex: 1;
      display: flex;
      flex-direction: column;
    }}

    .legend-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 12px 0;
      border-bottom: 1px solid rgba(148, 163, 184, 0.1);
    }}

    .legend-row:first-child {{
      padding-top: 2px;
    }}

    .legend-row:last-child {{
      border-bottom: none;
      padding-bottom: 2px;
    }}

    .legend-left {{
      display: flex;
      align-items: center;
      gap: 13px;
      font-size: 18.5px;
      color: #E2E8F0;
      font-weight: 500;
    }}

    .legend-row.muted .legend-left {{
      color: #94A3B8;
      font-weight: 400;
    }}

    .dot {{
      width: 10px;
      height: 10px;
      border-radius: 999px;
      flex-shrink: 0;
      display: inline-block;
    }}

    .legend-right {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}

    .delta-chip {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13px;
      font-weight: 600;
      color: #34D399;
      background: rgba(16, 185, 129, 0.13);
      border: 1px solid rgba(52, 211, 153, 0.25);
      padding: 3px 9px;
      border-radius: 6px;
      white-space: nowrap;
    }}

    .delta-chip.amber {{
      color: #FBBF24;
      background: rgba(245, 158, 11, 0.14);
      border-color: rgba(251, 191, 36, 0.28);
    }}

    .delta-sub {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      color: #94A3B8;
      white-space: nowrap;
    }}

    .legend-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 24px;
      font-weight: 600;
      color: #F8FAFC;
      min-width: 36px;
      text-align: right;
    }}

    .legend-row.muted .legend-num {{
      color: #94A3B8;
    }}

    .leader-list {{
      display: flex;
      flex-direction: column;
      gap: 13px;
    }}

    .leader-row {{
      display: flex;
      align-items: center;
      gap: 16px;
    }}

    .leader-rank {{
      font-family: "JetBrains Mono", monospace;
      font-size: 14px;
      font-weight: 600;
      color: #60A5FA;
      width: 24px;
      flex-shrink: 0;
    }}

    .leader-meta {{
      width: 445px;
      flex-shrink: 0;
    }}

    .leader-name {{
      font-size: 17px;
      font-weight: 600;
      color: #F8FAFC;
      line-height: 1.2;
    }}

    .leader-sub {{
      font-size: 13.5px;
      color: #94A3B8;
      line-height: 1.3;
      margin-top: 2px;
    }}

    .leader-track {{
      flex: 1;
      height: 10px;
      border-radius: 999px;
      background: #1E293B;
      overflow: hidden;
    }}

    .leader-fill {{
      height: 100%;
      border-radius: 999px;
      background: #3B82F6;
    }}

    .leader-score {{
      width: 78px;
      text-align: right;
      font-family: "JetBrains Mono", monospace;
      font-size: 18px;
      font-weight: 600;
      color: #F8FAFC;
      flex-shrink: 0;
    }}

    .leader-score span {{
      font-size: 13px;
      color: #64748B;
      font-weight: 500;
    }}

    /* Slide 2 Chart + Cool Findings */
    .chart-legend-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 11px;
      margin-top: 6px;
      border-top: 1px solid #F1F5F9;
      font-size: 14px;
      color: #475569;
    }}

    .chart-legend-items {{
      display: flex;
      align-items: center;
      gap: 24px;
    }}

    .chart-leg {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-weight: 500;
      white-space: nowrap;
    }}

    .chart-leg strong {{
      font-family: "JetBrains Mono", monospace;
      color: #0F172A;
      font-weight: 600;
    }}

    .finding-stack {{
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}

    .finding-card {{
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 16px;
      padding: 15px 22px 15px 24px;
      display: flex;
      align-items: flex-start;
      gap: 18px;
      position: relative;
      overflow: hidden;
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
    }}

    .finding-card::before {{
      content: "";
      position: absolute;
      left: 0;
      top: 0;
      bottom: 0;
      width: 4px;
      background: #2563EB;
    }}

    .finding-card.emerald::before {{
      background: #10B981;
    }}

    .finding-card.amber::before {{
      background: #F59E0B;
    }}

    .finding-stat {{
      width: 132px;
      flex-shrink: 0;
    }}

    .finding-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 24px;
      font-weight: 700;
      color: #0F172A;
      line-height: 1.1;
      white-space: nowrap;
    }}

    .finding-tag {{
      font-family: "JetBrains Mono", monospace;
      font-size: 12px;
      font-weight: 600;
      color: #64748B;
      margin-top: 4px;
      white-space: nowrap;
    }}

    .finding-body {{
      flex: 1;
    }}

    .finding-title {{
      font-size: 17.5px;
      font-weight: 600;
      color: #0F172A;
      margin-bottom: 3px;
    }}

    .finding-desc {{
      font-size: 15px;
      line-height: 1.4;
      color: #475569;
    }}

    .finding-desc strong {{
      color: #0F172A;
      font-weight: 600;
    }}

    /* Slide 3 Gap KPIs + Segment Breakdown */
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 18px;
    }}

    .kpi-card {{
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 22px 22px 22px 22px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
    }}

    .kpi-label {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      color: #64748B;
      text-transform: uppercase;
      letter-spacing: 0.03em;
      margin-bottom: 10px;
    }}

    .kpi-value {{
      font-family: "JetBrains Mono", monospace;
      font-size: 40px;
      font-weight: 700;
      color: #0F172A;
      line-height: 1.05;
      margin-bottom: 10px;
      letter-spacing: -0.02em;
    }}

    .kpi-value .denom {{
      font-size: 21px;
      font-weight: 500;
      color: #94A3B8;
    }}

    .kpi-desc {{
      font-size: 15.2px;
      line-height: 1.42;
      color: #475569;
    }}

    .kpi-desc strong {{
      color: #0F172A;
      font-weight: 600;
    }}

    .seg-key-inline {{
      display: flex;
      align-items: center;
      gap: 14px;
      font-family: "JetBrains Mono", monospace;
      font-size: 12.5px;
      color: #64748B;
      white-space: nowrap;
      flex-shrink: 0;
    }}

    .seg-key-item {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }}

    .seg-list {{
      display: flex;
      flex-direction: column;
      gap: 16px;
      margin-top: 6px;
    }}

    .seg-row {{
      display: flex;
      align-items: center;
      gap: 16px;
    }}

    .seg-meta {{
      width: 318px;
      flex-shrink: 0;
    }}

    .seg-name {{
      font-size: 16.5px;
      font-weight: 600;
      color: #0F172A;
    }}

    .seg-count {{
      font-family: "JetBrains Mono", monospace;
      font-size: 14px;
      font-weight: 500;
      color: #64748B;
    }}

    .seg-detail {{
      font-family: "JetBrains Mono", monospace;
      font-size: 12.3px;
      color: #64748B;
      margin-top: 2px;
      white-space: nowrap;
    }}

    .seg-bar {{
      flex: 1;
      height: 18px;
      border-radius: 6px;
      overflow: hidden;
      display: flex;
      background: #E2E8F0;
      gap: 2px;
    }}

    .seg-pct {{
      width: 106px;
      text-align: right;
      font-family: "JetBrains Mono", monospace;
      font-size: 15px;
      font-weight: 600;
      flex-shrink: 0;
      white-space: nowrap;
    }}

    .seg-pct-high {{
      color: #B45309;
    }}

    .seg-pct-low {{
      color: #334155;
    }}

    .seg-foot {{
      margin-top: 18px;
      padding-top: 14px;
      border-top: 1px solid #F1F5F9;
      font-size: 14.5px;
      line-height: 1.42;
      color: #475569;
    }}

    .seg-foot strong {{
      color: #0F172A;
      font-weight: 600;
    }}

    /* Slide 4 Dark Monday Cadence + CTA */
    .repro-row {{
      display: flex;
      align-items: flex-start;
      gap: 24px;
      padding: 21px 0;
      border-bottom: 1px solid rgba(148, 163, 184, 0.12);
    }}

    .repro-row:first-child {{
      padding-top: 4px;
    }}

    .repro-row:last-child {{
      border-bottom: none;
      padding-bottom: 4px;
    }}

    .repro-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 17px;
      font-weight: 600;
      color: #60A5FA;
      padding-top: 3px;
      width: 32px;
      flex-shrink: 0;
    }}

    .repro-title {{
      font-size: 21px;
      font-weight: 600;
      color: #F8FAFC;
      margin-bottom: 6px;
    }}

    .repro-desc {{
      font-size: 17px;
      line-height: 1.46;
      color: #94A3B8;
    }}

    .repro-desc strong {{
      color: #E2E8F0;
      font-weight: 600;
    }}

    .cta-box {{
      background: #F8FAFC;
      border-radius: 18px;
      padding: 24px 32px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      text-decoration: none;
      color: #0F172A;
    }}

    .cta-left {{
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}

    .cta-kicker {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      color: #2563EB;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}

    .cta-main {{
      font-family: "JetBrains Mono", monospace;
      font-size: 27px;
      font-weight: 700;
      color: #0F172A;
      letter-spacing: -0.01em;
    }}

    .cta-sub {{
      font-size: 15.5px;
      color: #475569;
      font-weight: 500;
    }}

    .cta-btn {{
      background: #2563EB;
      color: #FFFFFF;
      font-family: "Plus Jakarta Sans", sans-serif;
      font-size: 18px;
      font-weight: 600;
      padding: 15px 24px;
      border-radius: 12px;
      display: flex;
      align-items: center;
      gap: 10px;
      flex-shrink: 0;
    }}

    /* Takeaway Banner */
    .takeaway {{
      display: flex;
      align-items: baseline;
      gap: 22px;
      padding: 16px 26px;
      border-radius: 12px;
      position: relative;
      overflow: hidden;
      margin-bottom: 16px;
    }}

    .takeaway::before {{
      content: "";
      position: absolute;
      left: 0;
      top: 0;
      bottom: 0;
      width: 4px;
    }}

    .slide-dark .takeaway {{
      background: #101A31;
      border: 1px solid rgba(96, 165, 250, 0.24);
    }}

    .slide-dark .takeaway::before {{
      background: #3B82F6;
    }}

    .slide-light .takeaway {{
      background: #EFF6FF;
      border: 1px solid #DBEAFE;
    }}

    .slide-light .takeaway::before {{
      background: #2563EB;
    }}

    .takeaway-label {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      flex-shrink: 0;
      width: 118px;
      white-space: nowrap;
    }}

    .slide-dark .takeaway-label {{
      color: #60A5FA;
    }}

    .slide-light .takeaway-label {{
      color: #1D4ED8;
    }}

    .takeaway-text {{
      font-size: 17px;
      line-height: 1.4;
      font-weight: 500;
    }}

    .slide-dark .takeaway-text {{
      color: #E2E8F0;
    }}

    .slide-light .takeaway-text {{
      color: #0F172A;
    }}

    .takeaway-text a {{
      color: inherit;
      text-decoration: underline;
      text-underline-offset: 3px;
    }}

    /* Slide Footer */
    .slide-footer {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 14.5px;
      color: #64748B;
    }}

    .slide-footer .mono {{
      font-family: "JetBrains Mono", monospace;
    }}

    .slide-footer a {{
      color: inherit;
      text-decoration: none;
    }}
  </style>
</head>
<body>

  <!-- SLIDE 1: MEASURABLE PROGRESS -->
  <section class="slide slide-dark">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#1E3A8A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="top-right">
        <a class="top-domain" href="https://payerlantern.org/">payerlantern.org</a>
        <div class="page-num">01 / 04</div>
      </div>
    </div>

    <div class="eyebrow">CMS-0057-F ePA telemetry · Year-end 2026</div>
    <h1 class="headline">Measurable progress: {m['active_signals']} of {m['total_audited']} major US health plans now show public ePA signals</h1>
    <p class="subhead">Active prior-auth readiness climbed from {m['base_signals']} to {m['active_signals']} plans since {e(m['base_date_short'])} — covering {e(m['active_lives_str'])} of {e(m['deep_enrollment_str'])} regulated lives ({m['active_lives_pct']}%)</p>

    <div class="body-area">
      <div class="card-dark">
        <div class="card-head-row">
          <div class="card-title-dark">Payer ePA Readiness Beacon · {m['total_audited']} audited plans ({m['deep_share_pct']}% US share)</div>
          <div class="card-pill-dark">+{m['active_signals'] - m['base_signals']} active plans since {e(m['base_date_short'])}</div>
        </div>

        <div class="beacon-grid">
          {beacon_ring_svg(m)}
          <div class="beacon-legend">
            <div class="legend-row">
              <div class="legend-left"><span class="dot" style="background:#10B981;"></span>Public FHIR ePA specs</div>
              <div class="legend-right">
                <span class="delta-chip">{m['base_doc']} &rarr; {m['doc_count']} ({e(m['doc_mult_str'])})</span>
                <span class="legend-num">{m['doc_count']}</span>
              </div>
            </div>
            <div class="legend-row">
              <div class="legend-left"><span class="dot" style="background:#F59E0B;"></span>2027 portal &amp; guide previews</div>
              <div class="legend-right">
                <span class="delta-chip amber">{m['base_prev']} &rarr; {m['prev_count']} ({e(m['prev_mult_str'])})</span>
                <span class="legend-num">{m['prev_count']}</span>
              </div>
            </div>
            <div class="legend-row">
              <div class="legend-left"><span class="dot" style="background:#60A5FA;"></span>Hub, EHR, or Early Adopter</div>
              <div class="legend-right">
                <span class="delta-sub">{e(m['hub_lives_str'])} lives</span>
                <span class="legend-num">{m['hub_count']}</span>
              </div>
            </div>
            <div class="legend-row muted">
              <div class="legend-left"><span class="dot" style="background:#475569;"></span>No public ePA signal yet</div>
              <div class="legend-right">
                <span class="delta-sub">{e(m['silent_lives_str'])} lives</span>
                <span class="legend-num">{m['undisclosed_count']}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="card-dark">
        <div class="card-head-row">
          <div class="card-title-dark">Size isn’t destiny — Top CMS-0057-F Readiness Scores</div>
          <div class="card-meta-nowrap">45 ePA · 25 Hub · 15 FHIR · 15 Dev</div>
        </div>
        <div class="leader-list">
          {''.join(leader_rows_html)}
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Find Yours</div>
      <div class="takeaway-text">Agile MA, Blue, and Medi-Cal plans match or outscore national carriers — look up your payer at <a href="https://payerlantern.org/">payerlantern.org</a></div>
    </div>

    <div class="slide-footer">
      <div>{_fmt_int(m['total_parent_orgs'])} regulated parent orgs · {_fmt_int(m['total_plan_aliases'])} plan aliases</div>
      <div class="mono">Snapshot {e(m['snapshot_date'])} UTC</div>
    </div>
  </section>

  <!-- SLIDE 2: YEAR-END ACCELERATION -->
  <section class="slide slide-light">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#0F172A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="top-right">
        <a class="top-domain" href="https://payerlantern.org/changes/">payerlantern.org/changes</a>
        <div class="page-num">02 / 04</div>
      </div>
    </div>

    <div class="eyebrow">Year-end acceleration · Same {m['total_audited']}-plan cohort ({e(m['base_date_short'])} &rarr; {e(m['latest_date_short'])})</div>
    <h1 class="headline">A late-December sprint doubled 2027 previews and nearly quadrupled FHIR specs</h1>
    <p class="subhead">{m['posture_changed_latest']} health plans shifted FHIR ePA posture in the final 72 hours of 2026 as companion PDFs and gateways went live</p>

    <div class="body-area">
      <div class="card-light">
        <div class="card-head-row">
          <div class="card-title-light">Active CMS-0057-F ePA signals across {m['total_audited']} deep-audited plans</div>
          <div class="card-pill-light">+{m['sprint_net_signals']} active plans ({e(m['prev_date_short'])} &rarr; {e(m['latest_date_short'])})</div>
        </div>
        {sprint_chart_svg}
        <div class="chart-legend-bar">
          <div class="chart-legend-items">
            <span class="chart-leg"><span class="dot" style="background:#10B981;"></span>FHIR specs <strong>{m['base_doc']} &rarr; {m['doc_count']}</strong></span>
            <span class="chart-leg"><span class="dot" style="background:#F59E0B;"></span>2027 previews <strong>{m['base_prev']} &rarr; {m['prev_count']}</strong></span>
            <span class="chart-leg"><span class="dot" style="background:#2563EB;"></span>Hub / EHR / EA <strong>{m['hub_count']}</strong></span>
          </div>
          <span style="font-family:'JetBrains Mono',monospace; font-size:12.5px; color:#64748B; white-space:nowrap;">6 December sweeps</span>
        </div>
      </div>

      <div class="finding-stack">
        <div class="finding-card emerald">
          <div class="finding-stat">
            <div class="finding-num">+{m['sprint_new_specs']} specs</div>
            <div class="finding-tag">FINAL 72 HOURS</div>
          </div>
          <div class="finding-body">
            <div class="finding-title">Five year-end Da Vinci CRD / DTR / PAS launches</div>
            <div class="finding-desc"><strong>Devoted Health, Florida Blue, Community Health Group (CA), CHRISTUS Health Plan, and BCBS South Carolina</strong> joined BCBSRI, UHC, Blue KC, Aetna, Blue Shield CA, and Blue Cross NC ({m['doc_count']}/{m['total_audited']} total).</div>
          </div>
        </div>

        <div class="finding-card amber">
          <div class="finding-stat">
            <div class="finding-num">PDF + API</div>
            <div class="finding-tag">HIDDEN SIGNALS</div>
          </div>
          <div class="finding-body">
            <div class="finding-title">Disclosures shipped in companion PDFs &amp; sub-portals, not homepages</div>
            <div class="finding-desc">Main developer homepages often stayed untouched while payers published <strong>5-to-27-page PDF companion guides</strong> (BCBSM v0.1 Availity guide, Blue KC, CHRISTUS Edifecs, Triple-S) and embedded OpenAPI specs (Florida Blue).</div>
          </div>
        </div>

        <div class="finding-card">
          <div class="finding-stat">
            <div class="finding-num">1 of {m['total_audited']}</div>
            <div class="finding-tag">UNIFIED UM</div>
          </div>
          <div class="finding-body">
            <div class="finding-title">Standout implementations from regional &amp; safety-net plans</div>
            <div class="finding-desc">San Diego Medi-Cal plan <strong>Community Health Group (+56 pts to 68/100)</strong> stood up a live unauthenticated OnyxOS FHIR ePA server, while <strong>Devoted Health (73/100)</strong> became the first plan to unify all delegated specialty UM partners behind one FHIR gateway.</div>
          </div>
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Changelog</div>
      <div class="takeaway-text">Inspect every newly discovered portal URL, PDF companion guide, and score delta at <a href="https://payerlantern.org/changes/">payerlantern.org/changes</a></div>
    </div>

    <div class="slide-footer">
      <div>Primary-source HTTP/FHIR probes &amp; 1-hop subpage / sitemap / PDF audits</div>
      <div class="mono"><a href="https://payerlantern.org/">payerlantern.org</a></div>
    </div>
  </section>

  <!-- SLIDE 3: MORE THAN HALF STILL SILENT -->
  <section class="slide slide-light">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#0F172A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="top-right">
        <a class="top-domain" href="https://payerlantern.org/">payerlantern.org</a>
        <div class="page-num">03 / 04</div>
      </div>
    </div>

    <div class="eyebrow">The transparency gap · {_fmt_int(m['total_parent_orgs'])} regulated parent orgs &amp; {m['total_audited']} deep-audited plans</div>
    <h1 class="headline">Even after the year-end surge, more than half of payers show no public ePA activity</h1>
    <p class="subhead">{m['uni_silent_pct']}% of regulated parent organizations nationwide — and {m['own_site_silent_pct']}% of audited plans on their own sites — publish zero ePA specs or 2027 timeline</p>

    <div class="body-area">
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Nationwide registry</div>
          <div class="kpi-value">{m['uni_silent_orgs']}<span class="denom">/{_fmt_int(m['total_parent_orgs'])}</span></div>
          <div class="kpi-desc"><strong>{m['uni_silent_pct']}% of regulated parent orgs</strong> ({_fmt_int(m['total_plan_aliases'])} plan aliases) show zero public ePA docs or open PA-hub listings</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Silent on own site</div>
          <div class="kpi-value">{m['own_site_silent']}<span class="denom">/{m['total_audited']}</span></div>
          <div class="kpi-desc"><strong>{m['own_site_silent_pct']}% publish zero ePA docs</strong> on their own websites ({m['undisclosed_count']} show no public signal anywhere; {m['hub_count']} hub/EHR only)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">FHIR CPT rule lists</div>
          <div class="kpi-value">{m['cpt_count']}<span class="denom">/{m['total_audited']}</span></div>
          <div class="kpi-desc"><strong>Zero plans</strong> publish machine-readable PA procedure lists; <strong>{m['delegated_um_count']}/{m['total_audited']}</strong> carve specialty PA out to Carelon, EviCore, or Evolent</div>
        </div>
      </div>

      <div class="card-light">
        <div class="card-head-row">
          <div class="card-title-light">Where silence concentrates across {m['total_audited']} audited plans</div>
          <div class="seg-key-inline">
            <span class="seg-key-item"><span class="dot" style="background:#10B981;"></span>Specs</span>
            <span class="seg-key-item"><span class="dot" style="background:#F59E0B;"></span>Previews</span>
            <span class="seg-key-item"><span class="dot" style="background:#2563EB;"></span>Hub/EHR</span>
            <span class="seg-key-item"><span class="dot" style="background:#CBD5E1;"></span>Silent</span>
          </div>
        </div>
        <div class="seg-list">
          {''.join(segment_rows_html)}
        </div>
        <div class="seg-foot">
          <strong>Why the gap?</strong> Medicaid MCOs and provider-sponsored plans account for <strong>{m['mco_idn_silent_share_pct']}% ({m['mco_idn_silent']} of {m['undisclosed_count']})</strong> of zero-signal audited plans — state-contracted MCOs phase in across staggered 2027 contract rating periods, while NDA- or login-gated vendor portals remain invisible to public probes.
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Check Now</div>
      <div class="takeaway-text">Is your health plan publishing specs, routing through Availity or OnyxOS, or still dark? Check at <a href="https://payerlantern.org/">payerlantern.org</a></div>
    </div>

    <div class="slide-footer">
      <div>CMS-0057-F covers MA, Medicaid/CHIP, and FFM QHPs (commercial ERISA exempt)</div>
      <div class="mono">Snapshot {e(m['snapshot_date'])} UTC</div>
    </div>
  </section>

  <!-- SLIDE 4: WEEKLY MONDAY SWEEPS & CTA -->
  <section class="slide slide-dark">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#1E3A8A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="top-right">
        <a class="top-domain" href="https://payerlantern.org/">payerlantern.org</a>
        <div class="page-num">04 / 04</div>
      </div>
    </div>

    <div class="eyebrow">Weekly public telemetry · Every Monday in 2027</div>
    <h1 class="headline">Jan 1 is the starting line. Open Lantern sweeps every Monday — come find your payer.</h1>
    <p class="subhead">Automated Monday probes track live FHIR endpoints, developer portals, companion PDFs, and clearinghouse rosters across the US</p>

    <div class="body-area">
      <div class="card-dark">
        <div class="repro-row">
          <div class="repro-num">01</div>
          <div>
            <div class="repro-title">Find your payer in seconds</div>
            <div class="repro-desc">Search <strong>{_fmt_int(m['total_parent_orgs'])} regulated parent organizations</strong>, <strong>{_fmt_int(m['total_plan_aliases'])} plan aliases</strong>, and <strong>{m['total_audited']} deep-audited dossiers</strong> by state, Medicare/Medicaid/QHP program, clearinghouse hub, or delegated UM vendor.</div>
          </div>
        </div>
        <div class="repro-row">
          <div class="repro-num">02</div>
          <div>
            <div class="repro-title">Follow every Monday sweep</div>
            <div class="repro-desc">Every Monday morning, Open Lantern re-probes endpoints, crawls portals and provider bulletins, refreshes Availity &amp; OnyxOS/Safhir rosters, and publishes SHA-256 diffs + RSS alerts at <strong>payerlantern.org/changes</strong>.</div>
          </div>
        </div>
        <div class="repro-row">
          <div class="repro-num">03</div>
          <div>
            <div class="repro-title">Payer or EHR vendor? Correct the Record</div>
            <div class="repro-desc">We never crawl behind logins or NDAs. If your public FHIR ePA guide, endpoint, or hub listing just went live, submit the URL directly on any payer dossier — <strong>accountless and verified in the next sweep</strong>.</div>
          </div>
        </div>
      </div>

      <a class="cta-box" href="https://payerlantern.org/">
        <div class="cta-left">
          <div class="cta-kicker">Open Data · CC BY 4.0 · Zero Login</div>
          <div class="cta-main">payerlantern.org</div>
          <div class="cta-sub">Search your health plan, download CSV/Parquet/JSON, or subscribe to Monday diffs</div>
        </div>
        <div class="cta-btn">Find Your Payer <span>&#8599;</span></div>
      </a>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Every Monday</div>
      <div class="takeaway-text">Bookmark <a href="https://payerlantern.org/">payerlantern.org</a> — new 2027 rollouts, companion guides, and score movers land every Monday</div>
    </div>

    <div class="slide-footer">
      <div class="mono"><a href="https://github.com/muhammadc/open-lantern-payers">github.com/muhammadc/open-lantern-payers</a></div>
      <div class="mono">Inspired by ONC Lantern · CC BY 4.0</div>
    </div>
  </section>

</body>
</html>
"""



def build_og_card_html(m: dict) -> str:
    tot = max(1, m["total_audited"])
    r = 66.0
    c = 2.0 * math.pi * r
    seg_doc = (m["doc_count"] / tot) * c
    seg_prev = (m["prev_count"] / tot) * c
    seg_hub = (m["hub_count"] / tot) * c
    off_doc = 0.0
    off_prev = -seg_doc
    off_hub = -(seg_doc + seg_prev)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500;6..72,600&family=Plus+Jakarta+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      width: 1200px;
      height: 630px;
      background: #FAFAFA;
      color: #0F172A;
      font-family: "Plus Jakarta Sans", -apple-system, sans-serif;
      padding: 44px 56px 38px 56px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      overflow: hidden;
    }}
    .top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 14px;
      font-size: 23px;
    }}
    .brand strong {{ font-weight: 700; color: #0F172A; }}
    .brand span {{ font-weight: 400; color: #475569; }}
    .pill {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      color: #92400E;
      border: 1px solid #FDE68A;
      background: #FFFBEB;
      padding: 9px 18px;
      border-radius: 999px;
      letter-spacing: 0.01em;
    }}
    .main {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 48px;
      margin: 14px 0 8px 0;
    }}
    .left {{ flex: 1.15; }}
    .eyebrow {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      color: #2563EB;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      margin-bottom: 16px;
    }}
    h1 {{
      font-family: "Newsreader", Georgia, serif;
      font-size: 41px;
      font-weight: 500;
      line-height: 1.12;
      letter-spacing: -0.02em;
      color: #0F172A;
      margin-bottom: 18px;
    }}
    .lead {{
      font-size: 18.5px;
      line-height: 1.48;
      color: #475569;
      max-width: 560px;
    }}
    .card {{
      width: 462px;
      flex-shrink: 0;
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 24px 26px 22px 26px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04), 0 10px 26px -12px rgba(15, 23, 42, 0.08);
    }}
    .card-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-family: "JetBrains Mono", monospace;
      font-size: 12.5px;
      margin-bottom: 18px;
    }}
    .card-eyebrow {{
      color: #2563EB;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      font-weight: 600;
    }}
    .card-badge {{ color: #64748B; font-weight: 500; }}
    .card-body {{
      display: flex;
      align-items: center;
      gap: 22px;
      padding-bottom: 18px;
      border-bottom: 1px solid #E2E8F0;
    }}
    .legend {{
      flex: 1;
      display: flex;
      flex-direction: column;
      gap: 13px;
    }}
    .row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 15px;
      color: #0F172A;
      font-weight: 500;
    }}
    .row.muted {{ color: #64748B; font-weight: 400; }}
    .row-l {{ display: flex; align-items: center; gap: 10px; }}
    .dot {{ width: 8px; height: 8px; border-radius: 999px; }}
    .row-n {{
      font-family: "JetBrains Mono", monospace;
      font-weight: 600;
      font-size: 16px;
      color: #0F172A;
    }}
    .row.muted .row-n {{ color: #64748B; }}
    .card-foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 15px;
      font-size: 13px;
      color: #64748B;
    }}
    .card-foot strong {{
      font-family: "JetBrains Mono", monospace;
      color: #0F172A;
      font-weight: 600;
    }}
    .foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 16px;
      border-top: 1px solid #E2E8F0;
      font-size: 15px;
      color: #64748B;
    }}
    .foot-url {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16.5px;
      font-weight: 600;
      color: #2563EB;
    }}
  </style>
</head>
<body>
  <div class="top">
    <div class="brand">
      {lantern_logo_svg("#0F172A")}
      <div><strong>Open Lantern</strong> <span>for Payers</span></div>
    </div>
    <div class="pill">{m['deep_share_pct']}% US Regulated Lives · Snapshot {m['snapshot_date']}</div>
  </div>

  <div class="main">
    <div class="left">
      <div class="eyebrow">CMS-0057-F PRIOR AUTHORIZATION MONITOR</div>
      <h1>Only {m['doc_count']} of {m['total_audited']} US health plans publish open FHIR ePA specs. Others route through hubs, closed EHR pilots; {m['undisclosed_count']} are unannounced.</h1>
      <p class="lead">Weekly primary-source CMS-0057-F audits ({m['deep_enrollment_str']} regulated lives) across {m['total_audited']} major plans, {m['total_hubs']} hubs, and {_fmt_int(m['total_parent_orgs'])} parent orgs.</p>
    </div>

    <div class="card">
      <div class="card-head">
        <span class="card-eyebrow">PAYER ePA READINESS BEACON</span>
        <span class="card-badge">{m['total_audited']} Deep Audited</span>
      </div>
      <div class="card-body">
        <svg viewBox="0 0 164 164" width="156" height="156" xmlns="http://www.w3.org/2000/svg">
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#E2E8F0" stroke-width="11" />
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#10B981" stroke-width="11" stroke-linecap="butt"
            stroke-dasharray="{seg_doc:.2f} {c:.2f}" stroke-dashoffset="{off_doc:.2f}" transform="rotate(-90 82 82)" />
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#F59E0B" stroke-width="11" stroke-linecap="butt"
            stroke-dasharray="{seg_prev:.2f} {c:.2f}" stroke-dashoffset="{off_prev:.2f}" transform="rotate(-90 82 82)" />
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#2563EB" stroke-width="11" stroke-linecap="butt"
            stroke-dasharray="{seg_hub:.2f} {c:.2f}" stroke-dashoffset="{off_hub:.2f}" transform="rotate(-90 82 82)" />
          <circle cx="82" cy="82" r="53" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1" />
          <g transform="translate(69, 44) scale(0.8)">
            <circle cx="16" cy="4.2" r="2.1" fill="none" stroke="#2563EB" stroke-width="1.5" />
            <path d="M10.5 10.2C10.5 7.2 12.8 6 16 6C19.2 6 21.5 7.2 21.5 10.2" fill="none" stroke="#475569" stroke-width="1.5" stroke-linecap="round" />
            <path d="M11.5 11H20.5L21.5 13H10.5L11.5 11Z" fill="#0F172A" />
            <path d="M11.2 13H20.8C21.8 16.8 21.8 21.2 20.8 25H11.2C10.2 21.2 10.2 16.8 11.2 13Z" fill="#1E3A8A" stroke="#2563EB" stroke-width="1.2" />
            <path d="M16 15.1C17.7 17.3 18.4 18.9 18.4 20.4C18.4 21.9 17.3 23.1 16 23.1C14.7 23.1 13.6 21.9 13.6 20.4C13.6 18.9 14.3 17.3 16 15.1Z" fill="#FBBF24" />
            <path d="M16 17.6C16.8 18.7 17.2 19.5 17.2 20.4C17.2 21.2 16.7 21.8 16 21.8C15.3 21.8 14.8 21.2 14.8 20.4C14.8 19.5 15.2 18.7 16 17.6Z" fill="#FEF3C7" />
            <rect x="9.8" y="25" width="12.4" height="2.3" rx="1" fill="#0F172A" />
            <path d="M11 27.3H21L22.3 30.2H9.7L11 27.3Z" fill="#2563EB" />
          </g>
          <text x="82" y="96" text-anchor="middle" fill="#0F172A" font-family="'JetBrains Mono', monospace" font-size="14.5" font-weight="700">{m['active_signals']}/{m['total_audited']} active</text>
          <text x="82" y="111" text-anchor="middle" fill="#64748B" font-family="'JetBrains Mono', monospace" font-size="8.2" font-weight="600" letter-spacing="0.4">CMS-0057-F SIGNALS</text>
        </svg>
        <div class="legend">
          <div class="row"><span class="row-l"><span class="dot" style="background:#10B981;"></span>Portal FHIR Specs</span><span class="row-n">{m['doc_count']}</span></div>
          <div class="row"><span class="row-l"><span class="dot" style="background:#F59E0B;"></span>Portal Preview</span><span class="row-n">{m['prev_count']}</span></div>
          <div class="row"><span class="row-l"><span class="dot" style="background:#2563EB;"></span>Hub / EHR / EA</span><span class="row-n">{m['hub_count']}</span></div>
          <div class="row muted"><span class="row-l"><span class="dot" style="background:#94A3B8;"></span>Undisclosed</span><span class="row-n">{m['undisclosed_count']}</span></div>
        </div>
      </div>
      <div class="card-foot">
        <span><strong>{_fmt_int(m['total_parent_orgs'])}</strong> parent orgs</span>
        <span><strong>{_fmt_int(m['total_plan_aliases'])}</strong> aliases</span>
        <span><strong>{m['open_plannet']}</strong> open Plan-Net</span>
      </div>
    </div>
  </div>

  <div class="foot">
    <div>Inspired by ONC Lantern · Open Data (CC BY 4.0)</div>
    <div class="foot-url">payerlantern.org</div>
  </div>
</body>
</html>
"""


def _build_changes_signal_chart_svg(series: list[dict], width: int = 410, height: int = 166) -> str:
    """Render a crisp light-theme stacked-column SVG showing active CMS-0057-F ePA signal progression."""
    epa_pts = [s for s in (series or []) if s.get("has_epa")]
    if not epa_pts:
        return ""
    # Show up to the 6 most recent ePA-tracked snapshots for clean legibility
    pts = epa_pts[-6:]
    totals = [
        int(s.get("fhir_docs") or 0)
        + int(s.get("preview_docs") or 0)
        + int(s.get("hub_ehr_signal") or 0)
        for s in pts
    ]
    max_total = max(totals) if totals else 1
    y_max = max(10, int(math.ceil(max_total / 10.0) * 10))

    pad_left = 8
    pad_right = 8
    pad_top = 32
    pad_bottom = 26
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom
    n = len(pts)
    slot_w = plot_w / max(1, n)
    bar_w = min(46.0, slot_w * 0.56)

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">',
    ]
    # Subtle horizontal gridlines
    for frac in (0.0, 0.5, 1.0):
        gy = pad_top + plot_h * (1.0 - frac)
        parts.append(
            f'<line x1="{pad_left}" y1="{gy:.1f}" x2="{width - pad_right}" y2="{gy:.1f}" '
            f'stroke="#E2E8F0" stroke-width="1" />'
        )

    for i, s in enumerate(pts):
        doc_n = int(s.get("fhir_docs") or 0)
        prev_n = int(s.get("preview_docs") or 0)
        hub_n = int(s.get("hub_ehr_signal") or 0)
        tot = doc_n + prev_n + hub_n
        cx = pad_left + slot_w * i + slot_w / 2.0
        bx = cx - bar_w / 2.0
        is_latest = i == n - 1

        # Bottom-to-top stack: Hub/EHR (cobalt), Portal Preview (amber), Public FHIR Specs (emerald)
        h_hub = (hub_n / y_max) * plot_h
        h_prev = (prev_n / y_max) * plot_h
        h_doc = (doc_n / y_max) * plot_h

        y_base = pad_top + plot_h
        y_hub = y_base - h_hub
        y_prev = y_hub - h_prev
        y_doc = y_prev - h_doc

        # Subtle highlight halo behind latest column (enclosing total label cleanly)
        if is_latest:
            halo_top = max(4.0, y_doc - 24.0)
            parts.append(
                f'<rect x="{bx - 7:.1f}" y="{halo_top:.1f}" width="{bar_w + 14:.1f}" '
                f'height="{y_base - halo_top:.1f}" rx="8" fill="#EFF6FF" '
                f'stroke="#BFDBFE" stroke-width="1" />'
            )

        opacity = "1" if is_latest else "0.74"
        if h_hub > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_hub:.1f}" width="{bar_w:.1f}" height="{h_hub:.1f}" '
                f'fill="#2563EB" fill-opacity="{opacity}" />'
            )
        if h_prev > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_prev:.1f}" width="{bar_w:.1f}" height="{h_prev:.1f}" '
                f'fill="#F59E0B" fill-opacity="{opacity}" />'
            )
        if h_doc > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_doc:.1f}" width="{bar_w:.1f}" height="{max(3.0, h_doc):.1f}" '
                f'rx="2" fill="#10B981" fill-opacity="{opacity}" />'
            )

        # Total label above bar
        tot_fill = "#0F172A" if is_latest else "#64748B"
        tot_wt = "700" if is_latest else "500"
        parts.append(
            f'<text x="{cx:.1f}" y="{y_doc - 7:.1f}" text-anchor="middle" fill="{tot_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="12.5" font-weight="{tot_wt}">{tot}</text>'
        )

        # Short MM-DD date label below baseline
        run_id = str(s.get("run_id") or "")
        short_dt = run_id[5:] if len(run_id) >= 10 else run_id
        dt_fill = "#2563EB" if is_latest else "#64748B"
        dt_wt = "600" if is_latest else "400"
        parts.append(
            f'<text x="{cx:.1f}" y="{height - 7}" text-anchor="middle" fill="{dt_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="11.5" font-weight="{dt_wt}">{short_dt}</text>'
        )

    parts.append("</svg>")
    return "\n        ".join(parts)


def build_changes_og_card_html(digest: dict) -> str:
    """Build 1200x630 Open Graph / Twitter social card HTML for /changes/ in Editorial Minimalist light theme."""
    pulse = digest.get("pulse") or {}
    latest = digest.get("latest") or {}
    series = digest.get("series") or []
    groups = latest.get("groups") or {}

    latest_run = str(pulse.get("latest_run") or latest.get("to_run") or "")
    prev_run = str(pulse.get("prev_run") or latest.get("from_run") or "")
    total_runs = int(digest.get("total_runs") or len(series) or 0)

    deep_n = int(pulse.get("deep_payers") or 0)
    uni_n = int(pulse.get("regulated_orgs") or 0)
    hubs_n = int(pulse.get("hubs_tracked") or 0)
    open_pn = int(pulse.get("open_plannet") or 0)
    doc_n = int(pulse.get("public_fhir_epa_specs") or 0)
    prev_n = int(pulse.get("preview_epa") or 0)
    hub_n = int(pulse.get("hub_ehr_signal") or 0)

    epa_moved = len(groups.get("epa_specs") or [])
    reach_moved = len(groups.get("reachability") or [])
    attr_moved = len(groups.get("attribution") or [])
    posture_changed = int(latest.get("epa_posture_changed_count") or epa_moved)

    epa_pts = [s for s in series if s.get("has_epa")]
    first_epa_run = str(epa_pts[0].get("run_id") or "") if epa_pts else ""
    first_epa_total = (
        int(epa_pts[0].get("fhir_docs") or 0)
        + int(epa_pts[0].get("preview_docs") or 0)
        + int(epa_pts[0].get("hub_ehr_signal") or 0)
        if epa_pts
        else 0
    )
    latest_epa_total = doc_n + prev_n + hub_n
    signal_delta = latest_epa_total - first_epa_total
    delta_str = f"+{signal_delta} signals" if signal_delta > 0 else f"{signal_delta} signals"
    range_short = (
        f"{first_epa_run[5:]} → {latest_run[5:]}"
        if len(first_epa_run) >= 10 and len(latest_run) >= 10
        else f"{total_runs} runs"
    )

    if posture_changed == 0:
        headline = "0 new public FHIR ePA specs detected in the latest audit."
    elif posture_changed == 1:
        headline = "1 payer changed FHIR ePA posture in the latest audit."
    else:
        headline = f"{posture_changed} payers changed FHIR ePA posture in the latest audit."

    chart_svg = _build_changes_signal_chart_svg(series, width=410, height=166)
    pill_text = (
        f"{prev_run} → {latest_run} · {total_runs} Runs"
        if prev_run and latest_run
        else f"Snapshot {latest_run} · {total_runs} Runs"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500;6..72,600&family=Plus+Jakarta+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      width: 1200px;
      height: 630px;
      background: #FAFAFA;
      color: #0F172A;
      font-family: "Plus Jakarta Sans", -apple-system, sans-serif;
      padding: 44px 56px 38px 56px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      overflow: hidden;
    }}
    .top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 14px;
      font-size: 23px;
    }}
    .brand strong {{ font-weight: 700; color: #0F172A; }}
    .brand span {{ font-weight: 400; color: #475569; }}
    .pill {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      color: #92400E;
      border: 1px solid #FDE68A;
      background: #FFFBEB;
      padding: 9px 18px;
      border-radius: 999px;
      letter-spacing: 0.01em;
    }}
    .main {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 48px;
      margin: 14px 0 8px 0;
    }}
    .left {{ flex: 1.15; }}
    .eyebrow {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 600;
      color: #2563EB;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      margin-bottom: 16px;
    }}
    h1 {{
      font-family: "Newsreader", Georgia, serif;
      font-size: 46px;
      font-weight: 500;
      line-height: 1.1;
      letter-spacing: -0.02em;
      color: #0F172A;
      margin-bottom: 18px;
    }}
    .lead {{
      font-size: 18.5px;
      line-height: 1.48;
      color: #475569;
      max-width: 560px;
      margin-bottom: 24px;
    }}
    .diff-strip {{
      display: flex;
      gap: 12px;
      flex-wrap: nowrap;
    }}
    .diff-chip {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 10px;
      padding: 9px 14px;
      font-size: 14px;
      color: #475569;
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }}
    .diff-chip strong {{
      font-family: "JetBrains Mono", monospace;
      font-size: 15px;
      font-weight: 700;
      color: #0F172A;
    }}
    .card {{
      width: 462px;
      flex-shrink: 0;
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 22px 26px 20px 26px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04), 0 10px 26px -12px rgba(15, 23, 42, 0.08);
    }}
    .card-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-family: "JetBrains Mono", monospace;
      font-size: 12px;
      margin-bottom: 10px;
    }}
    .card-eyebrow {{
      color: #2563EB;
      letter-spacing: 0.08em;
      font-weight: 600;
    }}
    .card-delta {{
      color: #166534;
      background: #F0FDF4;
      border: 1px solid #BBF7D0;
      padding: 3px 9px;
      border-radius: 999px;
      font-weight: 600;
      font-size: 11.5px;
    }}
    .chart-wrap {{
      display: flex;
      justify-content: center;
      padding-bottom: 12px;
      border-bottom: 1px solid #E2E8F0;
    }}
    .legend-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 13px 0;
      border-bottom: 1px solid #E2E8F0;
      font-size: 13px;
      color: #475569;
    }}
    .leg-item {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
    }}
    .leg-item strong {{
      font-family: "JetBrains Mono", monospace;
      color: #0F172A;
      font-weight: 600;
    }}
    .dot {{ width: 8px; height: 8px; border-radius: 999px; display: inline-block; }}
    .card-foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 13px;
      font-size: 13px;
      color: #64748B;
    }}
    .card-foot strong {{
      font-family: "JetBrains Mono", monospace;
      color: #0F172A;
      font-weight: 600;
    }}
    .foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 16px;
      border-top: 1px solid #E2E8F0;
      font-size: 15px;
      color: #64748B;
    }}
    .foot-url {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16.5px;
      font-weight: 600;
      color: #2563EB;
    }}
  </style>
</head>
<body>
  <div class="top">
    <div class="brand">
      {lantern_logo_svg("#0F172A")}
      <div><strong>Open Lantern</strong> <span>for Payers</span></div>
    </div>
    <div class="pill">{pill_text}</div>
  </div>

  <div class="main">
    <div class="left">
      <div class="eyebrow">WEEKLY MANDATE PULSE · CHANGELOG</div>
      <h1>{headline}</h1>
      <p class="lead">Longitudinal CMS-0057-F diffs tracking FHIR ePA specs, live endpoints, and hub rosters across {deep_n} major plans and {_fmt_int(uni_n)} regulated parent orgs.</p>
      <div class="diff-strip">
        <div class="diff-chip"><span class="dot" style="background:#10B981;"></span><strong>{epa_moved}</strong> ePA spec</div>
        <div class="diff-chip"><span class="dot" style="background:#2563EB;"></span><strong>{reach_moved}</strong> endpoint</div>
        <div class="diff-chip"><span class="dot" style="background:#F59E0B;"></span><strong>{attr_moved}</strong> hub / UM</div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <span class="card-eyebrow">ACTIVE ePA SIGNALS ({range_short})</span>
        <span class="card-delta">{delta_str}</span>
      </div>
      <div class="chart-wrap">
        {chart_svg}
      </div>
      <div class="legend-row">
        <span class="leg-item"><span class="dot" style="background:#10B981;"></span>Specs <strong>{doc_n}</strong></span>
        <span class="leg-item"><span class="dot" style="background:#F59E0B;"></span>Preview <strong>{prev_n}</strong></span>
        <span class="leg-item"><span class="dot" style="background:#2563EB;"></span>Hub / EHR <strong>{hub_n}</strong></span>
      </div>
      <div class="card-foot">
        <span><strong>{deep_n}</strong> deep audited</span>
        <span><strong>{open_pn}</strong> open Plan-Net</span>
        <span><strong>{hubs_n}</strong> hubs</span>
      </div>
    </div>
  </div>

  <div class="foot">
    <div>Inspired by ONC Lantern · Open Data (CC BY 4.0)</div>
    <div class="foot-url">payerlantern.org/changes/</div>
  </div>
</body>
</html>
"""


def render_assets(
    carousel_html: str,
    og_html: str,
    pdf_path: Path,
    og_paths: list[Path],
    changes_og_html: str | None = None,
    changes_og_path: Path | None = None,
) -> None:
    from playwright.sync_api import sync_playwright

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        # 1. Render 4-slide 4:5 LinkedIn carousel PDF
        page = browser.new_page(viewport={"width": 1080, "height": 1350})
        page.set_content(carousel_html, wait_until="networkidle")
        page.evaluate("() => document.fonts.ready")
        page.pdf(
            path=str(pdf_path),
            width="1080px",
            height="1350px",
            print_background=True,
            prefer_css_page_size=True,
            margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
        )
        page.close()

        # 2. Render 1200x630 Open Graph card PNG (2400x1260 @2x, palette-optimized)
        def _optimize_og_png(raw_png: bytes) -> bytes:
            import io
            from PIL import Image

            with Image.open(io.BytesIO(raw_png)) as im:
                rgb = im.convert("RGB")
                pal = rgb.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
                out_buf = io.BytesIO()
                pal.save(out_buf, format="PNG", optimize=True)
                return out_buf.getvalue()

        og_page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=2)
        og_page.set_content(og_html, wait_until="networkidle")
        og_page.evaluate("() => document.fonts.ready")
        png_bytes = _optimize_og_png(og_page.screenshot(type="png"))
        for out_p in og_paths:
            out_p.write_bytes(png_bytes)
        og_page.close()

        # 3. Render 1200x630 /changes/ Open Graph card PNG
        if changes_og_html and changes_og_path is not None:
            changes_og_path.parent.mkdir(parents=True, exist_ok=True)
            chg_page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=2)
            chg_page.set_content(changes_og_html, wait_until="networkidle")
            chg_page.evaluate("() => document.fonts.ready")
            changes_og_path.write_bytes(_optimize_og_png(chg_page.screenshot(type="png")))
            chg_page.close()

        browser.close()


def main() -> int:
    metrics = load_metrics()
    carousel_html = build_html(metrics)
    og_html = build_og_card_html(metrics)
    og_paths = [ROOT / "web" / "og-card.png", ROOT / "web" / "og-image.png"]

    changes_og_html = None
    changes_og_path = ROOT / "web" / "changes" / "og-card.png"
    history_path = ROOT / "web" / "data" / "history.json"
    if history_path.is_file():
        digest = (json.loads(history_path.read_text(encoding="utf-8")) or {}).get("changes_digest")
        if digest:
            changes_og_html = build_changes_og_card_html(digest)

    render_assets(carousel_html, og_html, OUTPUT_PDF_PATH, og_paths, changes_og_html, changes_og_path)
    size_kb = OUTPUT_PDF_PATH.stat().st_size / 1024.0
    og_kb = og_paths[0].stat().st_size / 1024.0
    chg_msg = ""
    if changes_og_html and changes_og_path.is_file():
        chg_msg = f" & changes/og-card.png ({changes_og_path.stat().st_size / 1024.0:.1f} KB)"
    print(
        f"Generated {OUTPUT_PDF_PATH.relative_to(ROOT)} ({size_kb:.1f} KB) & og-card.png ({og_kb:.1f} KB){chg_msg} — "
        f"{metrics['active_signals']}/{metrics['total_audited']} ePA signals "
        f"({metrics['doc_count']} specs, {metrics['prev_count']} previews, "
        f"{metrics['hub_count']} hub/EHR/EA, {metrics['undisclosed_count']} undisclosed), "
        f"{metrics['deep_enrollment_str']} ({metrics['deep_share_pct']}%), "
        f"{metrics['total_parent_orgs']} orgs, {metrics['open_plannet']}/{metrics['total_audited']} open Plan-Net, "
        f"snapshot {metrics['snapshot_date']}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
