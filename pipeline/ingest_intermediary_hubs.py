"""Automated zero-cost primary-source harvester for CMS-0057-F intermediary hubs (Availity & peer gateways)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup

from pipeline.common import (
    DATA_DIR,
    USER_AGENT,
    load_payers,
    utc_now_iso,
    write_artifact_with_meta,
)

RAW_HUBS_DIR = DATA_DIR / "raw" / "hubs"

AVAILITY_PAYER_LIST_URL = "https://www.availity.com/cms-0057-f-payer-list/"
AVAILITY_ENV_URLS_PAGE = (
    "https://essentials.availity.com/availity/help-open/oxy_ex-1/"
    "onb-implementation-docs/implementation_docs/prior_authorization_connectivity_hub/"
    "References%20and%20Resources/c_environment_urls.html"
)
AVAILITY_OVERVIEW_PAGE = (
    "https://essentials.availity.com/availity/help-open/oxy_ex-1/"
    "onb-implementation-docs/implementation_docs/prior_authorization_connectivity_hub/"
    "overview/c_overview.html"
)

ONYX_SAFHIR_PROVIDERS_URL = "https://developer.safhir.io/portal/data-providers/list"
ONYX_SAFHIR_PORTAL_URL = "https://developer.safhir.io/portal/"
ONYX_SAFHIR_DOCS_URL = "https://docs.safhir.io/safhir_api_documentation.html"

# Deterministic alias map from Availity CMS-0057-F Payer List names -> Open Lantern payer_id
AVAILITY_NAME_TO_PAYER_ID: dict[str, str] = {
    "bcbs idaho": "bcbs-idaho",
    "blue cross of idaho": "bcbs-idaho",
    "bcbs kansas": "bcbs-kansas",
    "bcbs massachusetts": "bcbs-ma",
    "bcbs michigan": "bcbs-mi",
    "bcbs minnesota": "bcbs-mn",
    "bcbs nebraska": "bcbs-nebraska",
    "bcbs new jersey / horizon": "horizon-bcbsnj",
    "bcbs north dakota": "bcbs-north-dakota",
    "bcbs wyoming": "bcbs-wyoming",
    "horizon": "horizon-bcbsnj",
    "cambia": "regence",
    "centene": "centene",
    "community first": "community-first-health-plans",
    "florida blue": "florida-blue",
    "hcsc / hmoredirect": "hcsc",
    "hcsc": "hcsc",
    "humana": "humana",
    "medica": "medica-health-plans",
    "oscar": "oscar-health",
    "premera": "premera-bc",
    "trillium": "trillium-health-resources",
}

# Deterministic alias map from OnyxOS / Safhir production active rows -> Open Lantern payer_id
ONYX_NAME_TO_PAYER_ID: dict[str, str] = {
    "wellmark": "wellmark-bcbs",
    "emergient wyoming blue": "bcbs-wyoming",
    "emergient north dakota": "bcbs-north-dakota",
    "harvard pilgrim health care": "point32health",
    "tufts health plan": "point32health",
    "chgsd": "community-health-group-ca",
    "neighborhood health plan of rhode island": "nhpri",
    "scan health": "scan-group",
    "medstar": "medstar-family-choice",
    "cambia health solutions": "regence",
    "blue cross blue shield of michigan": "bcbs-mi",
    "bcbsma": "bcbs-ma",
    "blue cross blue shield alabama": "bcbs-al",
    "bluecross blueshield of louisiana": "bcbs-la",
    "bluecross blueshield of louisiana medicare advantage": "bcbs-la",
    "bluecross blueshield of nebraska": "bcbs-nebraska",
    "blue cross idaho": "bcbs-idaho",
    "community first health plan": "community-first-health-plans",
    "bluekc": "blue-kc",
    "blue kc": "blue-kc",
}

# Deterministic map from OnyxOS / Safhir State Medicaid agency rows -> universe org_id
ONYX_STATE_TO_FFS_ORG_ID: dict[str, str] = {
    "state of alaska": "medicaid-ffs-ak",
    "state of arkansas": "medicaid-ffs-ar",
    "state of colorado": "medicaid-ffs-co",
    "connecticut": "medicaid-ffs-ct",
    "ct dss": "medicaid-ffs-ct",
    "state of delaware": "medicaid-ffs-de",
    "state of georgia": "medicaid-ffs-ga",
    "idaho": "medicaid-ffs-id",
    "state of indiana": "medicaid-ffs-in",
    "state of iowa": "medicaid-ffs-ia",
    "state of kansas": "medicaid-ffs-ks",
    "state of kentucky": "medicaid-ffs-ky",
    "state of louisiana": "medicaid-ffs-la",
    "state of maine": "medicaid-ffs-me",
    "maryland medicaid": "medicaid-ffs-md",
    "state of massachusetts": "medicaid-ffs-ma",
    "mississippi division of medicaid": "medicaid-ffs-ms",
    "state of nevada": "medicaid-ffs-nv",
    "state of new york": "medicaid-ffs-ny",
    "state of ohio": "medicaid-ffs-oh",
    "state of oklahoma": "medicaid-ffs-ok",
    "state of oregon": "medicaid-ffs-or",
    "state of pennsylvania": "medicaid-ffs-pa",
    "state of rhode island": "medicaid-ffs-ri",
    "state of vermont": "medicaid-ffs-vt",
    "state of west virginia": "medicaid-ffs-wv",
    "state of wisconsin": "medicaid-ffs-wi",
}


def _norm_name(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _match_payer_id(raw_name: str, known_payers: dict[str, str]) -> str | None:
    norm = _norm_name(raw_name)
    if norm in AVAILITY_NAME_TO_PAYER_ID:
        return AVAILITY_NAME_TO_PAYER_ID[norm]
    for alias, pid in AVAILITY_NAME_TO_PAYER_ID.items():
        if alias in norm:
            return pid
    for pid, display in known_payers.items():
        dnorm = _norm_name(display)
        if norm and (norm == dnorm or norm in dnorm):
            return pid
    return None


def _is_checked(cell_text: str) -> bool:
    t = (cell_text or "").strip().lower()
    return ("✓" in t) or ("✔" in t) or t in ("yes", "true", "x")


def scrape_availity(client: httpx.Client, known_payers: dict[str, str]) -> dict[str, Any]:
    """Fetch Availity CMS-0057-F Payer List and DaVinci Companion Guide environment metadata."""
    # 1. Live Payer List HTML
    t0 = time.monotonic()
    resp_list = client.get(AVAILITY_PAYER_LIST_URL)
    lat_list = int((time.monotonic() - t0) * 1000)
    resp_list.raise_for_status()
    list_meta = write_artifact_with_meta(
        RAW_HUBS_DIR / "availity_cms_0057_payer_list.html",
        resp_list.content,
        source_url=AVAILITY_PAYER_LIST_URL,
        http_status=resp_list.status_code,
        latency_ms=lat_list,
        content_type=resp_list.headers.get("content-type"),
        notes="Live HTML snapshot of Availity CMS-0057-F Payer List",
    )

    soup = BeautifulSoup(resp_list.text, "html.parser")
    full_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    as_of_match = re.search(r"As of\s+([A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,\s+\d{4})", full_text)
    banner_match = re.search(
        r"(Expected rolling go-lives[^.]+\.(?:\s*A confirmed[^.]+\.)?)",
        full_text,
        re.I,
    )
    as_of_label = as_of_match.group(1) if as_of_match else None
    go_live_banner = banner_match.group(1).strip() if banner_match else "Rolling H1 2027 go-lives"

    payers_parsed: list[dict[str, Any]] = []
    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr")
        if not rows:
            continue
        header_cells = [c.get_text(" ", strip=True).lower() for c in rows[0].find_all(["th", "td"])]
        if not any("prior auth" in h for h in header_cells):
            continue
        for tr in rows[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) < 4 or not cells[0]:
                continue
            raw_name = cells[0]
            p2p = _is_checked(cells[1])
            prov = _is_checked(cells[2])
            pa = _is_checked(cells[3])
            matched_id = _match_payer_id(raw_name, known_payers)
            payers_parsed.append(
                {
                    "raw_payer_name": raw_name,
                    "matched_payer_id": matched_id,
                    "payer_to_payer": p2p,
                    "provider_access": prov,
                    "prior_auth": pa,
                }
            )
        break

    # 2. Companion Guide Environment URLs (gateway base URLs + guide version + prod IP status)
    t1 = time.monotonic()
    resp_env = client.get(AVAILITY_ENV_URLS_PAGE)
    lat_env = int((time.monotonic() - t1) * 1000)
    resp_env.raise_for_status()
    env_meta = write_artifact_with_meta(
        RAW_HUBS_DIR / "availity_companion_guide_env_urls.html",
        resp_env.content,
        source_url=AVAILITY_ENV_URLS_PAGE,
        http_status=resp_env.status_code,
        latency_ms=lat_env,
        content_type=resp_env.headers.get("content-type"),
        notes="Live HTML snapshot of Availity DaVinci Prior Authorization Companion Guide Environment URLs",
    )

    soup_env = BeautifulSoup(resp_env.text, "html.parser")
    env_text = re.sub(r"\s+", " ", soup_env.get_text(" ", strip=True))
    ver_match = re.search(r"Version\s+([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)", env_text)
    guide_version = ver_match.group(1) if ver_match else None

    environments: list[dict[str, str]] = []
    prod_url = "https://api.availity.com"
    qa_url = "https://qua.api.availity.com"
    prod_ip_status = "To be determined"
    for tbl in soup_env.find_all("table"):
        for tr in tbl.find_all("tr")[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) >= 3:
                env_name, url_val, ip_val = cells[0], cells[1], cells[2]
                environments.append({"environment": env_name, "url": url_val, "ip_address": ip_val})
                if "production" in env_name.lower() and "non-production" not in env_name.lower():
                    if url_val.startswith("http"):
                        prod_url = url_val
                    prod_ip_status = ip_val
                elif "non-production environment" in env_name.lower() and url_val.startswith("http"):
                    qa_url = url_val

    if len(payers_parsed) < 10:
        raise RuntimeError(
            f"Availity scrape returned unexpectedly few payers ({len(payers_parsed)} < 10); "
            "aborting to avoid overwriting snapshot with WAF/empty HTML."
        )

    return {
        "hub_id": "availity",
        "hub_name": "Availity FHIR Gateway (CMS-0057-F Connectivity Hub)",
        "hub_type": "Clearinghouse / Multi-Payer FHIR Gateway",
        "routing_model": "Single shared gateway routed via Availity Payer ID (requires Developer Portal approval, OAuth 2.0, IP whitelisting, and Availity Essentials registration)",
        "production_gateway_url": prod_url,
        "qa_gateway_url": qa_url,
        "production_ip_status": prod_ip_status,
        "companion_guide_version": guide_version,
        "companion_guide_url": AVAILITY_OVERVIEW_PAGE,
        "env_urls_page": AVAILITY_ENV_URLS_PAGE,
        "payer_list_url": AVAILITY_PAYER_LIST_URL,
        "as_of_label": as_of_label,
        "go_live_banner": go_live_banner,
        "scraped_at_utc": utc_now_iso(),
        "payer_list_sha256": list_meta.sha256,
        "env_urls_sha256": env_meta.sha256,
        "environments": environments,
        "summary": {
            "total_listed_payers": len(payers_parsed),
            "prior_auth_count": sum(1 for p in payers_parsed if p["prior_auth"]),
            "provider_access_count": sum(1 for p in payers_parsed if p["provider_access"]),
            "payer_to_payer_count": sum(1 for p in payers_parsed if p["payer_to_payer"]),
            "matched_deep_audited_payers": sum(1 for p in payers_parsed if p["matched_payer_id"]),
        },
        "payers": payers_parsed,
    }


def scrape_onyx_safhir(client: httpx.Client, known_payers: dict[str, str]) -> dict[str, Any]:
    """Fetch OnyxOS / Safhir live Data Providers directory and parse production active CMS-0057-F APIs."""
    t0 = time.monotonic()
    resp = client.get(ONYX_SAFHIR_PROVIDERS_URL)
    lat = int((time.monotonic() - t0) * 1000)
    resp.raise_for_status()
    meta = write_artifact_with_meta(
        RAW_HUBS_DIR / "onyx_safhir_data_providers.html",
        resp.content,
        source_url=ONYX_SAFHIR_PROVIDERS_URL,
        http_status=resp.status_code,
        latency_ms=lat,
        content_type=resp.headers.get("content-type"),
        notes="Live scrape of OnyxOS / Safhir public Data Providers roster (CMS-0057-F PAA/P2P/PVA/ePA/UMV).",
    )

    soup = BeautifulSoup(resp.text, "html.parser")
    payers_parsed: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    test_rx = re.compile(r"\b(test|stg|stage|sandbox|dmdh)\b", re.I)

    for tr in soup.find_all("tr")[1:]:
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
        if len(cells) < 3:
            continue
        raw_name, apps_str, status_str = cells[0], cells[1], cells[2].strip().lower()
        if status_str != "active" or test_rx.search(raw_name):
            continue
        norm = _norm_name(raw_name)
        if not norm or norm in seen_names:
            continue
        seen_names.add(norm)

        apps_low = apps_str.lower()
        prior_auth = "electronic prior authorization" in apps_low or "(epa)" in apps_low
        um_vendor = "um vendor" in apps_low or "(umv)" in apps_low
        provider_access = "provider access" in apps_low or "(pva)" in apps_low
        payer_to_payer = "payer-to-payer" in apps_low or "(p2p)" in apps_low
        patient_access = "patient access" in apps_low or "(paa)" in apps_low

        matched_pid = ONYX_NAME_TO_PAYER_ID.get(norm)
        matched_ffs_org = ONYX_STATE_TO_FFS_ORG_ID.get(norm)

        payers_parsed.append(
            {
                "raw_payer_name": raw_name,
                "matched_payer_id": matched_pid,
                "matched_display_name": known_payers.get(matched_pid) if matched_pid else None,
                "matched_org_id": matched_ffs_org,
                "prior_auth": prior_auth,
                "um_vendor": um_vendor,
                "provider_access": provider_access,
                "payer_to_payer": payer_to_payer,
                "patient_access": patient_access,
            }
        )

    if len(payers_parsed) < 25:
        raise RuntimeError(
            f"OnyxOS/Safhir scrape returned unexpectedly few active orgs ({len(payers_parsed)} < 25); "
            "aborting to avoid overwriting snapshot with WAF/empty HTML."
        )

    payers_parsed.sort(key=lambda x: (0 if x["prior_auth"] else 1, x["raw_payer_name"].lower()))

    return {
        "hub_id": "onyx-safhir",
        "hub_name": "OnyxOS / Safhir Registration Portal (Onyx Technology)",
        "hub_type": "Multi-Payer & State Medicaid FHIR API Platform",
        "visibility_posture": "Open Public Data-Providers Roster (OAuth 2.0 / JWKS Onboarding)",
        "scraped_at_utc": utc_now_iso(),
        "payer_list_url": ONYX_SAFHIR_PROVIDERS_URL,
        "portal_url": ONYX_SAFHIR_PORTAL_URL,
        "docs_url": ONYX_SAFHIR_DOCS_URL,
        "production_gateway_url": "https://developer.safhir.io/portal/",
        "go_live_banner": (
            "Live production active organizations listed on OnyxOS / Safhir (TEST/STG/Sandbox and inactive rows excluded). "
            "Requires OAuth 2.0 / JWKS app registration and per-payer approval."
        ),
        "payer_list_sha256": meta.sha256,
        "summary": {
            "total_listed_payers": len(payers_parsed),
            "prior_auth_count": sum(1 for p in payers_parsed if p["prior_auth"]),
            "um_vendor_count": sum(1 for p in payers_parsed if p["um_vendor"]),
            "provider_access_count": sum(1 for p in payers_parsed if p["provider_access"]),
            "payer_to_payer_count": sum(1 for p in payers_parsed if p["payer_to_payer"]),
            "matched_deep_audited_payers": len({p["matched_payer_id"] for p in payers_parsed if p["matched_payer_id"]}),
            "matched_deep_audited_epa": len({p["matched_payer_id"] for p in payers_parsed if p["matched_payer_id"] and p["prior_auth"]}),
            "matched_medicaid_ffs_epa": len({p["matched_org_id"] for p in payers_parsed if p["matched_org_id"] and p["prior_auth"]}),
        },
        "payers": payers_parsed,
    }


def ingest_all_hubs() -> dict[str, Any]:
    RAW_HUBS_DIR.mkdir(parents=True, exist_ok=True)
    known_payers = {p.payer_id: p.display_name for p in load_payers()}
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}

    with httpx.Client(headers=headers, follow_redirects=True, timeout=25.0) as client:
        availity = scrape_availity(client, known_payers)
        onyx_safhir = scrape_onyx_safhir(client, known_payers)

    snapshot = {
        "generated_at_utc": utc_now_iso(),
        "hubs": [availity, onyx_safhir],
        "partner_gated_intermediaries": [
            {
                "hub_id": "bcbsa-hub",
                "hub_name": "BCBSA Interoperability Hub (Blue Cross Blue Shield Association)",
                "hub_type": "Association-Wide Multi-Payer FHIR Hub",
                "visibility_posture": "Association-Mandated · No Public Roster",
                "portal_url": "https://opala.com/news/bcbsa-interoperability-hub-advancing-standardized-data-exchange-across-blue-plans/",
                "summary": "Requires all ~33 independent Blue Cross Blue Shield plans to connect to a shared Da Vinci FHIR hub (initial connection deadline Mar 31, 2026; cross-LOB exchange due Jan 1, 2027) for out-of-area Provider Access, Payer-to-Payer, and prior auth workflows.",
                "confirmed_payers": ["All ~33 independent BCBS plans (no public plan-by-plan API status table)"],
            },
            {
                "hub_id": "optum-real",
                "hub_name": "Optum Real + Change Healthcare / InterQual Criteria Hub",
                "hub_type": "Clearinghouse & Payer-Affiliated FHIR Hub",
                "visibility_posture": "OAuth 2.0 Preview / Partner-Gated",
                "portal_url": "https://developer.optum.com/optumreal-medical/reference/overview-prior-authorization",
                "summary": "Operates major legacy EDI rails alongside UnitedHealth Group's FHIR R4 stack and sells InterQual digital criteria plus Optum Real CRD/DTR/PAS APIs to external MA and commercial plans. Public portal still marks Optum Real PA API as '(coming soon)'.",
                "confirmed_payers": ["UnitedHealthcare (Live Epic CRD)", "External MA/Commercial licensees (undisclosed roster)"],
            },
            {
                "hub_id": "cohere-health",
                "hub_name": "Cohere Health (Cohere Connect + Policy Studio)",
                "hub_type": "Clinical UM Orchestrator",
                "visibility_posture": "Partner-Gated · No Public Base URL",
                "portal_url": "https://www.coherehealth.com/utilization-management/api-based",
                "summary": "Supports Da Vinci CRD, DTR, and PAS across medical services and medical-benefit drugs (15M+ authorizations, 600k+ providers). PAS endpoints are provisioned per health plan with no self-serve public developer URL.",
                "confirmed_payers": ["Partner-provisioned health plans (no public CMS-0057-F roster published)"],
            },
            {
                "hub_id": "ehr-networks",
                "hub_name": "Bilateral EHR Networks (Epic, athenahealth & CMS Early Adopters)",
                "hub_type": "EHR-to-Payer Direct & Hub-Routed",
                "visibility_posture": "Bilateral EHR Coupling",
                "portal_url": "https://www.cms.gov/initiatives/health-technology-ecosystem/overview/early-adopters-all-pledgees/additional-use-case/additional-use-case-electronic-prior-authorization",
                "summary": "Epic confirmed 3 health plans live on real-time FHIR CRD checks (UnitedHealthcare, CVS Health/Aetna, Network Health) across 4 health systems in Aug 2026 (+16 unnamed plans in testing). athenahealth + Availity launched nationwide FHIR CRD/DTR/PAS with Humana across 180k clinicians in Nov 2026.",
                "confirmed_payers": ["UnitedHealthcare (Epic CRD)", "CVS Health / Aetna (Epic CRD)", "Network Health (Epic CRD)", "Humana (athenahealth / Availity)"],
            },
            {
                "hub_id": "waystar",
                "hub_name": "Waystar (Authorization Manager)",
                "hub_type": "Hospital & Health System RCM Clearinghouse",
                "visibility_posture": "Legacy EDI 278 / Portal · No Public FHIR List",
                "portal_url": "https://www.waystar.com/our-platform/financial-clearance/authorizations/",
                "summary": "Handles ~70M authorization transactions per year across hospitals and specialty practices via EDI X12 278 and portal automation. Publishes an EDI payer list, with no public CMS-0057-F FHIR PAS payer matrix yet.",
                "confirmed_payers": ["Broad EDI 278 / portal payer network (no public CMS-0057-F FHIR roster)"],
            },
            {
                "hub_id": "experian-health",
                "hub_name": "Experian Health (Authorizations)",
                "hub_type": "Hospital & Epic Financial Clearance Clearinghouse",
                "visibility_posture": "Legacy EDI 278 / RPA · No Public FHIR List",
                "portal_url": "https://www.experian.com/healthcare/products/authorizations",
                "summary": "Widely deployed inside hospital and Epic registration workflows for automated coverage discovery and prior auth submission via X12 278 and portal rails. Does not publish an open CMS-0057-F FHIR payer list.",
                "confirmed_payers": ["Hospital / Epic clearinghouse network (no public CMS-0057-F FHIR roster)"],
            },
            {
                "hub_id": "covermymeds-medical",
                "hub_name": "CoverMyMeds Medical Benefit Prior Auth (McKesson)",
                "hub_type": "Medical & Pharmacy ePA Network",
                "visibility_posture": "Partner-Gated · Medical FHIR SaaS",
                "portal_url": "https://www.covermymeds.health/who-we-serve/payers-and-pbms/health-plan-medical-prior-authorization",
                "summary": "Expanding from NCPDP SCRIPT pharmacy ePA into CMS-0057-F FHIR medical-benefit prior authorization for health plans and PBMs. No public medical FHIR participating-payer roster is published.",
                "confirmed_payers": ["Contracted health plans and PBMs (undisclosed public roster)"],
            },
            {
                "hub_id": "trizetto-ssi-inovalon",
                "hub_name": "Cognizant TriZetto, The SSI Group & Inovalon",
                "hub_type": "EDI Clearinghouses & Payer Core Admin Stacks",
                "visibility_posture": "Legacy EDI 278 Lists · Payer Stack Vendors",
                "portal_url": "https://thessigroup.com/cms-0057-f-requirements/",
                "summary": "Major provider clearinghouses publishing legacy EDI payer directories (837/270/278), not public FHIR PAS lists. Cognizant TriZetto (Facets/QNXT) and SSI also supply payer-side Da Vinci CMS-0057-F API modules to regional MCOs and Blues.",
                "confirmed_payers": ["Legacy EDI 278 payer lists (not scored as live FHIR CMS-0057-F)"],
            },
            {
                "hub_id": "rhyme-fhir-gateways",
                "hub_name": "Rhyme, 1upHealth (1up Gateway), Opala & MCG / InterQual",
                "hub_type": "ePA Networks, FHIR Gateways & DTR Criteria Engines",
                "visibility_posture": "Partner-Gated Gateways & Clinical Rules",
                "portal_url": "https://1up.health/solutions/cms-0057-f/",
                "summary": "Rhyme embeds touchless medical ePA in EHRs; 1upHealth and Opala (HealthSynq) connect Blues and regional plans (such as McLaren) to CMS-0057-F and BCBSA Hub APIs; MCG Health and InterQual supply the underlying clinical criteria digitized into Da Vinci DTR.",
                "confirmed_payers": ["Regional MCOs & Blues (e.g., McLaren on 1upHealth; partner-provisioned)"],
            },
        ],
        "cms_early_adopter_cohort": {
            "source_url": "https://www.cms.gov/initiatives/health-technology-ecosystem/overview/early-adopters-all-pledgees/additional-use-case/additional-use-case-electronic-prior-authorization",
            "payers": [
                {"payer_id": "uhc-optum", "name": "UnitedHealthcare", "ehr_live": "Epic CRD Live (Aug 2026)"},
                {"payer_id": "aetna", "name": "CVS Health / Aetna", "ehr_live": "Epic CRD Live (Aug 2026)"},
                {"payer_id": "humana", "name": "Humana", "ehr_live": "athenahealth / Availity Live (Nov 2026)"},
                {"payer_id": "elevance-anthem", "name": "Elevance Health (Anthem)", "ehr_live": None},
                {"payer_id": None, "name": "Cigna Healthcare (Commercial-only in 2027)", "ehr_live": None},
                {"payer_id": "highmark", "name": "Highmark Health", "ehr_live": None},
                {"payer_id": "blue-shield-ca", "name": "Blue Shield of California", "ehr_live": None},
                {"payer_id": "horizon-bcbsnj", "name": "Horizon BCBS of New Jersey", "ehr_live": None},
                {"payer_id": "regence", "name": "Cambia Health Solutions (Regence)", "ehr_live": None},
                {"payer_id": None, "name": "SummaCare", "ehr_live": None},
            ],
            "ehr_vendors": [
                "Epic", "athenahealth", "eClinicalWorks", "MEDITECH",
                "Modernizing Medicine", "Oracle Health", "TruBridge",
            ],
        },
    }

    out_path = RAW_HUBS_DIR / "intermediary_hubs_snapshot.json"
    write_artifact_with_meta(
        out_path,
        (json.dumps(snapshot, indent=2) + "\n").encode("utf-8"),
        source_url=f"{AVAILITY_PAYER_LIST_URL} + {ONYX_SAFHIR_PROVIDERS_URL}",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes="Normalized multi-hub CMS-0057-F intermediary gateway snapshot (Availity + OnyxOS/Safhir)",
    )
    print(
        f"[hubs] Availity scraped: {availity['summary']['total_listed_payers']} payers "
        f"({availity['summary']['prior_auth_count']} Prior Auth, "
        f"{availity['summary']['provider_access_count']} Provider Access, "
        f"{availity['summary']['payer_to_payer_count']} P2P) · Guide v{availity['companion_guide_version']} · "
        f"Prod IP: {availity['production_ip_status']}"
    )
    print(
        f"[hubs] OnyxOS/Safhir scraped: {onyx_safhir['summary']['total_listed_payers']} prod active orgs "
        f"({onyx_safhir['summary']['prior_auth_count']} ePA, "
        f"{onyx_safhir['summary']['matched_deep_audited_epa']} deep-audited ePA, "
        f"{onyx_safhir['summary']['matched_medicaid_ffs_epa']} Medicaid FFS ePA)"
    )
    return snapshot


if __name__ == "__main__":
    ingest_all_hubs()
