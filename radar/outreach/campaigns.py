"""One-time Gmail email campaign orchestration — broad in-scope outreach (v0.3).

Eligibility depends on scope, a verified/sourced public business email with an exact
source URL, no suppression, no prior send history, and explicit human approval of each
individual message. Priority tiers (HIGH/MEDIUM/LOW) are display/sorting aids only —
never mandatory gates and never predictions of purchase intent.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from radar.crm.pipeline import transition_lead_status
from radar.crm.suppression import check_suppression
from radar.database.repository import RadarRepository
from radar.integrations.email_base import EmailProvider
from radar.models import LifecycleStatus, OutreachStatus, QualificationStatus, SenderProfile
from radar.outreach.composer import (
    approve_draft,
    generate_and_store_draft,
    send_approved_message,
)
from radar.qualification.rules import (
    DEFAULT_NEGATIVE_INDUSTRY_KEYWORDS,
    DEFAULT_TARGET_INDUSTRY_KEYWORDS,
)
from radar.utils.normalization import normalize_email, utc_now_iso

VERIFIED_EMAIL_STATUSES: tuple[str, ...] = (
    "verified_website_page",
    "listed_public_source",
)

_TERMINAL_OR_CONTACTED_STATUSES = frozenset(
    {
        LifecycleStatus.DO_NOT_CONTACT.value,
        LifecycleStatus.CONTACTED.value,
        LifecycleStatus.REPLIED.value,
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
        LifecycleStatus.LOST.value,
    }
)

_FATAL_ERROR_KEYWORDS = (
    "auth",
    "oauth",
    "credential",
    "token",
    "invalid_grant",
    "unauthorized",
    "401",
    "403",
    "quota",
    "rate limit",
    "daily user sending quota",
    "429",
)

_STRONG_COACHING_TOKENS = (
    "jee",
    "neet",
    "gate",
    "upsc",
    "ias",
    "civils",
    "coaching",
    "programming",
    "coding",
    "training institute",
    "it training",
)


@dataclass
class CampaignPrepSummary:
    campaign_id: int
    prepared_count: int = 0
    skipped: list[tuple[int, str, str]] = field(default_factory=list)  # (lead_id, name, reason)
    recipient_ids: list[int] = field(default_factory=list)


@dataclass
class CampaignLaunchReport:
    campaign_id: int
    status: str
    attempted: int = 0
    sent_count: int = 0
    failed_count: int = 0
    skipped_unapproved: int = 0
    skipped_suppressed: int = 0
    skipped_duplicate: int = 0
    stopped_count: int = 0
    daily_limit: int = 10
    sent_today_before: int = 0
    error: str = ""


def _utc_day_start_iso() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT00:00:00Z")


def _is_fatal_provider_error(err: str) -> bool:
    low = (err or "").lower()
    return any(tok in low for tok in _FATAL_ERROR_KEYWORDS)


def _match_kw(text: str, keywords: tuple[str, ...]) -> list[str]:
    low = text.lower()
    return [kw for kw in keywords if kw and re.search(rf"\b{re.escape(kw)}\b", low)]


def classify_lead_scope(lead: dict[str, Any]) -> tuple[str, str]:
    """Classify a lead as IN_SCOPE, MANUAL_REVIEW, or OUT_OF_SCOPE.

    Never discards uncertain businesses — routes them to MANUAL_REVIEW instead.
    """
    qual_status = str(lead.get("qualification_status") or "")
    lead_text = " ".join(
        str(lead.get(f) or "")
        for f in ("business_name", "industry", "sub_industry", "notes")
    )
    neg_hits = _match_kw(lead_text, DEFAULT_NEGATIVE_INDUSTRY_KEYWORDS)
    strong_hits = _match_kw(lead_text, _STRONG_COACHING_TOKENS)

    if (neg_hits and not strong_hits) or qual_status == QualificationStatus.UNQUALIFIED.value:
        reason = (
            f"Outside target scope ({', '.join(neg_hits[:3])})."
            if neg_hits
            else "Marked Unqualified (outside target coaching/training scope)."
        )
        return "OUT_OF_SCOPE", reason

    pos_hits = _match_kw(lead_text, DEFAULT_TARGET_INDUSTRY_KEYWORDS)
    if qual_status == QualificationStatus.NEEDS_MANUAL_REVIEW.value:
        return "MANUAL_REVIEW", "Flagged as Needs manual review — confirm business scope before outreach."

    if not pos_hits:
        return "MANUAL_REVIEW", "No clear coaching/training keywords found — review manually."

    return "IN_SCOPE", f"Matches target scope ({', '.join(pos_hits[:4])})."


def check_lead_campaign_eligibility(
    repo: RadarRepository,
    lead: dict[str, Any],
    *,
    allow_demo: bool = False,
    allow_manual_review: bool = False,
) -> tuple[bool, str]:
    """Check broad-outreach eligibility (HIGH, MEDIUM, and LOW are all allowed).

    Requires:
    - In-scope coaching/training business (excludes only OUT_OF_SCOPE; keeps uncertain in MANUAL_REVIEW)
    - Actual publicly listed business contact email (verified_website_page or listed_public_source)
    - Recorded source URL for the email (email_source_url)
    - No suppression / opt-out record
    - No duplicate or previous sending history
    """
    if not allow_demo and lead.get("is_demo"):
        return False, "Fictional demo record cannot enter real email campaigns."

    scope, scope_reason = classify_lead_scope(lead)
    if scope == "OUT_OF_SCOPE":
        return False, f"Excluded: {scope_reason}"
    if scope == "MANUAL_REVIEW" and not allow_manual_review:
        return False, f"MANUAL_REVIEW: {scope_reason}"

    email = normalize_email(str(lead.get("public_email") or ""))
    if not email:
        return False, "No publicly listed business email address."

    ver_status = str(lead.get("contact_verification_status") or "missing")
    if ver_status not in VERIFIED_EMAIL_STATUSES:
        return False, f"Email is not verified from a public source (status: {ver_status})."

    email_source = str(lead.get("email_source_url") or "").strip()
    if not email_source:
        return False, "Missing recorded source URL for this email address."

    domain = str(lead.get("domain") or lead.get("website") or "")
    sup = check_suppression(repo, email=email, domain=domain)
    if sup.suppressed:
        return False, f"Contact is suppressed ({sup.matched_on}: {sup.matched_value})."

    lifecycle = str(lead.get("lifecycle_status") or "NEW")
    if lifecycle in _TERMINAL_OR_CONTACTED_STATUSES:
        return False, f"Lead lifecycle status '{lifecycle}' is ineligible for initial outreach."

    if repo.has_sent_message_to_lead_or_email(int(lead["id"]), email):
        return False, "An initial outreach email has already been sent to this lead or email address."

    return True, ""


def get_campaign_eligible_leads(
    repo: RadarRepository,
    *,
    include_demo: bool = False,
    allow_manual_review: bool = False,
) -> list[dict[str, Any]]:
    """Return all in-scope leads (HIGH, MEDIUM, and LOW) with sourced public emails."""
    leads = repo.list_leads(
        include_demo=include_demo,
        has_email="with_email",
        verification_statuses=list(VERIFIED_EMAIL_STATUSES),
        limit=1000,
    )
    eligible: list[dict[str, Any]] = []
    for lead in leads:
        ok, _ = check_lead_campaign_eligibility(
            repo, lead, allow_demo=include_demo, allow_manual_review=allow_manual_review
        )
        if ok:
            eligible.append(lead)
    return eligible


def get_manual_review_leads(
    repo: RadarRepository,
    *,
    include_demo: bool = False,
) -> list[dict[str, Any]]:
    """Return uncertain leads held in MANUAL_REVIEW rather than discarded."""
    leads = repo.list_leads(include_demo=include_demo, limit=1000)
    out: list[dict[str, Any]] = []
    for lead in leads:
        scope, reason = classify_lead_scope(lead)
        if scope == "MANUAL_REVIEW":
            copy = dict(lead)
            copy["manual_review_reason"] = reason
            out.append(copy)
    return out


def prepare_email_campaign(
    repo: RadarRepository,
    *,
    name: str,
    lead_ids: list[int],
    sender: SenderProfile,
    variant: str = "standard",
    daily_limit: int = 10,
    notes: str = "",
    allow_demo: bool = False,
    allow_manual_review: bool = False,
    service_offer: str = "",
    industry_profile_key: str = "",
) -> CampaignPrepSummary:
    """Create a READY campaign and generate individual DRAFT messages awaiting human approval."""
    clean_name = name.strip() or f"Campaign {utc_now_iso()[:10]}"
    safe_limit = max(1, min(200, int(daily_limit)))
    safe_variant = variant if variant in ("short", "standard", "detailed") else "standard"

    # Attach industry profile info to the campaign record for display/analytics
    campaign_id = repo.create_email_campaign(
        name=clean_name,
        daily_limit=safe_limit,
        variant=safe_variant,
        status="READY",
        notes=notes,
        industry_profile=industry_profile_key,
        service_offer=service_offer,
    )
    summary = CampaignPrepSummary(campaign_id=campaign_id)
    seen_emails: set[str] = set()

    for lead_id in dict.fromkeys(int(lid) for lid in lead_ids):
        lead = repo.get_lead(lead_id)
        if not lead:
            summary.skipped.append((lead_id, f"#{lead_id}", "Lead not found."))
            continue

        ok, reason = check_lead_campaign_eligibility(
            repo, lead, allow_demo=allow_demo, allow_manual_review=allow_manual_review
        )
        if not ok:
            summary.skipped.append((lead_id, str(lead.get("business_name") or ""), reason))
            continue

        norm_email = normalize_email(str(lead.get("public_email") or ""))
        if norm_email in seen_emails:
            summary.skipped.append(
                (lead_id, str(lead.get("business_name") or ""), f"Duplicate recipient email inside batch: {norm_email}.")
            )
            continue

        msg_id, _val = generate_and_store_draft(
            repo,
            lead_id,
            sender,
            variant=safe_variant,
            industry_profile=industry_profile_key,
            service_offer=service_offer,
        )
        recip_id = repo.add_campaign_recipient(
            email_campaign_id=campaign_id,
            lead_id=lead_id,
            outreach_message_id=msg_id,
            recipient_email=norm_email,
            status="PENDING",
        )
        seen_emails.add(norm_email)
        summary.prepared_count += 1
        summary.recipient_ids.append(recip_id)

    return summary


def approve_campaign_recipient_message(
    repo: RadarRepository,
    message_id: int,
    sender: SenderProfile,
) -> tuple[bool, list[str]]:
    """Explicitly approve one individual campaign message after human review."""
    rep = approve_draft(repo, message_id, sender)
    return rep.ok, rep.errors


def launch_email_campaign(
    repo: RadarRepository,
    campaign_id: int,
    sender: SenderProfile,
    provider: EmailProvider,
    *,
    user_confirmed: bool = False,
    daily_limit_override: int | None = None,
    delay_seconds: float = 0.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CampaignLaunchReport:
    """Send ONE initial email per explicitly APPROVED pending recipient.

    Never auto-approves DRAFT messages. Enforces campaign confirmation, daily batch
    limits, pre-send suppression checks, duplicate-send prevention, and halts on
    authentication/provider errors.
    """
    campaign = repo.get_email_campaign(campaign_id)
    if not campaign:
        return CampaignLaunchReport(
            campaign_id=campaign_id,
            status="FAILED",
            error=f"Email campaign #{campaign_id} not found.",
        )

    effective_limit = max(
        1, min(200, int(daily_limit_override if daily_limit_override is not None else campaign["daily_limit"]))
    )
    sent_today = repo.count_outreach_sent_since(_utc_day_start_iso())

    if not user_confirmed:
        return CampaignLaunchReport(
            campaign_id=campaign_id,
            status=str(campaign["status"]),
            daily_limit=effective_limit,
            sent_today_before=sent_today,
            error="Explicit campaign launch confirmation is required before sending any emails.",
        )

    if not sender.has_required_identity():
        return CampaignLaunchReport(
            campaign_id=campaign_id,
            status=str(campaign["status"]),
            daily_limit=effective_limit,
            sent_today_before=sent_today,
            error="Sender name and sender email must be configured in Settings before launching.",
        )

    if not provider.can_send:
        return CampaignLaunchReport(
            campaign_id=campaign_id,
            status=str(campaign["status"]),
            daily_limit=effective_limit,
            sent_today_before=sent_today,
            error=f"Email provider '{provider.provider_name}' cannot send directly. Configure Gmail OAuth or export .eml drafts.",
        )

    recipients = repo.list_campaign_recipients(campaign_id)
    pending = [r for r in recipients if r["status"] == "PENDING"]
    if not pending:
        return CampaignLaunchReport(
            campaign_id=campaign_id,
            status="COMPLETED",
            daily_limit=effective_limit,
            sent_today_before=sent_today,
            error="No pending recipients remaining in this campaign.",
        )

    remaining_quota = max(0, effective_limit - sent_today)
    if remaining_quota <= 0:
        return CampaignLaunchReport(
            campaign_id=campaign_id,
            status="PAUSED",
            daily_limit=effective_limit,
            sent_today_before=sent_today,
            error=f"Daily sending limit reached ({sent_today}/{effective_limit} already sent today).",
        )

    repo.update_email_campaign(campaign_id, status="RUNNING", launched_at=utc_now_iso(), last_error="")
    report = CampaignLaunchReport(
        campaign_id=campaign_id,
        status="RUNNING",
        daily_limit=effective_limit,
        sent_today_before=sent_today,
    )

    stopped_by_error = False
    stop_reason = ""
    sent_in_run = 0

    for idx, recip in enumerate(pending):
        if stopped_by_error:
            repo.update_campaign_recipient(
                int(recip["id"]),
                status="STOPPED",
                error_message=f"Halted after prior error: {stop_reason}",
            )
            report.stopped_count += 1
            continue

        if sent_in_run >= remaining_quota:
            continue

        recip_id = int(recip["id"])
        lead_id = int(recip["lead_id"])
        msg_id = int(recip["outreach_message_id"])
        recip_email = normalize_email(str(recip.get("recipient_email") or ""))
        lead = repo.get_lead(lead_id)
        lead_domain = str((lead or {}).get("domain") or (lead or {}).get("website") or "")

        # Pre-send suppression re-check.
        sup = check_suppression(repo, email=recip_email, domain=lead_domain)
        if sup.suppressed:
            err = f"Suppressed ({sup.matched_on}: {sup.matched_value})"
            repo.update_campaign_recipient(recip_id, status="SKIPPED_SUPPRESSED", error_message=err)
            repo.update_outreach_message(
                msg_id, {"status": OutreachStatus.BLOCKED_SUPPRESSED.value, "last_error": err}
            )
            report.skipped_suppressed += 1
            continue

        # Pre-send duplicate check.
        if repo.has_sent_message_to_lead_or_email(lead_id, recip_email, exclude_message_id=msg_id):
            err = "Duplicate prevented: email already sent to this lead or address."
            repo.update_campaign_recipient(recip_id, status="SKIPPED_DUPLICATE", error_message=err)
            report.skipped_duplicate += 1
            continue

        # Require explicit human approval of each individual message before sending.
        msg = repo.get_outreach_message(msg_id)
        if not msg or msg["status"] not in (
            OutreachStatus.APPROVED.value,
            OutreachStatus.GMAIL_DRAFT_CREATED.value,
        ):
            report.skipped_unapproved += 1
            continue

        report.attempted += 1
        send_res = send_approved_message(
            repo,
            msg_id,
            sender,
            provider,
            user_confirmed=True,
        )
        if send_res.ok:
            repo.update_campaign_recipient(
                recip_id,
                status="SENT",
                sent_at=utc_now_iso(),
                provider_message_id=send_res.message_id,
                error_message="",
            )
            report.sent_count += 1
            sent_in_run += 1
            if delay_seconds > 0 and idx < len(pending) - 1:
                sleep_fn(delay_seconds)
        else:
            repo.update_campaign_recipient(
                recip_id,
                status="FAILED",
                error_message=send_res.error,
            )
            report.failed_count += 1
            stopped_by_error = True
            stop_reason = send_res.error

    remaining_pending = [
        r for r in repo.list_campaign_recipients(campaign_id) if r["status"] == "PENDING"
    ]
    if stopped_by_error:
        final_status = "STOPPED_ERROR"
        report.error = f"Campaign halted due to error: {stop_reason}"
        repo.update_email_campaign(campaign_id, status=final_status, last_error=stop_reason)
    elif report.skipped_unapproved > 0 and report.sent_count == 0 and report.attempted == 0:
        final_status = "READY"
        report.error = f"{report.skipped_unapproved} message(s) still need explicit human approval before sending."
        repo.update_email_campaign(campaign_id, status=final_status, last_error=report.error)
    elif remaining_pending:
        final_status = "PAUSED"
        parts = []
        if sent_in_run >= remaining_quota:
            parts.append(f"daily limit ({effective_limit}/day) reached")
        if report.skipped_unapproved:
            parts.append(f"{report.skipped_unapproved} unapproved message(s) skipped")
        report.error = f"Paused ({'; '.join(parts) or 'pending items remain'}). {len(remaining_pending)} recipient(s) remain pending."
        repo.update_email_campaign(campaign_id, status=final_status, last_error=report.error)
    else:
        final_status = "COMPLETED"
        repo.update_email_campaign(
            campaign_id, status=final_status, completed_at=utc_now_iso(), last_error=""
        )

    report.status = final_status
    return report


def record_message_bounce(
    repo: RadarRepository,
    message_id: int,
    reason: str = "Delivery bounce reported",
) -> bool:
    """Record an observed email bounce on a previously submitted message."""
    msg = repo.get_outreach_message(message_id)
    if not msg:
        raise ValueError(f"Outreach message #{message_id} not found.")
    now = utc_now_iso()
    updated = repo.update_outreach_message(
        message_id,
        {"bounced_at": now, "bounce_reason": reason.strip() or "Delivery bounce reported"},
    )
    if updated:
        repo.add_activity(
            lead_id=int(msg["lead_id"]),
            activity_type="EMAIL_BOUNCED",
            description=f"Bounce recorded for message #{message_id} ({msg.get('recipient_email', '')}): {reason.strip()}",
            metadata={"message_id": message_id},
        )
    return updated


def mark_prospect_outcome(
    repo: RadarRepository,
    lead_id: int,
    outcome: str,
    *,
    note: str = "",
    commercial_agreement_confirmed: bool = False,
) -> dict[str, Any]:
    """Simple manual outcome update after checking Gmail inbox personally."""
    lead = repo.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")
    current = str(lead.get("lifecycle_status") or "NEW")
    clean = outcome.strip().upper()

    if clean == "REPLIED":
        if current == LifecycleStatus.REPLIED.value:
            return lead
        return transition_lead_status(
            repo,
            lead_id,
            LifecycleStatus.REPLIED.value,
            note=note or "Reply recorded manually from Gmail.",
        )

    if clean == "INTERESTED":
        if current == LifecycleStatus.INTERESTED.value:
            return lead
        if current == LifecycleStatus.CONTACTED.value:
            transition_lead_status(
                repo, lead_id, LifecycleStatus.REPLIED.value,
                note="Reply observed manually in Gmail.",
            )
        return transition_lead_status(
            repo,
            lead_id,
            LifecycleStatus.INTERESTED.value,
            note=note or "Marked interested manually after checking Gmail replies.",
        )

    if clean in ("DEMO_REQUESTED", "DEMO_SCHEDULED"):
        if current == LifecycleStatus.DEMO_SCHEDULED.value:
            return lead
        if current == LifecycleStatus.CONTACTED.value:
            transition_lead_status(
                repo, lead_id, LifecycleStatus.REPLIED.value,
                note="Reply observed manually in Gmail.",
            )
        return transition_lead_status(
            repo,
            lead_id,
            LifecycleStatus.DEMO_SCHEDULED.value,
            note=note or "Demonstration requested/scheduled manually.",
        )

    if clean == "PROPOSAL_SENT":
        if current == LifecycleStatus.PROPOSAL_SENT.value:
            return lead
        if current == LifecycleStatus.CONTACTED.value:
            transition_lead_status(repo, lead_id, LifecycleStatus.REPLIED.value, note="Reply observed manually.")
            current = LifecycleStatus.REPLIED.value
        if current == LifecycleStatus.REPLIED.value:
            transition_lead_status(repo, lead_id, LifecycleStatus.INTERESTED.value, note="Marked interested manually.")
        return transition_lead_status(
            repo,
            lead_id,
            LifecycleStatus.PROPOSAL_SENT.value,
            note=note or "Proposal sent manually.",
        )

    if clean in ("NOT_INTERESTED", "LOST"):
        if current == LifecycleStatus.LOST.value:
            return lead
        return transition_lead_status(
            repo,
            lead_id,
            LifecycleStatus.LOST.value,
            note=note or "Marked not interested manually.",
        )

    if clean in ("CONVERTED", "WON"):
        if not commercial_agreement_confirmed:
            raise ValueError("Explicit confirmation of a commercial agreement is required to mark a prospect as Converted/WON.")
        if current == LifecycleStatus.WON.value:
            return lead
        if current == LifecycleStatus.CONTACTED.value:
            transition_lead_status(repo, lead_id, LifecycleStatus.REPLIED.value, note="Reply observed manually in Gmail.")
            current = LifecycleStatus.REPLIED.value
        if current == LifecycleStatus.REPLIED.value:
            transition_lead_status(repo, lead_id, LifecycleStatus.INTERESTED.value, note="Interested prospect recorded manually.")
            current = LifecycleStatus.INTERESTED.value
        if current in (LifecycleStatus.INTERESTED.value, LifecycleStatus.DEMO_SCHEDULED.value):
            transition_lead_status(repo, lead_id, LifecycleStatus.PROPOSAL_SENT.value, note="Commercial proposal/agreement handled outside RADAR.")
        return transition_lead_status(
            repo,
            lead_id,
            LifecycleStatus.WON.value,
            note=note or "Marked converted/paying customer manually.",
            commercial_agreement_confirmed=True,
        )

    raise ValueError(f"Unsupported manual outcome: {outcome}.")
