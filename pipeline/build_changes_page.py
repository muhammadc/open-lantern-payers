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
from datetime import date, datetime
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
    ("epa_specs", "FHIR ePA Specs & Workflows", "Da Vinci CRD, DTR, PAS Submit and PAS Subscription posture, disclosure tier and spec URLs."),
    ("reachability", "Endpoint & SMART Reachability", "Plan-Net FHIR base URLs, Plan-Net probe posture, SMART discovery and developer portal URLs."),
    ("attribution", "Hub & UM Attribution", "PA hub routing, delegated UM carve-outs, live EHR signals and verified ?correct=1 updates."),
)

TIER_BAR_ORDER = (
    ("fhir_documented", "FHIR Specs", "tier-fhir"),
    ("preview_documented", "Previews", "tier-preview"),
    ("hub_announced", "Hub/EHR", "tier-hub"),
    ("delegated_only", "UM-Only", "tier-um"),
    ("undisclosed", "Undisclosed", "tier-undisclosed"),
)

TIER_SHORT_MAP = {
    "fhir_documented": "FHIR Spec",
    "preview_documented": "Portal Preview",
    "hub_announced": "Hub / EHR",
    "delegated_only": "UM-Only",
    "undisclosed": "Undisclosed",
}

SIGNAL_ADDED_KINDS = frozenset({"availity_pa", "onyx_epa", "hub_routing", "live_ehr"})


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


def _parse_iso_date(d: str | None) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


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
    m = re.search(rf"{re.escape(name)}\?v=(\d+)", template_html)
    return f"?v={m.group(1)}" if m else ""


def _default_window_mode(latest: dict[str, Any] | None) -> str:
    """Choose '7d' when the latest run is <5 days wide or has 0 ePA spec changes; else 'latest'."""
    if not latest:
        return "all"
    if int(latest.get("epa_posture_changed_count") or 0) == 0:
        return "7d"
    d_from = _parse_iso_date(latest.get("from_run"))
    d_to = _parse_iso_date(latest.get("to_run"))
    if d_from and d_to and (d_to - d_from).days < 5:
        return "7d"
    return "latest"


def _direction_meta(row: dict[str, Any]) -> tuple[str, str]:
    direction = str(row.get("direction") or "neutral")
    if direction == "down":
        return "sig-down", "Regressed"
    if direction == "mixed":
        return "sig-flapping", "Mixed"
    if direction == "up":
        kinds = {str(c.get("kind") or "") for c in row.get("changes") or []}
        if kinds and kinds <= SIGNAL_ADDED_KINDS:
            return "sig-up", "Signal Added"
        return "sig-up", "Advanced"
    return "sig-info", "Updated"


def _score_pill_html(row: dict[str, Any]) -> str:
    sb = row.get("score_before")
    sa = row.get("score_after")
    if sb is not None and sa is not None:
        sb_i, sa_i = int(sb), int(sa)
        delta = sa_i - sb_i
        if delta == 0:
            return (
                f'<span class="chg-score-pill is-zero" title="No net rubric point change (sub-score cap met or unscored signal)">'
                f'Score {sa_i} (0 Δ)</span>'
            )
        cls = "is-up" if delta > 0 else "is-down"
        sign = "+" if delta > 0 else ""
        flap = '<span class="chg-flap-note" title="Total score includes a Plan-Net endpoint whose posture oscillated across recent runs">endpoint flapping</span>' if row.get("score_flapping") else ""
        return (
            f'<span class="chg-transition" title="Open Lantern readiness score, v2-normalized (0–100)">'
            f'<span class="chg-val-before">{sb_i}</span><span aria-hidden="true">→</span>'
            f'<span class="chg-val-after {cls}">{sa_i}</span>'
            f'<span class="chg-delta-chip {cls}">{sign}{delta}</span>{flap}</span>'
        )
    if sa is not None:
        return (
            f'<span class="chg-score-pill is-zero" title="Current Open Lantern readiness score (0–100)">'
            f'Score {int(sa)} (0 Δ)</span>'
        )
    return '<span class="chg-score-pill is-zero">Score — (0 Δ)</span>'


def _change_line_html(c: dict[str, Any]) -> str:
    text = _e(c.get("text") or "")
    host = c.get("endpoint_host")
    url = c.get("endpoint_url")
    kind = str(c.get("kind") or "")
    suffix = ""
    if host and kind in ("posture", "smart_config", "plannet_resources"):
        suffix = f' <code class="chg-host-chip" title="{_e(url or host)}">{_e(host)}</code>'
    elif url and kind in ("spec_url", "portal_url") and str(url).startswith("https://"):
        suffix = f' <a class="chg-inline-link mono" href="{_e(url)}" target="_blank" rel="noopener nofollow">open ↗</a>'
    return f"<li>{text}{suffix}</li>"


def _group_rows_html(rows: list[dict[str, Any]], payer_prefix: str, fallback_date: str = "") -> str:
    items = []
    for r in rows:
        href = f"{payer_prefix}payer/{_e(r['slug'])}/"
        d = str(r.get("run_date") or fallback_date or "")
        cls, lbl = _direction_meta(r)
        score = _score_pill_html(r)
        changes = "".join(_change_line_html(c) for c in r.get("changes") or [])
        extra = ""
        if r.get("source_url"):
            extra = f'<a class="chg-source" href="{_e(r["source_url"])}" target="_blank" rel="noopener nofollow">source ↗</a>'
        reg_tag = '<span class="chg-kind-tag" title="Registry-tracked organization (not deep-audited)">registry</span>' if r.get("kind") == "registry" else ""
        items.append(
            f'<li class="chg-row" data-payer="{_e((r["name"] + " " + r["slug"]).lower())}" data-dir="{_e(r.get("direction") or "neutral")}">'
            '<div class="chg-row-head">'
            f'<time class="chg-row-date mono" datetime="{_e(d)}">{_e(d or "—")}</time>'
            '<div class="chg-row-main">'
            f'<a class="chg-payer" href="{href}">{_e(r["name"])}</a>{reg_tag}'
            f'<span class="chg-signal-pill {cls}">{lbl}</span>'
            f"{score}{extra}"
            "</div></div>"
            f'<ul class="chg-change-list">{changes}</ul>'
            "</li>"
        )
    return f'<ul class="chg-rows">{"".join(items)}</ul>'


def _groups_html(section: dict[str, Any], payer_prefix: str, heading_tag: str = "h3") -> str:
    out = []
    groups = section.get("groups") or {}
    from_run = section.get("from_run") or ""
    to_run = section.get("to_run") or ""
    for key, title, lead in GROUP_META:
        rows = groups.get(key) or []
        if not rows:
            out.append(
                f'<div class="chg-group chg-group-empty" data-group="{key}">'
                f'<div class="chg-group-empty-row">'
                f'<span class="chg-group-empty-title">{_e(title)}</span>'
                f'<span class="chg-group-count">0 payers · no changes ({_e(from_run)} → {_e(to_run)})</span>'
                f'</div></div>'
            )
            continue
        out.append(
            f'<div class="chg-group" data-group="{key}">'
            f'<div class="chg-group-head"><{heading_tag}>{_e(title)}</{heading_tag}>'
            f'<span class="chg-group-count">{len(rows)} payer{"s" if len(rows) != 1 else ""}</span></div>'
            f'<p class="chg-group-lead">{_e(lead)}</p>'
            f'{_group_rows_html(rows, payer_prefix, to_run)}</div>'
        )
    return "".join(out)


def _noise_summary_parts(section: dict[str, Any]) -> tuple[list[str], list[str]]:
    s = section.get("suppressed") or {}
    short: list[str] = []
    full: list[str] = []
    if s.get("transient"):
        n = s["transient"]
        short.append(f"{n} transient")
        full.append(f"{n} transient no-response transition{'s' if n != 1 else ''} with unchanged endpoint configuration")
    if s.get("flapping"):
        n = s["flapping"]
        short.append(f"{n} flapping")
        full.append(f"{n} flapping-endpoint event{'s' if n != 1 else ''}")
    if s.get("methodology_score_shifts"):
        n = s["methodology_score_shifts"]
        short.append(f"{n} rubric-only")
        full.append(f"{n} rubric-only score shift{'s' if n != 1 else ''}")
    if s.get("portal_text_revisions"):
        n = s["portal_text_revisions"]
        short.append(f"{n} portal text")
        full.append(f"{n} portal text revision{'s' if n != 1 else ''} without signal changes")
    return short, full


def _suppressed_html(section: dict[str, Any]) -> str:
    _, full = _noise_summary_parts(section)
    if not full:
        return ""
    return f'<p class="changes-noise-note"><strong>Filtered as noise:</strong> {"; ".join(_e(p) for p in full)}.</p>'


def _inline_sparkline_svg(points: list[int], tone_cls: str) -> str:
    """Minimal inline bar/step SVG sparkline (zero external deps, crisp at 1x/2x)."""
    if not points:
        return '<svg class="chg-spark" viewBox="0 0 88 24" aria-hidden="true"></svg>'
    w, h = 88, 24
    lo = min(points)
    hi = max(points)
    span = max(hi - lo, 1)
    n = len(points)
    if n == 1:
        x_mid = w / 2
        y = h - 4
        return (
            f'<svg class="chg-spark {tone_cls}" viewBox="0 0 {w} {h}" aria-hidden="true">'
            f'<line x1="0" y1="{y}" x2="{w}" y2="{y}" stroke="currentColor" stroke-width="1.5" stroke-opacity="0.35"/>'
            f'<circle cx="{x_mid:.1f}" cy="{y:.1f}" r="2.5" fill="currentColor"/></svg>'
        )
    gap = 2.0
    bw = max(2.0, (w - gap * (n - 1)) / n)
    bars = []
    for i, val in enumerate(points):
        norm = 0.22 + 0.72 * ((val - lo) / span) if hi > lo else 0.55
        bh = max(3.0, round(norm * (h - 3), 1))
        x = round(i * (bw + gap), 1)
        y = round(h - bh - 1, 1)
        op = "1" if i == n - 1 else "0.45"
        bars.append(f'<rect x="{x}" y="{y}" width="{bw:.1f}" height="{bh}" rx="1" fill="currentColor" fill-opacity="{op}"/>')
    return f'<svg class="chg-spark {tone_cls}" viewBox="0 0 {w} {h}" aria-hidden="true">{"".join(bars)}</svg>'


def _window_delta(
    series: list[dict[str, Any]],
    key: str,
    win_from: str | None,
    win_to: str | None,
) -> int | None:
    vals = {str(s.get("run_id") or ""): s.get(key) for s in series if s.get(key) is not None}
    if len(vals) < 2:
        return None
    ordered = sorted(vals.items())
    end_val = int(vals[win_to]) if (win_to and win_to in vals) else int(ordered[-1][1])
    if win_from and win_from in vals:
        return end_val - int(vals[win_from])
    # Fallback when win_from predates this dimension (e.g. ePA series started 2026-12-08)
    start_val = int(ordered[0][1])
    return end_val - start_val


def _delta_chip_html(delta: int | None, card_id: str) -> str:
    if delta is None:
        return f'<span class="chg-kpi-delta is-flat" data-kpi-delta="{card_id}">—</span>'
    if delta > 0:
        return f'<span class="chg-kpi-delta is-up" data-kpi-delta="{card_id}">+{delta}</span>'
    if delta < 0:
        return f'<span class="chg-kpi-delta is-down" data-kpi-delta="{card_id}">{delta}</span>'
    return f'<span class="chg-kpi-delta is-flat" data-kpi-delta="{card_id}">0 Δ</span>'


def _readiness_strip_html(
    pulse: dict[str, Any],
    series: list[dict[str, Any]],
    win_from: str | None,
    win_to: str | None,
) -> str:
    deep = int(pulse.get("deep_payers") or 0)
    tier_totals = {t["tier"]: int(t.get("count") or 0) for t in (pulse.get("tier_totals") or [])}
    hub_ehr = int(pulse.get("hub_ehr_signal") if pulse.get("hub_ehr_signal") is not None else tier_totals.get("hub_announced", 0))

    cards = [
        (
            "fhir_docs",
            "tone-teal",
            "Public FHIR ePA Specs",
            int(pulse.get("public_fhir_epa_specs") or 0),
            f"of {deep} deep-audited",
        ),
        (
            "preview_docs",
            "tone-amber",
            "Portal ePA Previews",
            int(pulse.get("preview_epa") or 0),
            "coming-soon &amp; hub previews",
        ),
        (
            "hub_ehr_signal",
            "tone-slate",
            "Hub &amp; Live EHR ePA Signals",
            hub_ehr,
            "excl. spec &amp; preview tiers",
        ),
        (
            "open_plannet",
            "tone-emerald",
            "Open FHIR Plan-Net Endpoints (A2/A3)",
            int(pulse.get("open_plannet") or 0),
            f"+{int(pulse.get('metadata_only_plannet') or 0)} metadata-only (A1)",
        ),
    ]
    out = []
    for key, tone, label, value, sub in cards:
        pts = [int(s[key]) for s in series if s.get(key) is not None]
        d = _window_delta(series, key, win_from, win_to)
        out.append(
            f'<div class="chg-kpi-card {tone}" data-kpi-card="{key}">'
            f'<div class="chg-kpi-top"><span class="chg-kpi-label">{label}</span>{_delta_chip_html(d, key)}</div>'
            f'<div class="chg-kpi-bottom">'
            f'<div class="chg-kpi-num-wrap"><span class="chg-kpi-value mono">{value}</span><span class="chg-kpi-sub">{sub}</span></div>'
            f'{_inline_sparkline_svg(pts, tone)}'
            f'</div></div>'
        )
    return f'<div class="chg-readiness-strip" aria-label="Longitudinal readiness metrics across {deep} deep-audited plans">{"".join(out)}</div>'


def _tier_bar_html(tier_totals: list[dict[str, Any]], deep_payers: int) -> str:
    by_tier = {str(t.get("tier") or ""): int(t.get("count") or 0) for t in tier_totals}
    total = sum(by_tier.values()) or deep_payers or 1
    segs = []
    legend = []
    for tier_key, short_lbl, css_cls in TIER_BAR_ORDER:
        cnt = by_tier.get(tier_key, 0)
        if tier_key not in by_tier and cnt == 0:
            continue
        pct = (cnt / total) * 100.0
        if cnt > 0:
            segs.append(
                f'<span class="chg-tier-seg {css_cls}" style="width:{pct:.2f}%" '
                f'title="{cnt} {short_lbl} ({pct:.1f}%)"></span>'
            )
        legend.append(
            f'<span class="chg-tier-leg-item"><span class="chg-tier-dot {css_cls}" aria-hidden="true"></span>'
            f'<strong class="mono">{cnt}</strong> {short_lbl}</span>'
        )
    return (
        '<div class="chg-tier-bar-wrap chg-tier-totals" aria-label="Current readiness tier breakdown">'
        f'<div class="chg-tier-bar" role="img" aria-label="{_e(total)} deep-audited plans breakdown">{"".join(segs)}</div>'
        f'<div class="chg-tier-legend">{"".join(legend)}</div>'
        '</div>'
    )


def _tier_badge_html(tier: str | None, short_label: str | None = None) -> str:
    t = str(tier or "undisclosed")
    lbl = short_label or TIER_SHORT_MAP.get(t, t)
    cls = {
        "fhir_documented": "tier-badge-fhir",
        "preview_documented": "tier-badge-preview",
        "hub_announced": "tier-badge-hub",
        "delegated_only": "tier-badge-um",
    }.get(t, "tier-badge-neutral")
    return f'<span class="chg-tier-badge {cls}">{_e(lbl)}</span>'


def _fv_cell_html(val: str | None, is_oob: bool, baseline_run: str | None, is_tier_col: bool, row: dict[str, Any]) -> str:
    if not val:
        return f'<td class="mono muted" data-sort="">—</td>'
    if is_oob:
        is_initial = bool(baseline_run) and val <= baseline_run
        note = (
            f"Already present in initial Dec 2026 baseline audit (≤ {val}); true launch date may be earlier"
            if is_initial
            else f"Already present when payer joined the deep-audit cohort (≤ {val}); true launch date may be earlier"
        )
        pill = f'<span class="chg-baseline-pill" title="{_e(note)}" aria-label="Baseline (≤ {_e(val)})" data-baseline="≤ {_e(val)}">Baseline</span>'
        if is_tier_col:
            badge = _tier_badge_html(row.get("current_tier"), row.get("current_tier_short"))
            return f'<td class="chg-fv-tier-cell" data-sort="{_e(val)}"><div class="chg-fv-tier-stack">{badge}{pill}</div></td>'
        return f'<td class="mono" data-sort="{_e(val)}">{pill}</td>'
    if is_tier_col:
        badge = _tier_badge_html(row.get("current_tier"), row.get("current_tier_short"))
        return f'<td class="chg-fv-tier-cell" data-sort="{_e(val)}"><div class="chg-fv-tier-stack">{badge}<span class="chg-fv-date mono">{_e(val)}</span></div></td>'
    return f'<td class="mono chg-fv-date-new" data-sort="{_e(val)}">{_e(val)}</td>'


def _first_visible_html(fv: dict[str, Any], payer_prefix: str) -> str:
    rows = fv.get("payers") or []
    if not rows:
        return ""
    baseline_run = fv.get("baseline_run") or "2026-12-08"
    plannet_baseline = fv.get("plannet_baseline_run") or "2026-12-06"
    n_post = sum(1 for r in rows if r.get("has_post_baseline"))
    cols = (
        ("epa", "Public ePA tier"),
        ("crd", "CRD"),
        ("dtr", "DTR"),
        ("pas_submit", "PAS Submit"),
        ("pas_updates_push", "PAS Subscription"),
    )
    body = []
    for r in rows:
        oob = set(r.get("on_or_before") or [])
        tds = [
            _fv_cell_html(r.get(k), k in oob, baseline_run, k == "epa", r)
            for k, _ in cols
        ]
        latest_d = str(r.get("latest_milestone_date") or r.get("epa") or r.get("crd") or "")
        is_post = "1" if r.get("has_post_baseline") else "0"
        if r.get("has_post_baseline"):
            latest_cell = f'<td class="mono chg-fv-date-new" data-sort="{_e(latest_d)}">{_e(latest_d)}</td>'
        else:
            latest_cell = f'<td class="mono muted" data-sort="{_e(latest_d)}"><span class="chg-baseline-pill" title="Baseline ≤ {_e(latest_d)}">≤ {_e(latest_d)}</span></td>'
        body.append(
            f'<tr data-post-baseline="{is_post}" data-payer-name="{_e(r["name"].lower())}" data-tier="{_e(r.get("current_tier") or "")}" data-latest="{_e(latest_d)}">'
            f'<th scope="row"><a href="{payer_prefix}payer/{_e(r["slug"])}/">{_e(r["name"])}</a></th>'
            f'{"".join(tds)}{latest_cell}</tr>'
        )
    head_btns = [
        '<th scope="col"><button type="button" class="chg-sort-btn" data-fv-sort="name">Payer <span class="chg-sort-ind" aria-hidden="true">↕</span></button></th>'
    ]
    for key, lbl in cols:
        head_btns.append(
            f'<th scope="col"><button type="button" class="chg-sort-btn" data-fv-sort="{key}">{_e(lbl)} <span class="chg-sort-ind" aria-hidden="true">↕</span></button></th>'
        )
    head_btns.append(
        '<th scope="col"><button type="button" class="chg-sort-btn is-active" data-fv-sort="latest">Latest <span class="chg-sort-ind" aria-hidden="true">↓</span></button></th>'
    )
    return (
        '<div class="chg-first-visible">'
        '<div class="chg-fv-head">'
        '<div>'
        '<h3 id="first-visible">First Observed ePA Milestones by Payer</h3>'
        f'<p class="chg-group-lead">Earliest snapshot in which each public ePA signal appeared. '
        f'Plan-Net telemetry began <span class="mono">{_e(plannet_baseline)}</span>; full ePA workflow tracking began <span class="mono">{_e(baseline_run)}</span>. '
        f'“Baseline” marks signals already present when a payer entered the archive (≤ {_e(baseline_run)} or cohort expansion); true launch date may be earlier.</p>'
        '</div>'
        '<div class="chg-fv-toggle" role="group" aria-label="Filter milestone rows">'
        f'<button type="button" class="chg-seg-btn is-active" data-fv-filter="post" aria-pressed="true">Newly observed since baseline ({n_post})</button>'
        f'<button type="button" class="chg-seg-btn" data-fv-filter="all" aria-pressed="false">All payers with ePA signals ({len(rows)})</button>'
        '</div></div>'
        '<div class="table-wrap"><table class="data-table chg-fv-table" id="chg-fv-table">'
        f'<thead><tr>{"".join(head_btns)}</tr></thead><tbody>{"".join(body)}</tbody></table></div></div>'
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
        bits.append(f"+{sec['cohort_added']} cohort")
    return " · ".join(bits)


def _changelog_category(entry: dict[str, Any]) -> tuple[str, str]:
    explicit = entry.get("category")
    if explicit:
        return str(explicit), "cat-neutral"
    cid = str(entry.get("id") or "").lower()
    title = str(entry.get("title") or "").lower()
    text = f"{cid} {title}"
    if "scorecard" in text or "v2" in text or "rubric" in text:
        return "Scorecard", "cat-amber"
    if "mcp" in text or "llms" in text or "feed" in text or "changes" in text:
        return "Discovery", "cat-teal"
    if "dossier" in text or "pages" in text:
        return "Dossiers", "cat-slate"
    if "pdf" in text or "surfaces" in text or "dismissal" in text:
        return "Pipeline", "cat-slate"
    if "npd" in text or "ndh" in text or "registry" in text:
        return "Registry", "cat-neutral"
    return "Platform", "cat-neutral"


def _merge_runs_for_ssr(all_runs: list[dict[str, Any]], mode: str, latest_run: str) -> list[dict[str, Any]]:
    if not all_runs:
        return []
    if mode == "latest":
        return [all_runs[0]]
    if mode == "all":
        return all_runs
    days_back = 7 if mode == "7d" else 30
    d_end = _parse_iso_date(latest_run)
    if not d_end:
        return all_runs
    picked = [r for r in all_runs if (d := _parse_iso_date(r.get("to_run"))) and (d_end - d).days <= days_back]
    return picked or [all_runs[0]]


def _mcp_section_html(base_url: str, deep_n: int, uni_n: int) -> str:
    """Render Remote MCP Server reference and tabbed client code examples (zero external deps)."""
    base = base_url.rstrip("/")
    endpoint = f"{base}/mcp"
    server_card_url = f"{base}/.well-known/mcp/server-card.json"

    claude_cli = f"claude mcp add --transport http open-lantern {endpoint}"
    claude_json = json.dumps(
        {
            "mcpServers": {
                "open-lantern": {
                    "command": "npx",
                    "args": ["-y", "mcp-remote", endpoint],
                }
            }
        },
        indent=2,
    )
    claude_api = f'''import anthropic

client = anthropic.Anthropic()
resp = client.messages.create(
    model="claude-sonnet-4-5",
    max_tokens=1024,
    mcp_servers=[{{
        "type": "url",
        "url": "{endpoint}",
        "name": "open-lantern",
    }}],
    messages=[{{
        "role": "user",
        "content": "Which US health plans publish open FHIR ePA specs right now?"
    }}],
)
print(resp.content)'''

    openai_py = f'''from openai import OpenAI

client = OpenAI()
resp = client.responses.create(
    model="gpt-5",
    tools=[{{
        "type": "mcp",
        "server_label": "open_lantern",
        "server_url": "{endpoint}",
        "require_approval": "never",
    }}],
    input="Compare Aetna and Humana's 45/25/15/15 CMS-0057-F readiness scores.",
)
print(resp.output_text)'''

    gemini_cli = json.dumps(
        {
            "mcpServers": {
                "open-lantern": {
                    "httpUrl": endpoint,
                }
            }
        },
        indent=2,
    )
    gemini_py = f'''import httpx
from google import genai

# Fetch live summary or payer dossier from the stateless MCP endpoint
summary = httpx.post(
    "{endpoint}",
    json={{
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {{"name": "get_epa_market_summary", "arguments": {{}}}},
    }},
    timeout=15.0,
).json()["result"]["content"][0]["text"]

client = genai.Client()
resp = client.models.generate_content(
    model="gemini-2.5-flash",
    contents=f"Summarize CMS-0057-F ePA readiness in 3 bullets:\\n{{summary}}",
)
print(resp.text)'''

    cursor_json = json.dumps(
        {
            "mcpServers": {
                "open-lantern": {
                    "url": endpoint,
                }
            }
        },
        indent=2,
    )

    curl_cmd = f'''# Health & discovery (GET)
curl -s {endpoint} | jq .

# Market-wide CMS-0057-F summary
curl -s {endpoint} \\
  -H "Content-Type: application/json" \\
  -d '{{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{{"name":"get_epa_market_summary","arguments":{{}}}}}}' | jq .

# Search deep-audited payers with open FHIR ePA specs
curl -s {endpoint} \\
  -H "Content-Type: application/json" \\
  -d '{{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{{"name":"search_payers","arguments":{{"disclosure_tier":"fhir_documented"}}}}}}' | jq .

# Fetch a single payer dossier + 45/25/15/15 score breakdown
curl -s {endpoint} \\
  -H "Content-Type: application/json" \\
  -d '{{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{{"name":"get_payer_dossier","arguments":{{"payer_id":"humana"}}}}}}' | jq .'''

    python_sdk = f'''import httpx

def call_mcp(tool_name: str, arguments: dict | None = None) -> str:
    res = httpx.post(
        "{endpoint}",
        json={{
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {{"name": tool_name, "arguments": arguments or {{}}}},
        }},
        timeout=15.0,
    )
    res.raise_for_status()
    return res.json()["result"]["content"][0]["text"]

print(call_mcp("search_payers", {{"state": "CA", "um_vendor": "evicore"}}))
print(call_mcp("get_payer_dossier", {{"payer_id": "aetna"}}))'''

    def _code_block(label: str, code: str, lang: str, cid: str) -> str:
        return (
            '<div class="chg-code-card">'
            '<div class="chg-code-head">'
            f'<span class="chg-code-label mono">{_e(label)}</span>'
            f'<button type="button" class="chg-copy-btn mono" data-copy-target="{cid}">Copy</button>'
            '</div>'
            f'<pre class="chg-code-pre" data-lang="{_e(lang)}"><code id="{cid}" class="mono">{_e(code)}</code></pre>'
            '</div>'
        )

    tabs = [
        ("claude", "Claude", True),
        ("openai", "ChatGPT / OpenAI", False),
        ("gemini", "Gemini", False),
        ("cursor", "Cursor / VS Code", False),
        ("curl", "cURL", False),
        ("python", "Python", False),
    ]
    tab_btns = "".join(
        f'<button type="button" role="tab" class="chg-mcp-tab{" is-active" if active else ""}" '
        f'id="mcp-tab-{tid}" aria-controls="mcp-panel-{tid}" '
        f'aria-selected="{"true" if active else "false"}" data-mcp-tab="{tid}">{_e(lbl)}</button>'
        for tid, lbl, active in tabs
    )

    panels = "".join(
        [
            '<div role="tabpanel" id="mcp-panel-claude" aria-labelledby="mcp-tab-claude" class="chg-mcp-panel" data-mcp-panel="claude">'
            f'<p class="chg-mcp-note"><strong>Claude.ai / Desktop:</strong> Add custom connector URL <code class="mono">{_e(endpoint)}</code> (no auth). '
            'For <strong>Claude Code</strong> CLI, run the command below; for older Desktop builds, use <code>mcp-remote</code>.</p>'
            + _code_block("Claude Code CLI", claude_cli, "bash", "code-claude-cli")
            + _code_block("claude_desktop_config.json (via mcp-remote)", claude_json, "json", "code-claude-json")
            + _code_block("Anthropic Messages API (Python)", claude_api, "python", "code-claude-api")
            + '</div>',
            '<div role="tabpanel" id="mcp-panel-openai" aria-labelledby="mcp-tab-openai" class="chg-mcp-panel" data-mcp-panel="openai" hidden>'
            f'<p class="chg-mcp-note"><strong>ChatGPT:</strong> Enable Developer Mode → Connectors → Create with server URL <code class="mono">{_e(endpoint)}</code> (no authentication). '
            'Or call it directly from the OpenAI <strong>Responses API</strong>:</p>'
            + _code_block("OpenAI Responses API (Python)", openai_py, "python", "code-openai-py")
            + '</div>',
            '<div role="tabpanel" id="mcp-panel-gemini" aria-labelledby="mcp-tab-gemini" class="chg-mcp-panel" data-mcp-panel="gemini" hidden>'
            f'<p class="chg-mcp-note"><strong>Gemini CLI:</strong> Add <code class="mono">{_e(endpoint)}</code> to <code>~/.gemini/settings.json</code>. '
            'From the <strong>google-genai</strong> SDK, fetch JSON-RPC tool outputs directly or pass <code>/llms-full.txt</code> as context:</p>'
            + _code_block("Gemini CLI (~/.gemini/settings.json)", gemini_cli, "json", "code-gemini-cli")
            + _code_block("Gemini API (google-genai Python)", gemini_py, "python", "code-gemini-py")
            + '</div>',
            '<div role="tabpanel" id="mcp-panel-cursor" aria-labelledby="mcp-tab-cursor" class="chg-mcp-panel" data-mcp-panel="cursor" hidden>'
            '<p class="chg-mcp-note">Drop into <code>.cursor/mcp.json</code> (Cursor) or <code>.vscode/mcp.json</code> (VS Code Copilot MCP) to expose all 3 tools and 3 resources in your editor:</p>'
            + _code_block(".cursor/mcp.json · .vscode/mcp.json", cursor_json, "json", "code-cursor-json")
            + '</div>',
            '<div role="tabpanel" id="mcp-panel-curl" aria-labelledby="mcp-tab-curl" class="chg-mcp-panel" data-mcp-panel="curl" hidden>'
            '<p class="chg-mcp-note">Stateless JSON-RPC 2.0 over Streamable HTTP — no session ID, API key, or SDK required:</p>'
            + _code_block("cURL · JSON-RPC 2.0", curl_cmd, "bash", "code-curl")
            + '</div>',
            '<div role="tabpanel" id="mcp-panel-python" aria-labelledby="mcp-tab-python" class="chg-mcp-panel" data-mcp-panel="python" hidden>'
            '<p class="chg-mcp-note">Minimal read-only helper using <code>httpx</code> (or swap for stdlib <code>urllib.request</code>):</p>'
            + _code_block("Python (httpx)", python_sdk, "python", "code-python")
            + '</div>',
        ]
    )

    tools_rows = (
        '<tr><td class="mono chg-mcp-name">search_payers</td>'
        '<td class="mono chg-mcp-args">query, state, disclosure_tier, program, um_vendor, min_score, include_universe, limit</td>'
        f'<td>Search {deep_n} deep-audited plans (or all {uni_n} regulated orgs with <code>include_universe: true</code>).</td></tr>'
        '<tr><td class="mono chg-mcp-name">get_payer_dossier</td>'
        '<td class="mono chg-mcp-args">payer_id <span class="chg-req-tag">required</span></td>'
        '<td>Full readiness dossier + 4-part score breakdown (<code>45/25/15/15</code>) by ID, name, or alias.</td></tr>'
        '<tr><td class="mono chg-mcp-name">get_epa_market_summary</td>'
        '<td class="mono chg-mcp-args">{}</td>'
        '<td>Snapshot date, disclosure tier &amp; workflow counts, regulated lives share, and Availity/OnyxOS hub totals.</td></tr>'
    )
    resources_rows = (
        f'<tr><td class="mono"><a href="{_e(base)}/data/dataset.json" target="_blank" rel="noopener">dataset.json ↗</a></td>'
        '<td class="mono muted">application/json</td>'
        '<td>Full live telemetry dataset (edge-cached 300s).</td></tr>'
        f'<tr><td class="mono"><a href="{_e(base)}/llms.txt" target="_blank" rel="noopener">llms.txt ↗</a></td>'
        '<td class="mono muted">text/markdown</td>'
        '<td>Concise llmstxt.org index and top payer dossiers.</td></tr>'
        f'<tr><td class="mono"><a href="{_e(base)}/llms-full.txt" target="_blank" rel="noopener">llms-full.txt ↗</a></td>'
        '<td class="mono muted">text/markdown</td>'
        f'<td>Single-fetch Markdown reference with rubric and {deep_n}-payer table.</td></tr>'
    )

    return (
        '<section class="page-section section-bordered" id="mcp-access" aria-labelledby="mcp-heading">'
        '<div class="container">'
        '<p class="section-eyebrow">Agent &amp; API Access</p>'
        '<div class="section-header chg-feed-header">'
        '<h2 id="mcp-heading">Remote MCP Server</h2>'
        f'<a class="chg-window-badge mono chg-inline-link" href="{_e(server_card_url)}" target="_blank" rel="noopener">server-card.json ↗</a>'
        '</div>'
        f'<p class="section-lead">Connect Claude, ChatGPT, Gemini, Cursor, or any Model Context Protocol client to query live CMS-0057-F payer readiness across <span class="mono">{deep_n}</span> deep-audited plans and <span class="mono">{uni_n}</span> regulated parent organizations. Read-only, unauthenticated, CC BY 4.0.</p>'
        '<div class="chg-mcp-meta">'
        '<div class="chg-mcp-meta-cell">'
        '<span class="chg-mcp-meta-label">Endpoint URL</span>'
        '<div class="chg-mcp-endpoint-row">'
        f'<code class="mono chg-mcp-endpoint" id="mcp-endpoint-url">{_e(endpoint)}</code>'
        '<button type="button" class="chg-copy-btn mono" data-copy-target="mcp-endpoint-url">Copy</button>'
        '</div></div>'
        '<div class="chg-mcp-meta-cell">'
        '<span class="chg-mcp-meta-label">Transport</span>'
        '<span class="mono chg-mcp-meta-val">Streamable HTTP · JSON-RPC 2.0</span>'
        '</div>'
        '<div class="chg-mcp-meta-cell">'
        '<span class="chg-mcp-meta-label">Auth / Cache</span>'
        '<span class="mono chg-mcp-meta-val">None (read-only) · 300s edge cache</span>'
        '</div>'
        '<div class="chg-mcp-meta-cell">'
        '<span class="chg-mcp-meta-label">Protocol Versions</span>'
        '<span class="mono chg-mcp-meta-val">2025-03-26 · 2026-07-28</span>'
        '</div></div>'
        '<div class="chg-mcp-ref-grid">'
        '<div class="table-wrap"><table class="data-table chg-mcp-table">'
        '<thead><tr><th scope="col">Tool</th><th scope="col">Arguments</th><th scope="col">Description</th></tr></thead>'
        f'<tbody>{tools_rows}</tbody></table></div>'
        '<div class="table-wrap"><table class="data-table chg-mcp-table">'
        '<thead><tr><th scope="col">Resource</th><th scope="col">MIME</th><th scope="col">Description</th></tr></thead>'
        f'<tbody>{resources_rows}</tbody></table></div>'
        '</div>'
        '<div class="chg-mcp-examples">'
        f'<div class="chg-mcp-tablist" role="tablist" aria-label="MCP client setup examples">{tab_btns}</div>'
        f'{panels}'
        '</div>'
        '<div class="chg-mcp-prompts">'
        '<span class="chg-mcp-meta-label">Example prompts once connected</span>'
        '<ul class="chg-prompt-list">'
        '<li>“Which US health plans publish open FHIR ePA specs, and what changed in their scores?”</li>'
        '<li>“Look up Humana’s 45/25/15/15 readiness score breakdown and delegated UM carve-outs.”</li>'
        '<li>“List California plans routing specialty prior auth through EviCore or Carelon.”</li>'
        '</ul></div>'
        '</div></section>'
    )


def _build_ssr_feed_html(runs: list[dict[str, Any]], payer_prefix: str) -> str:
    """Server-render grouped feed rows across the selected initial time window."""
    if not runs:
        return '<p class="changes-empty-state">Only one weekly snapshot is archived so far; diffs start with the next run.</p>'
    grouped: dict[str, list[dict[str, Any]]] = {"epa_specs": [], "reachability": [], "attribution": []}
    for sec in runs:
        to_run = str(sec.get("to_run") or "")
        from_run = str(sec.get("from_run") or "")
        for key in grouped:
            for r in (sec.get("groups") or {}).get(key) or []:
                row_copy = dict(r)
                row_copy.setdefault("run_date", to_run)
                row_copy.setdefault("from_run", from_run)
                grouped[key].append(row_copy)
    for key in grouped:
        grouped[key].sort(key=lambda r: (str(r.get("run_date") or ""), ""), reverse=True)
    window_from = runs[-1].get("from_run") or ""
    window_to = runs[0].get("to_run") or ""
    synth = {"from_run": window_from, "to_run": window_to, "groups": grouped}
    return _groups_html(synth, payer_prefix)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------


def render_changes_html(digest: dict[str, Any], base_url: str, template_html: str) -> str:
    base = base_url.rstrip("/")
    pulse = digest.get("pulse") or {}
    series = digest.get("series") or []
    latest = digest.get("latest")
    prior_runs = list(digest.get("prior_runs") or [])
    all_runs = ([latest] if latest else []) + prior_runs
    latest_run = str(pulse.get("latest_run") or "")
    prev_run = pulse.get("prev_run")
    canonical = f"{base}/changes/"
    dl = deadline_status(latest_run or date.today().isoformat(), pulse.get("deadline_utc") or "2027-01-01")
    css_v = _asset_version(template_html, "styles.css")
    favicon_v = _asset_version(template_html, "favicon.svg")
    pp = "../"

    deep_n = int(pulse.get("deep_payers") or 0)
    uni_n = int(pulse.get("regulated_orgs") or 0)
    fhir_n = int(pulse.get("public_fhir_epa_specs") or 0)
    n_moved = int(latest.get("epa_posture_changed_count") or 0) if latest else 0

    title = "Payer ePA Endpoint & Telemetry Changelog | Open Lantern for Payers"
    desc = (
        f"Longitudinal CMS-0057-F telemetry changelog ({prev_run} to {latest_run}): "
        f"{n_moved} payer{'s' if n_moved != 1 else ''} changed FHIR ePA workflow posture; "
        f"{fhir_n} of {deep_n} plans publish public FHIR ePA specs across {uni_n} regulated parent organizations."
        if prev_run
        else "Longitudinal tracking of CMS-0057-F FHIR ePA specs, developer portals, Plan-Net endpoints, and clearinghouse hubs."
    )

    default_mode = _default_window_mode(latest)
    initial_runs = _merge_runs_for_ssr(all_runs, default_mode, latest_run)

    # --- Section 1: Compact Hero + Inline Metadata + Single 4-Card Longitudinal Strip + Tier Bar
    dl_tone = "tone-warn" if not dl["post"] else "tone-alert"
    dl_value_txt = f"{dl['days']}" if not dl["post"] else f"+{dl['days']}"
    dl_label_txt = "days to Jan 1, 2027" if not dl["post"] else "days post-deadline"
    noise_short, noise_full = _noise_summary_parts(latest or {})
    if noise_full:
        noise_pill = (
            '<details class="chg-noise-details">'
            f'<summary class="chg-meta-pill chg-meta-noise" title="{_e("; ".join(noise_full))}">'
            f'Noise filtered: {_e(" · ".join(noise_short))}</summary>'
            f'<div class="chg-noise-popover"><strong>Filtered as noise ({_e(prev_run)} → {_e(latest_run)}):</strong> '
            f'{_e("; ".join(noise_full))}.</div></details>'
        )
    else:
        noise_pill = '<span class="chg-meta-pill chg-meta-noise">Noise filter active (timeouts &amp; flapping)</span>'

    meta_bar = (
        '<div class="chg-meta-bar">'
        f'<span class="chg-meta-item mono">Latest snapshot: <strong>{_e(latest_run or "—")}</strong></span>'
        f'<span class="chg-meta-pill {dl_tone}" id="chg-countdown-pill">'
        f'<span class="mono" id="chg-countdown-value">{_e(dl_value_txt)}</span> '
        f'<span id="chg-countdown-sub">{_e(dl_label_txt)}</span></span>'
        f'{noise_pill}'
        '<span class="chg-meta-links">'
        '<a href="../feed.xml">Subscribe via Atom</a>'
        '<span aria-hidden="true">·</span>'
        '<a href="../data/exports/run_snapshots.jsonl">Raw JSONL</a>'
        '<span aria-hidden="true">·</span>'
        '<a href="#mcp-access">MCP API</a>'
        '</span></div>'
    )

    init_from = initial_runs[-1].get("from_run") if initial_runs else prev_run
    init_to = initial_runs[0].get("to_run") if initial_runs else latest_run
    readiness_strip = _readiness_strip_html(pulse, series, init_from, init_to)
    tier_bar = _tier_bar_html(pulse.get("tier_totals") or [], deep_n)

    # --- Section 2: Time-Windowed Payer Endpoint Feed
    if latest:
        if n_moved == 0:
            moved_summary = (
                f'<p class="changes-summary chg-zero-epa" id="chg-feed-summary"><strong>0 new public FHIR ePA workflow specifications detected '
                f"between {_e(prev_run)} and {_e(latest_run)}.</strong> Showing longitudinal changes in the selected window.</p>"
            )
        else:
            moved_summary = (
                f'<p class="changes-summary" id="chg-feed-summary"><strong>{n_moved} payer{"s" if n_moved != 1 else ""} changed FHIR ePA workflow posture</strong> '
                f"in the latest run (<span class=\"mono\">{_e(prev_run)} → {_e(latest_run)}</span>).</p>"
            )
    else:
        moved_summary = '<p class="changes-summary" id="chg-feed-summary">Only one snapshot archived so far.</p>'

    # Live counts for initial SSR category chips
    init_counts = {"all": 0, "epa_specs": 0, "reachability": 0, "attribution": 0, "regressions": 0}
    seen_all_slugs: set[str] = set()
    reg_slugs: set[str] = set()
    for sec in initial_runs:
        g = sec.get("groups") or {}
        for k in ("epa_specs", "reachability", "attribution"):
            rows = g.get(k) or []
            init_counts[k] += len(rows)
            for r in rows:
                seen_all_slugs.add(f"{sec.get('to_run')}:{r.get('slug')}:{k}")
                if r.get("direction") == "down":
                    reg_slugs.add(f"{sec.get('to_run')}:{r.get('slug')}:{k}")
    init_counts["all"] = len(seen_all_slugs)
    init_counts["regressions"] = len(reg_slugs)

    latest_pair_lbl = f"Latest Run ({prev_run} → {latest_run})" if prev_run and latest_run else "Latest Run"

    def _win_btn(val: str, lbl: str) -> str:
        act = " is-active" if val == default_mode else ""
        pressed = "true" if val == default_mode else "false"
        return f'<button type="button" class="chg-seg-btn{act}" data-window="{val}" aria-pressed="{pressed}">{_e(lbl)}</button>'

    controls_html = (
        '<div class="chg-feed-controls">'
        '<div class="chg-window-row">'
        '<div class="chg-segmented" role="group" aria-label="Time window">'
        f'{_win_btn("7d", "Last 7 Days")}'
        f'{_win_btn("30d", "Last 30 Days")}'
        f'{_win_btn("latest", latest_pair_lbl)}'
        f'{_win_btn("all", "All Recorded Runs")}'
        '</div>'
        '<div class="chg-payer-filter-wrap">'
        '<label for="chg-payer-filter" class="sr-only">Filter by payer</label>'
        '<input type="search" id="chg-payer-filter" class="chg-payer-input" placeholder="Filter by payer (e.g., Humana, BCBS, Aetna)" autocomplete="off" />'
        '</div></div>'
        '<div class="chg-chip-bar" role="group" aria-label="Filter by change category">'
        f'<button type="button" class="chg-cat-chip is-active" data-cat="all" aria-pressed="true">All Changes <span class="chg-chip-count mono">{init_counts["all"]}</span></button>'
        f'<button type="button" class="chg-cat-chip" data-cat="epa_specs" aria-pressed="false">FHIR ePA Specs &amp; Workflows <span class="chg-chip-count mono">{init_counts["epa_specs"]}</span></button>'
        f'<button type="button" class="chg-cat-chip" data-cat="reachability" aria-pressed="false">Endpoint &amp; SMART Reachability <span class="chg-chip-count mono">{init_counts["reachability"]}</span></button>'
        f'<button type="button" class="chg-cat-chip" data-cat="attribution" aria-pressed="false">Hub &amp; UM Attribution <span class="chg-chip-count mono">{init_counts["attribution"]}</span></button>'
        f'<button type="button" class="chg-cat-chip is-reg" data-cat="regressions" aria-pressed="false">Regressions <span class="chg-chip-count mono">{init_counts["regressions"]}</span></button>'
        '</div></div>'
    )

    feed_container = f'<div id="chg-feed-results">{_build_ssr_feed_html(initial_runs, pp)}</div>'
    first_visible_html = _first_visible_html(digest.get("first_visible") or {}, pp)

    # --- Section 3: Prior Weekly Runs (zero-change / bootstrap hidden by default)
    prior_items = []
    quiet_count = 0
    for sec in prior_runs:
        g = sec.get("groups") or {}
        n_vis = sum(len(g.get(k) or []) for k in ("epa_specs", "reachability", "attribution"))
        is_quiet_row = bool(sec.get("is_quiet")) or bool(sec.get("is_bootstrap")) or (n_vis == 0) or (sec.get("from_run") == sec.get("to_run"))
        if is_quiet_row:
            quiet_count += 1
        note = f'<p class="changes-context-banner">{_e(sec["methodology_note"])}</p>' if sec.get("methodology_note") else ""
        level = (
            ""
            if sec.get("signal_level")
            else '<p class="chg-group-lead">Field-level signals were not archived for this interval; only Plan-Net, ePA tier, hub roster and score dimensions are compared.</p>'
        )
        run_key = f'{sec.get("from_run")}->{sec.get("to_run")}'
        tag = '<span class="chg-quiet-tag">zero-change</span>' if is_quiet_row else ""
        load_btn = (
            f'<button type="button" class="chg-load-btn" data-load-run="{_e(run_key)}">Load in feed ↑</button>'
        )
        hidden_attr = ' hidden data-quiet="true"' if is_quiet_row else ""
        prior_items.append(
            f'<li class="chg-run"{hidden_attr}>'
            f'<details><summary>'
            f'<span class="chg-run-range mono">{_e(sec["from_run"])} → {_e(sec["to_run"])}</span>'
            f'<span class="chg-run-counts mono">{_e(_run_counts_line(sec))}</span>{tag}'
            f'{load_btn}</summary>'
            f'<div class="chg-run-body">{note}{level}{_suppressed_html(sec)}{_groups_html(sec, pp, "h4")}</div></details></li>'
        )
    quiet_toggle = (
        f'<button type="button" class="chg-quiet-toggle" id="chg-toggle-quiet" aria-pressed="false">'
        f'Show {quiet_count} zero-change / bootstrap snapshot{"s" if quiet_count != 1 else ""}</button>'
        if quiet_count > 0
        else ""
    )
    prior_html = (
        f'{quiet_toggle}<ol class="chg-run-log" id="chg-prior-log" reversed>{"".join(prior_items)}</ol>'
        if prior_items
        else '<p class="changes-empty-state">No earlier weekly runs archived.</p>'
    )

    # --- Section 4: Dense Monospace Registry & Methodology Changelog Table
    cl_rows = []
    for c in digest.get("changelog") or []:
        cat_lbl, cat_cls = _changelog_category(c)
        commit_html = (
            f'<a class="mono chg-commit-link" href="{REPO_URL}/commit/{_e(c["commit"])}" target="_blank" rel="noopener">{_e(c["commit"])}</a>'
            if c.get("commit")
            else '<span class="mono muted">—</span>'
        )
        summary = str(c.get("summary") or "").strip()
        if summary:
            sum_cell = (
                f'<details class="chg-log-details"><summary>{_e(c["title"])}</summary>'
                f'<p class="chg-log-detail-body">{_e(summary)}</p></details>'
            )
        else:
            sum_cell = _e(c["title"])
        cl_rows.append(
            f'<tr id="log-{_e(c.get("id") or c["date"])}">'
            f'<td class="mono chg-cl-date"><time datetime="{_e(c["date"])}">{_e(c["date"])}</time></td>'
            f'<td class="chg-cl-cat"><span class="chg-cat-tag {cat_cls}">{_e(cat_lbl)}</span></td>'
            f'<td class="chg-cl-summary">{sum_cell}</td>'
            f'<td class="chg-cl-commit">{commit_html}</td></tr>'
        )
    changelog_html = (
        '<div class="table-wrap"><table class="data-table chg-log-table">'
        '<thead><tr><th scope="col">Date</th><th scope="col">Category</th><th scope="col">Summary</th><th scope="col">Commit</th></tr></thead>'
        f'<tbody>{"".join(cl_rows)}</tbody></table></div>'
    )

    embedded_data = {
        "defaultMode": default_mode,
        "latestRun": latest_run,
        "prevRun": prev_run,
        "deadlineUtc": pulse.get("deadline_utc") or "2027-01-01T00:00:00Z",
        "deadlineLabel": pulse.get("deadline_label") or "Jan 1, 2027",
        "series": series,
        "runs": all_runs,
    }
    embedded_json = json.dumps(embedded_data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    brand = _extract_brand(template_html)
    ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": "Open Lantern for Payers — Payer ePA Endpoint & Telemetry Changelog",
        "url": canonical,
        "description": desc,
        "dateModified": pulse.get("latest_snapshot_utc") or f"{latest_run}T00:00:00Z",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "isPartOf": {"@type": "WebSite", "name": "Open Lantern for Payers", "url": f"{base}/"},
    }
    ld_json = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")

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
  <meta property="og:title" content="Payer ePA Endpoint &amp; Telemetry Changelog · Open Lantern for Payers" />
  <meta property="og:description" content="{_e(desc)}" />
  <meta property="og:image" content="{_e(base)}/changes/og-card.png?v={_e(latest_run.replace('-', ''))}" />
  <meta property="og:image:secure_url" content="{_e(base)}/changes/og-card.png?v={_e(latest_run.replace('-', ''))}" />
  <meta property="og:image:type" content="image/png" />
  <meta property="og:image:width" content="2400" />
  <meta property="og:image:height" content="1260" />
  <meta property="og:image:alt" content="{_e(f'Open Lantern for Payers — Weekly Mandate Pulse Changelog ({prev_run} to {latest_run}): {n_moved} payer ePA posture changes across {deep_n} deep-audited plans.')}" />
  <meta property="article:modified_time" content="{_e(latest_run)}T00:00:00Z" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="Payer ePA Endpoint &amp; Telemetry Changelog · Open Lantern for Payers" />
  <meta name="twitter:description" content="{_e(desc)}" />
  <meta name="twitter:image" content="{_e(base)}/changes/og-card.png?v={_e(latest_run.replace('-', ''))}" />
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
    <section class="page-section chg-hero-section" id="pulse" aria-labelledby="pulse-heading">
      <div class="container">
        <p class="section-eyebrow">Weekly Mandate Pulse</p>
        <h1 class="view-h1" id="pulse-heading">Payer ePA Endpoint &amp; Telemetry Changelog</h1>
        <p class="section-lead chg-hero-lead">Longitudinal tracking of CMS-0057-F FHIR ePA specs, developer portals, Plan-Net endpoints, and clearinghouse hubs across <span class="mono">{deep_n}</span> deep-audited plans and <span class="mono">{uni_n}</span> regulated parent organizations.</p>
        {meta_bar}
        {readiness_strip}
        {tier_bar}
      </div>
    </section>

    <section class="page-section section-bordered" id="what-moved" aria-labelledby="moved-heading">
      <div class="container">
        <p class="section-eyebrow">Payer Telemetry Changes</p>
        <div class="section-header chg-feed-header">
          <h2 id="moved-heading">What Moved Since Last Run</h2>
          <span class="chg-window-badge mono" id="chg-window-badge"></span>
        </div>
        {moved_summary}
        {controls_html}
        {feed_container}
        {first_visible_html}
      </div>
    </section>

    <section class="page-section section-bordered" id="prior-runs" aria-labelledby="prior-heading">
      <div class="container">
        <p class="section-eyebrow">Archive</p>
        <div class="section-header"><h2 id="prior-heading">Prior Weekly Runs</h2></div>
        <p class="section-lead">Earlier snapshot-to-snapshot diffs, newest first. Expand any run inline or load it into the feed above. Download the raw <a href="../data/exports/run_snapshots.jsonl">run snapshots (JSONL)</a>.</p>
        {prior_html}
      </div>
    </section>

    <section class="page-section section-bordered" id="methodology-changelog" aria-labelledby="changelog-heading">
      <div class="container">
        <p class="section-eyebrow">Platform</p>
        <div class="section-header"><h2 id="changelog-heading">Registry &amp; Methodology Changelog</h2></div>
        <p class="section-lead">Platform, registry, and scoring updates logged separately so methodology changes never read as payer progress.</p>
        {changelog_html}
      </div>
    </section>

    {_mcp_section_html(base, deep_n, uni_n)}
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
  <script type="application/json" id="chg-data">{embedded_json}</script>
  <script>
    (function () {{
      var btn = document.getElementById("btn-theme-toggle");
      function syncTheme() {{
        var dark = document.documentElement.getAttribute("data-theme") === "dark";
        btn.textContent = dark ? "Light" : "Dark";
        btn.setAttribute("aria-pressed", dark ? "true" : "false");
      }}
      btn.addEventListener("click", function () {{
        var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        try {{ window.localStorage.setItem("olp-theme", next); }} catch (e) {{}}
        syncTheme();
      }});
      syncTheme();

      var dataEl = document.getElementById("chg-data");
      if (!dataEl) return;
      var DATA = JSON.parse(dataEl.textContent || "{{}}");

      // Live deadline countdown
      var dlMs = Date.parse(DATA.deadlineUtc || "2027-01-01T00:00:00Z");
      var now = new Date();
      var today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
      var dlDays = Math.round((dlMs - today) / 86400000);
      var cdVal = document.getElementById("chg-countdown-value");
      var cdSub = document.getElementById("chg-countdown-sub");
      var cdPill = document.getElementById("chg-countdown-pill");
      if (!isNaN(dlDays) && cdVal && cdSub) {{
        var post = dlDays <= 0;
        cdVal.textContent = post ? "+" + (-dlDays) : String(dlDays);
        cdSub.textContent = post
          ? "days post-deadline · " + (DATA.deadlineLabel || "Jan 1, 2027")
          : "days to " + (DATA.deadlineLabel || "Jan 1, 2027");
        if (cdPill) {{
          cdPill.classList.toggle("tone-alert", post);
          cdPill.classList.toggle("tone-warn", !post);
        }}
      }}

      var GROUP_META = [
        ["epa_specs", "FHIR ePA Specs & Workflows", "Da Vinci CRD, DTR, PAS Submit and PAS Subscription posture, disclosure tier and spec URLs."],
        ["reachability", "Endpoint & SMART Reachability", "Plan-Net FHIR base URLs, Plan-Net probe posture, SMART discovery and developer portal URLs."],
        ["attribution", "Hub & UM Attribution", "PA hub routing, delegated UM carve-outs, live EHR signals and verified ?correct=1 updates."]
      ];
      var SIGNAL_ADDED_KINDS = {{ availity_pa: 1, onyx_epa: 1, hub_routing: 1, live_ehr: 1 }};

      function esc(s) {{
        return String(s == null ? "" : s)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
      }}

      function parseDay(s) {{
        if (!s) return null;
        var p = String(s).slice(0, 10).split("-");
        if (p.length !== 3) return null;
        return Date.UTC(+p[0], +p[1] - 1, +p[2]);
      }}

      var state = {{
        windowMode: DATA.defaultMode || "7d",
        pinnedRunKey: null,
        cat: "all",
        query: ""
      }};

      function activeRuns() {{
        var runs = DATA.runs || [];
        if (!runs.length) return [];
        if (state.pinnedRunKey) {{
          var found = runs.find(function (r) {{ return (r.from_run + "->" + r.to_run) === state.pinnedRunKey; }});
          if (found) return [found];
        }}
        if (state.windowMode === "latest") return [runs[0]];
        if (state.windowMode === "all") return runs;
        var daysBack = state.windowMode === "7d" ? 7 : 30;
        var endMs = parseDay(DATA.latestRun || runs[0].to_run);
        if (endMs == null) return runs;
        var picked = runs.filter(function (r) {{
          var ms = parseDay(r.to_run);
          return ms != null && Math.round((endMs - ms) / 86400000) <= daysBack;
        }});
        return picked.length ? picked : [runs[0]];
      }}

      function dirMeta(row) {{
        var d = row.direction || "neutral";
        if (d === "down") return ["sig-down", "Regressed"];
        if (d === "mixed") return ["sig-flapping", "Mixed"];
        if (d === "up") {{
          var ch = row.changes || [];
          var allAdd = ch.length > 0 && ch.every(function (c) {{ return !!SIGNAL_ADDED_KINDS[c.kind]; }});
          return ["sig-up", allAdd ? "Signal Added" : "Advanced"];
        }}
        return ["sig-info", "Updated"];
      }}

      function scorePill(row) {{
        var sb = row.score_before;
        var sa = row.score_after;
        if (sb != null && sa != null) {{
          var d = (+sa) - (+sb);
          if (d === 0) {{
            return '<span class="chg-score-pill is-zero" title="No net rubric point change (sub-score cap met or unscored signal)">Score ' + esc(sa) + ' (0 Δ)</span>';
          }}
          var cls = d > 0 ? "is-up" : "is-down";
          var sign = d > 0 ? "+" : "";
          var flap = row.score_flapping ? '<span class="chg-flap-note" title="Total score includes a Plan-Net endpoint whose posture oscillated across recent runs">endpoint flapping</span>' : "";
          return '<span class="chg-transition" title="Open Lantern readiness score, v2-normalized (0–100)">' +
            '<span class="chg-val-before">' + esc(sb) + '</span><span aria-hidden="true">→</span>' +
            '<span class="chg-val-after ' + cls + '">' + esc(sa) + '</span>' +
            '<span class="chg-delta-chip ' + cls + '">' + sign + d + '</span>' + flap + '</span>';
        }}
        if (sa != null) {{
          return '<span class="chg-score-pill is-zero">Score ' + esc(sa) + ' (0 Δ)</span>';
        }}
        return '<span class="chg-score-pill is-zero">Score — (0 Δ)</span>';
      }}

      function updateKpiDeltas(winFrom, winTo) {{
        var series = DATA.series || [];
        var keys = ["fhir_docs", "preview_docs", "hub_ehr_signal", "open_plannet"];
        keys.forEach(function (k) {{
          var el = document.querySelector('[data-kpi-delta="' + k + '"]');
          if (!el) return;
          var vals = series.filter(function (s) {{ return s[k] != null; }});
          var delta = null;
          if (vals.length >= 2) {{
            var b = (winTo && vals.find(function (s) {{ return s.run_id === winTo; }})) || vals[vals.length - 1];
            var a = (winFrom && vals.find(function (s) {{ return s.run_id === winFrom; }})) || vals[0];
            if (a && b) delta = (+b[k]) - (+a[k]);
          }}
          el.classList.remove("is-up", "is-down", "is-flat");
          if (delta == null) {{ el.textContent = "—"; el.classList.add("is-flat"); }}
          else if (delta > 0) {{ el.textContent = "+" + delta; el.classList.add("is-up"); }}
          else if (delta < 0) {{ el.textContent = String(delta); el.classList.add("is-down"); }}
          else {{ el.textContent = "0 Δ"; el.classList.add("is-flat"); }}
        }});
      }}

      function renderFeed() {{
        var runs = activeRuns();
        var q = state.query.trim().toLowerCase();
        var grouped = {{ epa_specs: [], reachability: [], attribution: [] }};
        var counts = {{ all: 0, epa_specs: 0, reachability: 0, attribution: 0, regressions: 0 }};

        runs.forEach(function (sec) {{
          var toRun = sec.to_run || "";
          var fromRun = sec.from_run || "";
          ["epa_specs", "reachability", "attribution"].forEach(function (k) {{
            ((sec.groups && sec.groups[k]) || []).forEach(function (r) {{
              var hay = ((r.name || "") + " " + (r.slug || "") + " " + (r.endpoint_host || "")).toLowerCase();
              if (q && hay.indexOf(q) === -1) return;
              var row = Object.assign({{}}, r, {{ run_date: r.run_date || toRun, from_run: r.from_run || fromRun }});
              counts.all += 1;
              counts[k] += 1;
              if (row.direction === "down") counts.regressions += 1;
              if (state.cat === "regressions" && row.direction !== "down") return;
              grouped[k].push(row);
            }});
          }});
        }});

        // Update chip counts
        Object.keys(counts).forEach(function (k) {{
          var chip = document.querySelector('.chg-cat-chip[data-cat="' + k + '"] .chg-chip-count');
          if (chip) chip.textContent = String(counts[k]);
        }});

        // Update window badge & summary
        var winFrom = runs.length ? runs[runs.length - 1].from_run : "";
        var winTo = runs.length ? runs[0].to_run : "";
        var badge = document.getElementById("chg-window-badge");
        if (badge) badge.textContent = winFrom && winTo ? (winFrom + " → " + winTo + " · " + runs.length + (runs.length === 1 ? " run" : " runs")) : "";

        var summary = document.getElementById("chg-feed-summary");
        if (summary) {{
          var outsideNote = "";
          if (q && counts.all === 0 && (state.windowMode !== "all" || state.pinnedRunKey)) {{
            var allMatches = 0;
            (DATA.runs || []).forEach(function (sec) {{
              ["epa_specs", "reachability", "attribution"].forEach(function (k) {{
                ((sec.groups && sec.groups[k]) || []).forEach(function (r) {{
                  var hay = ((r.name || "") + " " + (r.slug || "") + " " + (r.endpoint_host || "")).toLowerCase();
                  if (hay.indexOf(q) !== -1) allMatches += 1;
                }});
              }});
            }});
            if (allMatches > 0) {{
              outsideNote = ' <button type="button" class="chg-inline-action" id="chg-jump-all">View ' + allMatches + ' match' + (allMatches === 1 ? "" : "es") + ' across all runs</button>';
            }}
          }}
          var epaMoved = runs.reduce(function (acc, s) {{ return acc + (+(s.epa_posture_changed_count || 0)); }}, 0);
          var winLabel = state.pinnedRunKey
            ? ("pinned run " + winFrom + " → " + winTo)
            : (state.windowMode === "7d" ? "last 7 days" : (state.windowMode === "30d" ? "last 30 days" : (state.windowMode === "all" ? "all recorded runs" : (winFrom + " → " + winTo))));
          summary.innerHTML = '<strong>' + counts.all + ' payer event' + (counts.all === 1 ? "" : "s") + '</strong> in ' + esc(winLabel) +
            (epaMoved > 0 ? (' · <span class="mono">' + epaMoved + '</span> ePA workflow posture update' + (epaMoved === 1 ? "" : "s")) : '') +
            (q ? (' matching “' + esc(state.query.trim()) + '”') : '') + '.' + outsideNote;
          var jumpBtn = document.getElementById("chg-jump-all");
          if (jumpBtn) {{
            jumpBtn.addEventListener("click", function () {{
              state.pinnedRunKey = null;
              state.windowMode = "all";
              syncWindowButtons();
              renderFeed();
            }});
          }}
        }}

        // Render groups
        var htmlOut = GROUP_META.map(function (meta) {{
          var key = meta[0], title = meta[1], lead = meta[2];
          if (state.cat !== "all" && state.cat !== "regressions" && state.cat !== key) return "";
          var rows = grouped[key];
          rows.sort(function (a, b) {{
            if ((b.run_date || "") !== (a.run_date || "")) return (b.run_date || "").localeCompare(a.run_date || "");
            return (a.name || "").toLowerCase().localeCompare((b.name || "").toLowerCase());
          }});
          if (!rows.length) {{
            return '<div class="chg-group chg-group-empty" data-group="' + key + '">' +
              '<div class="chg-group-empty-row">' +
              '<span class="chg-group-empty-title">' + esc(title) + '</span>' +
              '<span class="chg-group-count">0 payers · no changes (' + esc(winFrom) + ' → ' + esc(winTo) + ')</span>' +
              '</div></div>';
          }}
          var rowsHtml = rows.map(function (r) {{
            var dm = dirMeta(r);
            var regTag = r.kind === "registry" ? '<span class="chg-kind-tag" title="Registry-tracked organization (not deep-audited)">registry</span>' : "";
            var src = r.source_url ? '<a class="chg-source" href="' + esc(r.source_url) + '" target="_blank" rel="noopener nofollow">source ↗</a>' : "";
            var chgItems = (r.changes || []).map(function (c) {{
              var suf = "";
              if (c.endpoint_host && (c.kind === "posture" || c.kind === "smart_config" || c.kind === "plannet_resources")) {{
                suf = ' <code class="chg-host-chip" title="' + esc(c.endpoint_url || c.endpoint_host) + '">' + esc(c.endpoint_host) + '</code>';
              }} else if (c.endpoint_url && (c.kind === "spec_url" || c.kind === "portal_url") && String(c.endpoint_url).indexOf("https://") === 0) {{
                suf = ' <a class="chg-inline-link mono" href="' + esc(c.endpoint_url) + '" target="_blank" rel="noopener nofollow">open ↗</a>';
              }}
              return "<li>" + esc(c.text || "") + suf + "</li>";
            }}).join("");
            return '<li class="chg-row" data-payer="' + esc(((r.name || "") + " " + (r.slug || "")).toLowerCase()) + '" data-dir="' + esc(r.direction || "neutral") + '">' +
              '<div class="chg-row-head">' +
              '<time class="chg-row-date mono" datetime="' + esc(r.run_date || "") + '">' + esc(r.run_date || "—") + '</time>' +
              '<div class="chg-row-main">' +
              '<a class="chg-payer" href="../payer/' + esc(r.slug) + '/">' + esc(r.name) + '</a>' + regTag +
              '<span class="chg-signal-pill ' + dm[0] + '">' + dm[1] + '</span>' +
              scorePill(r) + src +
              '</div></div>' +
              '<ul class="chg-change-list">' + chgItems + '</ul></li>';
          }}).join("");
          return '<div class="chg-group" data-group="' + key + '">' +
            '<div class="chg-group-head"><h3>' + esc(title) + '</h3>' +
            '<span class="chg-group-count">' + rows.length + ' payer' + (rows.length === 1 ? "" : "s") + '</span></div>' +
            '<p class="chg-group-lead">' + esc(lead) + '</p>' +
            '<ul class="chg-rows">' + rowsHtml + '</ul></div>';
        }}).join("");

        var target = document.getElementById("chg-feed-results");
        if (target) target.innerHTML = htmlOut;
        updateKpiDeltas(winFrom, winTo);
      }}

      function syncWindowButtons() {{
        document.querySelectorAll("[data-window]").forEach(function (b) {{
          var on = !state.pinnedRunKey && b.getAttribute("data-window") === state.windowMode;
          b.classList.toggle("is-active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        }});
      }}

      document.querySelectorAll("[data-window]").forEach(function (b) {{
        b.addEventListener("click", function () {{
          state.pinnedRunKey = null;
          state.windowMode = b.getAttribute("data-window");
          syncWindowButtons();
          renderFeed();
        }});
      }});

      document.querySelectorAll("[data-cat]").forEach(function (b) {{
        b.addEventListener("click", function () {{
          state.cat = b.getAttribute("data-cat");
          document.querySelectorAll("[data-cat]").forEach(function (x) {{
            var on = x === b;
            x.classList.toggle("is-active", on);
            x.setAttribute("aria-pressed", on ? "true" : "false");
          }});
          renderFeed();
        }});
      }});

      var pInput = document.getElementById("chg-payer-filter");
      if (pInput) {{
        pInput.addEventListener("input", function () {{
          state.query = pInput.value || "";
          renderFeed();
        }});
      }}

      // Prior run "Load in feed" buttons
      document.querySelectorAll("[data-load-run]").forEach(function (b) {{
        b.addEventListener("click", function (ev) {{
          ev.preventDefault();
          ev.stopPropagation();
          state.pinnedRunKey = b.getAttribute("data-load-run");
          syncWindowButtons();
          renderFeed();
          var sec = document.getElementById("what-moved");
          if (sec && sec.scrollIntoView) sec.scrollIntoView({{ behavior: "smooth", block: "start" }});
        }});
      }});

      // Quiet / bootstrap prior runs toggle
      var quietBtn = document.getElementById("chg-toggle-quiet");
      if (quietBtn) {{
        var showQuiet = false;
        var baseTxt = quietBtn.textContent;
        quietBtn.addEventListener("click", function () {{
          showQuiet = !showQuiet;
          document.querySelectorAll('#chg-prior-log [data-quiet="true"]').forEach(function (li) {{
            li.hidden = !showQuiet;
          }});
          quietBtn.setAttribute("aria-pressed", showQuiet ? "true" : "false");
          quietBtn.textContent = showQuiet ? baseTxt.replace(/^Show /, "Hide ") : baseTxt;
        }});
      }}

      // First Observed Milestones toggle + sortable headers
      var fvTable = document.getElementById("chg-fv-table");
      var fvMode = "post";
      var fvSort = {{ col: "latest", dir: "desc" }};

      function applyFvFilterAndSort() {{
        if (!fvTable) return;
        var tbody = fvTable.tBodies[0];
        if (!tbody) return;
        var rows = Array.prototype.slice.call(tbody.rows);
        var colIdx = {{ name: 0, epa: 1, crd: 2, dtr: 3, pas_submit: 4, pas_updates_push: 5, latest: 6 }}[fvSort.col];
        rows.sort(function (a, b) {{
          if (fvSort.col === "name") {{
            var na = a.getAttribute("data-payer-name") || "";
            var nb = b.getAttribute("data-payer-name") || "";
            return fvSort.dir === "asc" ? na.localeCompare(nb) : nb.localeCompare(na);
          }}
          var ca = (a.cells[colIdx] && a.cells[colIdx].getAttribute("data-sort")) || "";
          var cb = (b.cells[colIdx] && b.cells[colIdx].getAttribute("data-sort")) || "";
          if (!ca && !cb) return (a.getAttribute("data-payer-name") || "").localeCompare(b.getAttribute("data-payer-name") || "");
          if (!ca) return 1;
          if (!cb) return -1;
          var cmp = ca.localeCompare(cb);
          if (cmp === 0) return (a.getAttribute("data-payer-name") || "").localeCompare(b.getAttribute("data-payer-name") || "");
          return fvSort.dir === "asc" ? cmp : -cmp;
        }});
        rows.forEach(function (tr) {{
          var isPost = tr.getAttribute("data-post-baseline") === "1";
          tr.hidden = (fvMode === "post" && !isPost);
          tbody.appendChild(tr);
        }});
      }}

      document.querySelectorAll("[data-fv-filter]").forEach(function (b) {{
        b.addEventListener("click", function () {{
          fvMode = b.getAttribute("data-fv-filter");
          document.querySelectorAll("[data-fv-filter]").forEach(function (x) {{
            var on = x === b;
            x.classList.toggle("is-active", on);
            x.setAttribute("aria-pressed", on ? "true" : "false");
          }});
          applyFvFilterAndSort();
        }});
      }});

      document.querySelectorAll("[data-fv-sort]").forEach(function (b) {{
        b.addEventListener("click", function () {{
          var col = b.getAttribute("data-fv-sort");
          if (fvSort.col === col) {{
            fvSort.dir = fvSort.dir === "desc" ? "asc" : "desc";
          }} else {{
            fvSort.col = col;
            fvSort.dir = col === "name" ? "asc" : "desc";
          }}
          document.querySelectorAll("[data-fv-sort]").forEach(function (x) {{
            var on = x === b;
            x.classList.toggle("is-active", on);
            var ind = x.querySelector(".chg-sort-ind");
            if (ind) ind.textContent = on ? (fvSort.dir === "asc" ? "↑" : "↓") : "↕";
          }});
          applyFvFilterAndSort();
        }});
      }});

      applyFvFilterAndSort();
      renderFeed();

      // Remote MCP Server client tabs + copy-to-clipboard buttons
      document.querySelectorAll("[data-mcp-tab]").forEach(function (tab) {{
        tab.addEventListener("click", function () {{
          var tid = tab.getAttribute("data-mcp-tab");
          document.querySelectorAll("[data-mcp-tab]").forEach(function (t) {{
            var on = t === tab;
            t.classList.toggle("is-active", on);
            t.setAttribute("aria-selected", on ? "true" : "false");
          }});
          document.querySelectorAll("[data-mcp-panel]").forEach(function (p) {{
            p.hidden = p.getAttribute("data-mcp-panel") !== tid;
          }});
        }});
      }});

      document.querySelectorAll("[data-copy-target]").forEach(function (btnCopy) {{
        btnCopy.addEventListener("click", function () {{
          var targetId = btnCopy.getAttribute("data-copy-target");
          var el = targetId ? document.getElementById(targetId) : null;
          if (!el) return;
          var txt = el.textContent || "";
          function flash(label) {{
            var orig = btnCopy.getAttribute("data-orig-label") || btnCopy.textContent;
            btnCopy.setAttribute("data-orig-label", orig);
            btnCopy.textContent = label;
            btnCopy.classList.toggle("is-copied", label === "Copied");
            window.setTimeout(function () {{
              btnCopy.textContent = orig;
              btnCopy.classList.remove("is-copied");
            }}, 1400);
          }}
          if (navigator.clipboard && navigator.clipboard.writeText) {{
            navigator.clipboard.writeText(txt).then(
              function () {{ flash("Copied"); }},
              function () {{ flash("Copy failed"); }}
            );
          }} else {{
            try {{
              var ta = document.createElement("textarea");
              ta.value = txt;
              ta.style.position = "fixed";
              ta.style.opacity = "0";
              document.body.appendChild(ta);
              ta.select();
              document.execCommand("copy");
              document.body.removeChild(ta);
              flash("Copied");
            }} catch (e) {{
              flash("Copy failed");
            }}
          }}
        }});
      }});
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
