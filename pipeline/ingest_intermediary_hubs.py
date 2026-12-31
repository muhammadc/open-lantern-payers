"""Automated zero-cost primary-source harvester for CMS-0057-F intermediary hubs (Availity & peer gateways)."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone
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

MIN_AVAILITY_PAYERS = 10
MIN_ONYX_PAYERS = 25
DEFAULT_STALE_DAYS = 14

_ENTITY_RES = load_entity_resolution()

# Declarative alias maps loaded from config/entity_resolution.json
AVAILITY_NAME_TO_PAYER_ID: dict[str, str] = dict(_ENTITY_RES.availity_aliases)
ONYX_NAME_TO_PAYER_ID: dict[str, str] = dict(_ENTITY_RES.onyx_aliases)
ONYX_STATE_TO_FFS_ORG_ID: dict[str, str] = dict(_ENTITY_RES.onyx_ffs_state_aliases)


def _sanitize_gha_notice_text(val: Any) -> str:
    """Neutralize GitHub Actions workflow command injection (newlines, %, C0 controls, and :: prefixes)."""
    s = str(val or "")
    s = s.replace("%", "%25").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"[\x00-\x1f\x7f]", "", s)
    return s.replace("::", ":\u200b:")


def _should_emit_gha_notices(flag: bool | None) -> bool:
    if flag is not None:
        return flag
    return os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"


def _parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _cached_age_days(scraped_at_utc: str | None, now_iso: str) -> float | None:
    scraped_dt = _parse_iso_utc(scraped_at_utc)
    now_dt = _parse_iso_utc(now_iso)
    if scraped_dt is None or now_dt is None:
        return None
    return max(0.0, (now_dt - scraped_dt).total_seconds() / 86400.0)


def _emit_hub_warning(
    message: str,
    *,
    title: str = "Intermediary Hub WAF Fallback",
    emit_github_notices: bool | None = None,
) -> None:
    print(f"[hubs] WARNING: {message}")
    if _should_emit_gha_notices(emit_github_notices):
        safe_title = _sanitize_gha_notice_text(title)
        safe_msg = _sanitize_gha_notice_text(message)
        print(f"::warning title={safe_title}::{safe_msg}")


def _format_exc_reason(exc: BaseException) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        cf_mitigated = exc.response.headers.get("cf-mitigated", "")
        if cf_mitigated:
            return f"HTTP {status} (cf-mitigated: {cf_mitigated}) from {exc.request.url}"
        return f"HTTP {status} from {exc.request.url}"
    return f"{type(exc).__name__}: {str(exc)[:220]}"


def _load_cached_hubs_by_id(snapshot_path: Path) -> dict[str, dict[str, Any]]:
    if not snapshot_path.exists():
        return {}
    try:
        doc = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for h in doc.get("hubs") or []:
        if isinstance(h, dict) and h.get("hub_id"):
            out[str(h["hub_id"])] = h
    return out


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


def _summarize_availity_payers(payers_parsed: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total_listed_payers": len(payers_parsed),
        "prior_auth_count": sum(1 for p in payers_parsed if p.get("prior_auth")),
        "provider_access_count": sum(1 for p in payers_parsed if p.get("provider_access")),
        "payer_to_payer_count": sum(1 for p in payers_parsed if p.get("payer_to_payer")),
        "matched_deep_audited_payers": sum(1 for p in payers_parsed if p.get("matched_payer_id")),
    }


def parse_availity_payer_list_html(html_text: str, known_payers: dict[str, str]) -> dict[str, Any]:
    """Parse and validate Availity CMS-0057-F Payer List HTML prior to writing artifacts."""
    soup = BeautifulSoup(html_text, "html.parser")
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

    if len(payers_parsed) < MIN_AVAILITY_PAYERS:
        raise RuntimeError(
            f"Availity scrape returned unexpectedly few payers ({len(payers_parsed)} < {MIN_AVAILITY_PAYERS}); "
            "aborting to avoid overwriting snapshot with WAF/empty HTML."
        )

    return {
        "as_of_label": as_of_label,
        "go_live_banner": go_live_banner,
        "payers": payers_parsed,
    }


def parse_availity_env_urls_html(html_text: str) -> dict[str, Any]:
    """Parse and validate Availity DaVinci Companion Guide Environment URLs HTML."""
    soup_env = BeautifulSoup(html_text, "html.parser")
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

    if not guide_version and not environments:
        raise RuntimeError(
            "Availity companion guide scrape returned no guide version or environment URLs table; "
            "aborting to avoid overwriting snapshot with WAF/empty HTML."
        )

    return {
        "guide_version": guide_version,
        "environments": environments,
        "prod_url": prod_url,
        "qa_url": qa_url,
        "prod_ip_status": prod_ip_status,
    }


def _has_valid_cached_availity_list(cached: dict[str, Any] | None) -> bool:
    return bool(
        isinstance(cached, dict)
        and isinstance(cached.get("payers"), list)
        and len(cached["payers"]) >= MIN_AVAILITY_PAYERS
    )


def _has_valid_cached_availity_env(cached: dict[str, Any] | None) -> bool:
    return bool(isinstance(cached, dict) and cached.get("companion_guide_version"))


def scrape_availity(
    client: httpx.Client,
    known_payers: dict[str, str],
    *,
    raw_hubs_dir: Path = RAW_HUBS_DIR,
    cached_hub: dict[str, Any] | None = None,
    availity_html_path: Path | None = None,
    availity_env_html_path: Path | None = None,
    strict: bool = False,
    stale_days: int = DEFAULT_STALE_DAYS,
    emit_github_notices: bool | None = None,
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Fetch Availity CMS-0057-F Payer List and DaVinci Companion Guide environment metadata.

    Decouples www.availity.com (Cloudflare-fronted marketing site) from essentials.availity.com
    (DITA companion guide docs), validates parsed content BEFORE touching raw HTML sidecars,
    and falls back cleanly to last-known-good snapshot fields on WAF/HTTP challenge errors.
    """
    ts_now = now_iso or utc_now_iso()
    fallback_reasons: list[str] = []

    # 1. Payer List (www.availity.com or offline --availity-html override)
    if availity_html_path is not None:
        raw_bytes = availity_html_path.read_bytes()
        parsed_list = parse_availity_payer_list_html(raw_bytes.decode("utf-8", errors="replace"), known_payers)
        list_meta = write_artifact_with_meta(
            raw_hubs_dir / "availity_cms_0057_payer_list.html",
            raw_bytes,
            source_url=AVAILITY_PAYER_LIST_URL,
            http_status=200,
            latency_ms=0,
            content_type="text/html; charset=utf-8",
            notes="Offline HTML snapshot of Availity CMS-0057-F Payer List (--availity-html)",
        )
        as_of_label = parsed_list["as_of_label"]
        go_live_banner = parsed_list["go_live_banner"]
        payers_parsed = parsed_list["payers"]
        payer_list_sha256 = list_meta.sha256
        list_scraped_at_utc = ts_now
        list_status = "offline_html"
    else:
        try:
            res_list = fetch_public_url_sync(client, AVAILITY_PAYER_LIST_URL, allow_http=False)
            parsed_list = parse_availity_payer_list_html(res_list["text"], known_payers)
            list_meta = write_artifact_with_meta(
                raw_hubs_dir / "availity_cms_0057_payer_list.html",
                res_list["body"],
                source_url=AVAILITY_PAYER_LIST_URL,
                http_status=res_list["status"],
                latency_ms=res_list["latency_ms"],
                content_type=res_list["content_type"],
                notes="Live HTML snapshot of Availity CMS-0057-F Payer List",
            )
            as_of_label = parsed_list["as_of_label"]
            go_live_banner = parsed_list["go_live_banner"]
            payers_parsed = parsed_list["payers"]
            payer_list_sha256 = list_meta.sha256
            list_scraped_at_utc = ts_now
            list_status = "live"
        except Exception as exc:
            if strict or not _has_valid_cached_availity_list(cached_hub):
                raise
            assert cached_hub is not None
            reason = _format_exc_reason(exc)
            fallback_reasons.append(f"payer_list: {reason}")
            list_scraped_at_utc = str(cached_hub.get("scraped_at_utc") or ts_now)
            age_days = _cached_age_days(cached_hub.get("scraped_at_utc"), ts_now)
            stale_note = ""
            warn_title = "Availity Payer List WAF Fallback"
            if age_days is not None and age_days >= stale_days:
                warn_title = f"Availity Payer List Stale Cache (>{stale_days}d)"
                stale_note = (
                    f" [STALE: {age_days:.1f}d old >= {stale_days}d threshold; "
                    "refresh locally or pass --availity-html <saved_page.html>]"
                )
            _emit_hub_warning(
                f"www.availity.com challenge/error ({reason}); preserving cached Availity roster "
                f"from {list_scraped_at_utc} ({len(cached_hub['payers'])} payers).{stale_note}",
                title=warn_title,
                emit_github_notices=emit_github_notices,
            )
            as_of_label = cached_hub.get("as_of_label")
            go_live_banner = cached_hub.get("go_live_banner") or "Rolling H1 2027 go-lives"
            payer_list_sha256 = cached_hub.get("payer_list_sha256")
            payers_parsed = []
            for p in cached_hub["payers"]:
                raw_name = str(p.get("raw_payer_name") or "")
                matched_id = _match_payer_id(raw_name, known_payers) or p.get("matched_payer_id")
                payers_parsed.append(
                    {
                        "raw_payer_name": raw_name,
                        "matched_payer_id": matched_id,
                        "payer_to_payer": bool(p.get("payer_to_payer")),
                        "provider_access": bool(p.get("provider_access")),
                        "prior_auth": bool(p.get("prior_auth")),
                    }
                )
            list_status = "cached_waf_fallback"

    # 2. Companion Guide Environment URLs (essentials.availity.com — fetched independently)
    if availity_env_html_path is not None:
        raw_env_bytes = availity_env_html_path.read_bytes()
        parsed_env = parse_availity_env_urls_html(raw_env_bytes.decode("utf-8", errors="replace"))
        env_meta = write_artifact_with_meta(
            raw_hubs_dir / "availity_companion_guide_env_urls.html",
            raw_env_bytes,
            source_url=AVAILITY_ENV_URLS_PAGE,
            http_status=200,
            latency_ms=0,
            content_type="text/html; charset=utf-8",
            notes="Offline HTML snapshot of Availity DaVinci Companion Guide Environment URLs (--availity-env-html)",
        )
        guide_version = parsed_env["guide_version"] or (cached_hub or {}).get("companion_guide_version")
        environments = parsed_env["environments"]
        prod_url = parsed_env["prod_url"]
        qa_url = parsed_env["qa_url"]
        prod_ip_status = parsed_env["prod_ip_status"]
        env_urls_sha256 = env_meta.sha256
        env_scraped_at_utc = ts_now
        env_status = "offline_html"
    else:
        try:
            res_env = fetch_public_url_sync(client, AVAILITY_ENV_URLS_PAGE, allow_http=False)
            parsed_env = parse_availity_env_urls_html(res_env["text"])
            env_meta = write_artifact_with_meta(
                raw_hubs_dir / "availity_companion_guide_env_urls.html",
                res_env["body"],
                source_url=AVAILITY_ENV_URLS_PAGE,
                http_status=res_env["status"],
                latency_ms=res_env["latency_ms"],
                content_type=res_env["content_type"],
                notes="Live HTML snapshot of Availity DaVinci Prior Authorization Companion Guide Environment URLs",
            )
            guide_version = parsed_env["guide_version"] or (cached_hub or {}).get("companion_guide_version")
            environments = parsed_env["environments"]
            prod_url = parsed_env["prod_url"]
            qa_url = parsed_env["qa_url"]
            prod_ip_status = parsed_env["prod_ip_status"]
            env_urls_sha256 = env_meta.sha256
            env_scraped_at_utc = ts_now
            env_status = "live"
        except Exception as exc:
            if strict or not _has_valid_cached_availity_env(cached_hub):
                raise
            assert cached_hub is not None
            reason = _format_exc_reason(exc)
            fallback_reasons.append(f"env_urls: {reason}")
            env_scraped_at_utc = str(
                cached_hub.get("env_urls_scraped_at_utc") or cached_hub.get("scraped_at_utc") or ts_now
            )
            _emit_hub_warning(
                f"essentials.availity.com error ({reason}); preserving cached companion guide metadata "
                f"(v{cached_hub.get('companion_guide_version')}) from {env_scraped_at_utc}.",
                title="Availity Companion Guide Fallback",
                emit_github_notices=emit_github_notices,
            )
            guide_version = cached_hub.get("companion_guide_version")
            environments = list(cached_hub.get("environments") or [])
            prod_url = str(cached_hub.get("production_gateway_url") or "https://api.availity.com")
            qa_url = str(cached_hub.get("qa_gateway_url") or "https://qua.api.availity.com")
            prod_ip_status = str(cached_hub.get("production_ip_status") or "To be determined")
            env_urls_sha256 = cached_hub.get("env_urls_sha256")
            env_status = "cached_waf_fallback"

    if list_status == "cached_waf_fallback":
        overall_status = "cached_waf_fallback"
    elif env_status == "cached_waf_fallback":
        overall_status = "partial_env_cached"
    elif "offline_html" in (list_status, env_status):
        overall_status = "offline_html"
    else:
        overall_status = "live"

    result: dict[str, Any] = {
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
        "scraped_at_utc": list_scraped_at_utc,
        "env_urls_scraped_at_utc": env_scraped_at_utc,
        "fetch_status": overall_status,
        "env_urls_fetch_status": env_status,
        "payer_list_sha256": payer_list_sha256,
        "env_urls_sha256": env_urls_sha256,
        "environments": environments,
        "summary": _summarize_availity_payers(payers_parsed),
        "payers": payers_parsed,
    }
    if fallback_reasons:
        result["last_attempt_at_utc"] = ts_now
        result["fallback_reason"] = "; ".join(fallback_reasons)
    return result


def _summarize_onyx_payers(payers_parsed: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total_listed_payers": len(payers_parsed),
        "prior_auth_count": sum(1 for p in payers_parsed if p.get("prior_auth")),
        "um_vendor_count": sum(1 for p in payers_parsed if p.get("um_vendor")),
        "provider_access_count": sum(1 for p in payers_parsed if p.get("provider_access")),
        "payer_to_payer_count": sum(1 for p in payers_parsed if p.get("payer_to_payer")),
        "matched_deep_audited_payers": len({p["matched_payer_id"] for p in payers_parsed if p.get("matched_payer_id")}),
        "matched_deep_audited_epa": len(
            {p["matched_payer_id"] for p in payers_parsed if p.get("matched_payer_id") and p.get("prior_auth")}
        ),
        "matched_medicaid_ffs_epa": len(
            {p["matched_org_id"] for p in payers_parsed if p.get("matched_org_id") and p.get("prior_auth")}
        ),
    }


def parse_onyx_safhir_html(html_text: str, known_payers: dict[str, str]) -> list[dict[str, Any]]:
    """Parse and validate OnyxOS / Safhir Data Providers HTML prior to writing artifacts."""
    soup = BeautifulSoup(html_text, "html.parser")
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

    if len(payers_parsed) < MIN_ONYX_PAYERS:
        raise RuntimeError(
            f"OnyxOS/Safhir scrape returned unexpectedly few active orgs ({len(payers_parsed)} < {MIN_ONYX_PAYERS}); "
            "aborting to avoid overwriting snapshot with WAF/empty HTML."
        )

    payers_parsed.sort(key=lambda x: (0 if x["prior_auth"] else 1, x["raw_payer_name"].lower()))
    return payers_parsed


def _has_valid_cached_onyx(cached: dict[str, Any] | None) -> bool:
    return bool(
        isinstance(cached, dict)
        and isinstance(cached.get("payers"), list)
        and len(cached["payers"]) >= MIN_ONYX_PAYERS
    )


def scrape_onyx_safhir(
    client: httpx.Client,
    known_payers: dict[str, str],
    *,
    raw_hubs_dir: Path = RAW_HUBS_DIR,
    cached_hub: dict[str, Any] | None = None,
    onyx_html_path: Path | None = None,
    strict: bool = False,
    stale_days: int = DEFAULT_STALE_DAYS,
    emit_github_notices: bool | None = None,
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Fetch OnyxOS / Safhir live Data Providers directory and parse production active CMS-0057-F APIs."""
    ts_now = now_iso or utc_now_iso()
    fallback_reason: str | None = None

    if onyx_html_path is not None:
        raw_bytes = onyx_html_path.read_bytes()
        payers_parsed = parse_onyx_safhir_html(raw_bytes.decode("utf-8", errors="replace"), known_payers)
        meta = write_artifact_with_meta(
            raw_hubs_dir / "onyx_safhir_data_providers.html",
            raw_bytes,
            source_url=ONYX_SAFHIR_PROVIDERS_URL,
            http_status=200,
            latency_ms=0,
            content_type="text/html; charset=utf-8",
            notes="Offline HTML snapshot of OnyxOS / Safhir public Data Providers roster (--onyx-html).",
        )
        scraped_at_utc = ts_now
        payer_list_sha256 = meta.sha256
        fetch_status = "offline_html"
    else:
        try:
            res = fetch_public_url_sync(client, ONYX_SAFHIR_PROVIDERS_URL, allow_http=False)
            payers_parsed = parse_onyx_safhir_html(res["text"], known_payers)
            meta = write_artifact_with_meta(
                raw_hubs_dir / "onyx_safhir_data_providers.html",
                res["body"],
                source_url=ONYX_SAFHIR_PROVIDERS_URL,
                http_status=res["status"],
                latency_ms=res["latency_ms"],
                content_type=res["content_type"],
                notes="Live scrape of OnyxOS / Safhir public Data Providers roster (CMS-0057-F PAA/P2P/PVA/ePA/UMV).",
            )
            scraped_at_utc = ts_now
            payer_list_sha256 = meta.sha256
            fetch_status = "live"
        except Exception as exc:
            if strict or not _has_valid_cached_onyx(cached_hub):
                raise
            assert cached_hub is not None
            fallback_reason = _format_exc_reason(exc)
            scraped_at_utc = str(cached_hub.get("scraped_at_utc") or ts_now)
            age_days = _cached_age_days(cached_hub.get("scraped_at_utc"), ts_now)
            stale_note = ""
            warn_title = "OnyxOS/Safhir WAF Fallback"
            if age_days is not None and age_days >= stale_days:
                warn_title = f"OnyxOS/Safhir Stale Cache (>{stale_days}d)"
                stale_note = (
                    f" [STALE: {age_days:.1f}d old >= {stale_days}d threshold; "
                    "refresh locally or pass --onyx-html <saved_page.html>]"
                )
            _emit_hub_warning(
                f"developer.safhir.io challenge/error ({fallback_reason}); preserving cached OnyxOS/Safhir roster "
                f"from {scraped_at_utc} ({len(cached_hub['payers'])} orgs).{stale_note}",
                title=warn_title,
                emit_github_notices=emit_github_notices,
            )
            payer_list_sha256 = cached_hub.get("payer_list_sha256")
            payers_parsed = []
            for p in cached_hub["payers"]:
                raw_name = str(p.get("raw_payer_name") or "")
                norm = _norm_name(raw_name)
                matched_pid = ONYX_NAME_TO_PAYER_ID.get(norm) or p.get("matched_payer_id")
                matched_ffs_org = ONYX_STATE_TO_FFS_ORG_ID.get(norm) or p.get("matched_org_id")
                payers_parsed.append(
                    {
                        "raw_payer_name": raw_name,
                        "matched_payer_id": matched_pid,
                        "matched_display_name": known_payers.get(matched_pid) if matched_pid else None,
                        "matched_org_id": matched_ffs_org,
                        "prior_auth": bool(p.get("prior_auth")),
                        "um_vendor": bool(p.get("um_vendor")),
                        "provider_access": bool(p.get("provider_access")),
                        "payer_to_payer": bool(p.get("payer_to_payer")),
                        "patient_access": bool(p.get("patient_access")),
                    }
                )
            payers_parsed.sort(key=lambda x: (0 if x["prior_auth"] else 1, x["raw_payer_name"].lower()))
            fetch_status = "cached_waf_fallback"

    result: dict[str, Any] = {
        "hub_id": "onyx-safhir",
        "hub_name": "OnyxOS / Safhir Registration Portal (Onyx Technology)",
        "hub_type": "Multi-Payer & State Medicaid FHIR API Platform",
        "visibility_posture": "Open Public Data-Providers Roster (OAuth 2.0 / JWKS Onboarding)",
        "scraped_at_utc": scraped_at_utc,
        "fetch_status": fetch_status,
        "payer_list_url": ONYX_SAFHIR_PROVIDERS_URL,
        "portal_url": ONYX_SAFHIR_PORTAL_URL,
        "docs_url": ONYX_SAFHIR_DOCS_URL,
        "production_gateway_url": "https://developer.safhir.io/portal/",
        "go_live_banner": (
            "Live production active organizations listed on OnyxOS / Safhir (TEST/STG/Sandbox and inactive rows excluded). "
            "Requires OAuth 2.0 / JWKS app registration and per-payer approval."
        ),
        "payer_list_sha256": payer_list_sha256,
        "summary": _summarize_onyx_payers(payers_parsed),
        "payers": payers_parsed,
    }
    if fallback_reason:
        result["last_attempt_at_utc"] = ts_now
        result["fallback_reason"] = fallback_reason
    return result


def ingest_all_hubs(
    *,
    raw_hubs_dir: Path = RAW_HUBS_DIR,
    client: httpx.Client | None = None,
    availity_html_path: Path | None = None,
    availity_env_html_path: Path | None = None,
    onyx_html_path: Path | None = None,
    strict: bool = False,
    stale_days: int = DEFAULT_STALE_DAYS,
    emit_github_notices: bool | None = None,
    now_iso: str | None = None,
) -> dict[str, Any]:
    raw_hubs_dir.mkdir(parents=True, exist_ok=True)
    out_path = raw_hubs_dir / "intermediary_hubs_snapshot.json"
    cached_by_id = _load_cached_hubs_by_id(out_path)
    known_payers = {p.payer_id: p.display_name for p in load_payers()}
    signals_cfg = load_external_signals()
    ts_now = now_iso or utc_now_iso()

    def _run_with_client(c: httpx.Client) -> tuple[dict[str, Any], dict[str, Any]]:
        av = scrape_availity(
            c,
            known_payers,
            raw_hubs_dir=raw_hubs_dir,
            cached_hub=cached_by_id.get("availity"),
            availity_html_path=availity_html_path,
            availity_env_html_path=availity_env_html_path,
            strict=strict,
            stale_days=stale_days,
            emit_github_notices=emit_github_notices,
            now_iso=ts_now,
        )
        ox = scrape_onyx_safhir(
            c,
            known_payers,
            raw_hubs_dir=raw_hubs_dir,
            cached_hub=cached_by_id.get("onyx-safhir"),
            onyx_html_path=onyx_html_path,
            strict=strict,
            stale_days=stale_days,
            emit_github_notices=emit_github_notices,
            now_iso=ts_now,
        )
        return av, ox

    if client is not None:
        availity, onyx_safhir = _run_with_client(client)
    else:
        headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
        with httpx.Client(headers=headers, follow_redirects=True, timeout=25.0) as default_client:
            availity, onyx_safhir = _run_with_client(default_client)

    ea = signals_cfg.cms_early_adopter_cohort
    snapshot = {
        "generated_at_utc": ts_now,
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
        f"[hubs] Availity ({availity.get('fetch_status', 'live')}): "
        f"{availity['summary']['total_listed_payers']} payers "
        f"({availity['summary']['prior_auth_count']} Prior Auth, "
        f"{availity['summary']['provider_access_count']} Provider Access, "
        f"{availity['summary']['payer_to_payer_count']} P2P) · Guide v{availity['companion_guide_version']} · "
        f"Prod IP: {availity['production_ip_status']}"
    )
    print(
        f"[hubs] OnyxOS/Safhir ({onyx_safhir.get('fetch_status', 'live')}): "
        f"{onyx_safhir['summary']['total_listed_payers']} prod active orgs "
        f"({onyx_safhir['summary']['prior_auth_count']} ePA, "
        f"{onyx_safhir['summary']['matched_deep_audited_epa']} deep-audited ePA, "
        f"{onyx_safhir['summary']['matched_medicaid_ffs_epa']} Medicaid FFS ePA)"
    )
    return snapshot


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ingest CMS-0057-F intermediary hub rosters (Availity & OnyxOS/Safhir) with per-hub WAF fallback."
    )
    parser.add_argument(
        "--availity-html",
        type=Path,
        default=None,
        help="Path to a locally saved HTML copy of https://www.availity.com/cms-0057-f-payer-list/",
    )
    parser.add_argument(
        "--availity-env-html",
        type=Path,
        default=None,
        help="Optional path to a locally saved HTML copy of Availity's Companion Guide Environment URLs page.",
    )
    parser.add_argument(
        "--onyx-html",
        type=Path,
        default=None,
        help="Optional path to a locally saved HTML copy of OnyxOS/Safhir's Data Providers page.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail immediately without last-known-good cache fallback if any hub scrape fails.",
    )
    parser.add_argument(
        "--stale-days",
        type=int,
        default=DEFAULT_STALE_DAYS,
        help=f"Warn on cached hub fallback older than this many days (default: {DEFAULT_STALE_DAYS}).",
    )
    parser.add_argument(
        "--emit-github-notices",
        action="store_true",
        help="Emit GitHub Actions ::warning:: annotations when falling back to cached hub data.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    ingest_all_hubs(
        availity_html_path=args.availity_html,
        availity_env_html_path=args.availity_env_html,
        onyx_html_path=args.onyx_html,
        strict=args.strict,
        stale_days=args.stale_days,
        emit_github_notices=True if args.emit_github_notices else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
