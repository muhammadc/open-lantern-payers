"""Declarative domain schema, scoring engine, and shared taxonomy for Open Lantern for Payers.

All posture ranks/labels/colors, ePA disclosure tiers, operational statuses,
100-point scoring weights, SBE QHP scope rules, delegated UM vendor keywords,
US state mappings, and Correct-the-Record types are loaded from
`config/domain_schema.json` so pipeline stages, static page builders, and the
frontend share a single source of truth.
"""

from __future__ import annotations

import copy
import functools
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
DOMAIN_SCHEMA_PATH = CONFIG_DIR / "domain_schema.json"


class ProjectMeta(BaseModel):
    repo_slug: str
    canonical_base_url: str
    contact_email: str


class PostureSpec(BaseModel):
    rank: int
    label: str
    badge_label: str
    badge_class: str
    og_color: tuple[int, int, int]
    points: int
    desc: str


class EpaTierSpec(BaseModel):
    rank: int
    label: str
    og_color: tuple[int, int, int]


class OperationalStatusSpec(BaseModel):
    label: str
    badge_class: str
    og_label: str
    og_color: tuple[int, int, int]


class RubricCriterion(BaseModel):
    id: str
    cat: str
    label: str
    max_pts: int


class ScorecardWeights(BaseModel):
    epa_workflow_keys: list[str]
    epa_workflow_points: dict[str, dict[str, int]]
    epa_auth_gated_deduction: int = 0
    epa_unscoped_caveat_deduction: int = 4
    epa_documented_floor: int = 10
    live_ehr_signal: int
    open_pa_hub: int
    cms_early_adopter: int
    hub_ehr_cap: int
    hub_ehr_pass_threshold: int
    sma_valid_capability: int
    qhp_or_http_200: int
    dedicated_portal: int
    subpage_portal: int = 3
    fallback_portal: int
    legal_fallback_portal: int = 1
    tier_high: int
    tier_mid: int


class ScorecardSpec(BaseModel):
    rubric: list[RubricCriterion]
    weights: ScorecardWeights


class DelegatedUmSpec(BaseModel):
    summary_keywords: list[str]
    portal_prescreen_regex: str


class DomainSchema(BaseModel):
    project: ProjectMeta
    live_telemetry_artifacts: list[str] = Field(min_length=1)
    postures: dict[str, PostureSpec]
    epa_tiers: dict[str, EpaTierSpec]
    operational_statuses: dict[str, OperationalStatusSpec]
    scorecard: ScorecardSpec
    sbe_states: list[str]
    sbe_qhp_voluntary_label: str
    state_name_to_abbr: dict[str, str]
    delegated_um_vendors: DelegatedUmSpec
    correction_types: list[str] = Field(min_length=1)
    default_epa_depth: dict[str, Any]


@functools.lru_cache(maxsize=1)
def load_domain_schema() -> DomainSchema:
    raw = json.loads(DOMAIN_SCHEMA_PATH.read_text(encoding="utf-8"))
    return DomainSchema.model_validate(raw)


_SCHEMA = load_domain_schema()

REPO_SLUG: str = _SCHEMA.project.repo_slug
DEFAULT_BASE_URL: str = _SCHEMA.project.canonical_base_url
CONTACT_EMAIL: str = _SCHEMA.project.contact_email
LIVE_TELEMETRY_ARTIFACTS: tuple[str, ...] = tuple(_SCHEMA.live_telemetry_artifacts)

POSTURE_RANK: dict[str, int] = {k: v.rank for k, v in _SCHEMA.postures.items()}
EPA_TIER_RANK: dict[str, int] = {k: v.rank for k, v in _SCHEMA.epa_tiers.items()}
SCORECARD_RUBRIC: list[dict[str, Any]] = [c.model_dump() for c in _SCHEMA.scorecard.rubric]
SBE_STATES: frozenset[str] = frozenset(_SCHEMA.sbe_states)
SBE_QHP_VOLUNTARY_LABEL: str = _SCHEMA.sbe_qhp_voluntary_label
STATE_NAME_TO_ABBR: dict[str, str] = dict(_SCHEMA.state_name_to_abbr)
DELEGATED_UM_KEYWORDS: tuple[str, ...] = tuple(_SCHEMA.delegated_um_vendors.summary_keywords)
DELEGATED_UM_PRESCREEN_REGEX: str = _SCHEMA.delegated_um_vendors.portal_prescreen_regex
CORRECTION_TYPES: tuple[str, ...] = tuple(_SCHEMA.correction_types)


def default_epa_depth(evidence_url: str | None = None) -> dict[str, Any]:
    """Return a fresh copy of the canonical fallback ePA depth record."""
    rec = copy.deepcopy(_SCHEMA.default_epa_depth)
    rec["evidence_url"] = evidence_url
    return rec


def normalize_sbe_qhp_lobs(epa_depth: dict[str, Any], states: list[str] | None = None) -> dict[str, Any]:
    """Ensure SBE-only payers (and SBE-state-tagged LOBs) do not list ACA/FFM QHP under CMS-0057-F Mandated LOBs.

    When QHP is documented on FHIR for an SBE-only payer, expose it under voluntary_sbe_lobs instead.
    """
    epa = dict(epa_depth)
    eff_states = [str(s).upper() for s in (epa.get("states") or states or []) if s]
    is_sbe_only = bool(eff_states) and all(s in SBE_STATES for s in eff_states)
    voluntary_sbe_lobs = list(epa.get("voluntary_sbe_lobs") or [])
    mandated_lobs = list(epa.get("mandated_lobs") or [])

    if is_sbe_only:
        filtered_mandated = [
            lob for lob in mandated_lobs if not any(k in lob.lower() for k in ("qhp", "ffm", "ffe"))
        ]
        lob_disc = str(epa.get("lob_scope_disclosure") or "").lower()
        qhp_documented_on_fhir = ("qhp" in lob_disc or "exchange" in lob_disc) and ("undisclosed" not in lob_disc)
        if qhp_documented_on_fhir and SBE_QHP_VOLUNTARY_LABEL not in voluntary_sbe_lobs:
            voluntary_sbe_lobs.append(SBE_QHP_VOLUNTARY_LABEL)
        epa["mandated_lobs"] = filtered_mandated
    else:
        # Also guard against explicit SBE-state-tagged FFM QHP labels on multi-state payers (e.g. "FFM QHP (PA)")
        cleaned_mandated = []
        for lob in mandated_lobs:
            low = lob.lower()
            m_st = re.search(r"\(([A-Z]{2})\)", lob)
            if m_st and m_st.group(1) in SBE_STATES and any(k in low for k in ("qhp", "ffm", "ffe")):
                continue
            cleaned_mandated.append(lob)
        epa["mandated_lobs"] = cleaned_mandated

    epa["voluntary_sbe_lobs"] = voluntary_sbe_lobs
    epa["is_sbe_only"] = is_sbe_only
    return epa


def has_machine_readable_cpt_list(epa: dict[str, Any] | None) -> bool:
    """Return True if an ePA record explicitly discloses a public machine-readable FHIR/JSON/CSV CPT list."""
    if not epa:
        return False
    if epa.get("machine_readable_cpt_disclosed") is True:
        return True
    txt = str(epa.get("specialty_procedure_disclosure") or "").strip()
    if not txt:
        return False
    if re.search(r"undisclosed|no\s+.*fhir|not\s+mapped|only|pdf", txt, re.I):
        return False
    return bool(re.search(r"machine-readable|json|csv|fhir", txt, re.I))


def has_lob_scope_on_fhir(epa: dict[str, Any] | None) -> bool:
    """Return True if an ePA record explicitly declares structured LOB scope on its FHIR API."""
    if not epa:
        return False
    return epa.get("lob_scope_disclosed_on_fhir") is True


def build_epa_audit_summary(payers: list[dict[str, Any]]) -> dict[str, int]:
    """Compute canonical ePA audit summary aggregates across deep-audited payers."""
    return {
        "total_payers": len(payers),
        "fhir_docs_published": sum(
            1 for p in payers if (p.get("epa_depth") or {}).get("disclosure_tier") == "fhir_documented"
        ),
        "preview_coming_soon": sum(
            1 for p in payers if (p.get("epa_depth") or {}).get("disclosure_tier") == "preview_documented"
        ),
        "delegated_um_documented": sum(
            1
            for p in payers
            if any(
                k in str((p.get("epa_depth") or {}).get("delegated_um_carveouts") or "").lower()
                for k in DELEGATED_UM_KEYWORDS
            )
        ),
        "machine_readable_cpt_disclosed": sum(
            1 for p in payers if has_machine_readable_cpt_list(p.get("epa_depth"))
        ),
        "lob_scope_disclosed_on_fhir": sum(
            1 for p in payers if has_lob_scope_on_fhir(p.get("epa_depth"))
        ),
        "undisclosed_publicly": sum(
            1
            for p in payers
            if (p.get("epa_depth") or {}).get("disclosure_tier") in ("undisclosed", "delegated_only")
        ),
    }


def score_org(
    o: dict[str, Any],
    deep: dict[str, Any] | None,
    probe: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compute transparent, deterministic 0-100 Open Lantern Readiness Score from config/domain_schema.json.

    Sub-scores (sum = open_lantern_score, 0-100):
      1. score_epa_specs (45 pts): Da Vinci FHIR ePA Workflow Specs (CRD / DTR / PAS)
      2. score_hub_ehr (25 pts): Live EHR & Open PA Hub Execution (capped at 25)
      3. score_fhir_baseline (15 pts): Live Public FHIR Baseline — Plan-Net / SMA / QHP
      4. score_dev_portal (15 pts): Portal Quality & Scope Transparency (Plan-Net SMART is unscored telemetry)
    """
    schema = load_domain_schema()
    w = schema.scorecard.weights
    checks: list[str] = []  # 'P' (pass), 'H' (partial/half), 'U' (undisclosed/fail)

    fhir_ver = (deep.get("fhir_version") if deep else None) or (probe.get("fhir_version") if probe else None)
    plannet_res = int(
        (deep.get("plannet_resources_declared") or 0)
        if deep
        else (probe.get("plannet_resources_declared") or 0)
        if probe
        else 0
    )
    latency_ms = (
        deep.get("metadata_latency_ms")
        if (deep and deep.get("metadata_latency_ms") is not None)
        else probe.get("metadata_latency_ms")
        if (probe and probe.get("metadata_latency_ms") is not None)
        else probe.get("qhp_latency_ms")
        if (probe and probe.get("qhp_latency_ms") is not None)
        else None
    )
    http_status = (
        deep.get("metadata_http_status")
        if (deep and deep.get("metadata_http_status") is not None)
        else probe.get("metadata_http_status")
        if (probe and probe.get("metadata_http_status") is not None)
        else probe.get("qhp_http_status")
        if (probe and probe.get("qhp_http_status") is not None)
        else None
    )
    sw_name = (deep.get("software_name") if deep else None) or (probe.get("software_name") if probe else None)
    # SMART-on-FHIR discovery is retained as unscored telemetry (0 pts in open_lantern_score)
    smart_valid = bool(probe and probe.get("smart_valid"))
    sma_smart_valid = bool(probe and probe.get("probe_kind") == "cms_sma_medicaid" and probe.get("smart_valid"))
    qhp_valid = bool(probe and probe.get("qhp_valid_json"))
    posture = deep.get("access_posture") if deep else None
    if deep is not None and not deep.get("plannet_base_url") and posture in ("A0", None, ""):
        posture = "U"
    dedicated_portal_url = (
        (deep.get("developer_portal_url") if deep else None)
        or o.get("sma_registration_url")
    )
    fallback_portal_url = (
        o.get("agency_url")
        or ((o.get("qhp_mr_urls") or [None])[0])
    )
    portal_url = dedicated_portal_url or fallback_portal_url

    # 1. score_epa_specs (45 pts) — per-workflow Da Vinci IG points
    epa_depth = (deep.get("epa_depth") or {}) if deep else {}
    epa_tier = epa_depth.get("disclosure_tier")
    wf = epa_depth.get("workflows") or {}
    wf_vals = [wf.get(k) for k in w.epa_workflow_keys]
    doc_count = sum(1 for v in wf_vals if v in ("documented_ig", "documented_auth_gated"))
    has_auth_gated = any(v == "documented_auth_gated" for v in wf_vals)
    spec_caveats = set(epa_depth.get("spec_caveats") or [])
    has_unscoped_caveat = bool(
        spec_caveats.intersection(
            {"commercial_bundle_unscoped_lob", "x12_wrapper_ambiguity", "lob_scope_exclusion"}
        )
    )

    epa_raw = 0
    for wf_key in w.epa_workflow_keys:
        val = str(wf.get(wf_key) or "")
        wf_map = w.epa_workflow_points.get(wf_key) or {}
        epa_raw += int(wf_map.get(val, 0))

    if doc_count > 0:
        if has_unscoped_caveat:
            epa_raw -= int(w.epa_unscoped_caveat_deduction)
        score_epa_specs = min(45, max(int(w.epa_documented_floor), epa_raw))
        checks.append("P" if (doc_count >= 4 and not has_auth_gated) else "H")
    elif epa_raw > 0:
        score_epa_specs = min(45, epa_raw)
        checks.append("H")
    else:
        score_epa_specs = 0
        checks.append("U")

    # 2. score_hub_ehr (25 pts)
    hub_ehr_raw = 0
    if o.get("live_ehr_signal"):
        hub_ehr_raw += w.live_ehr_signal
    if o.get("availity_prior_auth") or o.get("onyx_prior_auth"):
        hub_ehr_raw += w.open_pa_hub
    if o.get("cms_early_adopter"):
        hub_ehr_raw += w.cms_early_adopter
    score_hub_ehr = min(w.hub_ehr_cap, hub_ehr_raw)
    if score_hub_ehr >= w.hub_ehr_pass_threshold:
        checks.append("P")
    elif score_hub_ehr > 0:
        checks.append("H")
    else:
        checks.append("U")

    # 3. score_fhir_baseline (15 pts)
    if deep is not None:
        p_spec = schema.postures.get(str(posture or "U").upper())
        score_fhir_baseline = p_spec.points if p_spec else 0
        if posture == "A3":
            checks.append("P")
        elif posture in ("A2", "A1"):
            checks.append("H")
        else:
            checks.append("U")
    else:
        if probe and probe.get("valid_capability_statement"):
            score_fhir_baseline = w.sma_valid_capability
            checks.append("P")
        elif qhp_valid or http_status == 200:
            score_fhir_baseline = w.qhp_or_http_200
            checks.append("H")
        else:
            score_fhir_baseline = 0
            checks.append("U")

    # 4. score_dev_portal (15 pts = Portal Discovery 0..5 + Delegated UM Clarity 0..5 + LOB/CPT Scope 0..5)
    dev_portal_pts = 0
    if portal_url:
        parsed_portal = urlparse(str(portal_url))
        p_host = (parsed_portal.hostname or "").lower()
        p_path = (parsed_portal.path or "").lower()
        dedicated_subdomains = (
            "developer.",
            "developers.",
            "developerportal.",
            "devportal.",
            "devportal-",
            "cmsapiportal.",
            "developermarketplace.",
            "fhir-developer.",
            "data.",
            "public-api.",
            "interoperability.",
            "interop.",
        )
        is_dedicated_host = (
            any(p_host.startswith(sd) or f".{sd}" in p_host for sd in dedicated_subdomains)
            or p_host.endswith(".apigee.io")
        )
        if is_dedicated_host or epa_tier == "fhir_documented" or bool(o.get("sma_registration_url")):
            dev_portal_pts = int(w.dedicated_portal)
        elif p_path in ("", "/"):
            dev_portal_pts = 0
        elif any(seg in p_path for seg in ("/legal/", "/privacy", "/for-members/", "/footer/", "patient-access-api-usage")):
            dev_portal_pts = int(w.legal_fallback_portal)
        elif any(seg in p_path for seg in ("/interoperability", "/developers", "/api", "/provider-tools")):
            dev_portal_pts = int(w.subpage_portal)
        elif fallback_portal_url and not dedicated_portal_url:
            dev_portal_pts = int(w.fallback_portal)
        elif dedicated_portal_url:
            dev_portal_pts = int(w.subpage_portal)

    um_clarity_pts = 0
    scope_pts = 0
    if deep is not None:
        um_txt = str(epa_depth.get("delegated_um_carveouts") or "").strip()
        um_low = um_txt.lower()
        if epa_depth.get("delegated_um_mapped_on_fhir") is True:
            um_clarity_pts = 5
        elif um_txt and not re.search(
            r"undisclosed in public fhir docs|not mapped in public fhir docs|not enumerated",
            um_low,
        ):
            um_clarity_pts = 3
        elif um_txt and re.search(r"not mapped in public fhir docs|not enumerated", um_low):
            um_clarity_pts = 2
        else:
            um_clarity_pts = 0

        if has_machine_readable_cpt_list(epa_depth):
            scope_pts += 2
        lob_disc = str(epa_depth.get("lob_scope_disclosure") or "").strip()
        lob_low = lob_disc.lower()
        if lob_disc and not lob_low.startswith("undisclosed") and not lob_low.startswith("gated"):
            if not has_unscoped_caveat:
                scope_pts += 3
            else:
                scope_pts += 1

    score_dev_portal = min(15, dev_portal_pts + um_clarity_pts + scope_pts)
    if score_dev_portal >= 10:
        checks.append("P")
    elif score_dev_portal > 0:
        checks.append("H")
    else:
        checks.append("U")

    score = score_epa_specs + score_hub_ehr + score_fhir_baseline + score_dev_portal

    # Operational Status precedence
    if posture in ("A3", "A2") or (probe and probe.get("valid_capability_statement")):
        status = "verified_fhir"
    elif epa_tier == "fhir_documented":
        status = "epa_documented"
    elif o.get("live_ehr_signal") or o.get("availity_prior_auth") or o.get("onyx_prior_auth") or o.get("cms_early_adopter"):
        status = "hub_signal"
    elif epa_tier == "preview_documented":
        status = "epa_documented"
    elif posture == "A1" or sma_smart_valid or qhp_valid:
        status = "metadata_qhp"
    elif (deep is not None and deep.get("plannet_base_url")) or (probe and probe.get("probe_kind") == "cms_sma_medicaid"):
        status = "portal_gated"
    elif deep is not None:
        status = "unmapped"
    else:
        status = "registry_only"

    fhir_url = (
        (deep.get("plannet_base_url") if deep else None)
        or (probe.get("endpoint_url") if probe and probe.get("probe_kind") == "cms_sma_medicaid" else None)
        or o.get("sma_provider_dir_url")
        or o.get("sma_capability_url")
        or o.get("sma_patient_access_url")
    )

    return {
        "score": score,
        "score_epa_specs": score_epa_specs,
        "score_hub_ehr": score_hub_ehr,
        "score_fhir_baseline": score_fhir_baseline,
        "score_dev_portal": score_dev_portal,
        "status": status,
        "checks": "".join(checks),
        "fhir_url": fhir_url,
        "portal_url": portal_url,
        "http": http_status,
        "lat": latency_ms,
        "fver": fhir_ver,
        "sw": sw_name,
        "res": plannet_res,
        "smart": smart_valid,
        "qhp_ok": qhp_valid,
    }


def plannet_badge_spec(posture: str | None) -> tuple[str, tuple[int, int, int]]:
    """Return (label, RGB color) for Plan-Net posture OG/share badges from domain_schema.json."""
    code = (posture or "U").upper()
    spec = _SCHEMA.postures.get(code) or _SCHEMA.postures["U"]
    return spec.badge_label, spec.og_color


def disclosure_badge_spec(tier: str | None, hub_labels: list[str]) -> tuple[str, tuple[int, int, int]]:
    """Return (label, RGB color) for ePA disclosure OG/share badges from domain_schema.json."""
    t = (tier or "undisclosed").lower()
    if t in ("fhir_documented", "preview_documented"):
        spec = _SCHEMA.epa_tiers[t]
        return spec.label, spec.og_color
    if hub_labels:
        spec = _SCHEMA.epa_tiers["hub_announced"]
        return spec.label, spec.og_color
    spec = _SCHEMA.epa_tiers.get(t) or _SCHEMA.epa_tiers["undisclosed"]
    return spec.label, spec.og_color


def status_badge_spec(status: str | None, hub_labels: list[str]) -> tuple[str, tuple[int, int, int]]:
    """Return (label, RGB color) for operational status OG/share badges from domain_schema.json."""
    st = (status or "registry_only").lower()
    if st == "hub_signal" or (st not in ("epa_documented", "verified_fhir") and hub_labels):
        spec = _SCHEMA.operational_statuses["hub_signal"]
        return spec.og_label, spec.og_color
    spec = _SCHEMA.operational_statuses.get(st) or _SCHEMA.operational_statuses["registry_only"]
    return spec.og_label, spec.og_color


def resolve_live_telemetry_snapshot_utc(
    provenance_manifest: list[dict[str, Any]] | None,
    payers: list[dict[str, Any]] | None = None,
) -> str | None:
    """Return the latest UTC timestamp among full live HTTP telemetry probe artifacts.

    Code/config rebuilds, registry updates, or single-hub refreshes must not advance
    the reported telemetry snapshot date unless the full (or nearly full) live probe
    artifacts (`LIVE_TELEMETRY_ARTIFACTS`) were actually re-run.
    """
    live_paths = set(LIVE_TELEMETRY_ARTIFACTS)
    probe_ts = [
        str(item["fetched_at_utc"])
        for item in (provenance_manifest or [])
        if item.get("artifact_path") in live_paths and item.get("fetched_at_utc")
    ]
    if probe_ts:
        return max(probe_ts)
    payer_ts = [
        str(p["probed_at_utc"])
        for p in (payers or [])
        if p.get("probed_at_utc")
    ]
    return max(payer_ts) if payer_ts else None


def export_client_domain_schema() -> dict[str, Any]:
    """Export compact declarative domain metadata into web/data/dataset.json for frontend consumption."""
    schema = load_domain_schema()
    return {
        "postures": {
            k: {"rank": v.rank, "label": v.label, "badge_class": v.badge_class, "points": v.points, "desc": v.desc}
            for k, v in schema.postures.items()
        },
        "operational_statuses": {
            k: {"label": v.label, "badge_class": v.badge_class}
            for k, v in schema.operational_statuses.items()
        },
        "score_weights": schema.scorecard.weights.model_dump(),
        "correction_types": list(schema.correction_types),
    }


# --- Entity Resolution & External Signals Declarative Config Loaders ---

ENTITY_RESOLUTION_PATH = CONFIG_DIR / "entity_resolution.json"
EXTERNAL_SIGNALS_PATH = CONFIG_DIR / "external_signals.json"


class ParentRule(BaseModel):
    pattern: str
    slug: str
    name: str
    payer_id: str | None = None


class MaExcludedContract(BaseModel):
    contract_no: str
    payer: str
    effective_date: str
    reason: str


class McoExclusions(BaseModel):
    program_substrings: list[str]
    pccm_exception_substrings: list[str]
    plan_substrings: list[str]
    parent_substrings: list[str]


class McoStatePlanRoute(BaseModel):
    state: str
    plan_lower: str
    slug: str
    name: str
    payer_id: str | None = None


class McoKeywordRoute(BaseModel):
    match_fields: list[str]
    substrings: list[str]
    slug: str
    name: str
    payer_id: str | None = None


class McoRoutingOverrides(BaseModel):
    state_plan_exact: list[McoStatePlanRoute]
    keyword_routes: list[McoKeywordRoute]
    clear_parent_substrings: list[str]


class QhpDomainHint(BaseModel):
    pattern: str
    parent_name: str


class EntityResolutionConfig(BaseModel):
    availity_aliases: dict[str, str]
    onyx_aliases: dict[str, str]
    onyx_ffs_state_aliases: dict[str, str]
    subsidiary_override_rules: list[ParentRule]
    canonical_parent_rules: list[ParentRule]
    ma_excluded_contracts: list[MaExcludedContract]
    mco_exclusions: McoExclusions
    mco_routing_overrides: McoRoutingOverrides
    qhp_sadp_regex: str
    qhp_excluded_regex: str
    qhp_hios_overrides: dict[str, str]
    qhp_domain_hints: list[QhpDomainHint]


class EarlyAdopterPayer(BaseModel):
    org_id: str | None = None
    payer_id: str | None = None
    name: str
    ehr_live: str | None = None
    cms_early_adopter: bool = True


class CmsEarlyAdopterCohort(BaseModel):
    source_url: str
    payers: list[EarlyAdopterPayer]
    ehr_vendors: list[str]


class LiveEhrSignal(BaseModel):
    payer_id: str | None = None
    label: str


class PartnerGatedIntermediary(BaseModel):
    hub_id: str
    hub_name: str
    hub_type: str
    visibility_posture: str
    portal_url: str
    summary: str
    confirmed_payers: list[str]


class ExternalSignalsConfig(BaseModel):
    cms_early_adopter_cohort: CmsEarlyAdopterCohort
    live_ehr_signals: dict[str, LiveEhrSignal]
    partner_gated_intermediaries: list[PartnerGatedIntermediary]


@functools.lru_cache(maxsize=1)
def load_entity_resolution() -> EntityResolutionConfig:
    raw = json.loads(ENTITY_RESOLUTION_PATH.read_text(encoding="utf-8"))
    return EntityResolutionConfig.model_validate(raw)


@functools.lru_cache(maxsize=1)
def load_external_signals() -> ExternalSignalsConfig:
    raw = json.loads(EXTERNAL_SIGNALS_PATH.read_text(encoding="utf-8"))
    return ExternalSignalsConfig.model_validate(raw)


AFFILIATED_SURFACES_PATH = CONFIG_DIR / "affiliated_surfaces.json"


class SharedAffiliatedSurface(BaseModel):
    surface_id: str
    label: str
    surface_type: str
    affiliated_domains: list[str] = Field(default_factory=list)
    watch_urls: list[str] = Field(default_factory=list)
    notes: str = ""


class PayerAffiliatedSurface(BaseModel):
    affiliated_domains: list[str] = Field(default_factory=list)
    watch_urls: list[str] = Field(default_factory=list)
    shared_surface_ids: list[str] = Field(default_factory=list)
    notes: str = ""


class AffiliatedSurfacesConfig(BaseModel):
    schema_version: int = 1
    description: str = ""
    shared_surfaces: dict[str, SharedAffiliatedSurface] = Field(default_factory=dict)
    payers: dict[str, PayerAffiliatedSurface] = Field(default_factory=dict)


@functools.lru_cache(maxsize=1)
def load_affiliated_surfaces() -> AffiliatedSurfacesConfig:
    if not AFFILIATED_SURFACES_PATH.exists():
        return AffiliatedSurfacesConfig()
    raw = json.loads(AFFILIATED_SURFACES_PATH.read_text(encoding="utf-8"))
    return AffiliatedSurfacesConfig.model_validate(raw)


