"""Domain enums and Pydantic models for RADAR."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LifecycleStatus(StrEnum):
    NEW = "NEW"
    RESEARCHING = "RESEARCHING"
    QUALIFIED = "QUALIFIED"
    DRAFT_READY = "DRAFT_READY"
    APPROVED = "APPROVED"
    CONTACTED = "CONTACTED"
    REPLIED = "REPLIED"
    INTERESTED = "INTERESTED"
    DEMO_SCHEDULED = "DEMO_SCHEDULED"
    PROPOSAL_SENT = "PROPOSAL_SENT"
    NEGOTIATING = "NEGOTIATING"
    WON = "WON"
    LOST = "LOST"
    DO_NOT_CONTACT = "DO_NOT_CONTACT"


class QualificationStatus(StrEnum):
    HIGH_PRIORITY = "High priority"
    MEDIUM_PRIORITY = "Medium priority"
    LOW_PRIORITY = "Low priority"
    UNQUALIFIED = "Unqualified"
    NEEDS_MANUAL_REVIEW = "Needs manual review"


class ResearchStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    BLOCKED_ROBOTS = "BLOCKED_ROBOTS"
    FAILED = "FAILED"
    NO_WEBSITE = "NO_WEBSITE"


class OutreachStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    GMAIL_DRAFT_CREATED = "GMAIL_DRAFT_CREATED"
    SENDING = "SENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    BLOCKED_SUPPRESSED = "BLOCKED_SUPPRESSED"


class OutreachVariant(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    DETAILED = "detailed"
    CUSTOM = "custom"


class LeadInput(BaseModel):
    """Validated input model for creating a new lead."""

    model_config = ConfigDict(str_strip_whitespace=True)

    business_name: str = Field(..., min_length=1, max_length=250)
    industry: str = Field(default="Coaching & Training Institute", max_length=150)
    sub_industry: str = Field(default="", max_length=150)
    website: str = Field(default="", max_length=500)
    city: str = Field(default="", max_length=120)
    state: str = Field(default="", max_length=120)
    country: str = Field(default="India", max_length=120)
    public_email: str = Field(default="", max_length=254)
    public_phone: str = Field(default="", max_length=60)
    contact_person: str = Field(default="", max_length=150)
    contact_role: str = Field(default="", max_length=150)
    source_url: str = Field(default="", max_length=500)
    source_type: str = Field(default="manual", max_length=80)
    notes: str = Field(default="", max_length=4000)
    campaign_id: int | None = None
    is_demo: bool = False


class SenderProfile(BaseModel):
    """Operator business and contact identity included in outreach emails."""

    model_config = ConfigDict(str_strip_whitespace=True)

    sender_name: str = ""
    sender_email: str = ""
    sender_phone: str = ""
    business_name: str = ""
    positioning: str = (
        "Independent software developer building practical software automation "
        "and business management systems for training institutes."
    )
    sender_location: str = "India"
    default_industry: str = "Coaching & Training Institute"
    default_country: str = "India"
    target_location: str = "India"
    unsubscribe_note: str = (
        "If this is not relevant, reply \"no thanks\" and I will not follow up."
    )

    def has_required_identity(self) -> bool:
        return bool(self.sender_name.strip() and self.sender_email.strip())

    def to_signature(self) -> str:
        lines = [self.sender_name.strip() or "[Your Name]"]
        if self.business_name.strip():
            lines.append(self.business_name.strip())
        if self.positioning.strip():
            lines.append(self.positioning.strip())
        contact_parts = []
        if self.sender_email.strip():
            contact_parts.append(self.sender_email.strip())
        if self.sender_phone.strip():
            contact_parts.append(self.sender_phone.strip())
        if contact_parts:
            lines.append(" | ".join(contact_parts))
        if self.sender_location.strip():
            lines.append(self.sender_location.strip())
        return "\n".join(lines)


class DimensionScore(BaseModel):
    dimension: str
    score: int
    max_score: int
    reason: str
    evidence_urls: list[str] = Field(default_factory=list)


class ScoreBreakdown(BaseModel):
    total_score: int
    max_total_score: int
    category: str
    priority_tier: str = "LOW"
    dimensions: list[DimensionScore]
    needs_manual_review: bool = False
    manual_review_reason: str = ""
    disclaimer: str = (
        "Heuristic rule-based score based only on observed signals; "
        "not a prediction of purchase intent."
    )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()
