"""Tests for multi-signal duplicate detection and human review resolution."""

from __future__ import annotations

from radar.database.repository import RadarRepository
from radar.discovery.csv_importer import import_csv_content
from radar.discovery.deduplication import check_duplicate, resolve_duplicate_review


def test_exact_duplicate_signals_domain_email_and_name_city(repo: RadarRepository) -> None:
    existing_id = repo.create_lead(
        {
            "business_name": "Orbit NEET Academy",
            "domain": "orbitneet.in",
            "website": "https://orbitneet.in",
            "public_email": "admissions@orbitneet.in",
            "city": "Jaipur",
            "state": "Rajasthan",
        }
    )
    existing = repo.find_leads_for_dedup()

    m_domain = check_duplicate(
        {"business_name": "Orbit Science", "website": "https://www.orbitneet.in/about"},
        existing,
    )
    assert m_domain is not None
    assert m_domain.match_type == "exact"
    assert m_domain.candidate_lead_id == existing_id
    assert any("matching_domain" in s for s in m_domain.signals)

    m_email = check_duplicate(
        {"business_name": "Totally Different Name", "public_email": "ADMISSIONS@orbitneet.in"},
        existing,
    )
    assert m_email is not None
    assert m_email.match_type == "exact"
    assert any("matching_email" in s for s in m_email.signals)

    m_name_city = check_duplicate(
        {"business_name": "Orbit NEET Academy Pvt. Ltd.", "city": "jaipur"},
        existing,
    )
    assert m_name_city is not None
    assert m_name_city.match_type == "exact"
    assert any("matching_name_and_city" in s for s in m_name_city.signals)


def test_shared_hosts_do_not_trigger_false_domain_duplicate(repo: RadarRepository) -> None:
    repo.create_lead(
        {
            "business_name": "Bright Sparks Coaching",
            "domain": "instagram.com",
            "website": "https://instagram.com/brightsparks",
            "city": "Surat",
        }
    )
    existing = repo.find_leads_for_dedup()
    match = check_duplicate(
        {
            "business_name": "Delta Code Academy",
            "website": "https://instagram.com/deltacode",
            "city": "Surat",
        },
        existing,
    )
    assert match is None


def test_similar_names_and_conflicting_domains_require_manual_review(repo: RadarRepository) -> None:
    csv_data = (
        "business_name,website,public_email,city,state\n"
        "Zenith Coaching Academy,https://zenithcoaching.in,info@zenithcoaching.in,Pune,Maharashtra\n"
        "Zenith Coaching Academi,https://zenith-pune.in,desk@zenith-pune.in,Pune,Maharashtra\n"
        "Zenith Coaching Academy,https://zenith-other.in,hello@zenith-other.in,Pune,Maharashtra\n"
    )
    report = import_csv_content(repo, csv_data)
    assert report.imported_count == 1
    assert report.ambiguous_duplicate_count == 2
    assert report.exact_duplicate_count == 0

    reviews = repo.list_duplicate_reviews(status="pending")
    assert len(reviews) == 2
    assert all(r["match_type"] == "ambiguous" for r in reviews)


def test_duplicate_review_resolution_keep_separate_and_merge_missing(repo: RadarRepository) -> None:
    csv_data = (
        "business_name,website,city,state\n"
        "Summit Tech Labs,https://summittech.in,Bengaluru,Karnataka\n"
        "Summit Tech Lab,https://summittech-indiranagar.in,Bengaluru,Karnataka\n"
    )
    report = import_csv_content(repo, csv_data)
    assert report.ambiguous_duplicate_count == 1
    review = repo.list_duplicate_reviews("pending")[0]

    res = resolve_duplicate_review(repo, review["id"], "keep_separate", note="Different branch")
    assert res["action"] == "keep_separate"
    assert len(repo.list_leads()) == 2
    assert len(repo.list_duplicate_reviews("pending")) == 0

    # Test merge_missing fills only blank fields.
    lead_id = repo.create_lead(
        {"business_name": "Vega Classes", "domain": "vegaclasses.in", "website": "https://vegaclasses.in"}
    )
    review_id = repo.create_duplicate_review(
        {
            "business_name": "Vega Classes",
            "domain": "vegaclasses.in",
            "website": "https://vegaclasses.in",
            "public_email": "info@vegaclasses.in",
            "city": "Bhopal",
            "notes": "Found brochure link",
        },
        candidate_lead_id=lead_id,
        match_signals=["matching_domain:vegaclasses.in"],
        match_type="exact",
    )
    merge_res = resolve_duplicate_review(repo, review_id, "merge_missing")
    assert "public_email" in merge_res["updated_fields"]
    assert "city" in merge_res["updated_fields"]
    updated = repo.get_lead(lead_id)
    assert updated is not None
    assert updated["public_email"] == "info@vegaclasses.in"
    assert updated["city"] == "Bhopal"
    assert "Found brochure link" in updated["notes"]
