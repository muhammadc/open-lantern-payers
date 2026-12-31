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

    # Path traversal containment check for payer_id and _shared_<surface_id> directories
    assert _safe_payer_subdir(tmp_path, "horizon-bcbsnj") == (tmp_path / "horizon-bcbsnj").resolve()
    assert _safe_payer_subdir(tmp_path, "_shared_athenahealth-ehr") == (tmp_path / "_shared_athenahealth-ehr").resolve()
    for bad_slug in ("../etc", "..", "payer/evil", "", ".hidden", "UPPER", "_arbitrary"):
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


def test_embedded_script_openapi_and_jsonld_extraction_and_binary_skip() -> None:
    from pipeline.audit_payer_portals import (
        _extract_dom_sections,
        _extract_html_links,
        _extract_visible_text,
        _looks_like_binary_non_html,
        extract_deep_spec_signals,
        extract_embedded_script_signals,
    )

    # Binary image magic bytes (WEBP / PNG) must be safely ignored without BeautifulSoup warnings
    webp_bytes = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32
    assert _looks_like_binary_non_html(webp_bytes) is True
    assert _extract_visible_text(webp_bytes) == ("", "")

    # IBM API Connect / Drupal drupal-settings-json with embedded OpenAPI 3.0.0 + JSON-LD NewsArticle
    drupal_html = b"""<!DOCTYPE html>
    <html><head><title>Prior Authorization Product</title>
    <script type="application/ld+json">
      {"@context": "https://schema.org", "@type": "NewsArticle",
       "headline": "CMS-0057-F Prior Authorization API Launch",
       "datePublished": "2026-12-22",
       "url": "https://www.example-payer.com/providers/news/cms-0057-launch"}
    </script>
    <script type="application/json" data-drupal-selector="drupal-settings-json">
      {"apic_api": {"schema": {
        "openapi": "3.0.0",
        "info": {"title": "Prior Authorization API", "version": "2.0.4",
                 "description": "Implements Da Vinci CRD, DTR, and PAS workflows."},
        "servers": [{"url": "https://apigw.example-payer.com/interop/PriorAuthorization/v1"}],
        "components": {"securitySchemes": {"OAuth2": {"type": "oauth2", "flows": {
          "clientCredentials": {"tokenUrl": "https://authz.example-payer.com/oauth2/access_token"}
        }}}},
        "paths": {
          "/cds-services": {"get": {"summary": "CRD discovery"}},
          "/cds-services/order-sign": {"post": {"summary": "CRD order-sign"}},
          "/Questionnaire/$questionnaire-package": {"post": {"summary": "DTR package"}},
          "/Claim/$submit": {"post": {"summary": "PAS submit"}},
          "/Claim/$inquire": {"post": {"summary": "PAS inquire"}},
          "/Subscription": {"post": {"summary": "PAS R5 backport subscription"}}
        }
      }}}
    </script></head><body><h1>Developer Catalog</h1></body></html>"""

    emb = extract_embedded_script_signals(drupal_html)
    assert emb["openapi_specs_count"] == 1
    assert "https://apigw.example-payer.com/interop/PriorAuthorization/v1" in emb["embedded_urls"]
    assert "https://authz.example-payer.com/oauth2/access_token" in emb["embedded_urls"]
    assert "/Questionnaire/$questionnaire-package" in emb["embedded_text"]
    assert "CMS-0057-F Prior Authorization API Launch" in emb["embedded_text"]

    _, vis_text = _extract_visible_text(drupal_html)
    sections = _extract_dom_sections(drupal_html)
    links = _extract_html_links("https://developer.example-payer.com/product/1017", drupal_html)
    assert "https://apigw.example-payer.com/interop/PriorAuthorization/v1" in links
    assert "/Claim/$submit" in vis_text

    signals = extract_deep_spec_signals(
        [
            {
                "url": "https://developer.example-payer.com/product/1017",
                "page_title": "Prior Authorization Product",
                "http_status": 200,
                "visible_text": vis_text,
                "sections": sections,
            }
        ]
    )
    assert signals["workflows_detected"]["crd"] is True
    assert signals["workflows_detected"]["dtr"] is True
    assert signals["workflows_detected"]["pas_submit"] is True
    assert signals["workflows_detected"]["pas_inquire"] is True
    assert signals["workflows_detected"]["pas_subscription_push"] is True


def test_sitemap_robots_rss_atom_lastmod_and_x12_exclusion() -> None:
    from datetime import datetime, timezone
    from pipeline.audit_payer_portals import _parse_sitemap_or_feed_candidates, discover_sitemap_spec_urls

    fixed_now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)

    # 1. URLSet with recent provider news (<lastmod> <= 75 days), stale news (> 75 days), and X12 837 companion guide
    urlset_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url>
        <loc>https://www.google.com/providers/news/december-2026-monthly-update</loc>
        <lastmod>2026-12-18</lastmod>
      </url>
      <url>
        <loc>https://www.google.com/providers/news/old-spring-update</loc>
        <lastmod>2025-04-01</lastmod>
      </url>
      <url>
        <loc>https://www.google.com/edi/837p-companion-guide-fhir-crosswalk</loc>
        <lastmod>2026-12-20</lastmod>
      </url>
      <url>
        <loc>https://www.google.com/developers/prior-authorization-api</loc>
      </url>
    </urlset>"""
    children, matched = _parse_sitemap_or_feed_candidates(urlset_xml, recent_days=75, now_utc=fixed_now)
    assert children == []
    assert "https://www.google.com/providers/news/december-2026-monthly-update" in matched
    assert "https://www.google.com/developers/prior-authorization-api" in matched
    assert "https://www.google.com/providers/news/old-spring-update" not in matched
    assert all("837p-companion-guide" not in u for u in matched)

    # 2. RSS 2.0 feed where URL slug is generic but <title>/<description> announce CMS-0057-F ePA
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Provider News</title>
      <item>
        <title>New Health Information Sharing Options on Jan. 1 (CMS-0057-F)</title>
        <link>https://www.google.com/articles/post-99412</link>
        <description>Launching Provider Access API and Prior Authorization API in 2027.</description>
      </item>
      <item>
        <title>Holiday Office Hours</title>
        <link>https://www.google.com/articles/post-99413</link>
        <description>Customer service closed New Year's Day.</description>
      </item>
    </channel></rss>"""
    _, rss_matched = _parse_sitemap_or_feed_candidates(rss_xml, now_utc=fixed_now)
    assert rss_matched == ["https://www.google.com/articles/post-99412"]

    # 3. End-to-end sub-path sitemap + robots.txt Sitemap: directive discovery via MockTransport
    sub_sitemap = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://www.google.com/bsc/fhir-sandbox/product/prior-authorization</loc></url>
    </urlset>"""
    news_sitemap = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://www.google.com/provider/news/cms-0057-interoperability-bulletin</loc></url>
    </urlset>"""

    def _mock_sitemap_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/bsc/fhir-sandbox/sitemap.xml":
            return httpx.Response(200, content=sub_sitemap, headers={"Content-Type": "application/xml"})
        if path == "/robots.txt":
            return httpx.Response(
                200,
                content=b"User-agent: *\nSitemap: https://www.google.com/provider-news-sitemap.xml\n",
                headers={"Content-Type": "text/plain"},
            )
        if path == "/provider-news-sitemap.xml":
            return httpx.Response(200, content=news_sitemap, headers={"Content-Type": "application/xml"})
        return httpx.Response(404, content=b"Not found")

    async def _run_sitemap_discovery() -> None:
        transport = httpx.MockTransport(_mock_sitemap_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            urls, records = await discover_sitemap_spec_urls(
                client,
                "https://www.google.com/bsc/fhir-sandbox/",
            )
            assert "https://www.google.com/bsc/fhir-sandbox/product/prior-authorization" in urls
            assert "https://www.google.com/provider/news/cms-0057-interoperability-bulletin" in urls
            assert any(r["url"].endswith("/provider-news-sitemap.xml") and r["http_status"] == 200 for r in records)

    asyncio.run(_run_sitemap_discovery())


def test_context_aware_pdf_gating_and_epa_gov_exclusion() -> None:
    from pipeline.audit_payer_portals import _extract_gated_pdf_links, _is_gated_pdf_candidate

    # U.S. Environmental Protection Agency (epa.gov) links must never pass the ePA PDF gate
    assert _is_gated_pdf_candidate(
        "https://www.epa.gov/sites/default/files/documents/asthma_guidelines_epa.pdf",
        "EPA Asthma Management Guidelines",
    ) is False

    # Member/provider handbooks remain blocked even if surrounding text mentions interoperability
    assert _is_gated_pdf_candidate(
        "https://www.payer.example/docs/2026-provider-manual.pdf",
        "Download PDF",
        context_text="Includes CMS-0057-F Prior Authorization API updates",
    ) is False

    # Generic monthly newsletter filename admitted when surrounding HTML context mentions CMS-0057-F / Prior Auth API
    newsletter_html = b"""<html><body>
      <div class="bulletin-item">
        <h3>December 2026 Office Visit Provider Newsletter</h3>
        <p>Read our latest CMS-0057-F Prior Authorization API and Provider Access onboarding instructions.</p>
        <a href="/content/dam/bulletins/december-2026-issue.pdf">Download Newsletter (PDF)</a>
      </div>
      <div class="bulletin-item">
        <h3> Wellness &amp; Flu Shot Flyer </h3>
        <a href="/content/dam/bulletins/flu-shot-flyer.pdf">Download Flyer (PDF)</a>
      </div>
      <a href="https://www.epa.gov/asthma/epa-asthma-report.pdf">EPA Report</a>
    </body></html>"""
    pdfs = _extract_gated_pdf_links("https://www.google.com/providers/news", newsletter_html)
    pdf_urls = [p["url"] for p in pdfs]
    assert "https://www.google.com/content/dam/bulletins/december-2026-issue.pdf" in pdf_urls
    assert all("flu-shot-flyer" not in u and "epa.gov" not in u for u in pdf_urls)


def test_dedicated_dev_portal_host_detection_and_secondary_bulletin_queue(tmp_path: Path) -> None:
    from pipeline.audit_payer_portals import (
        DEDICATED_DEV_PORTAL_HOST_RE,
        _should_trigger_spa_fallback,
        build_disclosures_review_queue,
    )

    for dedicated in (
        "devportal.healthfirst.org",
        "devportal-dev.blueshieldca.com",
        "abcbs-prod-devportal.apigee.io",
        "prodtzinterop.developer.healthtranzformdev.com",
        "fhir-developer.anthem.com",
        "public-api.cloverhealth.com",
        "interoperability.hcsc.com",
        "interop.bcbsri.com",
    ):
        assert DEDICATED_DEV_PORTAL_HOST_RE.search(dedicated), f"Expected dedicated dev portal match for {dedicated}"
        assert _should_trigger_spa_fallback(f"https://{dedicated}/", 200, b"<html><div id='root'></div></html>", "") is True

    for non_dev in ("www.humana.com", "www.emblemhealth.com", "www.lacare.org"):
        assert DEDICATED_DEV_PORTAL_HOST_RE.search(non_dev) is None

    # Secondary provider news bulletin matching prior_auth_api + cms_0057 surfaces in review queue even if primary portal has 0 hits
    synthetic_report = {
        "generated_at_utc": "2026-12-31T18:00:00Z",
        "portals": [
            {
                "payer_id": "iehp",
                "display_name": "Inland Empire Health Plan (IEHP)",
                "developer_portal_url": "https://www.iehp.org/devportal/index.html",
                "final_url": "https://www.iehp.org/devportal/index.html",
                "http_status": 200,
                "epa_signal_detected": False,
                "matched_categories": [],
                "snippets": {},
                "technical_markers": {"matched_markers": [], "fhir_base_urls": [], "named_pa_hubs": []},
                "secondary_spec_audit": {
                    "workflows_detected": {},
                    "evidence": {},
                    "archived_pages": [
                        {
                            "url": "https://www.iehp.org/en/providers/provider-news/2026-12-cms-0057-update",
                            "final_url": "https://www.iehp.org/en/providers/provider-news/2026-12-cms-0057-update",
                            "http_status": 200,
                            "source_kind": "sitemap_discovered",
                            "sha256": "deadbeef" * 8,
                            "epa_signal_detected": True,
                            "matched_categories": ["cms_0057", "prior_auth_api"],
                            "keyword_snippets": {
                                "prior_auth_api": ["IEHP will launch a CMS-0057-F Prior Authorization API for providers."]
                            },
                            "technical_markers": {"matched_markers": [], "fhir_base_urls": [], "named_pa_hubs": []},
                            "extracted_urls": [],
                        }
                    ],
                },
            }
        ],
    }
    out = tmp_path / "synthetic_queue.json"
    q = build_disclosures_review_queue(report=synthetic_report, output_path=out)
    assert q["summary"]["needs_review_count"] == 1
    cand = q["candidates"][0]
    assert cand["payer_id"] == "iehp"
    assert cand["coverage_status"] == "uncovered_candidate"
    assert cand["signal_classification"] == "preview_or_bulletin"
    assert {"cms_0057", "prior_auth_api"} <= set(cand["matched_markers"])



