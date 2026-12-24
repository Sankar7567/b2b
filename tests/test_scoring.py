"""Tests for transparent rule-based qualification scoring."""

from __future__ import annotations

from radar.database.repository import RadarRepository
from radar.models import QualificationStatus
from radar.qualification.rules import ScoringConfig, save_scoring_config
from radar.qualification.scoring import score_and_persist_lead, score_lead


def test_high_priority_coaching_institute_with_evidence(repo: RadarRepository) -> None:
    lead_id = repo.create_lead(
        {
            "business_name": "Deccan JEE & NEET Academy",
            "industry": "Coaching & Training Institute",
            "sub_industry": "JEE / NEET Coaching",
            "website": "https://deccanjee.example",
            "domain": "deccanjee.example",
            "public_email": "admissions@deccanjee.example",
            "public_phone": "+919876543210",
            "contact_person": "R. Rao",
            "research_status": "COMPLETED",
            "is_demo": True,
        }
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://deccanjee.example",
        observation="Public business description: JEE and NEET coaching academy.",
        evidence="JEE and NEET",
        record_type="observation",
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://deccanjee.example/courses",
        observation="Mentions courses/programmes related to: jee, neet, foundation course.",
        evidence="jee, neet",
        record_type="observation",
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://deccanjee.example/admissions",
        observation="Includes admission/enrolment signals: admissions open, new batch.",
        evidence="admissions open",
        record_type="observation",
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://deccanjee.example/contact",
        observation="Observed 1 online enquiry/admission form(s) (fields: name, phone, email).",
        evidence="form action=/enquire",
        record_type="observation",
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://deccanjee.example/contact",
        observation="Public business contact channels listed: email; phone; WhatsApp link.",
        evidence="admissions@deccanjee.example",
        record_type="observation",
    )

    breakdown = score_and_persist_lead(repo, lead_id)
    assert breakdown.total_score == 100
    assert breakdown.category == QualificationStatus.HIGH_PRIORITY.value
    assert len(breakdown.dimensions) == 6
    assert all(d.reason for d in breakdown.dimensions)
    assert "not a prediction" in breakdown.disclaimer.lower()

    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead["qualification_score"] == 100
    assert lead["lifecycle_status"] == "QUALIFIED"


def test_unrelated_business_scores_unqualified() -> None:
    breakdown = score_lead(
        {
            "business_name": "Kaveri Bakery & Catering",
            "industry": "Hospitality & Culinary",
            "sub_industry": "Pastry",
            "website": "",
            "public_email": "",
            "public_phone": "",
            "research_status": "NO_WEBSITE",
        },
        research_records=[],
    )
    assert breakdown.total_score == 0
    assert breakdown.category == QualificationStatus.UNQUALIFIED.value


def test_custom_scoring_thresholds_and_manual_review_state(repo: RadarRepository) -> None:
    cfg = ScoringConfig(high_priority_threshold=90, medium_priority_threshold=60)
    save_scoring_config(repo, cfg)
    lead_id = repo.create_lead(
        {
            "business_name": "Beacon GATE Institute",
            "industry": "Coaching & Training Institute",
            "website": "https://beacongate.example",
            "domain": "beacongate.example",
            "research_status": "BLOCKED_ROBOTS",
        }
    )
    breakdown = score_and_persist_lead(repo, lead_id)
    assert breakdown.needs_manual_review is True
    assert breakdown.category == QualificationStatus.NEEDS_MANUAL_REVIEW.value
    assert "blocked_robots" in breakdown.manual_review_reason.lower()
