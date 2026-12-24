"""Deterministic, evidence-grounded B2B outreach templates (Short / Standard / Detailed)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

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
            return f"Hello {first},"
    if person:
        return f"Hello {person},"
    return f"Hello {lead['business_name']} team,"


def _select_verified_observation(
    lead: dict[str, Any],
    research_records: list[dict[str, Any]],
) -> tuple[str, str, list[str]]:
    """Select the single most concrete verified observation from research records.

    Returns (observation_sentence, relevance_explanation, evidence_urls).
    """
    observations = [r for r in research_records if r.get("record_type") == "observation"]
    urls: list[str] = []

    def _add_url(rec: dict[str, Any]) -> None:
        u = str(rec.get("page_url") or "").strip()
        if u and u not in urls:
            urls.append(u)

    form_rec = next(
        (r for r in observations if "enquiry/admission form" in str(r.get("observation", "")).lower()),
        None,
    )
    course_rec = next(
        (r for r in observations if "courses/programmes" in str(r.get("observation", "")).lower()),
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
    city = str(lead.get("city") or "").strip()
    sub_ind = str(lead.get("sub_industry") or "").strip()

    has_whatsapp = bool(
        contact_rec and "whatsapp" in str(contact_rec.get("observation", "")).lower()
    )

    if form_rec and has_whatsapp:
        _add_url(form_rec)
        _add_url(contact_rec)
        obs_line = (
            f"While reviewing {name}'s website, I noticed you provide an online enquiry form "
            "alongside direct WhatsApp/phone contact details."
        )
        rel = (
            f"Grounded in observed enquiry form ({form_rec['page_url']}) and "
            f"WhatsApp/contact channel ({contact_rec['page_url']})."
        )
        return obs_line, rel, urls

    if form_rec and course_rec:
        _add_url(form_rec)
        _add_url(course_rec)
        obs_line = (
            f"I saw on {name}'s website that prospective students can browse your programmes "
            "and reach out through an online enquiry form."
        )
        rel = (
            f"Grounded in observed course listing ({course_rec['page_url']}) and "
            f"enquiry form ({form_rec['page_url']})."
        )
        return obs_line, rel, urls

    if adm_rec:
        _add_url(adm_rec)
        obs_line = (
            f"I came across {name}'s admission and batch information online and wanted to "
            "introduce a practical tool for handling student enquiries."
        )
        rel = f"Grounded in admission/enrolment information on {adm_rec['page_url']}."
        return obs_line, rel, urls

    if course_rec:
        _add_url(course_rec)
        obs_line = (
            f"I noticed {name} offers structured coaching/training programmes listed on your website."
        )
        rel = f"Grounded in course details found on {course_rec['page_url']}."
        return obs_line, rel, urls

    # Honest fallback when no website research has completed yet.
    focus = f"{sub_ind} " if sub_ind else ""
    loc_phrase = f" in {city}" if city else ""
    obs_line = (
        f"I came across {name}, a {focus}training institute{loc_phrase}, and am reaching out "
        "to introduce my work with coaching centres."
    )
    rel = (
        "No verified website observations stored yet — draft uses only lead metadata "
        "(name, category, location). Research the website first for stronger personalisation."
    )
    return obs_line, rel, urls


def build_deterministic_package(
    lead: dict[str, Any],
    research_records: list[dict[str, Any]],
    sender: SenderProfile,
) -> OutreachPackage:
    """Create Short, Standard, and Detailed drafts without requiring any AI API."""
    name = str(lead["business_name"]).strip()
    greeting = _pick_greeting(lead)
    obs_line, relevance, evidence_urls = _select_verified_observation(lead, research_records)
    signature = sender.to_signature()
    opt_out = sender.unsubscribe_note.strip()

    subjects = [
        f"Question about admission enquiry tracking at {name}",
        f"Simple enquiry & follow-up workflow for {name}",
        f"Practical software for managing student enquiries — {name}",
        f"Quick intro: admission workflow automation for training centres",
    ]

    short_body = (
        f"{greeting}\n\n"
        f"{obs_line}\n\n"
        "I am an independent software developer building lightweight admission enquiry "
        "and follow-up management systems for coaching institutes in India. If enquiries "
        "currently sit across calls, emails, or separate spreadsheets, a single tracker "
        "can make follow-ups easier to manage.\n\n"
        "Would you be open to a brief 10-minute look or a reply saying how you currently handle enquiries?\n\n"
        f"Regards,\n{signature}\n\n"
        f"{opt_out}"
    )

    standard_body = (
        f"{greeting}\n\n"
        f"{obs_line}\n\n"
        "I am an independent software developer building practical software automation "
        "and business management systems for training institutes. One pattern I often hear "
        "from institutes is that student enquiries arrive through several channels — web forms, "
        "phone calls, WhatsApp, or walk-ins — which can make follow-ups and admission status "
        "harder to track consistently.\n\n"
        "I build straightforward internal systems tailored to how a centre already works: "
        "a central enquiry log, reminders for pending follow-ups, admission stage tracking, "
        "and basic source reporting.\n\n"
        "I do not know whether that is a priority for your team right now. If it is worth exploring, "
        "would a short 15-minute call next week make sense?\n\n"
        f"Regards,\n{signature}\n\n"
        f"{opt_out}"
    )

    detailed_body = (
        f"{greeting}\n\n"
        f"{obs_line}\n\n"
        "I am an independent software developer building practical software automation "
        "and business management systems for independent coaching institutes and training centres in India.\n\n"
        "Many institutes do not need heavy enterprise software — they simply need a clean, "
        "reliable way to keep student enquiries from slipping through the cracks during busy "
        "admission cycles. The systems I implement typically cover:\n"
        "- A single enquiry database replacing scattered spreadsheets\n"
        "- Clear admission stages (new enquiry, counselling, demo, enrolled, or closed)\n"
        "- Follow-up reminders so staff know who needs a callback today\n"
        "- Simple reports showing which enquiry channels bring actual admissions\n\n"
        "Of course, every centre runs differently, so I always start by understanding your current "
        "workflow before proposing anything. If managing admission enquiries is something you are "
        "looking to simplify, I would be happy to share a quick walkthrough or answer a few questions by email.\n\n"
        f"Regards,\n{signature}\n\n"
        f"{opt_out}"
    )

    return OutreachPackage(
        lead_id=int(lead["id"]),
        business_name=name,
        recipient_email=str(lead.get("public_email") or "").strip(),
        subject_suggestions=subjects,
        variants={
            OutreachVariant.SHORT.value: GeneratedDraft(
                variant=OutreachVariant.SHORT.value,
                subject=subjects[0],
                body=short_body,
                generation_mode="deterministic",
            ),
            OutreachVariant.STANDARD.value: GeneratedDraft(
                variant=OutreachVariant.STANDARD.value,
                subject=subjects[1],
                body=standard_body,
                generation_mode="deterministic",
            ),
            OutreachVariant.DETAILED.value: GeneratedDraft(
                variant=OutreachVariant.DETAILED.value,
                subject=subjects[2],
                body=detailed_body,
                generation_mode="deterministic",
            ),
        },
        relevance_explanation=relevance,
        evidence_urls=evidence_urls,
    )
