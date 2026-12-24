"""Extensible discovery-provider interface and shared import dataclasses."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LeadCandidate:
    """Normalized candidate business record produced by any discovery source."""

    business_name: str
    industry: str = "Coaching & Training Institute"
    sub_industry: str = ""
    website: str = ""
    domain: str = ""
    city: str = ""
    state: str = ""
    country: str = "India"
    public_email: str = ""
    public_phone: str = ""
    contact_person: str = ""
    contact_role: str = ""
    source_url: str = ""
    source_type: str = "manual"
    notes: str = ""
    campaign_id: int | None = None
    is_demo: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "business_name": self.business_name,
            "industry": self.industry,
            "sub_industry": self.sub_industry,
            "website": self.website,
            "domain": self.domain,
            "city": self.city,
            "state": self.state,
            "country": self.country,
            "public_email": self.public_email,
            "public_phone": self.public_phone,
            "contact_person": self.contact_person,
            "contact_role": self.contact_role,
            "source_url": self.source_url,
            "source_type": self.source_type,
            "notes": self.notes,
            "campaign_id": self.campaign_id,
            "is_demo": self.is_demo,
        }


@dataclass
class ImportRowResult:
    row_number: int
    business_name: str
    status: str  # imported | duplicate_exact | duplicate_ambiguous | invalid
    lead_id: int | None = None
    duplicate_review_id: int | None = None
    candidate_lead_id: int | None = None
    signals: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    total_rows: int = 0
    imported_count: int = 0
    exact_duplicate_count: int = 0
    ambiguous_duplicate_count: int = 0
    invalid_count: int = 0
    row_results: list[ImportRowResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_summary_dict(self) -> dict[str, int]:
        return {
            "total_rows": self.total_rows,
            "imported": self.imported_count,
            "exact_duplicates": self.exact_duplicate_count,
            "ambiguous_duplicates": self.ambiguous_duplicate_count,
            "invalid": self.invalid_count,
        }


class DiscoveryProvider(ABC):
    """Base interface for permitted lead discovery sources.

    Future providers (e.g., licensed APIs or user-supplied datasets) should
    implement this interface without scraping restricted sites or bypassing
    access controls.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Short identifier stored as `source_type` on discovered leads."""

    @abstractmethod
    def discover(self, **kwargs: Any) -> list[LeadCandidate]:
        """Return candidate leads from the permitted source."""
