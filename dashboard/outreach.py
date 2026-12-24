"""Outreach page: generate Short/Standard/Detailed drafts, edit, approve, export, Gmail send."""

from __future__ import annotations

from pathlib import Path
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header, status_badge_html
from radar.crm.suppression import check_suppression
from radar.integrations.gmail import is_gmail_sdk_installed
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


def render_outreach(ctx: AppContext) -> None:
    page_header(
        "Outreach",
        "Generate evidence-grounded individual drafts, review and edit every line, approve explicitly, and export or send one message at a time.",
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
    tab_compose, tab_review = st.tabs(["Compose new draft", "Review, approve & send"])

    # ------------------------------------------------------------------
    # Tab 1: Compose Draft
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
                    "Draft length variant",
                    options=["short", "standard", "detailed"],
                    index=1,
                    horizontal=True,
                    format_func=lambda v: v.title(),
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
    # Tab 2: Review, Edit, Approve, Export, Send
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

        # Show live validation feedback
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

        # Approval / Rejection / Local Export buttons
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

        # Explicit preview + confirmation before sending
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
