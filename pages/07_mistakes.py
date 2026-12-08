"""Mistake Notebook: wrong answers, notes, Revenge Round, and HTML/Excel export."""

from __future__ import annotations

import io
import json

import openpyxl
import streamlit as st

from core.auth import get_user_settings
from core.exam_engine import start_attempt
from core.exporter import export_mistakes_html
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")

st.title("📓 Mistake Notebook")

rows = storage.query_all(
    """
    SELECT m.*, q.question, q.options_json, q.correct_json, q.explanation
    FROM mistakes m
    JOIN questions q ON m.question_id = q.id
    WHERE m.user_id = ?
    ORDER BY m.mastered ASC, m.last_wrong_at DESC
    """,
    (uid,),
)

unmastered = [r for r in rows if not r["mastered"]]
c1, c2, c3 = st.columns([2, 1, 1])
c1.metric("Active Mistakes", len(unmastered), f"{len(rows) - len(unmastered)} Mastered")

if c2.button("⚔️ Launch Revenge Round", type="primary", disabled=(len(unmastered) == 0), use_container_width=True):
    qids = [r["question_id"] for r in unmastered[:15]]
    start_attempt(
        storage, uid, qids,
        test_name="Revenge Round (Past Mistakes)",
        test_type="Revenge Round",
        duration_min=max(10, len(qids)),
        lock_level=settings.get("lock_level", "Focus"),
        tz_name=tz,
    )
    st.switch_page("pages/04_tests.py")

# Prepare export data
export_list = []
for r in rows:
    opts = json.loads(r.get("options_json") or "[]")
    corr = json.loads(r.get("correct_json") or "[]")
    corr_disp = ", ".join(f"{c}: {opts[ord(c)-65]}" if 0 <= ord(c)-65 < len(opts) else str(c) for c in corr)
    export_list.append({**r, "correct_display": corr_disp})

with c3:
    st.download_button(
        "📄 Export Printable HTML",
        data=export_mistakes_html(export_list),
        file_name="mistake_notebook.html",
        mime="text/html",
        use_container_width=True,
    )

if rows:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Mistakes"
    ws.append(["Subject", "Topic", "Question", "Correct", "Explanation", "Wrong Count", "Mastered", "Note"])
    for item in export_list:
        ws.append([item["subject"], item["topic"], item["question"], item["correct_display"], item["explanation"], item["wrong_count"], bool(item["mastered"]), item["user_note"]])
    buf = io.BytesIO()
    wb.save(buf)
    st.download_button(
        "📊 Export Mistakes Excel",
        data=buf.getvalue(),
        file_name="mistake_notebook.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

if not rows:
    render_empty_state("Zero mistakes recorded!", "Wrong answers from tests automatically appear here for Revenge Rounds.", "🎉")
else:
    f_col1, f_col2 = st.columns(2)
    subjects = ["All"] + sorted({r["subject"] for r in rows})
    sel_subj = f_col1.selectbox("Filter Subject", subjects)
    show_mastered = f_col2.checkbox("Show Mastered (2+ correct retries)", value=False)

    filtered = [
        r for r in export_list
        if (sel_subj == "All" or r["subject"] == sel_subj)
        and (show_mastered or not r["mastered"])
    ]
    for m in filtered[:30]:
        badge = "✅ Mastered" if m["mastered"] else f"❌ Wrong {m['wrong_count']}x (Streak: {m['correct_streak']}/2)"
        with st.expander(f"[{m['subject']} / {m['topic']}] {m['question'][:90]}... • {badge}"):
            st.markdown(f"**Question:** {m['question']}")
            st.success(f"**Correct:** {m['correct_display']}")
            if m.get("explanation"):
                st.info(m["explanation"])
            note = st.text_input("Personal Note", value=m["user_note"], key=f"note_{m['id']}")
            if st.button("Save Note", key=f"savenote_{m['id']}"):
                storage.execute("UPDATE mistakes SET user_note = ? WHERE id = ? AND user_id = ?", (note, m["id"], uid))
                st.toast("Note saved!")
