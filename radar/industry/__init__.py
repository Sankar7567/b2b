"""Industry profile system for configurable multi-industry B2B acquisition."""

from radar.industry.profiles import (
    DEFAULT_PROFILES,
    IndustryProfile,
    load_industry_profiles,
    profile_for_key,
)

__all__ = [
    "DEFAULT_PROFILES",
    "IndustryProfile",
    "load_industry_profiles",
    "profile_for_key",
]
