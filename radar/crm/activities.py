"""CRM manual note recording and contact-history helpers."""

from __future__ import annotations

from typing import Any

from radar.database.repository import RadarRepository

MANUAL_NOTE_TYPES = (
    "NOTE",
    "PHONE_CALL",
    "MEETING",
    "DEMO",
    "EMAIL_REPLY",
    "PROPOSAL_NOTE",
)


def add_manual_note(
    repo: RadarRepository,
    lead_id: int,
    *,
    note_type: str = "NOTE",
    description: str,
) -> int:
    """Attach a manual interaction note (call, meeting, demo, reply, etc.) to a lead."""
    lead = repo.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")
    text = (description or "").strip()
    if not text:
        raise ValueError("Note description cannot be empty.")
    kind = note_type.strip().upper()
    if kind not in MANUAL_NOTE_TYPES:
        kind = "NOTE"
    return repo.add_activity(
        lead_id=lead_id,
        activity_type=kind,
        description=text,
        metadata={"manual": True},
    )


def get_lead_timeline(repo: RadarRepository, lead_id: int, limit: int = 200) -> list[dict[str, Any]]:
    return repo.list_activities(lead_id=lead_id, limit=limit)
