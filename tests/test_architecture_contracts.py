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


def test_ssrf_guard_blocks_malicious_redirect_hops_before_dispatch(tmp_path: Path) -> None:
    from pipeline.audit_payer_portals import (
        _fetch_and_extract_pdf,
        _safe_payer_subdir,
        _sanitize_gha_notice_text,
    )

    requested_urls: list[str] = []

    def _redirect_to_metadata_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        requested_urls.append(u)
        if u == "https://www.google.com/start":
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/iam/"})
        if u == "https://www.google.com/hop1":
            return httpx.Response(302, headers={"Location": "https://www.google.com/hop2"})
        if u == "https://www.google.com/hop2":
            return httpx.Response(200, content=b'{"resourceType":"CapabilityStatement"}', headers={"Content-Type": "application/fhir+json"})
        raise AssertionError(f"SSRF guard failed — internal target was actually requested: {u}")

    async def _run_redirect_checks() -> None:
        transport = httpx.MockTransport(_redirect_to_metadata_handler)
        # Even when caller passes follow_redirects=True on the client, hop-by-hop validation overrides it
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            requested_urls.clear()
            blocked = await fetch_public_url_async(client, "https://www.google.com/start")
            assert blocked["ok"] is False
            assert "Blocked unsafe redirect" in (blocked["error"] or "")
            assert requested_urls == ["https://www.google.com/start"]

            requested_urls.clear()
            blocked_pdf = await _fetch_and_extract_pdf(
                client,
                "test-payer",
                "https://www.google.com/start",
                "Spec PDF",
                "https://www.google.com/",
                tmp_path,
            )
            assert blocked_pdf["http_status"] is None
            assert "Blocked unsafe PDF redirect" in (blocked_pdf["error"] or "")
            assert requested_urls == ["https://www.google.com/start"]

            requested_urls.clear()
            ok = await fetch_public_url_async(client, "https://www.google.com/hop1")
            assert ok["ok"] is True
            assert ok["status"] == 200
            assert ok["url"] == "https://www.google.com/hop2"
            assert requested_urls == ["https://www.google.com/hop1", "https://www.google.com/hop2"]

    asyncio.run(_run_redirect_checks())

    sync_transport = httpx.MockTransport(_redirect_to_metadata_handler)
    with httpx.Client(transport=sync_transport, follow_redirects=True) as sync_client:
        requested_urls.clear()
        with pytest.raises(ValueError, match="Blocked unsafe redirect target"):
            fetch_public_url_sync(sync_client, "https://www.google.com/start", allow_http=True)
        assert requested_urls == ["https://www.google.com/start"]

        requested_urls.clear()
        ok_sync = fetch_public_url_sync(sync_client, "https://www.google.com/hop1", allow_http=False)
        assert ok_sync["ok"] is True
        assert ok_sync["status"] == 200
        assert requested_urls == ["https://www.google.com/hop1", "https://www.google.com/hop2"]

    # Path traversal containment check for payer_id directories
    assert _safe_payer_subdir(tmp_path, "horizon-bcbsnj") == (tmp_path / "horizon-bcbsnj").resolve()
    for bad_slug in ("../etc", "..", "payer/evil", "", ".hidden", "UPPER"):
        with pytest.raises(ValueError, match="Unsafe payer_id"):
            _safe_payer_subdir(tmp_path, bad_slug)

    # GitHub Actions workflow command injection neutralization
    spoofed = "https://evil.example/a.pdf\n::error file=app.py::spoofed\r::add-mask::secret%25"
    cleaned = _sanitize_gha_notice_text(spoofed)
    assert "\n" not in cleaned and "\r" not in cleaned
    assert "::error" not in cleaned and "::add-mask" not in cleaned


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


def test_affiliated_surfaces_referential_integrity_and_resolution() -> None:
    from pipeline.audit_payer_portals import _extract_same_host_catalog_links, resolve_payer_surfaces
    from pipeline.domain import load_affiliated_surfaces

    aff = load_affiliated_surfaces()
    payers_by_id = {p.payer_id: p for p in load_payers()}
    epa_payers = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8")).get("payers", {})

    assert len(aff.shared_surfaces) >= 8
    assert {"availity", "onyx-safhir", "carelon", "evicore-evernorth", "1uphealth", "epic-ehr", "athenahealth-ehr"} <= set(
        aff.shared_surfaces.keys()
    )

    for sid, surf in aff.shared_surfaces.items():
        assert surf.surface_id == sid
        for u in surf.affiliated_domains + surf.watch_urls:
            assert u.startswith("https://"), f"Shared surface {sid} URL must use https://: {u}"

    for pid, p_surf in aff.payers.items():
        assert pid in payers_by_id, f"Unknown payer_id '{pid}' in config/affiliated_surfaces.json"
        for sid in p_surf.shared_surface_ids:
            assert sid in aff.shared_surfaces, f"Unknown shared_surface_id '{sid}' on payer '{pid}'"
        for u in p_surf.affiliated_domains + p_surf.watch_urls:
            assert u.startswith("https://"), f"Payer surface {pid} URL must use https://: {u}"

    # Verify UHC resolves both developer.optum.com and uhcprovider.com
    uhc_surf = resolve_payer_surfaces(payers_by_id["uhc-optum"], epa_payers)
    assert "developer.optum.com" in uhc_surf["allowed_hosts"]
    assert "www.uhcprovider.com" in uhc_surf["allowed_hosts"]

    # Verify off-domain link to mapped affiliated host is followed while unrelated external host is blocked
    sample_html = (
        b'<html><body>'
        b'<a href="https://1up.health/resources/prior-authorization-api/">Electronic Prior Authorization APIs</a>'
        b'<a href="https://unrelated-marketing.example.net/prior-auth-api">External Blog</a>'
        b'</body></html>'
    )
    mpc_surf = resolve_payer_surfaces(payers_by_id["maryland-care"], epa_payers)
    links = _extract_same_host_catalog_links(
        "https://www.marylandphysicianscare.com/interoperability/",
        sample_html,
        allowed_hosts=mpc_surf["allowed_hosts"],
    )
    assert "https://1up.health/resources/prior-authorization-api/" in links
    assert all("unrelated-marketing" not in u for u in links)


def test_pdf_text_annotation_marker_extraction_and_conditional_caching(tmp_path: Path) -> None:
    import io
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject

    from pipeline.audit_payer_portals import (
        _fetch_and_extract_pdf,
        _looks_like_pdf_url,
        extract_pdf_text_and_links,
        scan_technical_markers,
    )

    assert _looks_like_pdf_url(
        "https://www.amerihealthcaritasdc.com/content/dam/acdc/2026/102926-alert.pdf.coredownload.inline.pdf"
    )

    # Build a synthetic single-page PDF containing an embedded /URI link annotation
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    annot = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(100), FloatObject(20)]),
            NameObject("/A"): DictionaryObject(
                {
                    NameObject("/S"): NameObject("/URI"),
                    NameObject("/URI"): TextStringObject("https://api.payer-example.com/fhir/R4/.well-known/smart-configuration"),
                }
            ),
        }
    )
    page[NameObject("/Annots")] = ArrayObject([writer._add_object(annot)])
    buf = io.BytesIO()
    writer.write(buf)
    pdf_bytes = buf.getvalue()

    parsed = extract_pdf_text_and_links(pdf_bytes, base_url="https://developer.payer-example.com/docs/spec.pdf")
    assert parsed["total_pages"] == 1
    assert "https://api.payer-example.com/fhir/R4/.well-known/smart-configuration" in parsed["extracted_urls"]

    spec_text = (
        "Implements HL7 Da Vinci IGs hl7.fhir.us.davinci-crd, davinci-dtr, and davinci-pas. "
        "Fetch CapabilityStatement at https://api.payer-example.com/fhir/R4/metadata and submit via "
        "POST https://api.payer-example.com/fhir/R4/Claim/$submit or poll Claim/$inquire via Availity and 1upHealth."
    )
    markers = scan_technical_markers(spec_text, parsed["extracted_urls"])
    assert markers["has_concrete_technical_spec"] is True
    assert {
        "davinci-crd",
        "davinci-dtr",
        "davinci-pas",
        "CapabilityStatement",
        "smart-configuration",
        "$submit",
        "$inquire",
        "fhir_base_url",
    } <= set(markers["matched_markers"])
    assert {"availity", "1uphealth"} <= set(markers["named_pa_hubs"])
    assert "https://api.payer-example.com/fhir/R4/metadata" in markers["fhir_base_urls"]

    # Verify HTTP 304 conditional caching avoids re-downloading unchanged PDF bytes
    call_count = {"get": 0, "if_none_match": None}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        call_count["get"] += 1
        inm = request.headers.get("if-none-match")
        call_count["if_none_match"] = inm
        if inm == '"v1-etag"':
            return httpx.Response(304, headers={"ETag": '"v1-etag"'})
        return httpx.Response(
            200,
            content=pdf_bytes,
            headers={"Content-Type": "application/pdf", "ETag": '"v1-etag"', "Content-Length": str(len(pdf_bytes))},
        )

    pdf_cache: dict[str, object] = {}

    async def _exercise_cache() -> None:
        transport = httpx.MockTransport(_mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            r1 = await _fetch_and_extract_pdf(
                client,
                "test-payer",
                "https://www.google.com/releases/epa_spec.pdf",
                "ePA Release Notes",
                "https://www.google.com/",
                tmp_path,
                pdf_cache=pdf_cache,
            )
            assert r1["http_status"] == 200
            assert r1["cache_status"] == "fetched_and_parsed"
            assert r1["sha256"]
            assert "smart-configuration" in r1["technical_markers"]["matched_markers"]

            r2 = await _fetch_and_extract_pdf(
                client,
                "test-payer",
                "https://www.google.com/releases/epa_spec.pdf",
                "ePA Release Notes",
                "https://www.google.com/",
                tmp_path,
                pdf_cache=pdf_cache,
            )
            assert r2["http_status"] == 200
            assert r2["cache_status"] == "http_304_not_modified"
            assert r2["sha256"] == r1["sha256"]
            assert call_count["if_none_match"] == '"v1-etag"'

    asyncio.run(_exercise_cache())


def test_disclosures_review_queue_contract(tmp_path: Path) -> None:
    from pipeline.audit_payer_portals import REVIEW_QUEUE_PATH, build_disclosures_review_queue

    out = tmp_path / "disclosures_review_queue.json"
    q = build_disclosures_review_queue(output_path=out)
    assert out.exists()
    assert q["summary"]["total_candidates"] >= 8
    assert q["summary"]["already_covered_count"] >= 4
    assert q["summary"]["needs_review_count"] >= 0

    by_pid = {c["payer_id"]: c for c in q["candidates"]}
    # Aetna Previous_Releases.pdf is already curated in config/epa_disclosures.json
    assert "aetna" in by_pid
    assert by_pid["aetna"]["already_covered_in_epa_disclosures"] is True
    from pipeline.audit_payer_portals import _canonical_review_url

    epa_payers = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8"))["payers"]

    # Reviewed false positives stay dismissed when both URL and matched_markers stay within review_dismissed
    for cand in q["candidates"]:
        pid = cand["payer_id"]
        rd = (epa_payers.get(pid) or {}).get("review_dismissed") or {}
        if pid in ("wellsense-health-plan", "gold-coast-health-plan", "centene") and rd:
            dismissed_urls = {_canonical_review_url(str(u)) for u in (rd.get("dismissed_urls") or []) if u}
            dismissed_markers = {str(m) for m in (rd.get("dismissed_markers") or [])}
            cand_markers = {str(m) for m in (cand.get("matched_markers") or [])}
            if _canonical_review_url(cand.get("candidate_url") or "") in dismissed_urls and cand_markers <= dismissed_markers:
                assert cand["already_covered_in_epa_disclosures"] is True
                assert cand["coverage_status"] == "dismissed_false_positive"

    # Summary invariant: needs_review_count matches uncovered candidates (new crawl discoveries are allowed)
    expected_needs_review = sum(1 for c in q["candidates"] if not c["already_covered_in_epa_disclosures"])
    assert q["summary"]["needs_review_count"] == expected_needs_review

    if REVIEW_QUEUE_PATH.exists():
        disk_q = json.loads(REVIEW_QUEUE_PATH.read_text(encoding="utf-8"))
        assert disk_q["schema_version"] == 1
        assert "candidates" in disk_q and "summary" in disk_q


def test_review_dismissed_is_scoped_to_urls_and_markers() -> None:
    from pipeline.audit_payer_portals import _evaluate_epa_coverage

    epa_doc = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8"))
    for pid in ("centene", "wellsense-health-plan", "gold-coast-health-plan"):
        rd = epa_doc["payers"][pid]["review_dismissed"]
        assert rd.get("reason")
        assert rd.get("dismissed_urls"), f"{pid} review_dismissed must be scoped via dismissed_urls"
        assert "dismissed_markers" in rd, f"{pid} review_dismissed must pin dismissed_markers"

    centene = epa_doc["payers"]["centene"]
    common = {"named_hubs": [], "epa_entry": centene, "known_payer_hosts": {"centene.com", "www.centene.com"}}

    # 1. Exact reviewed URL + reviewed marker set -> stays dismissed (scheme/www/slash-insensitive)
    status, covered, _ = _evaluate_epa_coverage(
        candidate_url="http://centene.com/developer-fhir-apis.html/",
        workflows_detected=["athenaone_fhir_pa"],
        tech_markers=[],
        matched_categories=[],
        **common,
    )
    assert (status, covered) == ("dismissed_false_positive", True)

    # 2. Brand-new spec URL / PDF on the same payer -> must surface for review
    status, covered, reason = _evaluate_epa_coverage(
        candidate_url="https://www.centene.com/content/dam/centene/pa-api/davinci-pas-spec.pdf",
        workflows_detected=["pas_submit"],
        tech_markers=["davinci-pas"],
        matched_categories=[],
        **common,
    )
    assert covered is False
    assert status == "uncovered_candidate"

    # 3. Same dismissed URL but a newly detected FHIR workflow marker -> must surface for review
    status, covered, _ = _evaluate_epa_coverage(
        candidate_url="https://www.centene.com/developer-fhir-apis.html",
        workflows_detected=["athenaone_fhir_pa", "crd"],
        tech_markers=["davinci-crd"],
        matched_categories=[],
        **common,
    )
    assert covered is False
    assert status in ("uncovered_candidate", "partial_gap")

    # 4. Legacy unscoped dismissal (no dismissed_urls) never mutes candidates
    legacy = {k: v for k, v in centene.items() if k != "review_dismissed"}
    legacy["review_dismissed"] = {"reason": "legacy", "reviewed_utc": "2026-12-20T00:00:00Z"}
    status, covered, _ = _evaluate_epa_coverage(
        candidate_url="https://www.centene.com/developer-fhir-apis.html",
        workflows_detected=["athenaone_fhir_pa"],
        tech_markers=[],
        named_hubs=[],
        matched_categories=[],
        epa_entry=legacy,
        known_payer_hosts=set(),
    )
    assert covered is False


def test_github_workflows_enforce_least_privilege_and_pip_upgrade() -> None:
    deploy_yml = (REPO_ROOT / ".github" / "workflows" / "deploy_pages.yml").read_text(encoding="utf-8")
    weekly_yml = (REPO_ROOT / ".github" / "workflows" / "weekly_probe.yml").read_text(encoding="utf-8")
    reqs = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")

    # Top-level workflow permissions must default to contents: read only
    top_deploy = deploy_yml.split("jobs:", 1)[0]
    assert "contents: read" in top_deploy
    assert "pages: write" not in top_deploy
    assert "id-token: write" not in top_deploy
    assert "-r requirements.txt" in deploy_yml
    assert "pip>=26.2" in deploy_yml

    top_weekly = weekly_yml.split("jobs:", 1)[0]
    assert "contents: read" in top_weekly
    assert "contents: write" not in top_weekly
    assert "pip>=26.2" in weekly_yml
    assert "curl -fsS" not in weekly_yml

    assert "<14.0.0" in reqs and "<3.0.0" in reqs


def test_mcp_worker_and_well_known_server_cards_in_sync() -> None:
    import subprocess

    ds = json.loads((WEB_DATA_DIR / "dataset.json").read_text(encoding="utf-8"))
    n_payers = len(ds.get("payers") or [])
    n_uni = len(ds.get("payer_universe") or [])

    mcp_root = (WEB_DIR / ".well-known" / "mcp.json").read_text(encoding="utf-8")
    mcp_card_txt = (WEB_DIR / ".well-known" / "mcp" / "server-card.json").read_text(encoding="utf-8")
    assert mcp_root == mcp_card_txt, "web/.well-known/mcp.json and server-card.json must stay byte-identical"

    card = json.loads(mcp_card_txt)
    assert f"{n_payers} major US health plans" in card["serverInfo"]["description"]
    assert f"{n_uni} regulated parent organizations" in card["serverInfo"]["description"]
    assert "430" not in mcp_card_txt, "Stale 430 universe count found in .well-known MCP Server Card"

    # Query worker/mcp/worker.js directly via Node 22 and verify exact schema/resource/version parity
    node_probe = r"""
import mcpWorker from "./worker/mcp/worker.js";
async function rpc(method) {
  const res = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method }),
    })
  );
  return (await res.json()).result;
}
console.log(JSON.stringify({
  discover: await rpc("server/discover"),
  tools: (await rpc("tools/list")).tools,
  resources: (await rpc("resources/list")).resources,
}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    live = json.loads(proc.stdout)
    assert live["discover"]["serverInfo"]["name"] == card["serverInfo"]["name"]
    assert live["discover"]["protocolVersions"] == card["protocolVersions"]
    assert live["tools"] == card["tools"]
    assert live["resources"] == card["resources"]


def test_agents_md_and_workspace_skills_hygiene() -> None:
    agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(agents_md.encode("utf-8")) < 4096, "AGENTS.md should stay concise (<4 KB always-on budget)"

    # Verify AGENTS.md references exact wrangler.toml Worker names rather than drifted names
    mcp_wrangler = (REPO_ROOT / "worker" / "mcp" / "wrangler.toml").read_text(encoding="utf-8")
    ctr_wrangler = (REPO_ROOT / "worker" / "correct-the-record" / "wrangler.toml").read_text(encoding="utf-8")
    mcp_name = re.search(r'^name\s*=\s*"([^"]+)"', mcp_wrangler, re.M)
    ctr_name = re.search(r'^name\s*=\s*"([^"]+)"', ctr_wrangler, re.M)
    assert mcp_name and mcp_name.group(1) in agents_md
    assert ctr_name and ctr_name.group(1) in agents_md
    assert "Known Pending Test Update" not in agents_md

    skills_root = REPO_ROOT / ".agents" / "skills"
    skill_files = sorted(skills_root.glob("*/SKILL.md"))
    assert len(skill_files) >= 2, "Expected workspace progressive-disclosure skills under .agents/skills/"
    for sf in skill_files:
        txt = sf.read_text(encoding="utf-8")
        assert txt.startswith("---\n"), f"{sf} must begin with YAML frontmatter"
        frontmatter = txt.split("---\n", 2)[1]
        m_name = re.search(r"^name:\s*([a-z0-9-]+)\s*$", frontmatter, re.M)
        assert m_name and m_name.group(1) == sf.parent.name, f"{sf} frontmatter name must match folder name"
        assert re.search(r"^description:\s*\S", frontmatter, re.M), f"{sf} must define a non-empty description"
