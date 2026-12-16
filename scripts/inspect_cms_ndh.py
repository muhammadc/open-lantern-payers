#!/usr/bin/env python3
"""Read-only empirical audit of CMS National Provider Directory (NPD / NDH) bulk files.

Determines whether any CMS-0057-F impacted payers have populated electronic Prior
Authorization (CRD, DTR, PAS) endpoints in CMS's preview National Provider Directory.

Guardrails:
- Downloads ONLY Organization, Endpoint, and InsurancePlan .ndjson.zst files to
  /tmp/cms_ndh_audit/ (outside the git repository).
- Stream-decompresses every .ndjson.zst file line-by-line via zstandard without
  writing uncompressed NDJSON to disk or loading full files into RAM.
- Read-only access to web/data/dataset.json for 116-payer overlap analysis.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    import zstandard as zstd
except ImportError:
    zstd = None


AUDIT_DIR = Path("/tmp/cms_ndh_audit")
CMS_DOWNLOADS_PAGE = "https://directory.cms.gov/downloads"
CMS_RUNTIME_CONFIG_URL = "https://directory.cms.gov/assets/runtime-config.json"
CMS_DEFAULT_MANIFEST_URL = "https://directory.cms.gov/downloads/manifest.json"
CMS_FHIR_BASE = "https://directory.cms.gov/fhir"
USER_AGENT = "OpenLantern-CMS-NDH-Audit/1.0 (read-only research)"

TARGET_RESOURCES = ("InsurancePlan", "Organization", "Endpoint")

PAYER_ORG_TYPE_CODES = {
    "pay",
    "ins",
    "ntwk",
    "payer",
    "insurer",
    "prvgrp",  # excluded below; kept for reference only
}
# Strict payer/insurer organization type codes
STRICT_PAYER_TYPE_CODES = {"pay", "ins", "ntwk", "payer", "insurer"}
PAYER_TYPE_DISPLAY_RE = re.compile(
    r"\b(payer|payor|insurer|insurance|health\s+plan|managed\s+care|mco|qhp)\b",
    re.IGNORECASE,
)

# ePA / CMS-0057-F signal patterns:
# Use word/token boundaries for 3-letter acronyms to avoid false positives like
# "compass", "el paso", "cardiology", "pediatric", etc.
EPA_SIGNAL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("pas", re.compile(r"(?<![a-z0-9])pas(?![a-z0-9])", re.IGNORECASE)),
    ("crd", re.compile(r"(?<![a-z0-9])crd(?![a-z0-9])", re.IGNORECASE)),
    ("dtr", re.compile(r"(?<![a-z0-9])dtr(?![a-z0-9])", re.IGNORECASE)),
    ("prior-auth", re.compile(r"prior-auth", re.IGNORECASE)),
    ("priorauth", re.compile(r"priorauth", re.IGNORECASE)),
    ("prior_auth", re.compile(r"prior_auth", re.IGNORECASE)),
    ("davinci", re.compile(r"davinci", re.IGNORECASE)),
    ("da-vinci", re.compile(r"da-vinci", re.IGNORECASE)),
    ("0057", re.compile(r"(?<![0-9])0057(?![0-9])")),
    ("claim/$submit", re.compile(r"claim/\$submit", re.IGNORECASE)),
    ("coverage-requirements", re.compile(r"coverage-requirements", re.IGNORECASE)),
    ("questionnaire", re.compile(r"questionnaire", re.IGNORECASE)),
    ("availity", re.compile(r"availity", re.IGNORECASE)),
    ("safhir", re.compile(r"safhir", re.IGNORECASE)),
    ("onyx", re.compile(r"(?<![a-z0-9])onyx(?![a-z0-9])", re.IGNORECASE)),
]

PLANNET_RE = re.compile(r"plannet|plan-net|provider-directory", re.IGNORECASE)

# Shared multi-tenant FHIR vendor domains (not unique to a single payer)
SHARED_VENDOR_DOMAINS = {
    "1up.health",
    "safhir.io",
    "careevolution.com",
    "opala.tech",
    "onyxhealth.io",
    "interopx.com",
    "healthlx.com",
    "edifecs.com",
    "cognizant.com",
    "changehealthcare.com",
    "availity.com",
    "optum.com",
    "azurewebsites.net",
    "amazonaws.com",
    "googleapis.com",
    "cms.gov",
}

CORP_SUFFIX_RE = re.compile(
    r"\b(inc|incorporated|llc|llp|lp|corp|corporation|co|company|ltd|limited|"
    r"plc|pc|pa|pllc|na|fsb|trust|holdings|group|services|solutions)\b",
    re.IGNORECASE,
)


def log(msg: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", file=sys.stderr, flush=True)


def http_get_bytes(url: str, timeout: int = 30) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.geturl(), resp.read()


def stream_download_with_sha256(url: str, dest: Path, timeout: int = 120) -> dict[str, Any]:
    """Stream-download URL to dest while computing SHA-256 without loading into RAM."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    hasher = hashlib.sha256()
    total_bytes = 0
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        http_status = resp.status
        final_url = resp.geturl()
        with open(tmp_path, "wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                hasher.update(chunk)
                total_bytes += len(chunk)
    os.replace(tmp_path, dest)
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "url": url,
        "final_host": urllib.parse.urlparse(final_url).netloc,
        "http_status": http_status,
        "compressed_bytes": total_bytes,
        "sha256": hasher.hexdigest(),
        "download_seconds": elapsed,
        "reused_cache": False,
    }


def sha256_file(path: Path) -> tuple[int, str]:
    hasher = hashlib.sha256()
    total = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return total, hasher.hexdigest()


def iter_ndjson_zst(path: Path) -> Iterator[dict[str, Any]]:
    """Stream-decompress a .ndjson.zst file line-by-line into parsed JSON dicts."""
    if zstd is not None:
        dctx = zstd.ZstdDecompressor()
        with open(path, "rb") as raw_fh:
            with dctx.stream_reader(raw_fh, read_size=1024 * 1024) as reader:
                text_stream = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
                for line in text_stream:
                    line = line.strip()
                    if not line:
                        continue
                    yield json.loads(line)
        return

    zstd_bin = shutil.which("zstd")
    if not zstd_bin:
        raise RuntimeError("Neither Python 'zstandard' nor 'zstd' CLI is available.")
    proc = subprocess.Popen(
        [zstd_bin, "-dc", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1024 * 1024,
    )
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)
    finally:
        proc.stdout.close()
        stderr_out = proc.stderr.read() if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"zstd -dc failed ({rc}): {stderr_out.strip()}")


def extract_ref_id(ref_obj: Any, expected_type: str | None = None) -> str | None:
    """Extract resource ID from a FHIR Reference object or string."""
    if not ref_obj:
        return None
    ref_str = ref_obj.get("reference") if isinstance(ref_obj, dict) else str(ref_obj)
    if not ref_str or not isinstance(ref_str, str):
        return None
    ref_str = ref_str.strip()
    if ref_str.startswith("#"):
        return None
    # Handle urn:uuid:..., ResourceType/id, or full URL .../ResourceType/id
    parts = ref_str.rstrip("/").split("/")
    if expected_type and len(parts) >= 2:
        if parts[-2] == expected_type:
            return parts[-1]
        # Sometimes reference is just the ID or another resource type
        if parts[-2].startswith("http") or parts[-2].startswith("urn"):
            return parts[-1]
        return None
    return parts[-1] if parts else None


def normalize_name(name: str) -> str:
    s = name.lower().strip()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = CORP_SUFFIX_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_registrable_domain(url_or_host: str | None) -> str | None:
    if not url_or_host:
        return None
    s = url_or_host.strip()
    if "://" in s:
        host = urllib.parse.urlparse(s).hostname
    else:
        host = s.split("/")[0].split(":")[0]
    if not host:
        return None
    host = host.lower().strip(".")
    if not host or "." not in host:
        return None
    parts = host.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host


def extract_hostname(url_or_addr: str | None) -> str | None:
    if not url_or_addr or not isinstance(url_or_addr, str):
        return None
    s = url_or_addr.strip()
    if "://" in s:
        h = urllib.parse.urlparse(s).hostname
        return h.lower() if h else None
    if "@" in s:
        return s.split("@", 1)[1].strip().lower() or None
    return None


def step1_fetch_manifest_and_downloads(reuse_cache: bool) -> dict[str, Any]:
    log("Step 1: Fetching CMS downloads page, runtime config, and official manifest...")
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)

    # 1a. Fetch downloads page (SPA shell) and runtime-config.json
    page_status, _, page_bytes = http_get_bytes(CMS_DOWNLOADS_PAGE)
    page_html = page_bytes.decode("utf-8", errors="replace")

    manifest_url = CMS_DEFAULT_MANIFEST_URL
    try:
        rc_status, _, rc_bytes = http_get_bytes(CMS_RUNTIME_CONFIG_URL)
        if rc_status == 200:
            rc_data = json.loads(rc_bytes.decode("utf-8"))
            cfg_manifest = rc_data.get("dataDownloadsManifestUrl")
            if cfg_manifest:
                manifest_url = urllib.parse.urljoin(CMS_DOWNLOADS_PAGE, cfg_manifest)
    except Exception as exc:
        log(f"  Warning: runtime-config fetch failed ({exc}); using default manifest URL")

    # Fallback: scan downloads HTML for manifest link if needed
    if not manifest_url:
        m = re.search(r'href=["\']([^"\']*manifest\.json[^"\']*)["\']', page_html, re.I)
        if m:
            manifest_url = urllib.parse.urljoin(CMS_DOWNLOADS_PAGE, m.group(1))

    m_status, m_final_url, m_bytes = http_get_bytes(manifest_url)
    manifest_path = AUDIT_DIR / "manifest.json"
    manifest_path.write_bytes(m_bytes)
    manifest = json.loads(m_bytes.decode("utf-8"))
    manifest_sha256 = hashlib.sha256(m_bytes).hexdigest()

    release_date = (
        manifest.get("generated_at")
        or manifest.get("release_date")
        or manifest.get("releaseDate")
        or "unknown"
    )
    schema_version = (
        manifest.get("schema_version")
        or manifest.get("schemaVersion")
        or manifest.get("version")
        or None
    )
    compression_algo = manifest.get("compression_algorithm") or "zstd"

    files_map = manifest.get("files") or {}
    target_downloads: dict[str, dict[str, Any]] = {}

    # Match ONLY Organization, Endpoint, and InsurancePlan (never Practitioner, etc.)
    for resource_name in TARGET_RESOURCES:
        matched_key = None
        matched_meta = None
        pattern = re.compile(rf"(?:^|\d+-){re.escape(resource_name)}(?:_\d{{4}}-\d{{2}}-\d{{2}}_\d{{4}})?\.ndjson$", re.I)
        for fname, fmeta in files_map.items():
            if pattern.search(fname):
                matched_key = fname
                matched_meta = fmeta if isinstance(fmeta, dict) else {}
                break

        if not matched_key:
            raise RuntimeError(f"Could not find {resource_name} in CMS manifest files: {list(files_map.keys())}")

        zst_filename = matched_key if matched_key.endswith(".zst") else f"{matched_key}.zst"
        direct_url = (
            matched_meta.get("url")
            or matched_meta.get("download_url")
            or urllib.parse.urljoin(manifest_url, zst_filename)
        )
        manifest_checksum = (
            matched_meta.get("sha256")
            or matched_meta.get("checksum")
            or matched_meta.get("sha256_compressed")
        )
        expected_compressed_bytes = matched_meta.get("compressed_bytes")
        expected_original_bytes = matched_meta.get("original_bytes")

        dest_path = AUDIT_DIR / zst_filename
        if reuse_cache and dest_path.exists() and (
            expected_compressed_bytes is None or dest_path.stat().st_size == expected_compressed_bytes
        ):
            log(f"  Reusing cached {dest_path.name} ({dest_path.stat().st_size:,} bytes)")
            local_bytes, local_sha = sha256_file(dest_path)
            dl_info = {
                "url": direct_url,
                "final_host": "cached",
                "http_status": 200,
                "compressed_bytes": local_bytes,
                "sha256": local_sha,
                "download_seconds": 0.0,
                "reused_cache": True,
            }
        else:
            log(f"  Downloading {zst_filename} ({expected_compressed_bytes or 0:,} compressed bytes)...")
            dl_info = stream_download_with_sha256(direct_url, dest_path)

        size_matches = (
            expected_compressed_bytes is not None
            and dl_info["compressed_bytes"] == expected_compressed_bytes
        )
        if manifest_checksum:
            checksum_status = (
                "matched"
                if dl_info["sha256"].lower() == str(manifest_checksum).lower()
                else "MISMATCH"
            )
        else:
            checksum_status = (
                "manifest_omits_sha256 (compressed_bytes matched)"
                if size_matches
                else "manifest_omits_sha256 (compressed_bytes MISMATCH)"
            )

        target_downloads[resource_name] = {
            "manifest_key": matched_key,
            "local_path": str(dest_path),
            "url": dl_info["url"],
            "http_status": dl_info["http_status"],
            "compressed_bytes": dl_info["compressed_bytes"],
            "manifest_compressed_bytes": expected_compressed_bytes,
            "manifest_original_bytes": expected_original_bytes,
            "local_sha256": dl_info["sha256"],
            "manifest_checksum": manifest_checksum,
            "checksum_verification": checksum_status,
            "compressed_bytes_match": size_matches,
            "download_seconds": dl_info["download_seconds"],
        }

    # 1c. Live FHIR API _summary=count checks
    log("  Running live FHIR API count checks...")
    live_counts: dict[str, dict[str, Any]] = {}
    for resource_name in ("Organization", "InsurancePlan", "Endpoint"):
        count_url = f"{CMS_FHIR_BASE}/{resource_name}?_summary=count"
        try:
            st, _, body = http_get_bytes(count_url, timeout=30)
            payload = json.loads(body.decode("utf-8"))
            live_counts[resource_name] = {
                "url": count_url,
                "http_status": st,
                "total": payload.get("total"),
            }
        except Exception as exc:
            live_counts[resource_name] = {
                "url": count_url,
                "http_status": None,
                "total": None,
                "error": str(exc),
            }

    return {
        "downloads_page_url": CMS_DOWNLOADS_PAGE,
        "downloads_page_http_status": page_status,
        "manifest_url": manifest_url,
        "manifest_final_url": m_final_url,
        "manifest_http_status": m_status,
        "manifest_sha256": manifest_sha256,
        "release_date": release_date,
        "schema_version": schema_version,
        "compression_algorithm": compression_algo,
        "manifest_total_files": len(files_map),
        "manifest_file_keys": sorted(files_map.keys()),
        "downloads": target_downloads,
        "live_fhir_counts": live_counts,
    }


def step2_audit_insurance_plans(
    path: Path,
) -> tuple[dict[str, Any], set[str], set[str], set[str], dict[str, set[str]], Counter[str]]:
    log(f"Step 2: Streaming {path.name}...")
    total = 0
    status_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    owned_by_org_ids: set[str] = set()
    administered_by_org_ids: set[str] = set()
    ip_endpoint_ids: set[str] = set()
    ip_endpoint_to_orgs: dict[str, set[str]] = defaultdict(set)
    ip_endpoint_plan_counts: Counter[str] = Counter()
    plans_with_top_endpoint = 0
    plans_with_nested_endpoint = 0
    plans_with_any_endpoint = 0
    sample_endpoint_refs: list[dict[str, Any]] = []
    plan_names_norm: set[str] = set()

    for res in iter_ndjson_zst(path):
        total += 1
        status_counts[str(res.get("status") or "<missing>")] += 1

        # Names & aliases for 116-payer cross-match
        name = res.get("name")
        if isinstance(name, str) and name.strip():
            n = normalize_name(name)
            if n:
                plan_names_norm.add(n)
        for al in res.get("alias") or []:
            if isinstance(al, str) and al.strip():
                n = normalize_name(al)
                if n:
                    plan_names_norm.add(n)

        # Types
        types = res.get("type") or []
        if not types:
            type_counts["<missing>"] += 1
        else:
            for t in types:
                codings = t.get("coding") or []
                if codings:
                    for c in codings:
                        code = c.get("code") or "<no-code>"
                        disp = c.get("display") or ""
                        label = f"{code} ({disp})" if disp else code
                        type_counts[label] += 1
                elif t.get("text"):
                    type_counts[str(t["text"])] += 1

        # ownedBy / administeredBy
        plan_org_ids: list[str] = []
        ob_id = extract_ref_id(res.get("ownedBy"), "Organization")
        if ob_id:
            owned_by_org_ids.add(ob_id)
            plan_org_ids.append(ob_id)
        ab_id = extract_ref_id(res.get("administeredBy"), "Organization")
        if ab_id:
            administered_by_org_ids.add(ab_id)
            plan_org_ids.append(ab_id)

        # Endpoints (top-level or nested in plan / network / coverage)
        has_top = False
        has_nested = False

        top_eps = res.get("endpoint") or []
        if top_eps:
            has_top = True
            for ep_ref in top_eps:
                ep_id = extract_ref_id(ep_ref, "Endpoint")
                if ep_id:
                    ip_endpoint_ids.add(ep_id)
                    ip_endpoint_plan_counts[ep_id] += 1
                    for oid in plan_org_ids:
                        ip_endpoint_to_orgs[ep_id].add(oid)
                if len(sample_endpoint_refs) < 20:
                    sample_endpoint_refs.append({
                        "insurance_plan_id": res.get("id"),
                        "insurance_plan_name": name,
                        "location": "top-level.endpoint",
                        "reference": ep_ref,
                    })

        for nested_field in ("plan", "network", "coverage"):
            nested_items = res.get(nested_field) or []
            for item in nested_items:
                if not isinstance(item, dict):
                    continue
                n_eps = item.get("endpoint") or []
                if n_eps:
                    has_nested = True
                    for ep_ref in n_eps:
                        ep_id = extract_ref_id(ep_ref, "Endpoint")
                        if ep_id:
                            ip_endpoint_ids.add(ep_id)
                            ip_endpoint_plan_counts[ep_id] += 1
                            for oid in plan_org_ids:
                                ip_endpoint_to_orgs[ep_id].add(oid)
                        if len(sample_endpoint_refs) < 20:
                            sample_endpoint_refs.append({
                                "insurance_plan_id": res.get("id"),
                                "insurance_plan_name": name,
                                "location": f"{nested_field}.endpoint",
                                "reference": ep_ref,
                            })

        if has_top:
            plans_with_top_endpoint += 1
        if has_nested:
            plans_with_nested_endpoint += 1
        if has_top or has_nested:
            plans_with_any_endpoint += 1

    referenced_org_ids = owned_by_org_ids | administered_by_org_ids
    summary = {
        "total_insurance_plans": total,
        "status_distribution": dict(status_counts.most_common()),
        "type_distribution": dict(type_counts.most_common(30)),
        "distinct_owned_by_org_ids": len(owned_by_org_ids),
        "distinct_administered_by_org_ids": len(administered_by_org_ids),
        "distinct_referenced_org_ids_union": len(referenced_org_ids),
        "plans_with_top_level_endpoint": plans_with_top_endpoint,
        "plans_with_nested_endpoint": plans_with_nested_endpoint,
        "plans_with_any_endpoint": plans_with_any_endpoint,
        "distinct_endpoint_ids_referenced": len(ip_endpoint_ids),
        "sample_endpoint_references": sample_endpoint_refs,
    }
    log(
        f"  InsurancePlan done: {total:,} plans, {len(referenced_org_ids):,} distinct orgs, "
        f"{plans_with_any_endpoint:,} plans with endpoint refs"
    )
    return (
        summary,
        referenced_org_ids,
        ip_endpoint_ids,
        plan_names_norm,
        ip_endpoint_to_orgs,
        ip_endpoint_plan_counts,
    )


def step3_audit_organizations(
    path: Path,
    ip_referenced_org_ids: set[str],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], set[str]]:
    log(f"Step 3: Streaming {path.name} (filtering to payer/insurer & InsurancePlan orgs)...")
    t0 = time.monotonic()
    total = 0
    total_orgs_with_endpoint = 0
    type_counts: Counter[str] = Counter()
    payer_orgs: dict[str, dict[str, Any]] = {}
    payer_org_endpoint_ids: set[str] = set()
    payer_orgs_with_endpoint = 0
    payer_orgs_by_type_only = 0
    payer_orgs_by_ip_ref_only = 0
    payer_orgs_by_both = 0

    for res in iter_ndjson_zst(path):
        total += 1
        if total % 500_000 == 0:
            log(f"  ...scanned {total:,} Organization records ({time.monotonic() - t0:.1f}s)")

        org_id = res.get("id") or ""
        eps = res.get("endpoint") or []
        if eps:
            total_orgs_with_endpoint += 1

        is_payer_type = False
        org_type_labels: list[str] = []
        types = res.get("type") or []
        if not types:
            type_counts["<missing>"] += 1
        else:
            for t in types:
                codings = t.get("coding") or []
                if codings:
                    for c in codings:
                        code = (c.get("code") or "").strip()
                        disp = (c.get("display") or "").strip()
                        label = f"{code} ({disp})" if disp else (code or "<no-code>")
                        type_counts[label] += 1
                        org_type_labels.append(label)
                        if code.lower() in STRICT_PAYER_TYPE_CODES or (
                            disp and PAYER_TYPE_DISPLAY_RE.search(disp)
                        ):
                            is_payer_type = True
                elif t.get("text"):
                    txt = str(t["text"]).strip()
                    type_counts[txt] += 1
                    org_type_labels.append(txt)
                    if PAYER_TYPE_DISPLAY_RE.search(txt):
                        is_payer_type = True

        is_ip_ref = org_id in ip_referenced_org_ids
        if is_payer_type or is_ip_ref:
            if is_payer_type and is_ip_ref:
                payer_orgs_by_both += 1
            elif is_payer_type:
                payer_orgs_by_type_only += 1
            else:
                payer_orgs_by_ip_ref_only += 1

            ep_ids: list[str] = []
            for ep_ref in eps:
                eid = extract_ref_id(ep_ref, "Endpoint")
                if eid:
                    ep_ids.append(eid)
                    payer_org_endpoint_ids.add(eid)
            if ep_ids:
                payer_orgs_with_endpoint += 1

            payer_orgs[org_id] = {
                "id": org_id,
                "name": res.get("name") or "",
                "alias": [a for a in (res.get("alias") or []) if isinstance(a, str)],
                "types": org_type_labels,
                "endpoint_refs": ep_ids,
                "from_payer_type": is_payer_type,
                "from_insurance_plan": is_ip_ref,
            }

    elapsed = round(time.monotonic() - t0, 2)
    summary = {
        "total_organizations": total,
        "scan_seconds": elapsed,
        "all_orgs_with_endpoint_ref": total_orgs_with_endpoint,
        "top_type_codings": dict(type_counts.most_common(30)),
        "payer_or_ip_referenced_orgs_total": len(payer_orgs),
        "payer_orgs_by_type_only": payer_orgs_by_type_only,
        "payer_orgs_by_ip_ref_only": payer_orgs_by_ip_ref_only,
        "payer_orgs_by_both": payer_orgs_by_both,
        "payer_orgs_with_populated_endpoint": payer_orgs_with_endpoint,
        "distinct_endpoint_ids_referenced_by_payer_orgs": len(payer_org_endpoint_ids),
        "sample_payer_orgs": [
            {
                "id": o["id"],
                "name": o["name"],
                "types": o["types"][:3],
                "endpoint_count": len(o["endpoint_refs"]),
            }
            for o in list(payer_orgs.values())[:15]
        ],
    }
    log(
        f"  Organization done: {total:,} orgs in {elapsed}s; "
        f"{len(payer_orgs):,} payer/IP-ref orgs; "
        f"{payer_orgs_with_endpoint:,} with populated endpoint refs"
    )
    return summary, payer_orgs, payer_org_endpoint_ids


def extract_endpoint_searchable_text(res: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    """Return (combined searchable text, payloadType labels, extension URLs + values)."""
    parts: list[str] = []
    addr = res.get("address")
    if isinstance(addr, str) and addr:
        parts.append(addr)
    name = res.get("name")
    if isinstance(name, str) and name:
        parts.append(name)

    payload_labels: list[str] = []
    for pt in res.get("payloadType") or []:
        codings = pt.get("coding") or []
        if codings:
            for c in codings:
                code = (c.get("code") or "").strip()
                disp = (c.get("display") or "").strip()
                sys_url = (c.get("system") or "").strip()
                label = f"{code} ({disp})" if disp else (code or "<no-code>")
                payload_labels.append(label)
                parts.extend([code, disp, sys_url])
        if pt.get("text"):
            txt = str(pt["text"]).strip()
            payload_labels.append(txt)
            parts.append(txt)

    meta = res.get("meta") or {}
    for prof in meta.get("profile") or []:
        if isinstance(prof, str):
            parts.append(prof)

    ext_urls: list[str] = []

    def walk_ext(exts: Any) -> None:
        if not isinstance(exts, list):
            return
        for ex in exts:
            if not isinstance(ex, dict):
                continue
            u = ex.get("url")
            if isinstance(u, str):
                ext_urls.append(u)
                parts.append(u)
            for k, v in ex.items():
                if k == "extension":
                    walk_ext(v)
                elif k.startswith("value"):
                    if isinstance(v, str):
                        parts.append(v)
                    elif isinstance(v, dict):
                        parts.append(json.dumps(v, ensure_ascii=False))

    walk_ext(res.get("extension"))
    return " ".join(p for p in parts if p), payload_labels, ext_urls


def classify_payer_endpoint_url(addr: str) -> str:
    a = (addr or "").lower()
    if any(
        k in a
        for k in (
            "priorauth",
            "prior-auth",
            "prior_auth",
            "cds-services",
            "cdshooks",
            "cds-hooks",
            "claim/$submit",
            "fhirpa",
            "/pas",
            "/crd",
            "/dtr",
            "coverage-requirements",
        )
    ):
        return "epa_prior_auth_or_cds"
    if any(k in a for k in ("provider-directory", "providerdirectory", "plannet", "plan-net", "provdir", "pdfhir")):
        return "provider_directory_plannet"
    if any(k in a for k in ("index.json", "manifest", "mpf", "cms-hpms")):
        return "mpf_or_bulk_manifest"
    if any(k in a for k in ("provideraccess", "provider-access", "provider_access")):
        return "provider_access_api"
    if any(k in a for k in ("payer-to-payer", "payer2payer", "p2p")):
        return "payer_to_payer_api"
    if any(k in a for k in ("patientaccess", "patient-access", "carin-bb", "bluebutton")):
        return "patient_access_api"
    return "other_fhir_or_unknown"


def step4_audit_endpoints(
    path: Path,
    payer_orgs: dict[str, dict[str, Any]],
    path1_endpoint_ids: set[str],
    ep_to_payer_org_ids: dict[str, set[str]],
    ip_endpoint_plan_counts: Counter[str],
) -> tuple[dict[str, Any], set[str], dict[str, list[dict[str, Any]]]]:
    log(f"Step 4: Streaming {path.name} and running 3-way cross-join...")
    t0 = time.monotonic()

    total = 0
    status_counts: Counter[str] = Counter()
    conn_type_counts: Counter[str] = Counter()
    payload_type_counts: Counter[str] = Counter()
    ext_url_counts: Counter[str] = Counter()
    ndh_ig_ext_counts: Counter[str] = Counter()
    fhir_rest_domains: Counter[str] = Counter()
    all_fhir_rest_hostnames: set[str] = set()
    plannet_match_count = 0
    plannet_samples: list[dict[str, Any]] = []

    # 3-way paths
    path1_matches: list[dict[str, Any]] = []
    path1_total = 0
    path1_category_counts: Counter[str] = Counter()
    path1_epa_endpoints: list[dict[str, Any]] = []
    path2_matches: list[dict[str, Any]] = []
    path2_total = 0
    path3_matches: list[dict[str, Any]] = []
    path3_total = 0
    path3_fhir_rest_total = 0
    path3_fhir_rest_matches: list[dict[str, Any]] = []
    path3_by_signal: Counter[str] = Counter()
    path3_by_conn_type: Counter[str] = Counter()
    path3_fhir_by_signal: Counter[str] = Counter()

    # Track union of ePA/payer endpoints for deduped count & 116-payer matching
    union_matched_ids: set[str] = set()
    epa_confirmed_endpoints: list[dict[str, Any]] = []

    for res in iter_ndjson_zst(path):
        total += 1
        if total % 300_000 == 0:
            log(f"  ...scanned {total:,} Endpoint records ({time.monotonic() - t0:.1f}s)")

        ep_id = res.get("id") or ""
        status_counts[str(res.get("status") or "<missing>")] += 1

        ct = res.get("connectionType") or {}
        ct_code = (ct.get("code") or "").strip() if isinstance(ct, dict) else ""
        ct_disp = (ct.get("display") or "").strip() if isinstance(ct, dict) else ""
        ct_label = f"{ct_code} ({ct_disp})" if ct_disp else (ct_code or "<missing>")
        conn_type_counts[ct_label] += 1

        is_fhir_rest = ct_code.lower() == "hl7-fhir-rest"
        addr = res.get("address") or ""
        if is_fhir_rest and addr:
            host = extract_hostname(addr)
            if host:
                fhir_rest_domains[host] += 1
                all_fhir_rest_hostnames.add(host)

        searchable, payload_labels, ext_urls = extract_endpoint_searchable_text(res)
        if not payload_labels:
            payload_type_counts["<missing>"] += 1
        else:
            for pl in payload_labels:
                payload_type_counts[pl] += 1

        for u in ext_urls:
            ext_url_counts[u] += 1
            ul = u.lower()
            if any(k in ul for k in ("usecase", "supportedig", "associated-servers", "ndh", "fhir-ig", "ig")):
                ndh_ig_ext_counts[u] += 1

        # Managing org resolution (and fallback to referencing payer orgs)
        morg_ref = res.get("managingOrganization") or {}
        morg_id = extract_ref_id(morg_ref, "Organization")
        morg_name = None
        if morg_id and morg_id in payer_orgs:
            morg_name = payer_orgs[morg_id]["name"]
        elif isinstance(morg_ref, dict):
            morg_name = morg_ref.get("display") or morg_ref.get("reference")

        ref_org_ids = sorted(ep_to_payer_org_ids.get(ep_id, set()))
        ref_org_names = [
            payer_orgs[oid]["name"]
            for oid in ref_org_ids
            if oid in payer_orgs and payer_orgs[oid]["name"]
        ]

        def make_sample(matched_signals: list[str] | None = None) -> dict[str, Any]:
            rec: dict[str, Any] = {
                "id": ep_id,
                "name": res.get("name"),
                "status": res.get("status"),
                "managingOrganization_id": morg_id,
                "managingOrganization_name": morg_name or (ref_org_names[0] if ref_org_names else None),
                "referencing_payer_org_count": len(ref_org_ids),
                "referencing_insurance_plan_count": ip_endpoint_plan_counts.get(ep_id, 0),
                "connectionType": ct_label,
                "address": addr,
                "payloadType": payload_labels[:5],
            }
            if matched_signals is not None:
                rec["matched_signals"] = matched_signals
            return rec

        # Plan-Net / directory check
        if PLANNET_RE.search(searchable):
            plannet_match_count += 1
            if len(plannet_samples) < 15:
                plannet_samples.append(make_sample())

        # Path 1: referenced by InsurancePlan.endpoint or payer Organization.endpoint
        in_path1 = ep_id in path1_endpoint_ids
        if in_path1:
            path1_total += 1
            union_matched_ids.add(ep_id)
            cat = classify_payer_endpoint_url(addr)
            path1_category_counts[cat] += 1
            if len(path1_matches) < 50:
                path1_matches.append(make_sample())
            if cat == "epa_prior_auth_or_cds":
                s = make_sample(["path1_epa_url"])
                path1_epa_endpoints.append(s)
                epa_confirmed_endpoints.append(s)

        # Path 2: managingOrganization matches a payer/insurer Organization ID
        in_path2 = bool(morg_id and morg_id in payer_orgs)
        if in_path2:
            path2_total += 1
            union_matched_ids.add(ep_id)
            if len(path2_matches) < 50:
                path2_matches.append(make_sample())

        # Path 3: ePA / CMS-0057-F signal matches
        signals_hit = [name for name, pat in EPA_SIGNAL_PATTERNS if pat.search(searchable)]
        if signals_hit:
            path3_total += 1
            union_matched_ids.add(ep_id)
            path3_by_conn_type[ct_label] += 1
            for sig in signals_hit:
                path3_by_signal[sig] += 1
            sample = make_sample(signals_hit)
            if len(path3_matches) < 50:
                path3_matches.append(sample)
            if is_fhir_rest:
                path3_fhir_rest_total += 1
                for sig in signals_hit:
                    path3_fhir_by_signal[sig] += 1
                if len(path3_fhir_rest_matches) < 50:
                    path3_fhir_rest_matches.append(sample)
                # Confirmed ePA (excluding vendor-only safhir matches unless also ePA URL)
                non_vendor_sigs = [s for s in signals_hit if s not in ("safhir", "availity", "onyx")]
                if non_vendor_sigs and not any(e["id"] == ep_id for e in epa_confirmed_endpoints):
                    epa_confirmed_endpoints.append(sample)

    elapsed = round(time.monotonic() - t0, 2)
    summary = {
        "total_endpoints": total,
        "scan_seconds": elapsed,
        "status_distribution": dict(status_counts.most_common()),
        "connection_type_breakdown": dict(conn_type_counts.most_common()),
        "top_20_payload_types": dict(payload_type_counts.most_common(20)),
        "extension_url_counts": dict(ext_url_counts.most_common(25)),
        "ndh_ig_extension_counts": dict(ndh_ig_ext_counts.most_common(25)),
        "plannet_directory_matches": plannet_match_count,
        "plannet_directory_samples": plannet_samples[:10],
        "top_20_fhir_rest_domains": dict(fhir_rest_domains.most_common(20)),
        "paths": {
            "path1_referenced_by_payer_org_or_insurance_plan": {
                "count": path1_total,
                "url_category_breakdown": dict(path1_category_counts.most_common()),
                "epa_prior_auth_or_cds_count": len(path1_epa_endpoints),
                "epa_prior_auth_or_cds_endpoints": path1_epa_endpoints,
                "samples": path1_matches,
            },
            "path2_managing_org_is_payer_org": {
                "count": path2_total,
                "samples": path2_matches,
            },
            "path3_epa_signal_matches": {
                "total_count": path3_total,
                "fhir_rest_count": path3_fhir_rest_total,
                "by_connection_type": dict(path3_by_conn_type.most_common()),
                "by_signal_all": dict(path3_by_signal.most_common()),
                "by_signal_fhir_rest": dict(path3_fhir_by_signal.most_common()),
                "samples_all": path3_matches,
                "samples_fhir_rest": path3_fhir_rest_matches,
            },
            "confirmed_fhir_epa_endpoints_count": len(epa_confirmed_endpoints),
            "confirmed_fhir_epa_endpoints": epa_confirmed_endpoints,
            "union_distinct_endpoints_across_3_paths": len(union_matched_ids),
        },
    }
    log(
        f"  Endpoint done: {total:,} endpoints in {elapsed}s; "
        f"Path1={path1_total} (ePA={len(path1_epa_endpoints)}), Path2={path2_total}, "
        f"Path3={path3_total} (FHIR-REST={path3_fhir_rest_total}), "
        f"Confirmed ePA={len(epa_confirmed_endpoints)}, Plan-Net={plannet_match_count}"
    )
    return summary, all_fhir_rest_hostnames, {
        "path1": path1_matches,
        "path2": path2_matches,
        "path3_fhir": path3_fhir_rest_matches,
        "confirmed_epa": epa_confirmed_endpoints,
    }


def step4b_crossmatch_116_payers(
    dataset_path: Path,
    payer_orgs: dict[str, dict[str, Any]],
    plan_names_norm: set[str],
    fhir_rest_hostnames: set[str],
    epa_samples: dict[str, list[dict[str, Any]]],
    ep_to_payer_org_ids: dict[str, set[str]],
) -> dict[str, Any]:
    log("Step 4b: Cross-matching CMS NDH against 116 deep-audited payers in web/data/dataset.json...")
    with open(dataset_path, encoding="utf-8") as f:
        dataset = json.load(f)

    payers = dataset.get("payers") or []

    # Build lookup indexes from CMS NDH payer_orgs
    ndh_org_name_to_ids: dict[str, list[str]] = defaultdict(list)
    for oid, o in payer_orgs.items():
        for raw_name in [o["name"], *o["alias"]]:
            nn = normalize_name(raw_name)
            if len(nn) >= 4:
                ndh_org_name_to_ids[nn].append(oid)

    # Registrable domains among hl7-fhir-rest endpoints
    fhir_rest_reg_domains: set[str] = set()
    for h in fhir_rest_hostnames:
        rd = extract_registrable_domain(h)
        if rd:
            fhir_rest_reg_domains.add(rd)

    # Map confirmed ePA endpoints -> referencing payer Organization IDs & domains
    confirmed_epa = epa_samples.get("confirmed_epa", [])
    epa_org_id_to_eps: dict[str, list[str]] = defaultdict(list)
    epa_domain_to_eps: dict[str, list[str]] = defaultdict(list)
    for ep in confirmed_epa:
        ep_id = ep["id"]
        addr = ep.get("address") or ""
        if ep.get("managingOrganization_id"):
            epa_org_id_to_eps[ep["managingOrganization_id"]].append(addr)
        for oid in ep_to_payer_org_ids.get(ep_id, set()):
            epa_org_id_to_eps[oid].append(addr)
        rd = extract_registrable_domain(addr)
        if rd:
            epa_domain_to_eps[rd].append(addr)

    matched_by_org_name = 0
    matched_by_ip_name = 0
    matched_by_endpoint_domain = 0
    matched_any = 0
    matched_with_epa_endpoint = 0
    matched_payers_sample: list[dict[str, Any]] = []
    epa_matched_payers: list[dict[str, Any]] = []

    for p in payers:
        pid = p.get("payer_id")
        dname = p.get("display_name") or ""
        parent = p.get("parent_org") or ""
        aliases = p.get("plan_aliases") or []

        candidate_names: set[str] = set()
        for raw in [dname, parent, *aliases]:
            if isinstance(raw, str) and raw.strip():
                nn = normalize_name(raw)
                if len(nn) >= 5:
                    candidate_names.add(nn)

        org_hits: set[str] = set()
        for cn in candidate_names:
            if cn in ndh_org_name_to_ids:
                org_hits.update(ndh_org_name_to_ids[cn])

        ip_hit = any(cn in plan_names_norm for cn in candidate_names)

        # Check payer-specific domains (excluding shared vendor domains)
        payer_domains: set[str] = set()
        all_payer_domains: set[str] = set()
        for url_field in ("plannet_base_url", "developer_portal_url", "bulk_publish_url"):
            rd = extract_registrable_domain(p.get(url_field))
            if rd:
                all_payer_domains.add(rd)
                if rd not in SHARED_VENDOR_DOMAINS:
                    payer_domains.add(rd)

        domain_hits = sorted(payer_domains & fhir_rest_reg_domains)

        has_org = bool(org_hits)
        has_dom = bool(domain_hits)
        if has_org:
            matched_by_org_name += 1
        if ip_hit:
            matched_by_ip_name += 1
        if has_dom:
            matched_by_endpoint_domain += 1

        if has_org or ip_hit or has_dom:
            matched_any += 1
            if len(matched_payers_sample) < 25:
                matched_payers_sample.append({
                    "payer_id": pid,
                    "display_name": dname,
                    "via_org_name": has_org,
                    "via_insurance_plan_name": ip_hit,
                    "via_fhir_endpoint_domain": domain_hits,
                    "matched_ndh_org_count": len(org_hits),
                })

        # Check if this payer has a confirmed ePA endpoint in CMS NDH via org linkage or domain
        matched_epa_urls: set[str] = set()
        for oid in org_hits:
            matched_epa_urls.update(epa_org_id_to_eps.get(oid, []))
        for rd in all_payer_domains:
            if rd in epa_domain_to_eps:
                matched_epa_urls.update(epa_domain_to_eps[rd])

        if matched_epa_urls:
            matched_with_epa_endpoint += 1
            epa_matched_payers.append({
                "payer_id": pid,
                "display_name": dname,
                "epa_endpoint_addresses": sorted(matched_epa_urls),
            })

    return {
        "total_deep_audited_payers": len(payers),
        "present_in_cms_ndh_any": matched_any,
        "matched_via_payer_org_name": matched_by_org_name,
        "matched_via_insurance_plan_name": matched_by_ip_name,
        "matched_via_fhir_endpoint_domain": matched_by_endpoint_domain,
        "with_populated_epa_endpoint_in_cms_ndh": matched_with_epa_endpoint,
        "epa_matched_payers": epa_matched_payers,
        "sample_overlapping_payers": matched_payers_sample,
    }


def print_markdown_report(summary: dict[str, Any]) -> None:
    s1 = summary["step1_manifest_and_downloads"]
    s2 = summary["step2_insurance_plan"]
    s3 = summary["step3_organization"]
    s4 = summary["step4_endpoint"]
    s4b = summary["step4b_116_payer_overlap"]

    print("\n# CMS National Provider Directory (NPD / NDH) Empirical ePA Audit\n")
    print(f"- **Audit Timestamp (UTC):** `{summary['audited_at_utc']}`")
    print(f"- **CMS Release Date:** `{s1['release_date']}`")
    print(f"- **Manifest URL:** `{s1['manifest_url']}` (HTTP {s1['manifest_http_status']})")
    print(f"- **Schema Version:** `{s1['schema_version'] or 'not specified in manifest'}`")
    print()

    print("## 1. Bulk File Verification & Live API vs. Bulk Counts\n")
    print("| Resource | Bulk Count | Live FHIR Count | Delta | Compressed Size | Local SHA-256 (first 16) | Checksum Verification |")
    print("| --- | ---: | ---: | ---: | ---: | --- | --- |")
    bulk_counts = {
        "Organization": s3["total_organizations"],
        "InsurancePlan": s2["total_insurance_plans"],
        "Endpoint": s4["total_endpoints"],
    }
    for res in ("Organization", "InsurancePlan", "Endpoint"):
        dl = s1["downloads"][res]
        live = s1["live_fhir_counts"][res].get("total")
        bulk = bulk_counts[res]
        delta = (live - bulk) if isinstance(live, int) else "N/A"
        delta_str = f"{delta:+,}" if isinstance(delta, int) else str(delta)
        live_str = f"{live:,}" if isinstance(live, int) else "error"
        mb = dl["compressed_bytes"] / (1024 * 1024)
        print(
            f"| `{res}` | {bulk:,} | {live_str} | {delta_str} | "
            f"{mb:.2f} MB | `{dl['local_sha256'][:16]}...` | {dl['checksum_verification']} |"
        )
    print()

    print("## 2. Endpoint `connectionType` Breakdown\n")
    print("| `connectionType` | Count | Share |")
    print("| --- | ---: | ---: |")
    tot_ep = max(1, s4["total_endpoints"])
    for ct, cnt in s4["connection_type_breakdown"].items():
        print(f"| `{ct}` | {cnt:,} | {cnt / tot_ep * 100:.2f}% |")
    print()

    print("## 3. Payer & ePA Endpoint Audit Summary\n")
    p1 = s4["paths"]["path1_referenced_by_payer_org_or_insurance_plan"]
    p2 = s4["paths"]["path2_managing_org_is_payer_org"]
    p3 = s4["paths"]["path3_epa_signal_matches"]
    confirmed = s4["paths"]["confirmed_fhir_epa_endpoints"]
    print("| Metric | Count |")
    print("| --- | ---: |")
    print(f"| Total `InsurancePlan` resources | {s2['total_insurance_plans']:,} |")
    print(f"| `InsurancePlan` resources with populated `endpoint` (top-level or nested) | {s2['plans_with_any_endpoint']:,} |")
    print(f"| Distinct `Organization` IDs referenced by `InsurancePlan` (`ownedBy` / `administeredBy`) | {s2['distinct_referenced_org_ids_union']:,} |")
    print(f"| Payer/insurer or `InsurancePlan`-referenced `Organization` records | {s3['payer_or_ip_referenced_orgs_total']:,} |")
    print(f"| Payer `Organization` records with populated `Organization.endpoint` | {s3['payer_orgs_with_populated_endpoint']:,} |")
    print(f"| **Path 1:** Endpoints referenced by `InsurancePlan.endpoint` or payer `Organization.endpoint` | {p1['count']:,} |")
    print(f"| **Path 2:** Endpoints whose `managingOrganization` is a payer/insurer `Organization` | {p2['count']:,} |")
    print(f"| **Path 3 (All):** Endpoints matching ePA / CMS-0057-F signals (all `connectionType`s) | {p3['total_count']:,} |")
    print(f"| **Path 3 (`hl7-fhir-rest`):** FHIR REST endpoints matching ePA / CMS-0057-F signals | {p3['fhir_rest_count']:,} |")
    print(f"| **Confirmed FHIR ePA Endpoints (Prior Auth / CRD / DTR / PAS)** | **{len(confirmed):,}** |")
    print(f"| Plan-Net / provider-directory endpoint matches | {s4['plannet_directory_matches']:,} |")
    print(f"| Open Lantern 116 deep-audited payers appearing in CMS NDH (any match) | {s4b['present_in_cms_ndh_any']:,} / {s4b['total_deep_audited_payers']} |")
    print(f"| Open Lantern 116 deep-audited payers with populated ePA endpoint in CMS NDH | {s4b['with_populated_epa_endpoint_in_cms_ndh']:,} / {s4b['total_deep_audited_payers']} |")
    print()

    print("### Path 1 Payer Endpoint URL Categories (776 Payer-Linked Endpoints)\n")
    print("| URL Category | Count |")
    print("| --- | ---: |")
    for cat, cnt in p1["url_category_breakdown"].items():
        print(f"| `{cat}` | {cnt:,} |")
    print()

    if p3["by_signal_all"]:
        print("### Path 3 Signal Breakdown\n")
        print("| Signal | All Endpoints | `hl7-fhir-rest` Only |")
        print("| --- | ---: | ---: |")
        for sig, cnt in p3["by_signal_all"].items():
            fcnt = p3["by_signal_fhir_rest"].get(sig, 0)
            print(f"| `{sig}` | {cnt:,} | {fcnt:,} |")
        print()

    def print_samples(title: str, rows: list[dict[str, Any]], max_rows: int = 50) -> None:
        if not rows:
            return
        shown = rows[:max_rows]
        print(f"### {title} (showing {len(shown)} sample{'s' if len(shown) != 1 else ''})\n")
        print("| Endpoint ID | Name | Referencing / Managing Org | Plans | `connectionType` | Address | `payloadType` |")
        print("| --- | --- | --- | ---: | --- | --- | --- |")
        for r in shown:
            pt = ", ".join(r.get("payloadType") or [])[:40]
            name = str(r.get("name") or "")[:30].replace("|", "/")
            morg = str(r.get("managingOrganization_name") or r.get("managingOrganization_id") or "")[:40].replace("|", "/")
            plans = r.get("referencing_insurance_plan_count", 0)
            addr = str(r.get("address") or "")[:95].replace("|", "/")
            ct = str(r.get("connectionType") or "").replace("|", "/")
            print(f"| `{r['id']}` | {name} | {morg} | {plans:,} | `{ct}` | `{addr}` | {pt} |")
        print()

    print_samples("Confirmed FHIR ePA Endpoints (Prior Auth / CRD / DTR / PAS)", confirmed, max_rows=50)
    print_samples("Path 3 Samples (`hl7-fhir-rest` ePA Signal Matches)", p3["samples_fhir_rest"], max_rows=50)
    print_samples("Path 1 Samples (Referenced by Payer Org / InsurancePlan)", p1["samples"], max_rows=20)

    if s4b["epa_matched_payers"]:
        print("### 116-Payer Cohort Members with Confirmed ePA Endpoints in CMS NDH\n")
        for mp in s4b["epa_matched_payers"]:
            print(f"- **{mp['display_name']}** (`{mp['payer_id']}`): {', '.join(f'`{u}`' for u in mp['epa_endpoint_addresses'])}")
        print()

    print("### Top 20 Host Domains Among `hl7-fhir-rest` Endpoints\n")
    if s4["top_20_fhir_rest_domains"]:
        print("| Domain | Endpoints |")
        print("| --- | ---: |")
        for dom, cnt in s4["top_20_fhir_rest_domains"].items():
            print(f"| `{dom}` | {cnt:,} |")
    else:
        print("_No `hl7-fhir-rest` endpoints found._")
    print()


def enforce_json_budget(summary: dict[str, Any], max_bytes: int = 49_000) -> str:
    """Serialize summary JSON and trim sample arrays on a copy to stay strictly under 50 KB."""
    trimmed = copy.deepcopy(summary)
    text = json.dumps(trimmed, indent=2, ensure_ascii=False)
    if len(text.encode("utf-8")) <= max_bytes:
        return text

    paths = trimmed["step4_endpoint"]["paths"]
    for limit in (25, 15, 10, 5):
        paths["path1_referenced_by_payer_org_or_insurance_plan"]["samples"] = (
            paths["path1_referenced_by_payer_org_or_insurance_plan"]["samples"][:limit]
        )
        paths["path2_managing_org_is_payer_org"]["samples"] = (
            paths["path2_managing_org_is_payer_org"]["samples"][:limit]
        )
        paths["path3_epa_signal_matches"]["samples_all"] = (
            paths["path3_epa_signal_matches"]["samples_all"][:limit]
        )
        paths["path3_epa_signal_matches"]["samples_fhir_rest"] = (
            paths["path3_epa_signal_matches"]["samples_fhir_rest"][:limit]
        )
        trimmed["step4b_116_payer_overlap"]["sample_overlapping_payers"] = (
            trimmed["step4b_116_payer_overlap"]["sample_overlapping_payers"][:limit]
        )
        text = json.dumps(trimmed, indent=2, ensure_ascii=False)
        if len(text.encode("utf-8")) <= max_bytes:
            return text
    return json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="Empirical audit of CMS NPD/NDH bulk files for CMS-0057-F ePA endpoints.")
    parser.add_argument(
        "--reuse-cache",
        action="store_true",
        help="Reuse already-downloaded .ndjson.zst files in /tmp/cms_ndh_audit if sizes match manifest.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    dataset_path = repo_root / "web" / "data" / "dataset.json"

    t_start = time.monotonic()
    s1 = step1_fetch_manifest_and_downloads(reuse_cache=args.reuse_cache)

    ip_path = Path(s1["downloads"]["InsurancePlan"]["local_path"])
    org_path = Path(s1["downloads"]["Organization"]["local_path"])
    ep_path = Path(s1["downloads"]["Endpoint"]["local_path"])

    (
        s2,
        ip_ref_org_ids,
        ip_ep_ids,
        plan_names_norm,
        ip_ep_to_orgs,
        ip_ep_plan_counts,
    ) = step2_audit_insurance_plans(ip_path)
    s3, payer_orgs, payer_org_ep_ids = step3_audit_organizations(org_path, ip_ref_org_ids)

    # Combine endpoint -> referencing payer orgs from both InsurancePlan and Organization.endpoint
    ep_to_payer_org_ids: dict[str, set[str]] = defaultdict(set)
    for eid, oids in ip_ep_to_orgs.items():
        ep_to_payer_org_ids[eid].update(oids)
    for oid, o in payer_orgs.items():
        for eid in o["endpoint_refs"]:
            ep_to_payer_org_ids[eid].add(oid)

    path1_ep_ids = ip_ep_ids | payer_org_ep_ids
    s4, fhir_rest_hostnames, epa_samples = step4_audit_endpoints(
        ep_path,
        payer_orgs,
        path1_ep_ids,
        ep_to_payer_org_ids,
        ip_ep_plan_counts,
    )
    s4b = step4b_crossmatch_116_payers(
        dataset_path,
        payer_orgs,
        plan_names_norm,
        fhir_rest_hostnames,
        epa_samples,
        ep_to_payer_org_ids,
    )

    summary: dict[str, Any] = {
        "audited_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_runtime_seconds": round(time.monotonic() - t_start, 2),
        "step1_manifest_and_downloads": s1,
        "step2_insurance_plan": s2,
        "step3_organization": s3,
        "step4_endpoint": s4,
        "step4b_116_payer_overlap": s4b,
    }

    summary_json_text = enforce_json_budget(summary, max_bytes=49_000)
    out_path = AUDIT_DIR / "ndh_audit_summary.json"
    out_path.write_text(summary_json_text, encoding="utf-8")
    log(f"Saved compact JSON summary to {out_path} ({len(summary_json_text.encode('utf-8')):,} bytes)")

    print_markdown_report(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
