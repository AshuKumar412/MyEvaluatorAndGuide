"""Today's Mission Dashboard: Day X/90, Pomodoro, Daily Quiz, QOTD, Manual Log & Mystery Chest."""

from __future__ import annotations

import json
import time
from datetime import datetime

import streamlit as st

from core.auth import get_user_settings
from core.courses import list_courses
from core.exam_engine import start_attempt
from core.gamification import (
    award_xp,
    get_daily_motivation,
    get_level_info,
    get_question_of_the_day,
    open_mystery_chest,
)
from core.planner import get_day_number_and_phase, get_today_missions, mark_task_status
from core.scoring import compute_daily_score
from core.storage import now_utc_iso, today_str
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")
today = today_str(tz)

start_d = settings.get("start_date", today)
drive_d = settings.get("drive_date", today)
day_no, phase = get_day_number_and_phase(start_d, today)
days_to_drive = max(0, (datetime.strptime(drive_d, "%Y-%m-%d").date() - datetime.strptime(today, "%Y-%m-%d").date()).days)

stats = storage.query_one("SELECT * FROM user_stats WHERE user_id = ?", (uid,)) or {}
xp = int(stats.get("xp", 0))
lvl, lvl_title, lvl_icon, _, _ = get_level_info(xp)
motivation = get_daily_motivation(day_no)

# Hero Banner
st.markdown(
    f"""
    <div class="hero-banner">
        <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:10px; align-items:center;">
            <div>
                <h2 style="margin:0;">☀️ Day {min(day_no, 90)}/90 • {phase}</h2>
                <p style="margin:6px 0 0 0; color:#e2e8f0; font-style:italic;">💬 "{motivation}"</p>
            </div>
            <div style="text-align:right;">
                <span class="badge-pill pill-info">⏳ {days_to_drive} days to Placement Drive</span>
                <span class="badge-pill pill-strong">{lvl_icon} Lvl {lvl} {lvl_title}</span>
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if st.session_state.get("red_alert"):
    st.error("🚨 **RED ALERT**: 3+ absents in the last 7 days! Complete today's mandatory Recovery Task to clear your streak block.")

# Missions & Today's Score
missions = get_today_missions(storage, uid, ref_today=today)
total_m = len(missions)
done_m = sum(1 for m in missions if m["status"] == "done")
comp_pct = round((done_m / total_m) * 100.0, 1) if total_m > 0 else 0.0

today_attempts = storage.query_all(
    "SELECT accuracy FROM attempts WHERE user_id = ? AND attempt_date = ? AND status = 'submitted'",
    (uid, today),
)
avg_acc = sum(float(a["accuracy"]) for a in today_attempts) / len(today_attempts) if today_attempts else 0.0
d_score, d_grade = compute_daily_score(comp_pct, avg_acc, 85.0 if done_m > 0 else 0.0, int(stats.get("streak", 0)))

m1, m2, m3, m4 = st.columns(4)
m1.metric("📋 Today's Tasks", f"{done_m}/{total_m}", f"{comp_pct}%")
m2.metric("🎯 Daily Score", f"{d_score}/100", f"Grade {d_grade}")
m3.metric("🔥 Streak", f"{stats.get('streak', 0)} days", f"Best {stats.get('best_streak', 0)}d")
m4.metric("⭐ Total XP", f"{xp}", f"Lvl {lvl}")

col_left, col_right = st.columns([3, 2])

with col_left:
    st.subheader("🚀 Today's Missions")
    if not missions:
        render_empty_state(
            "No missions scheduled yet",
            "Activate a course or add syllabus topics in Courses to populate your 90-day plan.",
            "🗺️",
        )
    else:
        for task in missions:
            is_done = task["status"] == "done"
            badge = ""
            if task.get("is_recovery"):
                badge = "🚨 [RECOVERY] "
            elif task.get("is_debt"):
                badge = "🔴 [DEBT] "
            elif task.get("task_type") == "weak_repair":
                badge = "🎯 [WEAK REPAIR] "
            elif task.get("task_type") == "revisit":
                badge = "🔁 [REVISIT] "

            checked = st.checkbox(
                f"{badge}{task['title']} ({task['est_minutes']} min)",
                value=is_done,
                key=f"mission_{task['id']}",
            )
            if checked != is_done:
                mark_task_status(storage, uid, task["id"], checked)
                if checked:
                    gained = award_xp(
                        storage, uid, "daily_task", 30,
                        reason=f"Completed {task['title'][:40]}",
                        ref_id=f"task_{task['id']}", event_date=today,
                    )
                    if gained:
                        st.toast(f"+{gained} XP earned!", icon="⚡")
                st.rerun()

    # Daily Quiz & Mystery Chest
    st.markdown("---")
    q_col, c_col = st.columns(2)
    with q_col:
        if st.button("⚡ Launch Daily Quiz (10 Qs)", type="primary", use_container_width=True):
            active_courses = list_courses(storage, uid)
            active_ids = [c["id"] for c in active_courses if c["status"] == "active"]
            if not active_ids:
                st.warning("No active courses found. Activate a course first.")
            else:
                ph = ",".join("?" for _ in active_ids)
                qrows = storage.query_all(
                    f"SELECT id FROM questions WHERE user_id = ? AND course_id IN ({ph}) AND is_deleted = 0 ORDER BY RANDOM() LIMIT 10",
                    [uid, *active_ids],
                )
                if not qrows:
                    st.warning("No questions available in active courses.")
                else:
                    start_attempt(
                        storage, uid, [r["id"] for r in qrows],
                        test_name=f"Daily Quiz ({today})",
                        test_type="Daily Quiz",
                        duration_min=10,
                        lock_level=settings.get("lock_level", "Focus"),
                        course_id=active_ids[0],
                        tz_name=tz,
                    )
                    st.switch_page("pages/04_tests.py")
    with c_col:
        chest_ready = comp_pct >= 60.0 and stats.get("last_chest_date") != today
        if st.button(
            "🎁 Open Mystery Chest" if chest_ready else "🎁 Mystery Chest (Need 60% Tasks)",
            disabled=not chest_ready,
            use_container_width=True,
        ):
            ok, msg = open_mystery_chest(storage, uid, ref_today=today)
            if ok:
                st.balloons()
                st.success(msg)
                st.rerun()
            else:
                st.info(msg)

with col_right:
    # Pomodoro Timer using st.fragment
    st.subheader("⏱️ Focus Pomodoro")
    if "pomo_running" not in st.session_state:
        st.session_state["pomo_running"] = False
        st.session_state["pomo_end_ts"] = 0.0
        st.session_state["pomo_mins"] = 25

    pomo_mins = st.selectbox("Session (min)", [25, 45, 50], index=0, key="pomo_len_sel")
    b1, b2 = st.columns(2)
    if b1.button("▶ Start", use_container_width=True, key="pomo_start"):
        st.session_state["pomo_running"] = True
        st.session_state["pomo_end_ts"] = time.time() + pomo_mins * 60
    if b2.button("⏹ Reset", use_container_width=True, key="pomo_reset"):
        st.session_state["pomo_running"] = False
        st.session_state["pomo_end_ts"] = 0.0

    @st.fragment(run_every=1 if st.session_state.get("pomo_running") else None)
    def _pomodoro_display() -> None:
        if st.session_state.get("pomo_running"):
            rem = max(0, int(st.session_state["pomo_end_ts"] - time.time()))
            m, s = divmod(rem, 60)
            st.markdown(f"### ⏳ `{m:02d}:{s:02d}`")
            if rem == 0:
                st.session_state["pomo_running"] = False
                st.success("Pomodoro complete! Take a 5-min break.")
        else:
            st.markdown(f"### ⏳ `{pomo_mins:02d}:00`")

    _pomodoro_display()

    # Question of the Day
    st.subheader("🌟 Question of the Day")
    qotd = get_question_of_the_day(storage, uid, ref_today=today)
    if not qotd:
        st.info("Add questions to an active course to unlock Question of the Day.")
    else:
        st.markdown(f"**[{qotd['subject']} / {qotd['topic']}]** {qotd['question']}")
        opts = json.loads(qotd["options_json"] or "[]")
        corr = json.loads(qotd["correct_json"] or "[]")
        if opts:
            choice = st.radio(
                "Pick answer",
                [f"{chr(65+i)}. {o}" for i, o in enumerate(opts)],
                key="qotd_radio",
                label_visibility="collapsed",
            )
            if st.button("Check QOTD", key="qotd_btn"):
                picked = choice.split(".")[0]
                if picked in corr:
                    g = award_xp(storage, uid, "bonus", 20, "Solved QOTD", ref_id=f"qotd_{today}", event_date=today)
                    st.success(f"Correct! +{g} XP 🎉\n\n{qotd['explanation']}")
                else:
                    st.error(f"Incorrect. Correct: {', '.join(corr)}\n\n{qotd['explanation']}")

    # Manual Practice Log
    st.subheader("✍️ Manual Practice Log")
    with st.form("manual_log_form"):
        courses = [c for c in list_courses(storage, uid) if c["status"] == "active"]
        c_names = {c["name"]: c["id"] for c in courses}
        sel_c = st.selectbox("Course", list(c_names.keys()) or ["General"])
        subj = st.text_input("Subject", value="DSA")
        top = st.text_input("Topic", value="Arrays")
        c_a, c_b, c_c = st.columns(3)
        solved = c_a.number_input("Solved", min_value=1, max_value=200, value=3)
        wrong = c_b.number_input("Wrong", min_value=0, max_value=200, value=0)
        mins = c_c.number_input("Minutes", min_value=5, max_value=600, value=45)
        notes = st.text_input("Notes (optional)", placeholder="e.g. 3 LeetCode Medium")
        log_sub = st.form_submit_button("Log Practice", use_container_width=True)
    if log_sub:
        cid = c_names.get(sel_c)
        storage.execute(
            """
            INSERT INTO practice_logs(user_id, log_date, course_id, subject, topic, problems_solved, problems_wrong, minutes_spent, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, today, cid, subj.strip(), top.strip(), int(solved), int(wrong), int(mins), notes.strip(), now_utc_iso()),
        )
        g = award_xp(storage, uid, "manual_log", int(solved) * 8, reason=f"Manual log {top}", ref_id=f"ml_{today}_{top}", event_date=today)
        st.success(f"Logged {solved} problems! +{g} XP")
        st.rerun()
