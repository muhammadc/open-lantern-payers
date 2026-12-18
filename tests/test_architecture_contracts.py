"""Architecture, security, and cross-layer single-source-of-truth contract tests.

Enforces invariants at the config boundary so future edits cannot silently drift
between Python pipeline modules, declarative JSON configs, the Cloudflare Worker,
GitHub issue templates, and the static web frontend.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest

from pipeline.audit_payer_portals import audit_single_portal
from pipeline.build_payer_universe import CMS_EARLY_ADOPTER_SLUGS, LIVE_EHR_SIGNALS
from pipeline.common import (
    CONFIG_DIR,
    REPO_ROOT,
    WEB_DATA_DIR,
    WEB_DIR,
    fetch_public_url_async,
    fetch_public_url_sync,
    load_payers,
)
from pipeline.domain import (
    CORRECTION_TYPES,
    SCORECARD_RUBRIC,
    build_epa_audit_summary,
    export_client_domain_schema,
    load_domain_schema,
    load_entity_resolution,
    load_external_signals,
)


def test_declarative_configs_validate_and_regexes_compile() -> None:
    schema = load_domain_schema()
    ent = load_entity_resolution()
    ext = load_external_signals()

    assert sum(c.max_pts for c in schema.scorecard.rubric) == 100
    assert sum(c["max_pts"] for c in SCORECARD_RUBRIC) == 100

    # Every regex in declarative configs must compile cleanly
    re.compile(schema.delegated_um_vendors.portal_prescreen_regex, re.I)
    re.compile(ent.qhp_sadp_regex, re.I)
    re.compile(ent.qhp_excluded_regex, re.I)
    for rule in ent.subsidiary_override_rules + ent.canonical_parent_rules:
        re.compile(rule.pattern, re.I)
    for hint in ent.qhp_domain_hints:
        re.compile(hint.pattern, re.I)

    # Single-source external signals stay synchronized with build_payer_universe exports
    assert "network-health" in LIVE_EHR_SIGNALS
    assert "unitedhealth-group" in CMS_EARLY_ADOPTER_SLUGS
    assert len(ext.partner_gated_intermediaries) >= 9


def test_referential_integrity_of_payer_ids_across_configs() -> None:
    valid_pids = {p.payer_id for p in load_payers()}
    ent = load_entity_resolution()
    ext = load_external_signals()
    epa_payers = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8")).get("payers", {})

    # Every payer_id referenced in entity_resolution.json must exist in config/payers.json
    for alias, pid in ent.availity_aliases.items():
        assert pid in valid_pids, f"Unknown payer_id '{pid}' in availity_aliases['{alias}']"
    for alias, pid in ent.onyx_aliases.items():
        assert pid in valid_pids, f"Unknown payer_id '{pid}' in onyx_aliases['{alias}']"
    for rule in ent.subsidiary_override_rules + ent.canonical_parent_rules:
        if rule.payer_id is not None:
            assert rule.payer_id in valid_pids, f"Unknown payer_id '{rule.payer_id}' in rule '{rule.slug}'"
    for route in ent.mco_routing_overrides.state_plan_exact:
        if route.payer_id is not None:
            assert route.payer_id in valid_pids, f"Unknown payer_id '{route.payer_id}' in mco state_plan_exact"
    for route in ent.mco_routing_overrides.keyword_routes:
        if route.payer_id is not None:
            assert route.payer_id in valid_pids, f"Unknown payer_id '{route.payer_id}' in mco keyword_routes"

    # Every non-null payer_id in external_signals.json must exist in config/payers.json
    for p in ext.cms_early_adopter_cohort.payers:
        if p.payer_id is not None:
            assert p.payer_id in valid_pids, f"Unknown payer_id '{p.payer_id}' in cms_early_adopter_cohort"
    for org_id, sig in ext.live_ehr_signals.items():
        if sig.payer_id is not None:
            assert sig.payer_id in valid_pids, f"Unknown payer_id '{sig.payer_id}' in live_ehr_signals['{org_id}']"

    # Every payer_id in epa_disclosures.json must exist in config/payers.json
    orphan_epa = set(epa_payers.keys()) - valid_pids
    assert not orphan_epa, f"Orphan payer_id(s) in config/epa_disclosures.json: {sorted(orphan_epa)}"


def test_correct_the_record_types_in_sync_across_all_layers() -> None:
    expected = set(CORRECTION_TYPES)
    assert len(expected) == len(CORRECTION_TYPES) >= 6

    # 1. web/site-config.json
    site_cfg = json.loads((WEB_DIR / "site-config.json").read_text(encoding="utf-8"))
    assert set(site_cfg.get("correctionTypes") or []) == expected

    # 2. Cloudflare Worker ALLOWED_CORRECTION_TYPES
    worker_src = (REPO_ROOT / "worker" / "correct-the-record" / "worker.js").read_text(encoding="utf-8")
    m = re.search(r"ALLOWED_CORRECTION_TYPES\s*=\s*new\s+Set\(\[(.*?)\]\)", worker_src, re.S)
    assert m, "Could not locate ALLOWED_CORRECTION_TYPES in worker.js"
    worker_types = set(re.findall(r'"([^"]+)"', m.group(1)))
    assert worker_types == expected

    # 3. GitHub Issue Template dropdown options
    issue_yml = (REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "correct-the-record.yml").read_text(encoding="utf-8")
    m_yml = re.search(r"id:\s*correction_type[\s\S]*?options:\n((?:[ \t]+-[ \t]+[^\n]+\n)+)", issue_yml)
    assert m_yml, "Could not locate correction_type options in correct-the-record.yml"
    yml_types = {
        re.sub(r"^\s*-\s*", "", line).strip().strip('"').strip("'")
        for line in m_yml.group(1).splitlines()
        if line.strip()
    }
    assert yml_types == expected

    # 4. web/data/dataset.json domain_schema
    ds = json.loads((WEB_DATA_DIR / "dataset.json").read_text(encoding="utf-8"))
    assert set((ds.get("domain_schema") or {}).get("correction_types") or []) == expected


def test_dataset_embeds_canonical_domain_schema_and_epa_summary() -> None:
    ds = json.loads((WEB_DATA_DIR / "dataset.json").read_text(encoding="utf-8"))
    assert ds.get("domain_schema") == export_client_domain_schema()
    assert ds["epa_audit"]["summary"] == build_epa_audit_summary(ds["payers"])


def test_ssrf_guard_blocks_private_and_unsafe_urls_without_network() -> None:
    unsafe_urls = [
        "http://127.0.0.1/metadata",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:8080/admin",
        "file:///etc/passwd",
        "https://user:secret@example.com/fhir",
    ]

    async def _run_async_checks() -> None:
        async with httpx.AsyncClient() as client:
            for bad_url in unsafe_urls:
                res = await fetch_public_url_async(client, bad_url)
                assert res["ok"] is False
                assert res["status"] is None
                assert "Blocked unsafe" in (res["error"] or "")

            portal_res = await audit_single_portal(
                client,
                payer_id="test-payer",
                display_name="Test Payer",
                portal_url="http://169.254.169.254/latest/meta-data/",
                cache={},
            )
            assert portal_res["http_status"] is None
            assert portal_res["cache_status"] == "fetch_error"
            assert "Blocked unsafe" in (portal_res["error"] or "")

    asyncio.run(_run_async_checks())

    with httpx.Client() as sync_client:
        for bad_url in unsafe_urls:
            with pytest.raises(ValueError, match="Blocked unsafe"):
                fetch_public_url_sync(sync_client, bad_url, allow_http=True)


def test_snapshot_timestamp_tracks_only_live_probe_artifacts() -> None:
    from pipeline.domain import resolve_live_telemetry_snapshot_utc

    fake_manifest = [
        {"artifact_path": "data/raw/plannet/all_payer_probes.json", "fetched_at_utc": "2026-12-14T11:45:04Z"},
        {"artifact_path": "data/audits/portal_audit_report.json", "fetched_at_utc": "2026-12-14T11:45:52Z"},
        {"artifact_path": "data/raw/hubs/intermediary_hubs_snapshot.json", "fetched_at_utc": "2026-12-18T09:00:00Z"},
        {"artifact_path": "data/registry/cms_0057_payer_universe.json", "fetched_at_utc": "2026-12-18T09:05:00Z"},
    ]
    assert resolve_live_telemetry_snapshot_utc(fake_manifest, []) == "2026-12-14T11:45:52Z"

    ds = json.loads((WEB_DATA_DIR / "dataset.json").read_text(encoding="utf-8"))
    expected = resolve_live_telemetry_snapshot_utc(ds.get("provenance_manifest"), ds.get("payers"))
    assert expected is not None
    assert ds.get("telemetry_snapshot_utc") == expected
    assert ds.get("generated_at_utc") == expected
