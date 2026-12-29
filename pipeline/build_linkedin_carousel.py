#!/usr/bin/env python3
"""Generate the 6-slide 4:5 LinkedIn carousel PDF from live Open Lantern telemetry.

Reads web/data/dataset.json and web/research-feed.json so all metrics, payer lists,
delegated UM counts, and snapshot dates stay synchronized with payerlantern.org.
Renders web/media/open-lantern-linkedin-carousel.pdf via Headless Chromium (Playwright)
with clickable hyperlinks and exact Editorial Minimalist typography.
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
OUTPUT_PDF_PATH = ROOT / "web" / "media" / "open-lantern-linkedin-carousel.pdf"


def _fmt_int(n: int) -> str:
    return f"{int(n):,}"


def _fmt_millions(n: int) -> str:
    return f"{n / 1_000_000:.1f}M"


def _short_payer_name(display_name: str, payer_id: str) -> str:
    short_map = {
        "uhc-optum": "UHC",
        "aetna": "Aetna",
        "wellmark-bcbs": "Wellmark",
        "healthspring": "HealthSpring",
        "sharp-health-plan": "Sharp",
        "alliance-health": "Alliance",
        "commonwealth-care-alliance": "CCA",
        "caresource": "CareSource",
        "bcbs-nc": "Blue Cross NC",
        "bcbs-rhode-island": "BCBSRI",
        "humana": "Humana",
        "horizon-bcbsnj": "Horizon BCBS NJ",
    }
    return short_map.get(payer_id, display_name)


def load_metrics() -> dict:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    research_feed = json.loads(RESEARCH_FEED_PATH.read_text(encoding="utf-8"))

    payers = dataset["payers"]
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

    doc_payers = [
        p for p in payers if (p.get("epa_depth") or {}).get("disclosure_tier") == "fhir_documented"
    ]
    prev_payers = [
        p for p in payers if (p.get("epa_depth") or {}).get("disclosure_tier") == "preview_documented"
    ]
    hub_payers = [
        p
        for p in payers
        if (p.get("epa_depth") or {}).get("disclosure_tier")
        not in ("fhir_documented", "preview_documented")
        and has_hub_signal(p)
    ]

    total_audited = int(headline["total_payers_audited"])
    doc_count = len(doc_payers)
    prev_count = len(prev_payers)
    hub_count = len(hub_payers)
    active_signals = doc_count + prev_count + hub_count
    undisclosed_count = max(0, total_audited - active_signals)

    posture = headline["posture_counts"]
    open_plannet = int(headline["open_data_payers"])
    cpt_count = int(epa_summary["machine_readable_cpt_disclosed"])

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

    # Illustrative health plan scores
    payer_by_id = {p["payer_id"]: p for p in payers}
    illustrative = [
        (
            "CareSource",
            "Open portal specs + live API",
            int(payer_by_id["caresource"]["open_lantern_score"]),
            "#2563EB",
        ),
        (
            "UnitedHealthcare",
            "2027 preview + Epic CRD + live API",
            int(payer_by_id["uhc-optum"]["open_lantern_score"]),
            "#2563EB",
        ),
        (
            "Humana",
            "athenahealth/Availity + live API",
            int(payer_by_id["humana"]["open_lantern_score"]),
            "#60A5FA",
        ),
        (
            "Horizon BCBS NJ",
            "Availity PA hub; gated public API",
            int(payer_by_id["horizon-bcbsnj"]["open_lantern_score"]),
            "#94A3B8",
        ),
    ]

    illustrative.sort(key=lambda row: -row[2])

    snapshot_date = str(dataset.get("generated_at_utc", ""))[:10]
    live_probes = uni_summary.get("live_probes", {})

    # Order previews cleanly for readability: UHC, Aetna, Wellmark, HealthSpring, Sharp
    preview_order = ["uhc-optum", "aetna", "wellmark-bcbs", "healthspring", "sharp-health-plan"]
    prev_names = [
        _short_payer_name(payer_by_id[pid]["display_name"], pid)
        for pid in preview_order
        if pid in payer_by_id
        and (payer_by_id[pid].get("epa_depth") or {}).get("disclosure_tier") == "preview_documented"
    ]
    for p in prev_payers:
        sn = _short_payer_name(p["display_name"], p["payer_id"])
        if sn not in prev_names:
            prev_names.append(sn)

    doc_order = ["caresource", "bcbs-nc", "bcbs-rhode-island"]
    doc_names = [
        _short_payer_name(payer_by_id[pid]["display_name"], pid)
        for pid in doc_order
        if pid in payer_by_id
        and (payer_by_id[pid].get("epa_depth") or {}).get("disclosure_tier") == "fhir_documented"
    ]
    for p in doc_payers:
        sn = _short_payer_name(p["display_name"], p["payer_id"])
        if sn not in doc_names:
            doc_names.append(sn)

    return {
        "total_audited": total_audited,
        "doc_count": doc_count,
        "prev_count": prev_count,
        "hub_count": hub_count,
        "active_signals": active_signals,
        "undisclosed_count": undisclosed_count,
        "doc_names": ", ".join(doc_names),
        "prev_names": ", ".join(prev_names),
        "deep_enrollment_str": _fmt_millions(int(uni_summary["deep_audited_enrollment"])),
        "deep_share_pct": uni_summary["deep_audited_enrollment_share_pct"],
        "total_parent_orgs": int(uni_summary["total_parent_orgs"]),
        "total_plan_aliases": int(uni_summary["total_plan_aliases"]),
        "open_plannet": open_plannet,
        "a3_count": int(posture["A3"]),
        "a2_count": int(posture["A2"]),
        "a1_count": int(posture["A1"]),
        "a0_count": int(posture["A0"]),
        "u_count": int(posture.get("U", 0)),
        "cpt_count": cpt_count,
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
        "illustrative_scores": illustrative,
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
    r = 104.0
    c = 2.0 * math.pi * r
    seg_doc = (m["doc_count"] / tot) * c
    seg_prev = (m["prev_count"] / tot) * c
    seg_hub = (m["hub_count"] / tot) * c
    off_doc = 0.0
    off_prev = -seg_doc
    off_hub = -(seg_doc + seg_prev)

    return f"""<svg viewBox="0 0 260 260" width="256" height="256" xmlns="http://www.w3.org/2000/svg">
  <circle cx="130" cy="130" r="{r:.0f}" fill="none" stroke="#242C3D" stroke-width="18" />
  <circle cx="130" cy="130" r="{r:.0f}" fill="none" stroke="#10B981" stroke-width="18" stroke-linecap="butt"
    stroke-dasharray="{seg_doc:.2f} {c:.2f}" stroke-dashoffset="{off_doc:.2f}" transform="rotate(-90 130 130)" />
  <circle cx="130" cy="130" r="{r:.0f}" fill="none" stroke="#F59E0B" stroke-width="18" stroke-linecap="butt"
    stroke-dasharray="{seg_prev:.2f} {c:.2f}" stroke-dashoffset="{off_prev:.2f}" transform="rotate(-90 130 130)" />
  <circle cx="130" cy="130" r="{r:.0f}" fill="none" stroke="#60A5FA" stroke-width="18" stroke-linecap="butt"
    stroke-dasharray="{seg_hub:.2f} {c:.2f}" stroke-dashoffset="{off_hub:.2f}" transform="rotate(-90 130 130)" />
  <circle cx="130" cy="130" r="82" fill="#101727" stroke="rgba(148,163,184,0.16)" stroke-width="1.2" />
  <g transform="translate(114, 73)">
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
  <text x="130" y="144" text-anchor="middle" fill="#F8FAFC" font-family="'JetBrains Mono', monospace" font-size="31" font-weight="600" letter-spacing="-0.8">{m['active_signals']}/{m['total_audited']}</text>
  <text x="130" y="168" text-anchor="middle" fill="#94A3B8" font-family="'Plus Jakarta Sans', sans-serif" font-size="16" font-weight="500">ePA signals</text>
</svg>"""


def build_html(m: dict) -> str:
    e = html.escape
    tot = m["total_audited"]
    pct_doc = (m["doc_count"] / tot) * 100
    pct_prev = (m["prev_count"] / tot) * 100
    pct_hub = (m["hub_count"] / tot) * 100

    score_rows_html = []
    for name, subtitle, score, color in m["illustrative_scores"]:
        score_rows_html.append(
            f"""<div class="score-row">
              <div class="score-meta">
                <div class="score-name">{e(name)}</div>
                <div class="score-sub">{e(subtitle)}</div>
              </div>
              <div class="score-bar-track">
                <div class="score-bar-fill" style="width: {score}%; background: {color};"></div>
              </div>
              <div class="score-val">{score}/100</div>
            </div>"""
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Open Lantern for Payers — CMS-0057-F ePA Readiness Telemetry</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,500;0,6..72,600;1,6..72,500&family=Plus+Jakarta+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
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
      padding: 56px 72px 48px 72px;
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
      padding-bottom: 22px;
      border-bottom: 1px solid rgba(148, 163, 184, 0.16);
      margin-bottom: 44px;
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

    .page-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16px;
      font-weight: 500;
      color: #64748B;
      letter-spacing: 0.02em;
    }}

    /* Eyebrow, Headline, Subhead */
    .eyebrow {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16px;
      font-weight: 500;
      color: #60A5FA;
      margin-bottom: 16px;
      letter-spacing: 0.01em;
    }}

    .slide-light .eyebrow {{
      color: #2563EB;
    }}

    .headline {{
      font-family: "Newsreader", Georgia, serif;
      font-size: 52px;
      font-weight: 500;
      line-height: 1.09;
      letter-spacing: -0.02em;
      margin-bottom: 18px;
      color: #F8FAFC;
    }}

    .slide-light .headline {{
      color: #0F172A;
    }}

    .subhead {{
      font-size: 20px;
      line-height: 1.45;
      font-weight: 400;
      color: #94A3B8;
      max-width: 920px;
    }}

    .slide-light .subhead {{
      color: #475569;
    }}

    .body-area {{
      flex: 1;
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 22px;
      margin: 22px 0 24px 0;
    }}

    /* Cards */
    .card-dark {{
      background: #111726;
      border: 1px solid rgba(148, 163, 184, 0.14);
      border-radius: 18px;
      padding: 34px 38px;
    }}

    .card-light {{
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 30px 36px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
    }}

    /* Slide 1 Beacon Card */
    .beacon-header {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      margin-bottom: 34px;
    }}

    .beacon-title {{
      font-size: 21px;
      font-weight: 600;
      color: #F8FAFC;
    }}

    .beacon-meta {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16px;
      color: #94A3B8;
    }}

    .beacon-grid {{
      display: flex;
      align-items: center;
      gap: 54px;
      padding: 12px 0 36px 14px;
      border-bottom: 1px solid rgba(148, 163, 184, 0.12);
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
      padding: 20px 0;
      border-bottom: 1px solid rgba(148, 163, 184, 0.09);
    }}

    .legend-row:first-child {{
      padding-top: 6px;
    }}

    .legend-row:last-child {{
      border-bottom: none;
      padding-bottom: 6px;
    }}

    .legend-left {{
      display: flex;
      align-items: center;
      gap: 16px;
      font-size: 22px;
      color: #CBD5E1;
      font-weight: 400;
    }}

    .legend-row.muted .legend-left {{
      color: #94A3B8;
    }}

    .dot {{
      width: 11px;
      height: 11px;
      border-radius: 999px;
      flex-shrink: 0;
    }}

    .legend-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 28px;
      font-weight: 600;
      color: #F8FAFC;
    }}

    .legend-row.muted .legend-num {{
      color: #94A3B8;
    }}

    .beacon-foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 24px;
      font-size: 18px;
      color: #94A3B8;
    }}

    .beacon-foot strong {{
      font-family: "JetBrains Mono", monospace;
      font-weight: 600;
      color: #F8FAFC;
    }}

    /* Slide 2 Stacked Distribution & 3 KPIs */
    .card-kicker {{
      font-family: "JetBrains Mono", monospace;
      font-size: 15px;
      color: #64748B;
      margin-bottom: 18px;
    }}

    .dist-bar {{
      display: flex;
      height: 48px;
      border-radius: 10px;
      overflow: hidden;
      background: #E2E8F0;
      gap: 3px;
      margin-bottom: 26px;
    }}

    .dist-seg {{
      height: 100%;
    }}

    .dist-grid {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 20px;
    }}

    .dist-col-num {{
      display: flex;
      align-items: center;
      gap: 10px;
      font-family: "JetBrains Mono", monospace;
      font-size: 27px;
      font-weight: 600;
      color: #0F172A;
      margin-bottom: 8px;
    }}

    .dist-col-title {{
      font-size: 17.5px;
      font-weight: 600;
      color: #0F172A;
      margin-bottom: 5px;
    }}

    .dist-col-sub {{
      font-size: 14.5px;
      line-height: 1.4;
      color: #64748B;
    }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 22px;
    }}

    .kpi-card {{
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 28px 26px 30px 26px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
    }}

    .kpi-label {{
      font-size: 17px;
      font-weight: 500;
      color: #475569;
      margin-bottom: 14px;
    }}

    .kpi-value {{
      font-family: "JetBrains Mono", monospace;
      font-size: 48px;
      font-weight: 600;
      color: #0F172A;
      line-height: 1.05;
      margin-bottom: 16px;
      letter-spacing: -0.02em;
    }}

    .kpi-value .denom {{
      font-size: 23px;
      font-weight: 500;
      color: #94A3B8;
    }}

    .kpi-desc {{
      font-size: 16.5px;
      line-height: 1.45;
      color: #475569;
    }}

    /* Slide 3 Hub Tiers */
    .hub-card {{
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 30px 36px;
      display: flex;
      align-items: flex-start;
      gap: 34px;
      position: relative;
      overflow: hidden;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
    }}

    .hub-card.accent-green::before {{
      content: "";
      position: absolute;
      left: 0;
      top: 0;
      bottom: 0;
      width: 5px;
      background: #10B981;
    }}

    .hub-left {{
      width: 176px;
      flex-shrink: 0;
    }}

    .hub-ratio {{
      font-family: "JetBrains Mono", monospace;
      font-size: 40px;
      font-weight: 600;
      color: #0F172A;
      line-height: 1.05;
      margin-bottom: 8px;
    }}

    .hub-ratio .denom {{
      font-size: 21px;
      font-weight: 500;
      color: #94A3B8;
    }}

    .hub-tag {{
      font-family: "JetBrains Mono", monospace;
      font-size: 14px;
      font-weight: 500;
      color: #64748B;
      white-space: nowrap;
    }}

    .hub-card.accent-green .hub-tag {{
      color: #059669;
    }}

    .hub-right {{
      flex: 1;
    }}

    .hub-title {{
      font-size: 22px;
      font-weight: 600;
      color: #0F172A;
      margin-bottom: 9px;
    }}

    .hub-list {{
      font-size: 18px;
      line-height: 1.46;
      color: #1E293B;
      margin-bottom: 9px;
    }}

    .hub-note {{
      font-size: 15.5px;
      line-height: 1.42;
      color: #64748B;
    }}

    /* Slide 4 Milestones + Delegated UM Table */
    .milestones-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 32px;
    }}

    .milestone-date {{
      display: flex;
      align-items: center;
      gap: 10px;
      font-family: "JetBrains Mono", monospace;
      font-size: 16.5px;
      font-weight: 600;
      margin-bottom: 14px;
    }}

    .milestone-title {{
      font-size: 20px;
      font-weight: 600;
      color: #0F172A;
      margin-bottom: 10px;
    }}

    .milestone-desc {{
      font-size: 17px;
      line-height: 1.48;
      color: #475569;
    }}

    .um-table {{
      width: 100%;
      border-collapse: collapse;
    }}

    .um-table th {{
      text-align: left;
      font-size: 16px;
      font-weight: 500;
      color: #64748B;
      padding: 0 0 14px 0;
      border-bottom: 1px solid #E2E8F0;
    }}

    .um-table th:last-child,
    .um-table td:last-child {{
      text-align: right;
    }}

    .um-table td {{
      padding: 17px 0;
      border-bottom: 1px solid #F1F5F9;
      font-size: 18px;
      vertical-align: middle;
    }}

    .um-table tr:last-child td {{
      border-bottom: none;
      padding-bottom: 4px;
    }}

    .um-vendor {{
      font-weight: 600;
      color: #0F172A;
      width: 28%;
      padding-right: 16px;
    }}

    .um-scope {{
      color: #475569;
      width: 56%;
      padding-right: 16px;
    }}

    .um-count {{
      font-family: "JetBrains Mono", monospace;
      font-weight: 600;
      font-size: 20px;
      color: #0F172A;
      white-space: nowrap;
    }}

    .um-count.muted {{
      font-weight: 500;
      font-size: 16.5px;
      color: #64748B;
    }}

    /* Slide 5 Rubric & Illustrative Scores */
    .rubric-bar {{
      display: flex;
      height: 15px;
      border-radius: 999px;
      overflow: hidden;
      gap: 3px;
      margin-bottom: 20px;
    }}

    .rubric-list {{
      display: flex;
      flex-direction: column;
    }}

    .rubric-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 13px 0;
      border-bottom: 1px solid #F1F5F9;
      font-size: 18.5px;
    }}

    .rubric-row:last-child {{
      border-bottom: none;
      padding-bottom: 2px;
    }}

    .rubric-left {{
      display: flex;
      align-items: center;
      gap: 14px;
      color: #1E293B;
      font-weight: 500;
    }}

    .rubric-pts {{
      font-family: "JetBrains Mono", monospace;
      font-weight: 600;
      font-size: 18px;
      color: #0F172A;
    }}

    .score-list {{
      display: flex;
      flex-direction: column;
      gap: 20px;
      margin-top: 4px;
    }}

    .score-row {{
      display: flex;
      align-items: center;
      gap: 24px;
    }}

    .score-meta {{
      width: 245px;
      flex-shrink: 0;
    }}

    .score-name {{
      font-size: 19px;
      font-weight: 600;
      color: #0F172A;
      margin-bottom: 3px;
    }}

    .score-sub {{
      font-size: 14.5px;
      color: #64748B;
    }}

    .score-bar-track {{
      flex: 1;
      height: 12px;
      border-radius: 999px;
      background: #F1F5F9;
      overflow: hidden;
    }}

    .score-bar-fill {{
      height: 100%;
      border-radius: 999px;
    }}

    .score-val {{
      width: 82px;
      text-align: right;
      font-family: "JetBrains Mono", monospace;
      font-size: 20px;
      font-weight: 600;
      color: #0F172A;
      flex-shrink: 0;
    }}

    /* Slide 6 Dark Reproducibility + CTA */
    .repro-row {{
      display: flex;
      align-items: flex-start;
      gap: 28px;
      padding: 26px 0;
      border-bottom: 1px solid rgba(148, 163, 184, 0.12);
    }}

    .repro-row:first-child {{
      padding-top: 6px;
    }}

    .repro-row:last-child {{
      border-bottom: none;
      padding-bottom: 6px;
    }}

    .repro-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 18px;
      font-weight: 600;
      color: #60A5FA;
      padding-top: 3px;
      width: 34px;
      flex-shrink: 0;
    }}

    .repro-title {{
      font-size: 22px;
      font-weight: 600;
      color: #F8FAFC;
      margin-bottom: 8px;
    }}

    .repro-desc {{
      font-size: 18px;
      line-height: 1.5;
      color: #94A3B8;
    }}

    .cta-pill {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      background: #F8FAFC;
      color: #0F172A;
      text-decoration: none;
      border-radius: 16px;
      padding: 24px 34px;
      font-family: "JetBrains Mono", monospace;
      font-size: 26px;
      font-weight: 600;
      letter-spacing: -0.01em;
    }}

    .cta-arrow {{
      color: #2563EB;
      font-size: 28px;
      line-height: 1;
    }}

    /* Takeaway Banner */
    .takeaway {{
      display: flex;
      align-items: baseline;
      gap: 32px;
      padding: 22px 30px;
      border-radius: 12px;
      position: relative;
      overflow: hidden;
      margin-bottom: 24px;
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
      border: 1px solid rgba(96, 165, 250, 0.22);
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
      font-size: 16px;
      font-weight: 600;
      flex-shrink: 0;
      width: 92px;
    }}

    .slide-dark .takeaway-label {{
      color: #60A5FA;
    }}

    .slide-light .takeaway-label {{
      color: #1D4ED8;
    }}

    .takeaway-text {{
      font-size: 19px;
      line-height: 1.44;
      font-weight: 500;
    }}

    .slide-dark .takeaway-text {{
      color: #E2E8F0;
    }}

    .slide-light .takeaway-text {{
      color: #0F172A;
    }}

    /* Slide Footer */
    .slide-footer {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 15.5px;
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

  <!-- SLIDE 1: DARK COVER -->
  <section class="slide slide-dark">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#1E3A8A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="page-num">01 / 06</div>
    </div>

    <div class="eyebrow">CMS-0057-F ePA telemetry · Dec 2026</div>
    <h1 class="headline">{m['active_signals']} of {m['total_audited']} major US health plans show public ePA signals ahead of Jan 1, 2027</h1>
    <p class="subhead">Only {m['doc_count']} publish open FHIR ePA specs on their own portal; {m['hub_count']} rely on hubs or EHR rollouts</p>

    <div class="body-area">
      <div class="card-dark">
        <div class="beacon-header">
          <div class="beacon-title">Payer ePA Readiness Beacon</div>
          <div class="beacon-meta">{e(m['deep_enrollment_str'])} regulated lives · {m['deep_share_pct']}% US share</div>
        </div>

        <div class="beacon-grid">
          {beacon_ring_svg(m)}
          <div class="beacon-legend">
            <div class="legend-row">
              <div class="legend-left"><span class="dot" style="background:#10B981;"></span>Public portal FHIR specs</div>
              <div class="legend-num">{m['doc_count']}</div>
            </div>
            <div class="legend-row">
              <div class="legend-left"><span class="dot" style="background:#F59E0B;"></span>Portal preview for 2027</div>
              <div class="legend-num">{m['prev_count']}</div>
            </div>
            <div class="legend-row">
              <div class="legend-left"><span class="dot" style="background:#60A5FA;"></span>Hub, EHR, or Early Adopter</div>
              <div class="legend-num">{m['hub_count']}</div>
            </div>
            <div class="legend-row muted">
              <div class="legend-left"><span class="dot" style="background:#475569;"></span>Undisclosed publicly</div>
              <div class="legend-num">{m['undisclosed_count']}</div>
            </div>
          </div>
        </div>

        <div class="beacon-foot">
          <div><strong>{_fmt_int(m['total_parent_orgs'])}</strong> regulated parent orgs indexed</div>
          <div><strong>{_fmt_int(m['total_plan_aliases'])}</strong> plan aliases mapped</div>
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Takeaway</div>
      <div class="takeaway-text">Most observable ePA readiness sits on shared hubs and EHR rollouts rather than open payer portals</div>
    </div>

    <div class="slide-footer">
      <div>Inspired by ONC Lantern · CC BY 4.0</div>
      <div class="mono">Snapshot {e(m['snapshot_date'])} UTC</div>
    </div>
  </section>

  <!-- SLIDE 2: PRIMARY-SOURCE TELEMETRY -->
  <section class="slide slide-light">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#0F172A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="page-num">02 / 06</div>
    </div>

    <div class="eyebrow">Primary-source telemetry · {m['total_audited']} audited health plans</div>
    <h1 class="headline">Open FHIR ePA documentation lags hub activity and Plan-Net APIs</h1>
    <p class="subhead">Weekly HTTP/FHIR probes and portal audits across {e(m['deep_enrollment_str'])} regulated lives</p>

    <div class="body-area">
      <div class="card-light">
        <div class="card-kicker">CMS-0057-F readiness distribution across {m['total_audited']} audited health plans</div>
        <div class="dist-bar">
          <div class="dist-seg" style="width: {pct_doc:.2f}%; background: #10B981;"></div>
          <div class="dist-seg" style="width: {pct_prev:.2f}%; background: #D97706;"></div>
          <div class="dist-seg" style="width: {pct_hub:.2f}%; background: #2563EB;"></div>
        </div>
        <div class="dist-grid">
          <div>
            <div class="dist-col-num"><span class="dot" style="background:#10B981;"></span>{m['doc_count']}</div>
            <div class="dist-col-title">Open portal specs</div>
            <div class="dist-col-sub">{e(m['doc_names'])}</div>
          </div>
          <div>
            <div class="dist-col-num"><span class="dot" style="background:#D97706;"></span>{m['prev_count']}</div>
            <div class="dist-col-title">2027 previews</div>
            <div class="dist-col-sub">{e(m['prev_names'])}</div>
          </div>
          <div>
            <div class="dist-col-num"><span class="dot" style="background:#2563EB;"></span>{m['hub_count']}</div>
            <div class="dist-col-title">Hub / EHR / EA</div>
            <div class="dist-col-sub">Availity, OnyxOS, EHRs</div>
          </div>
          <div>
            <div class="dist-col-num"><span class="dot" style="background:#CBD5E1;"></span>{m['undisclosed_count']}</div>
            <div class="dist-col-title">Undisclosed</div>
            <div class="dist-col-sub">No public ePA signal</div>
          </div>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Open FHIR ePA specs</div>
          <div class="kpi-value">{m['doc_count']}<span class="denom">/{m['total_audited']}</span></div>
          <div class="kpi-desc">Publish verifiable CRD, DTR, or PAS docs on their own portal</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">FHIR CPT procedure lists</div>
          <div class="kpi-value">{m['cpt_count']}<span class="denom">/{m['total_audited']}</span></div>
          <div class="kpi-desc">No health plan publishes machine-readable PA procedure scopes</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Open Plan-Net APIs</div>
          <div class="kpi-value">{m['open_plannet']}<span class="denom">/{m['total_audited']}</span></div>
          <div class="kpi-desc">{m['a3_count']} open, {m['a2_count']} quirk; {m['a1_count']} metadata; {m['a0_count']} gated; {m['u_count']} unmapped</div>
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Takeaway</div>
      <div class="takeaway-text">Zero audited health plans publish FHIR prior-auth procedure lists today, leaving practices dependent on portals and hubs</div>
    </div>

    <div class="slide-footer">
      <div>Source: Automated HTTP/FHIR probes &amp; developer portal audits</div>
      <div class="mono"><a href="https://muhammadc.github.io/open-lantern-payers/">muhammadc.github.io/open-lantern-payers</a></div>
    </div>
  </section>

  <!-- SLIDE 3: VISIBILITY BOUNDARY -->
  <section class="slide slide-light">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#0F172A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="page-num">03 / 06</div>
    </div>

    <div class="eyebrow">Visibility boundary · {m['total_hubs']} tracked clearinghouses &amp; hubs</div>
    <h1 class="headline">Why active health plans may not appear in public ePA telemetry</h1>
    <p class="subhead">Only 2 of {m['total_hubs']} tracked hubs publish open CMS-0057-F payer rosters; private rollouts stay invisible to public probes</p>

    <div class="body-area">
      <div class="hub-card accent-green">
        <div class="hub-left">
          <div class="hub-ratio">2<span class="denom">/{m['total_hubs']}</span></div>
          <div class="hub-tag">Scraped weekly</div>
        </div>
        <div class="hub-right">
          <div class="hub-title">Open FHIR PA rosters</div>
          <div class="hub-list">Availity ({m['av_total']} plans, {m['av_pa']} PA, rolling H1 2027) · OnyxOS / Safhir ({m['ox_total']} active orgs, {m['ox_pa']} ePA incl. {m['ox_medicaid_ffs']} State Medicaid)</div>
          <div class="hub-note">Publicly verifiable rosters automatically matched to the {_fmt_int(m['total_parent_orgs'])}-org registry</div>
        </div>
      </div>

      <div class="hub-card">
        <div class="hub-left">
          <div class="hub-ratio">5<span class="denom">/{m['total_hubs']}</span></div>
          <div class="hub-tag">No public matrix</div>
        </div>
        <div class="hub-right">
          <div class="hub-title">Partner-gated &amp; bilateral FHIR hubs</div>
          <div class="hub-list">BCBSA Hub (~33 Blues) · Optum Real · Cohere Health · CoverMyMeds Medical · Epic / athenahealth / Rhyme / 1upHealth</div>
          <div class="hub-note">Active payer rollouts behind contracts, NDAs, or logins are never crawled with credentials</div>
        </div>
      </div>

      <div class="hub-card">
        <div class="hub-left">
          <div class="hub-ratio">4<span class="denom">/{m['total_hubs']}</span></div>
          <div class="hub-tag">Not scored as FHIR</div>
        </div>
        <div class="hub-right">
          <div class="hub-title">Legacy EDI X12 278 clearinghouses</div>
          <div class="hub-list">Waystar (~70M auths/yr) · Experian Health · Cognizant TriZetto · The SSI Group &amp; Inovalon</div>
          <div class="hub-note">Legacy EDI 278 and portal RPA payer lists are tracked separately from FHIR CMS&#8209;0057&#8209;F readiness</div>
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Takeaway</div>
      <div class="takeaway-text">A live health plan stays Undisclosed Publicly until a public URL or open hub listing exists — submit links via Correct the Record</div>
    </div>

    <div class="slide-footer">
      <div>{m['total_hubs']} clearinghouses &amp; multi-payer hubs tracked weekly</div>
      <div class="mono">Snapshot {e(m['snapshot_date'])} UTC</div>
    </div>
  </section>

  <!-- SLIDE 4: MILESTONES & SPECIALTY ROUTING -->
  <section class="slide slide-light">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#0F172A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="page-num">04 / 06</div>
    </div>

    <div class="eyebrow">CMS-0057-F milestones &amp; specialty routing</div>
    <h1 class="headline">Federal deadlines stagger through 2028 while specialty PA stays carved out</h1>
    <p class="subhead">Mandates phase in across Medicare Advantage, Medicaid, and providers while specialty UM routes outside core portals</p>

    <div class="body-area">
      <div class="card-light">
        <div class="milestones-grid">
          <div>
            <div class="milestone-date" style="color:#2563EB;"><span class="dot" style="background:#2563EB;"></span>Jan 1, 2027</div>
            <div class="milestone-title">Payer medical ePA APIs</div>
            <div class="milestone-desc">MA, Medicaid/CHIP FFS, and FFM QHP plans launch CRD, DTR, and PAS APIs</div>
          </div>
          <div>
            <div class="milestone-date" style="color:#D97706;"><span class="dot" style="background:#D97706;"></span>2027 rating periods</div>
            <div class="milestone-title">Medicaid MCO rollout</div>
            <div class="milestone-desc">State-contracted MCOs (Centene, Molina, regionals) align to 2027 starts</div>
          </div>
          <div>
            <div class="milestone-date" style="color:#0F172A;"><span class="dot" style="background:#0F172A;"></span>Jan 1, 2028</div>
            <div class="milestone-title">Provider ePA reporting</div>
            <div class="milestone-desc">Mandatory MIPS and hospital ePA attestation (optional in CY 2027)</div>
          </div>
        </div>
      </div>

      <div class="card-light">
        <div class="card-kicker">Delegated UM (specialty PA vendors) across {m['total_audited']} audited health plans</div>
        <table class="um-table">
          <thead>
            <tr>
              <th>Specialty PA vendor</th>
              <th>Documented carve-out scope</th>
              <th>Audited plans</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="um-vendor">Carelon Medical Benefits</td>
              <td class="um-scope">Imaging, cardiology, sleep, oncology (Elevance &amp; Blues)</td>
              <td class="um-count">{m['carelon_count']}</td>
            </tr>
            <tr>
              <td class="um-vendor">EviCore (Evernorth)</td>
              <td class="um-scope">Imaging, cardiology, radiation &amp; medical oncology, MSK</td>
              <td class="um-count">{m['evicore_count']}</td>
            </tr>
            <tr>
              <td class="um-vendor">Evolent / NIA</td>
              <td class="um-scope">Imaging, cardiac, MSK &amp; oncology</td>
              <td class="um-count">{m['evolent_count']}</td>
            </tr>
            <tr>
              <td class="um-vendor">Cohere &amp; Optum UM</td>
              <td class="um-scope">15M+ medical auths via private payer-provisioned FHIR</td>
              <td class="um-count muted">Partner-gated</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Takeaway</div>
      <div class="takeaway-text">Even when a payer launches a FHIR PA API, carved-out specialties can still require delegated UM portals unless wrapped</div>
    </div>

    <div class="slide-footer">
      <div>CMS-0057-F (89 FR 8758) · Commercial ERISA (&gt;180M lives) &amp; Rx ePA exempt</div>
      <div class="mono">42 CFR 422, 438, 457</div>
    </div>
  </section>

  <!-- SLIDE 5: SCORING METHODOLOGY -->
  <section class="slide slide-light">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#0F172A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="page-num">05 / 06</div>
    </div>

    <div class="eyebrow">Scoring methodology · {_fmt_int(m['total_parent_orgs'])} regulated organizations</div>
    <h1 class="headline">A 100-point rubric weights ePA readiness at 80% and FHIR baseline at 20%</h1>
    <p class="subhead">Deterministic scoring across portal specs, hub &amp; EHR signals, live endpoint probes, and portal discovery</p>

    <div class="body-area">
      <div class="card-light">
        <div class="card-kicker">Four-criterion weight breakdown (80 pts CMS-0057-F ePA · 20 pts FHIR &amp; portal)</div>
        <div class="rubric-bar">
          <div style="width: 45%; background: #2563EB;"></div>
          <div style="width: 35%; background: #60A5FA;"></div>
          <div style="width: 15%; background: #334155;"></div>
          <div style="width: 5%; background: #94A3B8;"></div>
        </div>
        <div class="rubric-list">
          <div class="rubric-row">
            <div class="rubric-left"><span class="dot" style="background:#2563EB;"></span>1. Public portal FHIR ePA specs (CRD, DTR, PAS)</div>
            <div class="rubric-pts">45 pts</div>
          </div>
          <div class="rubric-row">
            <div class="rubric-left"><span class="dot" style="background:#60A5FA;"></span>2. Live hub, EHR, or Early Adopter execution</div>
            <div class="rubric-pts">35 pts</div>
          </div>
          <div class="rubric-row">
            <div class="rubric-left"><span class="dot" style="background:#334155;"></span>3. Live public FHIR baseline (Plan-Net / SMA / QHP)</div>
            <div class="rubric-pts">15 pts</div>
          </div>
          <div class="rubric-row">
            <div class="rubric-left"><span class="dot" style="background:#94A3B8;"></span>4. Developer portal &amp; SMART discovery</div>
            <div class="rubric-pts">5 pts</div>
          </div>
        </div>
      </div>

      <div class="card-light">
        <div class="card-kicker">Illustrative health plan scores ({_fmt_int(m['total_orgs_probed'])} orgs evaluated · {m['total_orgs_http_probed']} probed live)</div>
        <div class="score-list">
          {''.join(score_rows_html)}
        </div>
      </div>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Takeaway</div>
      <div class="takeaway-text">Health plans active on verified hubs or EHR rollouts still earn Criterion 2 points without publishing standalone portal specs</div>
    </div>

    <div class="slide-footer">
      <div>Includes {m['medicaid_ffs_count']} State Medicaid FFS agencies &amp; {m['sma_endpoints_linked']} live-probed SMA endpoints</div>
      <div class="mono">{_fmt_int(m['total_orgs_probed'])} evaluated · {m['total_orgs_http_probed']} live-probed</div>
    </div>
  </section>

  <!-- SLIDE 6: DARK OUTRO & REPRODUCIBILITY -->
  <section class="slide slide-dark">
    <div class="top-bar">
      <div class="brand">
        {lantern_logo_svg("#1E3A8A")}
        <span><span class="brand-strong">Open Lantern</span> <span class="brand-muted">for Payers</span></span>
      </div>
      <div class="page-num">06 / 06</div>
    </div>

    <div class="eyebrow">Data sources &amp; reproducibility</div>
    <h1 class="headline">Weekly Monday runs, open CC BY 4.0 datasets, and archived provenance</h1>
    <p class="subhead">Zero PHI, no private credentials, and a reproducible pipeline anyone can audit or correct</p>

    <div class="body-area">
      <div class="card-dark">
        <div class="repro-row">
          <div class="repro-num">01</div>
          <div>
            <div class="repro-title">Weekly schedule (runs on Mondays)</div>
            <div class="repro-desc">Automated Monday runs (06:23 UTC) probe {m['total_audited']} audited plans, {m['sma_endpoints_linked']} State Medicaid endpoints, SMART discovery, and Availity &amp; OnyxOS/Safhir rosters</div>
          </div>
        </div>
        <div class="repro-row">
          <div class="repro-num">02</div>
          <div>
            <div class="repro-title">Open datasets &amp; source</div>
            <div class="repro-desc">State-by-state explorer, Parquet/JSON/CSV exports, DuckDB SQL queries, scoring code, and an accountless Correct the Record form</div>
          </div>
        </div>
        <div class="repro-row">
          <div class="repro-num">03</div>
          <div>
            <div class="repro-title">Provenance</div>
            <div class="repro-desc">Every raw HTTP probe, hub snapshot, and CMS federal registry input (MA, Medicaid MCO, PY2027 QHP) is archived with its URL, timestamp, and HTTP status</div>
          </div>
        </div>
      </div>

      <a class="cta-pill" href="https://muhammadc.github.io/open-lantern-payers/">
        <span>muhammadc.github.io/open-lantern-payers</span>
        <span class="cta-arrow">&#8599;</span>
      </a>
    </div>

    <div class="takeaway">
      <div class="takeaway-label">Takeaway</div>
      <div class="takeaway-text">All telemetry, scoring logic, and datasets are published openly under CC BY 4.0 for independent review and updates</div>
    </div>

    <div class="slide-footer">
      <div class="mono"><a href="https://github.com/muhammadc/open-lantern-payers">github.com/muhammadc/open-lantern-payers</a></div>
      <div class="mono">License CC BY 4.0</div>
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
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500;6..72,600&family=Plus+Jakarta+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      width: 1200px;
      height: 630px;
      background: radial-gradient(circle at 86% 12%, rgba(245, 158, 11, 0.14), transparent 38%),
                  radial-gradient(circle at 18% 92%, rgba(37, 99, 235, 0.16), transparent 44%),
                  #091122;
      color: #F8FAFC;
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
    .brand strong {{ font-weight: 700; color: #F8FAFC; }}
    .brand span {{ font-weight: 400; color: #93C5FD; }}
    .pill {{
      font-family: "JetBrains Mono", monospace;
      font-size: 14px;
      font-weight: 500;
      color: #FCD34D;
      border: 1px solid rgba(251, 191, 36, 0.42);
      background: rgba(251, 191, 36, 0.08);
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
      color: #60A5FA;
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
      color: #F8FAFC;
      margin-bottom: 18px;
    }}
    .lead {{
      font-size: 18.5px;
      line-height: 1.48;
      color: #94A3B8;
      max-width: 560px;
    }}
    .card {{
      width: 462px;
      flex-shrink: 0;
      background: rgba(15, 23, 42, 0.82);
      border: 1px solid rgba(148, 163, 184, 0.22);
      border-radius: 18px;
      padding: 24px 26px 22px 26px;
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
      color: #60A5FA;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      font-weight: 600;
    }}
    .card-badge {{ color: #94A3B8; }}
    .card-body {{
      display: flex;
      align-items: center;
      gap: 22px;
      padding-bottom: 18px;
      border-bottom: 1px solid rgba(148, 163, 184, 0.14);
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
      color: #E2E8F0;
    }}
    .row.muted {{ color: #94A3B8; }}
    .row-l {{ display: flex; align-items: center; gap: 10px; }}
    .dot {{ width: 8px; height: 8px; border-radius: 999px; }}
    .row-n {{
      font-family: "JetBrains Mono", monospace;
      font-weight: 600;
      font-size: 16px;
    }}
    .card-foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 15px;
      font-size: 13px;
      color: #94A3B8;
    }}
    .card-foot strong {{
      font-family: "JetBrains Mono", monospace;
      color: #F8FAFC;
      font-weight: 600;
    }}
    .foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 16px;
      border-top: 1px solid rgba(148, 163, 184, 0.16);
      font-size: 15px;
      color: #94A3B8;
    }}
    .foot-url {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16.5px;
      font-weight: 500;
      color: #93C5FD;
    }}
  </style>
</head>
<body>
  <div class="top">
    <div class="brand">
      {lantern_logo_svg("#1E3A8A")}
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
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="rgba(148,163,184,0.22)" stroke-width="11" />
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#10B981" stroke-width="11" stroke-linecap="butt"
            stroke-dasharray="{seg_doc:.2f} {c:.2f}" stroke-dashoffset="{off_doc:.2f}" transform="rotate(-90 82 82)" />
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#F59E0B" stroke-width="11" stroke-linecap="butt"
            stroke-dasharray="{seg_prev:.2f} {c:.2f}" stroke-dashoffset="{off_prev:.2f}" transform="rotate(-90 82 82)" />
          <circle cx="82" cy="82" r="{r:.0f}" fill="none" stroke="#60A5FA" stroke-width="11" stroke-linecap="butt"
            stroke-dasharray="{seg_hub:.2f} {c:.2f}" stroke-dashoffset="{off_hub:.2f}" transform="rotate(-90 82 82)" />
          <circle cx="82" cy="82" r="53" fill="rgba(15,23,42,0.8)" stroke="rgba(148,163,184,0.16)" stroke-width="1" />
          <g transform="translate(69, 44) scale(0.8)">
            <circle cx="16" cy="4.2" r="2.1" fill="none" stroke="#93C5FD" stroke-width="1.5" />
            <path d="M10.5 10.2C10.5 7.2 12.8 6 16 6C19.2 6 21.5 7.2 21.5 10.2" fill="none" stroke="#CBD5E1" stroke-width="1.5" stroke-linecap="round" />
            <path d="M11.5 11H20.5L21.5 13H10.5L11.5 11Z" fill="#F8FAFC" />
            <path d="M11.2 13H20.8C21.8 16.8 21.8 21.2 20.8 25H11.2C10.2 21.2 10.2 16.8 11.2 13Z" fill="#1E3A8A" stroke="#93C5FD" stroke-width="1.2" />
            <path d="M16 15.1C17.7 17.3 18.4 18.9 18.4 20.4C18.4 21.9 17.3 23.1 16 23.1C14.7 23.1 13.6 21.9 13.6 20.4C13.6 18.9 14.3 17.3 16 15.1Z" fill="#FBBF24" />
            <path d="M16 17.6C16.8 18.7 17.2 19.5 17.2 20.4C17.2 21.2 16.7 21.8 16 21.8C15.3 21.8 14.8 21.2 14.8 20.4C14.8 19.5 15.2 18.7 16 17.6Z" fill="#FEF3C7" />
            <rect x="9.8" y="25" width="12.4" height="2.3" rx="1" fill="#F8FAFC" />
            <path d="M11 27.3H21L22.3 30.2H9.7L11 27.3Z" fill="#93C5FD" />
          </g>
          <text x="82" y="96" text-anchor="middle" fill="#F8FAFC" font-family="'JetBrains Mono', monospace" font-size="14.5" font-weight="600">{m['active_signals']}/{m['total_audited']} active</text>
          <text x="82" y="111" text-anchor="middle" fill="#94A3B8" font-family="'JetBrains Mono', monospace" font-size="8.2" font-weight="500" letter-spacing="0.4">CMS-0057-F SIGNALS</text>
        </svg>
        <div class="legend">
          <div class="row"><span class="row-l"><span class="dot" style="background:#10B981;"></span>Portal FHIR Specs</span><span class="row-n">{m['doc_count']}</span></div>
          <div class="row"><span class="row-l"><span class="dot" style="background:#F59E0B;"></span>Portal Preview</span><span class="row-n">{m['prev_count']}</span></div>
          <div class="row"><span class="row-l"><span class="dot" style="background:#60A5FA;"></span>Hub / EHR / EA</span><span class="row-n">{m['hub_count']}</span></div>
          <div class="row muted"><span class="row-l"><span class="dot" style="background:#64748B;"></span>Undisclosed</span><span class="row-n">{m['undisclosed_count']}</span></div>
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
    """Render a crisp stacked-column SVG showing active CMS-0057-F ePA signal progression."""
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
            f'stroke="rgba(148,163,184,0.14)" stroke-width="1" />'
        )

    for i, s in enumerate(pts):
        doc_n = int(s.get("fhir_docs") or 0)
        prev_n = int(s.get("preview_docs") or 0)
        hub_n = int(s.get("hub_ehr_signal") or 0)
        tot = doc_n + prev_n + hub_n
        cx = pad_left + slot_w * i + slot_w / 2.0
        bx = cx - bar_w / 2.0
        is_latest = i == n - 1

        # Bottom-to-top stack: Hub/EHR (blue), Portal Preview (amber), Public FHIR Specs (emerald)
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
                f'height="{y_base - halo_top:.1f}" rx="8" fill="rgba(96,165,250,0.08)" '
                f'stroke="rgba(96,165,250,0.24)" stroke-width="1" />'
            )

        opacity = "1" if is_latest else "0.78"
        if h_hub > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{y_hub:.1f}" width="{bar_w:.1f}" height="{h_hub:.1f}" '
                f'fill="#60A5FA" fill-opacity="{opacity}" />'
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
        tot_fill = "#F8FAFC" if is_latest else "#94A3B8"
        tot_wt = "700" if is_latest else "500"
        parts.append(
            f'<text x="{cx:.1f}" y="{y_doc - 7:.1f}" text-anchor="middle" fill="{tot_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="12.5" font-weight="{tot_wt}">{tot}</text>'
        )

        # Short MM-DD date label below baseline
        run_id = str(s.get("run_id") or "")
        short_dt = run_id[5:] if len(run_id) >= 10 else run_id
        dt_fill = "#93C5FD" if is_latest else "#64748B"
        dt_wt = "600" if is_latest else "400"
        parts.append(
            f'<text x="{cx:.1f}" y="{height - 7}" text-anchor="middle" fill="{dt_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="11.5" font-weight="{dt_wt}">{short_dt}</text>'
        )

    parts.append("</svg>")
    return "\n        ".join(parts)


def build_changes_og_card_html(digest: dict) -> str:
    """Build 1200x630 Open Graph / Twitter social card HTML for /changes/."""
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
      background: radial-gradient(circle at 86% 12%, rgba(245, 158, 11, 0.14), transparent 38%),
                  radial-gradient(circle at 18% 92%, rgba(37, 99, 235, 0.16), transparent 44%),
                  #091122;
      color: #F8FAFC;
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
    .brand strong {{ font-weight: 700; color: #F8FAFC; }}
    .brand span {{ font-weight: 400; color: #93C5FD; }}
    .pill {{
      font-family: "JetBrains Mono", monospace;
      font-size: 13.5px;
      font-weight: 500;
      color: #FCD34D;
      border: 1px solid rgba(251, 191, 36, 0.42);
      background: rgba(251, 191, 36, 0.08);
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
      color: #60A5FA;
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
      color: #F8FAFC;
      margin-bottom: 18px;
    }}
    .lead {{
      font-size: 18.5px;
      line-height: 1.48;
      color: #94A3B8;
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
      background: rgba(15, 23, 42, 0.85);
      border: 1px solid rgba(148, 163, 184, 0.22);
      border-radius: 10px;
      padding: 9px 14px;
      font-size: 14px;
      color: #CBD5E1;
    }}
    .diff-chip strong {{
      font-family: "JetBrains Mono", monospace;
      font-size: 15px;
      font-weight: 700;
      color: #F8FAFC;
    }}
    .card {{
      width: 462px;
      flex-shrink: 0;
      background: rgba(15, 23, 42, 0.82);
      border: 1px solid rgba(148, 163, 184, 0.22);
      border-radius: 18px;
      padding: 22px 26px 20px 26px;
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
      color: #60A5FA;
      letter-spacing: 0.08em;
      font-weight: 600;
    }}
    .card-delta {{
      color: #34D399;
      background: rgba(16, 185, 129, 0.12);
      border: 1px solid rgba(16, 185, 129, 0.3);
      padding: 3px 9px;
      border-radius: 999px;
      font-weight: 600;
      font-size: 11.5px;
    }}
    .chart-wrap {{
      display: flex;
      justify-content: center;
      padding-bottom: 12px;
      border-bottom: 1px solid rgba(148, 163, 184, 0.14);
    }}
    .legend-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 13px 0;
      border-bottom: 1px solid rgba(148, 163, 184, 0.14);
      font-size: 13px;
      color: #CBD5E1;
    }}
    .leg-item {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
    }}
    .leg-item strong {{
      font-family: "JetBrains Mono", monospace;
      color: #F8FAFC;
      font-weight: 600;
    }}
    .dot {{ width: 8px; height: 8px; border-radius: 999px; display: inline-block; }}
    .card-foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 13px;
      font-size: 13px;
      color: #94A3B8;
    }}
    .card-foot strong {{
      font-family: "JetBrains Mono", monospace;
      color: #F8FAFC;
      font-weight: 600;
    }}
    .foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 16px;
      border-top: 1px solid rgba(148, 163, 184, 0.16);
      font-size: 15px;
      color: #94A3B8;
    }}
    .foot-url {{
      font-family: "JetBrains Mono", monospace;
      font-size: 16.5px;
      font-weight: 500;
      color: #93C5FD;
    }}
  </style>
</head>
<body>
  <div class="top">
    <div class="brand">
      {lantern_logo_svg("#1E3A8A")}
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
        <div class="diff-chip"><span class="dot" style="background:#60A5FA;"></span><strong>{reach_moved}</strong> endpoint</div>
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
        <span class="leg-item"><span class="dot" style="background:#60A5FA;"></span>Hub / EHR <strong>{hub_n}</strong></span>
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
        # 1. Render 6-slide 4:5 LinkedIn carousel PDF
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
