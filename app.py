"""PlacementPro – Student Performance Analysis & Exam Platform."""

from __future__ import annotations

import streamlit as st

from core.auth import authenticate_user, get_user_settings, register_user
from core.courses import purge_expired_trash
from core.gamification import check_and_award_badges, claim_daily_login_reward
from core.penalties import evaluate_missed_days
from core.seed_loader import install_seed_course
from core.storage import today_str
from ui.components import get_storage, render_sidebar_hud
from ui.styles import inject_css

st.set_page_config(
    page_title="PlacementPro – 90-Day Placement Platform",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_css()
storage = get_storage()


def render_auth_gate() -> None:
    """Render Sign In / Register screen with PIN rate-limiting."""
    st.markdown(
        """
        <div class="hero-banner">
            <h1 style="margin:0;">🎯 PlacementPro</h1>
            <p style="margin:6px 0 0 0; color:#cbd5e1;">
                Strict, gamified 90-day campus placement tracker, Excel-powered course hub &amp; locked exam platform.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    tab_login, tab_reg = st.tabs(["🔐 Sign In", "✨ Create Account"])

    with tab_login:
        with st.form("login_form"):
            uname = st.text_input("Username", placeholder="e.g. ashu_dev")
            pin = st.text_input("4-Digit PIN", type="password", max_chars=4)
            submitted = st.form_submit_button("Sign In", type="primary", use_container_width=True)
        if submitted:
            ok, msg, user = authenticate_user(storage, uname, pin)
            if ok and user:
                st.session_state["user_id"] = int(user["id"])
                st.session_state["username"] = user["username"]
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

    with tab_reg:
        with st.form("register_form"):
            new_uname = st.text_input("Choose Username (3-24 chars, letters/numbers/_)")
            new_pin = st.text_input("Choose 4-Digit PIN", type="password", max_chars=4)
            confirm_pin = st.text_input("Confirm 4-Digit PIN", type="password", max_chars=4)
            load_seed = st.checkbox("Install default 'Placement Core' course (600+ questions & 90-day syllabus)", value=True)
            reg_sub = st.form_submit_button("Create Account", type="primary", use_container_width=True)
        if reg_sub:
            if new_pin != confirm_pin:
                st.error("PINs do not match.")
            else:
                ok, msg, uid = register_user(storage, new_uname, new_pin)
                if ok and uid:
                    if load_seed:
                        install_seed_course(storage, uid)
                    st.session_state["user_id"] = uid
                    st.session_state["username"] = new_uname.strip()
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)


if not st.session_state.get("user_id"):
    render_auth_gate()
    st.stop()

uid = int(st.session_state["user_id"])
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")
today = today_str(tz)

# Idempotent daily catch-up evaluation on app open
if st.session_state.get("catchup_done_date") != today:
    catchup = evaluate_missed_days(storage, uid, reference_today=today)
    purge_expired_trash(storage, uid, days=30)
    login_xp = claim_daily_login_reward(storage, uid, ref_today=today)
    new_badges = check_and_award_badges(storage, uid, tz_name=tz)
    st.session_state["catchup_done_date"] = today
    st.session_state["red_alert"] = catchup.get("red_alert", False)
    if login_xp > 0:
        st.toast(f"🎁 Daily Login Reward: +{login_xp} XP!", icon="⭐")
    for b in new_badges:
        st.toast(f"🏅 New Badge Unlocked: {b}!", icon="🏆")

render_sidebar_hud(storage, uid)

pages = [
    st.Page("pages/01_today.py", title="Today", icon="🏠", default=True),
    st.Page("pages/02_courses.py", title="Courses", icon="📚"),
    st.Page("pages/03_plan.py", title="Plan", icon="🗓️"),
    st.Page("pages/04_tests.py", title="Tests", icon="📝"),
    st.Page("pages/05_analytics.py", title="Analytics", icon="📊"),
    st.Page("pages/06_weak_areas.py", title="Weak Areas", icon="🎯"),
    st.Page("pages/07_mistakes.py", title="Mistakes", icon="📓"),
    st.Page("pages/08_badges.py", title="Badges", icon="🏆"),
    st.Page("pages/09_settings.py", title="Settings", icon="⚙️"),
    st.Page("pages/10_admin_content.py", title="Admin / Excel Hub", icon="📥"),
]

nav = st.navigation(pages)
nav.run()
