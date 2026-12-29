"""Offline tests for the gated static /changes/ page, Atom feed and sitemap (pipeline/build_changes_page.py)."""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from pipeline.build_changes_page import (
    CHANGES_MIN_SNAPSHOT_DATE,
    apply_gate_to_index_html,
    changes_enabled,
    deadline_status,
    emit_changes_artifacts,
    render_atom_feed,
    render_changes_html,
    write_root_sitemap,
)

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}


def _digest(latest_run: str = "2026-12-21", prev_run: str = "2026-12-19", moved: int = 0) -> dict:
    row = {
        "slug": "aetna",
        "name": "Aetna (CVS Health)",
        "kind": "deep",
        "direction": "up",
        "changes": [{"kind": "epa_workflow", "workflow": "crd", "direction": "up", "text": "CRD: Coming soon → Public IG spec"}],
        "score_before": 60,
        "score_after": 72,
    }
    section = {
        "from_run": prev_run,
        "to_run": latest_run,
        "shared_dimensions": ["epa", "signals"],
        "signal_level": True,
        "cohort_added": 0,
        "cohort_removed": 0,
        "epa_posture_changed_count": moved,
        "groups": {"epa_specs": [row] if moved else [], "reachability": [], "attribution": []},
        "suppressed": {"transient": 2, "flapping": 0, "methodology_score_shifts": 0, "portal_text_revisions": 0},
        "score_movers": 1 if moved else 0,
        "verified_corrections": 0,
    }
    return {
        "schema_version": 1,
        "pulse": {
            "latest_run": latest_run,
            "latest_snapshot_utc": f"{latest_run}T06:40:00Z",
            "prev_run": prev_run,
            "deadline_utc": "2027-01-01T00:00:00Z",
            "deadline_label": "Jan 1, 2027",
            "deep_payers": 116,
            "public_fhir_epa_specs": 4,
            "preview_epa": 13,
            "open_plannet": 19,
            "metadata_only_plannet": 9,
            "hubs_tracked": 11,
            "hubs_live_rosters": 2,
            "hubs_partner_gated": 9,
            "regulated_orgs": 430,
            "tier_totals": [
                {"tier": "fhir_documented", "label": "Public FHIR ePA specs", "count": 4},
                {"tier": "undisclosed", "label": "ePA specs undisclosed", "count": 70},
            ],
        },
        "latest": section,
        "prior_runs": [dict(section, from_run="2026-12-14", to_run=prev_run, methodology_note=None, aggregates={})],
        "first_visible": {"baseline_run": "2026-12-08", "payers": [{"slug": "aetna", "name": "Aetna (CVS Health)", "epa": "2026-12-08", "crd": "2026-12-19", "on_or_before": ["epa"]}]},
        "changelog": [{"date": "2026-12-19", "id": "v2", "title": "v2 scorecard rebalance (45 / 25 / 15 / 15)", "summary": "Rebalanced.", "commit": "f1b99ee"}],
        "total_runs": 3,
    }


def _site(tmp_path: Path, snapshot_utc: str) -> Path:
    site = tmp_path / "site"
    (site / "data").mkdir(parents=True)
    shutil.copy2(WEB / "index.html", site / "index.html")
    (site / "data" / "dataset.json").write_text(json.dumps({"telemetry_snapshot_utc": snapshot_utc}), encoding="utf-8")
    (site / "data" / "history.json").write_text(json.dumps({"changes_digest": _digest(snapshot_utc[:10])}), encoding="utf-8")
    return site


def test_gate_constant_and_env_override() -> None:
    assert CHANGES_MIN_SNAPSHOT_DATE == "2026-12-21"
    assert changes_enabled("2026-12-19", env={}) is False
    assert changes_enabled("2026-12-19", env={"FORCE_CHANGES": "0"}) is False
    assert changes_enabled("2026-12-19", env={"FORCE_CHANGES": "1"}) is True
    assert changes_enabled("2026-12-21", env={}) is True
    assert changes_enabled("2026-12-28T06:23:00Z", env={}) is True
    assert changes_enabled(None, env={}) is False


def test_gate_closed_emits_nothing(tmp_path: Path) -> None:
    site = _site(tmp_path, "2026-12-19T05:10:27Z")
    (site / "changes").mkdir()
    (site / "changes" / "index.html").write_text("stale", encoding="utf-8")
    (site / "feed.xml").write_text("stale", encoding="utf-8")
    assert emit_changes_artifacts(site, "https://payerlantern.org", env={}) is False
    assert not (site / "changes").exists()
    assert not (site / "feed.xml").exists()
    doc = (site / "index.html").read_text(encoding="utf-8")
    assert 'id="tab-changes" hidden>' in doc
    assert "application/atom+xml" not in doc
    write_root_sitemap(site, "https://payerlantern.org", "2026-12-19", False)
    assert "/changes/" not in (site / "sitemap.xml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("snapshot_utc", "env"),
    [("2026-12-19T05:10:27Z", {"FORCE_CHANGES": "1"}), ("2026-12-21T06:40:00Z", {})],
)
def test_gate_open_emits_page_feed_nav_and_sitemap(tmp_path: Path, snapshot_utc: str, env: dict) -> None:
    site = _site(tmp_path, snapshot_utc)
    assert emit_changes_artifacts(site, "https://payerlantern.org", env=env) is True
    page = (site / "changes" / "index.html").read_text(encoding="utf-8")
    assert '<link rel="canonical" href="https://payerlantern.org/changes/" />' in page
    assert 'type="application/atom+xml" href="../feed.xml"' in page
    for heading in ("Weekly Mandate Pulse", "What Moved Since Last Run", "Prior Weekly Runs", "Registry &amp; Methodology Changelog"):
        assert heading in page
    index = (site / "index.html").read_text(encoding="utf-8")
    assert '<a class="nav-tab nav-tab-link" href="changes/" id="tab-changes">' in index
    assert index.count('type="application/atom+xml" href="feed.xml"') == 1
    feed = ET.parse(site / "feed.xml").getroot()
    assert feed.tag == "{http://www.w3.org/2005/Atom}feed"
    assert feed.find("a:entry", ATOM_NS) is not None
    write_root_sitemap(site, "https://payerlantern.org", snapshot_utc[:10], True)
    assert "<loc>https://payerlantern.org/changes/</loc>" in (site / "sitemap.xml").read_text(encoding="utf-8")


def test_apply_gate_is_idempotent() -> None:
    doc = (WEB / "index.html").read_text(encoding="utf-8")
    on = apply_gate_to_index_html(apply_gate_to_index_html(doc, True), True)
    assert on.count("application/atom+xml") == 1 and 'id="tab-changes">' in on
    off = apply_gate_to_index_html(on, False)
    assert "application/atom+xml" not in off and 'id="tab-changes" hidden>' in off
    assert apply_gate_to_index_html(off, False) == off


def test_zero_epa_movement_renders_empirical_summary() -> None:
    page = render_changes_html(_digest(moved=0), "https://payerlantern.org", (WEB / "index.html").read_text(encoding="utf-8"))
    assert "0 new public FHIR ePA workflow specifications detected between 2026-12-19 and 2026-12-21." in page
    assert "chg-tier-totals" in page
    assert "transient no-response transitions" in page


def test_moved_payers_link_to_static_dossiers() -> None:
    page = render_changes_html(_digest(moved=1), "https://payerlantern.org", (WEB / "index.html").read_text(encoding="utf-8"))
    assert 'href="../payer/aetna/"' in page
    assert "CRD: Coming soon → Public IG spec" in page
    assert "≤ 2026-12-08" in page  # first_visible on_or_before marker


def test_deadline_countdown_and_post_deadline() -> None:
    assert deadline_status("2026-12-21", "2027-01-01T00:00:00Z") == {"post": False, "days": 11, "label": "11 days to go"}
    assert deadline_status("2027-01-01", "2027-01-01T00:00:00Z")["label"] == "Day +0 post-deadline"
    assert deadline_status("2027-01-04", "2027-01-01T00:00:00Z")["label"] == "Day +3 post-deadline"


def test_atom_feed_is_well_formed() -> None:
    root = ET.fromstring(render_atom_feed(_digest(moved=1), "https://payerlantern.org"))
    entries = root.findall("a:entry", ATOM_NS)
    assert len(entries) == 3  # latest run, prior run, changelog entry
    ids = [e.find("a:id", ATOM_NS).text for e in entries]
    assert len(set(ids)) == len(ids)
    assert root.find("a:link[@rel='self']", ATOM_NS).get("href") == "https://payerlantern.org/feed.xml"


def test_committed_web_tree_respects_gate() -> None:
    """The committed web/ tree must match the gate for the committed snapshot date."""
    ds = json.loads((WEB / "data" / "dataset.json").read_text(encoding="utf-8"))
    snap = str(ds.get("telemetry_snapshot_utc") or "")[:10]
    enabled = changes_enabled(snap)  # honors FORCE_CHANGES=1 for local previews
    index = (WEB / "index.html").read_text(encoding="utf-8")
    sitemap = (WEB / "sitemap.xml").read_text(encoding="utf-8")
    assert (WEB / "changes" / "index.html").exists() is enabled
    assert (WEB / "feed.xml").exists() is enabled
    assert ("/changes/</loc>" in sitemap) is enabled
    assert ('id="tab-changes" hidden>' in index) is (not enabled)


def test_redesigned_changes_page_structure_and_controls() -> None:
    d = _digest(moved=1)
    d["series"] = [
        {"run_id": "2026-12-14", "fhir_docs": 3, "preview_docs": 7, "hub_ehr_signal": 27, "open_plannet": 19},
        {"run_id": "2026-12-19", "fhir_docs": 4, "preview_docs": 13, "hub_ehr_signal": 25, "open_plannet": 19},
        {"run_id": "2026-12-21", "fhir_docs": 4, "preview_docs": 15, "hub_ehr_signal": 26, "open_plannet": 18},
    ]
    d["latest"]["groups"]["attribution"] = [
        {
            "slug": "providence-health-plan",
            "name": "Providence Health Plan",
            "kind": "registry",
            "direction": "up",
            "score_before": 12,
            "score_after": 12,
            "changes": [{"kind": "onyx_epa", "direction": "up", "text": "OnyxOS ePA hub listing added"}],
        }
    ]
    d["prior_runs"].append(
        {
            "from_run": "2026-12-07",
            "to_run": "2026-12-08",
            "shared_dimensions": ["plannet"],
            "signal_level": False,
            "cohort_added": 0,
            "cohort_removed": 0,
            "epa_posture_changed_count": 0,
            "is_quiet": True,
            "is_bootstrap": True,
            "groups": {"epa_specs": [], "reachability": [], "attribution": []},
            "suppressed": {},
        }
    )
    d["first_visible"]["payers"][0]["current_tier"] = "fhir_documented"
    d["first_visible"]["payers"][0]["current_tier_short"] = "FHIR Spec"
    d["first_visible"]["payers"][0]["has_post_baseline"] = True
    d["first_visible"]["payers"][0]["latest_milestone_date"] = "2026-12-19"

    page = render_changes_html(d, "https://payerlantern.org", (WEB / "index.html").read_text(encoding="utf-8"))
    # Single 4-card readiness strip + segmented proportional tier bar
    assert page.count('class="chg-kpi-card ') == 4
    assert 'class="chg-tier-bar"' in page
    # Time-window controls, category chips, payer filter
    assert 'data-window="7d"' in page and 'data-window="30d"' in page and 'data-window="latest"' in page and 'data-window="all"' in page
    assert 'id="chg-payer-filter"' in page
    assert 'data-cat="regressions"' in page
    # Explicit 0-delta score pill when score is unchanged
    assert "Score 12 (0 Δ)" in page
    # Milestone matrix header, tier badge, Baseline pill, post-baseline toggle
    assert "First Observed ePA Milestones by Payer" in page
    assert "FHIR Spec" in page
    assert ">Baseline</span>" in page
    assert 'data-fv-filter="post"' in page and 'data-fv-filter="all"' in page
    # Quiet prior run hidden behind toggle
    assert 'id="chg-toggle-quiet"' in page
    assert 'hidden data-quiet="true"' in page
    # Dense changelog table
    assert 'class="data-table chg-log-table"' in page
    # Remote MCP Server section moved off /changes/ into the Data Page drawer; meta bar links there
    assert 'id="mcp-access"' not in page
    assert 'href="../#mcp-access"' in page


def test_mcp_section_in_data_page_drawer() -> None:
    index_html = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")
    drawer_start = index_html.index('id="research-exports-drawer"')
    drawer_end = index_html.index("</details>", drawer_start)
    drawer = index_html[drawer_start:drawer_end]

    assert "Download Open Datasets and Connect to Open Lantern MCP" in drawer
    assert 'id="exports-table"' in drawer
    assert 'id="mcp-access"' in drawer
    assert drawer.index('id="exports-table"') < drawer.index('id="mcp-access"')
    assert "https://payerlantern.org/mcp" in drawer
    assert "server-card.json" in drawer
    for tool in ("search_payers", "get_payer_dossier", "get_epa_market_summary"):
        assert tool in drawer
    for tab in ("claude", "openai", "gemini", "cursor", "curl", "python"):
        assert f'data-mcp-tab="{tab}"' in drawer


def test_changes_page_rejects_unsafe_source_url_schemes() -> None:
    d = _digest(moved=1)
    d["latest"]["groups"]["epa_specs"][0]["source_url"] = "javascript:alert('xss')"
    page = render_changes_html(d, "https://payerlantern.org", (WEB / "index.html").read_text(encoding="utf-8"))
    assert 'href="javascript:' not in page
    assert "function safeHttpUrl(" in page
    assert '.replace(/\'/g, "&#39;")' in page




