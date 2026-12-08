"""Custom CSS for PlacementPro: dark glassmorphism, gradients, badges, and mobile layout."""

from __future__ import annotations

import streamlit as st

CUSTOM_CSS = """
<style>
.glass-card {
    background: linear-gradient(135deg, rgba(30, 41, 59, 0.72), rgba(15, 23, 42, 0.88));
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 14px;
    padding: 16px 18px;
    margin-bottom: 12px;
    backdrop-filter: blur(10px);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
}
.hero-banner {
    background: linear-gradient(120deg, rgba(124, 58, 237, 0.30), rgba(14, 165, 233, 0.22));
    border: 1px solid rgba(167, 139, 250, 0.35);
    border-radius: 16px;
    padding: 18px 22px;
    margin-bottom: 16px;
}
.badge-pill {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
    margin-right: 6px;
}
.pill-debt { background: rgba(239, 68, 68, 0.2); color: #fca5a5; border: 1px solid #ef4444; }
.pill-weak { background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid #f59e0b; }
.pill-strong { background: rgba(16, 185, 129, 0.2); color: #6ee7b7; border: 1px solid #10b981; }
.pill-info { background: rgba(56, 189, 248, 0.2); color: #7dd3fc; border: 1px solid #0ea5e9; }

@media (max-width: 768px) {
    .glass-card, .hero-banner {
        padding: 12px 14px;
        border-radius: 10px;
    }
    .stButton > button {
        width: 100%;
    }
}
</style>
"""


def inject_css() -> None:
    """Inject global glassmorphism & responsive CSS."""
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
