"""Transparent, evidence-cited rule-based prospect qualification scorer."""

from __future__ import annotations

import json
import re
from typing import Any

from radar.database.repository import RadarRepository
from radar.models import DimensionScore, QualificationStatus, ScoreBreakdown
from radar.qualification.rules import ScoringConfig, load_scoring_config


def _scale(points: float, max_points: int) -> int:
    return max(0, min(max_points, int(round(points))))


def _match_keywords(text: str, keywords: list[str]) -> list[str]:
    low = text.lower()
    hits: list[str] = []
    for kw in keywords:
        token = kw.strip().lower()
        if not token:
            continue
        if re.search(rf"\b{re.escape(token)}\b", low):
            hits.append(token)
    return hits


def _urls_for(records: list[dict[str, Any]], predicate: Any) -> list[str]:
    urls: list[str] = []
    for rec in records:
        if predicate(rec):
            url = str(rec.get("page_url") or "").strip()
            if url and url not in urls:
                urls.append(url)
    return urls[:4]


def score_lead(
    lead: dict[str, Any],
    research_records: list[dict[str, Any]] | None = None,
    config: ScoringConfig | None = None,
) -> ScoreBreakdown:
    """Compute a transparent heuristic score (0..100 scaled) with per-dimension reasons.

    Never uses protected or sensitive personal attributes.
    """
    cfg = config or ScoringConfig()
    records = research_records or []
    observations = [r for r in records if r.get("record_type") == "observation"]
    obs_text = " ".join(
        f"{r.get('observation', '')} {r.get('evidence', '')}" for r in observations
    )

    lead_text = " ".join(
        str(lead.get(f) or "")
        for f in ("business_name", "industry", "sub_industry", "notes")
    )
    combined_industry_text = f"{lead_text} {obs_text[:2000]}"

    dimensions: list[DimensionScore] = []

    # 1. Matches target industry (default 20)
    pos_hits = _match_keywords(combined_industry_text, cfg.target_industry_keywords)
    neg_hits = _match_keywords(lead_text, cfg.negative_industry_keywords)
    is_out_of_niche = bool(
        neg_hits
        and not _match_keywords(lead_text, ["jee", "neet", "gate", "upsc", "programming", "coding"])
    )
    if is_out_of_niche:
        ind_score = 0
        ind_reason = f"Business description appears outside target niche ({', '.join(neg_hits[:3])})."
    elif len(pos_hits) >= 2:
        ind_score = cfg.weight_target_industry
        ind_reason = f"Strong target industry match ({', '.join(pos_hits[:5])})."
    elif len(pos_hits) == 1:
        ind_score = _scale(cfg.weight_target_industry * 0.7, cfg.weight_target_industry)
        ind_reason = f"Partial target industry match ({pos_hits[0]})."
    else:
        ind_score = 0
        ind_reason = "No target coaching/training keywords observed in industry or content."
    dimensions.append(
        DimensionScore(
            dimension="Matches target industry",
            score=ind_score,
            max_score=cfg.weight_target_industry,
            reason=ind_reason,
            evidence_urls=_urls_for(observations, lambda r: "description" in r.get("observation", "").lower()),
        )
    )

    # 2. Offers regular courses / admissions (default 20)
    course_obs = [
        r for r in observations
        if "courses/programmes" in r.get("observation", "").lower()
    ]
    adm_obs = [
        r for r in observations
        if "admission/enrolment" in r.get("observation", "").lower()
        or "visible announcement" in r.get("observation", "").lower()
    ]
    if course_obs and adm_obs:
        ca_score = cfg.weight_courses_admissions
        ca_reason = "Courses/programmes and admission or batch announcements both observed."
    elif course_obs:
        ca_score = _scale(cfg.weight_courses_admissions * 0.75, cfg.weight_courses_admissions)
        ca_reason = "Courses/programmes observed on website; admission cycle not explicitly confirmed."
    elif adm_obs:
        ca_score = _scale(cfg.weight_courses_admissions * 0.55, cfg.weight_courses_admissions)
        ca_reason = "Admission/batch references observed; detailed course list not yet extracted."
    elif _match_keywords(lead_text, ["jee", "neet", "gate", "upsc", "python", "java", "coaching", "training"]):
        ca_score = _scale(cfg.weight_courses_admissions * 0.35, cfg.weight_courses_admissions)
        ca_reason = "Only lead metadata suggests courses; website verification pending."
    else:
        ca_score = 0
        ca_reason = "No regular courses or admissions observed yet."
    dimensions.append(
        DimensionScore(
            dimension="Offers regular courses/admissions",
            score=ca_score,
            max_score=cfg.weight_courses_admissions,
            reason=ca_reason,
            evidence_urls=_urls_for(course_obs + adm_obs, lambda _: True),
        )
    )

    # 3. Has a discoverable website (default 10)
    has_website = bool(str(lead.get("website") or "").strip())
    research_status = str(lead.get("research_status") or "NOT_STARTED")
    if has_website and research_status in ("COMPLETED", "PARTIAL"):
        web_score = cfg.weight_website
        web_reason = f"Official website accessible and researched ({lead.get('domain') or lead.get('website')})."
    elif has_website:
        web_score = _scale(cfg.weight_website * 0.8, cfg.weight_website)
        web_reason = f"Official website recorded ({lead.get('domain') or lead.get('website')}); research status: {research_status}."
    else:
        web_score = 0
        web_reason = "No official website URL recorded."
    dimensions.append(
        DimensionScore(
            dimension="Has a discoverable website",
            score=web_score,
            max_score=cfg.weight_website,
            reason=web_reason,
            evidence_urls=[str(lead["website"])] if has_website else [],
        )
    )

    # 4. Has a legitimate public business contact (default 15)
    has_email = bool(str(lead.get("public_email") or "").strip())
    has_phone = bool(str(lead.get("public_phone") or "").strip())
    has_contact_person = bool(str(lead.get("contact_person") or "").strip())
    if has_email and (has_phone or has_contact_person):
        contact_score = cfg.weight_public_contact
        parts = ["public email"]
        if has_phone:
            parts.append("public phone")
        if has_contact_person:
            parts.append("contact role/person")
        contact_reason = f"Public business contact available ({', '.join(parts)})."
    elif has_email:
        contact_score = _scale(cfg.weight_public_contact * 0.8, cfg.weight_public_contact)
        contact_reason = "Public business email available."
    elif has_phone:
        contact_score = _scale(cfg.weight_public_contact * 0.45, cfg.weight_public_contact)
        contact_reason = "Public phone available, but no public business email recorded."
    else:
        contact_score = 0
        contact_reason = "No public business email or phone recorded."
    dimensions.append(
        DimensionScore(
            dimension="Has a legitimate public business contact",
            score=contact_score,
            max_score=cfg.weight_public_contact,
            reason=contact_reason,
            evidence_urls=_urls_for(observations, lambda r: "contact channels" in r.get("observation", "").lower()),
        )
    )

    # 5. Has an observable enquiry workflow (default 15)
    form_obs = [
        r for r in observations
        if "enquiry/admission form" in r.get("observation", "").lower()
    ]
    contact_obs = [
        r for r in observations
        if "contact channels" in r.get("observation", "").lower()
    ]
    has_whatsapp = any("whatsapp" in r.get("observation", "").lower() for r in contact_obs)
    if form_obs and (has_whatsapp or has_phone or has_email):
        enq_score = cfg.weight_enquiry_workflow
        enq_reason = "Online enquiry/admission form observed alongside direct contact channels."
    elif form_obs:
        enq_score = _scale(cfg.weight_enquiry_workflow * 0.8, cfg.weight_enquiry_workflow)
        enq_reason = "Online enquiry/admission form observed on website."
    elif has_whatsapp:
        enq_score = _scale(cfg.weight_enquiry_workflow * 0.6, cfg.weight_enquiry_workflow)
        enq_reason = "WhatsApp enquiry link observed on website; no structured web form detected."
    elif contact_obs:
        enq_score = _scale(cfg.weight_enquiry_workflow * 0.4, cfg.weight_enquiry_workflow)
        enq_reason = "Basic public contact channels observed; no web enquiry form detected."
    else:
        enq_score = 0
        enq_reason = "No website enquiry workflow observed yet."
    dimensions.append(
        DimensionScore(
            dimension="Has an observable enquiry workflow",
            score=enq_score,
            max_score=cfg.weight_enquiry_workflow,
            reason=enq_reason,
            evidence_urls=_urls_for(form_obs + contact_obs, lambda _: True),
        )
    )

    # 6. Plausible workflow improvement opportunity (default 20)
    hyp_records = [r for r in records if r.get("record_type") == "hypothesis"]
    channel_types = sum(
        [
            1 if form_obs else 0,
            1 if has_whatsapp else 0,
            1 if has_email else 0,
            1 if has_phone else 0,
        ]
    )
    if form_obs and channel_types >= 3:
        opp_score = cfg.weight_workflow_opportunity
        opp_reason = (
            "Multiple parallel enquiry channels observed (form + email/phone/WhatsApp); "
            "plausible opportunity to centralize enquiry & follow-up tracking (to be verified with prospect)."
        )
    elif (course_obs or adm_obs) and channel_types >= 2:
        opp_score = _scale(cfg.weight_workflow_opportunity * 0.7, cfg.weight_workflow_opportunity)
        opp_reason = (
            "Active course/admission signals with multiple contact channels; "
            "possible follow-up workflow opportunity (hypothesis only)."
        )
    elif hyp_records:
        opp_score = _scale(cfg.weight_workflow_opportunity * 0.5, cfg.weight_workflow_opportunity)
        opp_reason = "Tentative workflow hypothesis recorded from website review; verify directly."
    else:
        opp_score = _scale(cfg.weight_workflow_opportunity * 0.25, cfg.weight_workflow_opportunity) if ind_score > 0 else 0
        opp_reason = "Insufficient researched workflow evidence to assess automation fit."
    dimensions.append(
        DimensionScore(
            dimension="Has a plausible workflow improvement opportunity",
            score=opp_score,
            max_score=cfg.weight_workflow_opportunity,
            reason=opp_reason,
            evidence_urls=_urls_for(hyp_records + form_obs, lambda _: True),
        )
    )

    raw_total = sum(d.score for d in dimensions)
    raw_max = cfg.max_total_score
    normalized_score = _scale((raw_total / raw_max) * 100.0, 100) if raw_max > 0 else 0
    # Guardrail: businesses explicitly outside target niche must never rank Medium/High priority.
    if is_out_of_niche:
        normalized_score = min(normalized_score, max(0, cfg.low_priority_threshold - 1))

    needs_review = False
    review_reason = ""
    if research_status in ("BLOCKED_ROBOTS", "FAILED") and ind_score > 0:
        needs_review = True
        review_reason = f"Website research was {research_status}; review manually before outreach."
    elif research_status == "NOT_STARTED" and ind_score > 0 and has_website:
        needs_review = True
        review_reason = "Website has not been researched yet."

    if needs_review and normalized_score < cfg.high_priority_threshold:
        category = QualificationStatus.NEEDS_MANUAL_REVIEW.value
    elif normalized_score >= cfg.high_priority_threshold:
        category = QualificationStatus.HIGH_PRIORITY.value
    elif normalized_score >= cfg.medium_priority_threshold:
        category = QualificationStatus.MEDIUM_PRIORITY.value
    elif normalized_score >= cfg.low_priority_threshold:
        category = QualificationStatus.LOW_PRIORITY.value
    else:
        category = QualificationStatus.UNQUALIFIED.value

    if category == QualificationStatus.HIGH_PRIORITY.value:
        priority_tier = "HIGH"
    elif category == QualificationStatus.MEDIUM_PRIORITY.value:
        priority_tier = "MEDIUM"
    else:
        priority_tier = "LOW"

    return ScoreBreakdown(
        total_score=normalized_score,
        max_total_score=100,
        category=category,
        priority_tier=priority_tier,
        dimensions=dimensions,
        needs_manual_review=needs_review,
        manual_review_reason=review_reason,
    )


def score_and_persist_lead(
    repo: RadarRepository,
    lead_id: int,
    *,
    config: ScoringConfig | None = None,
) -> ScoreBreakdown:
    """Calculate, save, and log a transparent qualification score for a lead."""
    lead = repo.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")
    records = repo.list_research_records(lead_id)
    cfg = config or load_scoring_config(repo)
    breakdown = score_lead(lead, records, config=cfg)

    updates: dict[str, Any] = {
        "qualification_score": breakdown.total_score,
        "qualification_status": breakdown.category,
        "priority_tier": breakdown.priority_tier,
        "score_breakdown_json": json.dumps(breakdown.to_dict(), ensure_ascii=False),
    }
    # Gently advance NEW/RESEARCHING leads that reach Medium or High priority.
    if (
        lead.get("lifecycle_status") in ("NEW", "RESEARCHING")
        and breakdown.category in (
            QualificationStatus.HIGH_PRIORITY.value,
            QualificationStatus.MEDIUM_PRIORITY.value,
        )
    ):
        updates["lifecycle_status"] = "QUALIFIED"

    repo.update_lead(lead_id, updates)
    repo.add_activity(
        lead_id=lead_id,
        activity_type="LEAD_SCORED",
        description=f"Scored {breakdown.total_score}/100 ({breakdown.category}).",
        metadata={"category": breakdown.category, "score": breakdown.total_score},
    )
    return breakdown
