"""Email provider abstraction and safe local `.eml` draft fallback."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
import re

from radar.utils.normalization import utc_now_iso
from radar.utils.validation import is_safe_header_value, is_valid_email


@dataclass
class EmailDraftResult:
    ok: bool
    provider: str
    draft_id: str = ""
    file_path: str = ""
    error: str = ""


@dataclass
class EmailSendResult:
    ok: bool
    provider: str
    message_id: str = ""
    error: str = ""


def build_mime_message(
    *,
    sender_email: str,
    sender_name: str = "",
    recipient_email: str,
    subject: str,
    body: str,
    mark_unsent: bool = False,
) -> EmailMessage:
    """Construct a safe plain-text RFC 5322 EmailMessage with header-injection guards."""
    if not is_valid_email(recipient_email):
        raise ValueError(f"Invalid recipient email address: '{recipient_email}'.")
    if not is_safe_header_value(subject):
        raise ValueError("Subject contains illegal newline characters.")
    if sender_name and not is_safe_header_value(sender_name):
        raise ValueError("Sender name contains illegal newline characters.")

    msg = EmailMessage()
    if sender_email and is_valid_email(sender_email):
        msg["From"] = f"{sender_name} <{sender_email}>" if sender_name else sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    if mark_unsent:
        msg["X-Unsent"] = "1"
    msg.set_content(body, subtype="plain", charset="utf-8")
    return msg


class EmailProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Short identifier for this email provider."""

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        """True if this provider can communicate with an external email account."""

    @property
    @abstractmethod
    def can_send(self) -> bool:
        """True if this provider supports sending approved emails directly."""

    @abstractmethod
    def create_draft(
        self,
        *,
        sender_email: str,
        sender_name: str,
        recipient_email: str,
        subject: str,
        body: str,
        lead_slug: str = "lead",
    ) -> EmailDraftResult:
        """Create a draft in the provider (or locally for export)."""

    @abstractmethod
    def send_message(
        self,
        *,
        sender_email: str,
        sender_name: str,
        recipient_email: str,
        subject: str,
        body: str,
        draft_id: str = "",
    ) -> EmailSendResult:
        """Send an approved individual email message."""


class LocalExportEmailProvider(EmailProvider):
    """Graceful fallback when Gmail OAuth is unconfigured.

    Writes `.eml` unsent draft files locally so the developer can review and send
    them from any email client without needing API credentials.
    """

    def __init__(self, export_dir: Path | str) -> None:
        self.export_dir = Path(export_dir).expanduser()

    @property
    def provider_name(self) -> str:
        return "local_export"

    @property
    def is_configured(self) -> bool:
        return True

    @property
    def can_send(self) -> bool:
        return False

    def create_draft(
        self,
        *,
        sender_email: str,
        sender_name: str,
        recipient_email: str,
        subject: str,
        body: str,
        lead_slug: str = "lead",
    ) -> EmailDraftResult:
        try:
            mime = build_mime_message(
                sender_email=sender_email,
                sender_name=sender_name,
                recipient_email=recipient_email,
                subject=subject,
                body=body,
                mark_unsent=True,
            )
            self.export_dir.mkdir(parents=True, exist_ok=True)
            safe_slug = re.sub(r"[^a-z0-9]+", "-", lead_slug.lower()).strip("-")[:40] or "lead"
            stamp = utc_now_iso().replace(":", "").replace("-", "")
            path = self.export_dir / f"draft_{safe_slug}_{stamp}.eml"
            path.write_bytes(mime.as_bytes())
            return EmailDraftResult(
                ok=True,
                provider=self.provider_name,
                draft_id=path.name,
                file_path=str(path),
            )
        except (ValueError, OSError) as exc:
            return EmailDraftResult(ok=False, provider=self.provider_name, error=str(exc))

    def send_message(
        self,
        *,
        sender_email: str,
        sender_name: str,
        recipient_email: str,
        subject: str,
        body: str,
        draft_id: str = "",
    ) -> EmailSendResult:
        return EmailSendResult(
            ok=False,
            provider=self.provider_name,
            error=(
                "Gmail OAuth is not configured. Exported local drafts can be opened and "
                "sent manually from your email client."
            ),
        )
