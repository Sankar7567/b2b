"""Personalised outreach generation, validation, approval, export, and safe sending."""

from radar.outreach.composer import (
    approve_draft,
    edit_draft,
    export_draft_to_eml,
    generate_and_store_draft,
    generate_outreach_variants,
    reject_draft,
    send_approved_message,
)
from radar.outreach.templates import GeneratedDraft, OutreachPackage
from radar.outreach.validator import ValidationReport, validate_outreach_message

__all__ = [
    "GeneratedDraft",
    "OutreachPackage",
    "ValidationReport",
    "approve_draft",
    "edit_draft",
    "export_draft_to_eml",
    "generate_and_store_draft",
    "generate_outreach_variants",
    "reject_draft",
    "send_approved_message",
    "validate_outreach_message",
]
