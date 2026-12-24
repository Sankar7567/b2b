"""Configurable qualification scoring weights, thresholds, and niche keyword rules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from radar.database.repository import RadarRepository

DEFAULT_TARGET_INDUSTRY_KEYWORDS: tuple[str, ...] = (
    "coaching",
    "training",
    "institute",
    "academy",
    "tuition",
    "classes",
    "education",
    "jee",
    "neet",
    "gate",
    "ese",
    "upsc",
    "ssc",
    "cat",
    "clat",
    "cuet",
    "competitive",
    "programming",
    "coding",
    "technical training",
    "professional training",
    "it training",
    "software training",
    "ca coaching",
    "exam",
)

DEFAULT_NEGATIVE_INDUSTRY_KEYWORDS: tuple[str, ...] = (
    "bakery",
    "restaurant",
    "hotel",
    "catering",
    "salon",
    "plumbing",
    "real estate",
    "hospital",
    "clinic",
    "pharmacy",
    "furniture",
)

SETTINGS_KEY = "scoring_config"


@dataclass
class ScoringConfig:
    """Experimental rule-based rubric summing to 100 points by default."""

    weight_target_industry: int = 20
    weight_courses_admissions: int = 20
    weight_website: int = 10
    weight_public_contact: int = 15
    weight_enquiry_workflow: int = 15
    weight_workflow_opportunity: int = 20

    high_priority_threshold: int = 75
    medium_priority_threshold: int = 50
    low_priority_threshold: int = 30

    target_industry_keywords: list[str] = field(
        default_factory=lambda: list(DEFAULT_TARGET_INDUSTRY_KEYWORDS)
    )
    negative_industry_keywords: list[str] = field(
        default_factory=lambda: list(DEFAULT_NEGATIVE_INDUSTRY_KEYWORDS)
    )

    @property
    def max_total_score(self) -> int:
        return (
            self.weight_target_industry
            + self.weight_courses_admissions
            + self.weight_website
            + self.weight_public_contact
            + self.weight_enquiry_workflow
            + self.weight_workflow_opportunity
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> ScoringConfig:
        if not raw:
            return cls()
        defaults = cls()
        return cls(
            weight_target_industry=_clamp_int(raw.get("weight_target_industry", defaults.weight_target_industry), 0, 100),
            weight_courses_admissions=_clamp_int(raw.get("weight_courses_admissions", defaults.weight_courses_admissions), 0, 100),
            weight_website=_clamp_int(raw.get("weight_website", defaults.weight_website), 0, 100),
            weight_public_contact=_clamp_int(raw.get("weight_public_contact", defaults.weight_public_contact), 0, 100),
            weight_enquiry_workflow=_clamp_int(raw.get("weight_enquiry_workflow", defaults.weight_enquiry_workflow), 0, 100),
            weight_workflow_opportunity=_clamp_int(raw.get("weight_workflow_opportunity", defaults.weight_workflow_opportunity), 0, 100),
            high_priority_threshold=_clamp_int(raw.get("high_priority_threshold", defaults.high_priority_threshold), 0, 100),
            medium_priority_threshold=_clamp_int(raw.get("medium_priority_threshold", defaults.medium_priority_threshold), 0, 100),
            low_priority_threshold=_clamp_int(raw.get("low_priority_threshold", defaults.low_priority_threshold), 0, 100),
            target_industry_keywords=list(raw.get("target_industry_keywords") or defaults.target_industry_keywords),
            negative_industry_keywords=list(raw.get("negative_industry_keywords") or defaults.negative_industry_keywords),
        )


def _clamp_int(value: Any, low: int, high: int) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, v))


def load_scoring_config(repo: RadarRepository) -> ScoringConfig:
    return ScoringConfig.from_dict(repo.get_setting(SETTINGS_KEY))


def save_scoring_config(repo: RadarRepository, config: ScoringConfig) -> None:
    repo.set_setting(SETTINGS_KEY, config.to_dict())
