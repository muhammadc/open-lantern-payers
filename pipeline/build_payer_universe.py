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

STATE_NAME_TO_ABBR: dict[str, str] = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "district of columbia": "DC", "florida": "FL", "georgia": "GA", "hawaii": "HI",
    "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA",
    "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME",
    "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM",
    "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH",
    "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "puerto rico": "PR", "guam": "GU", "american samoa": "AS",
    "u.s. virgin islands": "VI", "virgin islands": "VI",
    "northern mariana islands": "MP",
}

# Verified external execution signals (strictly separated from public portal specs)
CMS_EARLY_ADOPTER_SLUGS: set[str] = {
    "unitedhealth-group",
    "cvs-health-aetna",
    "humana",
    "elevance-health",
    "highmark-health",
    "blue-shield-of-california",
    "horizon-bcbs-of-new-jersey",
    "cambia-health-solutions",
    "summacare",
}

LIVE_EHR_SIGNALS: dict[str, str] = {
    "unitedhealth-group": "Epic CRD Live (Aug 2026)",
    "cvs-health-aetna": "Epic CRD Live (Aug 2026)",
    "network-health": "Epic CRD Live (Aug 2026)",
    "humana": "athenahealth / Availity Live (Nov 2026)",
}

# Distinct operating-plan overrides checked against Organization/Marketing/Plan name BEFORE corporate parent
# so subsidiaries with separate FHIR/developer portals (HealthSpring, AmeriHealth Caritas, Triple-S, Wellmark,
# BCBS Vermont, Blue KC, Independent Health, Geisinger, Fallon) receive their own enrollment without colliding.
SUBSIDIARY_OVERRIDE_RULES: list[tuple[str, str, str, str | None]] = [
    (r"\bhealthspring\b", "healthspring", "HealthSpring (HCSC Medicare)", "healthspring"),
    (r"\bamerihealth\s+caritas|\bkeystone\s+first|\bperformcare\b|\bfirst\s+choice\s+(?:by\s+select\s+health|vip\s+care|next)|\bvista\s+health\s+plan", "amerihealth-caritas", "AmeriHealth Caritas", "amerihealth-caritas"),
    (r"\btriple[-\s]*s\b", "triple-s-pr", "Triple-S Salud (BCBS Puerto Rico — GuideWell)", "triple-s-pr"),
    (r"\bwellmark\b", "wellmark-bcbs", "Wellmark Inc. (BCBS IA/SD)", "wellmark-bcbs"),
    (r"\bblue\s*cross.*vermont|\bbcbs\s+vermont|\bvermont\s+blue\s+advantage", "bcbs-vermont", "Blue Cross and Blue Shield of Vermont", None),
    (r"\bblue\s*cross.*kansas\s+city|\bblue\s*kc\b", "blue-kc", "Blue Cross and Blue Shield of Kansas City (Blue KC)", "blue-kc"),
    (r"\bindependent\s+health\b", "independent-health-ny", "Independent Health (NY)", "independent-health-ny"),
    (r"\bgeisinger\b|\brisant\s+health", "geisinger-risant-health", "Geisinger / Risant Health", "geisinger"),
    (r"\bfallon\s+(?:community\s+)?health", "fallon-health", "Fallon Health", "fallon-health"),
    (r"\barkansas\s+blue\s+(?:cross|medicare)|\busable\s+(?:mutual|hmo)", "arkansas-bcbs", "Arkansas Blue Cross and Blue Shield", "arkansas-bcbs"),
    (r"\bcapital\s+district\s+physician'?s?\s+health\s+plan|\bcdphp\b", "cdphp", "CDPHP", "cdphp"),
    (r"\bsecurity\s+health\s+plan|\bmarshfield\s+clinic", "security-health-plan", "Security Health Plan", "security-health-plan"),
    (r"\bcommonwealth\s+care\s+alliance\b", "commonwealth-care-alliance", "Commonwealth Care Alliance (CCA)", "commonwealth-care-alliance"),
]

# Canonical parent organization roll-up rules: (regex_pattern, canonical_slug, canonical_name, matched_payer_id)
CANONICAL_PARENT_RULES: list[tuple[str, str, str, str | None]] = [
    # Distinct subsidiaries tracked separately for their own FHIR/developer portals (must precede parent orgs)
    *SUBSIDIARY_OVERRIDE_RULES,
    (r"\bunitedhealth|\bunited\s*health\s*care|\buhc\b|\boptum\b|\boxford\s+health|\bpreferred\s+care\s+partners|\bmedica\s+healthcare\s+plans.*florida", "unitedhealth-group", "UnitedHealth Group (UnitedHealthcare)", "uhc-optum"),
    (r"\bhumana\b", "humana", "Humana Inc.", "humana"),
    (r"\bcvs\s+health|\baetna\b|\bmeritain|\bsilver\s*script", "cvs-health-aetna", "CVS Health (Aetna)", "aetna"),
    (r"\belevance\b|\banthem\b|\bamerigroup|\bwellpoint|\bsimply\s+healthcare|\bblue\s*cross\s+of\s+california|\bempire\s+healthchoice|\bhealthy\s+blue.*(?:louisiana|missouri|nebraska|north\s+carolina|south\s+carolina)", "elevance-health", "Elevance Health (Anthem / Wellpoint)", "elevance-anthem"),
    (r"\bcentene\b|\bwellcare\b|\bambetter\b|\bhealth\s+net\b|\bsunshine\s+state\s+health|\bpeach\s+state|\bsuperior\s+healthplan|\bbuckeye\s+community|\bfidelis\s+care|\bcalviva\b|\bcarolina\s+complete\s+health|\boklahoma\s+complete\s+health", "centene", "Centene Corporation (WellCare / Ambetter / Health Net)", "centene"),
    (r"\bkaiser\s+foundation|\bkaiser\s+permanente", "kaiser-permanente", "Kaiser Foundation Health Plan (Kaiser Permanente)", "kaiser-permanente"),
    (r"\bmolina\b", "molina-healthcare", "Molina Healthcare Inc.", "molina"),
    (r"\bhealth\s*care\s+service\s+corp|\bhcsc\b|\bbcbs\s+(?:il|tx|ok|nm|mt)\b|\bblue\s+cross.*(?:illinois|texas|oklahoma|new\s+mexico|montana)", "hcsc", "Health Care Service Corporation (HCSC — BCBS IL/TX/OK/NM/MT)", "hcsc"),
    (r"\bcigna\b", "the-cigna-group", "The Cigna Group (Commercial-Only in 2027)", None),
    (r"\bguidewell\b|\bflorida\s+blue|\bblue\s+cross.*florida", "guidewell-florida-blue", "GuideWell Mutual Holding Corp. (Florida Blue)", "florida-blue"),
    (r"\bhighmark\b", "highmark-health", "Highmark Health (BCBS PA/DE/WV/NY)", "highmark"),
    (r"\bindependence\s+health\s+group|\bindependence\s+blue\s+cross|\bkeystone\s+health\s+plan\s+east", "independence-health-group", "Independence Health Group (IBX)", "ibx"),
    (r"\bblue\s+cross.*michigan|\bblue\s+care\s+network\s+of\s+michigan|\bbcbs\s+michigan|\bbcbsm\b", "bcbs-michigan", "Blue Cross Blue Shield of Michigan", "bcbs-mi"),
    (r"\bhorizon\s+healthcare|\bhorizon\s+blue|\bbcbs\s+new\s+jersey", "horizon-bcbs-of-new-jersey", "Horizon Blue Cross Blue Shield of New Jersey", "horizon-bcbsnj"),
    (r"\bcalifornia\s+physicians|\bblue\s+shield\s+of\s+california", "blue-shield-of-california", "California Physicians' Service (Blue Shield of CA)", "blue-shield-ca"),
    (r"\bcarefirst\b", "carefirst", "CareFirst Inc. (BCBS MD/DC/VA)", "carefirst"),
    (r"\bcaresource\b", "caresource", "CareSource Management Group", "caresource"),
    (r"\bupmc\b|\buniversity\s+of\s+pittsburgh\s+medical", "upmc-health-plan", "UPMC Health Plan", "upmc-health-plan"),
    (r"\bblue\s+cross.*(?:north\s+carolina|\bnc\b)|\bbcbs\s*nc\b|\bblue\s+cross\s+nc", "bcbs-north-carolina", "Blue Cross and Blue Shield of North Carolina", "bcbs-nc"),
    (r"\bblue\s+cross.*minnesota|\bblue\s+cross\s+blue\s+shield\s+mn\b|\bblue\s+plus\b|\bstella\s+health|\bbcbs\s+minnesota|\baware\s+integrated", "bcbs-minnesota", "Blue Cross and Blue Shield of Minnesota (Stella Health)", "bcbs-mn"),
    (r"\bblue\s+cross.*massachusetts|\bbcbs\s+massachusetts", "bcbs-massachusetts", "Blue Cross Blue Shield of Massachusetts", "bcbs-ma"),
    (r"\bblue\s+cross.*alabama|\bbcbs\s+alabama", "bcbs-alabama", "Blue Cross and Blue Shield of Alabama", "bcbs-al"),
    (r"\bblue\s*cross.*tennessee|\bbcbs\s+tennessee|\bbluecare\s+tennessee|\bvolunteer\s+state\s+health\s+plan", "bcbs-tennessee", "BlueCross BlueShield of Tennessee", "bcbs-tn"),
    (r"\bblue\s*cross.*south\s+carolina|\bbcbs\s+south\s+carolina|\bbluechoice\s+healthplan|\binstil\s+health\b", "bcbs-south-carolina", "BlueCross BlueShield of South Carolina", "bcbs-sc"),
    (r"\bblue\s+cross.*louisiana|\blouisiana\s+blue|\bhmo\s+louisiana", "bcbs-louisiana", "Blue Cross and Blue Shield of Louisiana (Louisiana Blue)", "bcbs-la"),
    (r"\bblue\s+cross.*arizona|\baz\s+blue|\bbcbs\s+arizona", "bcbs-arizona", "Blue Cross Blue Shield of Arizona (AZ Blue)", "bcbs-az"),
    (r"\bcapital\s+blue\s*cross", "capital-blue-cross", "Capital Blue Cross", "capital-bc"),
    (r"\bcambia\b|\bregence\b|\basuris\b|\bbridgespan\b", "cambia-health-solutions", "Cambia Health Solutions (Regence BCBS)", "regence"),
    (r"\bpremera\b|\blifewise\b", "premera-blue-cross", "Premera Blue Cross", "premera-bc"),
    (r"\bdevoted\s+health", "devoted-health", "Devoted Health Inc.", "devoted-health"),
    (r"\bchristus\s+health", "christus-health-plan", "CHRISTUS Health Plan", "christus-health-plan"),
    (r"\bst\.?\s*luke'?s\s+health\s+(?:plan|system)", "st-lukes-health-plan", "St. Luke's Health Plan", "st-lukes-health-plan"),
    (r"\boscar\b", "oscar-health", "Oscar Health Inc.", "oscar-health"),
    (r"\bexcellus\b|\blifetime\s+healthcare", "lifetime-healthcare-excellus", "The Lifetime Healthcare Companies (Excellus BCBS)", "excellus-bcbs"),
    (r"\bhealth\s*partners\b(?!\s+plan)", "healthpartners", "HealthPartners Inc.", "healthpartners"),
    (r"\bintermountain\b|\bselect\s*health\b", "intermountain-selecthealth", "Intermountain Health (Select Health)", "selecthealth"),
    (r"\bcorewell\b|\bpriority\s+health|\bspectrum\s+health", "corewell-priority-health", "Corewell Health (Priority Health)", "priority-health"),
    (r"\bemblemhealth\b|\bhealth\s+insurance\s+plan\s+of\s+greater\s+new\s+york|\bhip\s+combined\b|\bconnecticare\b", "emblemhealth", "EmblemHealth (HIP / GHI / ConnectiCare)", "emblemhealth"),
    (r"\bpoint32health\b|\bharvard\s+pilgrim|\btufts\s+(?:health|associated)", "point32health", "Point32Health (Harvard Pilgrim / Tufts)", "point32health"),
    # Deep-audited & notable regional/IDN/BCBS/Medicaid payers
    (r"\bl\.?a\.?\s*care\b|\blocal\s+initiative\s+health\s+authority", "la-care-health-plan", "L.A. Care Health Plan", "la-care-health-plan"),
    (r"\bnetwork\s+health\b", "network-health", "Network Health", "network-health"),
    (r"\bsummacare\b", "summacare", "SummaCare Inc.", None),
    (r"\bblue\s+cross\s+of\s+idaho|\bbcbs\s+idaho", "bcbs-idaho", "Blue Cross of Idaho", "bcbs-idaho"),
    (r"\bblue\s+cross.*kansas\b(?!\s+city)|\bbcbs\s+kansas\b(?!\s+city)", "bcbs-kansas", "Blue Cross and Blue Shield of Kansas", "bcbs-kansas"),
    (r"\bblue\s+cross.*nebraska|\bbcbs\s+nebraska", "bcbs-nebraska", "Blue Cross and Blue Shield of Nebraska", "bcbs-nebraska"),
    (r"\bblue\s+cross.*north\s+dakota|\bnoridian\s+mutual|\bbcbs\s+north\s+dakota", "bcbs-north-dakota", "Blue Cross Blue Shield of North Dakota", "bcbs-north-dakota"),
    (r"\bblue\s+cross.*wyoming|\bbcbs\s+wyoming", "bcbs-wyoming", "Blue Cross Blue Shield of Wyoming", "bcbs-wyoming"),
    (r"\bblue\s+cross.*rhode\s+island|\bbcbs\s*(?:ri|rhode\s+island)", "bcbs-rhode-island", "Blue Cross & Blue Shield of Rhode Island (BCBSRI)", "bcbs-rhode-island"),
    (r"\bblue\s+cross.*mississippi|\bbcbs\s*ms\b|\bshared\s+health\s+mississippi|\bmississippi\s+true", "bcbs-mississippi", "Blue Cross & Blue Shield of Mississippi", None),
    (r"\bhawaii\s+medical\s+service|\bhmsa\b", "hmsa-bcbs-hawaii", "Hawaii Medical Service Association (HMSA)", "hmsa-bcbs-hawaii"),
    # UCare MN Medicaid & ACA books acquired by Medica (Oct 2026 / Jan 2027)
    (r"\bmedica\s+(?:holding|health|insurance)|\bmedica\b(?!\s+healthcare\s+plans)|\bucare\b", "medica-health-plans", "Medica Health Plans", "medica-health-plans"),
    (r"\bcommunity\s+first\s+health\s+plans|^community\s+first$", "community-first-health-plans", "Community First Health Plans", "community-first-health-plans"),
    (r"\bflorida\s+health\s+care\s+plan", "florida-health-care-plans", "Florida Health Care Plans", None),
    (r"\btrillium\s+health\s+resources", "trillium-health-resources", "Trillium Health Resources", "trillium-health-resources"),
    (r"\balliance\s+(?:health|behavioral\s+healthcare)", "alliance-health", "Alliance Health", "alliance-health"),
    (r"\bvaya\s+(?:health|partners)|\bpartners\s+(?:behavioral\s+)?health\s+management", "vaya-partners", "Vaya Partners", "vaya-partners"),
    (r"\bhealthfirst\b", "healthfirst-ny", "Healthfirst (NY)", "healthfirst-ny"),
    (r"\bmetroplus", "metroplus-health", "MetroPlus Health Plan", "metroplus-health"),
    (r"\bscan\s+group|\bscan\s+health", "scan-group", "SCAN Group (SCAN Health Plan)", "scan-group"),
    (r"\balignment\s+health", "alignment-healthcare", "Alignment Healthcare", "alignment-healthcare"),
    (r"\bclover\s+health", "clover-health", "Clover Health", "clover-health"),
    (r"\bzing\s+health", "zing-health", "Zing Health", None),
    (r"\bmutual\s+of\s+omaha", "mutual-of-omaha", "Mutual of Omaha", None),
    (r"\bmedical\s+mutual(?:\s+of\s+ohio)?|\bmedmutual\b|\bparamount\s+(?:advantage|care|health|insurance)", "medical-mutual-of-ohio", "Medical Mutual of Ohio", "medical-mutual-of-ohio"),
    (r"\bsentara\b|\boptima\s+health", "sentara-health-plans", "Sentara Health Plans", "sentara-health-plans"),
    (r"\bsutter\s+health|\bsutter\s+valley\s+hospitals", "sutter-health-plan", "Sutter Health Plan", None),
    (r"\bsharp\s+health", "sharp-health-plan", "Sharp Health Plan", "sharp-health-plan"),
    (r"\bscripps\b", "scripps-health-plan", "Scripps Health Plan", None),
    (r"\bcaloptima\b", "caloptima-health", "CalOptima Health", "caloptima-health"),
    (r"\binland\s+empire\s+health\s+plan|\biehp\b", "iehp", "Inland Empire Health Plan (IEHP)", "iehp"),
    (r"\bsan\s+francisco\s+health\s+plan", "sfhp", "San Francisco Health Plan", "sfhp"),
    (r"\bcentral\s+california\s+alliance", "ccah", "Central California Alliance for Health", "ccah"),
    (r"\bhealth\s+plan\s+of\s+san\s+mateo", "hpsm", "Health Plan of San Mateo", "hpsm"),
    (r"\balameda\s+alliance", "alameda-alliance", "Alameda Alliance for Health", "alameda-alliance"),
    (r"\bpartnership\s+healthplan", "partnership-healthplan-ca", "Partnership HealthPlan of California", "partnership-healthplan-ca"),
    (r"\bsanta\s+clara\s+family\s+health", "scfhp", "Santa Clara Family Health Plan", "scfhp"),
    (r"\bcommunity\s+health\s+group", "community-health-group-ca", "Community Health Group", "community-health-group-ca"),
    (r"\bhealth\s+plan\s+of\s+san\s+joaquin", "hpsj", "Health Plan of San Joaquin", "hpsj"),
    (r"\bkern\s+health\s+systems|\bkern\s+family\s+health", "kern-health-systems", "Kern Health Systems", "kern-health-systems"),
    (r"\bgold\s+coast\s+health\s+plan", "gold-coast-health-plan", "Gold Coast Health Plan", "gold-coast-health-plan"),
    (r"\bcontra\s+costa\s+health\s+plan", "contra-costa-health-plan", "Contra Costa Health Plan", "contra-costa-health-plan"),
    (r"\bcencal\b", "cencal-health", "CenCal Health", "cencal-health"),
    (r"\bmmm\s+holdings|\bmmm\s+healthcare|\bmmm\s+multi\s+health", "mmm-holdings-pr", "MMM Holdings (Puerto Rico)", None),
    (r"\bmcs\s+(?:life|advantage|healthcare)|medical\s+card\s+system", "mcs-puerto-rico", "Medical Card System (MCS Puerto Rico)", "mcs-puerto-rico"),
    (r"\bplan\s+de\s+salud\s+menonita", "menonita-pr", "Plan de Salud Menonita", None),
    (r"\bpresbyterian\s+health", "presbyterian-nm", "Presbyterian Healthcare Services", "presbyterian-nm"),
    (r"\bbanner\s+(?:–\s*)?university\s+family\s+care", "banner-university-family-care", "Banner – University Family Care", "banner-university-family-care"),
    (r"\bbanner\s+health", "banner-health", "Banner Health Plans", None),
    (r"\bquartz\s+health|^quartz$", "quartz-health", "Quartz Health Solutions", "quartz-health"),
    (r"\bdean\s+health|\bssm\s+health|\bwellfirst", "ssm-dean-health", "SSM Health / Dean Health Plan", None),
    (r"\bmercycare\b", "mercycare-health", "MercyCare Health Plans", None),
    (r"\bsanford\s+health(?:\s+plan)?", "sanford-health-plan", "Sanford Health Plan", "sanford-health-plan"),
    (r"\bavera\s+health\s+plans", "avera-health-plans", "Avera Health Plans", None),
    (r"\bmass\s+general\s+brigham\s+health|\ballways\s+health", "mgb-health-plan", "Mass General Brigham Health Plan", "mgb-health-plan"),
    (r"\bwellsense\b|\bboston\s+medical\s+center\s+health", "wellsense-health-plan", "WellSense Health Plan (BMCHP)", "wellsense-health-plan"),
    (r"\bneighborhood\s+health\s+plan\s+of\s+rhode\s+island", "nhpri", "Neighborhood Health Plan of Rhode Island", "nhpri"),
    (r"\bcommonwealth\s+care\s+alliance", "commonwealth-care-alliance", "Commonwealth Care Alliance (CCA)", "commonwealth-care-alliance"),
    (r"\bhealthfirst\s+health\s+plans|\bhealth\s+first\s+(?:health|commercial)\s+plans", "health-first-fl", "Health First Health Plans (FL)", None),
    (r"\bcapital\s+health\s+plan", "capital-health-plan-fl", "Capital Health Plan (FL)", None),
    (r"\bavmed\b", "avmed", "AvMed Health Plans", None),
    (r"\bcommunity\s+health\s+plan\s+of\s+washington|\bcommunity\s+health\s+network\s+of\s+washington", "chpw", "Community Health Plan of Washington", "chpw"),
    (r"\bcoordinated\s+care\b", "centene", "Centene Corporation (WellCare / Ambetter / Health Net)", "centene"),
    (r"\bpacificsource\b", "pacificsource", "PacificSource Health Plans", "pacificsource"),
    # CareOregon D-SNP + wholly-operated Oregon CCOs (Jackson Care Connect & Columbia Pacific CCO; Health Share of Oregon tracked separately)
    (r"\bcareoregon\b|\bjackson\s+care\s+connect|\bcolumbia\s+pacific", "careoregon", "CareOregon", "careoregon"),
    (r"\bmoda\s+(?:health|partners)", "moda-health", "Moda Health", None),
    (r"\bprovidence\s+(?:health(?:\s+(?:plan|&\s*services))?|st\.?\s*joseph\s+health)\b|^providence$", "providence-health-plan", "Providence Health Plan", None),
    (r"\bscott\s+(?:and|&)\s+white|\bbaylor\s+scott|\bfirstcare\s+health\s+plans", "baylor-scott-white-hp", "Baylor Scott & White Health Plan", "baylor-scott-white-hp"),
    (r"\bcolorado\s+access\b", "colorado-access", "Colorado Access", "colorado-access"),
    (r"\buniversity\s+of\s+utah\s+health\s+plans|\bhealthy\s+u\b", "university-of-utah-health-plans", "University of Utah Health Plans", "university-of-utah-health-plans"),
    (r"\bcommunity\s+health\s+choice", "community-health-choice-tx", "Community Health Choice (TX)", "community-health-choice-tx"),
    (r"\bparkland\s+community\s+health", "parkland-community-hp", "Parkland Community Health Plan", "parkland-community-hp"),
    (r"\bdriscoll\b", "driscoll-health-plan", "Driscoll Health Plan", "driscoll-health-plan"),
    (r"\btexas\s+children'?s\s+health\s+plan", "texas-childrens-hp", "Texas Children's Health Plan", "texas-childrens-hp"),
    (r"\bcook\s+children'?s\s+health\s+(?:plan|care\s+system|system)", "cook-childrens-hp", "Cook Children's Health Plan", "cook-childrens-hp"),
    (r"\bel\s+paso\s+first\s+health", "el-paso-first-hp", "El Paso First Health Plans", None),
    (r"\bmemorial\s+hermann\s+health\s+plan", "memorial-hermann-hp", "Memorial Hermann Health Plan", None),
    (r"\bsendero\s+health\s+plans", "sendero-health-plans", "Sendero Health Plans", None),
    (r"\bfriday\s+health", "friday-health-plans", "Friday Health Plans", None),
    (r"\bdenver\s+health\s+medical\s+plan", "denver-health-mp", "Denver Health Medical Plan", None),
    (r"\brockymountain|\brocky\s+mountain\s+health", "unitedhealth-group", "UnitedHealth Group (UnitedHealthcare)", "uhc-optum"),
    (r"\bmclaren\s+health\s+plan", "mclaren-health-plan", "McLaren Health Plan", "mclaren-health-plan"),
    (r"\bhap\b|\bhealth\s+alliance\s+plan\s+of\s+michigan|\bhenry\s+ford\s+health", "hap-henry-ford", "Henry Ford Health / HAP", "hap-henry-ford"),
    (r"\bmeridian\s+health\s+plan", "centene", "Centene Corporation (WellCare / Ambetter / Health Net)", "centene"),
    (r"\bcountycare\b|\bcook\s+county\s+health", "countycare-il", "CountyCare (Cook County Health)", "countycare-il"),
    (r"\bhealth\s+alliance\s+medical\s+plans|\bcarle\s+health", "carle-health-alliance", "Carle Health / Health Alliance", None),
    (r"\biu\s+health\s+plans|\bindiana\s+university\s+health", "iu-health-plans", "Indiana University Health Plans", None),
    (r"\bpassport\s+health\s+plan", "molina-healthcare", "Molina Healthcare Inc.", "molina"),
    (r"\bmvp\s+health", "mvp-health-care", "MVP Health Care", "mvp-health-care"),
    (r"\bvns\s+(?:health|choice)|\bvnsny\b|\bvisiting\s+nurse\s+service", "vns-health", "VNS Health", "vns-health"),
    (r"\belderplan\b|\bmjhs\b", "elderplan-mjhs", "Elderplan / MJHS", None),
    (r"\bvillagecare\b", "villagecaremax", "VillageCareMAX", None),
    (r"\bmagellan\b", "centene", "Centene Corporation (WellCare / Ambetter / Health Net)", "centene"),
    (r"\bcarelon\b", "elevance-health", "Elevance Health (Anthem / Wellpoint)", "elevance-anthem"),
    (r"\bamerihealth\b", "independence-health-group", "Independence Health Group (IBX)", "ibx"),
    (r"\bjohns\s+hopkins\s+health(?:care|\s+plans)|\bpriority\s+partners", "johns-hopkins-hp", "Johns Hopkins Health Plans", "johns-hopkins-hp"),
    (r"\bmedstar\s+family\s+choice", "medstar-family-choice", "MedStar Family Choice", "medstar-family-choice"),
    (r"\bhealth\s+partners\s+plan|\bjefferson\s+health\s+plans", "health-partners-plan", "Jefferson Health Plans (Health Partners)", "health-partners-plan"),
    (r"\bmaryland\s+physicians\s+care|\bmaryland\s+care\b", "maryland-care", "Maryland Physicians Care", "maryland-care"),
    (r"\bcommunity\s+behavioral\s+health\b", "community-behavioral-health", "Community Behavioral Health (CBH Philly)", "community-behavioral-health"),
    (r"\bhealth\s*share\s+of\s+oregon", "healthshare-of-oregon", "Health Share of Oregon", "healthshare-of-oregon"),
    (r"\bvirginia\s+premier", "sentara-health-plans", "Sentara Health Plans", "sentara-health-plans"),
    (r"\bmartin'?s\s+point\s+health", "martins-point-hc", "Martin's Point Health Care", None),
    (r"\btufts\s+health", "point32health", "Point32Health (Harvard Pilgrim / Tufts)", "point32health"),
    (r"\bnhp\b|\bneighborhood\s+health\s+plan\s+of\s+ri", "nhpri", "Neighborhood Health Plan of Rhode Island", "nhpri"),
    (r"\baloha\s*care\b", "alohacare", "AlohaCare", None),
    (r"\bohana\s+health", "centene", "Centene Corporation (WellCare / Ambetter / Health Net)", "centene"),
    (r"\bhealth\s+plan\s+of\s+nevada", "unitedhealth-group", "UnitedHealth Group (UnitedHealthcare)", "uhc-optum"),
    (r"\bprominence\s+health", "prominence-health", "Prominence Health Plan", None),
    (r"\bmountain\s+health\s+co-?op", "mountain-health-coop", "Mountain Health CO-OP", None),
    (r"\bcommon\s+ground\s+healthcare", "common-ground-hc", "Common Ground Healthcare Cooperative", None),
    (r"\bgroup\s+health\s+cooperative[-\s]+(?:of\s+south\s+central\s+wisconsin|scw)\b", "ghc-scw", "Group Health Cooperative of South Central Wisconsin", None),
    (r"\bchorus\s+community\s+health", "chorus-community-hp", "Chorus Community Health Plans", None),
    (r"\bmhs\s+health\s+wisconsin", "centene", "Centene Corporation (WellCare / Ambetter / Health Net)", "centene"),
    (r"\bmy\s+choice\s+wisconsin", "molina-healthcare", "Molina Healthcare Inc.", "molina"),
    (r"\bcommunity\s+care\s+inc", "community-care-wi", "Community Care Inc. (WI)", None),
    (r"\binclusa\b|\blakeland\s+care", "inclusa-wi", "Inclusa / My Choice Family Care", None),
    (r"\bcare\s+wisconsin", "molina-healthcare", "Molina Healthcare Inc.", "molina"),
    (r"\bcobalt\b", "cobalt-health", "Cobalt", None),
    (r"\bemergient\b", "emergient", "Emergient", None),
    (r"\bhealth\s+management\s+administrators", "health-management-administrators", "Health Management Administrators", None),
    # Regional QHP / MA issuers resolved via legal issuer name (preventing CDN/hostname misnaming)
    (r"\bimperial\s+(?:health\s+plan|insurance\s+companies|health\s+holdings)\b", "imperial-health-plan", "Imperial Health Plan / Imperial Insurance Companies", None),
    (r"\bantidote\s+health\b", "antidote-health", "Antidote Health", None),
    (r"\baspirus\b", "aspirus-health-plan", "Aspirus Health Plan", None),
    (r"\bpeak\s+health\b|\bwest\s+virginia\s+united\s+health\s+system\b", "peak-health", "Peak Health (WVU Medicine)", None),
    (r"\bcommunitycare\b|\bst\.?\s*francis\s+health\s+system.*st\.?\s*john", "communitycare-ok", "CommunityCare (OK)", None),
    (r"\balliant\s+health\s+plans\b", "alliant-health-plans", "Alliant Health Plans", None),
    (r"^harbor\s+health$", "harbor-health-tx", "Harbor Health", None),
    (r"^22\s+health$", "22-health", "22 Health (FL)", None),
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
                # Skip confirmed Dec 31, 2026 Medicare Advantage exits ahead of Jan 1, 2027 CMS-0057-F mandate:
                # H1189 (CHRISTUS TX/NM), H8298 & H0885 (Horizon/Braven Health NJ), H6202 (NextBlue ND), H1347 (Patrius/BCBS MS)
                if contract_no in {"H1189", "H8298", "H0885", "H6202", "H1347"}:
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
        # Skip non-MCO dental, NEMT transportation, pharmacy/PBM carveouts, pure PCCM programs (except Colorado Access RAE/PIHP),
        # closed MDwise (Jan 1, 2026), and Baylor Scott & White / FirstCare TX Medicaid exit (Aug 31, 2026)
        prog_l = program_raw.lower()
        plan_l = plan_raw.lower()
        parent_l = parent_raw.lower()
        is_co_access_rae = "colorado access" in parent_l or "colorado access" in plan_l
        if any(skip in prog_l for skip in ("dental", "transport", "non-emergency", "pharmacy", "pbm")) or (
            "pccm" in prog_l and not is_co_access_rae
        ) or any(
            skip in plan_l for skip in ("dentaquest", "mcna dental", "liberty dental", "delta dental", "mtm ", "modivcare", "logisticare", "optumrx", "magellan rx", "express scripts", "caremark", "mdwise", "scott & white", "firstcare health plans")
        ) or any(
            skip in parent_l for skip in ("optumrx", "dentaquest", "delta dental", "modivcare", "oklahoma health care authority", "mdwise", "baylor scott & white", "scott & white health plan")
        ):
            continue
        if not parent_raw and not plan_raw:
            continue
        if total_enr < 1000 and not parent_raw:
            continue
        # Operating-plan routing for Medicaid Table 4:
        # - Washington "Community Health Plan" is Community Health Plan of Washington (CHPW)
        # - Medicaid MCO rows with "AmeriHealth" / "Keystone First" / "PerformCare" / PA parent "Vista" belong to AmeriHealth Caritas
        # - Distinct subsidiaries (HealthSpring, Triple-S, CenCal, Driscoll, etc.) match plan_raw before parent_raw
        # - "Blue Cross Blue Shield Association" is a national federation; resolve via Plan Name
        if st_abbr == "WA" and plan_l == "community health plan":
            slug, cname, pid = ("chpw", "Community Health Plan of Washington", "chpw")
        elif "amerihealth" in plan_l or "amerihealth" in parent_l or "keystone first" in plan_l or "performcare" in parent_l or "performcare" in plan_l:
            slug, cname, pid = ("amerihealth-caritas", "AmeriHealth Caritas", "amerihealth-caritas")
        else:
            sub_match = match_subsidiary_override(plan_raw)
            if sub_match:
                slug, cname, pid = sub_match
            else:
                effective_parent = "" if any(x in parent_l for x in ("blue cross blue shield association", "vista")) else parent_raw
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

    # Stand-alone dental plan (SADP) fallback regex (primary filter is DentalOnlyPlan='Yes' in Plan Attributes PUF)
    sadp_rx = re.compile(
        r"dental|dencap|insuringsmiles|bestlife|dentegra|dominionnational|guardianlife|guardiananytime|metlife|"
        r"renaissance|solstice|truassure|unitedconcordia|ameritas|altus|dentaquest|emihealth|alpha-?dental|ncd\.com|beam",
        re.I,
    )

    # Known HIOS Issuer ID -> parent org overrides for trade/sub-brand names whose legal name omits parent
    qhp_hios_overrides: dict[str, str] = {
        "13262": "Arkansas Blue Cross and Blue Shield",  # Health Advantage (AR)
        "48772": "Arkansas Blue Cross and Blue Shield",  # Octave (AR)
        "31274": "Highmark Health",                      # Highmark BCBS West Virginia
        "76168": "Highmark Health",                      # Highmark BCBS Delaware
        "37160": "Blue Cross Blue Shield of North Dakota",
        "11269": "Blue Cross Blue Shield of Wyoming",
        "63251": "Community First Health Plans",         # Community First (TX)
        "59025": "Point32Health",                        # Harvard Pilgrim Health Care (NH)
        "19636": "Blue Cross and Blue Shield of Louisiana",  # HMO Louisiana
        "97176": "Blue Cross and Blue Shield of Louisiana",  # Louisiana Blue
        "74917": "McLaren Health Plan",                  # McLaren Health Plan Community (MI)
        "73107": "AmeriHealth Caritas",                  # First Choice Next (SC)
        "33863": "BlueCross BlueShield of South Carolina",  # InStil Health (SC)
        "98185": "Blue Cross Blue Shield of Michigan",   # Blue Care Network of Michigan
        "85533": "Imperial Insurance Companies",         # Imperial AZ (hosted on info.caremark.com)
        "34826": "Imperial Insurance Companies",         # Imperial TX (hosted on info.caremark.com)
        "98113": "Imperial Health Plan of the Southwest",  # Imperial UT (hosted on info.caremark.com)
    }

    # Secondary domain hints used ONLY when a HIOS Issuer ID is absent from Plan Attributes PUF
    qhp_domain_hints: list[tuple[str, str]] = [
        (r"uhc|unitedhealth", "UnitedHealth Group"),
        (r"aetna|cvs", "CVS Health"),
        (r"anthem|elevance|wellpoint|amerigroup", "Elevance Health"),
        (r"ambetter|centene|wellcare|sunshine|peachstate|superiorhealth|buckeye|silversummit|coordinatedcare|mhsindiana|healthnet", "Centene Corporation"),
        (r"molina", "Molina Healthcare"),
        (r"humana", "Humana Inc."),
        (r"hcsc|bcbsil|bcbstx|bcbsok|bcbsnm|bcbsmt", "Health Care Service Corporation"),
        (r"floridablue|bcbsfl|guidewell", "GuideWell Mutual Holding Corporation"),
        (r"bcbsnc", "Blue Cross and Blue Shield of North Carolina"),
        (r"bcbsmi|bcbsm", "Blue Cross Blue Shield of Michigan"),
        (r"bcbssc|bluechoicesc", "BlueCross BlueShield of South Carolina"),
        (r"bcbsal", "Blue Cross and Blue Shield of Alabama"),
        (r"bcbst\.com|bcbstn", "BlueCross BlueShield of Tennessee"),
        (r"bcbsla|louisianablue|lablue", "Blue Cross and Blue Shield of Louisiana"),
        (r"azblue|bcbsaz", "Blue Cross Blue Shield of Arizona"),
        (r"bcbsks\.com", "Blue Cross and Blue Shield of Kansas"),
        (r"bluekc", "Blue Cross and Blue Shield of Kansas City"),
        (r"nebraskablue|bcbsne", "Blue Cross and Blue Shield of Nebraska"),
        (r"bcbsnd", "Blue Cross Blue Shield of North Dakota"),
        (r"bcbswy|11269-wy|wy_json_notification", "Blue Cross Blue Shield of Wyoming"),
        (r"wellmark", "Wellmark Inc."),
        (r"arkansasbluecross|arkansasoctave|arkbluecross|healthadvantage-hmo", "Arkansas Blue Cross and Blue Shield"),
        (r"bcbsms", "Blue Cross & Blue Shield of Mississippi"),
        (r"highmark", "Highmark Health"),
        (r"amerihealthcaritas|firstchoicenext", "AmeriHealth Caritas"),
        (r"ibx\.com|amerihealth", "Independence Health Group"),
        (r"carefirst", "CareFirst Inc."),
        (r"horizonblue", "Horizon BCBS of New Jersey"),
        (r"caresource", "CareSource Management Group"),
        (r"oscar|hioscar", "Oscar Health Inc."),
        (r"kaiser", "Kaiser Permanente"),
        (r"selecthealth", "Intermountain Health"),
        (r"priorityhealth", "Corewell Health"),
        (r"medica\.com", "Medica Health Plans"),
        (r"securityhealth|shp-web-public", "Security Health Plan"),
        (r"sanfordhealthplan", "Sanford Health Plan"),
        (r"averahealthplans|avera\.org", "Avera Health Plans"),
        (r"quartzbenefits", "Quartz Health Solutions"),
        (r"deancare|ssmhealth", "SSM Health / Dean Health Plan"),
        (r"networkhealth", "Network Health"),
        (r"commongroundhealthcare", "Common Ground Healthcare Cooperative"),
        (r"ghcscw", "Group Health Cooperative of South Central Wisconsin"),
        (r"chorushealthplans", "Chorus Community Health Plans"),
        (r"christushealth", "CHRISTUS Health Plan"),
        (r"bswhealth|swhp", "Baylor Scott & White Health Plan"),
        (r"uhealthplan|utah\.edu", "University of Utah Health Plans"),
        (r"communityhealthchoice", "Community Health Choice"),
        (r"communityfirsthealthplans", "Community First Health Plans"),
        (r"senderohealth", "Sendero Health Plans"),
        (r"avmed", "AvMed Health Plans"),
        (r"healthfirst\.org|hf\.org", "Health First Health Plans"),
        (r"fhcp\.com", "Florida Health Care Plans"),
        (r"capitalhealth", "Capital Health Plan"),
        (r"medmutual", "Medical Mutual of Ohio"),
        (r"summacare", "SummaCare Inc."),
        (r"sentara|optimahealth", "Sentara Health Plans"),
        (r"mountainhealth|mhc\.coop", "Mountain Health CO-OP"),
        (r"modahealth", "Moda Health"),
        (r"pacificsource", "PacificSource Health Plans"),
        (r"regence|bridgespan|cambia", "Cambia Health Solutions"),
        (r"premera|lifewise", "Premera Blue Cross"),
        (r"mclaren", "McLaren Health Plan"),
        (r"harvardpilgrim|point32health", "Point32Health"),
        (r"hmsa\.com", "Hawaii Medical Service Association"),
        (r"wellsense", "WellSense Health Plan"),
        (r"healthpartners", "HealthPartners Inc."),
        (r"mercycare", "MercyCare Health Plans"),
        (r"hap\.org", "Henry Ford Health / HAP"),
        (r"healthalliance\.org", "Carle Health / Health Alliance"),
        (r"myiuhealth|iuhealthplans", "Indiana University Health Plans"),
        (r"bannerhealth", "Banner Health Plans"),
        (r"phs\.org|presbyterian", "Presbyterian Healthcare Services"),
        (r"upmchealthplan", "UPMC Health Plan"),
        (r"geisinger", "Geisinger / Risant Health"),
        (r"capbluecross", "Capital Blue Cross"),
    ]
    qhp_compiled = [(re.compile(pat, re.I), hint) for pat, hint in qhp_domain_hints]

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
        # Skip Cigna and Baylor Scott & White QHP rows — both withdrew from ACA Marketplaces effective Jan 1, 2027
        if re.search(r"\bcigna\b|bswhealth|swhp", match_haystack, re.I):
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
        availity_hub = next((h for h in hubs_snap.get("hubs", []) if h.get("hub_id") == "availity"), None)
        if availity_hub:
            for ap in availity_hub.get("payers", []):
                raw_name = ap["raw_payer_name"]
                mpid = ap.get("matched_payer_id")
                if mpid:
                    # Find org by matched_payer_id
                    target = next((o for o in orgs.values() if o["matched_payer_id"] == mpid), None)
                else:
                    slug, cname, pid = normalize_parent_org(raw_name)
                    target = _ensure_org(orgs, slug, cname, pid)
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
                    target = next((o for o in orgs.values() if o["matched_payer_id"] == mpid), None)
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
