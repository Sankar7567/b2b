"""Lead Discovery page: public OSM discovery, CSV import/export, manual entry, duplicate review."""

from __future__ import annotations

import json
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header
from radar.config import PROJECT_ROOT
from radar.discovery.base import DiscoveryQuery
from radar.discovery.csv_importer import (
    LEAD_FIELDS,
    build_column_mapping,
    export_leads_to_csv,
    import_csv_content,
    preview_csv_content,
)
from radar.discovery.deduplication import resolve_duplicate_review
from radar.discovery.manual_import import create_single_lead
from radar.discovery.coordinator import DiscoveryCoordinator, DiscoveryConfig
from radar.discovery.osm_discovery import (
    DEFAULT_KEYWORDS,
    DEFAULT_TARGET_STATES,
    STATE_TO_CITIES,
    OSMDiscoveryProvider,
    discover_and_import_leads,
)
from radar.industry.profiles import (
    DEFAULT_PROFILES,
    load_industry_profiles,
    profile_for_key,
)


def render_leads(ctx: AppContext) -> None:
    page_header(
        "Lead discovery",
        "Discover real coaching & training institutes from public OpenStreetMap sources, filter by qualification & contact verification, import CSVs, and export prospects.",
    )

    tab_public, tab_browse, tab_csv, tab_manual, tab_dups = st.tabs(
        [
            "Public discovery",
            "Search & export",
            "CSV import",
            "Add lead manually",
            "Duplicate review queue",
        ]
    )

    campaigns = ctx.repo.list_campaigns()
    camp_options = {"(No campaign)": None} | {f"{c['name']} (#{c['id']})": int(c["id"]) for c in campaigns}

    # ------------------------------------------------------------------
    # Tab 1: Automated Public Lead Discovery (OpenStreetMap Overpass + Photon)
    # ------------------------------------------------------------------
    with tab_public:
        st.markdown(
            "Discovers real businesses from free, unauthenticated public **OpenStreetMap** APIs "
            "(Overpass API & Photon POI search). No search-engine scraping, no CAPTCHA bypass, "
            "and no guessed email addresses."
        )
        all_states = sorted(STATE_TO_CITIES.keys())
        default_states = [s for s in DEFAULT_TARGET_STATES if s in all_states]

        p1, p2 = st.columns(2)
        with p1:
            profiles = load_industry_profiles()
            profile_keys = list(profiles.keys())
            default_profile_key = (
                ctx.sender_profile.default_industry
                if ctx.sender_profile.default_industry in profile_keys
                else "education_coaching"
            )
            disc_profile_key = st.selectbox(
                "Industry profile",
                options=profile_keys,
                format_func=lambda k: profiles[k].name,
                index=profile_keys.index(default_profile_key),
                key="pub_disc_profile",
            )
            disc_profile = profiles[disc_profile_key]
            disc_industry = st.text_input(
                "Target industry",
                value=disc_profile.name,
                key="pub_disc_industry",
            )
            disc_keywords_default = ", ".join(
                disc_profile.discovery_keywords or DEFAULT_KEYWORDS
            )
            selected_states = st.multiselect(
                "States (configurable for national expansion)",
                options=all_states,
                default=default_states,
                key="pub_disc_states",
            )
            available_cities = [
                city for s in selected_states for city in STATE_TO_CITIES.get(s, [])
            ]
            default_cities = [
                c for c in ("Hyderabad", "Visakhapatnam", "Vijayawada", "Guntur", "Tirupati")
                if c in available_cities
            ] or available_cities[:3]
            selected_cities = st.multiselect(
                "Cities",
                options=available_cities,
                default=default_cities,
                key="pub_disc_cities",
            )

        with p2:
            disc_keywords = st.text_area(
                "Business keywords (comma-separated)",
                value=disc_keywords_default,
                height=90,
                key="pub_disc_keywords",
            )
            max_prospects = st.slider(
                "Maximum prospects to collect",
                min_value=5,
                max_value=100,
                value=30,
                step=5,
                key="pub_disc_max",
            )
            prioritize_contacts = st.checkbox(
                "Prioritise businesses with websites & publicly listed email addresses",
                value=True,
                key="pub_disc_prio",
            )
            auto_research = st.checkbox(
                "Auto-research official websites (robots.txt safe; extracts verified emails & courses)",
                value=True,
                key="pub_disc_research",
            )
            disc_camp = st.selectbox(
                "Assign discovered leads to campaign",
                list(camp_options.keys()),
                key="pub_disc_camp",
            )

        if st.button(
            "Run public discovery",
            type="primary",
            disabled=not bool(selected_cities),
            key="run_pub_disc_btn",
        ):
            kw_list = [k.strip() for k in disc_keywords.split(",") if k.strip()]
            status_box = st.empty()
            with st.spinner("Searching public OpenStreetMap sources..."):
                report = discover_and_import_leads(
                    ctx.repo,
                    cities=selected_cities,
                    industry=disc_industry.strip() or disc_profile.name,
                    sub_industry="",
                    keywords=kw_list,
                    max_prospects=int(max_prospects),
                    prioritize_websites_and_emails=prioritize_contacts,
                    auto_research_websites=auto_research,
                    research_config=ctx.config.research,
                    campaign_id=camp_options[disc_camp],
                    industry_profile=disc_profile_key,
                    business_category=disc_profile.business_categories[0]
                    if disc_profile.business_categories
                    else "",
                    progress_cb=lambda msg: status_box.caption(msg),
                )
            status_box.empty()
            st.session_state["last_pub_discovery"] = report

        pub_report = st.session_state.get("last_pub_discovery")
        if pub_report is not None:
            st.subheader("Last public discovery run")
            m = st.columns(5)
            m[0].metric("Discovered", pub_report.discovered)
            m[1].metric("Newly imported", pub_report.imported)
            m[2].metric("Duplicates skipped", pub_report.duplicates_skipped)
            m[3].metric("Websites researched", pub_report.researched)
            m[4].metric("Verified emails", pub_report.verified_emails_found)
            if pub_report.errors:
                with st.expander(f"Source warnings ({len(pub_report.errors)})", expanded=False):
                    for err in pub_report.errors[:20]:
                        st.warning(err)

        st.markdown("---")
        real_leads_now = ctx.repo.list_leads(include_demo=False, limit=1000)
        no_email_leads = [l for l in real_leads_now if not (l.get("public_email") or "").strip()]
        st.caption(
            f"Real (non-demo) businesses in database: **{len(real_leads_now)}** "
            f"({len(real_leads_now) - len(no_email_leads)} with email, {len(no_email_leads)} without email)."
        )
        c_save_csv, c_dl_csv, c_dl_no_email = st.columns([1.6, 1.3, 1.3])
        if c_save_csv.button("Save real leads & no-email CSVs", disabled=not real_leads_now):
            csv_text = export_leads_to_csv(real_leads_now)
            out_path = PROJECT_ROOT / "data" / "discovered_leads.csv"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(csv_text, encoding="utf-8")
            no_email_path = PROJECT_ROOT / "data" / "leads_without_email.csv"
            no_email_path.write_text(export_leads_to_csv(no_email_leads), encoding="utf-8")
            st.success(
                f"Exported {len(real_leads_now)} real lead(s) to `{out_path}` "
                f"and {len(no_email_leads)} without email to `{no_email_path}`."
            )
        if real_leads_now:
            c_dl_csv.download_button(
                "Download discovered_leads.csv",
                data=export_leads_to_csv(real_leads_now).encode("utf-8"),
                file_name="discovered_leads.csv",
                mime="text/csv",
                key="dl_pub_discovered_csv",
            )
        if no_email_leads:
            c_dl_no_email.download_button(
                "Download leads_without_email.csv",
                data=export_leads_to_csv(no_email_leads).encode("utf-8"),
                file_name="leads_without_email.csv",
                mime="text/csv",
                key="dl_no_email_csv",
            )

    # ------------------------------------------------------------------
    # Tab 2: Search, Filter & Export
    # ------------------------------------------------------------------
    with tab_browse:
        c1, c2, c3, c4 = st.columns([2.0, 1.2, 1.2, 1.2])
        with c1:
            search = st.text_input("Search name, domain, email", key="leads_search")
        with c2:
            city_filter = st.text_input("City", key="leads_city")
        with c3:
            state_filter = st.text_input("State", key="leads_state")
        with c4:
            industry = st.text_input("Industry / category", key="leads_ind")

        c5, c6, c7, c8 = st.columns([1.3, 1.3, 1.4, 1.0])
        with c5:
            priority_filter = st.multiselect(
                "Priority tier",
                options=["HIGH", "MEDIUM", "LOW"],
                default=[],
                key="leads_prio_filter",
            )
        with c6:
            email_avail = st.selectbox(
                "Email availability",
                ["all", "with_email", "without_email"],
                format_func=lambda v: {
                    "all": "All leads",
                    "with_email": "Has email",
                    "without_email": "No email (manual review)",
                }[v],
                key="leads_email_avail",
            )
        with c7:
            verif_filter = st.multiselect(
                "Contact verification",
                options=["verified_website_page", "listed_public_source", "unverified_manual", "missing"],
                default=[],
                key="leads_verif_filter",
            )
        with c8:
            include_demo = st.checkbox("Include demo", value=False, key="leads_inc_demo")

        c9, c10, c11 = st.columns([1.6, 1.4, 1.4])
        with c9:
            camp_choice = st.selectbox("Campaign", list(camp_options.keys()), key="leads_camp_filter")
        with c10:
            min_score = st.slider("Minimum score", 0, 100, 0, key="leads_min_score")
        with c11:
            research_filter = st.selectbox(
                "Research status",
                ["", "NOT_STARTED", "COMPLETED", "PARTIAL", "BLOCKED_ROBOTS", "FAILED", "NO_WEBSITE"],
                format_func=lambda v: "Any" if v == "" else v,
                key="leads_res_filter",
            )

        leads = ctx.repo.list_leads(
            search=search,
            city=city_filter,
            state=state_filter,
            industry=industry,
            priority_tiers=priority_filter or None,
            verification_statuses=verif_filter or None,
            has_email=email_avail,
            campaign_id=camp_options[camp_choice],
            min_score=min_score,
            include_demo=include_demo,
            research_status=research_filter,
            limit=1000,
        )

        st.caption(f"Showing **{len(leads)}** lead(s).")
        if leads:
            display_cols = [
                "id",
                "business_name",
                "sub_industry",
                "city",
                "state",
                "website",
                "public_email",
                "public_phone",
                "contact_verification_status",
                "priority_tier",
                "qualification_score",
                "lifecycle_status",
                "source_type",
                "is_demo",
            ]
            df = pd.DataFrame(leads)
            existing_cols = [c for c in display_cols if c in df.columns]
            st.dataframe(df[existing_cols], width="stretch", hide_index=True)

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
    # Tab 3: CSV Import with Column Mapping & Preview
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
    # Tab 4: Manual Lead Creation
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
    # Tab 5: Duplicate Review Queue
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
