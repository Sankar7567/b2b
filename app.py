"""RADAR Streamlit application entrypoint."""

from __future__ import annotations

import streamlit as st

from dashboard.context import build_context
from dashboard.leads import render_leads
from dashboard.outreach import render_outreach
from dashboard.overview import render_overview
from dashboard.pipeline import render_pipeline
from dashboard.research import render_research
from dashboard.settings import render_settings
from dashboard.theme import inject_theme

st.set_page_config(
    page_title="RADAR — B2B Customer Acquisition",
    page_icon="📡",
    layout="wide",
    initial_sidebar_state="expanded",
)


def main() -> None:
    inject_theme()
    ctx = build_context()

    with st.sidebar:
        st.markdown('<div class="radar-brand">RADAR</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="radar-subtitle">Research · Analyse · Discover · Approach · Respond</div>',
            unsafe_allow_html=True,
        )
        page = st.radio(
            "Navigation",
            options=[
                "Overview",
                "Lead discovery",
                "Lead research",
                "Outreach",
                "CRM pipeline",
                "Settings",
            ],
            label_visibility="collapsed",
        )
        st.markdown("---")
        llm_state = "MODE B (AI ready)" if ctx.llm_provider.is_configured else "MODE A (No AI needed)"
        gmail_state = "Gmail ready" if ctx.gmail_provider.is_configured else "Local .eml export"
        st.caption(f"**AI:** {llm_state}")
        st.caption(f"**Email:** {gmail_state}")
        st.caption(f"**DB:** `{ctx.config.db_path.name}`")

    if page == "Overview":
        render_overview(ctx)
    elif page == "Lead discovery":
        render_leads(ctx)
    elif page == "Lead research":
        render_research(ctx)
    elif page == "Outreach":
        render_outreach(ctx)
    elif page == "CRM pipeline":
        render_pipeline(ctx)
    elif page == "Settings":
        render_settings(ctx)


if __name__ == "__main__":
    main()
