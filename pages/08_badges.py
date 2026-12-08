"""Badges, Levels, Weekly Self-League & Gamification Hub."""

from __future__ import annotations

from datetime import datetime, timedelta

import streamlit as st

from core.gamification import BADGE_DEFINITIONS, LEVEL_THRESHOLDS, get_level_info
from core.storage import today_str
from ui.components import get_storage, require_user_id

storage = get_storage()
uid = require_user_id()

st.title("🏆 Badges, Levels & Self-League")

stats = storage.query_one("SELECT * FROM user_stats WHERE user_id = ?", (uid,)) or {}
xp = int(stats.get("xp", 0))
lvl, title, icon, floor, nxt = get_level_info(xp)

st.markdown(
    f"""
    <div class="hero-banner">
        <h2 style="margin:0;">{icon} Level {lvl}: {title}</h2>
        <p style="margin:4px 0 0 0;">Current XP: <strong>{xp}</strong> • Next Milestone: <strong>{nxt} XP</strong></p>
    </div>
    """,
    unsafe_allow_html=True,
)

# Level Ladder
st.subheader("🪜 Placement Rank Ladder")
lcols = st.columns(len(LEVEL_THRESHOLDS))
for idx, (thresh, lnum, ltitle, licon) in enumerate(reversed(LEVEL_THRESHOLDS)):
    unlocked = xp >= thresh
    lcols[idx].markdown(
        f"""
        <div class="glass-card" style="text-align:center; opacity:{1.0 if unlocked else 0.45};">
            <div style="font-size:1.8rem;">{licon}</div>
            <strong>{ltitle}</strong>
            <div style="font-size:0.8rem; color:#94a3b8;">{thresh}+ XP</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# Weekly League vs Past Self
st.subheader("⚔️ Weekly League vs. Past Self")
today = today_str()
t_dt = datetime.strptime(today, "%Y-%m-%d").date()
w1_start = (t_dt - timedelta(days=7)).strftime("%Y-%m-%d")
w2_start = (t_dt - timedelta(days=14)).strftime("%Y-%m-%d")

this_w = storage.query_one(
    "SELECT COALESCE(SUM(xp_delta), 0) AS s FROM xp_ledger WHERE user_id = ? AND event_date >= ? AND xp_delta > 0",
    (uid, w1_start),
)
last_w = storage.query_one(
    "SELECT COALESCE(SUM(xp_delta), 0) AS s FROM xp_ledger WHERE user_id = ? AND event_date >= ? AND event_date < ? AND xp_delta > 0",
    (uid, w2_start, w1_start),
)
tw_xp = int(this_w["s"]) if this_w else 0
lw_xp = int(last_w["s"]) if last_w else 0

wc1, wc2 = st.columns(2)
wc1.metric("This Week XP", f"{tw_xp}", f"{tw_xp - lw_xp:+d} vs last week")
wc2.metric("Last Week XP", f"{lw_xp}")

# Badges Grid
st.subheader("🏅 Achievement Badges")
earned_rows = storage.query_all(
    "SELECT badge_key, earned_at FROM badges_earned WHERE user_id = ?", (uid,)
)
earned_map = {r["badge_key"]: r["earned_at"] for r in earned_rows}

bcols = st.columns(3)
for idx, (bkey, (bname, bicon, bdesc)) in enumerate(BADGE_DEFINITIONS.items()):
    is_e = bkey in earned_map
    with bcols[idx % 3]:
        st.markdown(
            f"""
            <div class="glass-card" style="opacity:{1.0 if is_e else 0.45}; border-color:{'#10b981' if is_e else 'rgba(148,163,184,0.16)'};">
                <div style="font-size:1.8rem;">{bicon}</div>
                <strong>{bname}</strong> {'✅' if is_e else '🔒'}
                <p style="font-size:0.82rem; color:#94a3b8; margin:4px 0 0 0;">{bdesc}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
