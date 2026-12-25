"""Configurable industry profiles for multi-industry B2B acquisition.

Profiles are loaded from JSON files under ``config/industry_profiles/`` (one per
industry) and can be extended or overridden without touching the core discovery,
research, or outreach engines. The education/coaching profile preserves the
existing RADAR behaviour so current education campaigns keep working unchanged.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radar.config import PROJECT_ROOT

INDUSTRY_PROFILES_DIR = PROJECT_ROOT / "config" / "industry_profiles"

# Fallback profile key used when no profile matches or none is configured.
DEFAULT_PROFILE_KEY = "education_coaching"


@dataclass
class IndustryProfile:
    """A configurable industry profile describing a target market segment."""

    key: str
    name: str
    description: str = ""
    sub_industries: list[str] = field(default_factory=list)
    discovery_keywords: list[str] = field(default_factory=list)
    business_categories: list[str] = field(default_factory=list)
    research_questions: list[str] = field(default_factory=list)
    operational_problems: list[str] = field(default_factory=list)
    services_offered: list[str] = field(default_factory=list)
    outreach_instructions: list[str] = field(default_factory=list)
    qualification_rules: dict[str, Any] = field(default_factory=dict)

    def category_for_sub_industry(self, sub_industry: str) -> str:
        """Return the most relevant business category for a sub-industry."""
        if sub_industry in self.business_categories:
            return sub_industry
        return self.business_categories[0] if self.business_categories else ""

    def qualification_weight(self, dimension: str, default: int = 0) -> int:
        """Return a qualification score weight for a dimension, if configured."""
        weights = self.qualification_rules.get("score_weights", {}) if isinstance(
            self.qualification_rules, dict
        ) else {}
        try:
            return int(weights.get(dimension, default))
        except (TypeError, ValueError):
            return default


def _profile_from_dict(data: dict[str, Any]) -> IndustryProfile:
    return IndustryProfile(
        key=str(data.get("key", "")).strip(),
        name=str(data.get("name", "")).strip(),
        description=str(data.get("description", "")).strip(),
        sub_industries=list(data.get("sub_industries", []) or []),
        discovery_keywords=list(data.get("discovery_keywords", []) or []),
        business_categories=list(data.get("business_categories", []) or []),
        research_questions=list(data.get("research_questions", []) or []),
        operational_problems=list(data.get("operational_problems", []) or []),
        services_offered=list(data.get("services_offered", []) or []),
        outreach_instructions=list(data.get("outreach_instructions", []) or []),
        qualification_rules=dict(data.get("qualification_rules", {}) or {}),
    )


def load_industry_profiles(
    profiles_dir: Path | str | None = None,
) -> dict[str, IndustryProfile]:
    """Load all industry profiles from JSON files in the given directory.

    Falls back to the built-in education/coaching profile (preserving existing
    RADAR behaviour) if no profile files are found.
    """
    directory = Path(profiles_dir) if profiles_dir is not None else INDUSTRY_PROFILES_DIR
    profiles: dict[str, IndustryProfile] = {}

    if directory and directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                profile = _profile_from_dict(raw)
                if profile.key and profile.name:
                    profiles[profile.key] = profile
            except (json.JSONDecodeError, OSError):
                # Skip malformed profile files but keep loading the rest.
                continue

    env_override = os.getenv("RADAR_INDUSTRY_PROFILES_DIR")
    if env_override and not profiles:
        directory = Path(env_override)
        if directory.is_dir():
            for path in sorted(directory.glob("*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    profile = _profile_from_dict(raw)
                    if profile.key and profile.name:
                        profiles[profile.key] = profile
                except (json.JSONDecodeError, OSError):
                    continue

    if not profiles:
        profiles[DEFAULT_PROFILE_KEY] = _default_education_profile()

    return profiles


def profile_for_key(
    profiles: dict[str, IndustryProfile] | None,
    key: str | None,
) -> IndustryProfile:
    """Return the profile for ``key``, falling back to education/coaching."""
    if not profiles:
        profiles = load_industry_profiles()
    if key and key in profiles:
        return profiles[key]
    return profiles.get(DEFAULT_PROFILE_KEY) or _default_education_profile()


def _default_education_profile() -> IndustryProfile:
    """Built-in education/coaching profile preserving existing RADAR behaviour."""
    return IndustryProfile(
        key="education_coaching",
        name="Education & Coaching",
        description="Coaching institutes, training centres, and exam-prep academies.",
        sub_industries=[
            "JEE / NEET Coaching",
            "GATE / ESE Coaching",
            "UPSC / State Civil Services",
            "Banking / SSC Exams",
            "Programming & Technical Training",
            "Language Training",
            "Skill Development",
        ],
        discovery_keywords=[
            "coaching institute", "training centre", "exam preparation", "tuition centre",
            "admission enquiry", "batch admissions", "foundation course", "crash course",
            "test series", "online classes", "offline coaching",
        ],
        business_categories=["Education", "Training", "Test Preparation", "Skill Development"],
        research_questions=[
            "What courses and programmes does the business offer?",
            "Where is the business located and what areas does it serve?",
            "What is the admission or enrolment process?",
            "What contact channels (phone, email, WhatsApp, enquiry form) are publicly listed?",
            "Are there batch schedules, demo classes, or counselling sessions advertised?",
        ],
        operational_problems=[
            "Enquiries across phone, walk-ins, forms, and WhatsApp are not tracked in one place.",
            "Follow-ups on pending admissions are manual and easy to miss.",
            "No reminders for batch start dates or fee reminders.",
            "No centralised view of conversion from enquiry to enrolled student.",
        ],
        services_offered=[
            "Admission enquiry management and follow-up tracker",
            "Student lead capture from website forms and WhatsApp",
            "Batch admission reminders and fee follow-up system",
            "Simple enquiry dashboard for institute owners",
        ],
        outreach_instructions=[
            "Reference actual courses and programmes observed on the website.",
            "Mention the institute's location and admission process.",
            "Focus on the operational usefulness of organised follow-ups during admission windows.",
            "Keep the tone professional, natural, concise and persuasive.",
            "Never fabricate lost admissions, revenue figures, testimonials, or operational problems.",
            "Include a plain-text opt-out line.",
        ],
        qualification_rules={
            "in_scope_keywords": [
                "coaching", "training institute", "tuition", "exam prep", "admission", "batch"
            ],
            "out_of_scope_keywords": ["bakery", "restaurant", "hotel", "university", "college", "government"],
            "score_weights": {
                "has_public_email": 25,
                "has_website": 20,
                "enquiry_form_observed": 20,
                "contact_channels_listed": 15,
                "location_match": 10,
                "courses_listed": 10,
            },
        },
    )


DEFAULT_PROFILES: dict[str, IndustryProfile] = load_industry_profiles()
