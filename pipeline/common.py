"""Shared provenance, normalization, and schema utilities for Open Lantern for Payers."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import phonenumbers
import usaddress
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = REPO_ROOT / "data"
RAW_PLANNET_DIR = DATA_DIR / "raw" / "plannet"
RAW_FEDERAL_DIR = DATA_DIR / "raw" / "federal"
RAW_COUNTIES_DIR = DATA_DIR / "raw" / "counties"
DB_DIR = DATA_DIR / "db"
DB_PATH = DB_DIR / "open_lantern_payers.duckdb"
AUDITS_DIR = DATA_DIR / "audits"
EXPORTS_DIR = DATA_DIR / "exports"
HISTORY_DIR = DATA_DIR / "history"
TMP_DIR = DATA_DIR / "tmp"
WEB_DIR = REPO_ROOT / "web"
WEB_DATA_DIR = WEB_DIR / "data"

USER_AGENT = "OpenLanternForPayers/0.1 (+https://github.com/muhammadc/open-lantern-payers)"

PLANNET_RESOURCES = [
    "Practitioner",
    "PractitionerRole",
    "Organization",
    "OrganizationAffiliation",
    "Location",
    "HealthcareService",
    "InsurancePlan",
    "Endpoint",
]

KEY_SEARCH_PARAMS = [
    "_include",
    "address-postalcode",
    "specialty",
    "network",
    "_lastUpdated",
]


class ProvenanceMeta(BaseModel):
    artifact_path: str
    source_url: str
    fetched_at_utc: str
    http_status: int | None = None
    latency_ms: int | None = None
    content_type: str | None = None
    content_length: int
    sha256: str
    notes: str | None = None


class PayerConfig(BaseModel):
    payer_id: str
    display_name: str
    parent_org: str
    segment: str
    lines_of_business: list[str]
    developer_portal_url: str
    plannet_base_url: str | None = None
    bulk_publish_url: str | None = None
    smoke_query: str | None = None
    query_strategy: str = "none"
    supports_include: bool = False
    bare_location_ids: bool = False
    accept_header: str = "application/fhir+json"
    metadata_format_param: str | None = None
    pause_ms: int = 150
    page_size: int = 50
    serves_florida_testbed: bool = False
    access_notes: str = ""
    secondary_spec_domains: list[str] = Field(default_factory=list)
    known_spec_urls: list[str] = Field(default_factory=list)
    affiliated_domains: list[str] = Field(default_factory=list)
    watch_urls: list[str] = Field(default_factory=list)
    catalog_root_url: str | None = None
    regulated_lobs: list[str] = Field(default_factory=list)


class NormalizedAddress(BaseModel):
    street_core_norm: str = ""
    full_street_norm: str = ""
    city_norm: str = ""
    state_norm: str = ""
    zip5: str = ""
    canonical_key: str = ""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_artifact_with_meta(
    path: Path,
    content: bytes,
    *,
    source_url: str,
    http_status: int | None = None,
    latency_ms: int | None = None,
    content_type: str | None = None,
    notes: str | None = None,
) -> ProvenanceMeta:
    """Write raw bytes to disk alongside an immutable .meta.json SHA-256 sidecar."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    digest = sha256_bytes(content)
    rel = str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)
    meta = ProvenanceMeta(
        artifact_path=rel,
        source_url=source_url,
        fetched_at_utc=utc_now_iso(),
        http_status=http_status,
        latency_ms=latency_ms,
        content_type=content_type,
        content_length=len(content),
        sha256=digest,
        notes=notes,
    )
    meta_path = Path(f"{path}.meta.json")
    meta_path.write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return meta


def stream_download_with_meta(
    url: str,
    dest_path: Path,
    *,
    force: bool = False,
    timeout: float = 300.0,
    notes: str | None = None,
) -> ProvenanceMeta:
    """Stream-download a large federal file to disk while computing SHA-256 out-of-core."""
    meta_path = Path(f"{dest_path}.meta.json")
    if not force and dest_path.exists() and meta_path.exists():
        try:
            existing = ProvenanceMeta.model_validate_json(meta_path.read_text(encoding="utf-8"))
            if dest_path.stat().st_size == existing.content_length and existing.content_length > 0:
                return existing
        except Exception:
            pass

    if not is_safe_public_http_url(url, allow_http=False):
        raise ValueError(f"Blocked unsafe or non-public download URL: {url}")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    t0 = time.monotonic()
    h = hashlib.sha256()
    total_bytes = 0
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}

    with httpx.Client(follow_redirects=False, timeout=timeout, headers=headers) as client:
        current_url = url
        redirect_statuses = {301, 302, 303, 307, 308}
        for hop in range(6):
            with client.stream("GET", current_url, follow_redirects=False) as resp:
                if resp.status_code in redirect_statuses and resp.headers.get("location"):
                    if hop >= 5:
                        raise ValueError(f"Exceeded maximum download redirects (5) for: {url}")
                    next_url = urljoin(str(resp.url), resp.headers["location"].strip())
                    if not is_safe_public_http_url(next_url, allow_http=False):
                        raise ValueError(f"Blocked unsafe download redirect target: {next_url}")
                    current_url = next_url
                    continue
                if not is_safe_public_http_url(str(resp.url), allow_http=False):
                    raise ValueError(f"Blocked unsafe download redirect target: {resp.url}")
                resp.raise_for_status()
                status = resp.status_code
                ctype = resp.headers.get("content-type")
                with tmp_path.open("wb") as out:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                        if chunk:
                            out.write(chunk)
                            h.update(chunk)
                            total_bytes += len(chunk)
                break

    tmp_path.replace(dest_path)
    latency_ms = int((time.monotonic() - t0) * 1000)
    rel = str(dest_path.relative_to(REPO_ROOT)) if dest_path.is_relative_to(REPO_ROOT) else str(dest_path)
    meta = ProvenanceMeta(
        artifact_path=rel,
        source_url=url,
        fetched_at_utc=utc_now_iso(),
        http_status=status,
        latency_ms=latency_ms,
        content_type=ctype,
        content_length=total_bytes,
        sha256=h.hexdigest(),
        notes=notes,
    )
    meta_path.write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return meta


def load_payers() -> list[PayerConfig]:
    raw = json.loads((CONFIG_DIR / "payers.json").read_text(encoding="utf-8"))
    return [PayerConfig.model_validate(item) for item in raw]


def load_counties() -> dict[str, Any]:
    return json.loads((CONFIG_DIR / "testbed_counties.json").read_text(encoding="utf-8"))


# --- USPS Publication 28 Street Canonicalization ---

_DIR_MAP = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
    "N": "N", "S": "S", "E": "E", "W": "W", "NE": "NE", "NW": "NW", "SE": "SE", "SW": "SW",
}

_SUFFIX_MAP = {
    "AVENUE": "AVE", "AVE": "AVE", "AV": "AVE",
    "BOULEVARD": "BLVD", "BLVD": "BLVD", "BLV": "BLVD",
    "CIRCLE": "CIR", "CIR": "CIR",
    "COURT": "CT", "CT": "CT",
    "DRIVE": "DR", "DR": "DR", "DRV": "DR",
    "EXPRESSWAY": "EXPY", "EXPY": "EXPY",
    "HIGHWAY": "HWY", "HWY": "HWY",
    "LANE": "LN", "LN": "LN",
    "PARKWAY": "PKWY", "PKWY": "PKWY", "PKY": "PKWY",
    "PLACE": "PL", "PL": "PL",
    "PLAZA": "PLZ", "PLZ": "PLZ",
    "ROAD": "RD", "RD": "RD",
    "SQUARE": "SQ", "SQ": "SQ",
    "STREET": "ST", "ST": "ST", "STR": "ST",
    "TERRACE": "TER", "TER": "TER", "TERR": "TER",
    "TRAIL": "TRL", "TRL": "TRL",
    "WAY": "WAY", "WY": "WAY",
    "CENTER": "CTR", "CTR": "CTR",
    "CAUSEWAY": "CSWY", "CSWY": "CSWY",
}

_UNIT_MAP = {
    "SUITE": "STE", "STE": "STE", "SUIT": "STE",
    "APARTMENT": "APT", "APT": "APT",
    "BUILDING": "BLDG", "BLDG": "BLDG",
    "FLOOR": "FL", "FL": "FL", "FLR": "FL",
    "ROOM": "RM", "RM": "RM",
    "UNIT": "UNIT", "UNT": "UNIT",
    "DEPARTMENT": "DEPT", "DEPT": "DEPT",
    "OFFICE": "OFC", "OFC": "OFC",
    "#": "STE",
}

_ORDINAL_WORDS = {
    "FIRST": "1ST", "SECOND": "2ND", "THIRD": "3RD", "FOURTH": "4TH",
    "FIFTH": "5TH", "SIXTH": "6TH", "SEVENTH": "7TH", "EIGHTH": "8TH",
    "NINTH": "9TH", "TENTH": "10TH",
}


def _clean_tokens(text: str) -> str:
    s = (text or "").upper()
    s = s.replace("#", " STE ")
    s = re.sub(r"[.,;/()'\"]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonicalize_address(
    line1: str | None,
    line2: str | None = None,
    city: str | None = None,
    state: str | None = None,
    postal_code: str | None = None,
) -> NormalizedAddress:
    """Deterministic USPS Pub 28 address canonicalizer producing both core building and full suite keys."""
    raw_street = " ".join(p.strip() for p in [line1 or "", line2 or ""] if p and p.strip())
    clean_street = _clean_tokens(raw_street)
    city_norm = re.sub(r"[^A-Z0-9 ]+", "", (city or "").upper()).strip()
    city_norm = re.sub(r"\s+", " ", city_norm)
    state_norm = re.sub(r"[^A-Z]+", "", (state or "").upper())[:2]
    zip_digits = re.sub(r"\D+", "", str(postal_code or ""))
    zip5 = zip_digits[:5] if len(zip_digits) >= 5 else ""

    if not clean_street:
        return NormalizedAddress(
            city_norm=city_norm,
            state_norm=state_norm,
            zip5=zip5,
            canonical_key=f"|{city_norm}|{state_norm}|{zip5}",
        )

    street_core_parts: list[str] = []
    unit_parts: list[str] = []

    try:
        tagged, _ = usaddress.tag(clean_street)
        if tagged.get("AddressNumber"):
            street_core_parts.append(tagged["AddressNumber"].strip())
        if tagged.get("StreetNamePreDirectional"):
            d = tagged["StreetNamePreDirectional"].strip()
            street_core_parts.append(_DIR_MAP.get(d, d))
        if tagged.get("StreetName"):
            sn_tokens = [_ORDINAL_WORDS.get(t, t) for t in tagged["StreetName"].split()]
            street_core_parts.append(" ".join(sn_tokens))
        if tagged.get("StreetNamePostType"):
            st = tagged["StreetNamePostType"].strip()
            street_core_parts.append(_SUFFIX_MAP.get(st, st))
        if tagged.get("StreetNamePostDirectional"):
            pd = tagged["StreetNamePostDirectional"].strip()
            street_core_parts.append(_DIR_MAP.get(pd, pd))
        if tagged.get("OccupancyType") or tagged.get("OccupancyIdentifier"):
            ut = _UNIT_MAP.get((tagged.get("OccupancyType") or "STE").strip(), "STE")
            ui = (tagged.get("OccupancyIdentifier") or "").strip()
            if ui:
                unit_parts.extend([ut, ui])
    except Exception:
        # Fallback deterministic token normalizer when usaddress encounters RepeatedLabelError
        tokens = clean_street.split()
        in_unit = False
        for i, tok in enumerate(tokens):
            if tok in _UNIT_MAP and i >= 2:
                in_unit = True
                unit_parts.append(_UNIT_MAP[tok])
                continue
            if in_unit:
                unit_parts.append(tok)
            else:
                if i > 0 and tok in _SUFFIX_MAP:
                    street_core_parts.append(_SUFFIX_MAP[tok])
                elif tok in _DIR_MAP and i in (1, len(tokens) - 1):
                    street_core_parts.append(_DIR_MAP[tok])
                else:
                    street_core_parts.append(_ORDINAL_WORDS.get(tok, tok))

    if not street_core_parts:
        street_core_parts = [clean_street]

    street_core = re.sub(r"\s+", " ", " ".join(street_core_parts)).strip()
    full_street = f"{street_core} {' '.join(unit_parts)}".strip() if unit_parts else street_core
    canonical_key = f"{street_core}|{zip5}" if zip5 else f"{street_core}|{city_norm}|{state_norm}"

    return NormalizedAddress(
        street_core_norm=street_core,
        full_street_norm=full_street,
        city_norm=city_norm,
        state_norm=state_norm,
        zip5=zip5,
        canonical_key=canonical_key,
    )


# --- E.164 Phone Normalization ---

_BAD_PHONES = {
    "0000000000", "1111111111", "2222222222", "3333333333", "4444444444",
    "5555555555", "6666666666", "7777777777", "8888888888", "9999999999",
    "1234567890", "0123456789", "9876543210",
}


def normalize_phone_e164(raw: str | None) -> str | None:
    """Normalize US phone string to E.164 (+1XXXXXXXXXX), returning None for invalid/placeholder numbers."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Strip extensions like "ext 123", "ext. 42", "ext123", "x 42", or "x123"
    s = re.split(r"(?i)(?:\b(?:ext\.?|extension)\s*\d*|\bx\s*\d+|(?<=\d)x\d+)", s)[0].strip()
    digits = re.sub(r"\D+", "", s)
    if len(digits) == 11 and digits.startswith("1"):
        digits10 = digits[1:]
    elif len(digits) == 10:
        digits10 = digits
    else:
        return None
    if digits10 in _BAD_PHONES or digits10[3:6] == "555":
        return None
    try:
        parsed = phonenumbers.parse(digits10, "US")
        if not phonenumbers.is_possible_number(parsed) or not phonenumbers.is_valid_number(parsed):
            return None
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except Exception:
        return None


def is_safe_public_http_url(raw_url: str, *, allow_http: bool = False) -> bool:
    """Validate that an outbound URL uses a safe scheme and resolves only to global public IPs (SSRF guard)."""
    try:
        parsed = urlparse(str(raw_url or "").strip())
    except Exception:
        return False
    allowed_schemes = ("https", "http") if allow_http else ("https",)
    if parsed.scheme.lower() not in allowed_schemes:
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        return False
    try:
        ip_obj = ipaddress.ip_address(host)
        return ip_obj.is_global
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme.lower() == "https" else 80), type=socket.SOCK_STREAM)
        if not infos:
            return False
        for info in infos:
            ip_obj = ipaddress.ip_address(info[4][0])
            if not ip_obj.is_global:
                return False
        return True
    except socket.gaierror:
        # Allow DNS failure to be handled/recorded by httpx as dns_failure, while still blocking literal private hosts
        return True
    except Exception:
        return False


MAX_HTTP_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_HTTP_REDIRECTS = 5
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


async def fetch_public_url_async(
    client: httpx.AsyncClient,
    url: str,
    *,
    accept: str = "application/fhir+json, application/json;q=0.9",
    allow_http: bool = True,
    max_bytes: int = MAX_HTTP_RESPONSE_BYTES,
) -> dict[str, Any]:
    """Perform an SSRF-guarded, byte-bounded async HTTP GET validating every redirect hop prior to dispatch."""
    t0 = time.monotonic()
    if not is_safe_public_http_url(url, allow_http=allow_http):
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
        current_url = url
        for hop in range(MAX_HTTP_REDIRECTS + 1):
            async with client.stream(
                "GET",
                current_url,
                headers={"Accept": accept},
                follow_redirects=False,
            ) as resp:
                if resp.status_code in _REDIRECT_STATUSES and resp.headers.get("location"):
                    next_url = urljoin(str(resp.url), resp.headers["location"].strip())
                    ms = int((time.monotonic() - t0) * 1000)
                    if hop >= MAX_HTTP_REDIRECTS:
                        return {
                            "ok": False,
                            "url": next_url,
                            "status": None,
                            "latency_ms": ms,
                            "content_type": None,
                            "body": b"",
                            "error": f"Exceeded maximum redirects ({MAX_HTTP_REDIRECTS})",
                        }
                    if not is_safe_public_http_url(next_url, allow_http=allow_http):
                        return {
                            "ok": False,
                            "url": next_url,
                            "status": None,
                            "latency_ms": ms,
                            "content_type": None,
                            "body": b"",
                            "error": "Blocked unsafe redirect target",
                        }
                    current_url = next_url
                    continue

                final_url = str(resp.url)
                if not is_safe_public_http_url(final_url, allow_http=allow_http):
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
                    remaining = max_bytes - total
                    if remaining <= 0:
                        break
                    chunks.append(chunk[:remaining])
                    total += min(len(chunk), remaining)
                ms = int((time.monotonic() - t0) * 1000)
                return {
                    "ok": True,
                    "url": final_url,
                    "status": resp.status_code,
                    "latency_ms": ms,
                    "content_type": resp.headers.get("content-type", ""),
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
            "content_type": None,
            "body": b"",
            "error": f"{type(exc).__name__}: {str(exc)[:160]}",
        }
    return {
        "ok": False,
        "url": url,
        "status": None,
        "latency_ms": int((time.monotonic() - t0) * 1000),
        "content_type": None,
        "body": b"",
        "error": f"Exceeded maximum redirects ({MAX_HTTP_REDIRECTS})",
    }


def fetch_public_url_sync(
    client: httpx.Client,
    url: str,
    *,
    accept: str = "text/html,application/xhtml+xml,application/json;q=0.9",
    allow_http: bool = False,
    max_bytes: int = MAX_HTTP_RESPONSE_BYTES,
) -> dict[str, Any]:
    """Perform an SSRF-guarded, byte-bounded synchronous HTTP GET validating every redirect hop prior to dispatch."""
    t0 = time.monotonic()
    if not is_safe_public_http_url(url, allow_http=allow_http):
        raise ValueError(f"Blocked unsafe or non-public outbound URL: {url}")
    current_url = url
    for hop in range(MAX_HTTP_REDIRECTS + 1):
        with client.stream(
            "GET",
            current_url,
            headers={"Accept": accept},
            follow_redirects=False,
        ) as resp:
            if resp.status_code in _REDIRECT_STATUSES and resp.headers.get("location"):
                next_url = urljoin(str(resp.url), resp.headers["location"].strip())
                if hop >= MAX_HTTP_REDIRECTS:
                    raise ValueError(f"Exceeded maximum redirects ({MAX_HTTP_REDIRECTS}) for: {url}")
                if not is_safe_public_http_url(next_url, allow_http=allow_http):
                    raise ValueError(f"Blocked unsafe redirect target: {next_url}")
                current_url = next_url
                continue

            final_url = str(resp.url)
            if not is_safe_public_http_url(final_url, allow_http=allow_http):
                raise ValueError(f"Blocked unsafe redirect target: {final_url}")
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes(chunk_size=65536):
                if not chunk:
                    continue
                remaining = max_bytes - total
                if remaining <= 0:
                    break
                chunks.append(chunk[:remaining])
                total += min(len(chunk), remaining)
            ms = int((time.monotonic() - t0) * 1000)
            body = b"".join(chunks)
            return {
                "ok": True,
                "url": final_url,
                "status": resp.status_code,
                "latency_ms": ms,
                "content_type": resp.headers.get("content-type", ""),
                "body": body,
                "text": body.decode(resp.encoding or "utf-8", errors="replace"),
            }
    raise ValueError(f"Exceeded maximum redirects ({MAX_HTTP_REDIRECTS}) for: {url}")


def sanitize_csv_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula injection (CWE-1236) on string CSV cells."""
    if not isinstance(val, str):
        return val
    if val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{val}"
    return val


# --- NUCC / Free-Text Specialty Grouping ---

_NUCC_PREFIX_GROUPS = [
    ("207Q", "Family Medicine"),
    ("208D", "Family Medicine"),
    ("207R", "Internal Medicine"),
    ("207RC0000", "Cardiology"),
    ("207RC0001", "Cardiology"),
    ("207RI0011", "Cardiology"),
    ("207RG0100", "Gastroenterology"),
    ("207RE0101", "Endocrinology"),
    ("207RH0003", "Oncology / Hematology"),
    ("207RX0202", "Oncology / Hematology"),
    ("207RP1001", "Pulmonology"),
    ("207RN0300", "Nephrology"),
    ("2080", "Pediatrics"),
    ("207V", "OB/GYN"),
    ("2084P", "Behavioral Health / Psychiatry"),
    ("2084N", "Neurology"),
    ("103T", "Behavioral Health / Psychiatry"),
    ("101Y", "Behavioral Health / Psychiatry"),
    ("1041", "Behavioral Health / Psychiatry"),
    ("207X", "Orthopedics"),
    ("207N", "Dermatology"),
    ("207W", "Ophthalmology"),
    ("152W", "Optometry"),
    ("2085", "Radiology"),
    ("207L", "Anesthesiology"),
    ("207P", "Emergency Medicine"),
    ("2086", "General Surgery"),
    ("2088", "Urology"),
    ("207Y", "Otolaryngology (ENT)"),
    ("363L", "Nurse Practitioner"),
    ("363A", "Physician Assistant"),
    ("1835", "Pharmacy"),
    ("3336", "Pharmacy"),
    ("1223", "Dentistry"),
    ("2251", "Physical Therapy"),
    ("282N", "Hospital / Facility"),
    ("261Q", "Clinic / Center"),
]

_TEXT_SPECIALTY_PATTERNS = [
    (r"CARDIOL", "Cardiology"),
    (r"FAMILY\s+(MED|PRACT)|GENERAL\s+PRACT", "Family Medicine"),
    (r"INTERNAL\s+MED", "Internal Medicine"),
    (r"PEDIATR", "Pediatrics"),
    (r"OBSTET|GYNECOL|OB/?GYN", "OB/GYN"),
    (r"PSYCHIAT|PSYCHOL|BEHAVIORAL|MENTAL\s+HEALTH|COUNSEL|SOCIAL\s+WORK", "Behavioral Health / Psychiatry"),
    (r"ORTHOP", "Orthopedics"),
    (r"DERMATOL", "Dermatology"),
    (r"OPHTHALM", "Ophthalmology"),
    (r"OPTOMETR", "Optometry"),
    (r"RADIOL", "Radiology"),
    (r"ANESTHES", "Anesthesiology"),
    (r"EMERGENC", "Emergency Medicine"),
    (r"GASTROENTER", "Gastroenterology"),
    (r"ENDOCRIN", "Endocrinology"),
    (r"ONCOL|HEMATOL", "Oncology / Hematology"),
    (r"PULMON", "Pulmonology"),
    (r"NEPHROL", "Nephrology"),
    (r"NEUROL", "Neurology"),
    (r"UROL", "Urology"),
    (r"OTOLARYNG|ENT\b", "Otolaryngology (ENT)"),
    (r"SURG", "General Surgery"),
    (r"NURSE\s+PRACT|\bNP\b|\bAPRN\b", "Nurse Practitioner"),
    (r"PHYSICIAN\s+ASSIST|\bPA-?C\b", "Physician Assistant"),
    (r"PHARMAC", "Pharmacy"),
    (r"DENT", "Dentistry"),
    (r"PHYSICAL\s+THERAP", "Physical Therapy"),
    (r"HOSPITAL|CLINIC|URGENT\s+CARE", "Hospital / Facility"),
]


_NUCC_PREFIX_GROUPS_SORTED = tuple(sorted(_NUCC_PREFIX_GROUPS, key=lambda kv: -len(kv[0])))
_TEXT_SPECIALTY_PATTERNS_COMPILED = tuple((re.compile(pat), grp) for pat, grp in _TEXT_SPECIALTY_PATTERNS)


def normalize_specialty_group(code: str | None, display_text: str | None = None) -> str:
    """Map NUCC taxonomy code or payer specialty text to a canonical specialty group."""
    c = (code or "").strip().upper()
    if c:
        # Check longer/more-specific prefixes first
        for prefix, grp in _NUCC_PREFIX_GROUPS_SORTED:
            if c.startswith(prefix):
                return grp
    txt = (display_text or "").upper()
    if txt:
        for pat_re, grp in _TEXT_SPECIALTY_PATTERNS_COMPILED:
            if pat_re.search(txt):
                return grp
    return "Other / Unclassified"


def valid_npi(npi: str | None) -> str | None:
    """Validate 10-digit NPI format + Luhn check digit (ISO/IEC 7812 with 80840 prefix)."""
    if not npi:
        return None
    s = re.sub(r"\D+", "", str(npi).strip())
    if len(s) != 10:
        return None
    # Luhn check with constant 24 (for prefix 80840)
    digits = [int(ch) for ch in s]
    check = digits[-1]
    body = digits[:-1]
    total = 24
    for idx, d in enumerate(reversed(body)):
        if idx % 2 == 0:
            v = d * 2
            total += v - 9 if v > 9 else v
        else:
            total += d
    expected = (10 - (total % 10)) % 10
    return s if check == expected else None
