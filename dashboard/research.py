"""Lead Research page: robots-safe website fetch, evidence view, and explainable scoring."""

from __future__ import annotations

import json
import pandas as pd
import streamlit as st

from dashboard.context import AppContext
from dashboard.theme import page_header, status_badge_html
from radar.qualification.scoring import score_and_persist_lead, score_lead
from radar.research.researcher import research_lead
from radar.research.website_fetcher import WebsiteFetcher


def render_research(ctx: AppContext) -> None:
    page_header(
        "Lead research & qualification",
        "Inspect permitted public websites, review source-backed observations vs hypotheses, and see transparent scoring reasons.",
    )

    leads = ctx.repo.list_leads(include_demo=True, limit=1000)
    if not leads:
        st.info("No leads available yet. Add or import leads in **Lead discovery** first.")
        return

    labels = {
        int(l["id"]): f"#{l['id']} · {l['business_name']} ({l['qualification_score']}/100 · {l['research_status']})"
        + (" [DEMO]" if l["is_demo"] else "")
        for l in leads
    }
    selected_id = st.selectbox(
        "Select a lead to research or inspect",
        options=list(labels.keys()),
        format_func=lambda lid: labels[lid],
        key="research_lead_select",
    )
    lead = ctx.repo.get_lead(int(selected_id))
    if not lead:
        st.error("Selected lead could not be loaded.")
        return

    # Profile summary card
    c1, c2, c3 = st.columns([2.2, 1.3, 1.2])
    with c1:
        st.subheader(lead["business_name"])
        loc = ", ".join(filter(None, [lead.get("city"), lead.get("state"), lead.get("country")]))
        st.markdown(
            f"**Industry:** {lead.get('industry', '')}"
            + (f" — {lead['sub_industry']}" if lead.get("sub_industry") else "")
            + f"  \n**Location:** {loc or 'Not recorded'}"
            + f"  \n**Website:** {lead.get('website') or 'None'}"
            + f"  \n**Public email:** {lead.get('public_email') or 'None'}"
            + f"  \n**Public phone:** {lead.get('public_phone') or 'None'}"
        )
    with c2:
        st.metric("Qualification score", f"{lead['qualification_score']}/100")
        tone = (
            "good"
            if lead["qualification_status"] == "High priority"
            else "info"
            if lead["qualification_status"] == "Medium priority"
            else "warning"
            if lead["qualification_status"] == "Needs manual review"
            else "neutral"
        )
        st.markdown(status_badge_html(lead["qualification_status"], tone), unsafe_allow_html=True)
    with c3:
        st.metric("Research status", lead["research_status"])
        st.caption(f"Last researched: {lead.get('last_researched_at') or 'Never'}")
        if lead.get("last_research_error"):
            st.caption(f"Last issue: {lead['last_research_error'][:140]}")

    # Actions
    st.markdown("#### Actions")
    a1, a2, a3, a4 = st.columns([1.4, 1.3, 1.3, 2.0])
    use_cache = a4.checkbox("Use HTTP cache if available", value=True, key="research_use_cache")
    if a1.button("Run website research", type="primary", disabled=not bool(lead.get("website"))):
        with st.spinner("Checking robots.txt and fetching permitted public pages..."):
            fetcher = WebsiteFetcher(ctx.config.research, repo=ctx.repo)
            res = research_lead(
                ctx.repo,
                int(lead["id"]),
                fetcher,
                llm_provider=ctx.llm_provider,
                use_cache=use_cache,
            )
            score_and_persist_lead(ctx.repo, int(lead["id"]))
        if res.status in ("COMPLETED", "PARTIAL"):
            st.success(
                f"Research {res.status}: fetched {res.pages_fetched} page(s) "
                f"({res.used_cache_pages} cached), stored {res.observations_stored} observation(s) "
                f"and {res.hypotheses_stored} hypothesis/hypotheses ({res.summary_mode})."
            )
            for err in res.errors:
                st.warning(err)
        else:
            st.warning(f"Research status: {res.status}. {' '.join(res.errors)}")
        st.rerun()

    if a2.button("Re-score lead"):
        bd = score_and_persist_lead(ctx.repo, int(lead["id"]))
        st.success(f"Updated score: {bd.total_score}/100 ({bd.category}).")
        st.rerun()

    if a3.button("Clear page cache"):
        cleared = ctx.repo.clear_http_cache()
        st.info(f"Cleared {cleared} cached page(s).")

    st.caption(
        f"Research mode: **{'MODE B — ' + ctx.llm_provider.provider_label if ctx.llm_provider.is_configured else 'MODE A — Deterministic (no AI key needed)'}**. "
        "Note: `.example` demo domains do not resolve publicly and are expected to fail fetch safely."
    )

    st.markdown("---")
    records = ctx.repo.list_research_records(int(lead["id"]))

    # Qualification breakdown
    st.subheader("Qualification breakdown")
    raw_bd = lead.get("score_breakdown_json") or "{}"
    try:
        parsed_bd = json.loads(raw_bd)
    except json.JSONDecodeError:
        parsed_bd = {}
    if parsed_bd.get("dimensions"):
        bd_dict = parsed_bd
    else:
        bd_dict = score_lead(lead, records).to_dict()

    st.caption(bd_dict.get("disclaimer", ""))
    if bd_dict.get("needs_manual_review") and bd_dict.get("manual_review_reason"):
        st.warning(bd_dict["manual_review_reason"])

    dim_rows = [
        {
            "Dimension": d["dimension"],
            "Score": f"{d['score']}/{d['max_score']}",
            "Reason": d["reason"],
            "Evidence URLs": ", ".join(d.get("evidence_urls", [])),
        }
        for d in bd_dict.get("dimensions", [])
    ]
    st.dataframe(pd.DataFrame(dim_rows), width="stretch", hide_index=True)

    st.markdown("---")
    if lead.get("research_summary"):
        st.subheader("Research summary")
        st.text(lead["research_summary"])

    obs_recs = [r for r in records if r["record_type"] == "observation"]
    hyp_recs = [r for r in records if r["record_type"] == "hypothesis"]
    page_recs = [r for r in records if r["record_type"] == "page"]

    t_obs, t_hyp, t_pages = st.tabs(
        [
            f"Verified observations ({len(obs_recs)})",
            f"Hypotheses to verify ({len(hyp_recs)})",
            f"Fetched page excerpts ({len(page_recs)})",
        ]
    )

    with t_obs:
        if obs_recs:
            st.dataframe(
                pd.DataFrame(obs_recs)[["page_kind", "confidence", "observation", "evidence", "page_url", "created_at"]],
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No verified website observations stored yet.")

    with t_hyp:
        if hyp_recs:
            st.caption("Hypotheses are possibilities to explore politely — never state them as proven facts.")
            st.dataframe(
                pd.DataFrame(hyp_recs)[["confidence", "observation", "evidence", "page_url"]],
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No hypotheses recorded yet.")

    with t_pages:
        if page_recs:
            for rec in page_recs:
                with st.expander(f"[{rec['page_kind']}] {rec['page_title'] or rec['page_url']}"):
                    st.markdown(f"**Source URL:** `{rec['page_url']}`")
                    st.text(rec["extracted_content"] or "(empty)")
        else:
            st.caption("No pages fetched yet.")
