"""Manual lead validation, normalization, deduplication, and creation."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from radar.database.repository import RadarRepository
from radar.discovery.base import LeadCandidate
from radar.discovery.deduplication import DuplicateMatch, check_duplicate
from radar.models import LeadInput
from radar.utils.normalization import (
    clean_text,
    extract_domain,
    normalize_email,
    normalize_phone,
    normalize_url,
)


def validate_and_normalize_lead(
    raw: dict[str, Any],
    *,
    default_industry: str = "Coaching & Training Institute",
    default_country: str = "India",
    source_type: str = "manual",
) -> tuple[LeadCandidate | None, list[str], list[str]]:
    """Validate and normalize raw lead fields.

    Returns (candidate_or_none, errors, warnings).
    """
    errors: list[str] = []
    warnings: list[str] = []

    business_name = clean_text(raw.get("business_name"))
    if not business_name:
        errors.append("Missing required field: business_name.")

    raw_website = clean_text(raw.get("website"))
    website = ""
    domain = ""
    if raw_website:
        website = normalize_url(raw_website)
        if not website:
            errors.append(f"Invalid website URL: '{raw_website}'.")
        else:
            domain = extract_domain(website)

    raw_email = clean_text(raw.get("public_email"))
    public_email = ""
    if raw_email:
        public_email = normalize_email(raw_email)
        if not public_email:
            errors.append(f"Invalid public_email: '{raw_email}'.")

    raw_source_url = clean_text(raw.get("source_url"))
    source_url = ""
    if raw_source_url:
        source_url = normalize_url(raw_source_url)
        if not source_url:
            warnings.append(f"Ignored invalid source_url: '{raw_source_url}'.")

    raw_phone = clean_text(raw.get("public_phone"))
    public_phone = ""
    if raw_phone:
        public_phone = normalize_phone(raw_phone)
        if not public_phone:
            warnings.append(f"Could not normalize phone '{raw_phone}'; left blank.")

    raw_is_demo = raw.get("is_demo", False)
    if isinstance(raw_is_demo, str):
        is_demo = raw_is_demo.strip().lower() in ("1", "true", "yes", "y", "demo")
    else:
        is_demo = bool(raw_is_demo)

    # Guardrail: .example domains are reserved by RFC 2606 for fictional docs/demos.
    if domain.endswith(".example") or public_email.endswith(".example"):
        if not is_demo:
            warnings.append("Marked record as demo/fictional because it uses a .example domain.")
            is_demo = True

    if errors:
        return None, errors, warnings

    if not website and not public_email and not public_phone:
        warnings.append("Lead has no website, email, or phone yet.")

    industry = clean_text(raw.get("industry")) or default_industry
    country = clean_text(raw.get("country")) or default_country

    campaign_id = raw.get("campaign_id")
    if campaign_id in ("", None):
        campaign_id = None
    else:
        try:
            campaign_id = int(campaign_id)
        except (TypeError, ValueError):
            campaign_id = None

    try:
        validated = LeadInput(
            business_name=business_name,
            industry=industry,
            sub_industry=clean_text(raw.get("sub_industry")),
            website=website,
            city=clean_text(raw.get("city")),
            state=clean_text(raw.get("state")),
            country=country,
            public_email=public_email,
            public_phone=public_phone,
            contact_person=clean_text(raw.get("contact_person")),
            contact_role=clean_text(raw.get("contact_role")),
            source_url=source_url,
            source_type=clean_text(raw.get("source_type")) or source_type,
            notes=clean_text(raw.get("notes")),
            campaign_id=campaign_id,
            is_demo=is_demo,
        )
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"])
            errors.append(f"{loc}: {err['msg']}")
        return None, errors, warnings

    candidate = LeadCandidate(
        business_name=validated.business_name,
        industry=validated.industry,
        sub_industry=validated.sub_industry,
        website=validated.website,
        domain=domain,
        city=validated.city,
        state=validated.state,
        country=validated.country,
        public_email=validated.public_email,
        public_phone=validated.public_phone,
        contact_person=validated.contact_person,
        contact_role=validated.contact_role,
        source_url=validated.source_url,
        source_type=validated.source_type,
        notes=validated.notes,
        campaign_id=validated.campaign_id,
        is_demo=validated.is_demo,
    )
    return candidate, [], warnings


def create_single_lead(
    repo: RadarRepository,
    raw: dict[str, Any],
    *,
    default_industry: str = "Coaching & Training Institute",
    default_country: str = "India",
    source_type: str = "manual",
    force_create: bool = False,
) -> dict[str, Any]:
    """Create a lead manually, checking duplicates unless `force_create=True`."""
    candidate, errors, warnings = validate_and_normalize_lead(
        raw,
        default_industry=default_industry,
        default_country=default_country,
        source_type=source_type,
    )
    if errors or candidate is None:
        return {
            "created": False,
            "status": "invalid",
            "errors": errors,
            "warnings": warnings,
            "lead_id": None,
            "duplicate": None,
            "review_id": None,
        }

    payload = candidate.to_dict()
    if not force_create:
        existing = repo.find_leads_for_dedup()
        dup: DuplicateMatch | None = check_duplicate(payload, existing)
        if dup is not None:
            review_id = repo.create_duplicate_review(
                payload,
                candidate_lead_id=dup.candidate_lead_id,
                match_signals=dup.signals,
                match_type=dup.match_type,
            )
            return {
                "created": False,
                "status": f"duplicate_{dup.match_type}",
                "errors": [],
                "warnings": warnings,
                "lead_id": None,
                "duplicate": dup,
                "review_id": review_id,
            }

    lead_id = repo.create_lead(payload)
    repo.add_activity(
        lead_id=lead_id,
        activity_type="LEAD_CREATED",
        description=f"Lead created via {payload['source_type']}.",
        metadata={"is_demo": payload["is_demo"]},
    )
    return {
        "created": True,
        "status": "imported",
        "errors": [],
        "warnings": warnings,
        "lead_id": lead_id,
        "duplicate": None,
        "review_id": None,
    }
