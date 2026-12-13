"""Independent live FHIR /metadata, /.well-known/smart-configuration, and QHP MR-URL
prober across the expanded CMS-0057-F US payer universe (40 deep-audited + 37 CMS SMA
State Medicaid Agency FHIR endpoints + FFM QHP machine-readable URLs).

Runs asynchronously with bounded concurrency at $0 LLM cost and writes SHA-256
provenance sidecars.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from pipeline.common import (
    DATA_DIR,
    PLANNET_RESOURCES,
    USER_AGENT,
    load_payers,
    sha256_bytes,
    utc_now_iso,
    write_artifact_with_meta,
)
from pipeline.probe_plannet import _parse_capability_json, _parse_capability_xml, _strip_bom

UNIVERSE_JSON_PATH = DATA_DIR / "registry" / "cms_0057_payer_universe.json"
RAW_UNI_PROBES_DIR = DATA_DIR / "raw" / "universe_probes"
OUT_PATH = RAW_UNI_PROBES_DIR / "universe_fhir_probes.json"


async def _get_safe(
    client: httpx.AsyncClient,
    url: str,
    accept: str = "application/fhir+json, application/json;q=0.9",
) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        r = await client.get(url, headers={"Accept": accept})
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": True,
            "url": str(r.url),
            "status": r.status_code,
            "latency_ms": ms,
            "body": r.content[:512000],
            "error": None,
        }
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": False,
            "url": url,
            "status": None,
            "latency_ms": ms,
            "body": b"",
            "error": f"{type(exc).__name__}: {str(exc)[:120]}",
        }


def _clean_fhir_base(url: str | None) -> str | None:
    if not url:
        return None
    u = url.strip()
    u = re.sub(r"/\{[^}]+\}.*$", "", u)
    u = re.sub(r"/metadata(?:\?.*)?$", "", u, flags=re.I)
    return u.rstrip("/")


async def _probe_smart(client: httpx.AsyncClient, base_url: str | None) -> dict[str, Any]:
    base = _clean_fhir_base(base_url)
    if not base:
        return {"smart_http_status": None, "smart_valid": False, "smart_url": None}
    smart_url = f"{base}/.well-known/smart-configuration"
    res = await _get_safe(client, smart_url, accept="application/json")
    valid = False
    if res["ok"] and res["status"] == 200 and _strip_bom(res["body"]).startswith(b"{"):
        try:
            obj = json.loads(_strip_bom(res["body"]).decode("utf-8", errors="replace"))
            if isinstance(obj, dict) and ("authorization_endpoint" in obj or "token_endpoint" in obj or "capabilities" in obj):
                valid = True
        except Exception:
            pass
    return {
        "smart_http_status": res["status"],
        "smart_valid": valid,
        "smart_url": smart_url,
    }


async def _probe_sma_org(client: httpx.AsyncClient, org: dict[str, Any]) -> dict[str, Any]:
    org_id = org["org_id"]
    cap_url = org.get("sma_capability_url")
    pd_url = org.get("sma_provider_dir_url")
    pa_url = org.get("sma_patient_access_url")

    # Determine best /metadata URL to probe
    meta_url = None
    if cap_url and "metadata" in cap_url.lower():
        meta_url = cap_url
    elif pd_url:
        base = _clean_fhir_base(pd_url)
        if base:
            meta_url = f"{base}/metadata"
    elif cap_url:
        meta_url = cap_url
    elif pa_url:
        base = _clean_fhir_base(pa_url)
        if base:
            meta_url = f"{base}/metadata"

    meta_status = None
    meta_latency = None
    meta_sha = None
    valid_cap = False
    fhir_ver = None
    sw_name = None
    plannet_res = 0
    err = None

    if meta_url:
        res = await _get_safe(client, meta_url)
        meta_status = res["status"]
        meta_latency = res["latency_ms"]
        err = res["error"]
        if res["ok"] and res["body"]:
            meta_sha = sha256_bytes(res["body"])
            cleaned = _strip_bom(res["body"])
            if res["status"] == 200:
                txt = cleaned.decode("utf-8", errors="replace")
                parsed = None
                if cleaned.startswith(b"{"):
                    try:
                        parsed = _parse_capability_json(json.loads(txt), txt)
                    except Exception:
                        parsed = None
                elif cleaned.startswith(b"<"):
                    parsed = _parse_capability_xml(txt)
                if parsed and parsed.get("valid_capability_statement"):
                    valid_cap = True
                    fhir_ver = parsed.get("fhir_version")
                    sw_name = parsed.get("software_name")
                    plannet_res = int(parsed.get("plannet_resources_declared") or 0)

    smart = await _probe_smart(client, pa_url or pd_url or cap_url)
    return {
        "org_id": org_id,
        "probe_kind": "cms_sma_medicaid",
        "probed_at_utc": utc_now_iso(),
        "endpoint_url": pd_url or cap_url or pa_url,
        "metadata_url": meta_url,
        "metadata_http_status": meta_status,
        "metadata_latency_ms": meta_latency,
        "metadata_sha256": meta_sha,
        "valid_capability_statement": valid_cap,
        "fhir_version": fhir_ver,
        "software_name": sw_name,
        "plannet_resources_declared": plannet_res,
        "smart_http_status": smart["smart_http_status"],
        "smart_valid": smart["smart_valid"],
        "smart_url": smart["smart_url"],
        "error": err,
    }


async def _probe_qhp_org(client: httpx.AsyncClient, org: dict[str, Any]) -> dict[str, Any]:
    urls = org.get("qhp_mr_urls") or []
    url = urls[0] if urls else None
    if not url:
        return {"org_id": org["org_id"], "probe_kind": "qhp_mr_url", "qhp_http_status": None, "qhp_valid_json": False}
    res = await _get_safe(client, url, accept="application/json")
    valid_json = bool(res["ok"] and res["status"] == 200 and _strip_bom(res["body"]).startswith((b"{", b"[")))
    return {
        "org_id": org["org_id"],
        "probe_kind": "qhp_mr_url",
        "probed_at_utc": utc_now_iso(),
        "qhp_url": url,
        "qhp_http_status": res["status"],
        "qhp_latency_ms": res["latency_ms"],
        "qhp_valid_json": valid_json,
    }


async def run_universe_probes(concurrency: int = 25) -> dict[str, Any]:
    RAW_UNI_PROBES_DIR.mkdir(parents=True, exist_ok=True)
    uni = json.loads(UNIVERSE_JSON_PATH.read_text(encoding="utf-8"))
    orgs = uni.get("organizations", [])
    deep_payers = {p.payer_id: p for p in load_payers()}

    sem = asyncio.Semaphore(concurrency)
    timeout = httpx.Timeout(connect=6.0, read=10.0, write=6.0, pool=6.0)
    headers = {"User-Agent": USER_AGENT}

    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout, headers=headers) as client:
        # 1. SMART-on-FHIR discovery probe for all 40 deep-audited payers
        async def _probe_deep_smart(org: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            async with sem:
                p = deep_payers.get(org["matched_payer_id"])
                if not p or not p.plannet_base_url:
                    return (org["org_id"], {"org_id": org["org_id"], "probe_kind": "deep_smart", "smart_http_status": None, "smart_valid": False, "smart_url": None})
                sm = await _probe_smart(client, p.plannet_base_url)
                return (org["org_id"], {"org_id": org["org_id"], "probe_kind": "deep_smart", "probed_at_utc": utc_now_iso(), **sm})

        # 2. Live FHIR /metadata + SMART probes for all 37 CMS SMA Medicaid agencies
        async def _probe_sma_guarded(org: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            async with sem:
                return (org["org_id"], await _probe_sma_org(client, org))

        # 3. Live QHP MR-URL liveness check for non-deep QHP issuers
        async def _probe_qhp_guarded(org: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            async with sem:
                return (org["org_id"], await _probe_qhp_org(client, org))

        deep_orgs = [o for o in orgs if o.get("matched_payer_id")]
        sma_orgs = [o for o in orgs if o.get("sma_provider_dir_url") or o.get("sma_capability_url") or o.get("sma_patient_access_url")]
        qhp_orgs = [o for o in orgs if (o.get("qhp_mr_urls") and not o.get("matched_payer_id"))]

        deep_results = await asyncio.gather(*[_probe_deep_smart(o) for o in deep_orgs])
        sma_results = await asyncio.gather(*[_probe_sma_guarded(o) for o in sma_orgs])
        qhp_results = await asyncio.gather(*[_probe_qhp_guarded(o) for o in qhp_orgs])

    by_org: dict[str, dict[str, Any]] = {}
    for oid, rec in deep_results:
        by_org[oid] = rec
    for oid, rec in sma_results:
        by_org[oid] = rec
    for oid, rec in qhp_results:
        if oid in by_org:
            by_org[oid].update(rec)
        else:
            by_org[oid] = rec

    sma_valid_cap = sum(1 for _, r in sma_results if r.get("valid_capability_statement"))
    sma_http_200 = sum(1 for _, r in sma_results if r.get("metadata_http_status") == 200)
    smart_valid_total = sum(1 for r in by_org.values() if r.get("smart_valid"))
    qhp_valid_total = sum(1 for _, r in qhp_results if r.get("qhp_valid_json"))

    payload = {
        "generated_at_utc": utc_now_iso(),
        "summary": {
            "total_orgs_probed": len(by_org),
            "deep_smart_probed": len(deep_results),
            "sma_agencies_probed": len(sma_results),
            "sma_valid_capability_statements": sma_valid_cap,
            "sma_metadata_http_200": sma_http_200,
            "smart_config_valid_total": smart_valid_total,
            "qhp_mr_urls_probed": len(qhp_results),
            "qhp_mr_urls_valid_json": qhp_valid_total,
        },
        "probes_by_org": by_org,
    }

    write_artifact_with_meta(
        OUT_PATH,
        (json.dumps(payload, indent=2) + "\n").encode("utf-8"),
        source_url="data/registry/cms_0057_payer_universe.json",
        http_status=200,
        content_type="application/json",
        notes=f"Live independent FHIR /metadata, SMART config, and QHP MR-URL probes across {len(by_org)} organizations",
    )
    return payload


def main() -> None:
    res = asyncio.run(run_universe_probes())
    s = res["summary"]
    print(
        f"[universe-probes] Probed {s['total_orgs_probed']} orgs: "
        f"SMA Medicaid={s['sma_valid_capability_statements']}/{s['sma_agencies_probed']} valid FHIR CapabilityStatements "
        f"({s['sma_metadata_http_200']} HTTP 200) · "
        f"SMART valid={s['smart_config_valid_total']} · "
        f"QHP MR JSON valid={s['qhp_mr_urls_valid_json']}/{s['qhp_mr_urls_probed']}"
    )


if __name__ == "__main__":
    main()
