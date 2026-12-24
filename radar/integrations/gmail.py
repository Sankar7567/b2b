"""Optional official Gmail API OAuth provider with lazy imports and safe fallbacks."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from radar.config import GmailConfig
from radar.integrations.email_base import (
    EmailDraftResult,
    EmailProvider,
    EmailSendResult,
    build_mime_message,
)
from radar.utils.logging import get_logger

logger = get_logger("integrations.gmail")

# Conservative Gmail scopes: draft creation & sending only (no full mailbox read/delete).
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.compose",
]


def is_gmail_sdk_installed() -> bool:
    try:
        import googleapiclient.discovery  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        return True
    except ImportError:
        return False


class GmailEmailProvider(EmailProvider):
    """Official Gmail API integration using OAuth 2.0 installed-app credentials.

    No tokens or client secrets are hardcoded. Google SDK packages are imported
    lazily so RADAR runs normally without them installed.
    """

    def __init__(
        self,
        config: GmailConfig,
        *,
        service: Any | None = None,
    ) -> None:
        self._config = config
        self._service = service

    @property
    def provider_name(self) -> str:
        return "gmail"

    @property
    def is_configured(self) -> bool:
        if self._service is not None:
            return True
        return self._config.is_configured and is_gmail_sdk_installed()

    @property
    def can_send(self) -> bool:
        return self.is_configured

    def status_message(self) -> str:
        if self._service is not None:
            return "Connected (injected service)."
        if not is_gmail_sdk_installed():
            return (
                "Optional Gmail packages not installed. Run: "
                "pip install -r requirements-gmail.txt"
            )
        if not self._config.credentials_path:
            return "GMAIL_CREDENTIALS_PATH not set. Running in local draft export mode."
        cred_path = Path(self._config.credentials_path).expanduser()
        if not cred_path.exists():
            return f"Gmail credentials file not found at {cred_path}."
        if not self._config.token_path.exists():
            return "Credentials found, OAuth authorization required (token file not created yet)."
        return "Gmail OAuth credentials and token file present."

    def _get_service(self, *, interactive_auth: bool = False) -> Any:
        if self._service is not None:
            return self._service
        if not is_gmail_sdk_installed():
            raise RuntimeError(
                "Gmail SDK is not installed. Run `pip install -r requirements-gmail.txt`."
            )
        cred_path = Path(self._config.credentials_path).expanduser()
        if not self._config.credentials_path or not cred_path.exists():
            raise RuntimeError(
                "Gmail OAuth credentials JSON is not configured. Set GMAIL_CREDENTIALS_PATH in .env."
            )

        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        token_path = self._config.token_path
        creds = None
        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), GMAIL_SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            elif interactive_auth:
                flow = InstalledAppFlow.from_client_secrets_file(str(cred_path), GMAIL_SCOPES)
                creds = flow.run_local_server(port=0)
            else:
                raise RuntimeError(
                    "Gmail OAuth token missing or expired. Click 'Authorize Gmail' in Settings first."
                )
            token_path.parent.mkdir(parents=True, exist_ok=True)
            token_path.write_text(creds.to_json(), encoding="utf-8")
            try:
                token_path.chmod(0o600)
            except OSError as exc:
                logger.warning("Could not set 0600 permissions on Gmail token file: %s", exc)

        self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    def authorize_interactive(self) -> tuple[bool, str]:
        """Run local loopback OAuth consent flow once when explicitly triggered by user."""
        try:
            self._get_service(interactive_auth=True)
            return True, "Gmail OAuth authorization succeeded."
        except Exception as exc:
            logger.warning("Gmail OAuth authorization failed: %s", type(exc).__name__)
            return False, f"Gmail OAuth failed: {exc}"

    def _encode_message(
        self,
        *,
        sender_email: str,
        sender_name: str,
        recipient_email: str,
        subject: str,
        body: str,
    ) -> str:
        effective_sender = self._config.sender_address or sender_email
        mime = build_mime_message(
            sender_email=effective_sender,
            sender_name=sender_name,
            recipient_email=recipient_email,
            subject=subject,
            body=body,
        )
        return base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")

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
            raw = self._encode_message(
                sender_email=sender_email,
                sender_name=sender_name,
                recipient_email=recipient_email,
                subject=subject,
                body=body,
            )
            service = self._get_service(interactive_auth=False)
            resp = (
                service.users()
                .drafts()
                .create(userId="me", body={"message": {"raw": raw}})
                .execute()
            )
            draft_id = str(resp.get("id") or "")
            return EmailDraftResult(ok=True, provider=self.provider_name, draft_id=draft_id)
        except Exception as exc:
            logger.warning("Gmail create_draft failed: %s", type(exc).__name__)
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
        try:
            raw = self._encode_message(
                sender_email=sender_email,
                sender_name=sender_name,
                recipient_email=recipient_email,
                subject=subject,
                body=body,
            )
            service = self._get_service(interactive_auth=False)
            resp = (
                service.users()
                .messages()
                .send(userId="me", body={"raw": raw})
                .execute()
            )
            msg_id = str(resp.get("id") or "")
            if not msg_id:
                return EmailSendResult(
                    ok=False,
                    provider=self.provider_name,
                    error="Gmail API response did not return a message ID.",
                )
            return EmailSendResult(ok=True, provider=self.provider_name, message_id=msg_id)
        except Exception as exc:
            logger.warning("Gmail send_message failed: %s", type(exc).__name__)
            return EmailSendResult(ok=False, provider=self.provider_name, error=str(exc))
