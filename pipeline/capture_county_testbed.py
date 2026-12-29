"""Bounded 2-county paginated FHIR Plan-Net bundle capture across all open testbed payers."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from pipeline.common import (
    RAW_COUNTIES_DIR,
    USER_AGENT,
    PayerConfig,
    canonicalize_address,
    is_safe_public_http_url,
    load_counties,
    load_payers,
    normalize_phone_e164,
    normalize_specialty_group,
    utc_now_iso,
    valid_npi,
    write_artifact_with_meta,
)

# Safety caps per ZIP to avoid runaway loops on misconfigured servers while capturing complete real slices
MAX_PAGES_PER_ZIP = 25
MAX_LOCATIONS_PER_ZIP_PER_LOC = 180
MAX_PRACTITIONER_LOOKUPS_PER_PAIR = 900


def _ref_to_id(ref: str | None) -> str | None:
    if not ref:
        return None
    s = ref.strip()
    if "/" in s:
        return s.rsplit("/", 1)[-1].split("?")[0]
    return s


def _extract_npi_from_resource(res: dict[str, Any] | None) -> str | None:
    if not res:
        return None
    for ident in res.get("identifier") or []:
        sys_uri = str(ident.get("system") or "").lower()
        val = str(ident.get("value") or "").strip()
        if "us-npi" in sys_uri or "npi" in sys_uri:
            v = valid_npi(val)
            if v:
                return v
    # Secondary scan: 10-digit Luhn-valid identifier when system omitted
    for ident in res.get("identifier") or []:
        val = str(ident.get("value") or "").strip()
        if re.fullmatch(r"\d{10}", val):
            v = valid_npi(val)
            if v:
                return v
    return None


def _extract_name(prac: dict[str, Any] | None, role: dict[str, Any]) -> str:
    if prac:
        for nm in prac.get("name") or []:
            if nm.get("text"):
                return str(nm["text"]).strip()
            parts = list(nm.get("given") or []) + ([nm["family"]] if nm.get("family") else [])
            if parts:
                return " ".join(str(p).strip() for p in parts if p).strip()
    disp = (role.get("practitioner") or {}).get("display")
    return str(disp).strip() if disp else ""


def _extract_phone(loc: dict[str, Any] | None, role: dict[str, Any]) -> str | None:
    for src in (loc, role):
        if not src:
            continue
        for tp in src.get("telecom") or []:
            if str(tp.get("system") or "").lower() == "phone" and tp.get("value"):
                return str(tp["value"]).strip()
    return None


def _extract_specialty(role: dict[str, Any]) -> tuple[str | None, str | None, str]:
    code = None
    display = None
    for spec in role.get("specialty") or []:
        for coding in spec.get("coding") or []:
            c = str(coding.get("code") or "").strip()
            d = str(coding.get("display") or "").strip()
            if c and c.upper() not in ("UNK", "NI", "OTH", "NA"):
                code = c
            if d and not display:
                display = d
        if spec.get("text") and not display:
            display = str(spec["text"]).strip()
        if code or display:
            break
    group = normalize_specialty_group(code, display)
    return code, display, group


def _extract_accepting_new_patients(role: dict[str, Any]) -> bool | None:
    for ext in role.get("extension") or []:
        url = str(ext.get("url") or "").lower()
        if "newpatients" in url or "acceptingpatients" in url:
            if "valueBoolean" in ext:
                return bool(ext["valueBoolean"])
            for sub in ext.get("extension") or []:
                if "acceptingpatients" in str(sub.get("url") or "").lower():
                    vcc = sub.get("valueCodeableConcept") or {}
                    codes = [str(c.get("code") or "").lower() for c in (vcc.get("coding") or [])]
                    if any("newpt" in c or c in ("true", "yes", "y", "accepting") for c in codes):
                        return True
                    if any("no-newpt" in c or c in ("false", "no", "n", "not-accepting") for c in codes):
                        return False
    return None


def _extract_address(loc: dict[str, Any] | None) -> tuple[str, str, str, str, str]:
    if not loc:
        return "", "", "", "", ""
    addr = loc.get("address") or {}
    lines = [str(x).strip() for x in (addr.get("line") or []) if x]
    l1 = lines[0] if len(lines) >= 1 else ""
    l2 = " ".join(lines[1:]) if len(lines) >= 2 else ""
    city = str(addr.get("city") or "").strip()
    state = str(addr.get("state") or "").strip()
    postal = str(addr.get("postalCode") or "").strip()
    return l1, l2, city, state, postal


async def _get_json(
    client: httpx.AsyncClient,
    url: str,
    payer: PayerConfig,
    telemetry: dict[str, Any],
) -> dict[str, Any] | None:
    if not is_safe_public_http_url(url, allow_http=True):
        telemetry["http_errors"] += 1
        return None
    headers = {"Accept": f"{payer.accept_header}, application/json;q=0.9"}
    redirect_statuses = {301, 302, 303, 307, 308}
    for attempt in range(3):
        await asyncio.sleep(payer.pause_ms / 1000.0)
        telemetry["requests_made"] += 1
        try:
            current_url = url
            resp: httpx.Response | None = None
            blocked = False
            for hop in range(6):
                resp = await client.get(current_url, headers=headers, follow_redirects=False)
                if resp.status_code in redirect_statuses and resp.headers.get("location"):
                    if hop >= 5:
                        blocked = True
                        break
                    next_url = urljoin(str(resp.url), resp.headers["location"].strip())
                    if not is_safe_public_http_url(next_url, allow_http=True):
                        blocked = True
                        break
                    current_url = next_url
                    continue
                break
            if blocked or resp is None or not is_safe_public_http_url(str(resp.url), allow_http=True):
                telemetry["http_errors"] += 1
                return None
            if resp.status_code in (429, 502, 503, 504):
                telemetry["retries"] += 1
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code not in (200, 206):
                telemetry["http_errors"] += 1
                return None
            return resp.json()
        except Exception:
            telemetry["retries"] += 1
            await asyncio.sleep(1.0 * (attempt + 1))
    telemetry["http_errors"] += 1
    return None


async def _paginate_bundle(
    client: httpx.AsyncClient,
    start_url: str,
    payer: PayerConfig,
    telemetry: dict[str, Any],
    max_pages: int = MAX_PAGES_PER_ZIP,
) -> list[dict[str, Any]]:
    resources: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    url: str | None = start_url
    pages = 0
    while url and pages < max_pages:
        if url in seen_urls:
            telemetry["pagination_loops_guarded"] += 1
            break
        seen_urls.add(url)
        bjson = await _get_json(client, url, payer, telemetry)
        if not bjson or bjson.get("resourceType") != "Bundle":
            break
        pages += 1
        telemetry["pages_fetched"] += 1
        entries = bjson.get("entry") or []
        for e in entries:
            res = e.get("resource")
            if isinstance(res, dict) and res.get("resourceType"):
                resources.append(res)
        next_url = None
        for lk in bjson.get("link") or []:
            if lk.get("relation") == "next" and lk.get("url"):
                next_url = urljoin(url, str(lk["url"]))
                break
        if not entries or not next_url:
            break
        url = next_url
    return resources


async def capture_payer_for_county(
    client: httpx.AsyncClient,
    payer: PayerConfig,
    county: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t0 = time.monotonic()
    base = (payer.plannet_base_url or "").rstrip("/")
    zips: list[str] = county["zips"]
    zip_set = set(zips)

    telemetry: dict[str, Any] = {
        "county_id": county["county_id"],
        "county_name": county["county_name"],
        "fips": county["fips"],
        "payer_id": payer.payer_id,
        "payer_name": payer.display_name,
        "strategy": payer.query_strategy,
        "zips_queried": zips,
        "requests_made": 0,
        "pages_fetched": 0,
        "retries": 0,
        "http_errors": 0,
        "pagination_loops_guarded": 0,
        "locations_fetched": 0,
        "roles_fetched": 0,
        "practitioners_resolved": 0,
        "rows_emitted": 0,
        "rows_with_valid_npi": 0,
        "rows_zip_mismatch_filtered": 0,
        "elapsed_sec": 0.0,
    }

    locations_by_id: dict[str, dict[str, Any]] = {}
    roles_by_id: dict[str, dict[str, Any]] = {}
    practitioners_by_id: dict[str, dict[str, Any]] = {}

    if payer.query_strategy == "chain":
        for z in zips:
            inc = "&_include=PractitionerRole:location&_include=PractitionerRole:practitioner" if payer.supports_include else ""
            url = f"{base}/PractitionerRole?location.address-postalcode={z}{inc}&_count={payer.page_size}"
            res_list = await _paginate_bundle(client, url, payer, telemetry, max_pages=15)
            for res in res_list:
                rt = res.get("resourceType")
                rid = str(res.get("id") or "")
                if not rid:
                    continue
                if rt == "Location":
                    locations_by_id[rid] = res
                elif rt == "PractitionerRole":
                    roles_by_id[rid] = res
                elif rt == "Practitioner":
                    practitioners_by_id[rid] = res

    elif payer.query_strategy == "revinclude":
        for z in zips:
            url = f"{base}/Location?address-postalcode={z}&_revinclude=PractitionerRole:location&_count={payer.page_size}"
            res_list = await _paginate_bundle(client, url, payer, telemetry, max_pages=12)
            for res in res_list:
                rt = res.get("resourceType")
                rid = str(res.get("id") or "")
                if not rid:
                    continue
                if rt == "Location":
                    locations_by_id[rid] = res
                elif rt == "PractitionerRole":
                    roles_by_id[rid] = res
                elif rt == "Practitioner":
                    practitioners_by_id[rid] = res

    elif payer.query_strategy == "per-location":
        for z in zips:
            url = f"{base}/Location?address-postalcode={z}&_count={payer.page_size}"
            loc_pages = 3 if payer.payer_id == "centene" else 8
            res_list = await _paginate_bundle(client, url, payer, telemetry, max_pages=loc_pages)
            zip_locs: list[dict[str, Any]] = []
            for res in res_list:
                if res.get("resourceType") != "Location" or not res.get("id"):
                    continue
                # Verify location actually matches target ZIP before spending PractitionerRole queries
                _, _, _, _, lp = _extract_address(res)
                lzip = re.sub(r"\D+", "", lp)[:5]
                if lzip and lzip not in zip_set:
                    telemetry["rows_zip_mismatch_filtered"] += 1
                    continue
                lid = str(res["id"])
                if lid not in locations_by_id:
                    locations_by_id[lid] = res
                    zip_locs.append(res)

            # Query PractitionerRole per Location concurrently (bounded semaphore=4 to avoid 403/429)
            loc_sem = asyncio.Semaphore(3 if payer.payer_id == "molina" else 5)

            async def _fetch_roles_for_loc(loc_obj: dict[str, Any]) -> None:
                lid = str(loc_obj["id"])
                lref = lid if payer.bare_location_ids else f"Location/{lid}"
                rurl = f"{base}/PractitionerRole?location={lref}&_count={payer.page_size}"
                async with loc_sem:
                    rlist = await _paginate_bundle(client, rurl, payer, telemetry, max_pages=3)
                for res in rlist:
                    rt = res.get("resourceType")
                    rid = str(res.get("id") or "")
                    if not rid:
                        continue
                    if rt == "PractitionerRole":
                        roles_by_id[rid] = res
                    elif rt == "Practitioner":
                        practitioners_by_id[rid] = res

            await asyncio.gather(*[_fetch_roles_for_loc(lo) for lo in zip_locs[:MAX_LOCATIONS_PER_ZIP_PER_LOC]])

    telemetry["locations_fetched"] = len(locations_by_id)
    telemetry["roles_fetched"] = len(roles_by_id)

    # Resolve any missing Practitioner resources referenced by PractitionerRoles
    missing_prac_refs: list[tuple[str, str]] = []
    seen_pids: set[str] = set()
    for role in roles_by_id.values():
        if _extract_npi_from_resource(role):
            continue
        pref = (role.get("practitioner") or {}).get("reference")
        pid = _ref_to_id(pref)
        if pid and pid not in practitioners_by_id and pid not in seen_pids:
            seen_pids.add(pid)
            fetch_url = pref if (pref and pref.startswith("http")) else f"{base}/Practitioner/{pid}"
            missing_prac_refs.append((pid, fetch_url))

    if missing_prac_refs:
        prac_sem = asyncio.Semaphore(4 if payer.payer_id == "molina" else 8)

        async def _fetch_prac(pid: str, purl: str) -> None:
            async with prac_sem:
                pobj = await _get_json(client, purl, payer, telemetry)
            if isinstance(pobj, dict) and pobj.get("resourceType") == "Practitioner":
                practitioners_by_id[pid] = pobj

        await asyncio.gather(
            *[_fetch_prac(pid, purl) for pid, purl in missing_prac_refs[:MAX_PRACTITIONER_LOOKUPS_PER_PAIR]]
        )

    telemetry["practitioners_resolved"] = len(practitioners_by_id)

    # Flatten into normalized directory listing rows
    emitted: list[dict[str, Any]] = []
    for rid, role in roles_by_id.items():
        pref = (role.get("practitioner") or {}).get("reference")
        pid = _ref_to_id(pref)
        prac = practitioners_by_id.get(pid) if pid else None

        npi = _extract_npi_from_resource(prac) or _extract_npi_from_resource(role)
        if not npi:
            # Also check PractitionerRole.practitioner.identifier
            npi = _extract_npi_from_resource(role.get("practitioner"))

        spec_code, spec_display, spec_group = _extract_specialty(role)
        accepting = _extract_accepting_new_patients(role)
        prac_name = _extract_name(prac, role)

        loc_refs = role.get("location") or []
        if not loc_refs:
            continue

        for lref_obj in loc_refs:
            lid = _ref_to_id(lref_obj.get("reference"))
            loc = locations_by_id.get(lid) if lid else None
            if not loc:
                continue
            l1, l2, city, state, postal = _extract_address(loc)
            norm_addr = canonicalize_address(l1, l2, city, state, postal)
            if norm_addr.zip5 and norm_addr.zip5 not in zip_set:
                telemetry["rows_zip_mismatch_filtered"] += 1
                continue
            raw_phone = _extract_phone(loc, role)
            phone_e164 = normalize_phone_e164(raw_phone)

            row = {
                "county_id": county["county_id"],
                "county_name": county["county_name"],
                "fips": county["fips"],
                "payer_id": payer.payer_id,
                "payer_name": payer.display_name,
                "role_id": rid,
                "practitioner_id": pid,
                "location_id": lid,
                "npi": npi,
                "provider_name": prac_name,
                "specialty_code": spec_code,
                "specialty_display": spec_display,
                "specialty_group": spec_group,
                "raw_street": f"{l1} {l2}".strip(),
                "street_core_norm": norm_addr.street_core_norm,
                "full_street_norm": norm_addr.full_street_norm,
                "city_norm": norm_addr.city_norm,
                "state_norm": norm_addr.state_norm or "FL",
                "zip5": norm_addr.zip5,
                "address_key": norm_addr.canonical_key,
                "raw_phone": raw_phone,
                "phone_e164": phone_e164,
                "accepting_new_patients": accepting,
                "active_flag": role.get("active"),
                "captured_at_utc": utc_now_iso(),
            }
            emitted.append(row)
            if npi:
                telemetry["rows_with_valid_npi"] += 1

    telemetry["rows_emitted"] = len(emitted)
    telemetry["elapsed_sec"] = round(time.monotonic() - t0, 2)

    # Save immutable JSONL + SHA-256 provenance sidecar
    out_path = RAW_COUNTIES_DIR / f"{county['county_id']}__{payer.payer_id}.jsonl"
    payload = ("\n".join(json.dumps(r) for r in emitted) + ("\n" if emitted else "")).encode("utf-8")
    meta = write_artifact_with_meta(
        out_path,
        payload,
        source_url=f"{base} (ZIPs: {','.join(zips)})",
        http_status=200,
        latency_ms=int(telemetry["elapsed_sec"] * 1000),
        content_type="application/x-ndjson",
        notes=f"{county['county_name']} x {payer.display_name}: {len(emitted)} listings ({telemetry['rows_with_valid_npi']} with valid NPI)",
    )
    telemetry["artifact_sha256"] = meta.sha256
    telemetry["artifact_path"] = meta.artifact_path
    return emitted, telemetry


async def run_county_captures() -> list[dict[str, Any]]:
    RAW_COUNTIES_DIR.mkdir(parents=True, exist_ok=True)
    counties_cfg = load_counties()
    payers_by_id = {p.payer_id: p for p in load_payers()}
    timeout = httpx.Timeout(connect=10.0, read=25.0, write=10.0, pool=10.0)

    all_telemetry: list[dict[str, Any]] = []
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for county in counties_cfg["counties"]:
            print(f"\n[county] Capturing {county['county_name']} (FIPS {county['fips']}, ZIPs={county['zips']}) ...")
            tasks = []
            for pid in county["target_payers"]:
                payer = payers_by_id[pid]
                if not payer.plannet_base_url or payer.query_strategy == "none":
                    continue
                tasks.append(capture_payer_for_county(client, payer, county))

            results = await asyncio.gather(*tasks)
            for _, tel in results:
                all_telemetry.append(tel)
                print(
                    f"  {tel['payer_id']:16s} | loc={tel['locations_fetched']:4d} | roles={tel['roles_fetched']:5d} | "
                    f"pracs={tel['practitioners_resolved']:4d} | rows={tel['rows_emitted']:5d} "
                    f"(valid_npi={tel['rows_with_valid_npi']:5d}) | {tel['elapsed_sec']:5.1f}s | err={tel['http_errors']}"
                )

    write_artifact_with_meta(
        RAW_COUNTIES_DIR / "county_capture_telemetry.json",
        (json.dumps(all_telemetry, indent=2) + "\n").encode("utf-8"),
        source_url="config/testbed_counties.json",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes="Bounded 2-county Plan-Net extraction telemetry across all open Florida payers",
    )
    return all_telemetry


def main() -> None:
    asyncio.run(run_county_captures())


if __name__ == "__main__":
    main()
