"""Opt-out and do-not-contact suppression management."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from radar.database.repository import RadarRepository
from radar.models import LifecycleStatus
from radar.utils.normalization import extract_domain, normalize_email


class SuppressedContactError(RuntimeError):
    """Raised when an operation attempts to contact a suppressed email or domain."""


@dataclass
class SuppressionMatch:
    suppressed: bool
    record_id: int | None = None
    matched_on: str = ""  # "email" | "domain"
    matched_value: str = ""
    reason: str = ""


def _domain_matches(target_domain: str, suppressed_domain: str) -> bool:
    if not target_domain or not suppressed_domain:
        return False
    return target_domain == suppressed_domain or target_domain.endswith(f".{suppressed_domain}")


def check_suppression(
    repo: RadarRepository,
    *,
    email: str = "",
    domain: str = "",
) -> SuppressionMatch:
    """Check whether an email address or domain (including subdomains) is suppressed."""
    norm_email = normalize_email(email)
    norm_domain = extract_domain(domain)
    if norm_email and not norm_domain:
        norm_domain = norm_email.rsplit("@", 1)[1]
    email_domain = norm_email.rsplit("@", 1)[1] if norm_email else ""

    records = repo.list_suppressions()
    for rec in records:
        rec_email = normalize_email(rec.get("email", ""))
        rec_domain = extract_domain(rec.get("business_domain", ""))
        reason = str(rec.get("reason") or "Opt-out / do not contact")
        rec_id = int(rec["id"])

        if norm_email and rec_email and norm_email == rec_email:
            return SuppressionMatch(
                suppressed=True,
                record_id=rec_id,
                matched_on="email",
                matched_value=rec_email,
                reason=reason,
            )
        if rec_domain:
            if _domain_matches(norm_domain, rec_domain):
                return SuppressionMatch(
                    suppressed=True,
                    record_id=rec_id,
                    matched_on="domain",
                    matched_value=rec_domain,
                    reason=reason,
                )
            if email_domain and _domain_matches(email_domain, rec_domain):
                return SuppressionMatch(
                    suppressed=True,
                    record_id=rec_id,
                    matched_on="domain",
                    matched_value=rec_domain,
                    reason=reason,
                )

    return SuppressionMatch(suppressed=False)


def assert_not_suppressed(
    repo: RadarRepository,
    *,
    email: str = "",
    domain: str = "",
) -> None:
    match = check_suppression(repo, email=email, domain=domain)
    if match.suppressed:
        raise SuppressedContactError(
            f"Contact suppressed by {match.matched_on} '{match.matched_value}': {match.reason}"
        )


def add_suppression_record(
    repo: RadarRepository,
    *,
    email: str = "",
    business_domain: str = "",
    reason: str = "Opt-out / do not contact",
    mark_matching_leads_dnc: bool = True,
) -> dict[str, Any]:
    """Validate, persist a suppression rule, and optionally mark matching leads DO_NOT_CONTACT."""
    raw_email = (email or "").strip()
    raw_domain = (business_domain or "").strip()
    norm_email = normalize_email(raw_email) if raw_email else ""
    norm_domain = extract_domain(raw_domain) if raw_domain else ""

    if raw_email and not norm_email:
        raise ValueError(f"Invalid email address for suppression: '{raw_email}'.")
    if raw_domain and not norm_domain:
        raise ValueError(f"Invalid domain for suppression: '{raw_domain}'.")
    if not norm_email and not norm_domain:
        raise ValueError("Provide at least a valid email address or business domain.")

    suppression_id = repo.add_suppression(
        email=norm_email,
        business_domain=norm_domain,
        reason=(reason or "").strip() or "Opt-out / do not contact",
    )

    updated_leads = 0
    if mark_matching_leads_dnc:
        for lead in repo.list_leads(include_demo=True, limit=5000):
            lead_email = normalize_email(lead.get("public_email", ""))
            lead_domain = extract_domain(lead.get("domain") or lead.get("website", ""))
            email_hit = bool(norm_email and lead_email == norm_email)
            domain_hit = bool(
                norm_domain
                and (
                    _domain_matches(lead_domain, norm_domain)
                    or (lead_email and _domain_matches(lead_email.rsplit("@", 1)[1], norm_domain))
                )
            )
            if (email_hit or domain_hit) and lead.get("lifecycle_status") != LifecycleStatus.DO_NOT_CONTACT.value:
                repo.update_lead(
                    int(lead["id"]),
                    {"lifecycle_status": LifecycleStatus.DO_NOT_CONTACT.value},
                )
                repo.add_activity(
                    lead_id=int(lead["id"]),
                    activity_type="SUPPRESSED",
                    description=f"Marked DO_NOT_CONTACT due to suppression rule #{suppression_id}: {reason}",
                    metadata={"suppression_id": suppression_id},
                )
                updated_leads += 1

    return {
        "id": suppression_id,
        "email": norm_email,
        "business_domain": norm_domain,
        "reason": reason,
        "leads_marked_dnc": updated_leads,
    }
