"""Static /changes/ page, Atom feed and production visibility gate.

Renders `changes/index.html` and `feed.xml` from the `changes_digest` stored in
`data/history.json` (written by pipeline/build_change_history.py). Pure stdlib and fully offline:
it only reads the local web/ (or build output) tree, never touches the network or `data/raw/`.

Visibility gate: the page, feed, sitemap entry, nav link and Atom <link rel="alternate"> are only
emitted once the latest telemetry snapshot is dated on or after CHANGES_MIN_SNAPSHOT_DATE (the
first Monday weekly probe that carries signal-level diffs). Set FORCE_CHANGES=1 to preview locally.

Usage:
    PYTHONPATH=. python3 -m pipeline.build_changes_page [--web-dir web] [--base-url URL]
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from pipeline.domain import DEFAULT_BASE_URL

CHANGES_MIN_SNAPSHOT_DATE = "2026-12-21"
FORCE_ENV_VAR = "FORCE_CHANGES"
# Resolved locally (not via pipeline.common, which imports httpx) so the Cloudflare Pages build
# keeps working with the minimal root requirements.txt (pillow + pydantic).
DEFAULT_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
REPO_URL = "https://github.com/muhammadc/open-lantern-payers"

NAV_LINK_RE = re.compile(r'<a\b[^>]*\bid="tab-changes"[^>]*>', re.IGNORECASE)
ATOM_LINK_RE = re.compile(
    r'\n?[ \t]*<link\s+rel="alternate"\s+type="application/atom\+xml"[^>]*>', re.IGNORECASE
)

GROUP_META = (
    ("epa_specs", "New / Updated FHIR ePA Workflow Specs", "Da Vinci CRD, DTR, PAS Submit and PAS Subscription posture, disclosure tier and spec URLs."),
    ("reachability", "Endpoint &amp; Portal Reachability Changes", "Plan-Net FHIR base URLs, Plan-Net posture, SMART discovery and developer portal URLs."),
    ("attribution", "Hub / Delegated UM Attribution &amp; Verified Corrections", "PA hub routing, delegated UM carve-outs, live EHR signals and verified <code>?correct=1</code> updates."),
)


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------


def changes_enabled(snapshot_date: str | None, env: Mapping[str, str] | None = None) -> bool:
    """True when /changes/ should be published for the given latest snapshot date."""
    env = os.environ if env is None else env
    if str(env.get(FORCE_ENV_VAR, "")).strip() == "1":
        return True
    return bool(snapshot_date) and str(snapshot_date)[:10] >= CHANGES_MIN_SNAPSHOT_DATE


def apply_gate_to_index_html(doc: str, enabled: bool, feed_href: str = "feed.xml") -> str:
    """Toggle the Changes nav link `hidden` attribute and the Atom alternate link in index.html."""

    def _toggle(m: re.Match[str]) -> str:
        tag = re.sub(r"\s+hidden(?:=\"[^\"]*\")?(?=[\s>/])", "", m.group(0))
        if not enabled:
            tag = tag[:-1].rstrip() + " hidden>"
        return tag

    doc = NAV_LINK_RE.sub(_toggle, doc)
    doc = ATOM_LINK_RE.sub("", doc)
    if enabled:
        atom = (
            f'\n  <link rel="alternate" type="application/atom+xml" href="{feed_href}" '
            'title="Open Lantern for Payers — Weekly Changes" />'
        )
        doc = re.sub(
            r'(<link\s+rel="alternate"\s+type="text/markdown"[^>]*>)',
            lambda m: m.group(1) + atom,
            doc,
            count=1,
        )
    return doc


def write_root_sitemap(web_dir: Path, base_url: str, snapshot_date: str, enabled: bool) -> Path:
    """Write the committed root sitemap (home + optional /changes/). Deploy builds add payer URLs."""
    base = html.escape(base_url.rstrip("/"))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "  <url>",
        f"    <loc>{base}/</loc>",
        f"    <lastmod>{snapshot_date}</lastmod>",
        "    <changefreq>weekly</changefreq>",
        "    <priority>1.0</priority>",
        "  </url>",
    ]
    if enabled:
        lines += [
            "  <url>",
            f"    <loc>{base}/changes/</loc>",
            f"    <lastmod>{snapshot_date}</lastmod>",
            "    <changefreq>weekly</changefreq>",
            "    <priority>0.7</priority>",
            "  </url>",
        ]
    lines.append("</urlset>")
    path = web_dir / "sitemap.xml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _fmt_date(d: str | None) -> str:
    if not d:
        return "—"
    try:
        return datetime.strptime(str(d)[:10], "%Y-%m-%d").strftime("%b %-d, %Y")
    except ValueError:
        return str(d)


def deadline_status(as_of: str, deadline_utc: str) -> dict[str, Any]:
    """Countdown (or post-deadline day count) from an ISO date to the CMS-0057-F API deadline."""
    d0 = date.fromisoformat(str(as_of)[:10])
    dl = date.fromisoformat(str(deadline_utc)[:10])
    delta = (dl - d0).days
    if delta > 0:
        return {"post": False, "days": delta, "label": f"{delta} day{'s' if delta != 1 else ''} to go"}
    n = -delta
    return {"post": True, "days": n, "label": f"Day +{n} post-deadline"}


def _extract_brand(template_html: str) -> str:
    m = re.search(r'<a href="[^"]*" class="brand"[^>]*>.*?</a>', template_html, re.DOTALL)
    if not m:
        return '<a href="../" class="brand"><span class="brand-title">Open Lantern <span class="brand-sub">for Payers</span></span></a>'
    brand = m.group(0)
    brand = re.sub(r'href="[^"]*"', 'href="../"', brand, count=1)
    return brand.replace('id="brand-home-link"', 'id="brand-home-link-changes"')


def _asset_version(template_html: str, name: str) -> str:
    m = re.search(rf'{re.escape(name)}\?v=(\d+)', template_html)
    return f"?v={m.group(1)}" if m else ""


def _dir_class(direction: str | None) -> str:
    return {"up": "sig-up", "down": "sig-down", "mixed": "sig-flapping"}.get(str(direction), "sig-info")


def _dir_label(direction: str | None) -> str:
    return {"up": "Advanced", "down": "Regressed", "mixed": "Mixed"}.get(str(direction), "Updated")


def _group_rows_html(rows: list[dict[str, Any]], payer_prefix: str) -> str:
    items = []
    for r in rows:
        href = f"{payer_prefix}payer/{_e(r['slug'])}/"
        score = ""
        if r.get("score_before") is not None and r.get("score_after") is not None:
            delta = int(r["score_after"]) - int(r["score_before"])
            cls = "is-up" if delta > 0 else ("is-down" if delta < 0 else "")
            score = (
                f'<span class="chg-transition" title="Open Lantern score, v2-normalized">'
                f'<span class="chg-val-before">{_e(r["score_before"])}</span><span aria-hidden="true">→</span>'
                f'<span class="chg-val-after {cls}">{_e(r["score_after"])}</span>'
                f'<span class="chg-delta-chip {cls}">{"+" if delta > 0 else ""}{delta}</span></span>'
            )
        changes = "".join(f"<li>{_e(c['text'])}</li>" for c in r.get("changes") or [])
        extra = ""
        if r.get("source_url"):
            extra = f' <a class="chg-source" href="{_e(r["source_url"])}" rel="noopener nofollow">source</a>'
        items.append(
            '<li class="chg-row">'
            '<div class="chg-row-head">'
            f'<a class="chg-payer" href="{href}">{_e(r["name"])}</a>'
            f'<span class="chg-signal-pill {_dir_class(r.get("direction"))}">{_dir_label(r.get("direction"))}</span>'
            f"{score}{extra}"
            "</div>"
            f'<ul class="chg-change-list">{changes}</ul>'
            "</li>"
        )
    return f'<ul class="chg-rows">{"".join(items)}</ul>'


def _groups_html(section: dict[str, Any], payer_prefix: str, heading_tag: str = "h3") -> str:
    out = []
    groups = section.get("groups") or {}
    for key, title, lead in GROUP_META:
        rows = groups.get(key) or []
        body = (
            _group_rows_html(rows, payer_prefix)
            if rows
            else f'<p class="changes-empty-state">No changes in this group between {_e(section["from_run"])} and {_e(section["to_run"])}.</p>'
        )
        out.append(
            f'<div class="chg-group" data-group="{key}">'
            f'<div class="chg-group-head"><{heading_tag}>{title}</{heading_tag}>'
            f'<span class="chg-group-count">{len(rows)} payer{"s" if len(rows) != 1 else ""}</span></div>'
            f'<p class="chg-group-lead">{lead}</p>{body}</div>'
        )
    return "".join(out)


def _suppressed_html(section: dict[str, Any]) -> str:
    s = section.get("suppressed") or {}
    parts = []
    if s.get("transient"):
        parts.append(f"{s['transient']} transient no-response transition{'s' if s['transient'] != 1 else ''} with unchanged endpoint configuration")
    if s.get("flapping"):
        parts.append(f"{s['flapping']} flapping-endpoint event{'s' if s['flapping'] != 1 else ''}")
    if s.get("methodology_score_shifts"):
        parts.append(f"{s['methodology_score_shifts']} rubric-only score shift{'s' if s['methodology_score_shifts'] != 1 else ''}")
    if s.get("portal_text_revisions"):
        parts.append(f"{s['portal_text_revisions']} portal text revision{'s' if s['portal_text_revisions'] != 1 else ''} without signal changes")
    if not parts:
        return ""
    return f'<p class="changes-noise-note"><strong>Filtered as noise:</strong> {"; ".join(_e(p) for p in parts)}.</p>'


def _tier_totals_html(tier_totals: list[dict[str, Any]]) -> str:
    cells = "".join(
        f'<li><span class="chg-tier-count">{_e(t["count"])}</span><span class="chg-tier-label">{_e(t["label"])}</span></li>'
        for t in tier_totals
    )
    return f'<ul class="chg-tier-totals" aria-label="Current readiness tier totals">{cells}</ul>'


def _first_visible_html(fv: dict[str, Any], payer_prefix: str) -> str:
    rows = fv.get("payers") or []
    if not rows:
        return ""
    cols = (("epa", "Public ePA tier"), ("crd", "CRD"), ("dtr", "DTR"), ("pas_submit", "PAS Submit"), ("pas_updates_push", "PAS Subscription"))
    body = []
    for r in rows:
        oob = set(r.get("on_or_before") or [])
        tds = []
        for key, _ in cols:
            d = r.get(key)
            if not d:
                tds.append('<td class="mono muted">—</td>')
            else:
                prefix = "≤ " if key in oob else ""
                tds.append(f'<td class="mono">{prefix}{_e(d)}</td>')
        body.append(f'<tr><th scope="row"><a href="{payer_prefix}payer/{_e(r["slug"])}/">{_e(r["name"])}</a></th>{"".join(tds)}</tr>')
    head = "".join(f'<th scope="col">{lbl}</th>' for _, lbl in cols)
    return (
        '<div class="chg-first-visible">'
        '<h3 id="first-visible">First visible in the public record</h3>'
        f'<p class="chg-group-lead">Earliest weekly snapshot in which each public ePA signal was observed. '
        f'“≤” marks signals already present when the payer entered the archive (baseline {_e(fv.get("baseline_run"))}); the true first date may be earlier.</p>'
        '<div class="table-wrap"><table class="data-table chg-fv-table">'
        f'<thead><tr><th scope="col">Payer</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div></div>'
    )


def _run_counts_line(sec: dict[str, Any]) -> str:
    g = sec.get("groups") or {}
    n_epa, n_reach, n_attr = (len(g.get(k) or []) for k in ("epa_specs", "reachability", "attribution"))
    bits = [
        f"{n_epa} ePA spec",
        f"{n_reach} reachability",
        f"{n_attr} attribution",
    ]
    if sec.get("cohort_added"):
        bits.append(f"+{sec['cohort_added']} payers added to cohort")
    return " · ".join(bits)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------


def render_changes_html(digest: dict[str, Any], base_url: str, template_html: str) -> str:
    base = base_url.rstrip("/")
    pulse = digest.get("pulse") or {}
    latest = digest.get("latest")
    latest_run = pulse.get("latest_run") or ""
    prev_run = pulse.get("prev_run")
    canonical = f"{base}/changes/"
    dl = deadline_status(latest_run or date.today().isoformat(), pulse.get("deadline_utc") or "2027-01-01")
    css_v = _asset_version(template_html, "styles.css")
    favicon_v = _asset_version(template_html, "favicon.svg")
    pp = "../"  # payer link prefix relative to /changes/

    title = "Weekly Changes · CMS-0057-F ePA Telemetry | Open Lantern for Payers"
    n_moved = latest.get("epa_posture_changed_count", 0) if latest else 0
    desc = (
        f"What moved in payer ePA readiness telemetry between {prev_run} and {latest_run}: "
        f"{n_moved} payer{'s' if n_moved != 1 else ''} changed FHIR ePA workflow posture; "
        f"{pulse.get('public_fhir_epa_specs', 0)} of {pulse.get('deep_payers', 0)} plans publish public FHIR ePA specs."
        if prev_run
        else "Weekly field-level changes in CMS-0057-F payer ePA readiness telemetry."
    )

    # --- Section 1: Weekly Mandate Pulse
    countdown_value = f"{dl['days']}" if not dl["post"] else f"+{dl['days']}"
    countdown_label = "Days to CMS-0057-F API deadline" if not dl["post"] else "Days post CMS-0057-F API deadline"
    kpis = [
        (
            "tone-warn" if not dl["post"] else "tone-alert",
            countdown_label,
            f'<span id="chg-countdown-value">{_e(countdown_value)}</span>',
            f'<span id="chg-countdown-sub">{_e(dl["label"])} · {_e(pulse.get("deadline_label") or "Jan 1, 2027")}</span>',
        ),
        (
            "tone-ok",
            "Plans with public FHIR ePA specs",
            _e(pulse.get("public_fhir_epa_specs", 0)),
            f"of {_e(pulse.get('deep_payers', 0))} deep-audited · +{_e(pulse.get('preview_epa', 0))} portal previews",
        ),
        (
            "",
            "Live Plan-Net endpoints",
            _e(pulse.get("open_plannet", 0)),
            f"open Plan-Net directories · +{_e(pulse.get('metadata_only_plannet', 0))} metadata-only",
        ),
        (
            "",
            "Hubs &amp; clearinghouses tracked",
            _e(pulse.get("hubs_tracked", 0)),
            f"{_e(pulse.get('hubs_live_rosters', 0))} live-scraped PA rosters · {_e(pulse.get('hubs_partner_gated', 0))} partner-gated",
        ),
        ("", "Regulated parent organizations", _e(pulse.get("regulated_orgs", 0)), "CMS preview NPD / NDH cross-referenced"),
    ]
    kpi_html = "".join(
        f'<div class="changes-kpi-card {tone}"><span class="changes-kpi-label">{lbl}</span>'
        f'<span class="changes-kpi-value">{val}</span><span class="changes-kpi-sub">{sub}</span></div>'
        for tone, lbl, val, sub in kpis
    )
    baseline_txt = (
        f'Snapshot <strong class="mono">{_e(latest_run)}</strong> compared with the prior weekly baseline '
        f'<strong class="mono">{_e(prev_run)}</strong>.'
        if prev_run
        else f'Snapshot <strong class="mono">{_e(latest_run)}</strong> (first archived run).'
    )

    # --- Section 2: What moved
    if latest:
        if n_moved == 0:
            moved_summary = (
                f'<p class="changes-summary chg-zero-epa"><strong>0 new public FHIR ePA workflow specifications detected '
                f"between {_e(prev_run)} and {_e(latest_run)}.</strong> Current readiness tier totals across "
                f"{_e(pulse.get('deep_payers', 0))} deep-audited plans:</p>{_tier_totals_html(pulse.get('tier_totals') or [])}"
            )
        else:
            moved_summary = (
                f'<p class="changes-summary"><strong>{n_moved} payer{"s" if n_moved != 1 else ""} changed FHIR ePA workflow posture</strong> '
                f"between {_e(prev_run)} and {_e(latest_run)}. Current readiness tier totals:</p>"
                f"{_tier_totals_html(pulse.get('tier_totals') or [])}"
            )
        moved_body = moved_summary + _suppressed_html(latest) + _groups_html(latest, pp)
    else:
        moved_body = '<p class="changes-empty-state">Only one weekly snapshot is archived so far; diffs start with the next run.</p>'
    moved_body += _first_visible_html(digest.get("first_visible") or {}, pp)

    # --- Section 3: Prior weekly runs
    prior_items = []
    for sec in digest.get("prior_runs") or []:
        note = f'<p class="changes-context-banner">{_e(sec["methodology_note"])}</p>' if sec.get("methodology_note") else ""
        level = (
            ""
            if sec.get("signal_level")
            else '<p class="chg-group-lead">Field-level signals were not archived for this interval; only Plan-Net, ePA tier, hub roster and score dimensions are compared.</p>'
        )
        prior_items.append(
            '<li class="chg-run">'
            f'<details><summary><span class="chg-run-range mono">{_e(sec["from_run"])} → {_e(sec["to_run"])}</span>'
            f'<span class="chg-run-counts">{_e(_run_counts_line(sec))}</span></summary>'
            f'<div class="chg-run-body">{note}{level}{_suppressed_html(sec)}{_groups_html(sec, pp, "h4")}</div></details></li>'
        )
    prior_html = (
        f'<ol class="chg-run-log" reversed>{"".join(prior_items)}</ol>'
        if prior_items
        else '<p class="changes-empty-state">No earlier weekly runs archived.</p>'
    )

    # --- Section 4: Registry & methodology changelog
    cl_items = []
    for c in digest.get("changelog") or []:
        commit = (
            f' · <a class="mono" href="{REPO_URL}/commit/{_e(c["commit"])}" rel="noopener">{_e(c["commit"])}</a>'
            if c.get("commit")
            else ""
        )
        cl_items.append(
            f'<li class="chg-log-entry" id="log-{_e(c.get("id") or c["date"])}">'
            f'<time class="chg-log-date mono" datetime="{_e(c["date"])}">{_e(_fmt_date(c["date"]))}</time>'
            f'<div><h3>{_e(c["title"])}</h3><p>{_e(c.get("summary") or "")}{commit}</p></div></li>'
        )
    changelog_html = f'<ol class="chg-log">{"".join(cl_items)}</ol>'

    brand = _extract_brand(template_html)
    ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": "Open Lantern for Payers — Weekly Changes",
        "url": canonical,
        "description": desc,
        "dateModified": pulse.get("latest_snapshot_utc") or f"{latest_run}T00:00:00Z",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "isPartOf": {"@type": "WebSite", "name": "Open Lantern for Payers", "url": f"{base}/"},
    }
    ld_json = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")
    deadline_iso = _e(pulse.get("deadline_utc") or "2027-01-01T00:00:00Z")

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_e(title)}</title>
  <meta name="description" content="{_e(desc)}" />
  <meta name="author" content="Muhammad Chebli" />
  <link rel="canonical" href="{_e(canonical)}" />
  <link rel="alternate" type="application/atom+xml" href="../feed.xml" title="Open Lantern for Payers — Weekly Changes" />
  <link rel="alternate" type="text/markdown" href="/llms.txt" title="LLMs.txt" />
  <meta property="og:type" content="website" />
  <meta property="og:site_name" content="Open Lantern for Payers" />
  <meta property="og:url" content="{_e(canonical)}" />
  <meta property="og:title" content="Weekly Changes · Open Lantern for Payers" />
  <meta property="og:description" content="{_e(desc)}" />
  <meta property="og:image" content="{_e(base)}/og-card.png" />
  <meta property="article:modified_time" content="{_e(latest_run)}T00:00:00Z" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="Weekly Changes · Open Lantern for Payers" />
  <meta name="twitter:description" content="{_e(desc)}" />
  <meta name="twitter:image" content="{_e(base)}/og-card.png" />
  <script type="application/ld+json">{ld_json}</script>
  <link rel="icon" href="../favicon.ico{favicon_v}" sizes="any" />
  <link rel="icon" href="../favicon.svg{favicon_v}" type="image/svg+xml" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,500;0,6..72,600;1,6..72,500&amp;family=Plus+Jakarta+Sans:wght@400;500;600;700&amp;family=JetBrains+Mono:wght@400;500;600&amp;display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="../styles.css{css_v}" />
  <script>
    (function () {{
      var saved = null;
      try {{ saved = window.localStorage.getItem("olp-theme"); }} catch (e) {{}}
      document.documentElement.setAttribute("data-theme", saved === "dark" ? "dark" : "light");
    }})();
  </script>
</head>
<body class="changes-page">
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header class="site-header">
    <div class="container header-bar">
      {brand}
      <nav class="header-nav" aria-label="Primary navigation">
        <div class="nav-tabs">
          <a class="nav-tab nav-tab-link" href="../#readiness">ePA Readiness</a>
          <a class="nav-tab nav-tab-link" href="../#payers">All Payers</a>
          <a class="nav-tab nav-tab-link" href="../#research">Research &amp; Data</a>
          <a class="nav-tab nav-tab-link active" href="./" id="tab-changes" aria-current="page">Changes</a>
        </div>
      </nav>
      <div class="header-actions">
        <span class="header-snapshot">Snapshot {_e(latest_run)}</span>
        <button type="button" class="btn btn-outline btn-sm" id="btn-theme-toggle" aria-label="Toggle light or dark theme" aria-pressed="false">Dark</button>
      </div>
    </div>
  </header>

  <main id="main-content" class="main-shell changes-shell">
    <section class="page-section" id="pulse" aria-labelledby="pulse-heading">
      <div class="container">
        <p class="section-eyebrow">Weekly Mandate Pulse</p>
        <h1 class="view-h1" id="pulse-heading">What moved in payer ePA telemetry this week</h1>
        <p class="section-lead">{baseline_txt} Field-level diffs of public CMS-0057-F signals, rescored under the current v2 (45/25/15/15) rubric, with single-run timeout jitter filtered out. <a href="../feed.xml">Subscribe via Atom</a>.</p>
        <div class="changes-kpi-strip chg-pulse-strip">{kpi_html}</div>
      </div>
    </section>

    <section class="page-section section-bordered" id="what-moved" aria-labelledby="moved-heading">
      <div class="container">
        <p class="section-eyebrow">Payer Telemetry Changes</p>
        <div class="section-header"><h2 id="moved-heading">What Moved Since Last Run</h2></div>
        {moved_body}
      </div>
    </section>

    <section class="page-section section-bordered" id="prior-runs" aria-labelledby="prior-heading">
      <div class="container">
        <p class="section-eyebrow">Archive</p>
        <div class="section-header"><h2 id="prior-heading">Prior Weekly Runs</h2></div>
        <p class="section-lead">Earlier snapshot-to-snapshot diffs, newest first. Download the raw <a href="../data/exports/run_snapshots.jsonl">run snapshots (JSONL)</a>.</p>
        {prior_html}
      </div>
    </section>

    <section class="page-section section-bordered" id="methodology-changelog" aria-labelledby="changelog-heading">
      <div class="container">
        <p class="section-eyebrow">Platform</p>
        <div class="section-header"><h2 id="changelog-heading">Registry &amp; Methodology Changelog</h2></div>
        <p class="section-lead">Platform and scoring updates are logged separately so methodology changes never read as payer progress.</p>
        {changelog_html}
      </div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="container footer-inner">
      <div><strong>Open Lantern for Payers</strong> · Inspired by <a href="https://lantern.healthit.gov/" target="_blank" rel="noopener">ONC Lantern</a> · CC BY 4.0</div>
      <div class="footer-links">
        <a href="{REPO_URL}" target="_blank" rel="noopener">GitHub</a>
        <a href="../#research">Methodology &amp; Data</a>
        <a href="../feed.xml">Atom feed</a>
        <a href="../?correct=1" rel="nofollow" class="btn btn-outline btn-sm">Correct the Record</a>
      </div>
    </div>
  </footer>
  <script>
    (function () {{
      var btn = document.getElementById("btn-theme-toggle");
      function sync() {{
        var dark = document.documentElement.getAttribute("data-theme") === "dark";
        btn.textContent = dark ? "Light" : "Dark";
        btn.setAttribute("aria-pressed", dark ? "true" : "false");
      }}
      btn.addEventListener("click", function () {{
        var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        try {{ window.localStorage.setItem("olp-theme", next); }} catch (e) {{}}
        sync();
      }});
      sync();
      var deadline = Date.parse("{deadline_iso}");
      var now = new Date();
      var today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
      var days = Math.round((deadline - today) / 86400000);
      var v = document.getElementById("chg-countdown-value");
      var s = document.getElementById("chg-countdown-sub");
      if (!isNaN(days) && v && s) {{
        var post = days <= 0;
        v.textContent = post ? "+" + (-days) : String(days);
        s.textContent = (post ? "Day +" + (-days) + " post-deadline" : days + (days === 1 ? " day" : " days") + " to go") + " · {_e(pulse.get('deadline_label') or 'Jan 1, 2027')}";
      }}
    }})();
  </script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Atom feed
# ---------------------------------------------------------------------------


def _xml(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=False)


def _section_text(sec: dict[str, Any]) -> str:
    lines = []
    for key, title, _ in GROUP_META:
        rows = (sec.get("groups") or {}).get(key) or []
        t = html.unescape(title)
        if not rows:
            lines.append(f"{t}: no changes.")
            continue
        lines.append(f"{t}:")
        for r in rows:
            lines.append(f"  • {r['name']}: " + "; ".join(c["text"] for c in r.get("changes") or []))
    return "\n".join(lines)


def render_atom_feed(digest: dict[str, Any], base_url: str) -> str:
    base = base_url.rstrip("/")
    pulse = digest.get("pulse") or {}
    updated = pulse.get("latest_snapshot_utc") or f"{pulse.get('latest_run')}T00:00:00Z"
    entries: list[str] = []

    def _entry(eid: str, title: str, link: str, ts: str, summary: str, content: str = "") -> str:
        body = f'\n    <content type="text">{_xml(content)}</content>' if content else ""
        return (
            "  <entry>\n"
            f"    <id>{_xml(eid)}</id>\n"
            f"    <title>{_xml(title)}</title>\n"
            f'    <link rel="alternate" type="text/html" href="{_e(link)}" />\n'
            f"    <updated>{_xml(ts)}</updated>\n"
            f"    <summary>{_xml(summary)}</summary>{body}\n"
            "  </entry>"
        )

    latest = digest.get("latest")
    if latest:
        n = latest.get("epa_posture_changed_count", 0)
        summary = (
            f"0 new public FHIR ePA workflow specifications detected between {latest['from_run']} and {latest['to_run']}."
            if n == 0
            else f"{n} payer(s) changed FHIR ePA workflow posture between {latest['from_run']} and {latest['to_run']}."
        )
        summary += (
            f" {pulse.get('public_fhir_epa_specs', 0)} of {pulse.get('deep_payers', 0)} plans publish public FHIR ePA specs;"
            f" {pulse.get('open_plannet', 0)} live Plan-Net endpoints."
        )
        entries.append(
            _entry(
                f"tag:payerlantern.org,2026:changes/{latest['to_run']}",
                f"Weekly run {latest['to_run']}: what moved since {latest['from_run']}",
                f"{base}/changes/#what-moved",
                updated,
                summary,
                _section_text(latest),
            )
        )
    for sec in digest.get("prior_runs") or []:
        entries.append(
            _entry(
                f"tag:payerlantern.org,2026:changes/{sec['to_run']}",
                f"Weekly run {sec['to_run']}: what moved since {sec['from_run']}",
                f"{base}/changes/#prior-runs",
                f"{sec['to_run']}T00:00:00Z",
                _run_counts_line(sec),
                _section_text(sec),
            )
        )
    for c in digest.get("changelog") or []:
        entries.append(
            _entry(
                f"tag:payerlantern.org,2026:changelog/{c.get('id') or c['date']}",
                f"Methodology: {c['title']}",
                f"{base}/changes/#log-{c.get('id') or c['date']}",
                f"{c['date']}T00:00:00Z",
                str(c.get("summary") or ""),
            )
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        "  <id>tag:payerlantern.org,2026:changes</id>\n"
        "  <title>Open Lantern for Payers — Weekly Changes</title>\n"
        "  <subtitle>Field-level weekly diffs of CMS-0057-F payer ePA readiness telemetry and methodology updates.</subtitle>\n"
        f'  <link rel="self" type="application/atom+xml" href="{_e(base)}/feed.xml" />\n'
        f'  <link rel="alternate" type="text/html" href="{_e(base)}/changes/" />\n'
        f"  <updated>{_xml(updated)}</updated>\n"
        "  <author><name>Muhammad Chebli</name></author>\n"
        "  <rights>CC BY 4.0</rights>\n"
        + "\n".join(entries)
        + "\n</feed>\n"
    )


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def latest_snapshot_date(target_dir: Path) -> str | None:
    ds_path = target_dir / "data" / "dataset.json"
    if not ds_path.is_file():
        return None
    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    ts = str(ds.get("telemetry_snapshot_utc") or ds.get("generated_at_utc") or "")
    return ts[:10] or None


def emit_changes_artifacts(
    target_dir: Path,
    base_url: str = DEFAULT_BASE_URL,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Write or remove changes/index.html + feed.xml and toggle index.html links. Returns enabled."""
    target_dir = Path(target_dir)
    snap = latest_snapshot_date(target_dir)
    enabled = changes_enabled(snap, env)
    page_path = target_dir / "changes" / "index.html"
    feed_path = target_dir / "feed.xml"
    index_path = target_dir / "index.html"
    digest = None
    hist_path = target_dir / "data" / "history.json"
    if enabled and hist_path.is_file():
        digest = (json.loads(hist_path.read_text(encoding="utf-8")) or {}).get("changes_digest")
    if enabled and not digest:
        print("[changes] history.json has no changes_digest; skipping /changes/ emission")
        enabled = False

    if index_path.is_file():
        doc = index_path.read_text(encoding="utf-8")
        new_doc = apply_gate_to_index_html(doc, enabled)
        if new_doc != doc:
            index_path.write_text(new_doc, encoding="utf-8")

    if enabled:
        template = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
        page_path.parent.mkdir(parents=True, exist_ok=True)
        page_path.write_text(render_changes_html(digest, base_url, template), encoding="utf-8")
        feed_path.write_text(render_atom_feed(digest, base_url), encoding="utf-8")
        print(f"[changes] /changes/ + feed.xml emitted (snapshot {snap}, gate {CHANGES_MIN_SNAPSHOT_DATE})")
    else:
        if page_path.exists():
            page_path.unlink()
        if page_path.parent.is_dir() and not any(page_path.parent.iterdir()):
            page_path.parent.rmdir()
        if feed_path.exists():
            feed_path.unlink()
        print(
            f"[changes] gated: snapshot {snap} < {CHANGES_MIN_SNAPSHOT_DATE} "
            f"(set {FORCE_ENV_VAR}=1 to preview); /changes/ and feed.xml not emitted"
        )
    return enabled


def main() -> int:
    parser = argparse.ArgumentParser(description="Emit gated /changes/ page and Atom feed.")
    parser.add_argument("--web-dir", type=Path, default=DEFAULT_WEB_DIR)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--write-sitemap", action="store_true", help="Also rewrite the root sitemap.xml.")
    args = parser.parse_args()
    enabled = emit_changes_artifacts(args.web_dir, args.base_url)
    if args.write_sitemap:
        write_root_sitemap(args.web_dir, args.base_url, latest_snapshot_date(args.web_dir) or "", enabled)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
