"""Tests for RADAR v0.3: broad in-scope outreach, human approval gate, and sales outcome tracking."""

from __future__ import annotations

from typing import Any

from radar.crm.analytics import compute_overview_metrics
from radar.crm.suppression import add_suppression_record
from radar.database.repository import RadarRepository
from radar.integrations.email_base import EmailDraftResult, EmailProvider, EmailSendResult
from radar.models import SenderProfile
from radar.outreach.campaigns import (
    approve_campaign_recipient_message,
    check_lead_campaign_eligibility,
    classify_lead_scope,
    get_campaign_eligible_leads,
    get_manual_review_leads,
    launch_email_campaign,
    mark_prospect_outcome,
    prepare_email_campaign,
    record_message_bounce,
)
from radar.outreach.templates import build_deterministic_package
from radar.research.researcher import research_lead
from radar.research.website_fetcher import FetchResult


class _MockProvider(EmailProvider):
    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "gmail"

    @property
    def is_configured(self) -> bool:
        return True

    @property
    def can_send(self) -> bool:
        return True

    def status_message(self) -> str:
        return "Mocked Gmail"

    def create_draft(self, **kwargs: Any) -> EmailDraftResult:
        return EmailDraftResult(ok=True, provider="gmail", draft_id="d-1")

    def send_message(self, **kwargs: Any) -> EmailSendResult:
        self.sent.append(dict(kwargs))
        return EmailSendResult(ok=True, provider="gmail", message_id=f"msg-{len(self.sent)}")


def _sender() -> SenderProfile:
    return SenderProfile(
        sender_name="Sankar Tester",
        sender_email="sankar@localdev.in",
        sender_phone="+91 90000 00000",
        business_name="LocalDev Studio",
        sender_location="Hyderabad, Telangana",
    )


def _create_lead(repo: RadarRepository, **overrides: Any) -> int:
    data: dict[str, Any] = {
        "business_name": "Sample Coaching Centre",
        "industry": "Coaching & Training Institute",
        "sub_industry": "GATE Coaching",
        "website": "https://samplecoaching.in",
        "domain": "samplecoaching.in",
        "city": "Warangal",
        "state": "Telangana",
        "country": "India",
        "public_email": "info@samplecoaching.in",
        "source_url": "https://samplecoaching.in/contact",
        "email_source_url": "https://samplecoaching.in/contact",
        "contact_verification_status": "verified_website_page",
        "priority_tier": "LOW",
        "qualification_score": 32,
        "qualification_status": "Low priority",
        "lifecycle_status": "NEW",
        "research_status": "COMPLETED",
        "is_demo": False,
    }
    data.update(overrides)
    return repo.create_lead(data)


def test_low_priority_in_scope_prospect_is_eligible_for_campaign(repo: RadarRepository) -> None:
    lead_id = _create_lead(
        repo,
        business_name="Warangal GATE Coaching Centre",
        public_email="info@warangalgate.in",
        domain="warangalgate.in",
        website="https://warangalgate.in",
        email_source_url="https://warangalgate.in/contact",
        priority_tier="LOW",
        qualification_score=32,
        qualification_status="Low priority",
    )
    lead = repo.get_lead(lead_id)
    assert lead is not None
    ok, reason = check_lead_campaign_eligibility(repo, lead)
    assert ok, reason

    elig_ids = {int(l["id"]) for l in get_campaign_eligible_leads(repo)}
    assert lead_id in elig_ids


def test_ineligible_cases_blocked_and_uncertain_kept_in_manual_review(repo: RadarRepository) -> None:
    # 1. LOW in-scope with sourced email -> ELIGIBLE
    l_valid = _create_lead(
        repo,
        business_name="Valid Low Coaching",
        public_email="admissions@validlow.in",
        domain="validlow.in",
        website="https://validlow.in",
        email_source_url="https://validlow.in/contact",
        priority_tier="LOW",
    )
    # 2. Out-of-scope organization -> EXCLUDED
    l_out = _create_lead(
        repo,
        business_name="Spice Garden Restaurant",
        industry="Restaurant",
        sub_industry="Dining",
        public_email="info@spicegarden.in",
        domain="spicegarden.in",
        website="https://spicegarden.in",
        email_source_url="https://spicegarden.in/contact",
        qualification_status="Unqualified",
        priority_tier="LOW",
    )
    # 3. Missing email_source_url -> BLOCKED
    l_no_src = _create_lead(
        repo,
        business_name="No Source URL Coaching",
        public_email="info@nosrc.in",
        domain="nosrc.in",
        website="https://nosrc.in",
        email_source_url="",
        priority_tier="HIGH",
        qualification_status="High priority",
    )
    # 4. Missing email -> BLOCKED
    l_no_email = _create_lead(
        repo,
        business_name="No Email Coaching",
        public_email="",
        email_source_url="",
        contact_verification_status="missing",
    )
    # 5. Suppressed contact -> BLOCKED
    l_sup = _create_lead(
        repo,
        business_name="Suppressed Coaching",
        public_email="optout@suppressedcoach.in",
        domain="suppressedcoach.in",
        website="https://suppressedcoach.in",
        email_source_url="https://suppressedcoach.in/contact",
    )
    add_suppression_record(repo, email="optout@suppressedcoach.in", reason="Opted out")

    # 6. Duplicate already sent -> BLOCKED
    l_dup = _create_lead(
        repo,
        business_name="Already Sent Coaching",
        public_email="info@alreadysent.in",
        domain="alreadysent.in",
        website="https://alreadysent.in",
        email_source_url="https://alreadysent.in/contact",
    )
    repo.create_outreach_message(
        {
            "lead_id": l_dup,
            "subject": "Hi",
            "body": "Body",
            "recipient_email": "info@alreadysent.in",
            "status": "SENT",
        }
    )

    # 7. Uncertain business -> MANUAL_REVIEW (not discarded, excluded by default until reviewed)
    l_uncertain = _create_lead(
        repo,
        business_name="Vertex Group",
        industry="Education",
        sub_industry="",
        public_email="info@vertexgroup.in",
        domain="vertexgroup.in",
        website="https://vertexgroup.in",
        email_source_url="https://vertexgroup.in/contact",
        qualification_status="Needs manual review",
    )

    elig_ids = {int(l["id"]) for l in get_campaign_eligible_leads(repo)}
    assert elig_ids == {l_valid}

    # Check explicit reasons
    assert classify_lead_scope(repo.get_lead(l_out) or {})[0] == "OUT_OF_SCOPE"
    assert classify_lead_scope(repo.get_lead(l_uncertain) or {})[0] == "MANUAL_REVIEW"
    mr_ids = {int(l["id"]) for l in get_manual_review_leads(repo)}
    assert l_uncertain in mr_ids
    assert l_out not in mr_ids

    ok_src, r_src = check_lead_campaign_eligibility(repo, repo.get_lead(l_no_src) or {})
    assert not ok_src and "source url" in r_src.lower()

    ok_em, r_em = check_lead_campaign_eligibility(repo, repo.get_lead(l_no_email) or {})
    assert not ok_em and "email" in r_em.lower()

    ok_sup, r_sup = check_lead_campaign_eligibility(repo, repo.get_lead(l_sup) or {})
    assert not ok_sup
    assert ("suppressed" in r_sup.lower()) or ("ineligible" in r_sup.lower())

    ok_dup, r_dup = check_lead_campaign_eligibility(repo, repo.get_lead(l_dup) or {})
    assert not ok_dup and "already been sent" in r_dup.lower()


def test_human_approval_required_before_campaign_send(repo: RadarRepository) -> None:
    sender = _sender()
    l1 = _create_lead(
        repo,
        business_name="Guntur NEET Coaching",
        public_email="info@gunturneet.in",
        domain="gunturneet.in",
        website="https://gunturneet.in",
        email_source_url="https://gunturneet.in/contact",
        priority_tier="LOW",
    )
    prep = prepare_email_campaign(repo, name="Broad Test", lead_ids=[l1], sender=sender)
    assert prep.prepared_count == 1

    provider = _MockProvider()
    # Unapproved DRAFT must NOT send even with user_confirmed=True.
    r_unapp = launch_email_campaign(repo, prep.campaign_id, sender, provider, user_confirmed=True)
    assert r_unapp.sent_count == 0
    assert r_unapp.skipped_unapproved == 1
    assert len(provider.sent) == 0

    # Approve individual message explicitly -> now sends cleanly.
    recips = repo.list_campaign_recipients(prep.campaign_id)
    ok_app, errs = approve_campaign_recipient_message(repo, int(recips[0]["outreach_message_id"]), sender)
    assert ok_app, errs

    r_sent = launch_email_campaign(repo, prep.campaign_id, sender, provider, user_confirmed=True)
    assert r_sent.status == "COMPLETED"
    assert r_sent.sent_count == 1
    assert len(provider.sent) == 1

    # Record bounce and verify outcome metrics.
    record_message_bounce(repo, int(recips[0]["outreach_message_id"]), "550 User unknown")
    mark_prospect_outcome(repo, l1, "DEMO_REQUESTED", note="Called back asking for demo")

    metrics = compute_overview_metrics(repo, include_demo=False)
    assert metrics["contacted_leads"] == 1
    assert metrics["messages_sent"] == 1
    assert metrics["bounced_messages"] == 1
    assert metrics["replies_received"] == 1
    assert metrics["demos_requested"] == 1


def test_researcher_tries_standard_contact_fallback_paths(repo: RadarRepository) -> None:
    lead_id = repo.create_lead(
        {
            "business_name": "Tirupati Coding Institute",
            "website": "https://tirupaticode.in",
            "domain": "tirupaticode.in",
            "city": "Tirupati",
            "state": "Andhra Pradesh",
        }
    )

    class _FallbackFetcher:
        from radar.config import ResearchConfig

        config = ResearchConfig(max_pages_per_site=5)
        visited: list[str] = []

        def fetch(self, url: str, use_cache: bool = True) -> FetchResult:
            self.visited.append(url)
            if url.rstrip("/") == "https://tirupaticode.in":
                # Homepage has NO links or emails (simulates JS nav menu).
                return FetchResult(
                    ok=True,
                    requested_url=url,
                    final_url=url,
                    status_code=200,
                    content_type="text/html",
                    html="<html><head><title>Tirupati Coding</title></head><body><h1>Learn Python</h1></body></html>",
                )
            if url.rstrip("/") == "https://tirupaticode.in/contact":
                return FetchResult(
                    ok=True,
                    requested_url=url,
                    final_url=url,
                    status_code=200,
                    content_type="text/html",
                    html="<html><body>Contact admissions@tirupaticode.in</body></html>",
                )
            return FetchResult(ok=False, requested_url=url, status_code=404, error="HTTP 404")

    fetcher = _FallbackFetcher()
    res = research_lead(repo, lead_id, fetcher)  # type: ignore[arg-type]
    assert "https://tirupaticode.in/contact" in fetcher.visited
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead["public_email"] == "admissions@tirupaticode.in"
    assert lead["contact_verification_status"] == "verified_website_page"
    assert lead["email_source_url"] == "https://tirupaticode.in/contact"


def test_personalisation_cleans_location_and_uses_courses(repo: RadarRepository) -> None:
    lead_id = _create_lead(
        repo,
        business_name="Hyderabad Python Academy",
        city="LB Nagar, Hyderabad,",
        state="Telangana",
        sub_industry="Programming & Technical Training",
    )
    lead = repo.get_lead(lead_id)
    assert lead is not None
    pkg = build_deterministic_package(lead, [], _sender())
    body = pkg.variants["standard"].body
    assert ",," not in body
    assert "Hyderabad, Telangana" in body
    assert "Programming & Technical Training" in body
