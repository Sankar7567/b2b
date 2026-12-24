"""Multi-signal duplicate detection without unsafe auto-merging."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from radar.database.repository import RadarRepository
from radar.utils.normalization import (
    extract_domain,
    normalize_business_name,
    normalize_email,
    normalize_location,
    utc_now_iso,
)

# Shared hosts where domain equality does NOT imply the same business.
SHARED_HOST_DOMAINS = frozenset(
    {
        "facebook.com",
        "instagram.com",
        "linkedin.com",
        "youtube.com",
        "youtu.be",
        "twitter.com",
        "x.com",
        "linktr.ee",
        "whatsapp.com",
        "wa.me",
        "blogspot.com",
        "wordpress.com",
        "sites.google.com",
        "google.com",
        "forms.gle",
        "docs.google.com",
        "justdial.com",
        "indiamart.com",
        "sulekha.com",
        "urbanpro.com",
        "shiksha.com",
    }
)


def _is_shared_host(domain: str) -> bool:
    if not domain:
        return False
    return any(domain == host or domain.endswith(f".{host}") for host in SHARED_HOST_DOMAINS)


@dataclass
class DuplicateMatch:
    candidate_lead_id: int
    candidate_business_name: str
    match_type: str  # "exact" | "ambiguous"
    signals: list[str] = field(default_factory=list)
    similarity: float = 0.0


def check_duplicate(
    incoming: dict[str, Any],
    existing_leads: list[dict[str, Any]],
    *,
    name_similarity_threshold: float = 0.84,
) -> DuplicateMatch | None:
    """Compare an incoming lead dict against existing leads using multiple signals.

    Signals:
    1. Normalized non-shared website domain -> exact duplicate.
    2. Normalized public email -> exact duplicate.
    3. Exact normalized business name + normalized city (with no conflicting domains) -> exact.
       Exact name + city with contradicting non-empty domains -> ambiguous.
    4. High name similarity in the same city/state OR exact name without city -> ambiguous.
       Never automatically merges businesses merely because names look similar.
    """
    in_name = normalize_business_name(incoming.get("business_name", ""))
    in_domain = incoming.get("domain") or extract_domain(incoming.get("website", ""))
    in_email = normalize_email(incoming.get("public_email", ""))
    in_city = normalize_location(incoming.get("city", ""))
    in_loc_full = normalize_location(incoming.get("city", ""), incoming.get("state", ""))

    best_exact: DuplicateMatch | None = None
    best_ambiguous: DuplicateMatch | None = None

    for lead in existing_leads:
        signals: list[str] = []
        lead_name = normalize_business_name(lead.get("business_name", ""))
        lead_domain = lead.get("domain") or extract_domain(lead.get("website", ""))
        lead_email = normalize_email(lead.get("public_email", ""))
        lead_city = normalize_location(lead.get("city", ""))
        lead_loc_full = normalize_location(lead.get("city", ""), lead.get("state", ""))

        domain_match = bool(
            in_domain and lead_domain and in_domain == lead_domain and not _is_shared_host(in_domain)
        )
        email_match = bool(in_email and lead_email and in_email == lead_email)
        domain_conflict = bool(
            in_domain
            and lead_domain
            and in_domain != lead_domain
            and not _is_shared_host(in_domain)
            and not _is_shared_host(lead_domain)
        )

        if domain_match:
            signals.append(f"matching_domain:{in_domain}")
        if email_match:
            signals.append(f"matching_email:{in_email}")

        same_city = bool(in_city and lead_city and in_city == lead_city)
        same_loc_full = bool(in_loc_full and lead_loc_full and in_loc_full == lead_loc_full)
        exact_name = bool(in_name and lead_name and in_name == lead_name)
        similarity = (
            SequenceMatcher(None, in_name, lead_name).ratio()
            if (in_name and lead_name)
            else 0.0
        )

        if exact_name and same_city:
            signals.append(f"matching_name_and_city:{incoming.get('city', '').strip()}")
        elif exact_name and same_loc_full:
            signals.append("matching_name_and_location")
        elif exact_name:
            signals.append("matching_name_location_unclear")
        elif similarity >= name_similarity_threshold and (same_city or (not in_city and not lead_city)):
            signals.append(f"similar_name:{similarity:.2f}")

        if not signals:
            continue

        is_exact = domain_match or email_match or (exact_name and same_city and not domain_conflict)
        if is_exact:
            match = DuplicateMatch(
                candidate_lead_id=int(lead["id"]),
                candidate_business_name=str(lead.get("business_name", "")),
                match_type="exact",
                signals=signals,
                similarity=similarity,
            )
            if best_exact is None or len(match.signals) > len(best_exact.signals):
                best_exact = match
        else:
            match = DuplicateMatch(
                candidate_lead_id=int(lead["id"]),
                candidate_business_name=str(lead.get("business_name", "")),
                match_type="ambiguous",
                signals=signals,
                similarity=similarity,
            )
            if best_ambiguous is None or match.similarity > best_ambiguous.similarity:
                best_ambiguous = match

    return best_exact or best_ambiguous


def resolve_duplicate_review(
    repo: RadarRepository,
    review_id: int,
    action: str,
    *,
    note: str = "",
) -> dict[str, Any]:
    """Resolve a pending duplicate review record explicitly via user action.

    Actions:
    - "skip": discard the incoming duplicate without changing the existing lead.
    - "keep_separate": create the incoming record as its own separate lead.
    - "merge_missing": fill only blank fields on the existing lead from incoming payload.
    """
    review = repo.get_duplicate_review(review_id)
    if not review:
        raise ValueError(f"Duplicate review #{review_id} not found.")
    if review["status"] != "pending":
        raise ValueError(f"Duplicate review #{review_id} is already resolved ({review['status']}).")

    payload = json.loads(review["incoming_payload_json"])
    candidate_id = int(review["candidate_lead_id"])

    if action == "skip":
        repo.resolve_duplicate_review(review_id, "skipped", note or "Skipped as duplicate.")
        repo.add_activity(
            lead_id=candidate_id,
            activity_type="DUPLICATE_SKIPPED",
            description=f"Skipped duplicate candidate '{payload.get('business_name', '')}'.",
            metadata={"review_id": review_id, "signals": json.loads(review["match_signals_json"])},
        )
        return {"action": "skip", "lead_id": candidate_id}

    if action == "keep_separate":
        new_id = repo.create_lead(payload)
        repo.add_activity(
            lead_id=new_id,
            activity_type="LEAD_CREATED",
            description=f"Created separate lead from duplicate review #{review_id}.",
            metadata={"review_id": review_id, "compared_lead_id": candidate_id},
        )
        repo.resolve_duplicate_review(
            review_id, "kept_separate", note or f"Created separate lead #{new_id}."
        )
        return {"action": "keep_separate", "lead_id": new_id}

    if action == "merge_missing":
        existing = repo.get_lead(candidate_id)
        if not existing:
            raise ValueError(f"Candidate lead #{candidate_id} no longer exists.")
        mergeable_fields = (
            "industry",
            "sub_industry",
            "website",
            "domain",
            "city",
            "state",
            "country",
            "public_email",
            "public_phone",
            "contact_person",
            "contact_role",
            "source_url",
        )
        updates: dict[str, Any] = {}
        for field_name in mergeable_fields:
            if not str(existing.get(field_name) or "").strip() and str(payload.get(field_name) or "").strip():
                updates[field_name] = payload[field_name]

        incoming_notes = str(payload.get("notes") or "").strip()
        if incoming_notes:
            existing_notes = str(existing.get("notes") or "").strip()
            if incoming_notes not in existing_notes:
                stamp = utc_now_iso()[:10]
                merged_note = f"{existing_notes}\n[Merged {stamp}] {incoming_notes}".strip()
                updates["notes"] = merged_note

        if updates:
            repo.update_lead(candidate_id, updates)
        repo.add_activity(
            lead_id=candidate_id,
            activity_type="DUPLICATE_MERGED",
            description=(
                f"Merged blank fields from review #{review_id}: {', '.join(updates.keys()) or 'none'}."
            ),
            metadata={"review_id": review_id, "updated_fields": sorted(updates.keys())},
        )
        repo.resolve_duplicate_review(
            review_id, "merged", note or f"Merged fields: {', '.join(updates.keys()) or 'none'}."
        )
        return {"action": "merge_missing", "lead_id": candidate_id, "updated_fields": sorted(updates.keys())}

    raise ValueError(f"Unsupported resolution action: {action}")
