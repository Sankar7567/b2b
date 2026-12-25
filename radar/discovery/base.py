"""Extensible discovery-provider interface and shared import dataclasses.

RADAR v0.4 generalises public lead discovery across industries. A
``DiscoveryProvider`` is responsible for turning a ``DiscoveryQuery`` into a list
of ``LeadCandidate`` records. Providers are independent connectors — OpenStreetMap
(Overpass + Photon) is preserved as the default provider, and additional permitted
public search providers can be added without touching the core engine.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LeadCandidate:
    """Normalized candidate business record produced by any discovery source."""

    business_name: str
    industry: str = ""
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
    contact_verification_status: str = ""
    email_source_url: str = ""
    discovery_query: str = ""
    priority_tier: str = "LOW"
    business_category: str = ""
    industry_profile: str = ""
    discovery_source: str = ""
    contact_provenance: str = ""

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
            "contact_verification_status": (
                self.contact_verification_status
                or ("unverified_manual" if self.public_email else "missing")
            ),
            "email_source_url": self.email_source_url,
            "discovery_query": self.discovery_query,
            "priority_tier": self.priority_tier,
            "business_category": self.business_category,
            "industry_profile": self.industry_profile,
            "discovery_source": self.discovery_source,
            "contact_provenance": self.contact_provenance,
        }

    @property
    def is_valid(self) -> bool:
        return bool(self.business_name.strip()) and bool(self.source_url.strip())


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
    """Summary of a CSV or batch import run."""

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


@dataclass
class DiscoveryQuery:
    """Normalised search request for discovering businesses.

    None of the fields are mandatory — a query can be as broad as "all businesses
    in Hyderabad" or as narrow as "chartered accountants in Pune, Maharashtra".
    """

    industry: str = ""
    sub_industry: str = ""
    category: str = ""
    location: str = ""
    city: str = ""
    state: str = ""
    country: str = "India"
    keywords: list[str] = field(default_factory=list)
    max_records: int = 50
    source: str = ""  # e.g. "osm_overpass", "photon", "" (provider default)
    industry_profile: str = ""  # industry profile key used to tailor discovery


@dataclass
class DiscoveryResult:
    """Outcome of running one or more discovery providers."""

    query: DiscoveryQuery

    def __post_init__(self) -> None:
        self.candidates: list[LeadCandidate] = []
        self.errors: list[str] = []
        self.provider_results: dict[str, int] = {}

    @property
    def count(self) -> int:
        return len(self.candidates)

    def add_provider(self, name: str, count: int) -> None:
        self.provider_results[name] = count


class DiscoveryProvider(ABC):
    """Interface for independent public business-discovery connectors."""

    name: str = "base"

    @abstractmethod
    def discover(self, query: DiscoveryQuery) -> list[LeadCandidate]:
        """Return candidate businesses matching ``query``.

        Implementations must not fabricate businesses or contact addresses, and
        must respect source terms, robots restrictions, rate limits, and access
        controls.
        """

    def supports(self, query: DiscoveryQuery) -> bool:
        """Whether this provider can handle the given query."""
        return True
