"""Real-database-only overview metrics and funnel analytics."""

from __future__ import annotations

from typing import Any

from radar.database.repository import RadarRepository
from radar.models import LifecycleStatus, OutreachStatus

_QUALIFIED_PLUS = frozenset(
    {
        LifecycleStatus.QUALIFIED.value,
        LifecycleStatus.DRAFT_READY.value,
        LifecycleStatus.APPROVED.value,
        LifecycleStatus.CONTACTED.value,
        LifecycleStatus.REPLIED.value,
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
    }
)

_CONTACTED_PLUS = frozenset(
    {
        LifecycleStatus.CONTACTED.value,
        LifecycleStatus.REPLIED.value,
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
        LifecycleStatus.LOST.value,
    }
)

_REPLIED_PLUS = frozenset(
    {
        LifecycleStatus.REPLIED.value,
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
    }
)

_INTERESTED_PLUS = frozenset(
    {
        LifecycleStatus.INTERESTED.value,
        LifecycleStatus.DEMO_SCHEDULED.value,
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
    }
)

_PROPOSAL_PLUS = frozenset(
    {
        LifecycleStatus.PROPOSAL_SENT.value,
        LifecycleStatus.NEGOTIATING.value,
        LifecycleStatus.WON.value,
    }
)


def compute_overview_metrics(
    repo: RadarRepository, *, include_demo: bool = False
) -> dict[str, Any]:
    """Return actual database counts for Overview KPIs and sales funnel."""
    lifecycle_counts = repo.count_leads_by_lifecycle(include_demo=include_demo)
    outreach_counts = repo.count_outreach_by_status(include_demo=include_demo)
    qual_counts = repo.count_leads_by_qualification(include_demo=include_demo)

    total_leads = sum(lifecycle_counts.values())
    qualified_leads = sum(cnt for st, cnt in lifecycle_counts.items() if st in _QUALIFIED_PLUS)
    contacted_leads = sum(cnt for st, cnt in lifecycle_counts.items() if st in _CONTACTED_PLUS)
    replies_received = sum(cnt for st, cnt in lifecycle_counts.items() if st in _REPLIED_PLUS)
    interested_prospects = sum(cnt for st, cnt in lifecycle_counts.items() if st in _INTERESTED_PLUS)
    proposals_sent = sum(cnt for st, cnt in lifecycle_counts.items() if st in _PROPOSAL_PLUS)
    paying_customers = lifecycle_counts.get(LifecycleStatus.WON.value, 0)

    drafts_prepared = sum(
        outreach_counts.get(s, 0)
        for s in (
            OutreachStatus.DRAFT.value,
            OutreachStatus.APPROVED.value,
            OutreachStatus.GMAIL_DRAFT_CREATED.value,
            OutreachStatus.SENT.value,
        )
    )
    approved_messages = (
        outreach_counts.get(OutreachStatus.APPROVED.value, 0)
        + outreach_counts.get(OutreachStatus.GMAIL_DRAFT_CREATED.value, 0)
    )
    messages_sent = outreach_counts.get(OutreachStatus.SENT.value, 0)

    funnel = [
        {"stage": "Discovered", "count": total_leads},
        {"stage": "Qualified", "count": qualified_leads},
        {"stage": "Drafts Prepared", "count": drafts_prepared},
        {"stage": "Contacted", "count": contacted_leads},
        {"stage": "Replied", "count": replies_received},
        {"stage": "Interested", "count": interested_prospects},
        {"stage": "Proposals Sent", "count": proposals_sent},
        {"stage": "Paying Customers", "count": paying_customers},
    ]

    def _pct(num: int, den: int) -> float:
        return round((num / den) * 100.0, 1) if den > 0 else 0.0

    return {
        "total_leads": total_leads,
        "qualified_leads": qualified_leads,
        "drafts_prepared": drafts_prepared,
        "approved_messages": approved_messages,
        "messages_sent": messages_sent,
        "replies_received": replies_received,
        "interested_prospects": interested_prospects,
        "proposals_sent": proposals_sent,
        "paying_customers": paying_customers,
        "qualification_rate_pct": _pct(qualified_leads, total_leads),
        "reply_rate_pct": _pct(replies_received, contacted_leads),
        "proposal_rate_pct": _pct(proposals_sent, replies_received),
        "win_rate_pct": _pct(paying_customers, proposals_sent),
        "funnel": funnel,
        "lifecycle_counts": lifecycle_counts,
        "qualification_counts": qual_counts,
        "outreach_counts": outreach_counts,
        "demo_lead_count": repo.count_demo_leads(),
        "campaigns": repo.campaign_performance(include_demo=include_demo),
        "sources": repo.source_performance(include_demo=include_demo),
    }
