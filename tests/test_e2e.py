"""End-to-end local workflow test with fictional prospects and mocked external I/O."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

from radar.config import GmailConfig, ResearchConfig
from radar.crm.activities import add_manual_note, get_lead_timeline
from radar.crm.analytics import compute_overview_metrics
from radar.crm.pipeline import transition_lead_status
from radar.crm.suppression import add_suppression_record
from radar.database.connection import Database
from radar.database.repository import RadarRepository
from radar.discovery.csv_importer import export_leads_to_csv, import_csv_content
from radar.integrations.gmail import GmailEmailProvider
from radar.models import SenderProfile
from radar.outreach.composer import (
    approve_draft,
    edit_draft,
    export_draft_to_eml,
    generate_and_store_draft,
    send_approved_message,
)
from radar.qualification.scoring import score_and_persist_lead
from radar.research.researcher import research_lead
from radar.research.website_fetcher import WebsiteFetcher


class _FakeResp:
    def __init__(self, status_code: int, body: str, content_type: str = "text/html") -> None:
        self.status_code = status_code
        self._bytes = body.encode("utf-8")
        self.headers = {"Content-Type": content_type}
        self.encoding = "utf-8"

    def iter_content(self, chunk_size: int = 16_384):
        yield self._bytes

    def close(self) -> None:
        pass


class _MockHttpSession:
    def __init__(self, pages: dict[str, _FakeResp]) -> None:
        self._pages = pages

    def get(self, url: str, **kwargs: Any) -> _FakeResp:
        return self._pages.get(url, _FakeResp(404, "Not found"))


class _MockGmail:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def users(self) -> "_MockGmail":
        return self

    def messages(self) -> "_MockGmail":
        return self

    def send(self, userId: str, body: dict[str, Any]) -> "_MockGmail":
        self.sent.append({"userId": userId, "body": body})
        return self

    def execute(self) -> dict[str, Any]:
        return {"id": f"mock-msg-{len(self.sent)}"}


def test_full_end_to_end_fictional_pipeline_and_restart_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "e2e_radar.db"
    db = Database(db_path)
    db.initialize()
    repo = RadarRepository(db)

    sender = SenderProfile(
        sender_name="Dev Operator",
        sender_email="operator@devstudio.example",
        sender_phone="+919000000999",
        business_name="Practical Systems",
        sender_location="Hyderabad, India",
    )

    camp_id = repo.create_campaign(
        "E2E Fictional Coaching Campaign",
        industry="Coaching & Training Institute",
        target_location="India",
    )

    # 1. CSV import (1 valid target coaching centre + 1 opted-out centre + 1 invalid row)
    csv_payload = (
        "business_name,industry,sub_industry,website,city,state,public_email,contact_person,is_demo\n"
        "Aarohi JEE & NEET Academy,Coaching & Training Institute,JEE / NEET,https://aarohi-fictional.example,Pune,Maharashtra,admissions@aarohi-fictional.example,Priya Nair,true\n"
        "OptOut Tech Institute,Programming & Technical Training,Python,https://optout-fictional.example,Bengaluru,Karnataka,info@optout-fictional.example,Arjun Rao,true\n"
        "Broken Row,Coaching,,javascript:alert(1),Kota,Rajasthan,bad-email,,true\n"
    )
    report = import_csv_content(repo, csv_payload, campaign_id=camp_id)
    assert report.total_rows == 3
    assert report.imported_count == 2
    assert report.invalid_count == 1

    leads = repo.list_leads(include_demo=True)
    aarohi = next(l for l in leads if "Aarohi" in l["business_name"])
    optout = next(l for l in leads if "OptOut" in l["business_name"])

    # 2. Mocked website research (zero external HTTP calls)
    home_html = """
    <html>
      <head>
        <title>Aarohi JEE &amp; NEET Academy</title>
        <meta name="description" content="JEE and NEET classroom coaching for Class 11 and 12 students in Pune.">
      </head>
      <body>
        <h1>Admissions Open for New Batch</h1>
        <p>Enquiries welcome via phone, email, or WhatsApp.</p>
        <a href="/contact">Contact Us</a>
        <a href="https://wa.me/919000001111">WhatsApp</a>
      </body>
    </html>
    """
    contact_html = """
    <html>
      <head><title>Contact Aarohi</title></head>
      <body>
        <p>Email: admissions@aarohi-fictional.example | Phone: +91 90000 11111</p>
        <form action="/enquiry" method="post">
          <input type="text" name="name" placeholder="Student Name">
          <input type="tel" name="phone" placeholder="Mobile Number">
          <input type="email" name="email" placeholder="Email">
          <button type="submit">Submit Enquiry</button>
        </form>
      </body>
    </html>
    """
    fetcher = WebsiteFetcher(
        ResearchConfig(request_delay_seconds=0.0, max_pages_per_site=3),
        repo=repo,
        session=_MockHttpSession(  # type: ignore[arg-type]
            {
                "https://aarohi-fictional.example/robots.txt": _FakeResp(404, ""),
                "https://aarohi-fictional.example": _FakeResp(200, home_html),
                "https://aarohi-fictional.example/contact": _FakeResp(200, contact_html),
            }
        ),
        resolver=lambda h, p: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))],
        sleep_fn=lambda _: None,
    )
    res = research_lead(repo, int(aarohi["id"]), fetcher)
    assert res.status == "COMPLETED"
    assert res.pages_fetched == 2
    assert res.observations_stored >= 4

    # 3. Transparent qualification scoring
    score_bd = score_and_persist_lead(repo, int(aarohi["id"]))
    assert score_bd.total_score >= 85
    assert score_bd.category == "High priority"

    # 4. Generate draft -> edit -> approve -> local .eml export
    msg_id, draft_val = generate_and_store_draft(repo, int(aarohi["id"]), sender, variant="standard")
    assert draft_val.ok is True
    edit_draft(
        repo,
        msg_id,
        recipient_email="admissions@aarohi-fictional.example",
        subject="Enquiry workflow question for Aarohi JEE & NEET Academy",
        body=(
            "Hello Priya,\n\n"
            "While reviewing Aarohi JEE & NEET Academy's website, I noticed your online enquiry form "
            "alongside WhatsApp and phone contacts. I build simple admission enquiry trackers for "
            "training institutes in India.\n\n"
            "Would a brief 10-minute look be useful?\n\n"
            "Regards,\nDev Operator\noperator@devstudio.example\n"
            'If this is not relevant, reply "no thanks" and I will not follow up.'
        ),
        sender=sender,
    )
    approve_val = approve_draft(repo, msg_id, sender)
    assert approve_val.ok is True

    eml_res = export_draft_to_eml(repo, msg_id, sender, tmp_path / "exports")
    assert eml_res.ok is True
    assert Path(eml_res.file_path).exists()

    # 5. Mocked Gmail delivery (no real emails sent)
    mock_gmail = _MockGmail()
    gmail_provider = GmailEmailProvider(GmailConfig(), service=mock_gmail)
    send_res = send_approved_message(repo, msg_id, sender, gmail_provider, user_confirmed=True)
    assert send_res.ok is True
    assert send_res.message_id == "mock-msg-1"
    assert len(mock_gmail.sent) == 1

    # Duplicate send is rejected.
    dup_res = send_approved_message(repo, msg_id, sender, gmail_provider, user_confirmed=True)
    assert dup_res.ok is False
    assert len(mock_gmail.sent) == 1

    # 6. Suppression prevents second prospect from entering sending workflow
    add_suppression_record(repo, business_domain="optout-fictional.example", reason="Opt-out")
    sup_msg_id, sup_val = generate_and_store_draft(repo, int(optout["id"]), sender)
    assert sup_val.ok is False
    sup_app = approve_draft(repo, sup_msg_id, sender)
    assert sup_app.ok is False
    assert repo.get_outreach_message(sup_msg_id)["status"] == "BLOCKED_SUPPRESSED"

    # 7. CRM progression with manual note and confirmed WON
    transition_lead_status(repo, int(aarohi["id"]), "REPLIED", note="Asked for walkthrough")
    add_manual_note(repo, int(aarohi["id"]), note_type="DEMO", description="Walked through enquiry dashboard.")
    transition_lead_status(repo, int(aarohi["id"]), "INTERESTED")
    transition_lead_status(repo, int(aarohi["id"]), "DEMO_SCHEDULED")
    transition_lead_status(repo, int(aarohi["id"]), "PROPOSAL_SENT", note="Sent SOW & pricing")
    transition_lead_status(
        repo,
        int(aarohi["id"]),
        "WON",
        note="Signed SOW (fictional E2E)",
        commercial_agreement_confirmed=True,
    )

    # 8. Export CSV works
    csv_out = export_leads_to_csv(repo.list_leads(include_demo=True))
    assert "Aarohi JEE & NEET Academy" in csv_out

    # 9. Simulate app restart and confirm persistence + analytics separation
    db_restart = Database(db_path)
    db_restart.initialize()
    repo_restart = RadarRepository(db_restart)
    reloaded = repo_restart.get_lead(int(aarohi["id"]))
    assert reloaded is not None
    assert reloaded["lifecycle_status"] == "WON"
    assert reloaded["qualification_score"] == score_bd.total_score
    assert len(get_lead_timeline(repo_restart, int(aarohi["id"]))) >= 8

    # Demo records remain isolated from default production stats!
    prod_metrics = compute_overview_metrics(repo_restart, include_demo=False)
    assert prod_metrics["total_leads"] == 0
    demo_metrics = compute_overview_metrics(repo_restart, include_demo=True)
    assert demo_metrics["total_leads"] == 2
    assert demo_metrics["messages_sent"] == 1
    assert demo_metrics["paying_customers"] == 1
