"""Clean visual system, CSS styling, KPI cards, and status badges for RADAR."""

from __future__ import annotations

import html
import streamlit as st

# Reference palette tokens (light mode, validated).
SURFACE = "#ffffff"
PAGE_BG = "#f9f9f9"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
SERIES_BLUE = "#257de0"
GRIDLINE = "#e7e7e7"
BASELINE = "#c2c2c2"
BORDER = "rgba(11,11,11,0.10)"

STATUS_GOOD = "#0aac23"
STATUS_WARN = "#fbb315"
STATUS_SERIOUS = "#f18a59"
STATUS_CRITICAL = "#dc3c3d"


def inject_theme() -> None:
    st.markdown(
        f"""
        <style>
        .stApp {{
            background-color: {PAGE_BG};
            color: {TEXT_PRIMARY};
            font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
        }}
        section[data-testid="stSidebar"] {{
            background-color: {SURFACE};
            border-right: 1px solid {BORDER};
        }}
        .radar-brand {{
            font-size: 1.35rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            color: {TEXT_PRIMARY};
            margin-bottom: 0.15rem;
        }}
        .radar-subtitle {{
            font-size: 0.78rem;
            color: {TEXT_SECONDARY};
            margin-bottom: 1.0rem;
            line-height: 1.35;
        }}
        .radar-kpi {{
            background: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 10px;
            padding: 0.9rem 1rem;
            margin-bottom: 0.65rem;
            min-height: 112px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
        }}
        .radar-kpi-label {{
            font-size: 0.80rem;
            color: {TEXT_SECONDARY};
            margin-bottom: 0.25rem;
            font-weight: 500;
        }}
        .radar-kpi-value {{
            font-size: 1.65rem;
            font-weight: 600;
            color: {TEXT_PRIMARY};
            line-height: 1.15;
        }}
        .radar-kpi-note {{
            font-size: 0.75rem;
            color: {TEXT_SECONDARY};
            margin-top: 0.25rem;
        }}
        .radar-card {{
            background: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 10px;
            padding: 1rem 1.15rem;
            margin-bottom: 0.8rem;
        }}
        .radar-badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.18rem 0.55rem;
            border-radius: 999px;
            font-size: 0.75rem;
            font-weight: 500;
            color: {TEXT_PRIMARY};
            background: #f2f4f7;
            border: 1px solid {BORDER};
        }}
        .radar-dot {{
            width: 8px;
            height: 8px;
            border-radius: 50%;
            display: inline-block;
        }}
        .radar-page-header {{
            margin-bottom: 0.9rem;
        }}
        .radar-page-header h1 {{
            font-size: 1.6rem;
            font-weight: 700;
            color: {TEXT_PRIMARY};
            margin: 0;
        }}
        .radar-page-header p {{
            font-size: 0.92rem;
            color: {TEXT_SECONDARY};
            margin: 0.25rem 0 0 0;
        }}
        .radar-table-num {{
            font-variant-numeric: tabular-nums;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str) -> None:
    st.markdown(
        f"""
        <div class="radar-page-header">
            <h1>{html.escape(title)}</h1>
            <p>{html.escape(subtitle)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: str | int, note: str = "") -> None:
    note_html = f'<div class="radar-kpi-note">{html.escape(note)}</div>' if note else ""
    st.markdown(
        f"""
        <div class="radar-kpi">
            <div class="radar-kpi-label">{html.escape(label)}</div>
            <div class="radar-kpi-value">{html.escape(str(value))}</div>
            {note_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_badge_html(label: str, tone: str = "neutral") -> str:
    """Icon + text badge where color never carries state alone."""
    color_map = {
        "good": (STATUS_GOOD, "●"),
        "warning": (STATUS_WARN, "▲"),
        "serious": (STATUS_SERIOUS, "◆"),
        "critical": (STATUS_CRITICAL, "■"),
        "info": (SERIES_BLUE, "●"),
        "neutral": ("#8a94a6", "○"),
    }
    dot_color, glyph = color_map.get(tone, color_map["neutral"])
    return (
        f'<span class="radar-badge">'
        f'<span style="color:{dot_color};font-size:0.7rem;">{glyph}</span>'
        f"{html.escape(label)}"
        f"</span>"
    )
