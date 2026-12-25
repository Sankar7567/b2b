"""Personalised outreach generation, validation, approval, export, and safe sending."""

from radar.outreach.campaigns import (
    VERIFIED_EMAIL_STATUSES,
    CampaignLaunchReport,
    CampaignPrepSummary,
    approve_campaign_recipient_message,
    check_lead_campaign_eligibility,
    classify_lead_scope,
    get_campaign_eligible_leads,
    get_manual_review_leads,
    launch_email_campaign,
    mark_prospect_outcome,
    prepare_email_campaign,
    record_message_bounce,
)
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
    "CampaignLaunchReport",
    "CampaignPrepSummary",
    "GeneratedDraft",
    "OutreachPackage",
    "VERIFIED_EMAIL_STATUSES",
    "ValidationReport",
    "approve_campaign_recipient_message",
    "approve_draft",
    "check_lead_campaign_eligibility",
    "classify_lead_scope",
    "edit_draft",
    "export_draft_to_eml",
    "generate_and_store_draft",
    "generate_outreach_variants",
    "get_campaign_eligible_leads",
    "get_manual_review_leads",
    "launch_email_campaign",
    "mark_prospect_outcome",
    "prepare_email_campaign",
    "record_message_bounce",
    "reject_draft",
    "send_approved_message",
    "validate_outreach_message",
]
