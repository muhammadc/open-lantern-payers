"""Build the canonical ~365-entity CMS-0057-F regulated US parent payer universe.

Combines four authoritative federal/public registries at $0 LLM cost:
  1. CMS Monthly Enrollment by Contract (Medicare Advantage / Part D parent orgs)
  2. Medicaid.gov Managed Care Enrollment by Program & Plan (Table 4 MCO parent orgs)
  3. CMS PY2027 QHP Machine-Readable URL PUF (FFM QHP issuers + MR JSON URLs)
  4. Canonical 56 State & Territory Medicaid / CHIP FFS Agencies

Links each parent organization against:
  - Open Lantern Deep-Audited Core (config/payers.json, 40 health plans)
  - Live-scraped Availity CMS-0057-F Payer List (data/raw/hubs/intermediary_hubs_snapshot.json)
  - Verifiable CMS Health Technology Ecosystem ePA Early Adopters & Epic Live CRD signals

Outputs:
  - data/registry/cms_0057_payer_universe.json (+ .meta.json)
  - data/registry/cms_0057_payer_universe.parquet (ZSTD)
  - web/data/exports/cms_0057_payer_universe.parquet (for CC BY 4.0 download)
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import httpx
import openpyxl

from pipeline.common import (
    CONFIG_DIR,
    DATA_DIR,
    USER_AGENT,
    WEB_DATA_DIR,
    load_payers,
    stream_download_with_meta,
    utc_now_iso,
    write_artifact_with_meta,
)

from pipeline.domain import (
    STATE_NAME_TO_ABBR,
    load_entity_resolution,
    load_external_signals,
)

RAW_REGISTRY_DIR = DATA_DIR / "raw" / "registry"
REGISTRY_DIR = DATA_DIR / "registry"
HUBS_SNAPSHOT_PATH = DATA_DIR / "raw" / "hubs" / "intermediary_hubs_snapshot.json"

CMS_MA_INDEX_URL = (
    "https://www.cms.gov/data-research/statistics-trends-and-reports/"
    "medicare-advantagepart-d-contract-and-enrollment-data/monthly-enrollment-contract"
)
CMS_MA_FALLBACK_ZIP = "https://www.cms.gov/files/zip/monthly-enrollment-contract-november-2026.zip"

MEDICAID_METASTORE_URL = "https://data.medicaid.gov/api/1/metastore/schemas/dataset/items"
MEDICAID_MCO_DATASET_ID = "0bef7b8a-c663-5b14-9a46-0b5c2b86b0fe"
MEDICAID_MCO_FALLBACK_CSV = (
    "https://download.medicaid.gov/data/managed-care-enrollment-by-program-and-plan2024-table4.csv"
)

CMS_QHP_MR_PUF_URL = "https://data.healthcare.gov/datafile/py2027/machine_readable_PUF.xlsx"
CMS_QHP_PLAN_ATTRS_PUF_URL = "https://download.cms.gov/marketplace-puf/2027/plan-attributes-puf.zip"
CMS_SMA_DIRECTORY_URL = "https://raw.githubusercontent.com/CMSgov/SMA-Endpoint-Directory/main/SMAEndpointDirectory.csv"

_ENTITY_RES = load_entity_resolution()
_EXTERNAL_SIGS = load_external_signals()

# Verified external execution signals loaded from config/external_signals.json
CMS_EARLY_ADOPTER_SLUGS: set[str] = {
    p.org_id
    for p in _EXTERNAL_SIGS.cms_early_adopter_cohort.payers
    if p.org_id and p.cms_early_adopter
}

LIVE_EHR_SIGNALS: dict[str, str] = {
    org_id: sig.label for org_id, sig in _EXTERNAL_SIGS.live_ehr_signals.items()
}

# Declarative subsidiary & canonical parent org roll-up rules loaded from config/entity_resolution.json
SUBSIDIARY_OVERRIDE_RULES: list[tuple[str, str, str, str | None]] = [
    (r.pattern, r.slug, r.name, r.payer_id) for r in _ENTITY_RES.subsidiary_override_rules
]

CANONICAL_PARENT_RULES: list[tuple[str, str, str, str | None]] = [
    *SUBSIDIARY_OVERRIDE_RULES,
    *[(r.pattern, r.slug, r.name, r.payer_id) for r in _ENTITY_RES.canonical_parent_rules],
]

COMPILED_SUBSIDIARY_RULES = [
    (re.compile(pat, re.I), slug, name, pid) for pat, slug, name, pid in SUBSIDIARY_OVERRIDE_RULES
]

COMPILED_PARENT_RULES = [
    (re.compile(pat, re.I), slug, name, pid) for pat, slug, name, pid in CANONICAL_PARENT_RULES
]


def _slugify(name: str) -> str:
    s = name.lower().strip()
    s = re.sub(r"\b(inc\.?|llc\.?|corp\.?|corporation|company|co\.?|ltd\.?|l\.?p\.?|holdings?|group|services?|mutual|association|of\s+america)\b", "", s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:64] or "unknown-org"


def normalize_parent_org(raw_name: str, fallback_name: str = "") -> tuple[str, str, str | None]:
    """Map a raw CMS/Medicaid/QHP org string to (canonical_slug, canonical_name, matched_payer_id)."""
    candidate = (raw_name or "").strip()
    if not candidate or candidate.lower() in ("not applicable", "n/a", "none", "unknown", "other", "state", "-"):
        candidate = (fallback_name or "").strip()
    if not candidate:
        return ("", "", None)

    for rx, slug, cname, pid in COMPILED_PARENT_RULES:
        if rx.search(candidate):
            return (slug, cname, pid)

    # Also test fallback_name if different
    if fallback_name and fallback_name.strip() != candidate:
        for rx, slug, cname, pid in COMPILED_PARENT_RULES:
            if rx.search(fallback_name.strip()):
                return (slug, cname, pid)

    # Generic clean display name
    clean_disp = re.sub(r"\s+", " ", candidate).strip()
    clean_disp = re.sub(r",\s*(Inc\.?|LLC|L\.L\.C\.|Corp\.?)$", "", clean_disp, flags=re.I).strip()
    slug = _slugify(clean_disp)
    return (slug, clean_disp, None)


def match_subsidiary_override(*candidates: str) -> tuple[str, str, str | None] | None:
    """Match distinct operating plans (HealthSpring, AmeriHealth Caritas, Triple-S, Wellmark, etc.) before parent org."""
    for raw in candidates:
        s = (raw or "").strip()
        if not s:
            continue
        for rx, slug, cname, pid in COMPILED_SUBSIDIARY_RULES:
            if rx.search(s):
                return (slug, cname, pid)
    return None


def _parse_int(val: Any) -> int:
    if val is None:
        return 0
    s = str(val).strip().replace(",", "")
    if not s or s.startswith("<") or s == "*":
        return 0
    try:
        return max(0, int(round(float(s))))
    except ValueError:
        digits = re.sub(r"[^\d]", "", s)
        return int(digits) if digits else 0


def discover_cms_ma_zip_url() -> str:
    """Discover the latest CMS Monthly Enrollment by Contract ZIP URL."""
    try:
        with httpx.Client(follow_redirects=True, timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(CMS_MA_INDEX_URL)
            if resp.status_code == 200:
                m = re.search(
                    r'href="([^"]*monthly-enrollment-contract-[a-z]+-\d{4}\.zip)"',
                    resp.text,
                    re.I,
                )
                if m:
                    href = m.group(1)
                    if href.startswith("/"):
                        return f"https://www.cms.gov{href}"
                    if href.startswith("http"):
                        return href
    except Exception:
        pass
    return CMS_MA_FALLBACK_ZIP


def discover_medicaid_mco_csv_url() -> str:
    """Discover the latest Medicaid.gov Table 4 Managed Care Enrollment CSV URL."""
    try:
        with httpx.Client(follow_redirects=True, timeout=25.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(MEDICAID_METASTORE_URL)
            if resp.status_code == 200:
                items = resp.json()
                for item in items:
                    if item.get("identifier") == MEDICAID_MCO_DATASET_ID:
                        for dist in item.get("distribution") or []:
                            dl = dist.get("downloadURL") or dist.get("accessURL")
                            if dl and ".csv" in dl.lower():
                                return dl
    except Exception:
        pass
    return MEDICAID_MCO_FALLBACK_CSV


def _ensure_org(
    orgs: dict[str, dict[str, Any]],
    slug: str,
    name: str,
    matched_payer_id: str | None = None,
) -> dict[str, Any]:
    if slug not in orgs:
        orgs[slug] = {
            "org_id": slug,
            "parent_org": name,
            "matched_payer_id": matched_payer_id,
            "audit_tier": "deep_audited" if matched_payer_id else "registry_tracked",
            "programs": set(),
            "deep_lobs": set(),
            "states": set(),
            "ma_enrollment": 0,
            "ma_contracts": set(),
            "medicaid_mco_enrollment": 0,
            "medicaid_mco_plans": 0,
            "qhp_issuer_ids": set(),
            "qhp_mr_urls": set(),
            "medicaid_ffs_agency": False,
            "agency_url": None,
            "sma_provider_dir_url": None,
            "sma_capability_url": None,
            "sma_patient_access_url": None,
            "sma_patient_access_capability_url": None,
            "sma_registration_url": None,
            "plan_aliases": set(),
            "availity_hub": None,
            "onyx_hub": None,
            "cms_early_adopter": slug in CMS_EARLY_ADOPTER_SLUGS,
            "live_ehr_signal": LIVE_EHR_SIGNALS.get(slug),
        }
    else:
        if matched_payer_id and not orgs[slug]["matched_payer_id"]:
            orgs[slug]["matched_payer_id"] = matched_payer_id
            orgs[slug]["audit_tier"] = "deep_audited"
    return orgs[slug]


def _clean_alias(raw: str, parent_name: str = "") -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s or len(s) < 3 or s.lower() in ("n/a", "none", "not applicable", "unknown", "other"):
        return ""
    if parent_name and s.lower() == parent_name.lower():
        return ""
    return s[:90]


def _extract_first_https(raw: str) -> str | None:
    if not raw:
        return None
    m = re.search(r"https?://[^\s,;\"'<>()]+", str(raw))
    if not m:
        return None
    u = m.group(0).rstrip(".,;)")
    return u


def _load_qhp_plan_attributes_lookup(puf_zip_path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Map (StateCode, IssuerId) -> {issuer_name, dental_only} from CMS PY2027 Plan Attributes PUF."""
    lookup: dict[tuple[str, str], dict[str, Any]] = {}
    if not puf_zip_path.exists():
        return lookup
    with zipfile.ZipFile(puf_zip_path, "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv") and not n.startswith("__MACOSX")]
        if not csv_names:
            return lookup
        with zf.open(csv_names[0]) as raw_f:
            reader = csv.DictReader(io.TextIOWrapper(raw_f, encoding="utf-8-sig", errors="replace"))
            for row in reader:
                st = (row.get("StateCode") or "").strip().upper()
                iid = (row.get("IssuerId") or "").strip()
                name = (row.get("IssuerMarketPlaceMarketingName") or "").strip()
                dental = (row.get("DentalOnlyPlan") or "").strip().lower()
                if not st or not iid:
                    continue
                key = (st, iid)
                cur = lookup.get(key)
                if cur is None:
                    lookup[key] = {"issuer_name": name, "dental_vals": {dental}}
                else:
                    if not cur["issuer_name"] and name:
                        cur["issuer_name"] = name
                    cur["dental_vals"].add(dental)
    for rec in lookup.values():
        rec["dental_only"] = rec["dental_vals"] == {"yes"}
    return lookup


def build_payer_universe(force_download: bool = False) -> dict[str, Any]:
    RAW_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Download & SHA-256 cache the federal datasets
    ma_url = discover_cms_ma_zip_url()
    ma_zip_path = RAW_REGISTRY_DIR / "cms_ma_enrollment_by_contract.zip"
    ma_meta = stream_download_with_meta(
        ma_url,
        ma_zip_path,
        force=force_download,
        notes="CMS Monthly Enrollment by Contract (MA / Part D)",
    )

    mco_url = discover_medicaid_mco_csv_url()
    mco_csv_path = RAW_REGISTRY_DIR / "medicaid_mco_enrollment_table4.csv"
    mco_meta = stream_download_with_meta(
        mco_url,
        mco_csv_path,
        force=force_download,
        notes="Medicaid.gov Managed Care Enrollment by Program and Plan (Table 4)",
    )

    qhp_xlsx_path = RAW_REGISTRY_DIR / "cms_py2027_qhp_mr_puf.xlsx"
    qhp_meta = stream_download_with_meta(
        CMS_QHP_MR_PUF_URL,
        qhp_xlsx_path,
        force=force_download,
        notes="CMS PY2027 FFM QHP Machine-Readable URL PUF",
    )

    qhp_attrs_zip_path = RAW_REGISTRY_DIR / "cms_py2027_plan_attributes_puf.zip"
    qhp_attrs_meta = stream_download_with_meta(
        CMS_QHP_PLAN_ATTRS_PUF_URL,
        qhp_attrs_zip_path,
        force=force_download,
        notes="CMS PY2027 QHP Plan Attributes PUF (HIOS Issuer Legal Names & SADP Filter)",
    )

    sma_csv_path = RAW_REGISTRY_DIR / "cms_sma_endpoint_directory.csv"
    sma_meta = stream_download_with_meta(
        CMS_SMA_DIRECTORY_URL,
        sma_csv_path,
        force=force_download,
        notes="CMS State Medicaid Agency (SMA) Official Interoperability Endpoint Directory",
    )

    orgs: dict[str, dict[str, Any]] = {}

    # Seed all deep-audited payers first (matching display_name before corporate parent so distinct operating plans
    # like Triple-S, HealthSpring, Blue KC, AmeriHealth Caritas, Independent Health, Geisinger, and Fallon never collide)
    deep_payers = load_payers()
    epa_cfg = json.loads((CONFIG_DIR / "epa_disclosures.json").read_text(encoding="utf-8")).get("payers", {})
    for p in deep_payers:
        slug, cname, pid = normalize_parent_org(p.display_name, p.parent_org)
        entry = _ensure_org(orgs, slug, cname, p.payer_id)
        for lob in p.lines_of_business:
            entry["deep_lobs"].add(lob)
        epa_rec = epa_cfg.get(p.payer_id, {})
        for st in epa_rec.get("states") or []:
            if st != "NATIONAL" and len(st) == 2:
                entry["states"].add(st)
        for al in [p.display_name] + list(epa_rec.get("aliases") or []):
            ca = _clean_alias(al, cname)
            if ca:
                entry["plan_aliases"].add(ca)

    # 2. Parse CMS Monthly MA Enrollment by Contract
    ma_excluded_contracts = {c.contract_no for c in _ENTITY_RES.ma_excluded_contracts}
    ma_rows_parsed = 0
    ma_total_enrollment = 0
    with zipfile.ZipFile(ma_zip_path, "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv") and not n.startswith("__MACOSX")]
        if not csv_names:
            raise RuntimeError(f"No CSV found in {ma_zip_path}")
        with zf.open(csv_names[0]) as raw_f:
            text_stream = io.TextIOWrapper(raw_f, encoding="latin-1", errors="replace")
            reader = csv.DictReader(text_stream)
            for row in reader:
                org_type = (row.get("Organization Type") or "").strip()
                plan_type = (row.get("Plan Type") or "").strip()
                contract_no = (row.get("Contract Number") or "").strip()
                # Skip pure standalone PDP, PACE, and 1876 Cost plans (excluded from CMS-0057-F)
                org_type_l = org_type.lower()
                plan_type_l = plan_type.lower()
                if (
                    "pdp" in org_type_l
                    or plan_type_l == "medicare prescription drug plan"
                    or contract_no.startswith("S")
                    or "pace" in org_type_l
                    or "pace" in plan_type_l
                    or "1876 cost" in org_type_l
                    or "1833 cost" in org_type_l
                ):
                    continue
                # Skip confirmed Medicare Advantage contract exits declared in config/entity_resolution.json
                if contract_no in ma_excluded_contracts:
                    continue
                enrollment = _parse_int(row.get("Enrollment"))
                parent_raw = (row.get("Parent Organization") or "").strip()
                mkt_raw = (row.get("Organization Marketing Name") or "").strip()
                org_raw = (row.get("Organization Name") or mkt_raw).strip()
                sub_match = match_subsidiary_override(mkt_raw, org_raw)
                if sub_match:
                    slug, cname, pid = sub_match
                else:
                    slug, cname, pid = normalize_parent_org(parent_raw, org_raw)
                if not slug:
                    continue
                entry = _ensure_org(orgs, slug, cname, pid)
                entry["programs"].add("Medicare Advantage")
                entry["ma_enrollment"] += enrollment
                if contract_no:
                    entry["ma_contracts"].add(contract_no)
                for candidate_alias in (mkt_raw, org_raw):
                    ca = _clean_alias(candidate_alias, cname)
                    if ca:
                        entry["plan_aliases"].add(ca)
                ma_rows_parsed += 1
                ma_total_enrollment += enrollment

    # 3. Parse Medicaid.gov Managed Care Enrollment (Table 4) — latest year only
    mco_rows_all: list[dict[str, str]] = []
    max_year = 0
    with mco_csv_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        for row in reader:
            yr = _parse_int(row.get("Year"))
            if yr > max_year:
                max_year = yr
            mco_rows_all.append(row)

    mco_excl = _ENTITY_RES.mco_exclusions
    mco_routes = _ENTITY_RES.mco_routing_overrides
    mco_exact_map = {(r.state.upper(), r.plan_lower.lower()): (r.slug, r.name, r.payer_id) for r in mco_routes.state_plan_exact}

    mco_rows_parsed = 0
    mco_total_enrollment = 0
    for row in mco_rows_all:
        if max_year and _parse_int(row.get("Year")) != max_year:
            continue
        state_raw = (row.get("State") or "").strip().lower()
        st_abbr = STATE_NAME_TO_ABBR.get(state_raw, "")
        parent_raw = (row.get("Parent Organization") or "").strip()
        plan_raw = (row.get("Plan Name") or "").strip()
        program_raw = (row.get("Program Name") or "").strip()
        total_enr = _parse_int(row.get("Total Enrollment"))
        # Apply declarative MCO exclusions from config/entity_resolution.json
        prog_l = program_raw.lower()
        plan_l = plan_raw.lower()
        parent_l = parent_raw.lower()
        is_pccm_exception = any(
            exc in parent_l or exc in plan_l for exc in mco_excl.pccm_exception_substrings
        )
        if (
            any(skip in prog_l for skip in mco_excl.program_substrings)
            or ("pccm" in prog_l and not is_pccm_exception)
            or any(skip in plan_l for skip in mco_excl.plan_substrings)
            or any(skip in parent_l for skip in mco_excl.parent_substrings)
        ):
            continue
        if not parent_raw and not plan_raw:
            continue
        if total_enr < 1000 and not parent_raw:
            continue
        # Apply declarative Medicaid Table 4 operating-plan routing overrides
        routed: tuple[str, str, str | None] | None = mco_exact_map.get((st_abbr, plan_l))
        if routed is None:
            field_vals = {"plan": plan_l, "parent": parent_l}
            for kw_route in mco_routes.keyword_routes:
                if any(
                    sub in field_vals.get(fld, "")
                    for fld in kw_route.match_fields
                    for sub in kw_route.substrings
                ):
                    routed = (kw_route.slug, kw_route.name, kw_route.payer_id)
                    break
        if routed is not None:
            slug, cname, pid = routed
        else:
            sub_match = match_subsidiary_override(plan_raw)
            if sub_match:
                slug, cname, pid = sub_match
            else:
                effective_parent = (
                    ""
                    if any(x in parent_l for x in mco_routes.clear_parent_substrings)
                    else parent_raw
                )
                slug, cname, pid = normalize_parent_org(effective_parent, plan_raw)
        if not slug:
            continue
        # Exclude pure state-administered PCCM rows when they duplicate FFS agency
        if re.search(r"^(?:state\s+of|medicaid\s+ffs|fee[- ]for[- ]service|department\s+of\s+health|health\s+care\s+authority)", cname, re.I):
            continue
        entry = _ensure_org(orgs, slug, cname, pid)
        entry["programs"].add("Medicaid MCO")
        entry["medicaid_mco_enrollment"] += total_enr
        entry["medicaid_mco_plans"] += 1
        ca = _clean_alias(plan_raw, cname)
        if ca:
            entry["plan_aliases"].add(ca)
        if st_abbr:
            entry["states"].add(st_abbr)
        mco_rows_parsed += 1
        mco_total_enrollment += total_enr

    # 4. Parse CMS PY2027 FFM QHP Machine-Readable URL PUF (joined with Plan Attributes PUF by State + HIOS Issuer ID)
    qhp_rows_parsed = 0
    qhp_sadp_excluded = 0
    qhp_attrs_lookup = _load_qhp_plan_attributes_lookup(qhp_attrs_zip_path)
    wb = openpyxl.load_workbook(qhp_xlsx_path, read_only=True, data_only=True)
    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    headers = [str(c).strip() if c is not None else "" for c in next(rows_iter)]
    h_idx = {h.lower(): i for i, h in enumerate(headers)}
    state_i = h_idx.get("state", 0)
    issuer_i = h_idx.get("issuer id", 1)
    url_i = h_idx.get("url submitted", 2)
    email_i = h_idx.get("tech poc email", 3)

    # Declarative QHP filters, HIOS overrides, and domain hints from config/entity_resolution.json
    sadp_rx = re.compile(_ENTITY_RES.qhp_sadp_regex, re.I)
    qhp_excluded_rx = re.compile(_ENTITY_RES.qhp_excluded_regex, re.I)
    qhp_hios_overrides: dict[str, str] = dict(_ENTITY_RES.qhp_hios_overrides)
    qhp_compiled = [(re.compile(h.pattern, re.I), h.parent_name) for h in _ENTITY_RES.qhp_domain_hints]

    for row in rows_iter:
        st = str(row[state_i] or "").strip().upper()
        issuer_id = str(row[issuer_i] or "").strip()
        mr_url = str(row[url_i] or "").strip()
        tech_email = str(row[email_i] or "").strip() if len(row) > email_i else ""
        if not issuer_id or not mr_url or not mr_url.lower().startswith("http"):
            continue
        puf_info = qhp_attrs_lookup.get((st, issuer_id))
        legal_name = (puf_info or {}).get("issuer_name", "").strip()
        # Exclude Standalone Dental Plans (SADPs) — exempt from CMS-0057-F
        if puf_info and puf_info.get("dental_only"):
            qhp_sadp_excluded += 1
            continue
        match_haystack = f"{legal_name} {mr_url} {tech_email}"
        if sadp_rx.search(match_haystack):
            qhp_sadp_excluded += 1
            continue
        if qhp_excluded_rx.search(match_haystack):
            continue

        slug = ""
        cname = ""
        pid: str | None = None

        # 1. Resolve via explicit HIOS Issuer ID override (handles CDN-hosted & trade-brand QHP issuers)
        if issuer_id in qhp_hios_overrides:
            slug, cname, pid = normalize_parent_org(qhp_hios_overrides[issuer_id], legal_name)
        # 2. Resolve via legal issuer name from CMS PY2027 Plan Attributes PUF
        elif legal_name:
            sub_match = match_subsidiary_override(legal_name)
            if sub_match:
                slug, cname, pid = sub_match
            else:
                slug, cname, pid = normalize_parent_org(legal_name)
        # 3. Fallback to domain hints only if HIOS Issuer ID was not present in Plan Attributes PUF
        else:
            matched_hint = None
            for rx, hint in qhp_compiled:
                if rx.search(match_haystack):
                    matched_hint = hint
                    break
            if matched_hint:
                slug, cname, pid = normalize_parent_org(matched_hint)
            else:
                # Never fabricate CDN/vendor-named issuer rows; key cleanly by HIOS Issuer ID if truly unknown
                slug, cname, pid = normalize_parent_org(f"HIOS Issuer {issuer_id} ({st})")

        if not slug:
            continue
        entry = _ensure_org(orgs, slug, cname, pid)
        entry["programs"].add("FFM QHP")
        if len(st) == 2:
            entry["states"].add(st)
        entry["qhp_issuer_ids"].add(issuer_id)
        entry["qhp_mr_urls"].add(mr_url)
        if legal_name:
            ca = _clean_alias(legal_name, entry["parent_org"])
            if ca:
                entry["plan_aliases"].add(ca)
        qhp_rows_parsed += 1
    wb.close()

    # 5. Add all 56 State & Territory Medicaid / CHIP FFS Agencies + CMS Official SMA Endpoint Directory
    ffs_agencies = json.loads((CONFIG_DIR / "medicaid_ffs_agencies.json").read_text(encoding="utf-8"))
    for ag in ffs_agencies:
        slug = f"medicaid-ffs-{ag['state'].lower()}"
        entry = _ensure_org(orgs, slug, f"{ag['name']} ({ag['state']} Medicaid FFS)", None)
        entry["programs"].add("Medicaid FFS")
        entry["states"].add(ag["state"])
        entry["medicaid_ffs_agency"] = True
        entry["plan_aliases"].add(f"{ag['state']} Medicaid")
        if ag.get("url"):
            entry["agency_url"] = ag["url"]

    sma_linked_count = 0
    with sma_csv_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        sma_rows = list(csv.reader(f))
    if len(sma_rows) > 2:
        for row in sma_rows[2:]:
            if not row or not row[0].strip():
                continue
            st_key = row[0].strip().lower()
            st_abbr = STATE_NAME_TO_ABBR.get(st_key, "")
            if not st_abbr:
                continue
            slug = f"medicaid-ffs-{st_abbr.lower()}"
            target = orgs.get(slug)
            if not target:
                continue
            pa_url = _extract_first_https(row[5] if len(row) > 5 else "")
            pd_url = _extract_first_https(row[22] if len(row) > 22 else "")
            pd_cap = _extract_first_https(row[25] if len(row) > 25 else "")
            pa_cap = _extract_first_https(row[11] if len(row) > 11 else "")
            reg_url = _extract_first_https(row[32] if len(row) > 32 else "") or _extract_first_https(row[20] if len(row) > 20 else "")
            target["sma_provider_dir_url"] = pd_url
            target["sma_capability_url"] = pd_cap or pa_cap
            target["sma_patient_access_url"] = pa_url
            target["sma_patient_access_capability_url"] = pa_cap
            target["sma_registration_url"] = reg_url
            if pd_url or pd_cap or pa_url:
                sma_linked_count += 1

    # 6. Link Live-Scraped Availity & OnyxOS/Safhir CMS-0057-F Payer Lists
    availity_linked = 0
    onyx_linked = 0
    if HUBS_SNAPSHOT_PATH.exists():
        hubs_snap = json.loads(HUBS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        by_matched_pid: dict[str, dict[str, Any]] = {
            o["matched_payer_id"]: o for o in orgs.values() if o.get("matched_payer_id")
        }
        availity_hub = next((h for h in hubs_snap.get("hubs", []) if h.get("hub_id") == "availity"), None)
        if availity_hub:
            for ap in availity_hub.get("payers", []):
                raw_name = ap["raw_payer_name"]
                mpid = ap.get("matched_payer_id")
                if mpid:
                    # Find org by matched_payer_id in O(1)
                    target = by_matched_pid.get(mpid)
                else:
                    slug, cname, pid = normalize_parent_org(raw_name)
                    target = _ensure_org(orgs, slug, cname, pid)
                    if target.get("matched_payer_id"):
                        by_matched_pid.setdefault(target["matched_payer_id"], target)
                if target is not None:
                    ca = _clean_alias(raw_name, target["parent_org"])
                    if ca:
                        target["plan_aliases"].add(ca)
                    target["availity_hub"] = {
                        "hub_id": "availity",
                        "hub_name": "Availity FHIR Gateway",
                        "raw_payer_name": raw_name,
                        "prior_auth": bool(ap.get("prior_auth")),
                        "provider_access": bool(ap.get("provider_access")),
                        "payer_to_payer": bool(ap.get("payer_to_payer")),
                        "production_gateway_url": availity_hub.get("production_gateway_url"),
                        "go_live_banner": availity_hub.get("go_live_banner"),
                    }
                    availity_linked += 1

        onyx_hub = next((h for h in hubs_snap.get("hubs", []) if h.get("hub_id") == "onyx-safhir"), None)
        if onyx_hub:
            for op in onyx_hub.get("payers", []):
                raw_name = op["raw_payer_name"]
                mpid = op.get("matched_payer_id")
                morg = op.get("matched_org_id")
                target = None
                if mpid:
                    target = by_matched_pid.get(mpid)
                elif morg:
                    target = orgs.get(morg)
                else:
                    slug, cname, pid = normalize_parent_org(raw_name)
                    target = orgs.get(slug)
                if target is not None:
                    prev = target.get("onyx_hub") or {}
                    target["onyx_hub"] = {
                        "hub_id": "onyx-safhir",
                        "hub_name": "OnyxOS / Safhir",
                        "raw_payer_name": raw_name if op.get("prior_auth") or not prev.get("raw_payer_name") else prev.get("raw_payer_name"),
                        "prior_auth": bool(op.get("prior_auth")) or bool(prev.get("prior_auth")),
                        "um_vendor": bool(op.get("um_vendor")) or bool(prev.get("um_vendor")),
                        "provider_access": bool(op.get("provider_access")) or bool(prev.get("provider_access")),
                        "payer_to_payer": bool(op.get("payer_to_payer")) or bool(prev.get("payer_to_payer")),
                    }
                    onyx_linked += 1

    # 7. Filter noise (tiny 0-enrollment non-FFS/non-QHP/non-audited artifacts) & assemble final ranked list
    final_records: list[dict[str, Any]] = []
    for o in orgs.values():
        total_enr = o["ma_enrollment"] + o["medicaid_mco_enrollment"]
        is_deep = o["audit_tier"] == "deep_audited"
        is_ffs = o["medicaid_ffs_agency"]
        has_availity = o["availity_hub"] is not None
        has_onyx = o["onyx_hub"] is not None
        has_qhp = "FFM QHP" in o["programs"]
        # Keep if deep-audited, FFS agency, Availity/Onyx-listed, QHP issuer, or >= 500 regulated MA/Medicaid lives
        if not (is_deep or is_ffs or has_availity or has_onyx or has_qhp or total_enr >= 500):
            continue

        progs = sorted(o["programs"])
        # Determine CMS-0057-F API compliance calendar
        if "Medicare Advantage" in o["programs"] or "Medicaid FFS" in o["programs"]:
            cal = "Jan 1, 2027 (MA / FFS)"
        elif "Medicaid MCO" in o["programs"] or "FFM QHP" in o["programs"]:
            cal = "2027 Rating Period (MCO / QHP)"
        else:
            cal = "Jan 1, 2027 (Mandated Plans)"

        # Compute clean external execution signal summary (distinct from public portal audit)
        av = o["availity_hub"]
        ox = o["onyx_hub"]
        if o["live_ehr_signal"]:
            ext_signal = o["live_ehr_signal"]
        elif av and av.get("prior_auth") and ox and ox.get("prior_auth"):
            ext_signal = "Availity PA + OnyxOS ePA Hub"
        elif av and av.get("prior_auth"):
            ext_signal = "Availity PA Hub (H1 '27 Rolling)"
        elif ox and ox.get("prior_auth"):
            ext_signal = "OnyxOS / Safhir ePA Hub (Active)"
        elif o["cms_early_adopter"]:
            ext_signal = "CMS ePA Early Adopter"
        elif av and av.get("payer_to_payer"):
            ext_signal = "Availity P2P Only (No PA Listed)"
        elif ox and (ox.get("provider_access") or ox.get("payer_to_payer")):
            ext_signal = "OnyxOS / Safhir (PVA/P2P Only)"
        else:
            ext_signal = None

        # Deduplicate aliases case-insensitively, preferring shorter/cleaner brand names
        seen_al: set[str] = set()
        clean_aliases: list[str] = []
        for al in sorted(o["plan_aliases"], key=lambda x: (len(x), x.lower())):
            k = re.sub(r"[^a-z0-9]+", "", al.lower())
            if not k or k in seen_al:
                continue
            seen_al.add(k)
            clean_aliases.append(al)

        # Clear enrollment basis so 0 MA+MCO enrollment on QHP-only / 2027 MA entrants is never misleading
        deep_lobs = o.get("deep_lobs") or set()
        has_any_qhp = has_qhp or ("ACA QHP" in deep_lobs)
        if o["ma_enrollment"] > 0 and o["medicaid_mco_enrollment"] > 0:
            enr_basis = "MA + Medicaid MCO (QHP excl.)" if has_any_qhp else "MA + Medicaid MCO"
        elif o["ma_enrollment"] > 0:
            enr_basis = "MA only (QHP excl.)" if has_any_qhp else "MA only"
        elif o["medicaid_mco_enrollment"] > 0:
            enr_basis = "Medicaid MCO only (QHP excl.)" if has_any_qhp else "Medicaid MCO only"
        elif is_ffs:
            enr_basis = "State Medicaid FFS (not in MA/MCO count)"
        elif has_any_qhp and "Medicare Advantage" in deep_lobs:
            enr_basis = "ACA QHP / 2027 MA (unreported in MA/MCO)"
        elif has_qhp:
            enr_basis = "ACA QHP only (FFE)"
        elif has_any_qhp:
            enr_basis = "ACA QHP only (unreported in MA/MCO)"
        elif "Medicare Advantage" in deep_lobs:
            enr_basis = "2027 MA entrant (unreported in 2026 MA/MCO)"
        else:
            enr_basis = "Unreported in CMS MA / Medicaid MCO"

        rec = {
            "org_id": o["org_id"],
            "payer_id": o["matched_payer_id"],
            "parent_org": o["parent_org"],
            "audit_tier": o["audit_tier"],
            "matched_payer_id": o["matched_payer_id"],
            "programs": progs,
            "states": sorted(o["states"]),
            "state_count": len(o["states"]),
            "plan_aliases": clean_aliases[:30],
            "total_plan_aliases": len(clean_aliases),
            "regulated_enrollment": total_enr,
            "enrollment_basis": enr_basis,
            "ma_enrollment": o["ma_enrollment"],
            "medicaid_mco_enrollment": o["medicaid_mco_enrollment"],
            "ma_contract_count": len(o["ma_contracts"]),
            "medicaid_mco_plan_count": o["medicaid_mco_plans"],
            "qhp_issuer_count": len(o["qhp_issuer_ids"]),
            "qhp_mr_urls": sorted(o["qhp_mr_urls"])[:5],
            "medicaid_ffs_agency": is_ffs,
            "agency_url": o.get("agency_url"),
            "sma_provider_dir_url": o.get("sma_provider_dir_url"),
            "sma_capability_url": o.get("sma_capability_url"),
            "sma_patient_access_url": o.get("sma_patient_access_url"),
            "sma_patient_access_capability_url": o.get("sma_patient_access_capability_url"),
            "sma_registration_url": o.get("sma_registration_url"),
            "availity_prior_auth": bool(av and av.get("prior_auth")),
            "availity_provider_access": bool(av and av.get("provider_access")),
            "availity_payer_to_payer": bool(av and av.get("payer_to_payer")),
            "availity_raw_name": av.get("raw_payer_name") if av else None,
            "onyx_prior_auth": bool(ox and ox.get("prior_auth")),
            "onyx_um_vendor": bool(ox and ox.get("um_vendor")),
            "onyx_provider_access": bool(ox and ox.get("provider_access")),
            "onyx_payer_to_payer": bool(ox and ox.get("payer_to_payer")),
            "onyx_raw_name": ox.get("raw_payer_name") if ox else None,
            "cms_early_adopter": o["cms_early_adopter"],
            "live_ehr_signal": o["live_ehr_signal"],
            "external_signal_label": ext_signal,
            "compliance_calendar": cal,
        }
        final_records.append(rec)

    # Build-time join integrity assertion: every deep-audited payer_id from config/payers.json must join 1:1 with zero drops
    expected_deep_pids = {p.payer_id for p in deep_payers}
    actual_deep_pids = [r["payer_id"] for r in final_records if r["payer_id"] is not None]
    if len(actual_deep_pids) != len(set(actual_deep_pids)):
        raise RuntimeError(f"Duplicate payer_id values in universe: {len(actual_deep_pids)} vs {len(set(actual_deep_pids))}")
    missing_pids = expected_deep_pids - set(actual_deep_pids)
    extra_pids = set(actual_deep_pids) - expected_deep_pids
    if missing_pids or extra_pids:
        raise RuntimeError(
            f"Deep-audited payer_id join mismatch in cms_0057_payer_universe: "
            f"missing={sorted(missing_pids)}, extra={sorted(extra_pids)}"
        )

    # Sort: Deep Audited & highest regulated enrollment first, FFS agencies alphabetically at end of equal enrollment
    final_records.sort(
        key=lambda r: (
            -r["regulated_enrollment"],
            0 if r["audit_tier"] == "deep_audited" else 1,
            0 if (r["availity_prior_auth"] or r["onyx_prior_auth"]) else 1,
            1 if r["medicaid_ffs_agency"] else 0,
            r["parent_org"].lower(),
        )
    )
    for idx, r in enumerate(final_records, 1):
        r["universe_rank"] = idx

    # Summary stats
    total_orgs = len(final_records)
    deep_count = sum(1 for r in final_records if r["audit_tier"] == "deep_audited")
    ffs_count = sum(1 for r in final_records if r["medicaid_ffs_agency"])
    ma_orgs = sum(1 for r in final_records if "Medicare Advantage" in r["programs"])
    mco_orgs = sum(1 for r in final_records if "Medicaid MCO" in r["programs"])
    qhp_orgs = sum(1 for r in final_records if "FFM QHP" in r["programs"])
    availity_pa_orgs = sum(1 for r in final_records if r["availity_prior_auth"])
    onyx_pa_orgs = sum(1 for r in final_records if r["onyx_prior_auth"])
    total_reg_lives = sum(r["regulated_enrollment"] for r in final_records)
    deep_reg_lives = sum(r["regulated_enrollment"] for r in final_records if r["audit_tier"] == "deep_audited")
    deep_share_pct = round(100.0 * deep_reg_lives / total_reg_lives, 1) if total_reg_lives else 0.0

    universe_doc = {
        "generated_at_utc": utc_now_iso(),
        "sources": {
            "cms_ma_enrollment": {
                "url": ma_meta.source_url,
                "sha256": ma_meta.sha256,
                "fetched_at_utc": ma_meta.fetched_at_utc,
                "contracts_parsed": ma_rows_parsed,
                "total_ma_enrollment": ma_total_enrollment,
            },
            "medicaid_mco_enrollment": {
                "url": mco_meta.source_url,
                "sha256": mco_meta.sha256,
                "fetched_at_utc": mco_meta.fetched_at_utc,
                "latest_year": max_year,
                "plan_rows_parsed": mco_rows_parsed,
                "total_mco_enrollment": mco_total_enrollment,
            },
            "cms_py2027_qhp_mr_puf": {
                "url": qhp_meta.source_url,
                "sha256": qhp_meta.sha256,
                "fetched_at_utc": qhp_meta.fetched_at_utc,
                "issuer_urls_parsed": qhp_rows_parsed,
                "sadp_excluded": qhp_sadp_excluded,
            },
            "cms_py2027_plan_attributes_puf": {
                "url": qhp_attrs_meta.source_url,
                "sha256": qhp_attrs_meta.sha256,
                "fetched_at_utc": qhp_attrs_meta.fetched_at_utc,
                "issuers_indexed": len(qhp_attrs_lookup),
            },
            "cms_sma_endpoint_directory": {
                "url": sma_meta.source_url,
                "sha256": sma_meta.sha256,
                "fetched_at_utc": sma_meta.fetched_at_utc,
                "agencies_linked": sma_linked_count,
            },
            "medicaid_ffs_agencies": {
                "source": "config/medicaid_ffs_agencies.json",
                "agency_count": len(ffs_agencies),
            },
        },
        "summary": {
            "total_parent_orgs": total_orgs,
            "total_plan_aliases": sum(r["total_plan_aliases"] for r in final_records),
            "sma_endpoints_linked": sma_linked_count,
            "deep_audited_count": deep_count,
            "registry_tracked_count": total_orgs - deep_count,
            "medicaid_ffs_agencies_count": ffs_count,
            "ma_parent_orgs": ma_orgs,
            "medicaid_mco_parent_orgs": mco_orgs,
            "qhp_parent_orgs": qhp_orgs,
            "availity_listed_matched": availity_linked,
            "availity_prior_auth_orgs": availity_pa_orgs,
            "onyx_listed_matched": onyx_linked,
            "onyx_prior_auth_orgs": onyx_pa_orgs,
            "cms_early_adopter_orgs": sum(1 for r in final_records if r["cms_early_adopter"]),
            "total_regulated_enrollment": total_reg_lives,
            "deep_audited_enrollment": deep_reg_lives,
            "deep_audited_enrollment_share_pct": deep_share_pct,
        },
        "organizations": final_records,
    }

    json_path = REGISTRY_DIR / "cms_0057_payer_universe.json"
    write_artifact_with_meta(
        json_path,
        (json.dumps(universe_doc, indent=2) + "\n").encode("utf-8"),
        source_url="https://www.cms.gov + https://data.medicaid.gov + https://data.healthcare.gov",
        http_status=200,
        content_type="application/json",
        notes=f"Canonical CMS-0057-F regulated US parent payer universe ({total_orgs} organizations)",
    )

    # Export CC BY 4.0 Parquet via DuckDB
    pq_path = REGISTRY_DIR / "cms_0057_payer_universe.parquet"
    flat_rows = [
        {
            "universe_rank": r["universe_rank"],
            "org_id": r["org_id"],
            "payer_id": r["payer_id"],
            "parent_org": r["parent_org"],
            "audit_tier": r["audit_tier"],
            "matched_payer_id": r["matched_payer_id"],
            "programs_json": json.dumps(r["programs"]),
            "states_json": json.dumps(r["states"]),
            "state_count": r["state_count"],
            "regulated_enrollment": r["regulated_enrollment"],
            "enrollment_basis": r["enrollment_basis"],
            "ma_enrollment": r["ma_enrollment"],
            "medicaid_mco_enrollment": r["medicaid_mco_enrollment"],
            "ma_contract_count": r["ma_contract_count"],
            "medicaid_mco_plan_count": r["medicaid_mco_plan_count"],
            "qhp_issuer_count": r["qhp_issuer_count"],
            "medicaid_ffs_agency": r["medicaid_ffs_agency"],
            "availity_prior_auth": r["availity_prior_auth"],
            "availity_provider_access": r["availity_provider_access"],
            "availity_payer_to_payer": r["availity_payer_to_payer"],
            "onyx_prior_auth": r["onyx_prior_auth"],
            "onyx_provider_access": r["onyx_provider_access"],
            "onyx_payer_to_payer": r["onyx_payer_to_payer"],
            "cms_early_adopter": r["cms_early_adopter"],
            "live_ehr_signal": r["live_ehr_signal"],
            "external_signal_label": r["external_signal_label"],
            "compliance_calendar": r["compliance_calendar"],
        }
        for r in final_records
    ]
    tmp_ndjson = REGISTRY_DIR / "_universe_rows.ndjson"
    tmp_ndjson.write_text("\n".join(json.dumps(x) for x in flat_rows) + "\n", encoding="utf-8")
    con = duckdb.connect(":memory:")
    con.execute(
        f"COPY (SELECT * FROM read_json_auto('{tmp_ndjson.as_posix()}')) "
        f"TO '{pq_path.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    con.close()
    tmp_ndjson.unlink(missing_ok=True)

    # Copy Parquet into web/data/exports/ for GitHub Pages download
    web_exports_dir = WEB_DATA_DIR / "exports"
    web_exports_dir.mkdir(parents=True, exist_ok=True)
    (web_exports_dir / "cms_0057_payer_universe.parquet").write_bytes(pq_path.read_bytes())

    return universe_doc


def main() -> None:
    doc = build_payer_universe()
    s = doc["summary"]
    print(
        f"[universe] Built {s['total_parent_orgs']} CMS-0057-F parent organizations "
        f"({s['deep_audited_count']} deep audited = {s['deep_audited_enrollment_share_pct']}% of "
        f"{s['total_regulated_enrollment']:,} regulated MA+Medicaid lives; "
        f"{s['medicaid_ffs_agencies_count']} FFS agencies; "
        f"{s['availity_listed_matched']}/24 Availity matched, {s['availity_prior_auth_orgs']} Availity PA; "
        f"{s['onyx_listed_matched']} OnyxOS matched, {s['onyx_prior_auth_orgs']} OnyxOS ePA)"
    )
    print("\nTop 20 Regulated Parent Organizations:")
    for r in doc["organizations"][:20]:
        tier = "DEEP" if r["audit_tier"] == "deep_audited" else "REG "
        sig = r["external_signal_label"] or "-"
        print(
            f"  #{r['universe_rank']:2d} [{tier}] {r['parent_org'][:42]:42s} | "
            f"{r['regulated_enrollment']:>10,} lives | {', '.join(r['programs']):32s} | {sig}"
        )


if __name__ == "__main__":
    main()
