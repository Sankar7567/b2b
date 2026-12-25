"""Settings page: sender identity, targets, scoring weights, integrations, suppression, backup."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header, status_badge_html
from radar.config import PROJECT_ROOT
from radar.crm.suppression import add_suppression_record
from radar.discovery.csv_importer import import_csv_content
from radar.integrations.gmail import is_gmail_sdk_installed
from radar.models import SenderProfile
from radar.outreach.composer import save_sender_profile
from radar.qualification.rules import ScoringConfig, load_scoring_config, save_scoring_config


def render_settings(ctx: AppContext) -> None:
    page_header(
        "Settings",
        "Persist sender identity, niche defaults, scoring weights, suppression rules, campaigns, and backups.",
    )

    tab_id, tab_score, tab_int, tab_sup, tab_camp, tab_data = st.tabs(
        [
            "Identity & defaults",
            "Scoring rules",
            "Email & AI status",
            "Suppression list",
            "Campaigns",
            "Backup & demo data",
        ]
    )

    # ------------------------------------------------------------------
    # Tab 1: Sender & Business Identity
    # ------------------------------------------------------------------
    with tab_id:
        sender = ctx.sender_profile
        with st.form("sender_profile_form"):
            c1, c2 = st.columns(2)
            with c1:
                s_name = st.text_input("Your name *", value=sender.sender_name)
                s_email = st.text_input("Reply-to business email *", value=sender.sender_email)
                s_phone = st.text_input("Phone number (optional)", value=sender.sender_phone)
                s_biz = st.text_input("Business / trading name (optional)", value=sender.business_name)
                s_loc = st.text_input("Your location", value=sender.sender_location)
            with c2:
                d_ind = st.text_input("Default target industry", value=sender.default_industry)
                d_country = st.text_input("Default country", value=sender.default_country)
                t_loc = st.text_input("Geographic target", value=sender.target_location)
                s_pos = st.text_area("Positioning statement", value=sender.positioning, height=110)
                s_unsub = st.text_input("Plain-text opt-out footer", value=sender.unsubscribe_note)
            if st.form_submit_button("Save identity & defaults", type="primary"):
                updated = SenderProfile(
                    sender_name=s_name,
                    sender_email=s_email,
                    sender_phone=s_phone,
                    business_name=s_biz,
                    positioning=s_pos,
                    sender_location=s_loc,
                    default_industry=d_ind,
                    default_country=d_country,
                    target_location=t_loc,
                    unsubscribe_note=s_unsub,
                )
                save_sender_profile(ctx.repo, updated)
                st.success("Saved sender identity and defaults to SQLite settings.")

    # ------------------------------------------------------------------
    # Tab 2: Scoring configuration
    # ------------------------------------------------------------------
    with tab_score:
        cfg = load_scoring_config(ctx.repo)
        st.caption(
            "Adjust experimental qualification weights and thresholds. Scores are normalized to 0–100 "
            "and never use protected or sensitive personal attributes."
        )
        with st.form("scoring_cfg_form"):
            w1, w2, w3 = st.columns(3)
            with w1:
                w_ind = st.number_input("Matches target industry", 0, 100, cfg.weight_target_industry)
                w_ca = st.number_input("Regular courses/admissions", 0, 100, cfg.weight_courses_admissions)
            with w2:
                w_web = st.number_input("Discoverable website", 0, 100, cfg.weight_website)
                w_con = st.number_input("Public business contact", 0, 100, cfg.weight_public_contact)
            with w3:
                w_enq = st.number_input("Observable enquiry workflow", 0, 100, cfg.weight_enquiry_workflow)
                w_opp = st.number_input("Workflow opportunity", 0, 100, cfg.weight_workflow_opportunity)

            t1, t2, t3 = st.columns(3)
            with t1:
                th_high = st.number_input("High priority threshold", 0, 100, cfg.high_priority_threshold)
            with t2:
                th_med = st.number_input("Medium priority threshold", 0, 100, cfg.medium_priority_threshold)
            with t3:
                th_low = st.number_input("Low priority threshold", 0, 100, cfg.low_priority_threshold)

            pos_kw = st.text_area(
                "Target industry keywords (comma-separated)",
                value=", ".join(cfg.target_industry_keywords),
                height=80,
            )
            neg_kw = st.text_area(
                "Out-of-niche keywords (comma-separated)",
                value=", ".join(cfg.negative_industry_keywords),
                height=60,
            )
            if st.form_submit_button("Save scoring configuration", type="primary"):
                if not (th_high >= th_med >= th_low):
                    st.error("Thresholds must satisfy: High ≥ Medium ≥ Low.")
                else:
                    new_cfg = ScoringConfig(
                        weight_target_industry=int(w_ind),
                        weight_courses_admissions=int(w_ca),
                        weight_website=int(w_web),
                        weight_public_contact=int(w_con),
                        weight_enquiry_workflow=int(w_enq),
                        weight_workflow_opportunity=int(w_opp),
                        high_priority_threshold=int(th_high),
                        medium_priority_threshold=int(th_med),
                        low_priority_threshold=int(th_low),
                        target_industry_keywords=[k.strip().lower() for k in pos_kw.split(",") if k.strip()],
                        negative_industry_keywords=[k.strip().lower() for k in neg_kw.split(",") if k.strip()],
                    )
                    save_scoring_config(ctx.repo, new_cfg)
                    st.success(
                        f"Saved scoring rules (raw weight sum: {new_cfg.max_total_score}, normalized to 100)."
                    )

    # ------------------------------------------------------------------
    # Tab 3: Email & AI Provider Status (secrets stay in .env!)
    # ------------------------------------------------------------------
    with tab_int:
        st.subheader("Gmail API OAuth (optional)")
        st.caption("Secrets and OAuth files are read strictly from `.env` and never stored in SQLite or Git.")
        gsum = ctx.config.gmail.public_summary()
        sdk_ok = is_gmail_sdk_installed()
        st.markdown(
            status_badge_html("Gmail SDK installed" if sdk_ok else "Gmail SDK not installed", "good" if sdk_ok else "neutral"),
            unsafe_allow_html=True,
        )
        st.json({**gsum, "gmail_sdk_installed": sdk_ok})
        st.caption(ctx.gmail_provider.status_message())
        if sdk_ok and gsum["credentials_file_exists"]:
            if st.button("Authorize Gmail OAuth (opens local browser)"):
                ok, msg = ctx.gmail_provider.authorize_interactive()
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)

        st.markdown("---")
        st.subheader("Optional OpenAI-compatible AI provider")
        lsum = ctx.config.llm.public_summary()
        st.markdown(
            status_badge_html(
                "MODE B configured" if lsum["configured"] else "MODE A (no AI API required)",
                "info" if lsum["configured"] else "neutral",
            ),
            unsafe_allow_html=True,
        )
        st.json(lsum)
        st.caption(
            "Configure `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` in `.env` "
            "to enable optional MODE B enhancements. Restart Streamlit after editing `.env`."
        )

    # ------------------------------------------------------------------
    # Tab 4: Suppression List
    # ------------------------------------------------------------------
    with tab_sup:
        st.markdown("Suppressed emails and domains (including subdomains) are blocked from entering the sending workflow.")
        with st.form("add_suppression_form", clear_on_submit=True):
            c1, c2, c3 = st.columns([1.6, 1.6, 2.0])
            sup_email = c1.text_input("Email address")
            sup_domain = c2.text_input("Business domain")
            sup_reason = c3.text_input("Reason", value="Opt-out / do not contact")
            if st.form_submit_button("Add suppression rule", type="primary"):
                try:
                    res = add_suppression_record(
                        ctx.repo,
                        email=sup_email,
                        business_domain=sup_domain,
                        reason=sup_reason,
                    )
                    st.success(
                        f"Added suppression #{res['id']} (marked {res['leads_marked_dnc']} matching lead(s) DO_NOT_CONTACT)."
                    )
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        records = ctx.repo.list_suppressions()
        if records:
            st.dataframe(pd.DataFrame(records), width="stretch", hide_index=True)
            del_id = st.selectbox(
                "Remove suppression record (only if added in error)",
                options=[int(r["id"]) for r in records],
                format_func=lambda rid: next(
                    f"#{r['id']} · {r['email'] or r['business_domain']} ({r['reason']})"
                    for r in records
                    if int(r["id"]) == rid
                ),
            )
            confirm_rm = st.checkbox("Confirm removing this suppression rule", value=False)
            if st.button("Remove selected suppression", disabled=not confirm_rm):
                ctx.repo.delete_suppression(int(del_id))
                st.info(f"Removed suppression #{del_id}.")
                st.rerun()
        else:
            st.caption("Suppression list is currently empty.")

    # ------------------------------------------------------------------
    # Tab 5: Campaigns
    # ------------------------------------------------------------------
    with tab_camp:
        with st.form("create_campaign_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                c_name = st.text_input("Campaign name *")
                c_ind = st.text_input("Industry", value=ctx.sender_profile.default_industry)
            with c2:
                c_loc = st.text_input("Target location", value=ctx.sender_profile.target_location)
                c_desc = st.text_input("Description")
            if st.form_submit_button("Create campaign", type="primary"):
                if not c_name.strip():
                    st.error("Campaign name is required.")
                elif ctx.repo.get_campaign_by_name(c_name.strip()):
                    st.error("A campaign with that name already exists.")
                else:
                    cid = ctx.repo.create_campaign(c_name, c_ind, c_loc, c_desc)
                    st.success(f"Created campaign #{cid}: {c_name.strip()}")
                    st.rerun()

        camps = ctx.repo.list_campaigns()
        if camps:
            st.dataframe(pd.DataFrame(camps), width="stretch", hide_index=True)
        else:
            st.caption("No campaigns created yet.")

    # ------------------------------------------------------------------
    # Tab 6: Backup & Fictional Demo Dataset
    # ------------------------------------------------------------------
    with tab_data:
        st.subheader("SQLite database backup")
        st.caption(f"Database file: `{ctx.config.db_path}`")
        if st.button("Prepare consistent database snapshot"):
            st.session_state["db_backup_bytes"] = ctx.db.copy_file_bytes()
        if "db_backup_bytes" in st.session_state:
            st.download_button(
                "Download radar_backup.db",
                data=st.session_state["db_backup_bytes"],
                file_name="radar_backup.db",
                mime="application/octet-stream",
            )

        st.markdown("---")
        st.subheader("Fictional demo dataset")
        demo_count = ctx.repo.count_demo_leads()
        st.caption(
            f"Currently stored fictional demo leads: **{demo_count}**. "
            "Demo records use `.example` domains and `is_demo = 1`, and are excluded from Overview metrics by default."
        )
        demo_csv = PROJECT_ROOT / "data" / "demo_fictional_leads.csv"
        c_load, c_del = st.columns(2)
        if c_load.button("Load fictional demo dataset", disabled=not demo_csv.exists()):
            report = import_csv_content(
                ctx.repo,
                demo_csv.read_bytes(),
                source_type="demo_dataset",
                mark_as_demo=True,
            )
            st.success(
                f"Demo dataset processed: {report.imported_count} imported, "
                f"{report.exact_duplicate_count + report.ambiguous_duplicate_count} already present."
            )
            st.rerun()
        if c_del.button("Delete all fictional demo leads", disabled=demo_count == 0):
            removed = ctx.repo.delete_demo_leads()
            st.info(f"Removed {removed} fictional demo lead(s).")
            st.rerun()
