"""Tests for outreach generation, validation, approval, export, Gmail mock, and duplicate send guard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radar.config import GmailConfig, LLMConfig
from radar.crm.suppression import add_suppression_record
from radar.database.repository import RadarRepository
from radar.integrations.email_base import LocalExportEmailProvider
from radar.integrations.gmail import GmailEmailProvider
from radar.integrations.llm_base import OpenAICompatibleLLMProvider
from radar.models import SenderProfile
from radar.outreach.composer import (
    approve_draft,
    create_provider_draft,
    edit_draft,
    export_draft_to_eml,
    generate_and_store_draft,
    generate_outreach_variants,
    reject_draft,
    send_approved_message,
)
from radar.outreach.validator import validate_outreach_message


def _sender() -> SenderProfile:
    return SenderProfile(
        sender_name="Sankar Test",
        sender_email="sankar@example.org",
        sender_phone="+919000000000",
        business_name="Independent Software Developer",
        sender_location="Hyderabad, India",
    )


class _MockGmailService:
    """Minimal mock mimicking googleapiclient Gmail v1 resource chaining."""

    def __init__(self, *, fail_send: bool = False) -> None:
        self.fail_send = fail_send
        self.drafts_created: list[dict[str, Any]] = []
        self.messages_sent: list[dict[str, Any]] = []

    def users(self) -> "_MockGmailService":
        return self

    def drafts(self) -> "_MockGmailService":
        return self

    def messages(self) -> "_MockGmailService":
        return self

    def create(self, userId: str, body: dict[str, Any]) -> Any:
        self.drafts_created.append({"userId": userId, "body": body})
        return self

    def send(self, userId: str, body: dict[str, Any]) -> Any:
        self.messages_sent.append({"userId": userId, "body": body})
        return self

    def execute(self) -> dict[str, Any]:
        if self.fail_send:
            raise RuntimeError("Simulated Gmail API 503 error")
        if self.messages_sent:
            return {"id": f"gmail-msg-{len(self.messages_sent)}"}
        return {"id": f"gmail-draft-{len(self.drafts_created)}"}


def _create_researched_lead(repo: RadarRepository) -> int:
    lead_id = repo.create_lead(
        {
            "business_name": "Meridian JEE Institute",
            "industry": "Coaching & Training Institute",
            "sub_industry": "JEE / NEET",
            "website": "https://meridianjee.example",
            "domain": "meridianjee.example",
            "city": "Pune",
            "public_email": "admissions@meridianjee.example",
            "contact_person": "Rohan Kulkarni",
            "lifecycle_status": "QUALIFIED",
            "is_demo": True,
        }
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://meridianjee.example/contact",
        observation="Observed 1 online enquiry/admission form(s) (fields: name, phone, email).",
        evidence="form action=/enquire",
        record_type="observation",
    )
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://meridianjee.example/contact",
        observation="Public business contact channels listed: email; phone; WhatsApp link.",
        evidence="wa.me/919000000000",
        record_type="observation",
    )
    return lead_id


def test_deterministic_variants_and_evidence_grounding(repo: RadarRepository) -> None:
    lead_id = _create_researched_lead(repo)
    pkg = generate_outreach_variants(repo, lead_id, _sender())
    assert set(pkg.variants.keys()) == {"short", "standard", "detailed"}
    assert len(pkg.subject_suggestions) >= 3
    assert "meridianjee.example/contact" in pkg.relevance_explanation
    assert "enquiry form" in pkg.variants["standard"].body.lower()
    assert "Sankar Test" in pkg.variants["standard"].body
    assert "sankar@example.org" in pkg.variants["standard"].body
    assert "no thanks" in pkg.variants["standard"].body.lower()
    assert len(pkg.variants["short"].body) < len(pkg.variants["detailed"].body)


def test_validator_catches_fabricated_claims_placeholders_and_missing_sender() -> None:
    rep = validate_outreach_message(
        recipient_email="info@school.example",
        subject="Quick follow-up",
        body=(
            "Hello [Business Name], as we discussed on our call, I hope this email finds you well. "
            "Guaranteed results and 3x revenue! Act now."
        ),
        sender=SenderProfile(),  # missing sender identity
    )
    assert rep.ok is False
    joined_errors = " ".join(rep.errors).lower()
    joined_warnings = " ".join(rep.warnings).lower()
    assert "placeholder" in joined_errors
    assert "sender name" in joined_errors
    assert "as we discussed" in joined_errors
    assert "guaranteed results" in joined_warnings
    assert "act now" in joined_warnings
    assert "finds you well" in joined_warnings


def test_edit_resets_approval_and_reject_workflow(repo: RadarRepository) -> None:
    lead_id = _create_researched_lead(repo)
    sender = _sender()
    msg_id, val = generate_and_store_draft(repo, lead_id, sender, variant="standard")
    assert val.ok is True

    app_val = approve_draft(repo, msg_id, sender)
    assert app_val.ok is True
    assert repo.get_outreach_message(msg_id)["status"] == "APPROVED"

    # Editing an approved message MUST reset it to DRAFT so changes are re-reviewed.
    edit_draft(
        repo,
        msg_id,
        recipient_email="admissions@meridianjee.example",
        subject="Edited subject line",
        body=(
            "Hello Rohan,\n\nI reviewed Meridian JEE Institute's enquiry form and wanted to introduce "
            "a simple follow-up tracker.\n\nRegards,\nSankar Test\nsankar@example.org\n"
            "Reply 'no thanks' if not relevant."
        ),
        sender=sender,
    )
    edited = repo.get_outreach_message(msg_id)
    assert edited["status"] == "DRAFT"
    assert edited["approved_at"] is None

    reject_draft(repo, msg_id, reason="Not right timing")
    assert repo.get_outreach_message(msg_id)["status"] == "REJECTED"


def test_local_eml_export_works_without_gmail(tmp_path: Path, repo: RadarRepository) -> None:
    lead_id = _create_researched_lead(repo)
    sender = _sender()
    msg_id, _ = generate_and_store_draft(repo, lead_id, sender)
    res = export_draft_to_eml(repo, msg_id, sender, tmp_path / "exports")
    assert res.ok is True
    eml_path = Path(res.file_path)
    assert eml_path.exists()
    content = eml_path.read_text(encoding="utf-8")
    assert "X-Unsent: 1" in content
    assert "admissions@meridianjee.example" in content

    # Local provider refuses to fake sending.
    local = LocalExportEmailProvider(tmp_path / "exports")
    send_res = local.send_message(
        sender_email=sender.sender_email,
        sender_name=sender.sender_name,
        recipient_email="admissions@meridianjee.example",
        subject="Hi",
        body="Body text",
    )
    assert send_res.ok is False


def test_mocked_gmail_draft_send_confirmation_and_duplicate_prevention(repo: RadarRepository) -> None:
    lead_id = _create_researched_lead(repo)
    sender = _sender()
    msg_id, _ = generate_and_store_draft(repo, lead_id, sender)
    approve_draft(repo, msg_id, sender)

    mock_service = _MockGmailService()
    gmail = GmailEmailProvider(GmailConfig(), service=mock_service)

    draft_res = create_provider_draft(repo, msg_id, sender, gmail)
    assert draft_res.ok is True
    assert draft_res.draft_id == "gmail-draft-1"
    assert repo.get_outreach_message(msg_id)["status"] == "GMAIL_DRAFT_CREATED"

    # Cannot send without explicit confirmation flag.
    no_confirm = send_approved_message(repo, msg_id, sender, gmail, user_confirmed=False)
    assert no_confirm.ok is False
    assert len(mock_service.messages_sent) == 0

    # Confirmed send succeeds and updates CRM.
    sent_res = send_approved_message(repo, msg_id, sender, gmail, user_confirmed=True)
    assert sent_res.ok is True
    assert sent_res.message_id == "gmail-msg-1"
    assert repo.get_outreach_message(msg_id)["status"] == "SENT"
    assert repo.get_lead(lead_id)["lifecycle_status"] == "CONTACTED"

    # Duplicate send on same message is blocked.
    dup1 = send_approved_message(repo, msg_id, sender, gmail, user_confirmed=True)
    assert dup1.ok is False
    assert "already sent" in dup1.error.lower()

    # Second draft to the SAME lead/email is also blocked by anti-repeat check.
    msg_id2, _ = generate_and_store_draft(repo, lead_id, sender, variant="short")
    approve_draft(repo, msg_id2, sender)
    dup2 = send_approved_message(repo, msg_id2, sender, gmail, user_confirmed=True)
    assert dup2.ok is False
    assert "already been sent" in dup2.error.lower()
    assert len(mock_service.messages_sent) == 1


def test_suppressed_contact_blocked_right_before_send(repo: RadarRepository) -> None:
    lead_id = _create_researched_lead(repo)
    sender = _sender()
    msg_id, _ = generate_and_store_draft(repo, lead_id, sender)
    approve_draft(repo, msg_id, sender)

    # Contact opts out AFTER approval, right before sending!
    add_suppression_record(repo, business_domain="meridianjee.example", reason="Opted out")

    mock_service = _MockGmailService()
    gmail = GmailEmailProvider(GmailConfig(), service=mock_service)
    res = send_approved_message(repo, msg_id, sender, gmail, user_confirmed=True)
    assert res.ok is False
    assert len(mock_service.messages_sent) == 0
    assert repo.get_outreach_message(msg_id)["status"] == "BLOCKED_SUPPRESSED"


def test_llm_failure_falls_back_gracefully_to_deterministic(repo: RadarRepository) -> None:
    lead_id = _create_researched_lead(repo)

    class _FailingSession:
        def post(self, url: str, **kwargs: Any) -> Any:
            raise RuntimeError("boom")

    class _ErrorRespSession:
        def post(self, url: str, **kwargs: Any) -> Any:
            class _Resp:
                status_code = 500
                def json(self) -> dict[str, Any]:
                    return {}
            return _Resp()

    llm = OpenAICompatibleLLMProvider(
        LLMConfig(base_url="https://llm.example/v1", api_key="k", model="m"),
        session=_ErrorRespSession(),  # type: ignore[arg-type]
    )
    pkg = generate_outreach_variants(repo, lead_id, _sender(), llm_provider=llm, use_llm=True)
    assert pkg.variants["standard"].generation_mode == "deterministic"
