"""Deterministic, evidence-grounded B2B outreach templates.

Generalised across industries via an ``IndustryProfile``. For each lead, drafts
are built from:
- verified business observations from website research,
- the selected industry profile,
- the service being offered,
- a relevant operational opportunity,
- genuine business value.

Three editable variants: short (curiosity-driven), standard (business-focused),
and detailed (problem-oriented and persuasive). Every draft stays strictly
honest: uses only verified research observations, frames uncertain opportunities
as possibilities, includes real sender identity and contact details, and
provides a plain-text way to decline further contact.

Never fabricates problems, financial losses, testimonials, or relationships.
Avoids generic templates across unrelated industries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from radar.industry.profiles import IndustryProfile
from radar.models import OutreachVariant, SenderProfile


@dataclass
class GeneratedDraft:
    variant: str
    subject: str
    body: str
    generation_mode: str = "deterministic"


@dataclass
class OutreachPackage:
    lead_id: int
    business_name: str
    recipient_email: str
    subject_suggestions: list[str]
    variants: dict[str, GeneratedDraft]
    relevance_explanation: str
    evidence_urls: list[str] = field(default_factory=list)


def _pick_greeting(lead: dict[str, Any]) -> str:
    person = str(lead.get("contact_person") or "").strip()
    if person and "(fictional)" not in person.lower():
        first = person.split()[0].strip(",")
        if len(first) >= 2:
            return f"Hi {first},"
    if person:
        return f"Hello {person},"
    return f"Hello {lead['business_name']} team,"


def _short_course_hint(lead: dict[str, Any]) -> str:
    sub = str(lead.get("sub_industry") or "").strip()
    if sub and sub.lower() not in ("coaching & training institute", "other", "training"):
        return sub
    return "coaching and training programmes"


def _clean_city(lead: dict[str, Any]) -> str:
    raw = str(lead.get("city") or "").strip().strip(",").strip()
    return " ".join(part.strip() for part in raw.split(",") if part.strip())


def _clean_location_phrase(lead: dict[str, Any]) -> str:
    city = _clean_city(lead)
    state = str(lead.get("state") or "").strip().strip(",")
    if city and state and state.lower() not in city.lower():
        return f" in {city}, {state}"
    if city:
        return f" in {city}"
    if state:
        return f" in {state}"
    return ""


def _select_verified_observation(
    lead: dict[str, Any],
    research_records: list[dict[str, Any]],
) -> tuple[str, str, list[str]]:
    """Select the single most concrete verified observation from research records.

    Prioritises contact, services/product listing, location, and admission/enquiry
    process so the observation reads naturally for any industry profile.
    Returns (observation_sentence, relevance_explanation, evidence_urls).
    """
    observations = [r for r in research_records if r.get("record_type") == "observation"]
    urls: list[str] = []

    def _add_url(rec: dict[str, Any]) -> None:
        u = str(rec.get("page_url") or "").strip()
        if u and u not in urls:
            urls.append(u)

    form_rec = next(
        (
            r
            for r in observations
            if any(k in str(r.get("observation", "")).lower() for k in ("enquiry", "contact form", "booking form"))
        ),
        None,
    )
    course_rec = next(
        (
            r
            for r in observations
            if any(k in str(r.get("observation", "")).lower() for k in ("courses/programmes", "services", "products", "menu"))
        ),
        None,
    )
    adm_rec = next(
        (r for r in observations if "admission/enrolment" in str(r.get("observation", "")).lower()),
        None,
    )
    contact_rec = next(
        (r for r in observations if "contact channels" in str(r.get("observation", "")).lower()),
        None,
    )

    name = str(lead["business_name"]).strip()
    loc_phrase = _clean_location_phrase(lead)
    focus = _short_course_hint(lead)

    has_whatsapp = bool(
        contact_rec and "whatsapp" in str(contact_rec.get("observation", "")).lower()
    )

    if form_rec and has_whatsapp:
        _add_url(form_rec)
        _add_url(contact_rec)
        if course_rec:
            _add_url(course_rec)
            obs_line = (
                f"I was looking at {name}'s website{loc_phrase} — between your {focus}, "
                "visitors can reach out both through an online enquiry form and directly "
                "over WhatsApp/phone."
            )
        else:
            obs_line = (
                f"I was looking at {name}'s website{loc_phrase} and noticed visitors can reach out both "
                "through an online enquiry form and directly over WhatsApp/phone."
            )
        rel = (
            f"Grounded in observed online form ({form_rec['page_url']}) and "
            f"WhatsApp/contact channel ({contact_rec['page_url']})."
        )
        return obs_line, rel, urls

    if course_rec and form_rec:
        _add_url(course_rec)
        _add_url(form_rec)
        obs_line = (
            f"On {name}'s website{loc_phrase}, I saw your {focus} and that visitors can submit "
            "interest via an online enquiry/admission form."
        )
        rel = (
            f"Grounded in observed service/course listing ({course_rec['page_url']}) and "
            f"online enquiry form ({form_rec['page_url']})."
        )
        return obs_line, rel, urls

    if adm_rec:
        _add_url(adm_rec)
        obs_line = (
            f"I noticed {name}{loc_phrase} shares admission and enrolment details publicly online."
        )
        rel = f"Grounded in admission/enrolment information on {adm_rec['page_url']}."
        return obs_line, rel, urls

    if course_rec:
        _add_url(course_rec)
        obs_line = (
            f"I checked {name}'s website{loc_phrase} and saw the {focus} you offer."
        )
        rel = f"Grounded in service/course details found on {course_rec['page_url']}."
        return obs_line, rel, urls

    if contact_rec:
        _add_url(contact_rec)
        obs_line = (
            f"I saw {name}'s public contact details online while looking at {focus}{loc_phrase}."
        )
        rel = f"Grounded in public contact page ({contact_rec['page_url']})."
        return obs_line, rel, urls

    obs_line = (
        f"I came across {name}{loc_phrase} while looking at businesses offering {focus}."
    )
    rel = (
        "No verified website observations stored yet — draft uses only lead metadata "
        "(name, category, location). Research the website first for stronger personalisation."
    )
    return obs_line, rel, urls


def _industry_focus_phrase(lead: dict[str, Any], profile: IndustryProfile) -> str:
    """Return a natural phrase describing what the business offers, per profile."""
    sub = str(lead.get("sub_industry") or "").strip()
    cat = str(lead.get("business_category") or "").strip()
    if sub and sub.lower() not in ("other", ""):
        return f"{sub.lower()}"
    if cat:
        return f"{cat.lower()}"
    if profile.sub_industries:
        return f"{profile.sub_industries[0].lower()}"
    return "your services"


def _build_subjects(lead: dict[str, Any], profile: IndustryProfile, service_offer: str) -> list[str]:
    name = str(lead["business_name"]).strip()
    service = service_offer.strip().lower() if service_offer else "support"
    return [
        f"Quick question about {name}'s {service}",
        f"Helping {name} with {service}",
        f"{service.title()} for {name}",
        f"A simpler way to manage {service} at {name}",
    ]


def _short_variant_body(
    lead: dict[str, Any],
    profile: IndustryProfile,
    service_offer: str,
    obs_line: str,
    sender: SenderProfile,
) -> str:
    name = str(lead["business_name"]).strip()
    focus = _industry_focus_phrase(lead, profile)
    greeting = _pick_greeting(lead)
    signature = sender.to_signature()
    opt_out = sender.unsubscribe_note.strip() or (
        'If this is not relevant, reply "no thanks" and I will not follow up.'
    )
    service = service_offer.strip() if service_offer else "business support"
    return (
        f"{greeting}\n\n"
        f"{obs_line}\n\n"
        f"I build simple {service.lower()} systems for {focus} providers — no bloated platform, "
        "just one clean tracker with reminders for pending follow-ups.\n\n"
        "Open to a quick 5-minute demo to see how it works?\n\n"
        f"Best,\n{signature}\n\n"
        f"{opt_out}"
    )


def _standard_variant_body(
    lead: dict[str, Any],
    profile: IndustryProfile,
    service_offer: str,
    obs_line: str,
    sender: SenderProfile,
) -> str:
    name = str(lead["business_name"]).strip()
    focus = _industry_focus_phrase(lead, profile)
    greeting = _pick_greeting(lead)
    signature = sender.to_signature()
    opt_out = sender.unsubscribe_note.strip() or (
        'If this is not relevant, reply "no thanks" and I will not follow up.'
    )
    service = service_offer.strip() if service_offer else "business support"
    return (
        f"{greeting}\n\n"
        f"{obs_line}\n\n"
        f"I am an independent developer building practical {service.lower()} systems "
        f"specifically for {focus} providers.\n\n"
        "During busy periods, enquiries and follow-ups can slip through the cracks. "
        "A single clean tracker with reminders helps your team stay on top of every "
        "lead without adding complexity.\n\n"
        "Would you be open to seeing a short demo?\n\n"
        f"Best,\n{signature}\n\n"
        f"{opt_out}"
    )


def _detailed_variant_body(
    lead: dict[str, Any],
    profile: IndustryProfile,
    service_offer: str,
    obs_line: str,
    sender: SenderProfile,
) -> str:
    name = str(lead["business_name"]).strip()
    focus = _industry_focus_phrase(lead, profile)
    greeting = _pick_greeting(lead)
    signature = sender.to_signature()
    opt_out = sender.unsubscribe_note.strip() or (
        'If this is not relevant, reply "no thanks" and I will not follow up.'
    )
    service = service_offer.strip() if service_offer else "business support"
    problems = "; ".join(profile.operational_problems[:2]) if profile.operational_problems else ""
    problem_line = (
        f"A common challenge for {focus} providers is {problems.lower()}. "
        if problems
        else ""
    )
    return (
        f"{greeting}\n\n"
        f"{obs_line}\n\n"
        f"{problem_line}"
        f"I build {service.lower()} systems for {focus} providers — a single place to "
        "capture enquiries, schedule follow-ups, and track progress through to closure. "
        "Everything is grounded in how your business already works, so there's nothing "
        "to unlearn.\n\n"
        "Open to a quick 5-minute demo? I can show you exactly what it looks like "
        "with your enquiry flow.\n\n"
        f"Best,\n{signature}\n\n"
        f"{opt_out}"
    )


def build_deterministic_package(
    lead: dict[str, Any],
    research_records: list[dict[str, Any]],
    sender: SenderProfile,
    *,
    industry_profile: IndustryProfile | None = None,
    service_offer: str = "",
) -> OutreachPackage:
    """Create Short (curiosity), Standard (business), and Detailed (problem) drafts.

    ``industry_profile`` tailors the language and the operational opportunity to
    the target industry. ``service_offer`` is the specific service being pitched
    (e.g. "admission enquiry management", "property enquiry follow-up").
    """
    from radar.industry.profiles import profile_for_key

    if industry_profile is None:
        industry_profile = profile_for_key(None, lead.get("industry_profile") or None)

    name = str(lead["business_name"]).strip()
    obs_line, relevance, evidence_urls = _select_verified_observation(lead, research_records)
    subject_suggestions = _build_subjects(lead, industry_profile, service_offer)

    variants: dict[str, GeneratedDraft] = {
        "short": GeneratedDraft(
            variant="short",
            subject=subject_suggestions[0],
            body=_short_variant_body(
                lead, industry_profile, service_offer, obs_line, sender
            ),
        ),
        "standard": GeneratedDraft(
            variant="standard",
            subject=subject_suggestions[1],
            body=_standard_variant_body(
                lead, industry_profile, service_offer, obs_line, sender
            ),
        ),
        "detailed": GeneratedDraft(
            variant="detailed",
            subject=subject_suggestions[2],
            body=_detailed_variant_body(
                lead, industry_profile, service_offer, obs_line, sender
            ),
        ),
    }

    return OutreachPackage(
        lead_id=int(lead["id"]),
        business_name=name,
        recipient_email=str(lead.get("public_email") or "").strip(),
        subject_suggestions=subject_suggestions,
        variants=variants,
        relevance_explanation=relevance,
        evidence_urls=evidence_urls,
    )
