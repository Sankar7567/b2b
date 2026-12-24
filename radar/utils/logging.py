"""Structured logging with automatic secret redaction."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

_SECRET_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"(api[_-]?key[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+", re.IGNORECASE),
    re.compile(r"(access[_-]?token[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+", re.IGNORECASE),
    re.compile(r"(client[_-]?secret[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+", re.IGNORECASE),
    re.compile(r"(sk-[A-Za-z0-9_\-]{12,})"),
]


class SecretRedactionFilter(logging.Filter):
    """Scrub API keys, tokens, and explicit secret values from log records."""

    def __init__(self, explicit_secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._explicit_secrets = [s for s in explicit_secrets if s and len(s) >= 6]

    def _redact(self, text: str) -> str:
        result = text
        for secret in self._explicit_secrets:
            if secret in result:
                result = result.replace(secret, "[REDACTED]")
        for pattern in _SECRET_PATTERNS:
            if pattern.groups >= 1 and pattern.pattern.startswith("(") and "sk-" not in pattern.pattern:
                result = pattern.sub(r"\1[REDACTED]", result)
            else:
                result = pattern.sub("[REDACTED]", result)
        return result

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = self._redact(rendered)
            record.msg = redacted
            record.args = ()
        except (TypeError, ValueError):
            record.msg = self._redact(str(record.msg))
            record.args = ()
        if record.exc_text:
            record.exc_text = self._redact(record.exc_text)
        return True


class JsonLineFormatter(logging.Formatter):
    """Emit compact structured JSON log lines."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(
    log_dir: Path | None = None,
    level: str = "INFO",
    explicit_secrets: Iterable[str] = (),
) -> logging.Logger:
    """Configure the root `radar` logger with redaction and optional file output."""
    logger = logging.getLogger("radar")
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    # Avoid duplicate handlers across Streamlit reruns.
    logger.handlers.clear()
    redactor = SecretRedactionFilter(explicit_secrets=explicit_secrets)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(numeric_level)
    stream_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    stream_handler.addFilter(redactor)
    logger.addHandler(stream_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "radar.jsonl", encoding="utf-8")
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(JsonLineFormatter())
        file_handler.addFilter(redactor)
        logger.addHandler(file_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    if name.startswith("radar"):
        return logging.getLogger(name)
    return logging.getLogger(f"radar.{name}")
