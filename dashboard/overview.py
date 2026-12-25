"""Overview dashboard: real-DB KPIs, funnel analytics, campaign & source performance."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import (
    BASELINE,
    GRIDLINE,
    SERIES_BLUE,
    SURFACE,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    page_header,
    render_kpi_card,
)
from radar.crm.analytics import compute_overview_metrics


def _horizontal_bar_chart(df: pd.DataFrame, *, y_col: str, x_col: str, y_title: str, x_title: str) -> alt.Chart:
    """Single-series horizontal bar chart adhering to dataviz mark specs."""
    base = (
        alt.Chart(df)
        .encode(
            y=alt.Y(
                f"{y_col}:N",
                sort=None,
                title=y_title,
                axis=alt.Axis(
                    labelColor=TEXT_PRIMARY,
                    titleColor=TEXT_SECONDARY,
                    domainColor=BASELINE,
                    tickColor=BASELINE,
                    labelLimit=180,
                ),
            ),
            x=alt.X(
                f"{x_col}:Q",
                title=x_title,
                axis=alt.Axis(
                    labelColor=TEXT_SECONDARY,
                    titleColor=TEXT_SECONDARY,
                    grid=True,
                    gridColor=GRIDLINE,
                    gridDash=[],
                    domainColor=BASELINE,
                    tickColor=BASELINE,
                    tickMinStep=1,
                    format="d",
                ),
            ),
            tooltip=[
                alt.Tooltip(f"{y_col}:N", title=y_title),
                alt.Tooltip(f"{x_col}:Q", title=x_title, format=",.0f"),
            ],
        )
    )
    bars = base.mark_bar(
        color=SERIES_BLUE,
        size=20,
        cornerRadiusEnd=4,
    )
    labels = base.mark_text(
        align="left",
        dx=6,
        color=TEXT_PRIMARY,
        fontSize=12,
        fontWeight=500,
    ).encode(text=alt.Text(f"{x_col}:Q", format=",.0f"))

    return (
        (bars + labels)
        .properties(height=max(220, len(df) * 38))
        .configure(background=SURFACE)
        .configure_view(strokeWidth=0, fill=SURFACE)
    )


def render_overview(ctx: AppContext) -> None:
    page_header(
        "Overview",
        "Pipeline metrics and funnel counts computed strictly from your local SQLite database.",
    )

    demo_count = ctx.repo.count_demo_leads()
    include_demo = False
    if demo_count > 0:
        col_toggle, col_note = st.columns([2, 5])
        with col_toggle:
            include_demo = st.checkbox(
                f"Include fictional demo records ({demo_count})",
                value=False,
                help="Demo records are excluded by default so production metrics remain accurate.",
            )
        with col_note:
            if include_demo:
                st.warning("Showing fictional `[FICTIONAL DEMO]` records alongside real leads.")
            else:
                st.caption(
                    f"{demo_count} fictional demo record(s) are stored separately and excluded from these metrics."
                )

    metrics = compute_overview_metrics(ctx.repo, include_demo=include_demo)

    # Row 1: Pipeline readiness (broad in-scope outreach — scores are sorting aids, not predictions)
    r1 = st.columns(5)
    with r1[0]:
        render_kpi_card("Businesses discovered", metrics["total_leads"])
    with r1[1]:
        render_kpi_card(
            "Verified / sourced emails",
            metrics["verified_email_leads"],
            "With recorded source URL",
        )
    with r1[2]:
        render_kpi_card(
            "Eligible for outreach",
            metrics["ready_for_outreach"],
            "HIGH / MEDIUM / LOW in-scope",
        )
    with r1[3]:
        render_kpi_card(
            "Manual review queue",
            metrics["manual_review_leads"],
            "Uncertain scope — not discarded",
        )
    with r1[4]:
        render_kpi_card("Emails prepared", metrics["drafts_prepared"])

    # Row 2: Actual sales outcomes (strictly observed / recorded manually)
    st.markdown("##### Actual sales outcomes")
    r2 = st.columns(4)
    with r2[0]:
        render_kpi_card("Businesses contacted", metrics["contacted_leads"])
    with r2[1]:
        render_kpi_card(
            "Provider submissions",
            metrics["messages_sent"],
            f"{metrics['sending_failures']} failed",
        )
    with r2[2]:
        render_kpi_card(
            "Bounced (observed)",
            metrics["bounced_messages"],
            "Recorded manually",
        )
    with r2[3]:
        render_kpi_card(
            "Replies (manual)",
            metrics["replies_received"],
            f"{metrics['reply_rate_pct']}% of contacted",
        )

    r3 = st.columns(4)
    with r3[0]:
        render_kpi_card("Interested businesses", metrics["interested_prospects"])
    with r3[1]:
        render_kpi_card("Demos requested", metrics["demos_requested"])
    with r3[2]:
        render_kpi_card(
            "Proposals sent",
            metrics["proposals_sent"],
            f"{metrics['proposal_rate_pct']}% of replies",
        )
    with r3[3]:
        render_kpi_card(
            "Paying customers",
            metrics["paying_customers"],
            f"{metrics['win_rate_pct']}% of proposals",
        )

    st.markdown("---")

    col_left, col_right = st.columns([3, 2])
    with col_left:
        st.subheader("Acquisition funnel")
        st.caption("Actual stage counts across your local database (hover bars for exact values).")
        funnel_df = pd.DataFrame(metrics["funnel"])
        if metrics["total_leads"] == 0 and metrics["drafts_prepared"] == 0:
            st.info(
                "No real leads in the database yet. Add a lead or import a CSV in **Lead discovery**, "
                "or load the clearly marked fictional demo dataset from **Settings** to explore workflows."
            )
        else:
            st.altair_chart(
                _horizontal_bar_chart(
                    funnel_df,
                    y_col="stage",
                    x_col="count",
                    y_title="Stage",
                    x_title="Count",
                ),
                width="stretch",
            )
        with st.expander("Funnel data table"):
            st.dataframe(funnel_df, width="stretch", hide_index=True)

    with col_right:
        st.subheader("Qualification categories")
        st.caption("Rule-based priority tiers (not predictions of purchase intent).")
        qual_order = [
            "High priority",
            "Medium priority",
            "Low priority",
            "Needs manual review",
            "Unqualified",
        ]
        qual_rows = [
            {"category": cat, "count": int(metrics["qualification_counts"].get(cat, 0))}
            for cat in qual_order
        ]
        qual_df = pd.DataFrame(qual_rows)
        if qual_df["count"].sum() > 0:
            st.altair_chart(
                _horizontal_bar_chart(
                    qual_df,
                    y_col="category",
                    x_col="count",
                    y_title="Category",
                    x_title="Leads",
                ),
                width="stretch",
            )
        else:
            st.caption("No scored leads yet.")
        with st.expander("Qualification data table"):
            st.dataframe(qual_df, width="stretch", hide_index=True)

    st.markdown("---")
    c_camp, c_src = st.columns(2)
    with c_camp:
        st.subheader("Campaign performance")
        if metrics["campaigns"]:
            st.dataframe(
                pd.DataFrame(metrics["campaigns"])[
                    ["name", "target_location", "status", "total_leads", "qualified_leads", "replied_leads", "won_leads"]
                ],
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No campaigns created yet. Create one in **Lead discovery** or **Settings**.")

    with c_src:
        st.subheader("Source performance")
        if metrics["sources"]:
            st.dataframe(
                pd.DataFrame(metrics["sources"]),
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No lead sources recorded yet.")

    st.markdown("---")
    st.subheader("Upcoming open follow-ups")
    open_fus = ctx.repo.list_follow_ups(status="open", include_demo=include_demo)
    if open_fus:
        fu_df = pd.DataFrame(open_fus)[["due_at", "business_name", "lifecycle_status", "note"]]
        st.dataframe(fu_df, width="stretch", hide_index=True)
    else:
        st.caption("No open follow-up reminders.")
