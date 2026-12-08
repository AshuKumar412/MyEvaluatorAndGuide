"""Tests & Proctored-style Locked Exam Runner + Result Analysis."""

from __future__ import annotations

import json
import time

import pandas as pd
import streamlit as st

from components.exam_lock import render_exam_lock
from core.auth import get_user_settings
from core.courses import list_courses
from core.exam_engine import (
    get_active_attempt,
    get_questions_for_client,
    get_remaining_seconds,
    record_violation,
    save_attempt_progress,
    start_attempt,
    submit_attempt,
)
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")

st.title("📝 Tests & Locked Exam Arena")

active_att = get_active_attempt(storage, uid)

# --- 1. ACTIVE EXAM RUNNER ---
if active_att:
    rem_sec = get_remaining_seconds(active_att)
    if rem_sec <= 0:
        submitted = submit_attempt(storage, uid, active_att["id"], submit_reason="time_expired")
        st.session_state["last_result_attempt_id"] = active_att["id"]
        st.warning("⏱️ Time is up! Your test was auto-submitted.")
        st.rerun()

    # Instructions gate before entering exam
    gate_key = f"agreed_{active_att['id']}"
    if not st.session_state.get(gate_key):
        st.markdown(
            f"""
            <div class="glass-card">
                <h3>📋 {active_att['test_name']} ({active_att['test_type']})</h3>
                <p><strong>Lock Mode:</strong> {active_att['lock_level']} (Browser-based focus lock, not OS-level)</p>
                <ul>
                    <li>Server-side timer is running. Remaining time: <strong>{rem_sec // 60}m {rem_sec % 60}s</strong>.</li>
                    <li>Strict Mode auto-submits on 3 focus violations. Hardcore deducts XP on 1st and auto-submits on 2nd.</li>
                    <li>Answers are graded strictly on the server after submission.</li>
                </ul>
            </div>
            """,
            unsafe_allow_html=True,
        )
        agree = st.checkbox("I agree to follow the exam rules and start now.", key=f"chk_agree_{active_att['id']}")
        if st.button("🚀 Enter Exam", type="primary", disabled=not agree):
            st.session_state[gate_key] = True
            st.session_state["q_enter_ts"] = time.time()
            st.rerun()
        st.stop()

    violations = json.loads(active_att["violations_json"] or "[]")
    lock_event = render_exam_lock(
        attempt_id=active_att["id"],
        lock_level=active_att["lock_level"],
        remaining_seconds=rem_sec,
        violation_count=len(violations),
        key=f"lock_{active_att['id']}",
    )
    if lock_event and isinstance(lock_event, dict):
        ev_id = lock_event.get("event_id")
        if ev_id and ev_id != st.session_state.get("last_lock_ev_id"):
            st.session_state["last_lock_ev_id"] = ev_id
            pol = record_violation(
                storage, uid, active_att["id"],
                lock_event.get("type", "focus_loss"),
                lock_event.get("detail", ""),
            )
            if pol.get("xp_penalty"):
                st.toast(f"⚠️ Focus violation! -{pol['xp_penalty']} XP penalty.", icon="🚨")
            if pol.get("auto_submit"):
                submit_attempt(storage, uid, active_att["id"], submit_reason="violation_limit")
                st.session_state["last_result_attempt_id"] = active_att["id"]
                st.error("🚨 Maximum focus violations reached! Test auto-submitted.")
                st.rerun()

    # Load questions WITHOUT answers/explanations
    questions = get_questions_for_client(storage, uid, active_att, reveal_answers=False)
    answers = json.loads(active_att["answers_json"] or "{}")
    marked = set(json.loads(active_att["marked_review_json"] or "[]"))
    visited = set(json.loads(active_att["visited_json"] or "[0]"))
    time_spent = json.loads(active_att["time_spent_json"] or "{}")
    curr_idx = max(0, min(len(questions) - 1, int(active_att.get("current_idx", 0))))

    if "q_enter_ts" not in st.session_state:
        st.session_state["q_enter_ts"] = time.time()

    def _flush_progress(next_idx: int) -> None:
        now_t = time.time()
        elapsed = max(0.0, now_t - float(st.session_state.get("q_enter_ts", now_t)))
        cur_qid = str(questions[curr_idx]["id"])
        time_spent[cur_qid] = round(float(time_spent.get(cur_qid, 0.0)) + elapsed, 1)
        st.session_state["q_enter_ts"] = now_t
        visited.add(next_idx)
        save_attempt_progress(
            storage, uid, active_att["id"], answers, sorted(marked), sorted(visited),
            time_spent, next_idx, attempt_token=active_att["attempt_token"],
        )

    q = questions[curr_idx]
    st.markdown(f"#### Question {curr_idx + 1} of {len(questions)} • `{q['subject']} / {q['topic']}` • `{q['difficulty']}` (+{q['marks']} / -{q['negative_marks']})")
    st.markdown(f"**{q['question']}**")

    qid_str = str(q["id"])
    cur_ans = answers.get(qid_str)

    if q["qtype"] == "numeric":
        new_ans = st.text_input("Your numeric answer", value=str(cur_ans or ""), key=f"ans_{active_att['id']}_{q['id']}")
        if new_ans != (cur_ans or ""):
            answers[qid_str] = new_ans
            _flush_progress(curr_idx)
    elif q["qtype"] == "mcq_multi":
        opts = q["options"]
        labels = [f"{chr(65+i)}. {o}" for i, o in enumerate(opts)]
        default_sel = [labels[ord(c) - 65] for c in (cur_ans or []) if 0 <= ord(c) - 65 < len(labels)]
        picked = st.multiselect("Select all that apply", labels, default=default_sel, key=f"ans_{active_att['id']}_{q['id']}")
        picked_letters = [p.split(".")[0] for p in picked]
        if picked_letters != (cur_ans or []):
            answers[qid_str] = picked_letters
            _flush_progress(curr_idx)
    else:
        opts = q["options"]
        labels = [f"{chr(65+i)}. {o}" for i, o in enumerate(opts)]
        idx_sel = (ord(cur_ans) - 65) if isinstance(cur_ans, str) and len(cur_ans) == 1 and 0 <= ord(cur_ans) - 65 < len(labels) else None
        picked = st.radio("Choose one option", labels, index=idx_sel, key=f"ans_{active_att['id']}_{q['id']}")
        if picked:
            letter = picked.split(".")[0]
            if letter != cur_ans:
                answers[qid_str] = letter
                _flush_progress(curr_idx)

    # Controls
    c1, c2, c3, c4, c5 = st.columns(5)
    if c1.button("⬅️ Previous", disabled=(curr_idx == 0), use_container_width=True):
        _flush_progress(curr_idx - 1)
        st.rerun()
    if c2.button("Next ➡️", disabled=(curr_idx >= len(questions) - 1), use_container_width=True):
        _flush_progress(curr_idx + 1)
        st.rerun()
    if c3.button("🔖 Mark Review" if curr_idx not in marked else "✅ Unmark", use_container_width=True):
        if curr_idx in marked:
            marked.remove(curr_idx)
        else:
            marked.add(curr_idx)
        _flush_progress(curr_idx)
        st.rerun()
    if c4.button("🧹 Clear", use_container_width=True):
        answers.pop(qid_str, None)
        _flush_progress(curr_idx)
        st.rerun()
    if c5.button("🏁 Submit Test", type="primary", use_container_width=True):
        _flush_progress(curr_idx)
        submit_attempt(storage, uid, active_att["id"], idempotency_key=active_att["idempotency_key"], submit_reason="manual")
        st.session_state["last_result_attempt_id"] = active_att["id"]
        st.success("Test submitted!")
        st.rerun()

    # Question Palette
    with st.expander("🔢 Question Palette", expanded=True):
        p_cols = st.columns(min(10, max(5, len(questions))))
        for i, pq in enumerate(questions):
            pq_id = str(pq["id"])
            if pq_id in answers and answers[pq_id]:
                tag = "🟩"
            elif i in marked:
                tag = "🟪"
            elif i in visited:
                tag = "🟨"
            else:
                tag = "⬜"
            if p_cols[i % len(p_cols)].button(f"{tag}{i+1}", key=f"pal_{i}"):
                _flush_progress(i)
                st.rerun()
    st.stop()

# --- 2. RESULT ANALYSIS VIEW ---
res_id = st.session_state.get("last_result_attempt_id")
if res_id:
    att = storage.query_one("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (res_id, uid))
    if att and att["status"] == "submitted":
        res = json.loads(att["result_json"] or "{}")
        st.subheader(f"📊 Result: {att['test_name']}")
        r1, r2, r3, r4, r5 = st.columns(5)
        r1.metric("Score", f"{att['score']} / {att['max_score']}")
        r2.metric("Accuracy", f"{att['accuracy']}%")
        r3.metric("Percentile (Self)", f"{res.get('percentile', 100)}%")
        r4.metric("Silly Mistakes", f"{res.get('silly_mistakes', 0)}")
        r5.metric("Guesses Flagged", f"{res.get('guesses', 0)}")

        viols = json.loads(att["violations_json"] or "[]")
        if viols:
            st.warning(f"⚠️ {len(viols)} focus violation(s) logged during this attempt.")

        items = res.get("items", [])
        if items:
            df_res = pd.DataFrame(items)[["subject", "topic", "difficulty", "is_correct", "marks_delta", "time_spent_sec", "est_time_sec", "is_silly_mistake", "is_guess"]]
            st.dataframe(df_res, use_container_width=True, hide_index=True)
            st.download_button(
                "⬇️ Download Result CSV",
                data=df_res.to_csv(index=False).encode("utf-8"),
                file_name=f"result_{att['id']}.csv",
                mime="text/csv",
            )
            with st.expander("📖 Full Solution Review"):
                for idx, it in enumerate(items, start=1):
                    icon = "✅" if it["is_correct"] else ("⬜" if not it["is_attempted"] else "❌")
                    st.markdown(f"**{icon} Q{idx} [{it['subject']}/{it['topic']}]:** {it['question']}")
                    st.caption(f"Your Answer: `{it['user_answer']}` | Correct: `{it['correct_display']}` | Time: {it['time_spent_sec']}s")
                    if it.get("explanation"):
                        st.info(it["explanation"])

        if st.button("← Back to Test Hub"):
            st.session_state.pop("last_result_attempt_id", None)
            st.rerun()
        st.markdown("---")

# --- 3. TEST LAUNCHER HUB ---
tab_custom, tab_saved, tab_history = st.tabs(["⚡ Custom / Quick Test", "📚 Saved & Uploaded Tests", "📜 Past Attempts"])
courses = [c for c in list_courses(storage, uid) if c["status"] == "active"]

with tab_custom:
    if not courses:
        render_empty_state("No active courses", "Activate or create a course first to build tests.", "📝")
    else:
        with st.form("custom_test_form"):
            c_map = {c["name"]: c["id"] for c in courses}
            sel_c = st.selectbox("Course", list(c_map.keys()))
            t_type = st.selectbox("Test Type", ["Practice", "Topic Test", "Sectional Test", "Full Mock"])
            diff = st.selectbox("Difficulty", ["All", "Easy", "Medium", "Hard"])
            q_cnt = st.slider("Number of Questions", 5, 50, 15)
            dur = st.slider("Duration (minutes)", 5, 120, 20)
            lock_lvl = st.selectbox("Focus Lock Level", ["Practice", "Focus", "Strict", "Hardcore"], index=1)
            if st.form_submit_button("🚀 Start Custom Test", type="primary"):
                cid = c_map[sel_c]
                sql = "SELECT id FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0"
                params: list = [uid, cid]
                if diff != "All":
                    sql += " AND difficulty = ?"
                    params.append(diff)
                sql += " ORDER BY RANDOM() LIMIT ?"
                params.append(int(q_cnt))
                qrows = storage.query_all(sql, params)
                if not qrows:
                    st.error("No matching questions found in this course.")
                else:
                    start_attempt(
                        storage, uid, [r["id"] for r in qrows],
                        test_name=f"{sel_c} – {t_type}",
                        test_type=t_type,
                        duration_min=int(dur),
                        lock_level=lock_lvl,
                        course_id=cid,
                        tz_name=tz,
                    )
                    st.rerun()

with tab_saved:
    saved_tests = storage.query_all(
        """
        SELECT t.*, c.name AS course_name
        FROM tests t JOIN courses c ON t.course_id = c.id
        WHERE t.user_id = ? AND t.is_deleted = 0 AND c.deleted_at IS NULL
        ORDER BY t.id DESC
        """,
        (uid,),
    )
    if not saved_tests:
        render_empty_state("No saved tests", "Upload Tests via Excel or install the Placement Core seed.", "📚")
    else:
        for tst in saved_tests:
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{tst['test_name']}** ({tst['course_name']}) • ⏱️ {tst['duration_min']}m • Pass: {tst['pass_percent']}%")
            if c2.button("Start", key=f"start_saved_{tst['id']}", use_container_width=True):
                tq_rows = storage.query_all(
                    "SELECT question_id FROM test_questions WHERE user_id = ? AND test_id = ? ORDER BY sort_order ASC",
                    (uid, tst["id"]),
                )
                qids = [r["question_id"] for r in tq_rows]
                if not qids:
                    qrows = storage.query_all(
                        "SELECT id FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0 ORDER BY RANDOM() LIMIT 20",
                        (uid, tst["course_id"]),
                    )
                    qids = [r["id"] for r in qrows]
                if qids:
                    start_attempt(
                        storage, uid, qids,
                        test_name=tst["test_name"],
                        test_type=tst["test_type"],
                        duration_min=int(tst["duration_min"]),
                        lock_level=settings.get("lock_level", "Focus"),
                        course_id=tst["course_id"],
                        test_id=tst["id"],
                        shuffle_q=bool(tst["shuffle_questions"]),
                        shuffle_opts=bool(tst["shuffle_options"]),
                        tz_name=tz,
                    )
                    st.rerun()
                else:
                    st.warning("This test has 0 linked questions.")

with tab_history:
    past = storage.query_all(
        "SELECT id, test_name, test_type, attempt_date, score, max_score, accuracy, lock_level FROM attempts WHERE user_id = ? AND status = 'submitted' ORDER BY id DESC LIMIT 50",
        (uid,),
    )
    if not past:
        render_empty_state("No completed tests yet", "Your submitted test history will appear here.", "📜")
    else:
        st.dataframe(pd.DataFrame(past), use_container_width=True, hide_index=True)
        sel_view = st.selectbox("Inspect attempt", [p["id"] for p in past], format_func=lambda aid: next((f"#{p['id']} {p['test_name']} ({p['accuracy']}%)" for p in past if p["id"] == aid), str(aid)))
        if st.button("View Detailed Analysis"):
            st.session_state["last_result_attempt_id"] = sel_view
            st.rerun()
