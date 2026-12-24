"""Tests for opt-out suppression matching, subdomains, and pre-send blocking."""

from __future__ import annotations

import pytest

from radar.crm.suppression import (
    SuppressedContactError,
    add_suppression_record,
    assert_not_suppressed,
    check_suppression,
)
from radar.database.repository import RadarRepository


def test_email_and_domain_subdomain_suppression(repo: RadarRepository) -> None:
    add_suppression_record(repo, email="Director@OptOut.example", reason="Replied no thanks")
    add_suppression_record(repo, business_domain="https://www.blocked-inst.example/contact", reason="DNC request")

    hit_email = check_suppression(repo, email="director@optout.example")
    assert hit_email.suppressed is True
    assert hit_email.matched_on == "email"

    # Subdomain email and subdomain website both match parent domain suppression.
    hit_sub_email = check_suppression(repo, email="desk@admissions.blocked-inst.example")
    assert hit_sub_email.suppressed is True
    assert hit_sub_email.matched_on == "domain"

    hit_sub_domain = check_suppression(repo, domain="portal.blocked-inst.example")
    assert hit_sub_domain.suppressed is True

    # Unrelated contact is allowed.
    miss = check_suppression(repo, email="info@other-academy.example", domain="other-academy.example")
    assert miss.suppressed is False

    with pytest.raises(SuppressedContactError):
        assert_not_suppressed(repo, email="director@optout.example")


def test_suppression_marks_matching_leads_do_not_contact(repo: RadarRepository) -> None:
    lead_id = repo.create_lead(
        {
            "business_name": "Opted Out Academy",
            "website": "https://optedout.example",
            "domain": "optedout.example",
            "public_email": "info@optedout.example",
            "lifecycle_status": "APPROVED",
            "is_demo": True,
        }
    )
    res = add_suppression_record(
        repo,
        business_domain="optedout.example",
        reason="Requested no further emails",
    )
    assert res["leads_marked_dnc"] == 1
    updated = repo.get_lead(lead_id)
    assert updated is not None
    assert updated["lifecycle_status"] == "DO_NOT_CONTACT"
    acts = repo.list_activities(lead_id)
    assert any(a["activity_type"] == "SUPPRESSED" for a in acts)


def test_invalid_suppression_inputs_rejected(repo: RadarRepository) -> None:
    with pytest.raises(ValueError):
        add_suppression_record(repo, email="", business_domain="")
    with pytest.raises(ValueError):
        add_suppression_record(repo, email="not-an-email")
