"""CRM page: pipeline overview, filters, controlled transitions, history, notes, follow-ups."""

from __future__ import annotations

from datetime import date, timedelta
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header, status_badge_html
from radar.crm.activities import MANUAL_NOTE_TYPES, add_manual_note, get_lead_timeline
from radar.crm.pipeline import (
    ALL_LIFECYCLE_STATUSES,
    InvalidStatusTransitionError,
    complete_follow_up,
    get_allowed_next_statuses,
    schedule_follow_up,
    transition_lead_status,
)
from radar.models import LifecycleStatus
from radar.outreach.campaigns import mark_prospect_outcome


def render_pipeline(ctx: AppContext) -> None:
    page_header(
        "CRM pipeline",
        "Manage controlled deal stages, log calls and meetings, schedule follow-ups, and track full contact history.",
    )

    campaigns = ctx.repo.list_campaigns()
    camp_options = {"(All campaigns)": None} | {f"{c['name']} (#{c['id']})": int(c["id"]) for c in campaigns}

    # Filters
    with st.expander("Filters", expanded=True):
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            sel_statuses = st.multiselect(
                "Lead status",
                options=ALL_LIFECYCLE_STATUSES,
                default=[],
                key="crm_statuses",
            )
        with f2:
            loc_filter = st.text_input("Location (city/state)", key="crm_loc")
        with f3:
            ind_filter = st.text_input("Industry / sub-industry", key="crm_ind")
        with f4:
            camp_choice = st.selectbox("Campaign", list(camp_options.keys()), key="crm_camp")

        f5, f6, f7, f8 = st.columns(4)
        with f5:
            score_range = st.slider("Qualification score range", 0, 100, (0, 100), key="crm_score_range")
        with f6:
            disc_from = st.text_input("Discovered from (YYYY-MM-DD)", key="crm_disc_from")
        with f7:
            contact_from = st.text_input("Last contacted from (YYYY-MM-DD)", key="crm_cont_from")
        with f8:
            include_demo = st.checkbox("Include demo leads", value=True, key="crm_inc_demo")

    leads = ctx.repo.list_leads(
        lifecycle_statuses=sel_statuses or None,
        location=loc_filter,
        industry=ind_filter,
        campaign_id=camp_options[camp_choice],
        min_score=score_range[0],
        max_score=score_range[1],
        discovered_from=disc_from.strip(),
        contacted_from=contact_from.strip(),
        include_demo=include_demo,
    )

    tab_board, tab_detail, tab_followups = st.tabs(
        ["Pipeline overview", "Lead detail & history", "Follow-up reminders"]
    )

    # ------------------------------------------------------------------
    # Tab 1: Pipeline overview
    # ------------------------------------------------------------------
    with tab_board:
        if not leads:
            st.info("No leads match these filters.")
        else:
            counts = pd.Series([l["lifecycle_status"] for l in leads]).value_counts().to_dict()
            stage_summary = [
                {"stage": st_name, "count": int(counts.get(st_name, 0))}
                for st_name in ALL_LIFECYCLE_STATUSES
                if counts.get(st_name, 0) > 0
            ]
            if stage_summary:
                cols = st.columns(min(6, len(stage_summary)))
                for idx, item in enumerate(stage_summary):
                    cols[idx % len(cols)].metric(item["stage"], item["count"])

            df = pd.DataFrame(leads)[
                [
                    "id",
                    "business_name",
                    "lifecycle_status",
                    "qualification_score",
                    "city",
                    "industry",
                    "public_email",
                    "last_contacted_at",
                    "follow_up_at",
                    "is_demo",
                ]
            ]
            st.dataframe(df, width="stretch", hide_index=True)

    # ------------------------------------------------------------------
    # Tab 2: Lead detail & contact history
    # ------------------------------------------------------------------
    with tab_detail:
        if not leads:
            st.info("No leads available under the current filters.")
        else:
            labels = {
                int(l["id"]): f"#{l['id']} · {l['business_name']} [{l['lifecycle_status']}]"
                + (" [DEMO]" if l["is_demo"] else "")
                for l in leads
            }
            sel_id = st.selectbox(
                "Select lead",
                options=list(labels.keys()),
                format_func=lambda lid: labels[lid],
                key="crm_lead_select",
            )
            lead = ctx.repo.get_lead(int(sel_id))
            if lead:
                left, right = st.columns([1.3, 1.0])
                with left:
                    st.subheader(lead["business_name"])
                    st.markdown(
                        status_badge_html(
                            lead["lifecycle_status"],
                            "good"
                            if lead["lifecycle_status"] == "WON"
                            else "critical"
                            if lead["lifecycle_status"] == "DO_NOT_CONTACT"
                            else "info",
                        ),
                        unsafe_allow_html=True,
                    )
                    st.markdown(
                        f"\n**Email:** {lead.get('public_email') or 'None'}  \n"
                        f"**Phone:** {lead.get('public_phone') or 'None'}  \n"
                        f"**Website:** {lead.get('website') or 'None'}  \n"
                        f"**Score:** {lead.get('qualification_score', 0)}/100 ({lead.get('qualification_status')})  \n"
                        f"**Discovered:** {lead.get('discovered_at')}  \n"
                        f"**Last contacted:** {lead.get('last_contacted_at') or 'Never'}"
                    )
                    if lead.get("won_confirmed_at"):
                        st.success(f"Commercial agreement confirmed at {lead['won_confirmed_at']}. {lead.get('won_notes', '')}")

                    if lead["lifecycle_status"] in ("CONTACTED", "REPLIED", "INTERESTED", "DEMO_SCHEDULED", "PROPOSAL_SENT"):
                        st.markdown("##### Quick reply outcome (from your Gmail inbox)")
                        qm0, qm1, qm2 = st.columns(3)
                        if qm0.button("Mark replied", key=f"qm_rep_{lead['id']}"):
                            try:
                                mark_prospect_outcome(ctx.repo, int(lead["id"]), "REPLIED")
                                st.success("Marked as REPLIED.")
                                st.rerun()
                            except (InvalidStatusTransitionError, ValueError) as exc:
                                st.error(str(exc))
                        if qm1.button("Mark interested", key=f"qm_int_{lead['id']}"):
                            try:
                                mark_prospect_outcome(ctx.repo, int(lead["id"]), "INTERESTED")
                                st.success("Marked as INTERESTED.")
                                st.rerun()
                            except (InvalidStatusTransitionError, ValueError) as exc:
                                st.error(str(exc))
                        if qm2.button("Demo requested", key=f"qm_demo_{lead['id']}"):
                            try:
                                mark_prospect_outcome(ctx.repo, int(lead["id"]), "DEMO_REQUESTED")
                                st.success("Marked as DEMO_SCHEDULED.")
                                st.rerun()
                            except (InvalidStatusTransitionError, ValueError) as exc:
                                st.error(str(exc))
                        qm3, qm4, qm5 = st.columns(3)
                        if qm3.button("Proposal sent", key=f"qm_prop_{lead['id']}"):
                            try:
                                mark_prospect_outcome(ctx.repo, int(lead["id"]), "PROPOSAL_SENT")
                                st.success("Marked as PROPOSAL_SENT.")
                                st.rerun()
                            except (InvalidStatusTransitionError, ValueError) as exc:
                                st.error(str(exc))
                        if qm4.button("Mark not interested", key=f"qm_lost_{lead['id']}"):
                            try:
                                mark_prospect_outcome(ctx.repo, int(lead["id"]), "NOT_INTERESTED")
                                st.info("Marked as LOST (not interested).")
                                st.rerun()
                            except (InvalidStatusTransitionError, ValueError) as exc:
                                st.error(str(exc))
                        conv_ok = qm5.checkbox("Agreement signed", key=f"qm_won_chk_{lead['id']}")
                        if qm5.button("Mark converted", disabled=not conv_ok, key=f"qm_won_{lead['id']}"):
                            try:
                                mark_prospect_outcome(
                                    ctx.repo,
                                    int(lead["id"]),
                                    "CONVERTED",
                                    commercial_agreement_confirmed=conv_ok,
                                )
                                st.success("Marked as WON (converted customer).")
                                st.rerun()
                            except (InvalidStatusTransitionError, ValueError) as exc:
                                st.error(str(exc))

                with right:
                    st.markdown("#### Update pipeline status")
                    allowed = get_allowed_next_statuses(lead["lifecycle_status"])
                    if not allowed:
                        st.caption(f"No further transitions permitted from `{lead['lifecycle_status']}`.")
                    else:
                        next_status = st.selectbox("Next status", allowed, key=f"next_st_{lead['id']}")
                        st_note = st.text_input("Transition note", key=f"st_note_{lead['id']}")
                        won_confirm = False
                        suppress_dom = False
                        if next_status == LifecycleStatus.WON.value:
                            won_confirm = st.checkbox(
                                "I confirm a commercial agreement has been signed/accepted (not just a positive reply).",
                                value=False,
                                key=f"won_confirm_{lead['id']}",
                            )
                        if next_status == LifecycleStatus.DO_NOT_CONTACT.value:
                            suppress_dom = st.checkbox(
                                "Also suppress entire business domain",
                                value=False,
                                key=f"dnc_dom_{lead['id']}",
                            )
                        if st.button("Apply status change", type="primary", key=f"apply_st_{lead['id']}"):
                            try:
                                transition_lead_status(
                                    ctx.repo,
                                    int(lead["id"]),
                                    next_status,
                                    note=st_note,
                                    commercial_agreement_confirmed=won_confirm,
                                    suppress_domain=suppress_dom,
                                )
                                st.success(f"Updated status to {next_status}.")
                                st.rerun()
                            except InvalidStatusTransitionError as exc:
                                st.error(str(exc))

                st.markdown("---")
                c_note, c_fu = st.columns(2)
                with c_note:
                    st.markdown("#### Log call, meeting, demo, or note")
                    with st.form(f"note_form_{lead['id']}", clear_on_submit=True):
                        note_type = st.selectbox("Activity type", list(MANUAL_NOTE_TYPES))
                        note_text = st.text_area("Notes", height=90)
                        if st.form_submit_button("Save note"):
                            try:
                                add_manual_note(
                                    ctx.repo,
                                    int(lead["id"]),
                                    note_type=note_type,
                                    description=note_text,
                                )
                                st.success("Note saved to contact history.")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

                with c_fu:
                    st.markdown("#### Schedule follow-up reminder")
                    with st.form(f"fu_form_{lead['id']}", clear_on_submit=True):
                        due_date = st.date_input("Due date", value=date.today() + timedelta(days=3))
                        fu_note = st.text_input("Reminder note", placeholder="e.g., Check if admissions coordinator reviewed email")
                        if st.form_submit_button("Add follow-up"):
                            schedule_follow_up(ctx.repo, int(lead["id"]), due_date.isoformat(), fu_note)
                            st.success(f"Follow-up scheduled for {due_date.isoformat()}.")
                            st.rerun()

                st.markdown("---")
                st.markdown("#### Complete contact & activity history")
                timeline = get_lead_timeline(ctx.repo, int(lead["id"]))
                if timeline:
                    st.dataframe(
                        pd.DataFrame(timeline)[["timestamp", "activity_type", "description"]],
                        width="stretch",
                        hide_index=True,
                    )
                else:
                    st.caption("No activity recorded yet.")

    # ------------------------------------------------------------------
    # Tab 3: Follow-up reminders
    # ------------------------------------------------------------------
    with tab_followups:
        fu_status = st.selectbox("Status", ["open", "done", "cancelled", "all"], key="fu_status_filter")
        fus = ctx.repo.list_follow_ups(status=fu_status, include_demo=include_demo)
        if not fus:
            st.info("No follow-ups in this view.")
        else:
            for item in fus:
                c1, c2, c3, c4 = st.columns([1.2, 2.2, 2.6, 1.5])
                c1.markdown(f"**{item['due_at']}**")
                c2.markdown(f"{item['business_name']} (`{item['lifecycle_status']}`)")
                c3.caption(item.get("note") or "(no note)")
                if item["status"] == "open":
                    if c4.button("Mark done", key=f"fu_done_{item['id']}"):
                        complete_follow_up(ctx.repo, int(item["id"]), int(item["lead_id"]), "done")
                        st.rerun()
                else:
                    c4.caption(item["status"].upper())
