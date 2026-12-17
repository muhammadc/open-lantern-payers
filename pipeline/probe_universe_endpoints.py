"""Independent live FHIR /metadata, /.well-known/smart-configuration, and QHP MR-URL
prober across the expanded CMS-0057-F US payer universe (116 deep-audited + 37 CMS SMA
State Medicaid Agency FHIR endpoints + FFM QHP machine-readable URLs).

Runs asynchronously with bounded concurrency at $0 LLM cost and writes SHA-256
provenance sidecars.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from urllib.parse import unquote, urlparse, urlunparse

import httpx

from pipeline.common import (
    DATA_DIR,
    USER_AGENT,
    is_safe_public_http_url,
    load_payers,
    sha256_bytes,
    utc_now_iso,
    write_artifact_with_meta,
)
from pipeline.probe_plannet import _parse_capability_json, _parse_capability_xml, _strip_bom

UNIVERSE_JSON_PATH = DATA_DIR / "registry" / "cms_0057_payer_universe.json"
RAW_UNI_PROBES_DIR = DATA_DIR / "raw" / "universe_probes"
OUT_PATH = RAW_UNI_PROBES_DIR / "universe_fhir_probes.json"

_STRIP_TRAILING_SEGMENTS = frozenset(
    {
        "practitioner",
        "organization",
        "explanationofbenefit",
        "explanationofbenefits",
        "patient",
        "{resource}",
        "[parameters]",
        "openapi.json",
        "metadata",
    }
)

_DNS_ERROR_MARKERS = (
    "name or service not known",
    "temporary failure in name resolution",
    "nodename nor servname",
    "getaddrinfo failed",
    "no address associated with hostname",
)


def normalize_fhir_base_url(raw_url: str) -> str:
    """Normalize a raw FHIR endpoint URL to its clean base URL before appending paths.

    - Strips query strings and fragments (`?...`, `#...`).
    - Repeatedly strips trailing FHIR resource, placeholder, or file segments
      (case-insensitive): `/Practitioner`, `/Organization`, `/ExplanationOfBenefit`,
      `/Explanationofbenefits`, `/Patient`, `/{resource}`, `/[parameters]`,
      `/openapi.json`, `/metadata`.
    """
    if not raw_url:
        return ""
    u = str(raw_url).strip()
    if not u:
        return ""
    parsed = urlparse(u)
    if not parsed.scheme or not parsed.netloc:
        return u.rstrip("/")

    segments = [seg for seg in parsed.path.split("/") if seg]
    while segments:
        tail = unquote(segments[-1]).strip().lower()
        if tail in _STRIP_TRAILING_SEGMENTS:
            segments.pop()
        else:
            break

    clean_path = "/" + "/".join(segments) if segments else ""
    return urlunparse((parsed.scheme, parsed.netloc, clean_path, "", "", "")).rstrip("/")


def _clean_fhir_base(url: str | None) -> str | None:
    if not url:
        return None
    norm = normalize_fhir_base_url(url)
    return norm or None


def _classify_probe_error(status: int | None, err: str | None) -> str | None:
    if err:
        low = err.lower()
        if any(m in low for m in _DNS_ERROR_MARKERS):
            return "dns_failure"
        if "ssl" in low or "certificate" in low or "tls" in low:
            return "tls_error"
        if "timeout" in low:
            return "timeout"
        return "connect_error"
    if status is not None and status != 200:
        return "http_error"
    return None


async def _get_safe(
    client: httpx.AsyncClient,
    url: str,
    accept: str = "application/fhir+json, application/json;q=0.9",
) -> dict[str, Any]:
    t0 = time.monotonic()
    if not is_safe_public_http_url(url, allow_http=True):
        return {
            "ok": False,
            "url": url,
            "status": None,
            "latency_ms": 0,
            "body": b"",
            "error": "Blocked unsafe or non-public outbound URL",
        }
    try:
        async with client.stream("GET", url, headers={"Accept": accept}) as r:
            final_url = str(r.url)
            if not is_safe_public_http_url(final_url, allow_http=True):
                ms = int((time.monotonic() - t0) * 1000)
                return {
                    "ok": False,
                    "url": final_url,
                    "status": None,
                    "latency_ms": ms,
                    "body": b"",
                    "error": "Blocked unsafe redirect target",
                }
            max_bytes = 5 * 1024 * 1024
            chunks: list[bytes] = []
            total = 0
            async for chunk in r.aiter_bytes(chunk_size=65536):
                if not chunk:
                    continue
                rem = max_bytes - total
                if rem <= 0:
                    break
                chunks.append(chunk[:rem])
                total += min(len(chunk), rem)
            ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": True,
                "url": final_url,
                "status": r.status_code,
                "latency_ms": ms,
                "body": b"".join(chunks),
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
            "error": f"{type(exc).__name__}: {str(exc)[:160]}",
        }


async def _probe_smart(client: httpx.AsyncClient, base_url: str | None) -> dict[str, Any]:
    base = _clean_fhir_base(base_url)
    if not base:
        return {"smart_http_status": None, "smart_valid": False, "smart_url": None, "smart_error": None}
    smart_url = f"{base}/.well-known/smart-configuration"
    res = await _get_safe(client, smart_url, accept="application/json")
    valid = False
    if res["ok"] and res["status"] == 200 and _strip_bom(res["body"]).startswith(b"{"):
        try:
            obj = json.loads(_strip_bom(res["body"]).decode("utf-8", errors="replace"))
            if isinstance(obj, dict) and (
                "authorization_endpoint" in obj or "token_endpoint" in obj or "capabilities" in obj
            ):
                valid = True
        except Exception:
            pass
    return {
        "smart_http_status": res["status"],
        "smart_valid": valid,
        "smart_url": smart_url,
        "smart_error": res["error"],
    }


def _select_sma_metadata_url(org: dict[str, Any]) -> str | None:
    """Choose the clean Provider Directory /metadata URL for a CMS SMA agency.

    Ensures agencies like `medicaid-ffs-pa` whose `sma_capability_url` points to
    `/carin-bb/metadata` while `sma_provider_dir_url` points to `/provider-directory/...`
    probe `/provider-directory/metadata` for Plan-Net metadata.
    """
    cap_url = org.get("sma_capability_url")
    pd_url = org.get("sma_provider_dir_url")
    pa_url = org.get("sma_patient_access_url")

    pd_norm = normalize_fhir_base_url(pd_url) if pd_url else ""
    cap_norm = normalize_fhir_base_url(cap_url) if cap_url else ""
    pa_norm = normalize_fhir_base_url(pa_url) if pa_url else ""

    cap_path = urlparse(cap_url).path.lower() if cap_url else ""
    cap_is_metadata = "metadata" in cap_path
    cap_is_carin_mismatch = bool(
        pd_norm
        and ("provider-directory" in pd_norm.lower() or "providerdirectory" in pd_norm.lower())
        and cap_url
        and "carin-bb" in cap_url.lower()
    )

    if cap_is_metadata and cap_norm and not cap_is_carin_mismatch:
        return f"{cap_norm}/metadata"
    if pd_norm:
        return f"{pd_norm}/metadata"
    if cap_norm:
        return f"{cap_norm}/metadata"
    if pa_norm:
        return f"{pa_norm}/metadata"
    return None


def _select_sma_smart_candidates(org: dict[str, Any]) -> list[str]:
    """Build ordered, deduplicated Patient Access / CARIN-BB base URLs for SMA SMART discovery."""
    pa_url = org.get("sma_patient_access_url")
    pa_cap = org.get("sma_patient_access_capability_url")
    cap_url = org.get("sma_capability_url")
    pd_url = org.get("sma_provider_dir_url")

    pa_norm = normalize_fhir_base_url(pa_url) if pa_url else ""
    pa_cap_norm = normalize_fhir_base_url(pa_cap) if pa_cap else ""
    # For PA (or similar), sma_capability_url may carry the CARIN-BB URL even if pa_cap wasn't populated separately
    if not pa_cap_norm and cap_url and "carin-bb" in cap_url.lower():
        pa_cap_norm = normalize_fhir_base_url(cap_url)

    pa_has_path = bool(urlparse(pa_norm).path.strip("/")) if pa_norm else False
    pa_cap_has_path = bool(urlparse(pa_cap_norm).path.strip("/")) if pa_cap_norm else False

    raw_candidates: list[str] = []
    # Prefer the specific Patient Access / CARIN-BB path over a bare host root (e.g., PA and AR)
    if not pa_has_path and pa_cap_has_path:
        raw_candidates.extend([pa_cap_norm, pa_norm])
    else:
        raw_candidates.extend([pa_norm, pa_cap_norm])

    if not any(raw_candidates):
        for fallback in (pd_url, cap_url):
            norm = normalize_fhir_base_url(fallback) if fallback else ""
            if norm:
                raw_candidates.append(norm)

    seen: set[str] = set()
    ordered: list[str] = []
    for c in raw_candidates:
        if c and c not in seen:
            seen.add(c)
            ordered.append(c)
    return ordered


async def _probe_sma_org(client: httpx.AsyncClient, org: dict[str, Any]) -> dict[str, Any]:
    org_id = org["org_id"]
    cap_url = org.get("sma_capability_url")
    pd_url = org.get("sma_provider_dir_url")
    pa_url = org.get("sma_patient_access_url")

    meta_url = _select_sma_metadata_url(org)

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

    smart_candidates = _select_sma_smart_candidates(org)
    smart: dict[str, Any] = {"smart_http_status": None, "smart_valid": False, "smart_url": None, "smart_error": None}
    for idx, cand in enumerate(smart_candidates):
        attempt = await _probe_smart(client, cand)
        if idx == 0 or attempt["smart_valid"]:
            smart = attempt
        if attempt["smart_valid"]:
            break

    err_kind = _classify_probe_error(meta_status, err)
    return {
        "org_id": org_id,
        "payer_id": None,
        "probe_kind": "cms_sma_medicaid",
        "probed_at_utc": utc_now_iso(),
        "endpoint_url": normalize_fhir_base_url(pd_url or cap_url or pa_url or "") or (pd_url or cap_url or pa_url),
        "raw_endpoint_url": pd_url or cap_url or pa_url,
        "metadata_url": meta_url,
        "metadata_http_status": meta_status,
        "metadata_latency_ms": meta_latency,
        "metadata_sha256": meta_sha,
        "metadata_error_kind": err_kind,
        "valid_capability_statement": valid_cap,
        "fhir_version": fhir_ver,
        "software_name": sw_name,
        "plannet_resources_declared": plannet_res,
        "smart_http_status": smart["smart_http_status"],
        "smart_valid": smart["smart_valid"],
        "smart_url": smart["smart_url"],
        "smart_target_kind": "patient_access_oauth" if (pa_url or org.get("sma_patient_access_capability_url")) else "sma_fallback",
        "smart_scored": False,
        "error": err,
    }


async def _probe_qhp_org(client: httpx.AsyncClient, org: dict[str, Any]) -> dict[str, Any]:
    urls = org.get("qhp_mr_urls") or []
    url = urls[0] if urls else None
    if not url:
        return {
            "org_id": org["org_id"],
            "payer_id": None,
            "probe_kind": "qhp_mr_url",
            "qhp_http_status": None,
            "qhp_valid_json": False,
        }
    res = await _get_safe(client, url, accept="application/json")
    valid_json = bool(res["ok"] and res["status"] == 200 and _strip_bom(res["body"]).startswith((b"{", b"[")))
    return {
        "org_id": org["org_id"],
        "payer_id": None,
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
        # 1. SMART-on-FHIR telemetry probe for deep-audited payers (Plan-Net URLs — unscored telemetry only)
        async def _probe_deep_smart(org: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            async with sem:
                pid = org.get("payer_id") or org.get("matched_payer_id")
                p = deep_payers.get(pid) if pid else None
                if not p or not p.plannet_base_url:
                    return (
                        org["org_id"],
                        {
                            "org_id": org["org_id"],
                            "payer_id": pid,
                            "probe_kind": "deep_smart",
                            "smart_http_status": None,
                            "smart_valid": False,
                            "smart_url": None,
                            "smart_target_kind": "plannet_unauthenticated_telemetry",
                            "smart_scored": False,
                        },
                    )
                sm = await _probe_smart(client, p.plannet_base_url)
                return (
                    org["org_id"],
                    {
                        "org_id": org["org_id"],
                        "payer_id": pid,
                        "probe_kind": "deep_smart",
                        "probed_at_utc": utc_now_iso(),
                        "smart_http_status": sm["smart_http_status"],
                        "smart_valid": sm["smart_valid"],
                        "smart_url": sm["smart_url"],
                        "smart_target_kind": "plannet_unauthenticated_telemetry",
                        "smart_scored": False,
                    },
                )

        # 2. Live FHIR /metadata + Patient Access SMART probes for all 37 CMS SMA Medicaid agencies
        async def _probe_sma_guarded(org: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            async with sem:
                return (org["org_id"], await _probe_sma_org(client, org))

        # 3. Live QHP MR-URL liveness check for non-deep QHP issuers (kept separate from FHIR probes)
        async def _probe_qhp_guarded(org: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            async with sem:
                return (org["org_id"], await _probe_qhp_org(client, org))

        deep_orgs = [o for o in orgs if o.get("payer_id") or o.get("matched_payer_id")]
        sma_orgs = [
            o
            for o in orgs
            if o.get("sma_provider_dir_url") or o.get("sma_capability_url") or o.get("sma_patient_access_url")
        ]
        qhp_orgs = [
            o for o in orgs if (o.get("qhp_mr_urls") and not (o.get("payer_id") or o.get("matched_payer_id")))
        ]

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

    # Build-time join integrity assertion: 116/116 deep-audited payer_id values must be present with zero drops
    probed_deep_pids = {rec["payer_id"] for _, rec in deep_results if rec.get("payer_id")}
    expected_deep_pids = set(deep_payers.keys())
    if probed_deep_pids != expected_deep_pids:
        raise RuntimeError(
            f"Deep-audited payer_id join mismatch in universe_fhir_probes: "
            f"missing={sorted(expected_deep_pids - probed_deep_pids)}, "
            f"extra={sorted(probed_deep_pids - expected_deep_pids)}"
        )

    deep_smart_urls_probed = sum(1 for _, r in deep_results if r.get("smart_url"))
    deep_smart_skipped_no_url = sum(1 for _, r in deep_results if not r.get("smart_url"))
    deep_smart_valid_telemetry = sum(1 for _, r in deep_results if r.get("smart_valid"))

    sma_valid_cap = sum(1 for _, r in sma_results if r.get("valid_capability_statement"))
    sma_http_200 = sum(1 for _, r in sma_results if r.get("metadata_http_status") == 200)
    sma_dns_failures = sum(1 for _, r in sma_results if r.get("metadata_error_kind") == "dns_failure")
    sma_http_errors = sum(1 for _, r in sma_results if r.get("metadata_error_kind") == "http_error")
    sma_tls_or_net_errors = sum(
        1 for _, r in sma_results if r.get("metadata_error_kind") in ("tls_error", "timeout", "connect_error")
    )
    sma_smart_valid = sum(1 for _, r in sma_results if r.get("smart_valid"))

    qhp_probed = sum(1 for _, r in qhp_results if r.get("qhp_url"))
    qhp_valid_total = sum(1 for _, r in qhp_results if r.get("qhp_valid_json"))

    total_orgs_evaluated = len(by_org)
    total_orgs_http_probed = sum(
        1
        for r in by_org.values()
        if r.get("smart_url") or r.get("metadata_url") or r.get("qhp_url")
    )
    fhir_orgs_http_probed = deep_smart_urls_probed + sum(
        1 for _, r in sma_results if r.get("metadata_url") or r.get("smart_url")
    )

    payload = {
        "generated_at_utc": utc_now_iso(),
        "summary": {
            "total_orgs_evaluated": total_orgs_evaluated,
            "total_orgs_http_probed": total_orgs_http_probed,
            "fhir_orgs_http_probed": fhir_orgs_http_probed,
            "deep_smart_evaluated": len(deep_results),
            "deep_smart_urls_probed": deep_smart_urls_probed,
            "deep_smart_skipped_no_url": deep_smart_skipped_no_url,
            "deep_smart_valid_telemetry": deep_smart_valid_telemetry,
            "sma_agencies_listed": len(sma_results),
            "sma_valid_capability_statements": sma_valid_cap,
            "sma_metadata_http_200": sma_http_200,
            "sma_dns_failures": sma_dns_failures,
            "sma_http_errors": sma_http_errors,
            "sma_tls_or_network_errors": sma_tls_or_net_errors,
            "sma_smart_valid": sma_smart_valid,
            "qhp_mr_urls_probed": qhp_probed,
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
        notes=(
            f"Live independent FHIR /metadata ({len(sma_results)} SMA agencies), "
            f"Plan-Net SMART telemetry ({deep_smart_urls_probed}/{len(deep_results)} with base URLs), "
            f"and QHP MR-URL JSON checks ({qhp_probed} non-deep issuers); "
            f"{total_orgs_http_probed} HTTP-probed of {total_orgs_evaluated} evaluated"
        ),
    )
    return payload


def main() -> None:
    res = asyncio.run(run_universe_probes())
    s = res["summary"]
    print(
        f"[universe-probes] Evaluated {s['total_orgs_evaluated']} orgs ({s['total_orgs_http_probed']} HTTP-probed: "
        f"{s['fhir_orgs_http_probed']} FHIR + {s['qhp_mr_urls_probed']} QHP JSON) · "
        f"SMA Medicaid={s['sma_valid_capability_statements']}/{s['sma_agencies_listed']} valid CapabilityStatements "
        f"({s['sma_metadata_http_200']} HTTP 200, {s['sma_dns_failures']} DNS failures, {s['sma_smart_valid']} SMART valid) · "
        f"Deep Plan-Net SMART telemetry={s['deep_smart_valid_telemetry']}/{s['deep_smart_urls_probed']} "
        f"({s['deep_smart_skipped_no_url']} skipped no URL) · "
        f"QHP MR JSON valid={s['qhp_mr_urls_valid_json']}/{s['qhp_mr_urls_probed']}"
    )


if __name__ == "__main__":
    main()

