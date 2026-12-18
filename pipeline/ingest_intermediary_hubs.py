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
    fetch_public_url_sync,
    load_payers,
    utc_now_iso,
    write_artifact_with_meta,
)
from pipeline.domain import load_entity_resolution, load_external_signals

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

_ENTITY_RES = load_entity_resolution()

# Declarative alias maps loaded from config/entity_resolution.json
AVAILITY_NAME_TO_PAYER_ID: dict[str, str] = dict(_ENTITY_RES.availity_aliases)
ONYX_NAME_TO_PAYER_ID: dict[str, str] = dict(_ENTITY_RES.onyx_aliases)
ONYX_STATE_TO_FFS_ORG_ID: dict[str, str] = dict(_ENTITY_RES.onyx_ffs_state_aliases)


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
    res_list = fetch_public_url_sync(client, AVAILITY_PAYER_LIST_URL, allow_http=False)
    list_meta = write_artifact_with_meta(
        RAW_HUBS_DIR / "availity_cms_0057_payer_list.html",
        res_list["body"],
        source_url=AVAILITY_PAYER_LIST_URL,
        http_status=res_list["status"],
        latency_ms=res_list["latency_ms"],
        content_type=res_list["content_type"],
        notes="Live HTML snapshot of Availity CMS-0057-F Payer List",
    )

    soup = BeautifulSoup(res_list["text"], "html.parser")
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
    res_env = fetch_public_url_sync(client, AVAILITY_ENV_URLS_PAGE, allow_http=False)
    env_meta = write_artifact_with_meta(
        RAW_HUBS_DIR / "availity_companion_guide_env_urls.html",
        res_env["body"],
        source_url=AVAILITY_ENV_URLS_PAGE,
        http_status=res_env["status"],
        latency_ms=res_env["latency_ms"],
        content_type=res_env["content_type"],
        notes="Live HTML snapshot of Availity DaVinci Prior Authorization Companion Guide Environment URLs",
    )

    soup_env = BeautifulSoup(res_env["text"], "html.parser")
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
    res = fetch_public_url_sync(client, ONYX_SAFHIR_PROVIDERS_URL, allow_http=False)
    meta = write_artifact_with_meta(
        RAW_HUBS_DIR / "onyx_safhir_data_providers.html",
        res["body"],
        source_url=ONYX_SAFHIR_PROVIDERS_URL,
        http_status=res["status"],
        latency_ms=res["latency_ms"],
        content_type=res["content_type"],
        notes="Live scrape of OnyxOS / Safhir public Data Providers roster (CMS-0057-F PAA/P2P/PVA/ePA/UMV).",
    )

    soup = BeautifulSoup(res["text"], "html.parser")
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
    signals_cfg = load_external_signals()
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}

    with httpx.Client(headers=headers, follow_redirects=True, timeout=25.0) as client:
        availity = scrape_availity(client, known_payers)
        onyx_safhir = scrape_onyx_safhir(client, known_payers)

    ea = signals_cfg.cms_early_adopter_cohort
    snapshot = {
        "generated_at_utc": utc_now_iso(),
        "hubs": [availity, onyx_safhir],
        "partner_gated_intermediaries": [item.model_dump() for item in signals_cfg.partner_gated_intermediaries],
        "cms_early_adopter_cohort": {
            "source_url": ea.source_url,
            "payers": [
                {"payer_id": p.payer_id, "name": p.name, "ehr_live": p.ehr_live}
                for p in ea.payers
            ],
            "ehr_vendors": list(ea.ehr_vendors),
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
