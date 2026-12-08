"""90-Day Plan: Roadmap, phases, debt tasks, and Leave Pass application."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from core.auth import get_user_settings
from core.penalties import get_leave_passes_remaining, use_leave_pass
from core.planner import PHASES, get_day_number_and_phase, regenerate_future_plan
from core.storage import today_str
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")
today = today_str(tz)
day_no, phase = get_day_number_and_phase(settings.get("start_date", today), today)

st.title("🗓️ 90-Day Placement Plan")

c1, c2 = st.columns([3, 1])
c1.info(f"📍 Currently on **Day {day_no}/90** — *{phase}*")
if c2.button("🔄 Regenerate Future Plan", use_container_width=True):
    added = regenerate_future_plan(storage, uid, reference_today=today)
    st.success(f"Regenerated {added} future tasks (past days untouched).")
    st.rerun()

# Leave Pass Widget
st.subheader("🎫 Emergency Leave Pass")
rem_passes = get_leave_passes_remaining(storage, uid, ref_date=today)
st.caption(f"Remaining Leave Passes this month: **{rem_passes}** (protects streak on illness/exam/travel; max 24h retroactive).")
with st.form("leave_pass_form"):
    lp_col1, lp_col2 = st.columns([1, 2])
    yesterday = (datetime.strptime(today, "%Y-%m-%d").date() - timedelta(days=1)).strftime("%Y-%m-%d")
    target_d = lp_col1.selectbox("Date", [today, yesterday])
    reason = lp_col2.text_input("Reason", placeholder="e.g. University exam / Fever")
    if st.form_submit_button("Apply Leave Pass", disabled=(rem_passes <= 0)):
        ok, msg = use_leave_pass(storage, uid, target_d, reason, ref_today=today)
        if ok:
            st.success(msg)
            st.rerun()
        else:
            st.error(msg)

# Phase Overview
st.subheader("🧭 3-Phase Roadmap")
p_cols = st.columns(3)
for idx, (lo, hi, label) in enumerate(PHASES):
    with p_cols[idx]:
        active_flag = "🟢 Current" if lo <= day_no <= hi else ("✅ Done" if day_no > hi else "⏳ Upcoming")
        st.markdown(
            f"""
            <div class="glass-card">
                <div style="font-size:0.8rem; color:#94a3b8;">Days {lo}–{hi} • {active_flag}</div>
                <h4 style="margin:6px 0 0 0;">{label}</h4>
            </div>
            """,
            unsafe_allow_html=True,
        )

# Upcoming & Debt Tasks
st.subheader("📅 Upcoming Schedule & Debt")
tasks = storage.query_all(
    """
    SELECT plan_date, day_no, subject, topic, title, task_type, est_minutes, status, is_debt
    FROM daily_plans
    WHERE user_id = ? AND plan_date >= ?
    ORDER BY plan_date ASC, is_debt DESC, id ASC
    LIMIT 100
    """,
    (uid, today),
)
if not tasks:
    render_empty_state("No upcoming tasks", "Activate a course with syllabus topics and click 'Regenerate Future Plan'.", "🗓️")
else:
    st.dataframe(pd.DataFrame(tasks), use_container_width=True, hide_index=True)
