"""Free, unauthenticated public lead discovery backed by OpenStreetMap APIs.

Combines two permitted public OSM sources without scraping search engines or bypassing controls:
1. Overpass API exact educational tag queries (training, prep_school, coaching_school,
   language_school, education=coaching/training, office=educational_institution).
2. Photon OSM POI search API (keyword + city) hydrated with official tags via batched
   Overpass ID lookup (`node(id:...);way(id:...);out tags center;`).

Respects polite rate limits, sets an honest User-Agent, validates/normalizes extracted
contact details, never guesses emails, and tracks exact source URLs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

import requests

from radar.config import ResearchConfig
from radar.database.repository import RadarRepository
from radar.discovery.base import DiscoveryProvider, LeadCandidate
from radar.discovery.deduplication import check_duplicate
from radar.qualification.scoring import score_and_persist_lead
from radar.research.researcher import research_lead
from radar.research.website_fetcher import WebsiteFetcher
from radar.utils.logging import get_logger
from radar.utils.normalization import (
    clean_text,
    extract_domain,
    normalize_business_name,
    normalize_email,
    normalize_phone,
    normalize_url,
)

logger = get_logger("discovery.osm")

OVERPASS_ENDPOINTS: tuple[str, ...] = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
PHOTON_ENDPOINT = "https://photon.komoot.io/api/"

DEFAULT_USER_AGENT = "RADAR-B2B-Discovery/0.2 (local research tool; OpenStreetMap fair use)"

# Configurable geography: AP & Telangana first, plus major Indian cities for national expansion.
# Format: city -> (state, south, west, north, east)
INDIA_CITY_BBOXES: dict[str, tuple[str, float, float, float, float]] = {
    # Telangana
    "Hyderabad": ("Telangana", 17.22, 78.25, 17.58, 78.62),
    "Secunderabad": ("Telangana", 17.42, 78.46, 17.52, 78.57),
    "Warangal": ("Telangana", 17.88, 79.48, 18.08, 79.70),
    "Karimnagar": ("Telangana", 18.38, 79.07, 18.50, 79.20),
    "Nizamabad": ("Telangana", 18.62, 78.05, 18.73, 78.15),
    "Khammam": ("Telangana", 17.20, 80.10, 17.30, 80.20),
    "Mahbubnagar": ("Telangana", 16.70, 77.95, 16.79, 78.05),
    # Andhra Pradesh
    "Visakhapatnam": ("Andhra Pradesh", 17.64, 83.14, 17.84, 83.40),
    "Vijayawada": ("Andhra Pradesh", 16.44, 80.55, 16.58, 80.74),
    "Guntur": ("Andhra Pradesh", 16.24, 80.38, 16.36, 80.50),
    "Tirupati": ("Andhra Pradesh", 13.56, 79.35, 13.70, 79.50),
    "Kakinada": ("Andhra Pradesh", 16.92, 82.18, 17.04, 82.30),
    "Rajahmundry": ("Andhra Pradesh", 16.95, 81.73, 17.06, 81.84),
    "Nellore": ("Andhra Pradesh", 14.40, 79.93, 14.50, 80.04),
    "Kurnool": ("Andhra Pradesh", 15.77, 77.98, 15.88, 78.10),
    "Anantapur": ("Andhra Pradesh", 14.63, 77.55, 14.74, 77.65),
    "Kadapa": ("Andhra Pradesh", 14.42, 78.77, 14.52, 78.88),
    "Chittoor": ("Andhra Pradesh", 13.17, 78.82, 13.28, 78.95),
    "Eluru": ("Andhra Pradesh", 16.68, 81.04, 16.76, 81.16),
    "Ongole": ("Andhra Pradesh", 15.47, 80.00, 15.55, 80.10),
    # Other major Indian cities (for later national expansion)
    "Bengaluru": ("Karnataka", 12.83, 77.46, 13.14, 77.78),
    "Chennai": ("Tamil Nadu", 12.90, 80.14, 13.20, 80.32),
    "Pune": ("Maharashtra", 18.42, 73.74, 18.64, 73.98),
    "Mumbai": ("Maharashtra", 18.90, 72.77, 19.28, 72.98),
    "New Delhi": ("Delhi", 28.48, 77.05, 28.76, 77.35),
    "Kochi": ("Kerala", 9.90, 76.22, 10.10, 76.38),
}

# Backwards-compatible alias kept for callers expecting AP_TEL_CITIES.
AP_TEL_CITIES: dict[str, tuple[str, float, float, float, float]] = {
    city: spec
    for city, spec in INDIA_CITY_BBOXES.items()
    if spec[0] in ("Telangana", "Andhra Pradesh")
}

STATE_TO_CITIES: dict[str, list[str]] = {}
for _city, (_state, *_bbox) in INDIA_CITY_BBOXES.items():
    STATE_TO_CITIES.setdefault(_state, []).append(_city)

DEFAULT_TARGET_STATES: list[str] = ["Telangana", "Andhra Pradesh"]
DEFAULT_KEYWORDS: list[str] = [
    "coaching",
    "academy",
    "JEE NEET",
    "GATE",
    "institute",
    "training",
    "programming",
]

# Keywords used to confirm a business is likely a coaching / training centre.
RELEVANT_KEYWORDS: tuple[str, ...] = (
    "coaching",
    "academy",
    "institute",
    "tutorial",
    "tutorials",
    "classes",
    "training",
    "jee",
    "iit",
    "neet",
    "gate",
    "upsc",
    "ias",
    "civils",
    "ssc",
    "cat",
    "clat",
    "cuet",
    "eamcet",
    "eapcet",
    "banking",
    "railway",
    "competitive",
    "tuition",
    "spoken english",
    "ielts",
    "gre",
    "toefl",
    "python",
    "java",
    "programming",
    "coding",
    "software",
    "data science",
    "machine learning",
    "computer",
    "technologies",
    "edutech",
    "prep",
    "study circle",
    "study centre",
    "study center",
    "ca ",
    "chartered",
    "foundation",
    "learning",
    "language",
)

# Names strongly indicating non-coaching organizations (skip noise from OSM tags).
EXCLUDED_NAME_KEYWORDS: tuple[str, ...] = (
    "primary school",
    "high school",
    "public school",
    "elementary",
    "kindergarten",
    "preschool",
    "pre-school",
    "play school",
    "montessori",
    "hospital",
    "clinic",
    "pharmacy",
    "dental",
    "medical sciences",
    "medical college",
    "bakery",
    "restaurant",
    "hotel",
    "hostel",
    "gym",
    "fitness",
    "salon",
    "beauty",
    "lakme",
    "makeup",
    "fashion",
    "driving school",
    "motor driving",
    "dance",
    "music",
    "guitar",
    "tennis",
    "cricket",
    "badminton",
    "football",
    "soccer",
    "sports",
    "swimming",
    "chess",
    "martial arts",
    "karate",
    "taekwondo",
    "yoga",
    "police",
    "government",
    "govt",
    "zilla parishad",
    "mandal parishad",
    "municipal",
    "anganwadi",
    "toll gate",
    "main gate",
    "entry gate",
    "exit gate",
    "gate road",
    "gate no",
    "railway gate",
    "cross road",
    "bus stop",
    "park",
    "temple",
    "church",
    "mosque",
    "apartments",
    "residency",
    "indian institute of technology",
    "indian institute of management",
    "national institute of technology",
    "university",
    "degree college",
    "library",
    "healthcenter",
    "health center",
    "geological survey",
    "district institute of education",
    "teacher training",
)

# Short bare names that are OSM placeholders or physical gates, not real businesses.
_GENERIC_NAMES = frozenset(
    {
        "coaching center",
        "coaching centre",
        "tuition center",
        "tuition centre",
        "training center",
        "training centre",
        "study center",
        "study centre",
        "academy",
        "institute",
        "tutorials",
        "classes",
    }
)

_HIGH_VALUE_AMENITIES = frozenset(
    {
        "training",
        "prep_school",
        "coaching_school",
        "cram_school",
        "language_school",
    }
)


@dataclass
class OSMDiscoveryResult:
    """Aggregated result from a public OSM discovery run."""

    cities_queried: list[str] = field(default_factory=list)
    total_found: int = 0
    with_website: int = 0
    with_email: int = 0
    candidates: list[LeadCandidate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    sources_used: list[str] = field(default_factory=list)


@dataclass
class DiscoveryImportReport:
    """Summary of discovering, importing, optionally researching, and scoring leads."""

    discovered: int = 0
    imported: int = 0
    duplicates_skipped: int = 0
    ambiguous_duplicates: int = 0
    researched: int = 0
    verified_emails_found: int = 0
    with_website: int = 0
    with_email: int = 0
    lead_ids: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def classify_sub_industry(name: str, tags: dict[str, str] | None = None) -> str:
    """Infer a concise training category from business name and OSM tags."""
    low = name.lower()
    t = tags or {}
    if any(k in low for k in ("jee", "iit", "neet", "eamcet", "eapcet", "aiims")):
        return "JEE / NEET Coaching"
    if "gate" in low or "ese" in low:
        return "GATE / Engineering Coaching"
    if any(k in low for k in ("upsc", "ias", "ips", "civils", "civil services", "appsc", "tspsc")):
        return "UPSC / State PSC Coaching"
    if any(k in low for k in ("ssc", "banking", "bank ", "ibps", "rrb", "railway", "police")):
        return "Competitive Exam Coaching"
    if any(k in low for k in ("python", "java", "coding", "programming", "software", "data science", "computer", "full stack", "aws", "devops", "testing", "it training", "technologies", "sap ")):
        return "Programming & Technical Training"
    if any(k in low for k in ("ielts", "toefl", "gre", "gmat", "spoken english", "english")) or t.get("amenity") == "language_school":
        return "Language & Test Prep"
    if any(k in low for k in ("ca ", "cma", "cs ", "chartered", "commerce", "tally")):
        return "Professional & Finance Training"
    if any(k in low for k in ("cat ", "mba", "clat")):
        return "Management / Law Entrance Coaching"
    if t.get("amenity") == "prep_school" or "coaching" in low:
        return "Competitive Exam Coaching"
    if t.get("amenity") == "training" or "training" in low:
        return "Professional Training Academy"
    return "Coaching & Training Institute"


def _is_relevant_business(
    name: str,
    tags: dict[str, str],
    extra_keywords: list[str] | None = None,
) -> tuple[bool, list[str]]:
    import re

    low = name.lower().strip()
    if len(low) < 4 or low in _GENERIC_NAMES:
        return False, []

    # Reject physical gates/entrances (e.g. "Thukaram Gate", "Gate - 3", "Dubai Gate").
    if re.search(r"\bgate\b", low) and not any(
        ctx in low for ctx in ("coaching", "academy", "institute", "classes", "tutorial", "training", "prep", "center", "centre")
    ):
        return False, []

    # Reject IIT/NIT campus facilities unless explicitly a coaching centre.
    if re.search(r"\biit\b", low) and not any(
        ctx in low for ctx in ("coaching", "academy", "jee", "classes", "tutorial", "foundation", "prep")
    ):
        return False, []

    # Never accept roads, residential buildings, parks, or places of worship.
    if tags.get("highway") or tags.get("landuse") or tags.get("leisure"):
        return False, []
    if tags.get("amenity") in ("place_of_worship", "school", "university", "hospital", "clinic", "bank", "restaurant", "cafe"):
        # Only keep if explicitly tagged/named as competitive exam or software coaching.
        if not any(k in low for k in ("coaching", "jee", "neet", "upsc", "civils", "gate ", "python", "coding", "programming", "training institute", "it training")):
            return False, []

    if any(bad in low for bad in EXCLUDED_NAME_KEYWORDS):
        return False, []

    amenity = (tags.get("amenity") or "").lower()
    education = (tags.get("education") or "").lower()
    office = (tags.get("office") or "").lower()

    matched: list[str] = []
    search_kws = list(RELEVANT_KEYWORDS)
    if extra_keywords:
        for ek in extra_keywords:
            tok = ek.strip().lower()
            if tok and tok not in search_kws:
                search_kws.append(tok)

    for kw in search_kws:
        kw_clean = kw.strip().lower()
        if not kw_clean:
            continue
        if len(kw_clean) <= 5:
            if re.search(rf"\b{re.escape(kw_clean)}\b", low):
                matched.append(kw_clean)
        elif kw_clean in low:
            matched.append(kw_clean)

    if amenity in _HIGH_VALUE_AMENITIES or education in ("coaching", "training", "tuition"):
        matched.append(f"tag:{amenity or education}")
        return True, list(dict.fromkeys(matched))

    if office == "educational_institution" and matched:
        matched.append("tag:educational_institution")
        return True, list(dict.fromkeys(matched))

    if matched:
        return True, list(dict.fromkeys(matched))

    return False, []


def _normalize_osm_tags_to_candidate(
    *,
    osm_type: str,
    osm_id: int,
    tags: dict[str, Any],
    fallback_city: str,
    fallback_state: str,
    industry: str,
    discovery_query: str,
    extra_keywords: list[str] | None = None,
) -> LeadCandidate | None:
    str_tags = {str(k): str(v) for k, v in (tags or {}).items()}
    name = clean_text(str_tags.get("name") or str_tags.get("name:en"))
    if not name:
        return None

    relevant, matched_kw = _is_relevant_business(name, str_tags, extra_keywords=extra_keywords)
    if not relevant:
        return None

    raw_website = clean_text(
        str_tags.get("website") or str_tags.get("contact:website") or str_tags.get("url")
    )
    website = normalize_url(raw_website) if raw_website else ""
    domain = extract_domain(website) if website else ""
    # Do not store OSM/social links as official business websites.
    if domain in ("facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "linkedin.com"):
        website = ""
        domain = ""

    raw_email = clean_text(str_tags.get("email") or str_tags.get("contact:email"))
    public_email = normalize_email(raw_email) if raw_email else ""

    raw_phone = clean_text(
        str_tags.get("phone")
        or str_tags.get("contact:phone")
        or str_tags.get("contact:mobile")
        or str_tags.get("mobile")
    )
    public_phone = normalize_phone(raw_phone) if raw_phone else ""

    city = clean_text(str_tags.get("addr:city") or fallback_city)
    state = clean_text(str_tags.get("addr:state") or fallback_state)
    source_url = f"https://www.openstreetmap.org/{osm_type}/{osm_id}"

    # Honest contact verification: only mark listed_public_source when OSM explicitly supplies it.
    if public_email:
        verification_status = "listed_public_source"
        email_source_url = source_url
    else:
        verification_status = "missing"
        email_source_url = ""

    sub_ind = classify_sub_industry(name, str_tags)
    amenity_label = str_tags.get("amenity") or str_tags.get("education") or str_tags.get("office") or ""
    note_parts = [f"Discovered via OpenStreetMap ({source_url})."]
    if matched_kw:
        note_parts.append(f"Matched signals: {', '.join(matched_kw[:6])}.")
    if amenity_label:
        note_parts.append(f"OSM category: {amenity_label}.")
    if raw_website and not website:
        note_parts.append(f"Social/non-official link noted: {raw_website}.")

    return LeadCandidate(
        business_name=name,
        industry=industry or "Coaching & Training Institute",
        sub_industry=sub_ind,
        website=website,
        domain=domain,
        city=city,
        state=state,
        country="India",
        public_email=public_email,
        public_phone=public_phone,
        source_url=source_url,
        source_type="osm_public",
        notes=" ".join(note_parts),
        is_demo=False,
        contact_verification_status=verification_status,
        email_source_url=email_source_url,
        discovery_query=discovery_query,
        priority_tier="LOW",
    )


def _post_overpass(
    query: str,
    *,
    session: requests.Session,
    timeout_seconds: int,
    user_agent: str,
) -> tuple[dict[str, Any] | None, str]:
    last_err = ""
    for ep in OVERPASS_ENDPOINTS:
        try:
            resp = session.post(
                ep,
                data={"data": query},
                headers={"User-Agent": user_agent},
                timeout=timeout_seconds + 5,
            )
            if resp.status_code == 200:
                return resp.json(), ""
            last_err = f"{ep}: HTTP {resp.status_code}"
            logger.warning("Overpass error %s", last_err)
        except Exception as exc:
            last_err = f"{ep}: {exc}"
            logger.warning("Overpass request failed: %s", last_err)
    return None, last_err


def _fetch_overpass_city_tags(
    city: str,
    state: str,
    bbox: tuple[float, float, float, float],
    *,
    industry: str,
    max_elements: int,
    extra_keywords: list[str] | None,
    session: requests.Session,
    timeout_seconds: int,
    user_agent: str,
) -> tuple[list[LeadCandidate], str]:
    s, w, n, e = bbox
    query = f"""
    [out:json][timeout:{timeout_seconds}];
    (
      nwr["amenity"="training"]["name"]({s},{w},{n},{e});
      nwr["amenity"="prep_school"]["name"]({s},{w},{n},{e});
      nwr["amenity"="coaching_school"]["name"]({s},{w},{n},{e});
      nwr["amenity"="cram_school"]["name"]({s},{w},{n},{e});
      nwr["amenity"="language_school"]["name"]({s},{w},{n},{e});
      nwr["education"~"^(coaching|training|tuition)$"]["name"]({s},{w},{n},{e});
      nwr["office"="educational_institution"]["name"]({s},{w},{n},{e});
    );
    out tags center {max_elements};
    """
    data, err = _post_overpass(
        query, session=session, timeout_seconds=timeout_seconds, user_agent=user_agent
    )
    if data is None:
        return [], err

    candidates: list[LeadCandidate] = []
    for el in data.get("elements", []):
        osm_type = str(el.get("type") or "node")
        osm_id = el.get("id")
        if osm_id is None:
            continue
        cand = _normalize_osm_tags_to_candidate(
            osm_type=osm_type,
            osm_id=int(osm_id),
            tags=el.get("tags") or {},
            fallback_city=city,
            fallback_state=state,
            industry=industry,
            discovery_query=f"overpass:{city}:{state}",
            extra_keywords=extra_keywords,
        )
        if cand is not None:
            candidates.append(cand)
    return candidates, ""


def _search_photon_and_hydrate(
    city: str,
    state: str,
    keywords: list[str],
    *,
    industry: str,
    limit_per_keyword: int,
    delay_seconds: float,
    session: requests.Session,
    timeout_seconds: int,
    user_agent: str,
) -> tuple[list[LeadCandidate], list[str]]:
    """Query Photon OSM search API and hydrate full OSM tags in one batched Overpass query."""
    found_refs: dict[tuple[str, int], dict[str, Any]] = {}
    errors: list[str] = []
    osm_type_map = {"N": "node", "W": "way", "R": "relation"}

    for kw in keywords:
        q = f"{kw} {city}".strip()
        try:
            resp = session.get(
                PHOTON_ENDPOINT,
                params={"q": q, "limit": limit_per_keyword, "lang": "en"},
                headers={"User-Agent": user_agent},
                timeout=timeout_seconds,
            )
            if resp.status_code != 200:
                errors.append(f"Photon '{q}': HTTP {resp.status_code}")
                continue
            features = resp.json().get("features", [])
        except Exception as exc:
            errors.append(f"Photon '{q}': {exc}")
            continue

        for feat in features:
            props = feat.get("properties") or {}
            country_code = str(props.get("countrycode") or "").upper()
            if country_code and country_code != "IN":
                continue
            feat_state = clean_text(props.get("state"))
            if state and feat_state and state.lower() not in feat_state.lower():
                continue
            raw_type = str(props.get("osm_type") or "").upper()
            osm_type = osm_type_map.get(raw_type)
            osm_id = props.get("osm_id")
            if not osm_type or osm_id is None:
                continue
            key = (osm_type, int(osm_id))
            if key not in found_refs:
                found_refs[key] = {
                    "name": clean_text(props.get("name")),
                    "city": clean_text(props.get("city")) or city,
                    "state": feat_state or state,
                    "query": f"photon:{kw}:{city}",
                }
        if delay_seconds > 0:
            time.sleep(delay_seconds)

    if not found_refs:
        return [], errors

    # Batch-fetch full OSM tags for discovered IDs via a single lightweight Overpass call.
    node_ids = [str(oid) for (otype, oid) in found_refs if otype == "node"]
    way_ids = [str(oid) for (otype, oid) in found_refs if otype == "way"]
    rel_ids = [str(oid) for (otype, oid) in found_refs if otype == "relation"]

    parts: list[str] = []
    if node_ids:
        parts.append(f"node(id:{','.join(node_ids[:150])});")
    if way_ids:
        parts.append(f"way(id:{','.join(way_ids[:150])});")
    if rel_ids:
        parts.append(f"relation(id:{','.join(rel_ids[:100])});")

    hydrated_tags: dict[tuple[str, int], dict[str, Any]] = {}
    if parts:
        hydrate_query = f"[out:json][timeout:{timeout_seconds}];({' '.join(parts)});out tags center;"
        data, err = _post_overpass(
            hydrate_query,
            session=session,
            timeout_seconds=timeout_seconds,
            user_agent=user_agent,
        )
        if data is not None:
            for el in data.get("elements", []):
                otype = str(el.get("type") or "")
                oid = el.get("id")
                if otype and oid is not None:
                    hydrated_tags[(otype, int(oid))] = el.get("tags") or {}
        elif err:
            errors.append(f"Overpass hydration ({city}): {err}")

    candidates: list[LeadCandidate] = []
    for (osm_type, osm_id), meta in found_refs.items():
        tags = hydrated_tags.get((osm_type, osm_id)) or {"name": meta["name"]}
        cand = _normalize_osm_tags_to_candidate(
            osm_type=osm_type,
            osm_id=osm_id,
            tags=tags,
            fallback_city=meta["city"],
            fallback_state=meta["state"],
            industry=industry,
            discovery_query=meta["query"],
            extra_keywords=keywords,
        )
        if cand is not None:
            candidates.append(cand)
    return candidates, errors


def _candidate_priority_key(cand: LeadCandidate, prioritize_contacts: bool) -> tuple[int, int, int, str]:
    if not prioritize_contacts:
        return (0, 0, 0, cand.business_name.lower())
    return (
        0 if cand.public_email else 1,
        0 if cand.website else 1,
        0 if cand.public_phone else 1,
        cand.business_name.lower(),
    )


def _deduplicate_candidates(candidates: list[LeadCandidate]) -> list[LeadCandidate]:
    """Deduplicate raw candidates in-memory by source URL, domain, email, or normalized name+city."""
    seen_urls: set[str] = set()
    seen_domains: set[str] = set()
    seen_emails: set[str] = set()
    seen_name_city: set[tuple[str, str]] = set()
    unique: list[LeadCandidate] = []

    for cand in candidates:
        if cand.source_url and cand.source_url in seen_urls:
            continue
        if cand.domain and cand.domain in seen_domains:
            continue
        if cand.public_email and cand.public_email in seen_emails:
            continue
        nc_key = (normalize_business_name(cand.business_name), cand.city.lower().strip())
        if nc_key[0] and nc_key in seen_name_city:
            continue

        if cand.source_url:
            seen_urls.add(cand.source_url)
        if cand.domain:
            seen_domains.add(cand.domain)
        if cand.public_email:
            seen_emails.add(cand.public_email)
        if nc_key[0]:
            seen_name_city.add(nc_key)
        unique.append(cand)
    return unique


def discover_osm_leads(
    cities: list[str] | None = None,
    *,
    industry: str = "Coaching & Training Institute",
    keywords: list[str] | None = None,
    max_prospects: int = 40,
    max_per_city: int = 40,
    prioritize_websites_and_emails: bool = True,
    use_photon_search: bool = True,
    delay_seconds: float = 0.8,
    timeout_seconds: int = 20,
    session: requests.Session | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
    progress_cb: Callable[[str], None] | None = None,
) -> OSMDiscoveryResult:
    """Discover real coaching/training institutes from public OpenStreetMap APIs."""
    target_cities = [c for c in (cities or ["Hyderabad", "Visakhapatnam", "Vijayawada", "Guntur", "Tirupati"]) if c in INDIA_CITY_BBOXES]
    active_keywords = [k.strip() for k in (keywords or DEFAULT_KEYWORDS) if k.strip()]
    sess = session or requests.Session()

    raw_candidates: list[LeadCandidate] = []
    errors: list[str] = []
    sources_used: list[str] = []

    for city in target_cities:
        state, s, w, n, e = INDIA_CITY_BBOXES[city]
        if progress_cb:
            progress_cb(f"Querying OpenStreetMap Overpass for {city}, {state}...")

        ov_cands, ov_err = _fetch_overpass_city_tags(
            city,
            state,
            (s, w, n, e),
            industry=industry,
            max_elements=max(20, max_per_city),
            extra_keywords=active_keywords,
            session=sess,
            timeout_seconds=timeout_seconds,
            user_agent=user_agent,
        )
        if ov_cands:
            raw_candidates.extend(ov_cands)
            if "overpass_api" not in sources_used:
                sources_used.append("overpass_api")
        if ov_err:
            errors.append(f"Overpass {city}: {ov_err}")

        if use_photon_search and active_keywords:
            if progress_cb:
                progress_cb(f"Searching Photon OSM directory for {city} keywords...")
            ph_cands, ph_errs = _search_photon_and_hydrate(
                city,
                state,
                active_keywords,
                industry=industry,
                limit_per_keyword=10,
                delay_seconds=delay_seconds,
                session=sess,
                timeout_seconds=timeout_seconds,
                user_agent=user_agent,
            )
            if ph_cands:
                raw_candidates.extend(ph_cands)
                if "photon_osm_search" not in sources_used:
                    sources_used.append("photon_osm_search")
            errors.extend(ph_errs)

        if delay_seconds > 0:
            time.sleep(delay_seconds)

    # Sort before deduplicating so records with website/email win over bare duplicates.
    raw_candidates.sort(key=lambda c: _candidate_priority_key(c, prioritize_websites_and_emails))
    unique = _deduplicate_candidates(raw_candidates)
    selected = unique[: max(1, int(max_prospects))]

    with_website = sum(1 for c in selected if c.website)
    with_email = sum(1 for c in selected if c.public_email)
    logger.info(
        "OSM discovery complete: cities=%d raw=%d unique=%d selected=%d website=%d email=%d",
        len(target_cities),
        len(raw_candidates),
        len(unique),
        len(selected),
        with_website,
        with_email,
    )

    return OSMDiscoveryResult(
        cities_queried=target_cities,
        total_found=len(selected),
        with_website=with_website,
        with_email=with_email,
        candidates=selected,
        errors=errors,
        sources_used=sources_used,
    )


def discover_and_import_leads(
    repo: RadarRepository,
    *,
    cities: list[str],
    industry: str = "Coaching & Training Institute",
    sub_industry: str = "",
    keywords: list[str] | None = None,
    max_prospects: int = 40,
    prioritize_websites_and_emails: bool = True,
    use_photon_search: bool = True,
    auto_research_websites: bool = True,
    research_config: ResearchConfig | None = None,
    campaign_id: int | None = None,
    delay_seconds: float = 0.8,
    session: requests.Session | None = None,
    progress_cb: Callable[[str], None] | None = None,
    industry_profile: str = "",
    business_category: str = "",
) -> DiscoveryImportReport:
    """Discover, deduplicate, persist, optionally research websites, and score real leads."""
    disc = discover_osm_leads(
        cities=cities,
        industry=industry,
        keywords=keywords,
        max_prospects=max_prospects,
        prioritize_websites_and_emails=prioritize_websites_and_emails,
        use_photon_search=use_photon_search,
        delay_seconds=delay_seconds,
        session=session,
        progress_cb=progress_cb,
    )
    for cand in disc.candidates:
        if industry_profile:
            cand.industry_profile = industry_profile
        if business_category:
            cand.business_category = business_category
        if sub_industry:
            cand.sub_industry = sub_industry

    report = DiscoveryImportReport(
        discovered=len(disc.candidates),
        errors=list(disc.errors),
    )
    existing = repo.find_leads_for_dedup()
    fetcher = WebsiteFetcher(research_config or ResearchConfig(), repo=repo) if auto_research_websites else None

    for idx, cand in enumerate(disc.candidates, start=1):
        payload = cand.to_dict()
        if campaign_id is not None:
            payload["campaign_id"] = campaign_id

        dup = check_duplicate(payload, existing)
        if dup is not None:
            if dup.match_type == "exact":
                report.duplicates_skipped += 1
            else:
                report.ambiguous_duplicates += 1
                repo.create_duplicate_review(
                    payload,
                    candidate_lead_id=dup.candidate_lead_id,
                    match_signals=dup.signals,
                    match_type=dup.match_type,
                )
            continue

        lead_id = repo.create_lead(payload)
        repo.add_activity(
            lead_id=lead_id,
            activity_type="LEAD_DISCOVERED",
            description=f"Discovered via public OSM source ({cand.source_url}).",
            metadata={"query": cand.discovery_query, "source_type": cand.source_type},
        )
        snapshot = dict(payload)
        snapshot["id"] = lead_id
        existing.append(snapshot)
        report.imported += 1
        report.lead_ids.append(lead_id)

        if auto_research_websites and fetcher is not None and cand.website:
            if progress_cb:
                progress_cb(f"Researching official website ({idx}/{len(disc.candidates)}): {cand.business_name}")
            res = research_lead(repo, lead_id, fetcher, use_cache=True)
            if res.status in ("COMPLETED", "PARTIAL"):
                report.researched += 1

        score_and_persist_lead(repo, lead_id)
        updated = repo.get_lead(lead_id)
        if updated:
            if updated.get("website"):
                report.with_website += 1
            if updated.get("public_email"):
                report.with_email += 1
                if updated.get("contact_verification_status") in (
                    "verified_website_page",
                    "listed_public_source",
                ):
                    report.verified_emails_found += 1

    return report


class OSMDiscoveryProvider(DiscoveryProvider):
    """Concrete DiscoveryProvider backed by OpenStreetMap public APIs."""

    name = "osm_public"

    def __init__(
        self,
        cities: list[str] | None = None,
        industry: str = "Coaching & Training Institute",
        keywords: list[str] | None = None,
        max_prospects: int = 40,
        prioritize_websites_and_emails: bool = True,
        use_photon_search: bool = True,
    ) -> None:
        self._cities = cities or ["Hyderabad", "Visakhapatnam", "Vijayawada", "Guntur", "Tirupati"]
        self._industry = industry
        self._keywords = keywords
        self._max_prospects = max_prospects
        self._prioritize = prioritize_websites_and_emails
        self._use_photon = use_photon_search

    @property
    def provider_name(self) -> str:
        return "osm_public"

    def discover(self, query: DiscoveryQuery) -> list[LeadCandidate]:
        cities = list(query.city.split(",")) if query.city else list(self._cities)
        keywords = list(query.keywords) or list(self._keywords)
        industry = query.industry or self._industry
        result = discover_osm_leads(
            cities=cities,
            industry=industry,
            keywords=keywords,
            max_prospects=int(query.max_records or self._max_prospects),
            prioritize_websites_and_emails=self._prioritize,
            use_photon_search=self._use_photon,
        )
        for cand in result.candidates:
            cand.discovery_source = self.provider_name
            cand.industry_profile = query.industry_profile or industry
            cand.business_category = query.category or ""
            cand.discovery_query = query.location or ""
        return result.candidates

    def supports(self, query: DiscoveryQuery) -> bool:
        return bool(query.location or query.city or query.state) or bool(
            query.keywords or query.industry or query.category
        )
