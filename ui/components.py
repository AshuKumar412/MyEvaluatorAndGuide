"""Shared UI helpers: cached Storage, session user context, sidebar widgets, empty states."""

from __future__ import annotations

import streamlit as st

from core.backup import export_user_backup_json, needs_backup_reminder
from core.gamification import get_level_info
from core.storage import Storage, today_str


@st.cache_resource
def get_storage() -> Storage:
    """Return singleton Storage instance for the app."""
    return Storage()


def require_user_id() -> int:
    """Return authenticated user_id or stop execution."""
    uid = st.session_state.get("user_id")
    if not uid:
        st.warning("Please sign in to continue.")
        st.stop()
    return int(uid)


def render_sidebar_hud(storage: Storage, user_id: int) -> None:
    """Render user XP/Streak HUD and backup reminder in sidebar."""
    stats = storage.query_one("SELECT * FROM user_stats WHERE user_id = ?", (user_id,))
    user = storage.query_one("SELECT username FROM users WHERE id = ?", (user_id,))
    settings = storage.query_one("SELECT timezone, strict_level FROM user_settings WHERE user_id = ?", (user_id,))
    if not stats or not user:
        return

    xp = int(stats["xp"])
    lvl, title, icon, floor, nxt = get_level_info(xp)
    prog = min(1.0, max(0.0, (xp - floor) / max(1, nxt - floor)))

    with st.sidebar:
        st.markdown(f"### {icon} {user['username']}")
        st.caption(f"Level {lvl} • **{title}** • Mode: `{settings['strict_level'] if settings else 'Normal'}`")
        st.progress(prog, text=f"{xp} XP (Next: {nxt})")
        c1, c2 = st.columns(2)
        c1.metric("🔥 Streak", f"{stats['streak']}d")
        c2.metric("❄️ Freezes", f"{stats['freeze_tokens']}")

        remind, msg = needs_backup_reminder(storage, user_id)
        if remind:
            st.warning(f"💾 {msg}")
            b_json = export_user_backup_json(storage, user_id)
            st.download_button(
                "⬇️ Download JSON Backup",
                data=b_json,
                file_name=f"placementpro_backup_{today_str()}.json",
                mime="application/json",
                use_container_width=True,
                key="sidebar_backup_dl",
            )

        if st.button("🚪 Sign Out", use_container_width=True, key="sidebar_signout"):
            for k in ("user_id", "username", "catchup_done_date"):
                st.session_state.pop(k, None)
            st.rerun()


def render_empty_state(title: str, subtitle: str, icon: str = "📭") -> None:
    """Display a friendly empty-state card."""
    st.markdown(
        f"""
        <div class="glass-card" style="text-align:center; padding: 28px 18px;">
            <div style="font-size: 2.2rem;">{icon}</div>
            <h4 style="margin: 8px 0 4px 0;">{title}</h4>
            <p style="color: #94a3b8; margin: 0;">{subtitle}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
