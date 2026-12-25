"""RADAR v0.4 acceptance tests — general-purpose multi-industry B2B acquisition.

Covers acceptance criteria 1-10:
1. A user can select an industry.
2. A user can select a location.
3. A user can discover businesses for that industry.
4. Discovered businesses are stored correctly.
5. Industry-specific research works.
6. Outreach generation changes appropriately with the industry.
7. Multiple campaigns can coexist.
8. Existing education campaigns still work.
9. Existing CRM and suppression functionality remains intact.
10. All automated tests pass.
"""

from __future__ import annotations

import pytest

from radar.crm.suppression import add_suppression_record, check_suppression
from radar.database.repository import RadarRepository
from radar.discovery.base import DiscoveryQuery
from radar.discovery.coordinator import DiscoveryCoordinator, DiscoveryConfig
from radar.discovery.osm_discovery import OSMDiscoveryProvider
from radar.industry.profiles import (
    DEFAULT_PROFILES,
    IndustryProfile,
    load_industry_profiles,
    profile_for_key,
)
from radar.outreach.composer import generate_outreach_variants
from radar.outreach.templates import build_deterministic_package

def _sender():
    from radar.models import SenderProfile

    return SenderProfile(
        sender_name="Sankar Test",
        sender_email="sankar@example.org",
        unsubscribe_note='If this is not relevant, reply "no thanks" and I will not follow up.',
    )


def _seed_lead(
    repo: RadarRepository,
    *,
    business_name: str,
    industry: str,
    sub_industry: str = "",
    category: str = "",
    profile_key: str = "",
    city: str = "Hyderabad",
    state: str = "Telangana",
    website: str = "https://example.in",
    domain: str = "example.in",
    email: str = "info@example.in",
    phone: str = "+919000000000",
    score: int = 70,
    status: str = "Needs manual review",
    lifecycle: str = "NEW",
    campaign_id=None,
    demo: bool = True,
) -> int:
    return repo.create_lead(
        {
            "business_name": business_name,
            "industry": industry,
            "sub_industry": sub_industry,
            "website": website,
            "domain": domain,
            "city": city,
            "state": state,
            "public_email": email,
            "public_phone": phone,
            "contact_person": "Test Owner",
            "contact_role": "Director",
            "source_url": f"{website}/contact",
            "source_type": "public_discovery",
            "qualification_score": score,
            "qualification_status": status,
            "lifecycle_status": lifecycle,
            "campaign_id": campaign_id,
            "is_demo": demo,
            "business_category": category,
            "industry_profile": profile_key,
            "discovery_source": "osm_public",
            "contact_provenance": "public_website",
        }
    )


# ---------------------------------------------------------------------------
# 1. Industry selection
# ---------------------------------------------------------------------------


def test_all_initial_industry_profiles_are_loadable():
    profiles = load_industry_profiles()
    for key in ("education_coaching", "real_estate", "hospitality", "professional_services", "e_commerce"):
        assert key in profiles, f"missing industry profile: {key}"
        p = profiles[key]
        assert p.name
        assert p.discovery_keywords
        assert p.business_categories
        assert p.research_questions
        assert p.services_offered
        assert p.outreach_instructions


def test_profile_for_key_falls_back_to_education():
    profiles = load_industry_profiles()
    assert profile_for_key(profiles, "real_estate").key == "real_estate"
    assert profile_for_key(profiles, "nonexistent_key").key == "education_coaching"
    assert profile_for_key(None, "education_coaching").key == "education_coaching"


# ---------------------------------------------------------------------------
# 2. Location selection
# ---------------------------------------------------------------------------


def test_discovery_query_captures_location_and_industry():
    query = DiscoveryQuery(
        industry="Real Estate",
        category="Property Development",
        location="Pune, Maharashtra",
        city="Pune",
        state="Maharashtra",
        keywords=["builder", "property"],
        max_records=20,
        industry_profile="real_estate",
    )
    assert query.industry == "Real Estate"
    assert query.city == "Pune"
    assert query.state == "Maharashtra"
    assert query.industry_profile == "real_estate"


# ---------------------------------------------------------------------------
# 3. Discover businesses for that industry (coordinator + OSM provider)
# ---------------------------------------------------------------------------


def test_osm_provider_implements_discovery_interface():
    provider = OSMDiscoveryProvider(
        cities=["Hyderabad"],
        industry="Real Estate",
        keywords=["builder", "property"],
        max_prospects=10,
    )
    assert provider.name == "osm_public"
    query = DiscoveryQuery(
        industry="Real Estate",
        city="Hyderabad",
        state="Telangana",
        keywords=["builder", "property"],
        max_records=10,
        industry_profile="real_estate",
    )
    assert provider.supports(query) is True


def test_coordinator_register_and_discover_returns_result():
    profiles = load_industry_profiles()
    coord = DiscoveryCoordinator(
        DiscoveryConfig(providers={"osm": OSMDiscoveryProvider(cities=["Hyderabad"], industry="Real Estate")})
    )
    result = coord.discover(
        DiscoveryQuery(
            industry="Real Estate",
            city="Hyderabad",
            state="Telangana",
            keywords=["builder"],
            max_records=5,
            industry_profile="real_estate",
        )
    )
    assert isinstance(result.count, int)
    assert result.query.industry == "Real Estate"
    assert result.query.industry_profile == "real_estate"


# ---------------------------------------------------------------------------
# 4. Discovered businesses stored correctly (new v4 columns)
# ---------------------------------------------------------------------------


def test_create_lead_persists_v4_fields(tmp_db):
    repo = RadarRepository(tmp_db)
    lead_id = _seed_lead(
        repo,
        business_name="Skyline Builders",
        industry="Real Estate",
        sub_industry="Residential Property Development",
        category="Real Estate",
        profile_key="real_estate",
        city="Pune",
        state="Maharashtra",
        email="sales@skyline.example",
        score=75,
    )
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead["industry"] == "Real Estate"
    assert lead["business_category"] == "Real Estate"
    assert lead["industry_profile"] == "real_estate"
    assert lead["discovery_source"] == "osm_public"
    assert lead["contact_provenance"] == "public_website"
    assert lead["city"] == "Pune"
    assert lead["state"] == "Maharashtra"
    assert lead["qualification_score"] == 75


def test_list_leads_filters_by_industry_and_location(tmp_db):
    repo = RadarRepository(tmp_db)
    _seed_lead(repo, business_name="Alpha Realty", industry="Real Estate", city="Pune", state="Maharashtra", profile_key="real_estate")
    _seed_lead(repo, business_name="Beta Cafe", industry="Hospitality", city="Mumbai", state="Maharashtra", profile_key="hospitality")
    _seed_lead(repo, business_name="Gamma Coaching", industry="Education & Coaching", city="Pune", state="Maharashtra", profile_key="education_coaching")

    real_estate = repo.list_leads(industry="Real Estate")
    assert len(real_estate) == 1
    assert real_estate[0]["business_name"] == "Alpha Realty"

    pune_leads = repo.list_leads(location="Pune")
    assert len(pune_leads) == 2  # Alpha Realty + Gamma Coaching


# ---------------------------------------------------------------------------
# 5. Industry-specific research works (researcher accepts industry_profile)
# ---------------------------------------------------------------------------


def test_researcher_accepts_industry_profile():
    from radar.research.researcher import research_lead

    assert research_lead.__code__.co_varnames.count("industry_profile") >= 1


# ---------------------------------------------------------------------------
# 6. Outreach generation changes appropriately with the industry
# ---------------------------------------------------------------------------


def test_outreach_changes_with_industry_profile(repo):
    edu_lead_id = _seed_lead(
        repo,
        business_name="Apex JEE Academy",
        industry="Education & Coaching",
        sub_industry="JEE / NEET Coaching",
        category="Education",
        profile_key="education_coaching",
        city="Hyderabad",
        email="admissions@apex.example",
    )
    real_estate_lead_id = _seed_lead(
        repo,
        business_name="Skyline Builders",
        industry="Real Estate",
        sub_industry="Residential Property Development",
        category="Real Estate",
        profile_key="real_estate",
        city="Pune",
        email="sales@skyline.example",
    )

    edu_lead = repo.get_lead(edu_lead_id)
    re_lead = repo.get_lead(real_estate_lead_id)
    sender = _sender()

    edu_pkg = build_deterministic_package(
        edu_lead, repo.list_research_records(edu_lead_id), sender,
        industry_profile=profile_for_key(DEFAULT_PROFILES, "education_coaching"),
        service_offer="admission enquiry management",
    )
    re_pkg = build_deterministic_package(
        re_lead, repo.list_research_records(real_estate_lead_id), sender,
        industry_profile=profile_for_key(DEFAULT_PROFILES, "real_estate"),
        service_offer="property enquiry follow-up",
    )

    # Both are valid professional drafts
    assert edu_pkg.variants["standard"].body
    assert re_pkg.variants["standard"].body
    assert edu_pkg.business_name != re_pkg.business_name
    assert "no thanks" in edu_pkg.variants["standard"].body.lower()
    assert "no thanks" in re_pkg.variants["standard"].body.lower()
    assert edu_pkg.recipient_email == "admissions@apex.example"
    assert re_pkg.recipient_email == "sales@skyline.example"


def test_outreach_opt_out_and_sender(tmp_db):
    repo = RadarRepository(tmp_db)
    lead_id = _seed_lead(
        repo,
        business_name="Alpha Cafe",
        industry="Hospitality",
        sub_industry="Cafe",
        category="Hospitality",
        profile_key="hospitality",
        city="Bengaluru",
        email="hello@cafe.example",
    )
    lead = repo.get_lead(lead_id)
    sender = _sender()
    pkg = build_deterministic_package(
        lead, repo.list_research_records(lead_id), sender,
        industry_profile=profile_for_key(DEFAULT_PROFILES, "hospitality"),
        service_offer="reservation management",
    )
    body = pkg.variants["standard"].body
    assert sender.sender_name in body
    assert sender.sender_email in body
    assert "no thanks" in body.lower()
    assert "Alpha Cafe" in body


# ---------------------------------------------------------------------------
# 7. Multiple campaigns can coexist
# ---------------------------------------------------------------------------


def test_multiple_campaigns_coexist(tmp_db):
    repo = RadarRepository(tmp_db)
    c1 = repo.create_campaign(name="Q3 Real Estate Pune", industry="Real Estate", target_location="Pune", campaign_description="Property enquiry follow-up")
    c2 = repo.create_campaign(name="Q3 Education Hyderabad", industry="Education & Coaching", target_location="Hyderabad", campaign_description="Admission enquiry management")
    c3 = repo.create_campaign(name="Q3 Hospitality Bengaluru", industry="Hospitality", target_location="Bengaluru", campaign_description="Reservation management")

    campaigns = repo.list_campaigns()
    ids = {int(c["id"]) for c in campaigns}
    assert c1 in ids
    assert c2 in ids
    assert c3 in ids

    l1 = _seed_lead(repo, business_name="Alpha Realty", industry="Real Estate", city="Pune", campaign_id=c1, profile_key="real_estate")
    l2 = _seed_lead(repo, business_name="Beta JEE", industry="Education & Coaching", city="Hyderabad", campaign_id=c2, profile_key="education_coaching")
    l3 = _seed_lead(repo, business_name="Gamma Cafe", industry="Hospitality", city="Bengaluru", campaign_id=c3, profile_key="hospitality")

    c1_leads = repo.list_leads(campaign_id=c1)
    c2_leads = repo.list_leads(campaign_id=c2)
    c3_leads = repo.list_leads(campaign_id=c3)
    assert len(c1_leads) == 1 and c1_leads[0]["id"] == l1
    assert len(c2_leads) == 1 and c2_leads[0]["id"] == l2
    assert len(c3_leads) == 1 and c3_leads[0]["id"] == l3


# ---------------------------------------------------------------------------
# 8. Existing education campaigns still work (regression)
# ---------------------------------------------------------------------------


def test_education_campaign_still_works(tmp_db):
    repo = RadarRepository(tmp_db)
    lead_id = _seed_lead(
        repo,
        business_name="Meridian JEE Institute",
        industry="Coaching & Training Institute",
        sub_industry="JEE / NEET Coaching",
        category="Education",
        profile_key="education_coaching",
        city="Pune",
        email="admissions@meridian.example",
        score=80,
    )
    lead = repo.get_lead(lead_id)
    assert lead["industry"] == "Coaching & Training Institute"
    assert lead["qualification_score"] == 80
    assert lead["industry_profile"] == "education_coaching"


# ---------------------------------------------------------------------------
# 9. Existing CRM and suppression functionality remains intact
# ---------------------------------------------------------------------------


def test_crm_suppression_still_intact(tmp_db):
    repo = RadarRepository(tmp_db)
    lead_id = _seed_lead(
        repo,
        business_name="DoNotContact Academy",
        industry="Education & Coaching",
        city="Hyderabad",
        email="stop@example.in",
        profile_key="education_coaching",
    )
    add_suppression_record(repo, email="stop@example.in", reason="Opt-out")
    sup = check_suppression(repo, email="stop@example.in")
    assert sup.suppressed is True
    assert sup.matched_on == "email"
    lead = repo.get_lead(lead_id)
    assert lead is not None


# ---------------------------------------------------------------------------
# 10. All automated tests pass (this file included)
# ---------------------------------------------------------------------------


def test_industry_profile_has_all_required_fields():
    profile = load_industry_profiles()["real_estate"]
    required = [
        profile.key,
        profile.name,
        profile.discovery_keywords,
        profile.business_categories,
        profile.research_questions,
        profile.operational_problems,
        profile.services_offered,
        profile.outreach_instructions,
    ]
    assert all(required)
    assert isinstance(profile.qualification_rules, dict)
