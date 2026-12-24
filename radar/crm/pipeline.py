"""Controlled CRM sales pipeline state machine and follow-up management."""

from __future__ import annotations

from typing import Any

from radar.crm.suppression import add_suppression_record
from radar.database.repository import RadarRepository
from radar.models import LifecycleStatus
from radar.utils.normalization import extract_domain, normalize_email, utc_now_iso

ALL_LIFECYCLE_STATUSES: list[str] = [s.value for s in LifecycleStatus]

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    LifecycleStatus.NEW.value: {
        LifecycleStatus.RESEARCHING.value,
        LifecycleStatus.QUALIFIED.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.RESEARCHING.value: {
        LifecycleStatus.QUALIFIED.value,
        LifecycleStatus.DRAFT_READY.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.QUALIFIED.value: {
        LifecycleStatus.RESEARCHING.value,
        LifecycleStatus.DRAFT_READY.value,
        LifecycleStatus.APPROVED.value,
        LifecycleStatus.CONTACTED.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.DRAFT_READY.value: {
        LifecycleStatus.QUALIFIED.value,
        LifecycleStatus.APPROVED.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.APPROVED.value: {
        LifecycleStatus.DRAFT_READY.value,
        LifecycleStatus.CONTACTED.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.CONTACTED.value: {
        LifecycleStatus.REPLIED.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.REPLIED.value: {
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.INTERESTED.value: {
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.DEMO_SCHEDULED.value: {
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.PROPOSAL_SENT.value: {
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.NEGOTIATING.value: {
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.WON.value,
        LifecycleStatus.LOST.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.WON.value: {
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.LOST.value: {
        LifecycleStatus.RESEARCHING.value,
        LifecycleStatus.QUALIFIED.value,
        LifecycleStatus.DO_NOT_CONTACT.value,
    },
    LifecycleStatus.DO_NOT_CONTACT.value: set(),
}


class InvalidStatusTransitionError(ValueError):
    """Raised when a CRM transition violates the controlled pipeline rules."""


def get_allowed_next_statuses(current_status: str) -> list[str]:
    allowed = ALLOWED_TRANSITIONS.get(current_status, set())
    return [s for s in ALL_LIFECYCLE_STATUSES if s in allowed]


def transition_lead_status(
    repo: RadarRepository,
    lead_id: int,
    new_status: str,
    *,
    note: str = "",
    commercial_agreement_confirmed: bool = False,
    suppress_domain: bool = False,
) -> dict[str, Any]:
    """Advance a lead's lifecycle status with explicit validation and audit logging."""
    if new_status not in ALLOWED_TRANSITIONS:
        raise InvalidStatusTransitionError(f"Unknown lifecycle status: '{new_status}'.")

    lead = repo.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")

    current = str(lead["lifecycle_status"])
    if new_status == current:
        return lead

    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidStatusTransitionError(
            f"Transition from {current} to {new_status} is not permitted. "
            f"Allowed next states: {', '.join(sorted(allowed)) or 'none'}."
        )

    if new_status == LifecycleStatus.WON.value and not commercial_agreement_confirmed:
        raise InvalidStatusTransitionError(
            "Marking a prospect as WON requires explicit confirmation of a signed/agreed "
            "commercial agreement (not merely a positive reply)."
        )

    now = utc_now_iso()
    updates: dict[str, Any] = {"lifecycle_status": new_status}
    if new_status == LifecycleStatus.CONTACTED.value and not lead.get("last_contacted_at"):
        updates["last_contacted_at"] = now
    if new_status == LifecycleStatus.WON.value:
        updates["won_confirmed_at"] = now
        updates["won_notes"] = note.strip()

    repo.update_lead(lead_id, updates)

    desc = f"Status changed: {current} -> {new_status}."
    if note.strip():
        desc += f" Note: {note.strip()}"
    repo.add_activity(
        lead_id=lead_id,
        activity_type="STATUS_CHANGED",
        description=desc,
        metadata={"from": current, "to": new_status},
    )

    if new_status == LifecycleStatus.DO_NOT_CONTACT.value:
        email = normalize_email(str(lead.get("public_email") or ""))
        domain = extract_domain(str(lead.get("domain") or lead.get("website") or ""))
        reason = note.strip() or "Marked DO_NOT_CONTACT in CRM pipeline"
        if email or (suppress_domain and domain):
            add_suppression_record(
                repo,
                email=email,
                business_domain=domain if suppress_domain else "",
                reason=reason,
                mark_matching_leads_dnc=False,
            )
        elif domain:
            add_suppression_record(
                repo,
                business_domain=domain,
                reason=reason,
                mark_matching_leads_dnc=False,
            )

    updated = repo.get_lead(lead_id)
    assert updated is not None
    return updated


def schedule_follow_up(
    repo: RadarRepository,
    lead_id: int,
    due_at: str,
    note: str = "",
) -> int:
    """Create a follow-up reminder and record an activity entry."""
    lead = repo.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")
    due_clean = due_at.strip()
    if not due_clean:
        raise ValueError("Follow-up due date is required.")
    fid = repo.create_follow_up(lead_id, due_clean, note)
    repo.add_activity(
        lead_id=lead_id,
        activity_type="FOLLOW_UP_SCHEDULED",
        description=f"Scheduled follow-up for {due_clean}" + (f": {note.strip()}" if note.strip() else "."),
        metadata={"follow_up_id": fid, "due_at": due_clean},
    )
    return fid


def complete_follow_up(repo: RadarRepository, follow_up_id: int, lead_id: int, status: str = "done") -> bool:
    if status not in ("done", "cancelled"):
        raise ValueError("Follow-up status must be 'done' or 'cancelled'.")
    ok = repo.update_follow_up_status(follow_up_id, status)
    if ok:
        repo.add_activity(
            lead_id=lead_id,
            activity_type=f"FOLLOW_UP_{status.upper()}",
            description=f"Marked follow-up #{follow_up_id} as {status}.",
            metadata={"follow_up_id": follow_up_id},
        )
    return ok
