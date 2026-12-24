"""Tests for CRM state machine, WON confirmation, notes, follow-ups, and real-DB analytics."""

from __future__ import annotations

import pytest

from radar.crm.activities import add_manual_note, get_lead_timeline
from radar.crm.analytics import compute_overview_metrics
from radar.crm.pipeline import (
    InvalidStatusTransitionError,
    complete_follow_up,
    schedule_follow_up,
    transition_lead_status,
)
from radar.crm.suppression import check_suppression
from radar.database.repository import RadarRepository


def test_controlled_transitions_and_won_requires_confirmation(repo: RadarRepository) -> None:
    lead_id = repo.create_lead(
        {
            "business_name": "Sigma Coaching",
            "website": "https://sigmacoach.example",
            "domain": "sigmacoach.example",
            "public_email": "info@sigmacoach.example",
            "is_demo": False,
        }
    )

    # Cannot skip straight from NEW to WON or CONTACTED.
    with pytest.raises(InvalidStatusTransitionError):
        transition_lead_status(repo, lead_id, "WON", commercial_agreement_confirmed=True)
    with pytest.raises(InvalidStatusTransitionError):
        transition_lead_status(repo, lead_id, "CONTACTED")

    transition_lead_status(repo, lead_id, "RESEARCHING")
    transition_lead_status(repo, lead_id, "QUALIFIED")
    transition_lead_status(repo, lead_id, "DRAFT_READY")
    transition_lead_status(repo, lead_id, "APPROVED")
    transition_lead_status(repo, lead_id, "CONTACTED")
    transition_lead_status(repo, lead_id, "REPLIED", note="Asked for details")

    # Positive reply alone cannot jump to WON.
    with pytest.raises(InvalidStatusTransitionError):
        transition_lead_status(repo, lead_id, "WON", commercial_agreement_confirmed=True)

    transition_lead_status(repo, lead_id, "INTERESTED")
    transition_lead_status(repo, lead_id, "DEMO_SCHEDULED")
    transition_lead_status(repo, lead_id, "PROPOSAL_SENT", note="Sent ₹45,000 implementation proposal")

    # Without explicit commercial agreement confirmation, WON is blocked!
    with pytest.raises(InvalidStatusTransitionError):
        transition_lead_status(repo, lead_id, "WON", commercial_agreement_confirmed=False)

    won_lead = transition_lead_status(
        repo,
        lead_id,
        "WON",
        note="Signed SOW v1",
        commercial_agreement_confirmed=True,
    )
    assert won_lead["lifecycle_status"] == "WON"
    assert won_lead["won_confirmed_at"] is not None
    assert "Signed SOW" in won_lead["won_notes"]


def test_do_not_contact_adds_suppression_and_is_terminal(repo: RadarRepository) -> None:
    lead_id = repo.create_lead(
        {
            "business_name": "Quiet Academy",
            "public_email": "head@quiet.example",
            "domain": "quiet.example",
        }
    )
    transition_lead_status(repo, lead_id, "DO_NOT_CONTACT", note="Requested opt-out")
    assert check_suppression(repo, email="head@quiet.example").suppressed is True

    with pytest.raises(InvalidStatusTransitionError):
        transition_lead_status(repo, lead_id, "QUALIFIED")


def test_notes_follow_ups_and_real_db_analytics(repo: RadarRepository) -> None:
    camp_id = repo.create_campaign("Hyderabad GATE", industry="Coaching", target_location="Hyderabad")
    real_id = repo.create_lead(
        {
            "business_name": "Real Prospect Institute",
            "city": "Hyderabad",
            "campaign_id": camp_id,
            "lifecycle_status": "QUALIFIED",
            "is_demo": False,
        }
    )
    # Demo lead must NOT pollute default production analytics.
    repo.create_lead(
        {
            "business_name": "[FICTIONAL DEMO] Demo Institute",
            "lifecycle_status": "WON",
            "is_demo": True,
        }
    )

    add_manual_note(repo, real_id, note_type="PHONE_CALL", description="Spoke with office coordinator.")
    timeline = get_lead_timeline(repo, real_id)
    assert len(timeline) == 1
    assert timeline[0]["activity_type"] == "PHONE_CALL"

    fid = schedule_follow_up(repo, real_id, "2026-12-30", "Call back after batch schedule.")
    open_fus = repo.list_follow_ups(status="open", include_demo=False)
    assert len(open_fus) == 1
    complete_follow_up(repo, fid, real_id, "done")
    assert repo.list_follow_ups(status="open", include_demo=False) == []

    prod_metrics = compute_overview_metrics(repo, include_demo=False)
    assert prod_metrics["total_leads"] == 1
    assert prod_metrics["qualified_leads"] == 1
    assert prod_metrics["paying_customers"] == 0
    assert prod_metrics["demo_lead_count"] == 1

    with_demo = compute_overview_metrics(repo, include_demo=True)
    assert with_demo["total_leads"] == 2
    assert with_demo["paying_customers"] == 1
