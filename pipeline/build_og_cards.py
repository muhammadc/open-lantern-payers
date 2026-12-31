#!/usr/bin/env python3
"""Generate root and /changes/ Open Graph social preview PNGs from live Open Lantern telemetry.

Reads web/data/dataset.json, web/research-feed.json, and web/data/history.json so social
preview cards (web/og-card.png, web/og-image.png, and web/changes/og-card.png) stay
synchronized with payerlantern.org. Renders 1200x630 (@2x 2400x1260) palette-quantized
PNGs via Headless Chromium (Playwright).
"""

from __future__ import annotations

import io
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET_PATH = ROOT / "web" / "data" / "dataset.json"
RESEARCH_FEED_PATH = ROOT / "web" / "research-feed.json"
HISTORY_PATH = ROOT / "web" / "data" / "history.json"


def _fmt_int(n: int) -> str:
    return f"{int(n):,}"


def _fmt_millions(n: int) -> str:
    return f"{n / 1_000_000:.1f}M"


def load_og_metrics() -> dict:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    research_feed = json.loads(RESEARCH_FEED_PATH.read_text(encoding="utf-8"))

    payers = dataset["payers"]
    headline = dataset["headline"]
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
        return bool(payer.get("live_ehr_signal") or payer.get("cms_early_adopter"))

    def readiness_bucket(payer: dict) -> str:
        tier = (payer.get("epa_depth") or {}).get("disclosure_tier")
        if tier == "fhir_documented":
            return "doc"
        if tier == "preview_documented":
            return "prev"
        if has_hub_signal(payer):
            return "hub"
        return "silent"

    total_audited = int(headline["total_payers_audited"])
    doc_count = sum(1 for p in payers if readiness_bucket(p) == "doc")
    prev_count = sum(1 for p in payers if readiness_bucket(p) == "prev")
    hub_count = sum(1 for p in payers if readiness_bucket(p) == "hub")
    active_signals = doc_count + prev_count + hub_count
    undisclosed_count = max(0, total_audited - active_signals)

    deep_enr_total = int(uni_summary["deep_audited_enrollment"])
    total_hubs = len(hubs_summary.get("hubs", [])) + len(
        hubs_summary.get("partner_gated_intermediaries", [])
    )
    snapshot_date = str(dataset.get("telemetry_snapshot_utc") or dataset.get("generated_at_utc", ""))[:10]

    return {
        "total_audited": total_audited,
        "doc_count": doc_count,
        "prev_count": prev_count,
        "hub_count": hub_count,
        "active_signals": active_signals,
        "undisclosed_count": undisclosed_count,
        "deep_enrollment_str": _fmt_millions(deep_enr_total),
        "deep_share_pct": uni_summary["deep_audited_enrollment_share_pct"],
        "total_parent_orgs": int(uni_summary["total_parent_orgs"]),
        "total_plan_aliases": int(uni_summary["total_plan_aliases"]),
        "open_plannet": int(headline["open_data_payers"]),
        "total_hubs": total_hubs,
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
    .top {{ display: flex; align-items: center; justify-content: space-between; }}
    .brand {{ display: flex; align-items: center; gap: 14px; font-size: 23px; }}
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
    .main {{ display: flex; align-items: center; justify-content: space-between; gap: 48px; margin: 14px 0 8px 0; }}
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
    .lead {{ font-size: 18.5px; line-height: 1.48; color: #475569; max-width: 560px; }}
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
    .card-eyebrow {{ color: #2563EB; letter-spacing: 0.08em; text-transform: uppercase; font-weight: 600; }}
    .card-badge {{ color: #64748B; font-weight: 500; }}
    .card-body {{ display: flex; align-items: center; gap: 22px; padding-bottom: 18px; border-bottom: 1px solid #E2E8F0; }}
    .legend {{ flex: 1; display: flex; flex-direction: column; gap: 13px; }}
    .row {{ display: flex; align-items: center; justify-content: space-between; font-size: 15px; color: #0F172A; font-weight: 500; }}
    .row.muted {{ color: #64748B; font-weight: 400; }}
    .row-l {{ display: flex; align-items: center; gap: 10px; }}
    .dot {{ width: 8px; height: 8px; border-radius: 999px; }}
    .row-n {{ font-family: "JetBrains Mono", monospace; font-weight: 600; font-size: 16px; color: #0F172A; }}
    .row.muted .row-n {{ color: #64748B; }}
    .card-foot {{ display: flex; align-items: center; justify-content: space-between; padding-top: 15px; font-size: 13px; color: #64748B; }}
    .card-foot strong {{ font-family: "JetBrains Mono", monospace; color: #0F172A; font-weight: 600; }}
    .foot {{ display: flex; align-items: center; justify-content: space-between; padding-top: 16px; border-top: 1px solid #E2E8F0; font-size: 15px; color: #64748B; }}
    .foot-url {{ font-family: "JetBrains Mono", monospace; font-size: 16.5px; font-weight: 600; color: #2563EB; }}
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

        h_hub = (hub_n / y_max) * plot_h
        h_prev = (prev_n / y_max) * plot_h
        h_doc = (doc_n / y_max) * plot_h

        y_base = pad_top + plot_h
        y_hub = y_base - h_hub
        y_prev = y_hub - h_prev
        y_doc = y_prev - h_doc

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

        tot_fill = "#0F172A" if is_latest else "#64748B"
        tot_wt = "700" if is_latest else "500"
        parts.append(
            f'<text x="{cx:.1f}" y="{y_doc - 7:.1f}" text-anchor="middle" fill="{tot_fill}" '
            f'font-family="\'JetBrains Mono\', monospace" font-size="12.5" font-weight="{tot_wt}">{tot}</text>'
        )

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
    .top {{ display: flex; align-items: center; justify-content: space-between; }}
    .brand {{ display: flex; align-items: center; gap: 14px; font-size: 23px; }}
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
    .main {{ display: flex; align-items: center; justify-content: space-between; gap: 48px; margin: 14px 0 8px 0; }}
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
    .lead {{ font-size: 18.5px; line-height: 1.48; color: #475569; max-width: 560px; margin-bottom: 24px; }}
    .diff-strip {{ display: flex; gap: 12px; flex-wrap: nowrap; }}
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
    .diff-chip strong {{ font-family: "JetBrains Mono", monospace; font-size: 15px; font-weight: 700; color: #0F172A; }}
    .card {{
      width: 462px;
      flex-shrink: 0;
      background: #FFFFFF;
      border: 1px solid #E2E8F0;
      border-radius: 18px;
      padding: 22px 26px 20px 26px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04), 0 10px 26px -12px rgba(15, 23, 42, 0.08);
    }}
    .card-head {{ display: flex; align-items: center; justify-content: space-between; font-family: "JetBrains Mono", monospace; font-size: 12px; margin-bottom: 10px; }}
    .card-eyebrow {{ color: #2563EB; letter-spacing: 0.08em; font-weight: 600; }}
    .card-delta {{
      color: #166534;
      background: #F0FDF4;
      border: 1px solid #BBF7D0;
      padding: 3px 9px;
      border-radius: 999px;
      font-weight: 600;
      font-size: 11.5px;
    }}
    .chart-wrap {{ display: flex; justify-content: center; padding-bottom: 12px; border-bottom: 1px solid #E2E8F0; }}
    .legend-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 13px 0;
      border-bottom: 1px solid #E2E8F0;
      font-size: 13px;
      color: #475569;
    }}
    .leg-item {{ display: inline-flex; align-items: center; gap: 7px; }}
    .leg-item strong {{ font-family: "JetBrains Mono", monospace; color: #0F172A; font-weight: 600; }}
    .dot {{ width: 8px; height: 8px; border-radius: 999px; display: inline-block; }}
    .card-foot {{ display: flex; align-items: center; justify-content: space-between; padding-top: 13px; font-size: 13px; color: #64748B; }}
    .card-foot strong {{ font-family: "JetBrains Mono", monospace; color: #0F172A; font-weight: 600; }}
    .foot {{ display: flex; align-items: center; justify-content: space-between; padding-top: 16px; border-top: 1px solid #E2E8F0; font-size: 15px; color: #64748B; }}
    .foot-url {{ font-family: "JetBrains Mono", monospace; font-size: 16.5px; font-weight: 600; color: #2563EB; }}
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


def _optimize_og_png(raw_png: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(raw_png)) as im:
        rgb = im.convert("RGB")
        pal = rgb.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        out_buf = io.BytesIO()
        pal.save(out_buf, format="PNG", optimize=True)
        return out_buf.getvalue()


def render_og_cards(
    og_html: str,
    og_paths: list[Path],
    changes_og_html: str | None = None,
    changes_og_path: Path | None = None,
) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        og_page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=2)
        og_page.set_content(og_html, wait_until="networkidle")
        og_page.evaluate("() => document.fonts.ready")
        png_bytes = _optimize_og_png(og_page.screenshot(type="png"))
        for out_p in og_paths:
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(png_bytes)
        og_page.close()

        if changes_og_html and changes_og_path is not None:
            changes_og_path.parent.mkdir(parents=True, exist_ok=True)
            chg_page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=2)
            chg_page.set_content(changes_og_html, wait_until="networkidle")
            chg_page.evaluate("() => document.fonts.ready")
            changes_og_path.write_bytes(_optimize_og_png(chg_page.screenshot(type="png")))
            chg_page.close()

        browser.close()


def main() -> int:
    metrics = load_og_metrics()
    og_html = build_og_card_html(metrics)
    og_paths = [ROOT / "web" / "og-card.png", ROOT / "web" / "og-image.png"]

    changes_og_html = None
    changes_og_path = ROOT / "web" / "changes" / "og-card.png"
    if HISTORY_PATH.is_file():
        digest = (json.loads(HISTORY_PATH.read_text(encoding="utf-8")) or {}).get("changes_digest")
        if digest:
            changes_og_html = build_changes_og_card_html(digest)

    render_og_cards(og_html, og_paths, changes_og_html, changes_og_path)
    og_kb = og_paths[0].stat().st_size / 1024.0
    chg_msg = ""
    if changes_og_html and changes_og_path.is_file():
        chg_msg = f" & changes/og-card.png ({changes_og_path.stat().st_size / 1024.0:.1f} KB)"
    print(
        f"Generated og-card.png ({og_kb:.1f} KB){chg_msg} — "
        f"{metrics['active_signals']}/{metrics['total_audited']} ePA signals "
        f"({metrics['doc_count']} specs, {metrics['prev_count']} previews, "
        f"{metrics['hub_count']} hub/EHR/EA, {metrics['undisclosed_count']} undisclosed), "
        f"snapshot {metrics['snapshot_date']}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
