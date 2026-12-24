"""Application configuration loaded from environment variables and defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)


def _get_int(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        return default
    if val < minimum:
        return minimum
    if maximum is not None and val > maximum:
        return maximum
    return val


def _get_float(
    name: str, default: float, minimum: float = 0.0, maximum: float | None = None
) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    if val < minimum:
        return minimum
    if maximum is not None and val > maximum:
        return maximum
    return val


def _resolve_path(raw: str, default_rel: str) -> Path:
    value = raw.strip() or default_rel
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


@dataclass(frozen=True)
class ResearchConfig:
    user_agent: str = (
        "RADAR-ResearchBot/0.1 (local business research; contact via configured sender email)"
    )
    request_timeout_seconds: int = 12
    max_page_bytes: int = 524_288
    max_pages_per_site: int = 5
    request_delay_seconds: float = 1.5
    cache_ttl_hours: int = 168
    max_redirects: int = 5
    max_retries: int = 2
    max_crawl_delay_seconds: float = 10.0


@dataclass(frozen=True)
class LLMConfig:
    provider: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_seconds: int = 25

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url.strip() and self.api_key.strip() and self.model.strip())

    def public_summary(self) -> dict[str, object]:
        """Return non-secret status information safe for UI display and logging."""
        return {
            "configured": self.is_configured,
            "provider": self.provider or ("openai_compatible" if self.is_configured else "none"),
            "base_url": self.base_url or "",
            "model": self.model or "",
            "api_key_set": bool(self.api_key.strip()),
            "timeout_seconds": self.timeout_seconds,
        }


@dataclass(frozen=True)
class GmailConfig:
    credentials_path: str = ""
    token_path: Path = field(default_factory=lambda: PROJECT_ROOT / "data" / "gmail_token.json")
    sender_address: str = ""

    @property
    def is_configured(self) -> bool:
        return bool(self.credentials_path.strip() and Path(self.credentials_path).expanduser().exists())

    def public_summary(self) -> dict[str, object]:
        cred_exists = bool(
            self.credentials_path.strip() and Path(self.credentials_path).expanduser().exists()
        )
        token_exists = self.token_path.exists()
        return {
            "credentials_path_set": bool(self.credentials_path.strip()),
            "credentials_file_exists": cred_exists,
            "token_file_exists": token_exists,
            "sender_address": self.sender_address,
            "configured": cred_exists,
        }


@dataclass(frozen=True)
class SenderDefaults:
    sender_name: str = ""
    sender_email: str = ""
    sender_phone: str = ""
    business_name: str = ""
    positioning: str = (
        "Independent software developer building practical software automation "
        "and business management systems for training institutes."
    )
    sender_location: str = "India"
    default_industry: str = "Coaching & Training Institute"
    default_country: str = "India"
    target_location: str = "India"


@dataclass(frozen=True)
class AppConfig:
    project_root: Path
    db_path: Path
    log_dir: Path
    log_level: str
    export_dir: Path
    research: ResearchConfig
    llm: LLMConfig
    gmail: GmailConfig
    sender_defaults: SenderDefaults

    def ensure_directories(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.gmail.token_path.parent.mkdir(parents=True, exist_ok=True)

    def secret_values(self) -> list[str]:
        secrets: list[str] = []
        if self.llm.api_key:
            secrets.append(self.llm.api_key)
        return secrets


def load_config(db_path_override: Path | str | None = None) -> AppConfig:
    """Load application configuration from environment variables (and .env if present)."""
    _load_env()

    db_path = (
        Path(db_path_override).expanduser().resolve()
        if db_path_override is not None
        else _resolve_path(os.getenv("RADAR_DB_PATH", ""), "data/radar.db")
    )
    log_dir = _resolve_path(os.getenv("RADAR_LOG_DIR", ""), "logs")
    export_dir = _resolve_path(os.getenv("RADAR_EXPORT_DIR", ""), "data/exports")
    gmail_token_path = _resolve_path(os.getenv("GMAIL_TOKEN_PATH", ""), "data/gmail_token.json")

    research = ResearchConfig(
        user_agent=os.getenv("RADAR_USER_AGENT", "").strip()
        or ResearchConfig.user_agent,
        request_timeout_seconds=_get_int("RADAR_REQUEST_TIMEOUT_SECONDS", 12, 2, 60),
        max_page_bytes=_get_int("RADAR_MAX_PAGE_BYTES", 524_288, 1024, 5_242_880),
        max_pages_per_site=_get_int("RADAR_MAX_PAGES_PER_SITE", 5, 1, 15),
        request_delay_seconds=_get_float("RADAR_REQUEST_DELAY_SECONDS", 1.5, 0.0, 30.0),
        cache_ttl_hours=_get_int("RADAR_CACHE_TTL_HOURS", 168, 0, 24 * 365),
        max_redirects=_get_int("RADAR_MAX_REDIRECTS", 5, 0, 10),
    )

    llm = LLMConfig(
        provider=os.getenv("LLM_PROVIDER", "").strip(),
        base_url=os.getenv("LLM_BASE_URL", "").strip(),
        api_key=os.getenv("LLM_API_KEY", "").strip(),
        model=os.getenv("LLM_MODEL", "").strip(),
        timeout_seconds=_get_int("LLM_TIMEOUT_SECONDS", 25, 5, 120),
    )

    gmail_creds = os.getenv("GMAIL_CREDENTIALS_PATH", "").strip()
    gmail = GmailConfig(
        credentials_path=str(Path(gmail_creds).expanduser()) if gmail_creds else "",
        token_path=gmail_token_path,
        sender_address=os.getenv("GMAIL_SENDER_ADDRESS", "").strip(),
    )

    sender_defaults = SenderDefaults(
        sender_name=os.getenv("RADAR_SENDER_NAME", "").strip(),
        sender_email=os.getenv("RADAR_SENDER_EMAIL", "").strip(),
        sender_phone=os.getenv("RADAR_SENDER_PHONE", "").strip(),
        business_name=os.getenv("RADAR_BUSINESS_NAME", "").strip(),
        positioning=os.getenv("RADAR_SENDER_POSITIONING", "").strip()
        or SenderDefaults.positioning,
        sender_location=os.getenv("RADAR_SENDER_LOCATION", "").strip() or "India",
        default_industry=os.getenv("RADAR_DEFAULT_INDUSTRY", "").strip()
        or "Coaching & Training Institute",
        default_country=os.getenv("RADAR_DEFAULT_COUNTRY", "").strip() or "India",
        target_location=os.getenv("RADAR_TARGET_LOCATION", "").strip() or "India",
    )

    return AppConfig(
        project_root=PROJECT_ROOT,
        db_path=db_path,
        log_dir=log_dir,
        log_level=(os.getenv("RADAR_LOG_LEVEL", "INFO").strip().upper() or "INFO"),
        export_dir=export_dir,
        research=research,
        llm=llm,
        gmail=gmail,
        sender_defaults=sender_defaults,
    )
