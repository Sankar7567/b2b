"""Shared runtime context passed to dashboard pages."""

from __future__ import annotations

from dataclasses import dataclass

from radar.config import AppConfig, load_config
from radar.database.connection import Database
from radar.database.repository import RadarRepository
from radar.integrations.gmail import GmailEmailProvider
from radar.integrations.llm_base import LLMProvider, build_llm_provider
from radar.models import SenderProfile
from radar.outreach.composer import load_sender_profile
from radar.utils.logging import configure_logging


@dataclass
class AppContext:
    config: AppConfig
    db: Database
    repo: RadarRepository
    llm_provider: LLMProvider
    gmail_provider: GmailEmailProvider

    @property
    def sender_profile(self) -> SenderProfile:
        defaults = SenderProfile(
            sender_name=self.config.sender_defaults.sender_name,
            sender_email=self.config.sender_defaults.sender_email,
            sender_phone=self.config.sender_defaults.sender_phone,
            business_name=self.config.sender_defaults.business_name,
            positioning=self.config.sender_defaults.positioning,
            sender_location=self.config.sender_defaults.sender_location,
            default_industry=self.config.sender_defaults.default_industry,
            default_country=self.config.sender_defaults.default_country,
            target_location=self.config.sender_defaults.target_location,
        )
        return load_sender_profile(self.repo, defaults=defaults)


def build_context() -> AppContext:
    config = load_config()
    config.ensure_directories()
    configure_logging(
        log_dir=config.log_dir,
        level=config.log_level,
        explicit_secrets=config.secret_values(),
    )
    db = Database(config.db_path)
    db.initialize()
    repo = RadarRepository(db)
    llm_provider = build_llm_provider(config.llm)
    gmail_provider = GmailEmailProvider(config.gmail)
    return AppContext(
        config=config,
        db=db,
        repo=repo,
        llm_provider=llm_provider,
        gmail_provider=gmail_provider,
    )
