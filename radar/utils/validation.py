"""Validation helpers for emails, URLs, SSRF safety, and safe CSV exports."""

from __future__ import annotations

import ipaddress
import socket
from typing import Callable
from urllib.parse import urlsplit

from radar.utils.normalization import normalize_email, normalize_url

DANGEROUS_CSV_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

ResolverFn = Callable[[str, int], list[tuple]]


def is_valid_email(value: str | None) -> bool:
    return bool(normalize_email(value))


def is_valid_http_url(value: str | None) -> bool:
    return bool(normalize_url(value))


def _try_parse_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def is_global_ip(ip_str: str) -> bool:
    """Return True only if IP address is publicly routable (not private/loopback/etc.)."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    # In Python, IPv4-mapped IPv6 addresses need unwrapping.
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_global and not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_url(
    raw_url: str,
    resolver: ResolverFn | None = None,
    allow_unresolved_in_offline_test: bool = False,
) -> tuple[bool, str, str]:
    """Validate URL syntax, scheme, and resolved IP addresses against SSRF.

    Returns (is_ok, normalized_url, error_message).
    """
    normalized = normalize_url(raw_url)
    if not normalized:
        return False, "", "Invalid or unsupported URL (only public http/https URLs are allowed)."

    parts = urlsplit(normalized)
    host = (parts.hostname or "").lower().rstrip(".")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False, "", f"Blocked local hostname: {host}"

    # Reject literal non-global IP addresses before DNS lookup.
    parsed_ip = _try_parse_ip(host)
    if parsed_ip is not None:
        if not is_global_ip(str(parsed_ip)):
            return False, "", f"Blocked non-public IP address: {host}"
        return True, normalized, ""

    port = parts.port or (443 if parts.scheme == "https" else 80)
    resolve = resolver or (lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM))
    try:
        infos = resolve(host, port)
    except OSError as exc:
        if allow_unresolved_in_offline_test:
            return True, normalized, ""
        return False, "", f"Could not resolve hostname '{host}': {exc}"

    if not infos:
        return False, "", f"Hostname '{host}' did not resolve to any IP address."

    for info in infos:
        sockaddr = info[4]
        ip_str = sockaddr[0]
        if not is_global_ip(ip_str):
            return False, "", f"Blocked non-public resolved IP ({ip_str}) for host '{host}'."

    return True, normalized, ""


def sanitize_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(DANGEROUS_CSV_PREFIXES):
        return "'" + text
    return text


def is_safe_header_value(value: str) -> bool:
    """Ensure email subjects/headers cannot carry CRLF injection."""
    return "\r" not in value and "\n" not in value and "\x00" not in value
