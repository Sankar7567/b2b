"""Tests for RADAR v0.2: public discovery, verification, qualification, outreach, and campaigns."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from radar.config import ResearchConfig
from radar.crm.analytics import compute_overview_metrics
from radar.crm.suppression import add_suppression_record
from radar.database.connection import Database
from radar.database.repository import RadarRepository
from radar.discovery.csv_importer import export_leads_to_csv
from radar.discovery.osm_discovery import (
    _is_relevant_business,
    _normalize_osm_tags_to_candidate,
    discover_and_import_leads,
    discover_osm_leads,
)
from radar.integrations.email_base import EmailDraftResult, EmailProvider, EmailSendResult
from radar.models import SenderProfile
from radar.outreach.campaigns import (
    check_lead_campaign_eligibility,
    get_campaign_eligible_leads,
    launch_email_campaign,
    mark_prospect_outcome,
    prepare_email_campaign,
)
from radar.outreach.templates import build_deterministic_package
from radar.outreach.validator import validate_outreach_message
from radar.qualification.scoring import score_and_persist_lead, score_lead
from radar.research.parser import parse_html
from radar.research.researcher import research_lead
from radar.research.website_fetcher import FetchResult


class _FakeEmailProvider(EmailProvider):
    def __init__(self, *, can_send: bool = True, fail_on_recipient: str = "", error_msg: str = "401 Unauthorized") -> None:
        self._can_send = can_send
        self.fail_on_recipient = fail_on_recipient.lower()
        self.error_msg = error_msg
        self.sent: list[dict[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "gmail"

    @property
    def is_configured(self) -> bool:
        return self._can_send

    @property
    def can_send(self) -> bool:
        return self._can_send

    def status_message(self) -> str:
        return "Mocked Gmail"

    def create_draft(self, **kwargs: Any) -> EmailDraftResult:
        return EmailDraftResult(ok=True, provider="gmail", draft_id="draft-1")

    def send_message(self, **kwargs: Any) -> EmailSendResult:
        rec = kwargs["recipient_email"].lower()
        if self.fail_on_recipient and rec == self.fail_on_recipient:
            return EmailSendResult(ok=False, provider="gmail", error=self.error_msg)
        self.sent.append(dict(kwargs))
        return EmailSendResult(ok=True, provider="gmail", message_id=f"gm-{len(self.sent)}")


class _FakeSession:
    def __init__(self, overpass_payloads: list[dict[str, Any]], photon_payload: dict[str, Any] | None = None) -> None:
        self._overpass_payloads = list(overpass_payloads)
        self._photon_payload = photon_payload or {"features": []}

    def post(self, url: str, data: Any = None, headers: Any = None, timeout: Any = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = self._overpass_payloads.pop(0) if self._overpass_payloads else {"elements": []}
        return resp

    def get(self, url: str, params: Any = None, headers: Any = None, timeout: Any = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = self._photon_payload
        return resp


def _sender() -> SenderProfile:
    return SenderProfile(
        sender_name="Sankar Tester",
        sender_email="sankar@localdev.in",
        sender_phone="+91 90000 00000",
        business_name="LocalDev Studio",
        sender_location="Hyderabad, Telangana",
    )


def _seed_qualified_lead(
    repo: RadarRepository,
    *,
    name: str,
    email: str,
    website: str,
    domain: str,
    city: str = "Hyderabad",
    state: str = "Telangana",
    verification_status: str = "verified_website_page",
    is_demo: bool = False,
) -> int:
    lead_id = repo.create_lead(
        {
            "business_name": name,
            "industry": "Coaching & Training Institute",
            "sub_industry": "JEE / NEET Coaching",
            "website": website,
            "domain": domain,
            "city": city,
            "state": state,
            "country": "India",
            "public_email": email,
            "public_phone": "+91 98480 12345",
            "source_url": website,
            "source_type": "osm_public",
            "research_status": "COMPLETED",
            "contact_verification_status": verification_status,
            "email_source_url": website,
            "is_demo": is_demo,
        }
    )
    for obs, ev in [
        ("Courses/programmes referenced on page: jee, neet", "JEE and NEET foundation batches"),
        ("Admission/enrolment information referenced on page", "Admissions open for 2027 batch"),
        ("Online enquiry/admission form detected on page", "Enquiry form with submit"),
        ("Contact channels observed: email, phone, whatsapp", "Call or WhatsApp admissions desk"),
    ]:
        repo.add_research_record(
            lead_id=lead_id,
            page_url=website,
            page_title=name,
            observation=obs,
            evidence=ev,
            confidence="high",
            record_type="observation",
            page_kind="admissions",
        )
    score_and_persist_lead(repo, lead_id)
    return lead_id


def test_osm_relevance_filter_rejects_noise() -> None:
    noise_names = [
        ("Old toll gate road", {}),
        ("Gate - 3", {}),
        ("Thukaram Gate", {}),
        ("Dubai Gate", {}),
        ("Tennis Academy For Kids And Adults", {}),
        ("SRR Chess Coaching Academy", {}),
        ("Lakme Academy", {}),
        ("Indian Institute of Technology, Tirupati", {}),
        ("IIT Hyderabad Library", {}),
        ("coaching center", {}),
        ("Primary School", {"amenity": "school"}),
    ]
    for name, tags in noise_names:
        ok, _ = _is_relevant_business(name, tags)
        assert not ok, f"Expected noise '{name}' to be rejected"

    good_names = [
        ("Apex IIT JEE Coaching Centre", {"amenity": "prep_school"}),
        ("Bright GATE Academy", {"amenity": "training"}),
        ("Hyderabad Python Coding Institute", {}),
        ("Digital Skills Training Academy", {"education": "training"}),
    ]
    for name, tags in good_names:
        ok, hits = _is_relevant_business(name, tags)
        assert ok and hits, f"Expected real coaching name '{name}' to be accepted"


def test_osm_discovery_deduplicates_and_prioritizes_email_website(repo: RadarRepository) -> None:
    overpass_city = {
        "elements": [
            {
                "type": "node",
                "id": 101,
                "tags": {
                    "name": "Deccan JEE Coaching",
                    "amenity": "prep_school",
                    "website": "https://www.deccanjee.in",
                    "contact:email": "admissions@deccanjee.in",
                    "phone": "+91 98480 11111",
                },
            },
            {
                "type": "node",
                "id": 102,
                "tags": {
                    "name": "Deccan JEE Coaching",
                    "amenity": "prep_school",
                },
            },
            {
                "type": "node",
                "id": 103,
                "tags": {
                    "name": "Old toll gate road",
                    "highway": "residential",
                },
            },
        ]
    }
    photon_res = {
        "features": [
            {
                "properties": {
                    "osm_type": "N",
                    "osm_id": 201,
                    "name": "Vanguard GATE Academy",
                    "city": "Hyderabad",
                    "state": "Telangana",
                    "countrycode": "IN",
                }
            }
        ]
    }
    hydrate_res = {
        "elements": [
            {
                "type": "node",
                "id": 201,
                "tags": {
                    "name": "Vanguard GATE Academy",
                    "amenity": "training",
                    "website": "https://vanguardgate.in",
                },
            }
        ]
    }
    sess = _FakeSession([overpass_city, hydrate_res], photon_res)
    disc = discover_osm_leads(
        cities=["Hyderabad"],
        keywords=["GATE"],
        max_prospects=10,
        delay_seconds=0.0,
        session=sess,  # type: ignore[arg-type]
    )
    assert len(disc.candidates) == 2
    # Record with email+website comes first.
    first = disc.candidates[0]
    assert first.business_name == "Deccan JEE Coaching"
    assert first.domain == "deccanjee.in"
    assert first.public_email == "admissions@deccanjee.in"
    assert first.contact_verification_status == "listed_public_source"
    assert first.email_source_url == "https://www.openstreetmap.org/node/101"

    # Re-importing same batch detects exact duplicate cleanly.
    rep1 = discover_and_import_leads(
        repo,
        cities=["Hyderabad"],
        keywords=["GATE"],
        auto_research_websites=False,
        delay_seconds=0.0,
        session=_FakeSession([overpass_city, hydrate_res], photon_res),  # type: ignore[arg-type]
    )
    rep2 = discover_and_import_leads(
        repo,
        cities=["Hyderabad"],
        keywords=["GATE"],
        auto_research_websites=False,
        delay_seconds=0.0,
        session=_FakeSession([overpass_city, hydrate_res], photon_res),  # type: ignore[arg-type]
    )
    assert rep1.imported == 2
    assert rep2.imported == 0
    assert rep2.duplicates_skipped == 2


def test_parser_and_researcher_record_verified_website_email(repo: RadarRepository) -> None:
    html = """
    <html><head><title>Spark NEET Academy</title></head>
    <body>
      <img src="logo@2x.png" />
      <p>Ignore noreply@sparkneet.in and write to admissions@sparkneet.in</p>
      <p>Courses: NEET, JEE Foundation. Admissions open for 2027.</p>
    </body></html>
    """
    parsed = parse_html("https://sparkneet.in/contact", html)
    assert "admissions@sparkneet.in" in parsed.emails
    assert all("noreply" not in e for e in parsed.emails)
    assert all(not e.endswith(".png") for e in parsed.emails)

    lead_id = repo.create_lead(
        {
            "business_name": "Spark NEET Academy",
            "website": "https://sparkneet.in",
            "domain": "sparkneet.in",
            "city": "Vijayawada",
            "state": "Andhra Pradesh",
        }
    )

    class _FakeFetcher:
        config = ResearchConfig(max_pages_per_site=1)

        def fetch(self, url: str, use_cache: bool = True) -> FetchResult:
            return FetchResult(
                ok=True,
                requested_url=url,
                final_url="https://sparkneet.in/contact",
                status_code=200,
                content_type="text/html",
                html=html,
            )

    res = research_lead(repo, lead_id, _FakeFetcher())  # type: ignore[arg-type]
    assert res.status == "COMPLETED"
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead["public_email"] == "admissions@sparkneet.in"
    assert lead["contact_verification_status"] == "verified_website_page"
    assert lead["email_source_url"] == "https://sparkneet.in/contact"


def test_out_of_niche_business_is_capped_and_priority_tier_persisted(repo: RadarRepository) -> None:
    lead_id = repo.create_lead(
        {
            "business_name": "Kaveri Bakery & Catering School",
            "industry": "Bakery & Catering",
            "website": "https://kaveribakery.example",
            "domain": "kaveribakery.example",
            "public_email": "info@kaveribakery.example",
            "public_phone": "+91 98000 00000",
            "is_demo": True,
        }
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://kaveribakery.example",
        observation="Online enquiry/admission form detected on page",
        evidence="Enquiry form",
        confidence="high",
        record_type="observation",
    )
    bd = score_and_persist_lead(repo, lead_id)
    assert bd.total_score < 30
    assert bd.priority_tier == "LOW"
    assert bd.category == "Unqualified"
    stored = repo.get_lead(lead_id)
    assert stored is not None
    assert stored["priority_tier"] == "LOW"


def test_csv_export_includes_v02_columns_and_neutralizes_formulas(repo: RadarRepository) -> None:
    lead_id = _seed_qualified_lead(
        repo,
        name="=SUM(1,2) Academy",
        email="info@sumacademy.in",
        website="https://sumacademy.in",
        domain="sumacademy.in",
    )
    csv_text = export_leads_to_csv([repo.get_lead(lead_id) or {}])
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(rows) == 1
    assert rows[0]["priority_tier"] == "HIGH"
    assert rows[0]["contact_verification_status"] == "verified_website_page"
    assert rows[0]["email_source_url"] == "https://sumacademy.in"
    assert rows[0]["business_name"].startswith("'=SUM")


def test_email_personalisation_variants_and_honesty(repo: RadarRepository) -> None:
    lead_id = _seed_qualified_lead(
        repo,
        name="Apex JEE Institute",
        email="admissions@apexjee.in",
        website="https://apexjee.in",
        domain="apexjee.in",
    )
    lead = repo.get_lead(lead_id)
    assert lead is not None
    records = repo.list_research_records(lead_id)
    sender = _sender()
    pkg = build_deterministic_package(lead, records, sender)
    assert set(pkg.variants.keys()) == {"short", "standard", "detailed"}
    for v_name, draft in pkg.variants.items():
        val = validate_outreach_message(
            recipient_email=pkg.recipient_email,
            subject=draft.subject,
            body=draft.body,
            sender=sender,
            repo=repo,
            lead_domain=lead["domain"],
        )
        assert val.ok, f"Variant {v_name} failed validation: {val.errors}"
        assert "Apex JEE Institute" in draft.subject
        assert sender.sender_email in draft.body
        assert "no thanks" in draft.body.lower()
        assert "whatsapp" in draft.body.lower()
        assert "demo" in draft.body.lower()


def test_campaign_eligibility_prep_suppression_duplicate_and_daily_limit(repo: RadarRepository) -> None:
    sender = _sender()
    l_ok1 = _seed_qualified_lead(
        repo, name="Alpha JEE", email="info@alphajee.in", website="https://alphajee.in", domain="alphajee.in"
    )
    l_ok2 = _seed_qualified_lead(
        repo, name="Beta GATE", email="info@betagate.in", website="https://betagate.in", domain="betagate.in"
    )
    l_unverified = _seed_qualified_lead(
        repo,
        name="Gamma Unverified",
        email="info@gamma.in",
        website="https://gamma.in",
        domain="gamma.in",
        verification_status="unverified_manual",
    )
    l_no_email = repo.create_lead(
        {"business_name": "Delta No Email", "city": "Guntur", "state": "Andhra Pradesh", "priority_tier": "HIGH"}
    )
    l_demo = _seed_qualified_lead(
        repo,
        name="Demo Academy",
        email="demo@demo.example",
        website="https://demo.example",
        domain="demo.example",
        is_demo=True,
    )
    l_sup = _seed_qualified_lead(
        repo, name="Suppressed Co", email="optout@suppressed.in", website="https://suppressed.in", domain="suppressed.in"
    )
    add_suppression_record(repo, email="optout@suppressed.in", reason="Requested no contact")

    eligible = get_campaign_eligible_leads(repo, include_demo=False)
    elig_ids = {int(l["id"]) for l in eligible}
    assert elig_ids == {l_ok1, l_ok2}

    prep = prepare_email_campaign(
        repo,
        name="Test Batch",
        lead_ids=[l_ok1, l_ok2, l_unverified, l_no_email, l_demo, l_sup],
        sender=sender,
        variant="short",
        daily_limit=1,
    )
    assert prep.prepared_count == 2
    assert len(prep.skipped) == 4

    provider = _FakeEmailProvider()

    # Refuses without explicit user confirmation.
    no_confirm = launch_email_campaign(repo, prep.campaign_id, sender, provider, user_confirmed=False)
    assert len(provider.sent) == 0
    assert "confirmation" in no_confirm.error.lower()

    # v0.3: unapproved DRAFT messages are never sent automatically even if campaign launch is confirmed.
    unapp = launch_email_campaign(repo, prep.campaign_id, sender, provider, user_confirmed=True)
    assert len(provider.sent) == 0
    assert unapp.skipped_unapproved == 2

    # Explicitly approve both individual messages (human approval gate).
    from radar.outreach.campaigns import approve_campaign_recipient_message
    for r in repo.list_campaign_recipients(prep.campaign_id):
        ok_a, errs_a = approve_campaign_recipient_message(repo, int(r["outreach_message_id"]), sender)
        assert ok_a, errs_a

    # Launch with daily limit = 1 -> sends 1, pauses with 1 remaining PENDING.
    run1 = launch_email_campaign(repo, prep.campaign_id, sender, provider, user_confirmed=True)
    assert run1.status == "PAUSED"
    assert run1.sent_count == 1
    assert len(provider.sent) == 1

    # Duplicate-send prevention: Alpha cannot enter a new campaign.
    ok_again, reason = check_lead_campaign_eligibility(repo, repo.get_lead(l_ok1) or {})
    assert not ok_again
    assert "already" in reason.lower() or "contacted" in reason.lower()

    # Suppress Beta AFTER campaign creation -> blocked right before send.
    add_suppression_record(repo, business_domain="betagate.in", reason="Domain opted out")
    run2 = launch_email_campaign(
        repo, prep.campaign_id, sender, provider, user_confirmed=True, daily_limit_override=10
    )
    assert run2.status == "COMPLETED"
    assert run2.sent_count == 0
    assert run2.skipped_suppressed == 1
    assert len(provider.sent) == 1


def test_campaign_halts_on_gmail_api_error_and_persists_across_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "campaign_restart.db"
    db = Database(db_path)
    db.initialize()
    repo = RadarRepository(db)
    sender = _sender()

    l1 = _seed_qualified_lead(
        repo, name="One Academy", email="a@one.in", website="https://one.in", domain="one.in"
    )
    l2 = _seed_qualified_lead(
        repo, name="Two Academy", email="b@two.in", website="https://two.in", domain="two.in"
    )
    l3 = _seed_qualified_lead(
        repo, name="Three Academy", email="c@three.in", website="https://three.in", domain="three.in"
    )

    prep = prepare_email_campaign(
        repo, name="Error Stop Test", lead_ids=[l1, l2, l3], sender=sender, daily_limit=10
    )
    from radar.outreach.campaigns import approve_campaign_recipient_message
    for r in repo.list_campaign_recipients(prep.campaign_id):
        ok_a, errs_a = approve_campaign_recipient_message(repo, int(r["outreach_message_id"]), sender)
        assert ok_a, errs_a
    provider = _FakeEmailProvider(fail_on_recipient="b@two.in", error_msg="Gmail API 401 invalid_grant token expired")
    lrep = launch_email_campaign(repo, prep.campaign_id, sender, provider, user_confirmed=True)

    assert lrep.status == "STOPPED_ERROR"
    assert lrep.sent_count == 1
    assert lrep.failed_count == 1
    assert lrep.stopped_count == 1

    # Manual reply outcomes on the sent lead.
    mark_prospect_outcome(repo, l1, "INTERESTED", note="Asked for demo link.")
    mark_prospect_outcome(repo, l1, "CONVERTED", commercial_agreement_confirmed=True)

    # Fresh DB connection simulates application restart.
    db2 = Database(db_path)
    repo2 = RadarRepository(db2)
    camp = repo2.get_email_campaign(prep.campaign_id)
    assert camp is not None and camp["status"] == "STOPPED_ERROR"
    recips = repo2.list_campaign_recipients(prep.campaign_id)
    statuses = [r["status"] for r in recips]
    assert statuses == ["SENT", "FAILED", "STOPPED"]
    metrics = compute_overview_metrics(repo2, include_demo=False)
    assert metrics["total_leads"] == 3
    assert metrics["messages_sent"] == 1
    assert metrics["sending_failures"] == 1
    assert metrics["interested_prospects"] == 1
    assert metrics["paying_customers"] == 1
