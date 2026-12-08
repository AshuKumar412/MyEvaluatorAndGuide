"""Weak Areas Engine & Interview Flashcards."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from core.auth import get_user_settings
from core.courses import list_courses
from core.exam_engine import start_attempt
from core.weak_areas import MIN_SAMPLE_SIZE, compute_topic_stats, get_top_weak_areas
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")

st.title("🎯 Weak-Area Engine")
st.caption(f"Confidence-weighted classification: Weak (<60%), Average (60–80%), Strong (>80%). Topics with fewer than {MIN_SAMPLE_SIZE} attempts show as 'Not enough data'.")

active_ids = [c["id"] for c in list_courses(storage, uid) if c["status"] == "active"]
top_weak = get_top_weak_areas(storage, uid, limit=5, active_course_ids=active_ids or None)

st.subheader("🔥 Top 5 Weak Areas")
if not top_weak:
    render_empty_state("No weak areas detected yet", "Complete tests with at least 5 questions per topic to unlock targeted weak-area repair.", "🎯")
else:
    for w in top_weak:
        c1, c2 = st.columns([4, 1])
        c1.markdown(
            f"""
            <div class="glass-card">
                <strong>{w['subject']} → {w['topic']}</strong>
                <span class="badge-pill pill-weak">{w['accuracy']}% Accuracy</span>
                <span class="badge-pill pill-info">{w['total_attempts']} Attempts</span>
                <div style="font-size:0.82rem; color:#94a3b8; margin-top:4px;">
                    Avg time: {w['avg_time_sec']}s • 7-day error rate: {w['error_rate_7d']}%
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if c2.button("⚡ Fix Now", key=f"fix_{w['subject']}_{w['topic']}", use_container_width=True):
            qrows = storage.query_all(
                "SELECT id FROM questions WHERE user_id = ? AND subject = ? AND topic = ? AND is_deleted = 0 ORDER BY RANDOM() LIMIT 10",
                (uid, w["subject"], w["topic"]),
            )
            if not qrows:
                qrows = storage.query_all(
                    "SELECT id FROM questions WHERE user_id = ? AND subject = ? AND is_deleted = 0 ORDER BY RANDOM() LIMIT 10",
                    (uid, w["subject"]),
                )
            if qrows:
                start_attempt(
                    storage, uid, [r["id"] for r in qrows],
                    test_name=f"Weak-Area Fix: {w['topic']}",
                    test_type="Weak-Area Fix",
                    duration_min=12,
                    lock_level=settings.get("lock_level", "Focus"),
                    course_id=w.get("course_id"),
                    tz_name=tz,
                )
                st.switch_page("pages/04_tests.py")
            else:
                st.warning("No questions available for this topic.")

st.subheader("📊 All Topic Classifications")
all_stats = compute_topic_stats(storage, uid, active_course_ids=active_ids or None)
if all_stats:
    st.dataframe(pd.DataFrame(all_stats), use_container_width=True, hide_index=True)

# Flashcard Mode for Interview Prep
st.markdown("---")
st.subheader("🃏 Interview & HR Flashcard Mode")
fc_rows = storage.query_all(
    "SELECT id, topic, question, options_json, correct_json, explanation FROM questions WHERE user_id = ? AND subject = 'Interview Prep' AND is_deleted = 0 ORDER BY id",
    (uid,),
)
if fc_rows:
    fc_idx = st.number_input("Card #", min_value=1, max_value=len(fc_rows), value=1, key="fc_idx") - 1
    card = fc_rows[fc_idx]
    st.markdown(f"<div class='glass-card'><h4>[{card['topic']}] {card['question']}</h4></div>", unsafe_allow_html=True)
    if st.toggle("Reveal Answer & Explanation", key=f"fc_rev_{card['id']}"):
        opts = json.loads(card["options_json"] or "[]")
        corr = json.loads(card["correct_json"] or "[]")
        ans_txt = opts[ord(corr[0]) - 65] if corr and opts else ""
        st.success(f"**Answer:** {ans_txt}\n\n{card['explanation']}")
