"""Generate static per-payer HTML dossier pages, 1200x630 OG cards, and sitemap.

Enables payer-specific Open Graph / Twitter Card link previews on static hosts
(GitHub Pages and Cloudflare Pages) at `<base_url>/payer/<slug>/`, while
keeping legacy `/?payer=<slug>` URLs working in the SPA.

Usage:
    PYTHONPATH=. python3 -m pipeline.build_payer_pages \
        --web-dir web \
        --output-dir /tmp/site-build \
        --base-url https://muhammadc.github.io/open-lantern-payers
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

from pipeline.build_changes_page import emit_changes_artifacts
from pipeline.domain import (
    DEFAULT_BASE_URL,
    disclosure_badge_spec,
    plannet_badge_spec,
    status_badge_spec,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WEB_DIR = ROOT / "web"

CARD_W = 1200
CARD_H = 630

# Editorial Minimalist Light Theme palette matching web/styles.css & web/og-card.png
BG_LIGHT = (250, 250, 250)
CARD_BG = (255, 255, 255)
CARD_SHADOW = (239, 243, 248)
CARD_BORDER = (226, 232, 240)
CHIP_BG = (255, 255, 255)
DIVIDER = (226, 232, 240)
TEXT_INK = (15, 23, 42)
TEXT_SECONDARY = (71, 85, 105)
TEXT_MUTED = (100, 116, 139)
TEXT_DIM = (148, 163, 184)
BLUE_ACCENT = (37, 99, 235)
SKY_LINK = (147, 197, 253)
BRAND_NAVY = (15, 23, 42)
GOLD = (251, 191, 36)
GOLD_SOFT = (254, 243, 199)
EMERALD = (16, 185, 129)
AMBER = (217, 119, 6)
SLATE_RING = (226, 232, 240)

BADGE_STYLE_OK = ((240, 253, 244), (187, 247, 208), (22, 101, 52))
BADGE_STYLE_WARN = ((255, 251, 235), (253, 230, 138), (146, 64, 14))
BADGE_STYLE_INFO = ((239, 246, 255), (191, 219, 254), (30, 64, 175))

FONT_CANDIDATES = {
    "serif_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
    ],
    "sans_regular": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ],
    "sans_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ],
    "mono_regular": [
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
    ],
    "mono_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
    ],
}

_FONT_PATH_CACHE: dict[str, str | None] = {}
_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _resolve_font_path(kind: str) -> str | None:
    if kind not in _FONT_PATH_CACHE:
        found = None
        for p in FONT_CANDIDATES.get(kind, []):
            if Path(p).is_file():
                found = p
                break
        _FONT_PATH_CACHE[kind] = found
    return _FONT_PATH_CACHE[kind]


def get_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (kind, size)
    if key not in _FONT_CACHE:
        path = _resolve_font_path(kind)
        if path:
            _FONT_CACHE[key] = ImageFont.truetype(path, size=size)
        else:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def fmt_lives(n: Any) -> str:
    if n is None:
        return "Unreported"
    try:
        val = int(round(float(n)))
    except (TypeError, ValueError):
        return "Unreported"
    if val <= 0:
        return "Unreported"
    if val >= 1_000_000:
        return f"{val / 1_000_000:.1f}M"
    if val >= 1_000:
        return f"{val / 1_000:.0f}K"
    return f"{val:,}"


def strip_scheme(url: str) -> str:
    return re.sub(r"^https?://", "", url).rstrip("/")


def normalize_base_url(base_url: str) -> str:
    return base_url.strip().rstrip("/")


def _extract_hub_labels_deep(p: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    for h in p.get("intermediary_hubs") or []:
        hid = (h.get("hub_id") or "").lower()
        if hid == "availity" and h.get("prior_auth"):
            labels.append("Availity PA Hub")
        elif hid in ("onyx", "onyxos", "safhir", "onyx-safhir") and h.get("prior_auth"):
            labels.append("OnyxOS ePA Hub")
        elif h.get("prior_auth") and h.get("hub_name"):
            labels.append(str(h["hub_name"]).split("(")[0].strip())
    if p.get("live_ehr_signal"):
        ehr = str(p["live_ehr_signal"])
        if "epic" in ehr.lower():
            labels.append("Epic CRD Rollout")
        elif "athena" in ehr.lower():
            labels.append("athenahealth ePA")
        else:
            labels.append("Direct EHR Signal")
    if p.get("cms_early_adopter"):
        labels.append("CMS Early Adopter")
    # Deduplicate while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for lbl in labels:
        if lbl not in seen:
            seen.add(lbl)
            out.append(lbl)
    return out


def _extract_hub_labels_org(u: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    if u.get("av_pa"):
        labels.append("Availity PA Hub")
    if u.get("ox_pa"):
        labels.append("OnyxOS ePA Hub")
    if u.get("ehr"):
        ehr = str(u["ehr"])
        if "epic" in ehr.lower():
            labels.append("Epic CRD Rollout")
        else:
            labels.append(ehr[:24])
    if u.get("ea"):
        labels.append("CMS Early Adopter")
    return labels


def _plannet_badge(posture: str | None) -> tuple[str, tuple[int, int, int]]:
    return plannet_badge_spec(posture)


def _disclosure_badge(tier: str | None, hub_labels: list[str]) -> tuple[str, tuple[int, int, int]]:
    return disclosure_badge_spec(tier, hub_labels)


def _status_badge_org(u: dict[str, Any], hub_labels: list[str]) -> tuple[str, tuple[int, int, int]]:
    return status_badge_spec(u.get("status"), hub_labels)


def build_payer_record(
    *,
    kind: str,
    raw: dict[str, Any],
    base_url: str,
    snapshot_date: str,
    og_version: str = "",
) -> dict[str, Any]:
    """Normalize a deep-audited payer or registry-only org for HTML + OG rendering."""
    base_clean = normalize_base_url(base_url)
    ver_tag = (og_version or snapshot_date.replace("-", "") or "light").strip()

    if kind == "deep":
        slug = str(raw["payer_id"])
        name = str(raw.get("display_name") or slug)
        segment = str(raw.get("segment") or "US Health Plan")
        epa = raw.get("epa_depth") or {}
        footprint = str(epa.get("footprint_label") or "")
        if not footprint:
            states = epa.get("states") or []
            footprint = "National" if "NATIONAL" in states else ", ".join(states[:4])
        score = int(raw.get("open_lantern_score") or 0)
        s_epa = int(raw.get("score_epa_specs") or 0)
        s_hub = int(raw.get("score_hub_ehr") or 0)
        s_fhir = int(raw.get("score_fhir_baseline") or 0)
        s_dev = int(raw.get("score_dev_portal") or 0)
        hub_labels = _extract_hub_labels_deep(raw)
        disc_label, disc_color = _disclosure_badge(epa.get("disclosure_tier"), hub_labels)
        plannet_label, plannet_color = _plannet_badge(raw.get("access_posture"))
        um_short = [
            str(x)
            for x in (epa.get("delegated_um_short") or [])
            if x and str(x).strip().lower() != "undisclosed"
        ]
        lives = fmt_lives(raw.get("regulated_enrollment"))
        lobs = [str(x) for x in (epa.get("mandated_lobs") or raw.get("lines_of_business") or []) if x]
        cal = str(raw.get("compliance_calendar") or "Jan 1, 2027")

        page_url = f"{base_clean}/payer/{slug}/"
        display_url = strip_scheme(page_url)
        image_url = f"{base_clean}/payer/{slug}/og.png?v={ver_tag}-s{score}"

        # Concise editorial summary for og:description and OG card subtitle
        if epa.get("disclosure_tier") in ("fhir_documented", "preview_documented") and hub_labels:
            card_summary = f"{disc_label} · {hub_labels[0]}"
        elif hub_labels:
            card_summary = " · ".join(hub_labels[:2])
        else:
            card_summary = f"{disc_label} · {plannet_label}"
        if um_short:
            card_summary_2 = f"Delegated UM: {', '.join(um_short[:2])}"
            if lives != "Unreported":
                card_summary_2 += f" · {lives} lives"
        else:
            card_summary_2 = (
                f"{lives} regulated lives" + (f" · {footprint}" if footprint else "")
                if lives != "Unreported"
                else (footprint or "CMS-0057-F Deep Audited Payer")
            )

        meta_title = f"{name} · Score {score}/100 ({disc_label}) | Open Lantern for Payers"
        html_title = f"{name} | Open Lantern for Payers"
        meta_desc = (
            f"{name}: Open Lantern Score {score}/100. {card_summary}"
            + (f". {card_summary_2}" if card_summary_2 else "")
            + f". Full CMS-0057-F dossier: {display_url}"
        )

        pills: list[tuple[str, tuple[int, int, int]]] = [(disc_label, disc_color)]
        if hub_labels:
            pills.append((hub_labels[0], BLUE_ACCENT))
        pills.append((plannet_label, plannet_color))

        eyebrow_parts = [segment.upper()]
        if footprint:
            eyebrow_parts.append(footprint.upper())
        eyebrow = " · ".join(eyebrow_parts)

        is_doc = epa.get("disclosure_tier") == "fhir_documented"
        return {
            "kind": "deep",
            "slug": slug,
            "name": name,
            "eyebrow": eyebrow,
            "top_badge": "PUBLIC FHIR EPA SPECS · VERIFIED"
            if is_doc
            else "DEEP AUDITED · CMS-0057-F TELEMETRY",
            "top_badge_style": BADGE_STYLE_OK if is_doc else BADGE_STYLE_WARN,
            "score": score,
            "breakdown": [
                ("ePA Workflow Specs", f"{s_epa}/45", EMERALD if s_epa > 0 else TEXT_DIM),
                ("Live EHR & PA Hubs", f"{s_hub}/25", BLUE_ACCENT if s_hub > 0 else TEXT_DIM),
                ("Plan-Net FHIR", f"{s_fhir}/15", EMERALD if s_fhir >= 10 else (AMBER if s_fhir > 0 else TEXT_DIM)),
                ("Portal & Scope", f"{s_dev}/15", BLUE_ACCENT if s_dev > 0 else TEXT_DIM),
            ],
            "lives": lives,
            "secondary_label": "Delegated UM" if um_short else "Programs",
            "secondary_value": ", ".join(um_short[:2]) if um_short else (", ".join(lobs[:2]) or "Regulated Plan"),
            "calendar": cal,
            "pills": pills,
            "summary_line1": card_summary,
            "summary_line2": card_summary_2,
            "html_title": html_title,
            "meta_title": meta_title,
            "meta_desc": meta_desc,
            "page_url": page_url,
            "display_url": display_url,
            "image_url": image_url,
            "snapshot_date": snapshot_date,
            "ssr": {
                "disclosure_tier": str(epa.get("disclosure_tier") or "undisclosed"),
                "disclosure_label": disc_label,
                "access_posture": str(raw.get("access_posture") or "U"),
                "programs": lobs,
                "workflows": dict(epa.get("workflows") or {}),
                "delegated_um": str(epa.get("delegated_um_carveouts") or "Undisclosed in public FHIR docs"),
                "portal_url": raw.get("developer_portal_url") or epa.get("evidence_url") or "",
                "fhir_url": raw.get("plannet_base_url") or "",
            },
        }

    # Registry-tracked universe org (unlinked)
    slug = str(raw["id"])
    name = str(raw.get("name") or slug)
    progs = [str(x) for x in (raw.get("progs") or []) if x]
    states = [str(x) for x in (raw.get("states") or []) if x]
    footprint = (
        f"{len(states)} states"
        if len(states) > 4
        else (", ".join(states) if states else "US Regulated")
    )
    score = int(raw.get("score") or 0)
    s_epa = int(raw.get("s_epa") or 0)
    s_hub = int(raw.get("s_hub") or 0)
    s_fhir = int(raw.get("s_fhir") or 0)
    s_dev = int(raw.get("s_dev") or 0)
    hub_labels = _extract_hub_labels_org(raw)
    st_label, st_color = _status_badge_org(raw, hub_labels)
    lives = fmt_lives(raw.get("enr"))
    cal = str(raw.get("cal") or "2027 Compliance Window")

    page_url = f"{base_clean}/payer/{slug}/"
    display_url = strip_scheme(page_url)
    image_url = f"{base_clean}/payer/{slug}/og.png?v={ver_tag}-s{score}"

    parts = [st_label]
    if hub_labels:
        parts.append(" · ".join(hub_labels[:2]))
    if progs:
        parts.append(", ".join(progs[:3]))
    card_summary = " · ".join(parts[:3])
    card_summary_2 = (
        f"{lives} regulated lives" + (f" · {footprint}" if footprint else "")
        if lives != "Unreported"
        else f"{footprint} · {cal}"
    )

    meta_title = f"{name} · CMS-0057-F ePA Registry ({st_label}) | Open Lantern for Payers"
    html_title = f"{name} | Open Lantern for Payers"
    meta_desc = (
        f"{name}: Open Lantern Score {score}/100 ({st_label}). {card_summary_2}. "
        f"Check CMS-0057-F readiness & directory status at {display_url}"
    )

    pills = [(st_label, st_color)]
    if hub_labels:
        pills.append((hub_labels[0], BLUE_ACCENT))
    if progs:
        pills.append((progs[0], TEXT_MUTED))

    eyebrow_parts = [", ".join(progs[:2]).upper() if progs else "CMS-0057-F REGULATED ORG"]
    if footprint:
        eyebrow_parts.append(footprint.upper())
    eyebrow = " · ".join(eyebrow_parts)

    return {
        "kind": "registry",
        "slug": slug,
        "name": name,
        "eyebrow": eyebrow,
        "top_badge": "CMS-0057-F REGISTRY · 387-ORG DIRECTORY",
        "top_badge_style": BADGE_STYLE_INFO,
        "score": score,
        "breakdown": [
            ("ePA Workflow Specs", f"{s_epa}/45", EMERALD if s_epa > 0 else TEXT_DIM),
            ("Live EHR & PA Hubs", f"{s_hub}/25", BLUE_ACCENT if s_hub > 0 else TEXT_DIM),
            ("Plan-Net FHIR", f"{s_fhir}/15", EMERALD if s_fhir >= 10 else (AMBER if s_fhir > 0 else TEXT_DIM)),
            ("Portal & Scope", f"{s_dev}/15", BLUE_ACCENT if s_dev > 0 else TEXT_DIM),
        ],
        "lives": lives,
        "secondary_label": "Programs",
        "secondary_value": ", ".join(progs[:2]) if progs else "CMS-0057-F Regulated",
        "calendar": cal,
        "pills": pills,
        "summary_line1": card_summary,
        "summary_line2": card_summary_2,
        "html_title": html_title,
        "meta_title": meta_title,
        "meta_desc": meta_desc,
        "page_url": page_url,
        "display_url": display_url,
        "image_url": image_url,
        "snapshot_date": snapshot_date,
        "ssr": {
            "disclosure_tier": "registry_only",
            "disclosure_label": st_label,
            "access_posture": "U",
            "programs": progs,
            "workflows": {},
            "delegated_um": "Not deep-audited (registry-tracked organization)",
            "portal_url": str(raw.get("portal_url") or ""),
            "fhir_url": str(raw.get("fhir_url") or ""),
        },
    }


def _create_base_canvas() -> Image.Image:
    """Create the shared 1200x630 editorial light background (#FAFAFA)."""
    return Image.new("RGB", (CARD_W, CARD_H), BG_LIGHT)


def _draw_lantern_icon(base: Image.Image, x: int, y: int, size: int = 38) -> None:
    """Draw a crisp supersampled Open Lantern brand mark matching favicon.svg & light site header."""
    s = size * 3
    icon = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    r = int(s * 0.22)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=r, fill=BRAND_NAVY + (255,))
    # Top ring
    cx = s / 2
    d.ellipse(
        (cx - s * 0.06, s * 0.12, cx + s * 0.06, s * 0.24),
        outline=SKY_LINK + (255,),
        width=max(2, s // 24),
    )
    # Lantern cap
    d.rounded_rectangle(
        (s * 0.30, s * 0.31, s * 0.70, s * 0.38),
        radius=s // 24,
        fill=(248, 250, 252, 255),
    )
    # Glass chamber
    d.rounded_rectangle(
        (s * 0.34, s * 0.37, s * 0.66, s * 0.67),
        radius=s // 30,
        fill=(30, 58, 138, 255),
        outline=SKY_LINK + (255,),
        width=max(2, s // 28),
    )
    # Golden flame teardrop
    d.ellipse((s * 0.43, s * 0.44, s * 0.57, s * 0.62), fill=GOLD + (255,))
    d.ellipse((s * 0.46, s * 0.49, s * 0.54, s * 0.60), fill=GOLD_SOFT + (255,))
    # Base
    d.rounded_rectangle(
        (s * 0.30, s * 0.66, s * 0.70, s * 0.73),
        radius=s // 24,
        fill=(248, 250, 252, 255),
    )
    d.rounded_rectangle(
        (s * 0.27, s * 0.78, s * 0.73, s * 0.84),
        radius=s // 24,
        fill=(248, 250, 252, 255),
    )
    icon_small = icon.resize((size, size), Image.Resampling.LANCZOS)
    base.paste(icon_small, (x, y), icon_small)


def _draw_score_ring(
    base: Image.Image,
    cx: int,
    cy: int,
    diameter: int,
    score: int,
    accent: tuple[int, int, int],
) -> None:
    """Draw a crisp 2x-supersampled circular score gauge on light card surface."""
    scale = 2
    s = diameter * scale
    ring = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(ring)
    pad = 8 * scale
    stroke = 11 * scale
    bbox = (pad, pad, s - pad, s - pad)
    d.arc(bbox, start=0, end=360, fill=SLATE_RING + (255,), width=stroke)
    clamped = max(0, min(100, score))
    if clamped > 0:
        sweep = max(8.0, (clamped / 100.0) * 360.0)
        d.arc(bbox, start=-90, end=-90 + sweep, fill=accent + (255,), width=stroke)
    ring_small = ring.resize((diameter, diameter), Image.Resampling.LANCZOS)
    base.paste(ring_small, (cx - diameter // 2, cy - diameter // 2), ring_small)


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        if draw.textlength(test, font=font) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
            if len(lines) == max_lines - 1:
                break
    # Append remaining words to last line with ellipsis if needed
    consumed = sum(len(line.split()) for line in lines)
    rest = " ".join(words[consumed:]) if consumed < len(words) else cur
    if draw.textlength(rest, font=font) > max_width:
        while len(rest) > 4 and draw.textlength(rest + "…", font=font) > max_width:
            rest = rest[:-1].rstrip()
        rest = rest + "…"
    lines.append(rest)
    return lines[:max_lines]


def _truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    s = text
    while len(s) > 4 and draw.textlength(s + "…", font=font) > max_width:
        s = s[:-1].rstrip()
    return s + "…"


def render_payer_og_png(
    record: dict[str, Any],
    base_canvas: Image.Image,
    out_path: Path,
) -> None:
    """Render a 1200x630 payer-specific Open Graph preview card in Editorial Minimalist light theme."""
    img = base_canvas.copy()
    draw = ImageDraw.Draw(img)

    # ── Top header bar ──
    _draw_lantern_icon(img, 58, 42, size=38)
    f_brand_b = get_font("sans_bold", 26)
    f_brand_r = get_font("sans_regular", 26)
    draw.text((110, 46), "Open Lantern", font=f_brand_b, fill=TEXT_INK)
    w_ol = draw.textlength("Open Lantern ", font=f_brand_b)
    draw.text((110 + w_ol, 46), "for Payers", font=f_brand_r, fill=TEXT_SECONDARY)

    # Top-right status badge pill (semantic soft light surface)
    f_top_pill = get_font("mono_bold", 14)
    top_badge = record["top_badge"]
    pill_bg, pill_border, pill_ink = record.get("top_badge_style", BADGE_STYLE_WARN)
    bw = draw.textlength(top_badge, font=f_top_pill)
    px2 = CARD_W - 58
    px1 = int(px2 - bw - 38)
    draw.rounded_rectangle(
        (px1, 44, px2, 82),
        radius=19,
        fill=pill_bg,
        outline=pill_border,
        width=1,
    )
    draw.text((px1 + 19, 55), top_badge, font=f_top_pill, fill=pill_ink)

    # ── Left column (editorial identity) ──
    left_x = 58
    left_w = 620

    f_eyebrow = get_font("mono_bold", 15)
    eyebrow = _truncate_text(draw, record["eyebrow"], f_eyebrow, left_w)
    draw.text((left_x, 140), eyebrow, font=f_eyebrow, fill=BLUE_ACCENT)

    # Dynamic title sizing for crisp 1-3 line display
    name = record["name"]
    title_font_size = 50 if len(name) <= 28 else (44 if len(name) <= 46 else 38)
    f_title = get_font("serif_bold", title_font_size)
    title_lines = _wrap_text(draw, name, f_title, left_w, max_lines=3)
    line_h = int(title_font_size * 1.16)
    ty = 172
    for line in title_lines:
        draw.text((left_x, ty), line, font=f_title, fill=TEXT_INK)
        ty += line_h

    # Verdict / summary copy under title
    f_sub = get_font("sans_regular", 21)
    sy = max(ty + 18, 290)
    sub1 = _truncate_text(draw, record["summary_line1"], f_sub, left_w)
    sub2 = _truncate_text(draw, record["summary_line2"], f_sub, left_w)
    draw.text((left_x, sy), sub1, font=f_sub, fill=TEXT_SECONDARY)
    draw.text((left_x, sy + 32), sub2, font=f_sub, fill=TEXT_MUTED)

    # Signal chips row
    chip_y = max(sy + 84, 412)
    chip_x = left_x
    f_chip = get_font("sans_bold", 15)
    for label, col in record["pills"]:
        cw = int(draw.textlength(label, font=f_chip)) + 36
        if chip_x + cw > left_x + left_w:
            break
        draw.rounded_rectangle(
            (chip_x, chip_y + 2, chip_x + cw, chip_y + 38),
            radius=18,
            fill=CARD_SHADOW,
        )
        draw.rounded_rectangle(
            (chip_x, chip_y, chip_x + cw, chip_y + 36),
            radius=18,
            fill=CHIP_BG,
            outline=CARD_BORDER,
            width=1,
        )
        # Colored status dot
        draw.ellipse((chip_x + 12, chip_y + 13, chip_x + 22, chip_y + 23), fill=col)
        draw.text((chip_x + 28, chip_y + 9), label, font=f_chip, fill=TEXT_INK)
        chip_x += cw + 12

    # ── Right column (telemetry card) ──
    card_x1, card_y1 = 708, 134
    card_x2, card_y2 = CARD_W - 58, 494
    draw.rounded_rectangle(
        (card_x1, card_y1 + 3, card_x2, card_y2 + 3),
        radius=18,
        fill=CARD_SHADOW,
    )
    draw.rounded_rectangle(
        (card_x1, card_y1, card_x2, card_y2),
        radius=18,
        fill=CARD_BG,
        outline=CARD_BORDER,
        width=1,
    )

    f_card_hdr = get_font("mono_bold", 14)
    f_card_date = get_font("mono_regular", 14)
    draw.text((card_x1 + 26, card_y1 + 22), "OPEN LANTERN SCORE", font=f_card_hdr, fill=BLUE_ACCENT)
    snap_txt = record["snapshot_date"]
    sw_date = draw.textlength(snap_txt, font=f_card_date)
    draw.text((card_x2 - 26 - sw_date, card_y1 + 22), snap_txt, font=f_card_date, fill=TEXT_MUTED)

    # Score gauge ring
    score = record["score"]
    ring_accent = (
        EMERALD if score >= 60 else (BLUE_ACCENT if score >= 30 else (AMBER if score >= 15 else TEXT_DIM))
    )
    ring_cx = card_x1 + 98
    ring_cy = card_y1 + 144
    _draw_score_ring(img, ring_cx, ring_cy, diameter=134, score=score, accent=ring_accent)

    f_score_big = get_font("mono_bold", 40)
    f_score_sub = get_font("mono_regular", 14)
    score_str = str(score)
    w_sc = draw.textlength(score_str, font=f_score_big)
    draw.text((ring_cx - w_sc / 2, ring_cy - 28), score_str, font=f_score_big, fill=TEXT_INK)
    w_outof = draw.textlength("/ 100", font=f_score_sub)
    draw.text((ring_cx - w_outof / 2, ring_cy + 18), "/ 100", font=f_score_sub, fill=TEXT_MUTED)

    # 4-row rubric breakdown right of gauge
    bx = card_x1 + 190
    by = card_y1 + 78
    f_bk_lbl = get_font("sans_regular", 16)
    f_bk_val = get_font("mono_bold", 16)
    for lbl, val, col in record["breakdown"]:
        draw.ellipse((bx, by + 6, bx + 8, by + 14), fill=col)
        draw.text((bx + 16, by), lbl, font=f_bk_lbl, fill=TEXT_SECONDARY)
        vw = draw.textlength(val, font=f_bk_val)
        draw.text((card_x2 - 26 - vw, by), val, font=f_bk_val, fill=TEXT_INK)
        by += 36

    # Card inner divider
    div_y = card_y1 + 244
    draw.line((card_x1 + 24, div_y, card_x2 - 24, div_y), fill=DIVIDER, width=1)

    # Card footer metrics (2 columns)
    f_kv_lbl = get_font("mono_regular", 13)
    f_kv_val = get_font("sans_bold", 17)
    col1_x = card_x1 + 26
    col2_x = card_x1 + 186
    draw.text((col1_x, div_y + 18), "REGULATED LIVES", font=f_kv_lbl, fill=TEXT_MUTED)
    draw.text((col1_x, div_y + 40), record["lives"], font=f_kv_val, fill=TEXT_INK)

    draw.text((col2_x, div_y + 18), record["secondary_label"].upper(), font=f_kv_lbl, fill=TEXT_MUTED)
    sec_val = _truncate_text(draw, record["secondary_value"], f_kv_val, card_x2 - col2_x - 24)
    draw.text((col2_x, div_y + 40), sec_val, font=f_kv_val, fill=TEXT_INK)

    # Compliance window row
    cal_txt = _truncate_text(draw, f"Target: {record['calendar']}", get_font("mono_regular", 13), card_x2 - card_x1 - 52)
    draw.text((col1_x, div_y + 76), cal_txt, font=get_font("mono_regular", 13), fill=TEXT_MUTED)

    # ── Bottom footer bar with payer-specific URL ──
    draw.line((58, 548, CARD_W - 58, 548), fill=DIVIDER, width=1)

    f_foot_l = get_font("sans_regular", 17)
    draw.text((58, 570), "Inspired by ONC Lantern · Open Data (CC BY 4.0)", font=f_foot_l, fill=TEXT_MUTED)

    # Auto-scale payer-specific URL on the right so it never overlaps the left attribution
    display_url = record["display_url"]
    max_url_w = 680
    url_font_size = 20
    while url_font_size > 13:
        f_url = get_font("mono_bold", url_font_size)
        if draw.textlength(display_url, font=f_url) <= max_url_w:
            break
        url_font_size -= 1
    f_url = get_font("mono_bold", url_font_size)
    display_url_fit = _truncate_text(draw, display_url, f_url, max_url_w)
    uw = draw.textlength(display_url_fit, font=f_url)
    y_url = 570 + (20 - url_font_size) // 2
    draw.text((CARD_W - 58 - uw, y_url), display_url_fit, font=f_url, fill=BLUE_ACCENT)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    paletted = img.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    paletted.save(out_path, format="PNG", compress_level=4)


def _replace_meta_attr(doc: str, pattern: str, replacement: str) -> str:
    updated, count = re.subn(pattern, lambda _: replacement, doc, count=1, flags=re.IGNORECASE)
    if count == 0:
        raise ValueError(f"Expected tag pattern not found in index.html: {pattern}")
    return updated


_SLOT_TOKEN_RE = re.compile(r"\x00OLP_SLOT_(\d+)\x00")
_COMPILED_TEMPLATE_CACHE: dict[int, tuple[str, tuple[str, ...], tuple[int, ...]]] = {}


def _compile_payer_template(template_html: str) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Pre-parse index.html once into static slices and dynamic slot indices."""
    cache_key = hash(template_html)
    cached = _COMPILED_TEMPLATE_CACHE.get(cache_key)
    if cached is not None and cached[0] == template_html:
        return cached[1], cached[2]

    doc = template_html
    slot_patterns = [
        r"<title>.*?</title>",
        r'<meta\s+name="description"\s+content="[^"]*"\s*/?>',
        r'<link\s+rel="canonical"\s+href="[^"]*"\s*/?>',
        r'<meta\s+property="og:url"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:title"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:description"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:image"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:image:secure_url"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:image:width"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:image:height"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="og:image:alt"\s+content="[^"]*"\s*/?>',
        r'<meta\s+property="article:modified_time"\s+content="[^"]*"\s*/?>',
        r'<meta\s+name="twitter:title"\s+content="[^"]*"\s*/?>',
        r'<meta\s+name="twitter:description"\s+content="[^"]*"\s*/?>',
        r'<meta\s+name="twitter:image"\s+content="[^"]*"\s*/?>',
    ]
    for idx, pat in enumerate(slot_patterns):
        doc = _replace_meta_attr(doc, pat, f"\x00OLP_SLOT_{idx}\x00")

    doc, head_cnt = re.subn(r"</head>", lambda _: "\x00OLP_SLOT_15\x00", doc, count=1, flags=re.IGNORECASE)
    if head_cnt == 0:
        raise ValueError("Expected </head> tag not found in index.html")
    doc, shell_cnt = re.subn(
        r'<div\s+class="dossier-shell"\s+id="dossier-shell">\s*</div>',
        lambda _: "\x00OLP_SLOT_16\x00",
        doc,
        count=1,
        flags=re.IGNORECASE,
    )
    if shell_cnt == 0:
        raise ValueError("Expected #dossier-shell container not found in index.html")

    # Rewrite relative root assets once on the template slices
    doc = re.sub(r'href="(favicon\.(?:ico|svg)[^"]*)"', r'href="../../\1"', doc)
    doc = re.sub(r'href="(styles\.css[^"]*)"', r'href="../../\1"', doc)
    doc = re.sub(r'src="(app\.js[^"]*)"', r'src="../../\1"', doc)
    doc = doc.replace('href="changes/"', 'href="../../changes/"')
    doc = doc.replace('href="feed.xml"', 'href="../../feed.xml"')

    raw_parts = _SLOT_TOKEN_RE.split(doc)
    static_parts = tuple(raw_parts[0::2])
    slot_indices = tuple(int(x) for x in raw_parts[1::2])
    if len(_COMPILED_TEMPLATE_CACHE) >= 8:
        _COMPILED_TEMPLATE_CACHE.clear()
    _COMPILED_TEMPLATE_CACHE[cache_key] = (template_html, static_parts, slot_indices)
    return static_parts, slot_indices


def build_payer_html(template_html: str, record: dict[str, Any]) -> str:
    """Create a static payer page HTML with payer-specific OG/Twitter/canonical tags."""
    static_parts, slot_indices = _compile_payer_template(template_html)

    e_html_title = html.escape(record["html_title"], quote=True)
    e_meta_title = html.escape(record["meta_title"], quote=True)
    e_meta_desc = html.escape(record["meta_desc"], quote=True)
    e_page_url = html.escape(record["page_url"], quote=True)
    e_image_url = html.escape(record["image_url"], quote=True)
    e_image_alt = html.escape(
        f"{record['name']} — CMS-0057-F ePA Readiness Score {record['score']}/100 ({record['display_url']})",
        quote=True,
    )
    e_mod_time = html.escape(f"{record['snapshot_date']}T00:00:00Z", quote=True)

    # Per-payer schema.org JSON-LD for non-JS AI and search crawlers
    ssr = record.get("ssr") or {}
    ld_obj = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": record["name"],
        "url": record["page_url"],
        "description": record["meta_desc"],
        "dateModified": f"{record['snapshot_date']}T00:00:00Z",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "about": {
            "@type": "Organization",
            "name": record["name"],
        },
        "additionalProperty": [
            {"@type": "PropertyValue", "name": "open_lantern_score", "value": record["score"], "maxValue": 100},
            {"@type": "PropertyValue", "name": "regulated_lives", "value": record["lives"]},
            {"@type": "PropertyValue", "name": "disclosure_tier", "value": ssr.get("disclosure_tier", "")},
            {"@type": "PropertyValue", "name": "access_posture", "value": ssr.get("access_posture", "")},
        ],
    }
    ld_script = f'<script type="application/ld+json">{json.dumps(ld_obj, ensure_ascii=False).replace("</", "<\\/")}</script>\n</head>'

    # Static crawlable semantic dossier fallback inside #dossier-shell (overwritten when app.js boots)
    bk_items = "".join(
        f"<li><strong>{html.escape(lbl)}:</strong> {html.escape(val)}</li>"
        for lbl, val, _ in record["breakdown"]
    )
    progs_txt = ", ".join(str(x) for x in (ssr.get("programs") or [])) or "Not enumerated"
    wf_map = ssr.get("workflows") or {}
    if wf_map:
        wf_items = "".join(
            f"<li><strong>{html.escape(k)}:</strong> {html.escape(str(wf_map.get(k) or 'undisclosed'))}</li>"
            for k in ("crd", "dtr", "pas_submit", "pas_updates_push")
        )
        wf_block = f"<h2>Da Vinci FHIR ePA Workflows</h2><ul>{wf_items}</ul>"
    else:
        wf_block = ""
    links_html = []
    raw_portal = str(ssr.get("portal_url") or "").strip()
    if raw_portal.startswith(("https://", "http://")):
        u = html.escape(raw_portal, quote=True)
        links_html.append(f'<li><strong>Developer / Portal URL:</strong> <a href="{u}" rel="noopener">{u}</a></li>')
    raw_fhir = str(ssr.get("fhir_url") or "").strip()
    if raw_fhir.startswith(("https://", "http://")):
        u = html.escape(raw_fhir, quote=True)
        links_html.append(f'<li><strong>Plan-Net FHIR Base URL:</strong> <a href="{u}" rel="noopener">{u}</a></li>')
    links_block = f"<h2>Endpoints &amp; References</h2><ul>{''.join(links_html)}</ul>" if links_html else ""
    ssr_html = (
        f'<div class="dossier-shell" id="dossier-shell">'
        f'<article class="ssr-dossier-fallback" data-payer-slug="{html.escape(record["slug"], quote=True)}">'
        f'<h1>{html.escape(record["name"])}</h1>'
        f'<p><strong>Open Lantern Readiness Score:</strong> {record["score"]}/100 ({html.escape(ssr.get("disclosure_label", ""))}) &middot; '
        f'<strong>Regulated Lives:</strong> {html.escape(record["lives"])} &middot; '
        f'<strong>Snapshot:</strong> {html.escape(record["snapshot_date"])}</p>'
        f'<p><strong>Programs:</strong> {html.escape(progs_txt)}</p>'
        f'<h2>4-Part Score Breakdown</h2><ul>{bk_items}</ul>'
        f'{wf_block}'
        f'<h2>Delegated UM Carve-Outs</h2><p>{html.escape(str(ssr.get("delegated_um") or ""))}</p>'
        f'{links_block}'
        f'</article>'
        f'</div>'
    )

    slots = (
        f"<title>{e_html_title}</title>",
        f'<meta name="description" content="{e_meta_desc}" />',
        f'<link rel="canonical" href="{e_page_url}" />',
        f'<meta property="og:url" content="{e_page_url}" />',
        f'<meta property="og:title" content="{e_meta_title}" />',
        f'<meta property="og:description" content="{e_meta_desc}" />',
        f'<meta property="og:image" content="{e_image_url}" />',
        f'<meta property="og:image:secure_url" content="{e_image_url}" />',
        f'<meta property="og:image:width" content="{CARD_W}" />',
        f'<meta property="og:image:height" content="{CARD_H}" />',
        f'<meta property="og:image:alt" content="{e_image_alt}" />',
        f'<meta property="article:modified_time" content="{e_mod_time}" />',
        f'<meta name="twitter:title" content="{e_meta_title}" />',
        f'<meta name="twitter:description" content="{e_meta_desc}" />',
        f'<meta name="twitter:image" content="{e_image_url}" />',
        ld_script,
        ssr_html,
    )
    out: list[str] = [static_parts[0]]
    for i, slot_idx in enumerate(slot_indices):
        out.append(slots[slot_idx])
        out.append(static_parts[i + 1])
    return "".join(out)


def rewrite_root_files_for_base_url(output_dir: Path, base_url: str) -> None:
    """Rewrite root index.html and robots.txt canonical/OG URLs to match base_url."""
    base_clean = normalize_base_url(base_url)
    root_index = output_dir / "index.html"
    if root_index.is_file():
        doc = root_index.read_text(encoding="utf-8")
        doc = _replace_meta_attr(
            doc,
            r'<link\s+rel="canonical"\s+href="[^"]*"\s*/?>',
            f'<link rel="canonical" href="{base_clean}/" />',
        )
        doc = _replace_meta_attr(
            doc,
            r'<meta\s+property="og:url"\s+content="[^"]*"\s*/?>',
            f'<meta property="og:url" content="{base_clean}/" />',
        )
        og_ver_match = re.search(r'<meta\s+property="og:image"\s+content="[^"]*og-card\.png(\?[^"]*)?"', doc)
        og_qs = og_ver_match.group(1) if og_ver_match and og_ver_match.group(1) else ""
        doc = _replace_meta_attr(
            doc,
            r'<meta\s+property="og:image"\s+content="[^"]*"\s*/?>',
            f'<meta property="og:image" content="{base_clean}/og-card.png{og_qs}" />',
        )
        doc = _replace_meta_attr(
            doc,
            r'<meta\s+property="og:image:secure_url"\s+content="[^"]*"\s*/?>',
            f'<meta property="og:image:secure_url" content="{base_clean}/og-card.png{og_qs}" />',
        )
        doc = _replace_meta_attr(
            doc,
            r'<meta\s+name="twitter:image"\s+content="[^"]*"\s*/?>',
            f'<meta name="twitter:image" content="{base_clean}/og-card.png{og_qs}" />',
        )
        root_index.write_text(doc, encoding="utf-8")

    robots = output_dir / "robots.txt"
    if robots.is_file():
        txt = robots.read_text(encoding="utf-8")
        txt = re.sub(r"(?im)^Sitemap:\s*.*$", f"Sitemap: {base_clean}/sitemap.xml", txt)
        robots.write_text(txt, encoding="utf-8")


def write_sitemap(
    output_dir: Path,
    base_url: str,
    slugs: list[tuple[str, str]],
    snapshot_date: str,
    include_changes: bool = False,
) -> None:
    base_clean = normalize_base_url(base_url)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "  <url>",
        f"    <loc>{html.escape(base_clean)}/</loc>",
        f"    <lastmod>{snapshot_date}</lastmod>",
        "    <changefreq>weekly</changefreq>",
        "    <priority>1.0</priority>",
        "  </url>",
    ]
    if include_changes:
        lines.extend(
            [
                "  <url>",
                f"    <loc>{html.escape(base_clean)}/changes/</loc>",
                f"    <lastmod>{snapshot_date}</lastmod>",
                "    <changefreq>weekly</changefreq>",
                "    <priority>0.7</priority>",
                "  </url>",
            ]
        )
    for slug, kind in slugs:
        prio = "0.8" if kind == "deep" else "0.6"
        lines.extend(
            [
                "  <url>",
                f"    <loc>{html.escape(base_clean)}/payer/{html.escape(slug)}/</loc>",
                f"    <lastmod>{snapshot_date}</lastmod>",
                "    <changefreq>weekly</changefreq>",
                f"    <priority>{prio}</priority>",
                "  </url>",
            ]
        )
    lines.append("</urlset>")
    (output_dir / "sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_all(
    *,
    web_dir: Path,
    output_dir: Path,
    base_url: str,
    rewrite_root_urls: bool = False,
    skip_images: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    web_dir = web_dir.resolve()
    output_dir = output_dir.resolve()

    if output_dir != web_dir:
        if output_dir.exists():
            shutil.rmtree(output_dir)
        shutil.copytree(
            web_dir,
            output_dir,
            ignore=shutil.ignore_patterns("payer", "media", ".DS_Store"),
        )
    else:
        existing_payer_dir = output_dir / "payer"
        if existing_payer_dir.exists():
            shutil.rmtree(existing_payer_dir)

    if rewrite_root_urls:
        rewrite_root_files_for_base_url(output_dir, base_url)

    # Gated static /changes/ page + Atom feed (re-evaluated at deploy time so a forced local
    # preview can never leak to production before CHANGES_MIN_SNAPSHOT_DATE).
    changes_on = emit_changes_artifacts(output_dir, base_url)

    dataset_path = output_dir / "data" / "dataset.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    gen_ts = str(dataset.get("telemetry_snapshot_utc") or dataset.get("generated_at_utc") or "")
    snapshot_date = gen_ts[:10] if len(gen_ts) >= 10 else datetime.now(timezone.utc).strftime("%Y-%m-%d")

    template_html = (output_dir / "index.html").read_text(encoding="utf-8")
    m_og_v = re.search(r"og-card\.png\?v=([A-Za-z0-9_.-]+)", template_html)
    og_version = m_og_v.group(1) if m_og_v else snapshot_date.replace("-", "")
    base_canvas = None if skip_images else _create_base_canvas()

    payer_dir = output_dir / "payer"
    payer_dir.mkdir(parents=True, exist_ok=True)

    deep_by_id: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    sitemap_entries: list[tuple[str, str]] = []

    for p in dataset.get("payers") or []:
        rec = build_payer_record(
            kind="deep",
            raw=p,
            base_url=base_url,
            snapshot_date=snapshot_date,
            og_version=og_version,
        )
        deep_by_id[rec["slug"]] = rec
        records.append(rec)
        sitemap_entries.append((rec["slug"], "deep"))

    alias_pairs: list[tuple[str, dict[str, Any]]] = []
    seen_slugs: set[str] = set(deep_by_id.keys())

    for u in dataset.get("payer_universe") or []:
        pid = u.get("pid")
        uid = str(u.get("id") or "").strip()
        if pid and pid in deep_by_id:
            if uid and uid != pid and uid not in seen_slugs:
                alias_pairs.append((uid, deep_by_id[pid]))
                seen_slugs.add(uid)
            continue
        if not uid or uid in seen_slugs:
            continue
        rec = build_payer_record(
            kind="registry",
            raw=u,
            base_url=base_url,
            snapshot_date=snapshot_date,
            og_version=og_version,
        )
        records.append(rec)
        sitemap_entries.append((rec["slug"], "registry"))
        seen_slugs.add(uid)

    # Pre-warm font cache on main thread before parallel rendering
    if base_canvas is not None:
        for fk, sizes in [
            ("sans_bold", [15, 17, 26]),
            ("sans_regular", [16, 17, 21, 26]),
            ("serif_bold", [38, 44, 50]),
            ("mono_regular", [13, 14, 15]),
            ("mono_bold", [13, 14, 15, 16, 17, 18, 19, 20, 40]),
        ]:
            for sz in sizes:
                get_font(fk, sz)

    payer_dir_resolved = payer_dir.resolve()
    safe_slug_re = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

    def _resolve_safe_slug_dir(raw_slug: str) -> Path:
        s = str(raw_slug or "").strip()
        if not safe_slug_re.fullmatch(s):
            raise ValueError(f"Unsafe payer slug rejected during static build: {raw_slug!r}")
        target = (payer_dir_resolved / s).resolve()
        if target == payer_dir_resolved or not target.is_relative_to(payer_dir_resolved):
            raise ValueError(f"Payer slug escapes output directory: {raw_slug!r}")
        return target

    def _emit_one(rec: dict[str, Any]) -> int:
        slug_dir = _resolve_safe_slug_dir(rec["slug"])
        slug_dir.mkdir(parents=True, exist_ok=True)
        (slug_dir / "index.html").write_text(build_payer_html(template_html, rec), encoding="utf-8")
        if base_canvas is not None:
            render_payer_og_png(rec, base_canvas, slug_dir / "og.png")
            return 1
        return 0

    max_workers = max(2, min(8, (os.cpu_count() or 4)))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        img_count = sum(pool.map(_emit_one, records))

    # Write alias HTML pages pointing canonical/OG URL & image to the canonical deep payer slug
    for alias_slug, canonical_rec in alias_pairs:
        alias_dir = _resolve_safe_slug_dir(alias_slug)
        alias_dir.mkdir(parents=True, exist_ok=True)
        (alias_dir / "index.html").write_text(build_payer_html(template_html, canonical_rec), encoding="utf-8")

    write_sitemap(output_dir, base_url, sitemap_entries, snapshot_date, include_changes=changes_on)
    elapsed = time.monotonic() - t0
    return {
        "base_url": normalize_base_url(base_url),
        "host": urlparse(normalize_base_url(base_url)).netloc,
        "deep_pages": len(deep_by_id),
        "registry_pages": len(records) - len(deep_by_id),
        "alias_pages": len(alias_pairs),
        "total_html_pages": len(records) + len(alias_pairs),
        "og_images_generated": img_count,
        "snapshot_date": snapshot_date,
        "changes_page": changes_on,
        "elapsed_sec": round(elapsed, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build static per-payer HTML pages and OG preview cards.")
    parser.add_argument("--web-dir", type=Path, default=DEFAULT_WEB_DIR, help="Source web directory.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output build directory (defaults to --web-dir in place).",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=DEFAULT_BASE_URL,
        help="Public base URL without trailing slash (e.g. https://payerlantern.org).",
    )
    parser.add_argument(
        "--rewrite-root-urls",
        action="store_true",
        help="Also rewrite root index.html and robots.txt canonical/OG URLs to --base-url.",
    )
    parser.add_argument(
        "--skip-images",
        action="store_true",
        help="Skip generating per-payer og.png files (HTML + sitemap only).",
    )
    args = parser.parse_args()
    out_dir = args.output_dir or args.web_dir
    stats = build_all(
        web_dir=args.web_dir,
        output_dir=out_dir,
        base_url=args.base_url,
        rewrite_root_urls=args.rewrite_root_urls,
        skip_images=args.skip_images,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
