"""Outreach page: personalized drafts, one-time Gmail campaigns, edit/approve/export/send."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header, status_badge_html
from radar.crm.suppression import check_suppression
from radar.integrations.gmail import is_gmail_sdk_installed
from radar.industry.profiles import load_industry_profiles, profile_for_key
from radar.outreach.campaigns import (
    approve_campaign_recipient_message,
    get_campaign_eligible_leads,
    get_manual_review_leads,
    launch_email_campaign,
    prepare_email_campaign,
    record_message_bounce,
)
from radar.outreach.composer import (
    approve_draft,
    create_provider_draft,
    edit_draft,
    export_draft_to_eml,
    generate_and_store_draft,
    generate_outreach_variants,
    reject_draft,
    send_approved_message,
)
from radar.outreach.validator import validate_outreach_message

_VARIANT_LABELS = {
    "short": "Short (curiosity-driven)",
    "standard": "Standard (business-focused)",
    "detailed": "Problem-oriented (persuasive)",
}


def render_outreach(ctx: AppContext) -> None:
    page_header(
        "Outreach & campaigns",
        "Generate personalized admission-enquiry emails, review and edit every message, launch one-time Gmail campaigns with a daily safety cap, or export .eml drafts.",
    )

    sender = ctx.sender_profile
    gmail_ready = ctx.gmail_provider.is_configured

    # Connection status bar
    c_gmail, c_llm, c_sender = st.columns(3)
    with c_gmail:
        tone = "good" if gmail_ready else "neutral"
        label = "Gmail OAuth ready" if gmail_ready else "Local .eml export mode"
        st.markdown(status_badge_html(label, tone), unsafe_allow_html=True)
        st.caption(ctx.gmail_provider.status_message())
    with c_llm:
        tone = "info" if ctx.llm_provider.is_configured else "neutral"
        label = "MODE B: AI optional polish" if ctx.llm_provider.is_configured else "MODE A: Deterministic templates"
        st.markdown(status_badge_html(label, tone), unsafe_allow_html=True)
        st.caption(ctx.llm_provider.provider_label)
    with c_sender:
        if sender.has_required_identity():
            st.markdown(status_badge_html("Sender identity configured", "good"), unsafe_allow_html=True)
            st.caption(f"{sender.sender_name} <{sender.sender_email}>")
        else:
            st.markdown(status_badge_html("Sender identity missing", "warning"), unsafe_allow_html=True)
            st.caption("Configure your name and email in **Settings** before approving/sending.")

    st.markdown("---")
    tab_campaign, tab_compose, tab_review = st.tabs(
        ["One-time campaigns", "Compose single draft", "Review, approve & send"]
    )

    # ------------------------------------------------------------------
    # Tab 1: One-time Email Campaigns (Task 5)
    # ------------------------------------------------------------------
    with tab_campaign:
        today_start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
        sent_today = ctx.repo.count_outreach_sent_since(today_start)

        st.markdown(
            "Send **one initial personalised email** per **in-scope** coaching or training business "
            "(**HIGH, MEDIUM, and LOW** are all eligible) with a publicly listed email, a recorded "
            "source URL, no suppression, no duplicate history, and **explicit human approval** of each message. "
            "Qualification scores are sorting aids only — not purchase predictions."
        )

        eligible = get_campaign_eligible_leads(ctx.repo, include_demo=False)
        manual_review = get_manual_review_leads(ctx.repo, include_demo=False)
        st.caption(
            f"Eligible in-scope prospects (HIGH/MEDIUM/LOW + sourced public email + unsent + not suppressed): "
            f"**{len(eligible)}** &nbsp;|&nbsp; Manual review queue: **{len(manual_review)}** "
            f"&nbsp;|&nbsp; Emails sent today (UTC): **{sent_today}**"
        )

        if manual_review:
            with st.expander(f"MANUAL_REVIEW queue ({len(manual_review)} uncertain business(es) — not discarded)", expanded=False):
                st.caption("These businesses are held for human review rather than automatically excluded.")
                mr_df = pd.DataFrame(manual_review)[
                    ["id", "business_name", "city", "state", "public_email", "email_source_url", "manual_review_reason"]
                ]
                st.dataframe(mr_df, width="stretch", hide_index=True)

        if not eligible:
            st.info(
                "No in-scope real leads with sourced public emails are currently waiting for outreach. "
                "Run **Public discovery** in Lead discovery, research websites, or check existing campaigns below."
            )
        else:
            elig_df = pd.DataFrame(eligible)[
                [
                    "id",
                    "business_name",
                    "city",
                    "state",
                    "priority_tier",
                    "qualification_score",
                    "public_email",
                    "contact_verification_status",
                    "email_source_url",
                ]
            ]
            st.dataframe(elig_df, width="stretch", hide_index=True)

            lead_choices = {
                int(l["id"]): f"#{l['id']} · {l['business_name']} ({l['priority_tier']} · {l['public_email']})"
                for l in eligible
            }
            with st.form("prepare_campaign_form"):
                selected_ids = st.multiselect(
                    "Select in-scope leads for this one-time campaign",
                    options=list(lead_choices.keys()),
                    default=list(lead_choices.keys())[:10],
                    format_func=lambda lid: lead_choices[lid],
                )
                profiles = load_industry_profiles()
                cc0, cc1, cc2, cc3 = st.columns([1.6, 1.4, 1.0, 1.0])
                camp_name = cc0.text_input(
                    "Campaign name",
                    value=f"{profiles.get(str(ctx.sender_profile.default_industry), profiles['education_coaching']).key.title()} Intro {datetime.now(timezone.utc).strftime('%Y-%m-%d')}",
                )
                camp_profile_key = cc1.selectbox(
                    "Industry profile",
                    options=list(profiles.keys()),
                    format_func=lambda k: profiles[k].name,
                    index=0,
                    key="camp_profile_key",
                )
                service_options = [
                    s for s in profiles[st.session_state.get("camp_profile_key", camp_profile_key)].services_offered[:4]
                ] or ["General business support"]
                camp_service = cc2.text_input("Service offered", value=service_options[0])
                camp_variant = cc3.selectbox(
                    "Email variant",
                    options=["short", "standard", "detailed"],
                    index=1,
                    format_func=lambda v: _VARIANT_LABELS[v],
                )
                camp_limit = st.number_input(
                    "Daily limit",
                    min_value=1,
                    max_value=50,
                    value=10,
                    help="Conservative default is 10 messages/day.",
                )
                prep_btn = st.form_submit_button("Prepare campaign & generate drafts", type="primary")

            if prep_btn:
                if not selected_ids:
                    st.error("Select at least one eligible lead to prepare a campaign.")
                else:
                    summary = prepare_email_campaign(
                        ctx.repo,
                        name=camp_name,
                        lead_ids=[int(x) for x in selected_ids],
                        sender=sender,
                        variant=camp_variant,
                        daily_limit=int(camp_limit),
                        service_offer=camp_service,
                        industry_profile_key=camp_profile_key,
                    )
                    st.success(
                        f"Prepared campaign #{summary.campaign_id} with **{summary.prepared_count}** recipient(s)."
                    )
                    for lid, bname, reason in summary.skipped:
                        st.warning(f"Skipped #{lid} {bname}: {reason}")
                    st.session_state["active_email_campaign_id"] = summary.campaign_id
                    st.rerun()

        st.markdown("---")
        st.subheader("Campaign queue & launch")
        campaigns = ctx.repo.list_email_campaigns()
        if not campaigns:
            st.caption("No one-time campaigns prepared yet.")
        else:
            camp_df = pd.DataFrame(campaigns)[
                [
                    "id",
                    "name",
                    "status",
                    "daily_limit",
                    "recipient_count",
                    "sent_count",
                    "failed_count",
                    "pending_count",
                    "skipped_count",
                    "launched_at",
                ]
            ]
            st.dataframe(camp_df, width="stretch", hide_index=True)

            camp_labels = {
                int(c["id"]): f"#{c['id']} · {c['name']} [{c['status']}] ({c['pending_count']} pending)"
                for c in campaigns
            }
            default_cid = st.session_state.get("active_email_campaign_id")
            options = list(camp_labels.keys())
            default_idx = options.index(default_cid) if default_cid in options else 0
            selected_cid = st.selectbox(
                "Select campaign to preview, edit, or launch",
                options=options,
                index=default_idx,
                format_func=lambda cid: camp_labels[cid],
                key="campaign_select_box",
            )
            campaign = ctx.repo.get_email_campaign(int(selected_cid))
            recipients = ctx.repo.list_campaign_recipients(int(selected_cid))

            if campaign and recipients:
                if campaign.get("last_error"):
                    st.warning(f"Campaign note/error: {campaign['last_error']}")

                pending_recips = [r for r in recipients if r["status"] == "PENDING"]
                suppressed_now = sum(
                    1
                    for r in pending_recips
                    if check_suppression(
                        ctx.repo,
                        email=str(r.get("recipient_email") or ""),
                        domain=str(r.get("domain") or ""),
                    ).suppressed
                )
                dup_now = sum(
                    1
                    for r in pending_recips
                    if ctx.repo.has_sent_message_to_lead_or_email(
                        int(r["lead_id"]),
                        str(r.get("recipient_email") or ""),
                        exclude_message_id=int(r["outreach_message_id"]),
                    )
                )

                approved_pending = [
                    r for r in pending_recips
                    if r.get("message_status") in ("APPROVED", "GMAIL_DRAFT_CREATED")
                ]
                s1, s2, s3, s4, s5 = st.columns(5)
                s1.metric("Total recipients", len(recipients))
                s2.metric("Pending", len(pending_recips))
                s3.metric("Human-approved", len(approved_pending))
                s4.metric("Suppressed blocked", suppressed_now)
                s5.metric("Duplicates blocked", dup_now)

                # Preview, inline edit & explicit per-message approval
                with st.expander("Preview, edit & approve individual campaign emails", expanded=bool(pending_recips)):
                    for r in recipients:
                        msg_st = str(r.get("message_status") or "DRAFT")
                        approval_tag = "APPROVED" if msg_st in ("APPROVED", "GMAIL_DRAFT_CREATED", "SENT") else "NEEDS APPROVAL"
                        header = f"{r['business_name']} <{r['recipient_email']}> — [{r['status']}] · Message: `{msg_st}` ({approval_tag})"
                        st.markdown(f"**{header}**")
                        if r["status"] == "PENDING":
                            with st.form(f"camp_edit_{r['id']}"):
                                new_subj = st.text_input("Subject", value=r["subject"], key=f"cs_{r['id']}")
                                new_body = st.text_area("Body", value=r["body"], height=190, key=f"cb_{r['id']}")
                                if st.form_submit_button("Save edits (resets approval)"):
                                    rep = edit_draft(
                                        ctx.repo,
                                        int(r["outreach_message_id"]),
                                        recipient_email=str(r["recipient_email"]),
                                        subject=new_subj,
                                        body=new_body,
                                        sender=sender,
                                    )
                                    if rep.errors:
                                        for e in rep.errors:
                                            st.error(e)
                                    else:
                                        st.success(f"Saved edits for {r['business_name']}.")
                                        st.rerun()
                            if msg_st not in ("APPROVED", "GMAIL_DRAFT_CREATED"):
                                if st.button(
                                    f"Approve message for {r['business_name']}",
                                    key=f"camp_app_{r['id']}",
                                ):
                                    ok_app, app_errs = approve_campaign_recipient_message(
                                        ctx.repo, int(r["outreach_message_id"]), sender
                                    )
                                    if ok_app:
                                        st.success(f"Approved message for {r['business_name']}.")
                                        st.rerun()
                                    else:
                                        for e in app_errs:
                                            st.error(e)
                        else:
                            st.caption(
                                f"Subject: {r['subject']}"
                                + (f" · Sent: {r['sent_at']}" if r.get("sent_at") else "")
                                + (f" · Error: {r['error_message']}" if r.get("error_message") else "")
                            )
                        st.markdown("---")

                # Explicit launch confirmation
                if pending_recips:
                    if not gmail_ready:
                        install_hint = (
                            " Install optional SDK first: `pip install -r requirements-gmail.txt`."
                            if not is_gmail_sdk_installed()
                            else ""
                        )
                        st.info(
                            "Gmail OAuth is not configured, so direct campaign sending is disabled."
                            + install_hint
                            + " You can export individual `.eml` drafts from the **Review, approve & send** tab."
                        )
                    elif not sender.has_required_identity():
                        st.warning("Configure your real sender name and email in **Settings** before launching.")
                    elif not approved_pending:
                        st.info(
                            "Approve each individual message above before launching. Unapproved drafts are never sent automatically."
                        )
                    else:
                        launch_confirm = st.checkbox(
                            f"I reviewed and approved the {len(approved_pending)} message(s) above and confirm launching this one-time campaign via Gmail (max {campaign['daily_limit']}/day).",
                            value=False,
                            key=f"confirm_launch_{campaign['id']}",
                        )
                        if st.button(
                            f"Launch campaign ({len(approved_pending)} approved recipient(s))",
                            type="primary",
                            disabled=not launch_confirm,
                            key=f"launch_btn_{campaign['id']}",
                        ):
                            with st.spinner("Sending individual emails via Gmail API..."):
                                lrep = launch_email_campaign(
                                    ctx.repo,
                                    int(campaign["id"]),
                                    sender,
                                    ctx.gmail_provider,
                                    user_confirmed=launch_confirm,
                                )
                            if lrep.status == "COMPLETED":
                                st.success(
                                    f"Campaign completed: {lrep.sent_count} sent, {lrep.failed_count} failed, "
                                    f"{lrep.skipped_suppressed} suppressed skipped, {lrep.skipped_duplicate} duplicates skipped."
                                )
                            else:
                                st.warning(
                                    f"Campaign status: {lrep.status}. {lrep.error} "
                                    f"(Sent: {lrep.sent_count}, Failed: {lrep.failed_count}, Stopped: {lrep.stopped_count})"
                                )
                            st.rerun()

    # ------------------------------------------------------------------
    # Tab 2: Compose Single Draft
    # ------------------------------------------------------------------
    with tab_compose:
        leads = ctx.repo.list_leads(include_demo=True, limit=1000)
        if not leads:
            st.info("No leads available. Add or import leads in **Lead discovery** first.")
        else:
            lead_labels = {
                int(l["id"]): (
                    f"#{l['id']} · {l['business_name']} ({l['qualification_score']}/100 · {l['public_email'] or 'no email'})"
                    + (" [DEMO]" if l["is_demo"] else "")
                )
                for l in leads
            }
            selected_lead_id = st.selectbox(
                "Select prospect",
                options=list(lead_labels.keys()),
                format_func=lambda lid: lead_labels[lid],
                key="outreach_lead_select",
            )
            lead = ctx.repo.get_lead(int(selected_lead_id))
            if lead:
                sup = check_suppression(
                    ctx.repo,
                    email=str(lead.get("public_email") or ""),
                    domain=str(lead.get("domain") or lead.get("website") or ""),
                )
                if sup.suppressed:
                    st.error(
                        f"Suppressed contact ({sup.matched_on}: {sup.matched_value} — {sup.reason}). "
                        "This contact cannot enter the sending workflow."
                    )

                use_llm = False
                if ctx.llm_provider.is_configured:
                    use_llm = st.checkbox(
                        "Use configured AI provider to lightly polish the Standard draft (validated automatically)",
                        value=False,
                    )

                pkg = generate_outreach_variants(
                    ctx.repo,
                    int(lead["id"]),
                    sender,
                    llm_provider=ctx.llm_provider,
                    use_llm=use_llm,
                )

                st.markdown("**Why this message is relevant**")
                st.info(pkg.relevance_explanation)

                st.markdown("**Subject line suggestions**")
                chosen_subject = st.selectbox(
                    "Pick a subject line (editable later in Review tab)",
                    options=pkg.subject_suggestions,
                    key=f"subj_pick_{lead['id']}",
                )

                variant = st.radio(
                    "Email variant",
                    options=["short", "standard", "detailed"],
                    index=1,
                    horizontal=True,
                    format_func=lambda v: _VARIANT_LABELS[v],
                    key=f"var_pick_{lead['id']}",
                )
                draft_obj = pkg.variants[variant]
                st.caption(f"Generation mode: `{draft_obj.generation_mode}`")
                st.text_area(
                    "Preview generated draft",
                    value=draft_obj.body,
                    height=260,
                    disabled=True,
                    key=f"preview_{lead['id']}_{variant}",
                )

                if st.button("Save draft to review queue", type="primary"):
                    msg_id, report = generate_and_store_draft(
                        ctx.repo,
                        int(lead["id"]),
                        sender,
                        variant=variant,
                        subject_override=chosen_subject,
                        llm_provider=ctx.llm_provider,
                        use_llm=use_llm,
                    )
                    st.success(f"Saved draft #{msg_id} for {lead['business_name']}.")
                    for err in report.errors:
                        st.error(err)
                    for warn in report.warnings:
                        st.warning(warn)

    # ------------------------------------------------------------------
    # Tab 3: Review, Edit, Approve, Export, Send
    # ------------------------------------------------------------------
    with tab_review:
        status_filter = st.selectbox(
            "Filter drafts by status",
            [
                "",
                "DRAFT",
                "APPROVED",
                "GMAIL_DRAFT_CREATED",
                "SENT",
                "REJECTED",
                "BLOCKED_SUPPRESSED",
                "FAILED",
            ],
            format_func=lambda s: "All statuses" if s == "" else s,
            key="outreach_status_filter",
        )
        messages = ctx.repo.list_outreach_messages(status=status_filter, include_demo=True)
        if not messages:
            st.info("No outreach drafts match the selected filter.")
            return

        df = pd.DataFrame(messages)[
            ["id", "business_name", "recipient_email", "variant", "subject", "status", "approved_at", "sent_at", "is_demo"]
        ]
        st.dataframe(df, width="stretch", hide_index=True)

        msg_labels = {
            int(m["id"]): (
                f"#{m['id']} · {m['business_name']} — {m['subject'][:45]} [{m['status']}]"
                + (" [DEMO]" if m["is_demo"] else "")
            )
            for m in messages
        }
        sel_msg_id = st.selectbox(
            "Select draft to edit, approve, export, or send",
            options=list(msg_labels.keys()),
            format_func=lambda mid: msg_labels[mid],
            key="outreach_msg_select",
        )
        msg = ctx.repo.get_outreach_message(int(sel_msg_id))
        if not msg:
            return
        lead = ctx.repo.get_lead(int(msg["lead_id"])) or {}

        st.markdown(
            f"**Status:** `{msg['status']}` &nbsp;|&nbsp; **Mode:** `{msg['generation_mode']}` "
            f"&nbsp;|&nbsp; **Lead:** {lead.get('business_name', '')}"
        )
        if msg.get("relevance_explanation"):
            st.caption(f"Relevance basis: {msg['relevance_explanation']}")
        if msg.get("last_error"):
            st.error(f"Last error: {msg['last_error']}")

        editable = msg["status"] not in ("SENT", "SENDING")
        with st.form(f"edit_msg_form_{msg['id']}"):
            ed_recipient = st.text_input("Recipient email", value=msg.get("recipient_email", ""), disabled=not editable)
            ed_subject = st.text_input("Subject", value=msg.get("subject", ""), disabled=not editable)
            ed_body = st.text_area("Body", value=msg.get("body", ""), height=280, disabled=not editable)
            save_clicked = st.form_submit_button("Save edits (resets status to DRAFT)", disabled=not editable)

        if save_clicked:
            rep = edit_draft(
                ctx.repo,
                int(msg["id"]),
                recipient_email=ed_recipient,
                subject=ed_subject,
                body=ed_body,
                sender=sender,
            )
            st.success("Draft updated and reset to DRAFT for re-review.")
            for err in rep.errors:
                st.error(err)
            for warn in rep.warnings:
                st.warning(warn)
            st.rerun()

        live_val = validate_outreach_message(
            recipient_email=str(msg.get("recipient_email") or ""),
            subject=str(msg.get("subject") or ""),
            body=str(msg.get("body") or ""),
            sender=sender,
            repo=ctx.repo,
            lead_domain=str(lead.get("domain") or lead.get("website") or ""),
        )
        if live_val.errors:
            with st.expander(f"Blocking validation errors ({len(live_val.errors)})", expanded=True):
                for err in live_val.errors:
                    st.error(err)
        if live_val.warnings:
            with st.expander(f"Review warnings ({len(live_val.warnings)})", expanded=False):
                for warn in live_val.warnings:
                    st.warning(warn)

        b1, b2, b3, b4 = st.columns([1.2, 1.4, 1.4, 1.6])
        if b1.button("Approve draft", type="primary", disabled=not editable):
            rep = approve_draft(ctx.repo, int(msg["id"]), sender)
            if rep.ok:
                st.success(f"Draft #{msg['id']} approved.")
                st.rerun()
            else:
                for err in rep.errors:
                    st.error(err)

        rej_reason = b2.text_input("Rejection reason (optional)", key=f"rej_reason_{msg['id']}", label_visibility="collapsed", placeholder="Optional rejection reason")
        if b2.button("Reject draft", disabled=not editable):
            reject_draft(ctx.repo, int(msg["id"]), reason=rej_reason)
            st.info(f"Draft #{msg['id']} rejected.")
            st.rerun()

        if b3.button("Export .eml draft"):
            res = export_draft_to_eml(ctx.repo, int(msg["id"]), sender, ctx.config.export_dir)
            if res.ok:
                eml_bytes = Path(res.file_path).read_bytes()
                st.session_state[f"eml_ready_{msg['id']}"] = (res.draft_id, eml_bytes, res.file_path)
            else:
                st.error(res.error)

        if f"eml_ready_{msg['id']}" in st.session_state:
            fname, fbytes, fpath = st.session_state[f"eml_ready_{msg['id']}"]
            b3.download_button(
                "Download .eml",
                data=fbytes,
                file_name=fname,
                mime="message/rfc822",
                key=f"dl_eml_{msg['id']}",
            )
            st.caption(f"Saved locally at `{fpath}`.")

        if b4.button(
            "Create Gmail draft",
            disabled=not (gmail_ready and msg["status"] in ("APPROVED", "GMAIL_DRAFT_CREATED")),
            help="Requires Gmail OAuth configured and message APPROVED.",
        ):
            dres = create_provider_draft(ctx.repo, int(msg["id"]), sender, ctx.gmail_provider)
            if dres.ok:
                st.success(f"Gmail draft created (ID: {dres.draft_id}).")
                st.rerun()
            else:
                st.error(dres.error)

        if msg["status"] in ("APPROVED", "GMAIL_DRAFT_CREATED"):
            st.markdown("---")
            st.subheader("Send single approved message")
            if lead.get("is_demo"):
                st.warning("This lead is marked as `[FICTIONAL DEMO]`. Do not send emails to demo records.")
            if not gmail_ready:
                install_hint = (
                    " (Run `pip install -r requirements-gmail.txt` first.)"
                    if not is_gmail_sdk_installed()
                    else ""
                )
                st.info(
                    "Gmail OAuth is not configured, so direct sending is disabled."
                    + install_hint
                    + " Use **Export .eml draft** above to open and send it in your email client."
                )
            else:
                with st.expander("Preview & confirm send", expanded=True):
                    st.markdown(f"**To:** `{msg.get('recipient_email', '')}`")
                    st.markdown(f"**From:** `{sender.sender_name} <{sender.sender_email}>`")
                    st.markdown(f"**Subject:** {msg.get('subject', '')}")
                    st.text(msg.get("body", ""))
                    confirmed = st.checkbox(
                        "I reviewed this individual message and confirm sending it once to this recipient.",
                        value=False,
                        key=f"confirm_send_{msg['id']}",
                    )
                    if st.button(
                        "Send approved email now",
                        type="primary",
                        disabled=not confirmed,
                        key=f"send_now_{msg['id']}",
                    ):
                        sres = send_approved_message(
                            ctx.repo,
                            int(msg["id"]),
                            sender,
                            ctx.gmail_provider,
                            user_confirmed=confirmed,
                        )
                        if sres.ok:
                            st.success(f"Email sent. Provider message ID: {sres.message_id}")
                            st.rerun()
                        else:
                            st.error(sres.error)
        elif msg["status"] == "SENT":
            st.success(
                f"Sent at `{msg.get('sent_at')}` · Provider message ID: `{msg.get('provider_message_id')}`"
            )
            if msg.get("bounced_at"):
                st.error(f"Bounce recorded at `{msg.get('bounced_at')}`: {msg.get('bounce_reason', '')}")
            else:
                with st.form(f"bounce_form_{msg['id']}"):
                    b_reason = st.text_input("Record observed bounce (optional reason)", value="Delivery bounce reported in Gmail")
                    if st.form_submit_button("Mark as bounced"):
                        record_message_bounce(ctx.repo, int(msg["id"]), b_reason)
                        st.warning("Recorded delivery bounce.")
                        st.rerun()
