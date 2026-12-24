"""Validation rules protecting honesty, sender identity, and compliance before send."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from radar.crm.suppression import check_suppression
from radar.database.repository import RadarRepository
from radar.models import SenderProfile
from radar.utils.validation import is_safe_header_value, is_valid_email

_PLACEHOLDER_RE = re.compile(
    r"\[(?:your name|business name|institute name|recipient|insert|todo|placeholder|city|name)[^\]]*\]"
    r"|\{[a-z_]+\}",
    re.IGNORECASE,
)

_FABRICATED_RELATIONSHIP_PHRASES = (
    "as we discussed",
    "following up on our call",
    "per our conversation",
    "great meeting you",
    "nice speaking with you",
    "our mutual friend",
    "we met at",
    "as promised on our call",
)

_FABRICATED_PROOF_PHRASES = (
    "guaranteed results",
    "100% increase",
    "double your revenue",
    "triple your admissions",
    "3x revenue",
    "helped dozens of",
    "our clients routinely",
    "proven to double",
    "case study shows",
)

_URGENCY_PHRASES = (
    "act now",
    "last chance",
    "expires today",
    "offer ends tonight",
    "urgent offer",
    "limited time only",
)

_GENERIC_AI_PHRASES = (
    "i hope this email finds you well",
    "hope this finds you well",
    "game-changer",
    "game changer",
    "revolutionize",
    "cutting-edge",
    "unlock your potential",
    "synergy",
    "supercharge",
)


@dataclass
class ValidationReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_outreach_message(
    *,
    recipient_email: str,
    subject: str,
    body: str,
    sender: SenderProfile | None = None,
    repo: RadarRepository | None = None,
    lead_domain: str = "",
) -> ValidationReport:
    """Validate recipient, honesty, sender identity, placeholders, and suppression."""
    errors: list[str] = []
    warnings: list[str] = []

    rec = (recipient_email or "").strip()
    subj = (subject or "").strip()
    txt = (body or "").strip()

    if not rec:
        errors.append("Recipient email address is required.")
    elif not is_valid_email(rec):
        errors.append(f"Recipient email address is invalid: '{rec}'.")

    if not subj:
        errors.append("Email subject is required.")
    elif not is_safe_header_value(subj):
        errors.append("Email subject must not contain newline characters.")
    elif len(subj) > 150:
        warnings.append("Subject line exceeds 150 characters; consider shortening.")

    if not txt:
        errors.append("Email body is required.")
    elif len(txt) < 40:
        warnings.append("Email body is very short; verify it includes context and identity.")
    elif len(txt) > 2500:
        warnings.append("Email body is long for an initial outreach email (>2500 chars).")

    if _PLACEHOLDER_RE.search(subj) or _PLACEHOLDER_RE.search(txt):
        errors.append("Draft still contains unreplaced placeholder tokens (e.g. [Your Name]).")

    if sender is not None:
        if not sender.has_required_identity():
            errors.append("Sender name and sender email must be configured in Settings before approval/sending.")
        else:
            if sender.sender_name.strip().lower() not in txt.lower():
                warnings.append("Sender name does not appear in the message body/signature.")
            if sender.sender_email.strip().lower() not in txt.lower():
                warnings.append("Sender contact email does not appear in the message signature.")

    low = f"{subj}\n{txt}".lower()
    for phrase in _FABRICATED_RELATIONSHIP_PHRASES:
        if phrase in low:
            errors.append(f"Flagged potential fabricated relationship/prior-contact phrase: '{phrase}'.")

    for phrase in _FABRICATED_PROOF_PHRASES:
        if phrase in low:
            warnings.append(f"Flagged potentially exaggerated/unverified claim: '{phrase}'.")

    for phrase in _URGENCY_PHRASES:
        if phrase in low:
            warnings.append(f"Flagged manipulative urgency phrase: '{phrase}'.")

    for phrase in _GENERIC_AI_PHRASES:
        if phrase in low:
            warnings.append(f"Flagged generic/AI-sounding phrasing: '{phrase}'.")

    if not any(k in low for k in ("no thanks", "unsubscribe", "opt out", "not follow up", "don't follow up", "do not contact")):
        warnings.append("Consider including a plain-text opt-out line (e.g. reply 'no thanks' to stop follow-ups).")

    if repo is not None and (rec or lead_domain):
        sup = check_suppression(repo, email=rec, domain=lead_domain)
        if sup.suppressed:
            errors.append(
                f"Recipient is suppressed ({sup.matched_on}: {sup.matched_value} — {sup.reason})."
            )

    return ValidationReport(ok=len(errors) == 0, errors=errors, warnings=warnings)
