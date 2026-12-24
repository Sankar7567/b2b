"""Normalization helpers for timestamps, URLs, domains, emails, phones, and names."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

_WHITESPACE_RE = re.compile(r"\s+")
_NON_ALNUM_SPACE_RE = re.compile(r"[^a-z0-9\s]+")
_BUSINESS_SUFFIX_RE = re.compile(
    r"\b(pvt\.?|private|ltd\.?|limited|llp|inc\.?|co\.?|the)\b", re.IGNORECASE
)
_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def utc_now_iso() -> str:
    """Return current UTC timestamp in canonical ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", " ").strip()
    return _WHITESPACE_RE.sub(" ", text)


def normalize_email(raw: str | None) -> str:
    """Normalize an email address to lowercase trimmed form, or '' if invalid."""
    if not raw:
        return ""
    cleaned = str(raw).strip()
    if any(ch in cleaned for ch in ("\r", "\n", "\x00", " ", "\t")):
        return ""
    lowered = cleaned.lower()
    if lowered.startswith("mailto:"):
        lowered = lowered[7:].split("?", 1)[0].strip()
    if len(lowered) > 254 or not _EMAIL_RE.match(lowered):
        return ""
    local, domain = lowered.rsplit("@", 1)
    if not local or len(local) > 64 or ".." in lowered:
        return ""
    if not _is_valid_hostname(domain):
        return ""
    return lowered


def _is_valid_hostname(host: str) -> bool:
    host = host.strip().lower().rstrip(".")
    if not host or len(host) > 253 or "." not in host:
        return False
    labels = host.split(".")
    if any(not _DOMAIN_LABEL_RE.match(label) for label in labels):
        return False
    if labels[-1].isdigit():
        return False
    return True


def normalize_url(raw: str | None) -> str:
    """Normalize an HTTP(S) URL. Returns '' if empty or malformed/unsupported scheme."""
    if not raw:
        return ""
    text = str(raw).strip()
    if not text or any(ch in text for ch in ("\r", "\n", "\t", "\x00", " ")):
        return ""

    if "://" in text:
        scheme_candidate = text.split("://", 1)[0].lower()
        if scheme_candidate not in ("http", "https"):
            return ""
        candidate = text
    elif ":" in text.split("/", 1)[0]:
        # Reject schemes like javascript:, mailto:, data:, file:, ftp:
        prefix = text.split(":", 1)[0].lower()
        if prefix.isalpha():
            return ""
        candidate = f"https://{text}"
    else:
        candidate = f"https://{text}"

    try:
        parts = urlsplit(candidate)
    except ValueError:
        return ""

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    if parts.username or parts.password:
        return ""

    hostname = (parts.hostname or "").lower().rstrip(".")
    if not _is_valid_hostname(hostname):
        return ""

    port = None
    try:
        port = parts.port
    except ValueError:
        return ""

    netloc = hostname
    if port is not None and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        netloc = f"{hostname}:{port}"

    path = parts.path or ""
    if path == "/":
        path = ""
    elif len(path) > 1:
        path = path.rstrip("/")

    return urlunsplit((scheme, netloc, path, parts.query, ""))


def extract_domain(raw_url_or_domain: str | None) -> str:
    """Extract normalized domain (lowercased, no leading www., no port/path)."""
    if not raw_url_or_domain:
        return ""
    normalized = normalize_url(raw_url_or_domain)
    if not normalized:
        return ""
    hostname = (urlsplit(normalized).hostname or "").lower().rstrip(".")
    if hostname.startswith("www."):
        hostname = hostname[4:]
    return hostname


def normalize_phone(raw: str | None) -> str:
    """Normalize phone strings conservatively, preserving leading '+' and digits."""
    if not raw:
        return ""
    text = clean_text(raw)
    if not text:
        return ""
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if len(digits) < 7 or len(digits) > 15:
        return ""
    return f"+{digits}" if has_plus else digits


def normalize_business_name(raw: str | None) -> str:
    """Canonical lowercase representation for duplicate comparison."""
    text = clean_text(raw).lower()
    if not text:
        return ""
    text = text.replace("&", " and ")
    text = _NON_ALNUM_SPACE_RE.sub(" ", text)
    text = _BUSINESS_SUFFIX_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def normalize_location(city: str | None = "", state: str | None = "") -> str:
    parts = [
        _WHITESPACE_RE.sub(" ", _NON_ALNUM_SPACE_RE.sub(" ", clean_text(p).lower())).strip()
        for p in (city, state)
        if clean_text(p)
    ]
    return "|".join(parts)
