"""Async FHIR Plan-Net protocol & CMS-4208-F2/CMS-0057-F conformance prober for 24 US health plans."""

from __future__ import annotations

import asyncio
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from pipeline.common import (
    HISTORY_DIR,
    KEY_SEARCH_PARAMS,
    PLANNET_RESOURCES,
    RAW_PLANNET_DIR,
    USER_AGENT,
    PayerConfig,
    is_safe_public_http_url,
    load_payers,
    utc_now_iso,
    write_artifact_with_meta,
)

MAX_PROBE_RESPONSE_BYTES = 5 * 1024 * 1024


def _is_bulk_publish_op(name: str) -> bool:
    low = (name or "").strip().lower()
    return "bulk-publish" in low or "bulk_publish" in low or "bulkpublish" in low


def _extract_ig_versions(instantiates: list[str], profiles: list[str], raw_text: str) -> list[str]:
    versions: set[str] = set()
    joined = " ".join(instantiates + profiles) + " " + raw_text[:40000]
    if re.search(r"davinci-pdex-plan-net[^\s\"']*2\.0", joined, re.I):
        versions.add("Plan-Net 2.0")
    if re.search(r"davinci-pdex-plan-net[^\s\"']*1\.2|STU1\.2", joined, re.I):
        versions.add("Plan-Net 1.2")
    if re.search(r"davinci-pdex-plan-net[^\s\"']*1\.1|STU1\.1", joined, re.I):
        versions.add("Plan-Net 1.1")
    if re.search(r"davinci-pdex-plan-net[^\s\"']*1\.0|STU1(?![.\d])", joined, re.I):
        versions.add("Plan-Net 1.0")
    if not versions and re.search(r"davinci-pdex-plan-net|plannet-", joined, re.I):
        versions.add("Plan-Net (unversioned profile)")
    return sorted(versions)


def _parse_capability_json(data: dict[str, Any], raw_text: str) -> dict[str, Any]:
    rest_entries = data.get("rest") or []
    server_rest = next((r for r in rest_entries if r.get("mode") == "server"), rest_entries[0] if rest_entries else {})
    resources_raw = server_rest.get("resource") or []

    resource_matrix: dict[str, bool] = {r: False for r in PLANNET_RESOURCES}
    search_param_matrix: dict[str, bool] = {p: False for p in KEY_SEARCH_PARAMS}
    declared_profiles: list[str] = []
    all_resource_types: list[str] = []
    bulk_ops: list[str] = []

    for op in server_rest.get("operation") or []:
        name = str(op.get("name", ""))
        if _is_bulk_publish_op(name):
            bulk_ops.append(name)

    for res in resources_raw:
        rtype = res.get("type")
        if rtype:
            all_resource_types.append(rtype)
        if rtype in resource_matrix:
            resource_matrix[rtype] = True
        for p in [res.get("profile")] + list(res.get("supportedProfile") or []):
            if p:
                declared_profiles.append(str(p))
        for sp in res.get("searchParam") or []:
            sp_name = str(sp.get("name", ""))
            if sp_name in search_param_matrix:
                search_param_matrix[sp_name] = True
        if res.get("searchInclude"):
            search_param_matrix["_include"] = True
        for op in res.get("operation") or []:
            name = str(op.get("name", ""))
            if _is_bulk_publish_op(name):
                bulk_ops.append(f"{rtype}/${name}")

    instantiates = [str(x) for x in (data.get("instantiates") or [])]
    ig_versions = _extract_ig_versions(instantiates, declared_profiles, raw_text)
    software = data.get("software") or {}

    return {
        "valid_capability_statement": data.get("resourceType") == "CapabilityStatement",
        "resource_type_returned": data.get("resourceType"),
        "fhir_version": data.get("fhirVersion"),
        "software_name": software.get("name"),
        "software_version": software.get("version"),
        "total_resources_declared": len(set(all_resource_types)),
        "plannet_resources_declared": sum(1 for v in resource_matrix.values() if v),
        "resource_matrix": resource_matrix,
        "search_param_matrix": search_param_matrix,
        "ig_versions": ig_versions,
        "bulk_operations_declared": sorted(set(bulk_ops)),
        "instantiates": instantiates[:10],
    }


def _parse_capability_xml(raw_text: str) -> dict[str, Any]:
    """Minimal XML CapabilityStatement parser for servers that default to application/fhir+xml."""
    resource_matrix = {r: False for r in PLANNET_RESOURCES}
    search_param_matrix = {p: False for p in KEY_SEARCH_PARAMS}
    try:
        root = ET.fromstring(raw_text)
    except Exception:
        return {
            "valid_capability_statement": False,
            "resource_type_returned": "InvalidXML",
            "fhir_version": None,
            "software_name": None,
            "software_version": None,
            "total_resources_declared": 0,
            "plannet_resources_declared": 0,
            "resource_matrix": resource_matrix,
            "search_param_matrix": search_param_matrix,
            "ig_versions": [],
            "bulk_operations_declared": [],
            "instantiates": [],
        }

    def strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1]

    is_cap = strip_ns(root.tag) == "CapabilityStatement"
    fhir_ver = None
    sw_name = None
    sw_ver = None
    all_rtypes: set[str] = set()
    instantiates: list[str] = []
    profiles: list[str] = []

    for elem in root.iter():
        t = strip_ns(elem.tag)
        val = elem.attrib.get("value")
        if t == "fhirVersion" and val and not fhir_ver:
            fhir_ver = val
        elif t == "instantiates" and val:
            instantiates.append(val)
        elif t in ("profile", "supportedProfile") and val:
            profiles.append(val)
        elif t == "software":
            for child in elem:
                ct = strip_ns(child.tag)
                if ct == "name":
                    sw_name = child.attrib.get("value")
                elif ct == "version":
                    sw_ver = child.attrib.get("value")
        elif t == "resource":
            for child in elem:
                ct = strip_ns(child.tag)
                if ct == "type" and child.attrib.get("value"):
                    rt = child.attrib["value"]
                    all_rtypes.add(rt)
                    if rt in resource_matrix:
                        resource_matrix[rt] = True
                elif ct == "searchInclude":
                    search_param_matrix["_include"] = True
                elif ct == "searchParam":
                    for sc in child:
                        if strip_ns(sc.tag) == "name" and sc.attrib.get("value") in search_param_matrix:
                            search_param_matrix[sc.attrib["value"]] = True

    return {
        "valid_capability_statement": is_cap,
        "resource_type_returned": strip_ns(root.tag),
        "fhir_version": fhir_ver,
        "software_name": sw_name,
        "software_version": sw_ver,
        "total_resources_declared": len(all_rtypes),
        "plannet_resources_declared": sum(1 for v in resource_matrix.values() if v),
        "resource_matrix": resource_matrix,
        "search_param_matrix": search_param_matrix,
        "ig_versions": _extract_ig_versions(instantiates, profiles, raw_text),
        "bulk_operations_declared": [],
        "instantiates": instantiates[:10],
    }


async def _fetch_once(client: httpx.AsyncClient, url: str, accept: str) -> dict[str, Any]:
    t0 = time.monotonic()
    if not is_safe_public_http_url(url, allow_http=True):
        return {
            "ok": False,
            "url": url,
            "status": None,
            "latency_ms": 0,
            "content_type": None,
            "body": b"",
            "error": "Blocked unsafe or non-public outbound URL",
        }
    try:
        async with client.stream("GET", url, headers={"Accept": f"{accept}, application/json;q=0.9"}) as resp:
            final_url = str(resp.url)
            if not is_safe_public_http_url(final_url, allow_http=True):
                ms = int((time.monotonic() - t0) * 1000)
                return {
                    "ok": False,
                    "url": final_url,
                    "status": None,
                    "latency_ms": ms,
                    "content_type": None,
                    "body": b"",
                    "error": "Blocked unsafe redirect target",
                }
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes(chunk_size=65536):
                if not chunk:
                    continue
                remaining = MAX_PROBE_RESPONSE_BYTES - total
                if remaining <= 0:
                    break
                chunks.append(chunk[:remaining])
                total += min(len(chunk), remaining)
            body = b"".join(chunks)
            ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": True,
                "url": final_url,
                "status": resp.status_code,
                "latency_ms": ms,
                "content_type": resp.headers.get("content-type", ""),
                "body": body,
                "error": None,
            }
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": False,
            "url": url,
            "status": None,
            "latency_ms": ms,
            "content_type": None,
            "body": b"",
            "error": f"{type(exc).__name__}: {str(exc)[:160]}",
        }


def _strip_bom(raw: bytes) -> bytes:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    return raw.lstrip()


async def probe_single_payer(client: httpx.AsyncClient, payer: PayerConfig) -> dict[str, Any]:
    probed_at = utc_now_iso()
    payer_dir = RAW_PLANNET_DIR / payer.payer_id
    payer_dir.mkdir(parents=True, exist_ok=True)

    # Case 1: Portal-gated / no public unauthenticated Plan-Net base URL published
    if not payer.plannet_base_url:
        record = {
            "payer_id": payer.payer_id,
            "display_name": payer.display_name,
            "parent_org": payer.parent_org,
            "segment": payer.segment,
            "lines_of_business": payer.lines_of_business,
            "developer_portal_url": payer.developer_portal_url,
            "plannet_base_url": None,
            "bulk_publish_url": payer.bulk_publish_url,
            "probed_at_utc": probed_at,
            "metadata_http_status": None,
            "metadata_latency_ms": None,
            "metadata_sha256": None,
            "metadata_error": "No public unauthenticated Plan-Net base URL published on developer portal",
            "valid_capability_statement": False,
            "fhir_version": None,
            "software_name": None,
            "software_version": None,
            "total_resources_declared": 0,
            "plannet_resources_declared": 0,
            "resource_matrix": {r: False for r in PLANNET_RESOURCES},
            "search_param_matrix": {p: False for p in KEY_SEARCH_PARAMS},
            "ig_versions": [],
            "bulk_publish_supported": False,
            "bulk_publish_evidence": "None detected",
            "smoke_http_status": None,
            "smoke_latency_ms": None,
            "smoke_bundle_entries": 0,
            "smoke_bundle_total": None,
            "smoke_sha256": None,
            "smoke_error": "Skipped (no public base URL)",
            "live_resource_checks": {},
            "pagination_status": "not_applicable",
            "access_posture": "U",
            "access_posture_label": "Not Cataloged",
            "posture_reason": "Plan-Net FHIR base URL not yet cataloged by Open Lantern.",
            "access_notes": payer.access_notes,
        }
        write_artifact_with_meta(
            payer_dir / "probe_summary.json",
            (json.dumps(record, indent=2) + "\n").encode("utf-8"),
            source_url=payer.developer_portal_url,
            http_status=None,
            latency_ms=0,
            content_type="application/json",
            notes="Plan-Net base URL not yet cataloged",
        )
        return record

    base = payer.plannet_base_url.rstrip("/")
    meta_suffix = "/metadata?_format=json" if payer.metadata_format_param == "json" else "/metadata"
    meta_url = base + meta_suffix
    meta_res = await _fetch_once(client, meta_url, payer.accept_header)

    # Fallback: if /metadata returned XML or failed without ?_format=json, try ?_format=json
    if (not meta_res["ok"] or (meta_res["status"] == 200 and not _strip_bom(meta_res["body"]).startswith(b"{"))) and "_format=" not in meta_url:
        alt_res = await _fetch_once(client, base + "/metadata?_format=json", payer.accept_header)
        if alt_res["ok"] and alt_res["status"] == 200 and _strip_bom(alt_res["body"]).startswith(b"{"):
            meta_res = alt_res

    meta_sha = None
    parsed_cap = {
        "valid_capability_statement": False,
        "resource_type_returned": None,
        "fhir_version": None,
        "software_name": None,
        "software_version": None,
        "total_resources_declared": 0,
        "plannet_resources_declared": 0,
        "resource_matrix": {r: False for r in PLANNET_RESOURCES},
        "search_param_matrix": {p: False for p in KEY_SEARCH_PARAMS},
        "ig_versions": [],
        "bulk_operations_declared": [],
        "instantiates": [],
    }

    if meta_res["ok"] and meta_res["body"]:
        cleaned_meta = _strip_bom(meta_res["body"])
        ext = "json" if cleaned_meta.startswith(b"{") else "xml" if cleaned_meta.startswith(b"<") else "txt"
        meta_prov = write_artifact_with_meta(
            payer_dir / f"metadata.{ext}",
            meta_res["body"],
            source_url=meta_res["url"],
            http_status=meta_res["status"],
            latency_ms=meta_res["latency_ms"],
            content_type=meta_res["content_type"],
            notes="Live Plan-Net /metadata probe",
        )
        meta_sha = meta_prov.sha256
        raw_txt = cleaned_meta.decode("utf-8", errors="replace")
        if meta_res["status"] == 200 and ext == "json":
            try:
                parsed_cap = _parse_capability_json(json.loads(raw_txt), raw_txt)
            except Exception:
                pass
        elif meta_res["status"] == 200 and ext == "xml":
            parsed_cap = _parse_capability_xml(raw_txt)

    # Smoke query + live resource & pagination checks
    smoke_path = payer.smoke_query or "/Location?_count=2"
    smoke_url = base + smoke_path
    smoke_res = await _fetch_once(client, smoke_url, payer.accept_header)
    smoke_sha = None
    smoke_entries = 0
    smoke_total = None
    smoke_is_bundle = False
    pagination_status = "not_applicable"
    next_link = None

    if smoke_res["ok"] and smoke_res["body"]:
        cleaned_smoke = _strip_bom(smoke_res["body"])
        s_prov = write_artifact_with_meta(
            payer_dir / "smoke_bundle.json",
            smoke_res["body"],
            source_url=smoke_res["url"],
            http_status=smoke_res["status"],
            latency_ms=smoke_res["latency_ms"],
            content_type=smoke_res["content_type"],
            notes=f"Live smoke query: {smoke_path}",
        )
        smoke_sha = s_prov.sha256
        if smoke_res["status"] in (200, 206) and cleaned_smoke.startswith(b"{"):
            try:
                bjson = json.loads(cleaned_smoke.decode("utf-8", errors="replace"))
                if bjson.get("resourceType") == "Bundle":
                    smoke_is_bundle = True
                    smoke_entries = len(bjson.get("entry") or [])
                    smoke_total = bjson.get("total")
                    for lk in bjson.get("link") or []:
                        if lk.get("relation") == "next" and lk.get("url"):
                            next_link = urljoin(smoke_res["url"], str(lk["url"]))
                            break
                    if next_link:
                        await asyncio.sleep(payer.pause_ms / 1000.0)
                        page2 = await _fetch_once(client, next_link, payer.accept_header)
                        p2_clean = _strip_bom(page2["body"]) if page2["ok"] and page2["body"] else b""
                        if page2["ok"] and page2["status"] in (200, 206) and p2_clean.startswith(b"{"):
                            p2json = json.loads(p2_clean.decode("utf-8", errors="replace"))
                            if p2json.get("resourceType") == "Bundle":
                                raw_p2_next = next(
                                    (lk.get("url") for lk in (p2json.get("link") or []) if lk.get("relation") == "next"),
                                    None,
                                )
                                p2_next = urljoin(page2["url"], str(raw_p2_next)) if raw_p2_next else None
                                if p2_next and p2_next == next_link:
                                    pagination_status = "loop_detected"
                                else:
                                    pagination_status = "working"
                            else:
                                pagination_status = "invalid_page2"
                        else:
                            pagination_status = f"broken_next_http_{page2['status'] or 'err'}"
                    else:
                        pagination_status = "single_page"
            except Exception:
                pass

    # Live per-resource smoke probe for the 4 core directory resources (if smoke succeeded)
    live_resource_checks: dict[str, int | None] = {}
    if smoke_is_bundle:
        probe_queries = {
            "Location": smoke_path if "Location" in smoke_path else "/Location?_count=1",
            "PractitionerRole": "/PractitionerRole?location.address-postalcode=33136&_count=1"
            if payer.query_strategy == "chain"
            else "/PractitionerRole?_count=1",
            "Organization": "/Organization?_count=1",
            "InsurancePlan": "/InsurancePlan?_count=1",
        }
        for rname, rpath in probe_queries.items():
            await asyncio.sleep(payer.pause_ms / 1000.0)
            rres = await _fetch_once(client, base + rpath, payer.accept_header)
            live_resource_checks[rname] = rres["status"]
            rclean = _strip_bom(rres["body"]) if rres["ok"] and rres["body"] else b""
            if rres["status"] in (200, 206) and rclean.startswith(b"{"):
                try:
                    if json.loads(rclean.decode("utf-8", errors="replace")).get("resourceType") == "Bundle":
                        parsed_cap["resource_matrix"][rname] = True
                except Exception:
                    pass
        parsed_cap["plannet_resources_declared"] = sum(1 for v in parsed_cap["resource_matrix"].values() if v)

    # CMS-4208-F2 Bulk FHIR Publish check
    bulk_supported = bool(parsed_cap["bulk_operations_declared"] or payer.bulk_publish_url)
    bulk_evidence = (
        f"Advertised bulk operations: {', '.join(parsed_cap['bulk_operations_declared'])}"
        if parsed_cap["bulk_operations_declared"]
        else f"Documented BulkPublish API spec: {payer.bulk_publish_url}"
        if payer.bulk_publish_url
        else "Not advertised in /metadata"
    )
    if not bulk_supported and meta_res["status"] == 200:
        bp_res = await _fetch_once(client, base + "/$bulk-publish", payer.accept_header)
        bp_clean = _strip_bom(bp_res["body"]) if bp_res["ok"] and bp_res["body"] else b""
        if bp_res["ok"] and bp_res["status"] == 200 and bp_clean.startswith(b"{"):
            try:
                bp_json = json.loads(bp_clean.decode("utf-8", errors="replace"))
                if isinstance(bp_json, dict) and bp_json.get("resourceType") != "OperationOutcome" and (
                    "output" in bp_json or "transactionTime" in bp_json or bp_json.get("resourceType") == "Parameters"
                ):
                    bulk_supported = True
                    bulk_evidence = "Live HTTP 200 on /$bulk-publish manifest"
            except Exception:
                pass

    # Deterministic Access Posture Classification (A3 -> A0)
    m_status = meta_res["status"]
    s_status = smoke_res["status"]

    if parsed_cap["valid_capability_statement"] and smoke_is_bundle and pagination_status in ("working", "single_page"):
        posture = "A3"
        posture_label = "Open Anonymous (FHIR R4 + Pagination)"
        reason = (
            f"/metadata HTTP {m_status} (FHIR {parsed_cap['fhir_version']}, "
            f"{parsed_cap['plannet_resources_declared']}/8 Plan-Net resources) + live HTTP {s_status} Bundles ({pagination_status})."
        )
    elif smoke_is_bundle:
        posture = "A2"
        if not parsed_cap["valid_capability_statement"]:
            posture_label = f"Open Data (Metadata HTTP {m_status})"
            reason = f"Live unauthenticated FHIR Bundles (HTTP {s_status}), but /metadata returned HTTP {m_status}."
        else:
            posture_label = f"Open Anonymous (Pagination: {pagination_status})"
            reason = f"Live Bundles returned HTTP {s_status}, but pagination follow-up reported {pagination_status}."
    elif parsed_cap["valid_capability_statement"]:
        posture = "A1"
        posture_label = f"Public /metadata Only (Search HTTP {s_status or 'ERR'})"
        reason = f"/metadata HTTP {m_status} (FHIR {parsed_cap['fhir_version']}), while unauthenticated search returned HTTP {s_status or smoke_res['error']}."
    else:
        posture = "A0"
        posture_label = f"Unavailable / Error (HTTP {m_status or 'ERR'})"
        reason = f"/metadata returned {m_status or meta_res['error']}; search returned {s_status or smoke_res['error']}."

    record = {
        "payer_id": payer.payer_id,
        "display_name": payer.display_name,
        "parent_org": payer.parent_org,
        "segment": payer.segment,
        "lines_of_business": payer.lines_of_business,
        "developer_portal_url": payer.developer_portal_url,
        "plannet_base_url": payer.plannet_base_url,
        "bulk_publish_url": payer.bulk_publish_url,
        "probed_at_utc": probed_at,
        "metadata_http_status": m_status,
        "metadata_latency_ms": meta_res["latency_ms"],
        "metadata_sha256": meta_sha,
        "metadata_error": meta_res["error"],
        "valid_capability_statement": parsed_cap["valid_capability_statement"],
        "fhir_version": parsed_cap["fhir_version"],
        "software_name": parsed_cap["software_name"],
        "software_version": parsed_cap["software_version"],
        "total_resources_declared": parsed_cap["total_resources_declared"],
        "plannet_resources_declared": parsed_cap["plannet_resources_declared"],
        "resource_matrix": parsed_cap["resource_matrix"],
        "search_param_matrix": parsed_cap["search_param_matrix"],
        "ig_versions": parsed_cap["ig_versions"],
        "bulk_publish_supported": bulk_supported,
        "bulk_publish_evidence": bulk_evidence,
        "smoke_http_status": s_status,
        "smoke_latency_ms": smoke_res["latency_ms"],
        "smoke_bundle_entries": smoke_entries,
        "smoke_bundle_total": smoke_total,
        "smoke_sha256": smoke_sha,
        "smoke_error": smoke_res["error"],
        "live_resource_checks": live_resource_checks,
        "pagination_status": pagination_status,
        "access_posture": posture,
        "access_posture_label": posture_label,
        "posture_reason": reason,
        "access_notes": payer.access_notes,
    }

    write_artifact_with_meta(
        payer_dir / "probe_summary.json",
        (json.dumps(record, indent=2) + "\n").encode("utf-8"),
        source_url=meta_res["url"],
        http_status=m_status,
        latency_ms=meta_res["latency_ms"],
        content_type="application/json",
        notes="Normalized Plan-Net probe summary",
    )
    return record


async def run_all_probes(concurrency: int = 20) -> list[dict[str, Any]]:
    payers = load_payers()
    sem = asyncio.Semaphore(concurrency)
    timeout = httpx.Timeout(connect=8.0, read=15.0, write=8.0, pool=8.0)

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        async def _guarded(p: PayerConfig) -> dict[str, Any]:
            async with sem:
                return await probe_single_payer(client, p)

        results = list(await asyncio.gather(*[_guarded(p) for p in payers]))

    # Write combined snapshot
    out_path = RAW_PLANNET_DIR / "all_payer_probes.json"
    write_artifact_with_meta(
        out_path,
        (json.dumps(results, indent=2) + "\n").encode("utf-8"),
        source_url="config/payers.json",
        http_status=200,
        latency_ms=0,
        content_type="application/json",
        notes=f"Combined Plan-Net conformance snapshot across {len(results)} health plans",
    )

    # Upsert longitudinal timeseries (idempotent per UTC date + payer_id)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    ts_path = HISTORY_DIR / "probe_timeseries.jsonl"
    existing_by_key: dict[tuple[str, str], str] = {}
    if ts_path.exists():
        for line in ts_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                existing_by_key[(str(obj.get("probe_date")), str(obj.get("payer_id")))] = line
            except Exception:
                pass

    for r in results:
        pdate = r["probed_at_utc"][:10]
        key = (pdate, r["payer_id"])
        row = {
            "probe_date": pdate,
            "probed_at_utc": r["probed_at_utc"],
            "payer_id": r["payer_id"],
            "access_posture": r["access_posture"],
            "metadata_http_status": r["metadata_http_status"],
            "metadata_latency_ms": r["metadata_latency_ms"],
            "smoke_http_status": r["smoke_http_status"],
            "smoke_latency_ms": r["smoke_latency_ms"],
            "plannet_resources_declared": r["plannet_resources_declared"],
            "pagination_status": r["pagination_status"],
            "bulk_publish_supported": r["bulk_publish_supported"],
        }
        existing_by_key[key] = json.dumps(row)

    ordered_lines = [existing_by_key[k] for k in sorted(existing_by_key.keys())]
    ts_path.write_text("\n".join(ordered_lines) + ("\n" if ordered_lines else ""), encoding="utf-8")

    return results


def main() -> None:
    results = asyncio.run(run_all_probes())
    counts: dict[str, int] = {}
    for r in results:
        counts[r["access_posture"]] = counts.get(r["access_posture"], 0) + 1
        print(
            f"[{r['access_posture']}] {r['display_name']:38s} | "
            f"meta={str(r['metadata_http_status']):>4s} ({str(r['metadata_latency_ms'] or '-'):>4s}ms) | "
            f"res={r['plannet_resources_declared']}/8 | smoke={str(r['smoke_http_status']):>4s} | "
            f"pg={r['pagination_status']}"
        )
    print("\nSummary by Access Posture:", dict(sorted(counts.items(), reverse=True)))


if __name__ == "__main__":
    main()
