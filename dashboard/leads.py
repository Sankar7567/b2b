"""Lead Discovery page: CSV import + mapping, manual entry, duplicate review, search/export."""

from __future__ import annotations

import json
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header
from radar.discovery.csv_importer import (
    LEAD_FIELDS,
    build_column_mapping,
    export_leads_to_csv,
    import_csv_content,
    preview_csv_content,
)
from radar.discovery.deduplication import resolve_duplicate_review
from radar.discovery.manual_import import create_single_lead


def render_leads(ctx: AppContext) -> None:
    page_header(
        "Lead discovery",
        "Import leads from CSV with validation, add prospects manually, review ambiguous duplicates, and export filtered lists.",
    )

    tab_browse, tab_csv, tab_manual, tab_dups = st.tabs(
        ["Search & export", "CSV import", "Add lead manually", "Duplicate review queue"]
    )

    campaigns = ctx.repo.list_campaigns()
    camp_options = {"(No campaign)": None} | {f"{c['name']} (#{c['id']})": int(c["id"]) for c in campaigns}

    # ------------------------------------------------------------------
    # Tab 1: Search, Filter & Export
    # ------------------------------------------------------------------
    with tab_browse:
        c1, c2, c3, c4 = st.columns([2.2, 1.4, 1.4, 1.4])
        with c1:
            search = st.text_input("Search name, domain, email, city", key="leads_search")
        with c2:
            location = st.text_input("Location filter (city/state)", key="leads_loc")
        with c3:
            industry = st.text_input("Industry filter", key="leads_ind")
        with c4:
            include_demo = st.checkbox("Include demo leads", value=True, key="leads_inc_demo")

        c5, c6, c7 = st.columns([1.6, 1.4, 1.4])
        with c5:
            camp_choice = st.selectbox("Campaign", list(camp_options.keys()), key="leads_camp_filter")
        with c6:
            min_score = st.slider("Minimum score", 0, 100, 0, key="leads_min_score")
        with c7:
            research_filter = st.selectbox(
                "Research status",
                ["", "NOT_STARTED", "COMPLETED", "PARTIAL", "BLOCKED_ROBOTS", "FAILED", "NO_WEBSITE"],
                format_func=lambda v: "Any" if v == "" else v,
                key="leads_res_filter",
            )

        leads = ctx.repo.list_leads(
            search=search,
            location=location,
            industry=industry,
            campaign_id=camp_options[camp_choice],
            min_score=min_score,
            include_demo=include_demo,
            research_status=research_filter,
        )

        st.caption(f"Showing **{len(leads)}** lead(s).")
        if leads:
            display_cols = [
                "id",
                "business_name",
                "sub_industry",
                "city",
                "state",
                "domain",
                "public_email",
                "qualification_score",
                "qualification_status",
                "lifecycle_status",
                "research_status",
                "is_demo",
            ]
            df = pd.DataFrame(leads)
            st.dataframe(df[display_cols], width="stretch", hide_index=True)

            csv_bytes = export_leads_to_csv(leads).encode("utf-8")
            st.download_button(
                "Export filtered leads to CSV",
                data=csv_bytes,
                file_name="radar_leads_export.csv",
                mime="text/csv",
                help="Spreadsheet formula characters (=, +, -, @) are neutralized automatically.",
            )
        else:
            st.info("No leads match the current filters.")

    # ------------------------------------------------------------------
    # Tab 2: CSV Import with Column Mapping & Preview
    # ------------------------------------------------------------------
    with tab_csv:
        st.markdown(
            "Upload a CSV of publicly sourced business records. Every row is validated and accounted "
            "for — invalid rows and duplicates are reported explicitly, never silently dropped."
        )
        uploaded = st.file_uploader("Upload CSV file", type=["csv"], key="csv_upload")
        if uploaded is not None:
            raw_bytes = uploaded.getvalue()
            headers, preview_rows, total_rows = preview_csv_content(raw_bytes, max_preview_rows=8)
            if not headers:
                st.error("The uploaded CSV appears empty or has no header row.")
            else:
                st.caption(f"Detected **{total_rows}** non-empty row(s) and **{len(headers)}** column(s).")
                st.dataframe(pd.DataFrame(preview_rows), width="stretch", hide_index=True)

                st.subheader("Column mapping")
                suggested = build_column_mapping(headers)
                choices = ["(skip)"] + headers
                mapping: dict[str, str] = {}
                cols = st.columns(3)
                for idx, field_name in enumerate(LEAD_FIELDS):
                    with cols[idx % 3]:
                        default_col = suggested.get(field_name, "(skip)")
                        default_idx = choices.index(default_col) if default_col in choices else 0
                        selected = st.selectbox(
                            f"{field_name}{' *' if field_name == 'business_name' else ''}",
                            choices,
                            index=default_idx,
                            key=f"map_{field_name}",
                        )
                        if selected != "(skip)":
                            mapping[field_name] = selected

                o1, o2 = st.columns(2)
                with o1:
                    import_camp = st.selectbox(
                        "Assign imported leads to campaign",
                        list(camp_options.keys()),
                        key="csv_import_camp",
                    )
                with o2:
                    mark_demo = st.checkbox(
                        "Mark all imported rows as fictional demo data",
                        value=False,
                        key="csv_mark_demo",
                    )

                if st.button("Run CSV import", type="primary"):
                    report = import_csv_content(
                        ctx.repo,
                        raw_bytes,
                        column_mapping=mapping,
                        default_industry=ctx.sender_profile.default_industry,
                        default_country=ctx.sender_profile.default_country,
                        campaign_id=camp_options[import_camp],
                        mark_as_demo=mark_demo,
                    )
                    st.session_state["last_import_report"] = report

        report = st.session_state.get("last_import_report")
        if report is not None:
            st.subheader("Last import summary")
            for w in report.warnings:
                st.warning(w)
            s = st.columns(5)
            s[0].metric("Total rows", report.total_rows)
            s[1].metric("Imported", report.imported_count)
            s[2].metric("Exact duplicates", report.exact_duplicate_count)
            s[3].metric("Ambiguous duplicates", report.ambiguous_duplicate_count)
            s[4].metric("Invalid rows", report.invalid_count)

            row_dicts = [
                {
                    "row": r.row_number,
                    "business_name": r.business_name,
                    "status": r.status,
                    "errors": "; ".join(r.errors),
                    "signals": "; ".join(r.signals),
                    "warnings": "; ".join(r.warnings),
                }
                for r in report.row_results
            ]
            if row_dicts:
                st.dataframe(pd.DataFrame(row_dicts), width="stretch", hide_index=True)

    # ------------------------------------------------------------------
    # Tab 3: Manual Lead Creation
    # ------------------------------------------------------------------
    with tab_manual:
        with st.form("manual_lead_form", clear_on_submit=False):
            c1, c2 = st.columns(2)
            with c1:
                b_name = st.text_input("Business name *")
                b_ind = st.text_input("Industry", value=ctx.sender_profile.default_industry)
                b_sub = st.text_input("Sub-industry / exam focus", placeholder="e.g., JEE / NEET, GATE, Python")
                b_web = st.text_input("Official website", placeholder="https://example.in")
                b_email = st.text_input("Public business email", placeholder="admissions@example.in")
                b_phone = st.text_input("Public phone", placeholder="+91 98XXXXXXXX")
            with c2:
                b_city = st.text_input("City")
                b_state = st.text_input("State")
                b_country = st.text_input("Country", value=ctx.sender_profile.default_country)
                b_person = st.text_input("Contact person (optional)")
                b_role = st.text_input("Contact role (optional)")
                b_source = st.text_input("Source URL (provenance)")
            b_camp = st.selectbox("Campaign", list(camp_options.keys()), key="manual_camp")
            b_notes = st.text_area("Notes", height=80)
            b_demo = st.checkbox("Mark as fictional demo record", value=False)
            submitted = st.form_submit_button("Create lead", type="primary")

        if submitted:
            res = create_single_lead(
                ctx.repo,
                {
                    "business_name": b_name,
                    "industry": b_ind,
                    "sub_industry": b_sub,
                    "website": b_web,
                    "public_email": b_email,
                    "public_phone": b_phone,
                    "city": b_city,
                    "state": b_state,
                    "country": b_country,
                    "contact_person": b_person,
                    "contact_role": b_role,
                    "source_url": b_source,
                    "source_type": "manual",
                    "notes": b_notes,
                    "campaign_id": camp_options[b_camp],
                    "is_demo": b_demo,
                },
                default_industry=ctx.sender_profile.default_industry,
                default_country=ctx.sender_profile.default_country,
            )
            if res["created"]:
                st.success(f"Created lead #{res['lead_id']}: {b_name.strip()}")
                for w in res["warnings"]:
                    st.warning(w)
            elif res["status"] == "invalid":
                for e in res["errors"]:
                    st.error(e)
            else:
                dup = res["duplicate"]
                st.warning(
                    f"Potential {dup.match_type} duplicate of '{dup.candidate_business_name}' "
                    f"(signals: {', '.join(dup.signals)}). Added to Duplicate review queue (#{res['review_id']})."
                )

    # ------------------------------------------------------------------
    # Tab 4: Duplicate Review Queue
    # ------------------------------------------------------------------
    with tab_dups:
        pending = ctx.repo.list_duplicate_reviews(status="pending")
        if not pending:
            st.success("No pending duplicate reviews.")
        else:
            st.caption(f"{len(pending)} pending duplicate record(s) awaiting human review.")
            for rev in pending:
                incoming = json.loads(rev["incoming_payload_json"])
                signals = json.loads(rev["match_signals_json"])
                label = (
                    f"[{rev['match_type'].upper()}] {incoming.get('business_name', '')} "
                    f"↔ {rev['candidate_business_name']} (#{rev['candidate_lead_id']})"
                )
                with st.expander(label, expanded=False):
                    col_a, col_b = st.columns(2)
                    with col_a:
                        st.markdown("**Incoming record**")
                        st.json(
                            {
                                "business_name": incoming.get("business_name"),
                                "domain": incoming.get("domain"),
                                "public_email": incoming.get("public_email"),
                                "city": incoming.get("city"),
                                "state": incoming.get("state"),
                                "notes": incoming.get("notes"),
                            }
                        )
                    with col_b:
                        st.markdown("**Existing lead in database**")
                        st.json(
                            {
                                "id": rev["candidate_lead_id"],
                                "business_name": rev["candidate_business_name"],
                                "domain": rev["candidate_domain"],
                                "public_email": rev["candidate_email"],
                                "city": rev["candidate_city"],
                                "state": rev["candidate_state"],
                            }
                        )
                    st.caption(f"Match signals: {', '.join(signals)}")
                    b1, b2, b3 = st.columns(3)
                    if b1.button("Skip duplicate", key=f"dup_skip_{rev['id']}"):
                        resolve_duplicate_review(ctx.repo, int(rev["id"]), "skip")
                        st.rerun()
                    if b2.button("Merge blank fields", key=f"dup_merge_{rev['id']}"):
                        resolve_duplicate_review(ctx.repo, int(rev["id"]), "merge_missing")
                        st.rerun()
                    if b3.button("Keep as separate lead", key=f"dup_keep_{rev['id']}"):
                        resolve_duplicate_review(ctx.repo, int(rev["id"]), "keep_separate")
                        st.rerun()
