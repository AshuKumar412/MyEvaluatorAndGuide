"""Courses page: Course cards, 30-day Trash, and per-course Syllabus/Question Bank/Tests/Settings."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from core.courses import (
    create_course,
    duplicate_course,
    get_course,
    get_course_counts,
    list_archived_courses,
    list_courses,
    permanently_delete_course,
    reorder_courses,
    restore_course,
    soft_delete_course,
    toggle_course_status,
    update_course,
)
from core.exporter import (
    build_template_workbook_bytes,
    export_course_questions_excel,
    export_course_syllabus_excel,
)
from core.importer import (
    commit_import,
    compute_question_hash,
    parse_and_validate_import,
    rollback_import_batch,
)
from core.planner import clean_orphan_tasks_for_topic, regenerate_future_plan
from core.seed_loader import install_seed_course
from core.storage import now_utc_iso
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()

st.title("📚 Courses & Content")


@st.dialog("🗑️ Remove Course")
def confirm_remove_course_dialog(course: dict) -> None:
    counts = get_course_counts(storage, uid, course["id"])
    st.warning(
        f"You are about to remove **{course['name']}**, which contains:\n"
        f"- **{counts['topic_count']}** syllabus topics\n"
        f"- **{counts['question_count']}** questions\n"
        f"- **{counts['test_count']}** tests\n"
        f"- **{counts['attempt_count']}** past attempts"
    )
    typed = st.text_input(f"Type `{course['name']}` to confirm")
    mode = st.radio(
        "Removal mode",
        ["Soft Delete (30-day Trash, recoverable)", "Delete Permanently"],
        index=0,
    )
    del_history = False
    if mode == "Delete Permanently":
        del_history = st.checkbox("Delete past attempts & analytics history too (not recommended)", value=False)

    if st.button("Confirm Removal", type="primary", disabled=(typed.strip() != course["name"])):
        if mode.startswith("Soft"):
            soft_delete_course(storage, uid, course["id"])
            st.success(f"'{course['name']}' moved to 30-day Trash.")
        else:
            permanently_delete_course(storage, uid, course["id"], delete_history=del_history)
            st.success(f"'{course['name']}' permanently deleted.")
        regenerate_future_plan(storage, uid)
        st.rerun()


# Top Actions
top_c1, top_c2, top_c3 = st.columns([2, 2, 2])
with top_c1:
    with st.expander("➕ Add New Course"):
        with st.form("add_course_form"):
            cname = st.text_input("Course Name", placeholder="e.g. System Design Mastery")
            cdesc = st.text_area("Description", height=70)
            cicon = st.text_input("Icon Emoji", value="📘")
            ctarget = st.number_input("Target Days", min_value=1, max_value=365, value=30)
            if st.form_submit_button("Create Course", type="primary"):
                try:
                    create_course(storage, uid, cname, cdesc, cicon, target_days=int(ctarget))
                    st.success(f"Course '{cname}' created!")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
with top_c2:
    if st.button("🎯 Install 'Placement Core' Seed", use_container_width=True):
        cid = install_seed_course(storage, uid)
        regenerate_future_plan(storage, uid)
        st.success("Placement Core course ready!")
        st.rerun()
with top_c3:
    if st.button("📥 Add Course via Excel", use_container_width=True):
        st.switch_page("pages/10_admin_content.py")

courses = list_courses(storage, uid)
archived = list_archived_courses(storage, uid)

# Course Cards Grid
if not courses:
    render_empty_state("No courses yet", "Create a course, install Placement Core, or upload an Excel workbook.", "📚")
else:
    cols = st.columns(2)
    for idx, c in enumerate(courses):
        with cols[idx % 2]:
            status_pill = (
                "<span class='badge-pill pill-strong'>ACTIVE</span>"
                if c["status"] == "active"
                else "<span class='badge-pill pill-weak'>INACTIVE</span>"
            )
            st.markdown(
                f"""
                <div class="glass-card" style="border-left: 4px solid {c['color']};">
                    <div style="display:flex; justify-content:space-between; align-items:center;">
                        <h3 style="margin:0;">{c['icon']} {c['name']}</h3>
                        {status_pill}
                    </div>
                    <p style="color:#94a3b8; font-size:0.9rem; margin:6px 0;">{c['description'] or 'No description'}</p>
                    <div style="font-size:0.85rem; color:#cbd5e1;">
                        📖 {c['topic_count']} Topics • ❓ {c['question_count']} Questions • 📝 {c['test_count']} Tests • 📊 {c['progress_pct']}% Done
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            b1, b2, b3, b4 = st.columns(4)
            if b1.button("Open", key=f"open_{c['id']}", use_container_width=True):
                st.session_state["selected_course_id"] = c["id"]
            new_stat = "inactive" if c["status"] == "active" else "active"
            if b2.button("Pause" if c["status"] == "active" else "Activate", key=f"tog_{c['id']}", use_container_width=True):
                toggle_course_status(storage, uid, c["id"], new_stat)
                regenerate_future_plan(storage, uid)
                st.rerun()
            if b3.button("Duplicate", key=f"dup_{c['id']}", use_container_width=True):
                duplicate_course(storage, uid, c["id"])
                st.success("Duplicated!")
                st.rerun()
            if b4.button("Remove", key=f"rem_{c['id']}", use_container_width=True):
                confirm_remove_course_dialog(c)

# Trash Section
if archived:
    with st.expander(f"🗑️ Trash ({len(archived)} archived courses - 30-day retention)"):
        for ac in archived:
            tc1, tc2, tc3 = st.columns([3, 1, 1])
            tc1.write(f"**{ac['icon']} {ac['name']}** ({ac['question_count']} Qs, {ac['topic_count']} Topics)")
            if tc2.button("♻️ Restore", key=f"rest_{ac['id']}"):
                restore_course(storage, uid, ac["id"])
                regenerate_future_plan(storage, uid)
                st.rerun()
            if tc3.button("❌ Delete Forever", key=f"perm_{ac['id']}"):
                permanently_delete_course(storage, uid, ac["id"], delete_history=False)
                st.rerun()

# Selected Course Detail Workspace
sel_cid = st.session_state.get("selected_course_id")
if sel_cid:
    course = get_course(storage, uid, int(sel_cid))
    if course and course["deleted_at"] is None:
        st.markdown("---")
        st.header(f"{course['icon']} {course['name']} – Workspace")
        tab_syl, tab_q, tab_t, tab_s = st.tabs(["📖 Syllabus", "❓ Question Bank", "📝 Tests", "⚙️ Course Settings"])

        # --- TAB 1: SYLLABUS ---
        with tab_syl:
            sc1, sc2, sc3 = st.columns(3)
            sc1.download_button(
                "⬇️ Download Template",
                data=build_template_workbook_bytes(),
                file_name="PlacementPro_Template.xlsx",
                use_container_width=True,
            )
            sc2.download_button(
                "📤 Export Syllabus",
                data=export_course_syllabus_excel(storage, uid, course["id"]),
                file_name=f"{course['name']}_syllabus.xlsx",
                use_container_width=True,
            )
            with sc3.popover("📥 Upload Syllabus Excel"):
                up_syl = st.file_uploader("Excel/CSV", type=["xlsx", "xls", "csv"], key="up_syl_file")
                if up_syl and st.button("Import Syllabus", key="btn_imp_syl"):
                    prev = parse_and_validate_import(storage, uid, up_syl.getvalue(), up_syl.name, default_course_name=course["name"])
                    res = commit_import(storage, uid, prev, auto_create_courses=False)
                    regenerate_future_plan(storage, uid)
                    st.success(f"Added {res['added']} items (Batch {res['batch_id']}).")
                    st.rerun()

            with st.expander("➕ Add Syllabus Topic Manually"):
                with st.form("add_syl_manual"):
                    s_subj = st.text_input("Subject", value="DSA")
                    s_top = st.text_input("Topic")
                    s_sub = st.text_input("Subtopic")
                    s_day = st.number_input("Day No", min_value=1, max_value=365, value=1)
                    s_min = st.number_input("Est Minutes", min_value=5, max_value=300, value=45)
                    s_pri = st.selectbox("Priority", ["High", "Medium", "Low"])
                    if st.form_submit_button("Add Topic") and s_top.strip():
                        storage.execute(
                            """
                            INSERT INTO syllabus_topics(user_id, course_id, subject, topic, subtopic, day_no, est_minutes, priority, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (uid, course["id"], s_subj.strip(), s_top.strip(), s_sub.strip(), int(s_day), int(s_min), s_pri, now_utc_iso()),
                        )
                        regenerate_future_plan(storage, uid)
                        st.rerun()

            topics = storage.query_all(
                "SELECT id, subject, topic, subtopic, day_no, est_minutes, priority, completed FROM syllabus_topics WHERE user_id = ? AND course_id = ? AND is_deleted = 0 ORDER BY day_no, id",
                (uid, course["id"]),
            )
            if topics:
                df_t = pd.DataFrame(topics)
                df_t["delete"] = False
                edited_t = st.data_editor(df_t, use_container_width=True, hide_index=True, key="syl_editor")
                if st.button("💾 Save Syllabus Changes / Delete Checked"):
                    for _, row in edited_t.iterrows():
                        if row["delete"]:
                            storage.execute("UPDATE syllabus_topics SET is_deleted = 1 WHERE id = ? AND user_id = ?", (int(row["id"]), uid))
                            clean_orphan_tasks_for_topic(storage, uid, int(row["id"]))
                        else:
                            storage.execute(
                                "UPDATE syllabus_topics SET subject=?, topic=?, subtopic=?, day_no=?, est_minutes=?, priority=?, completed=? WHERE id=? AND user_id=?",
                                (row["subject"], row["topic"], row["subtopic"], int(row["day_no"] or 1), int(row["est_minutes"]), row["priority"], int(bool(row["completed"])), int(row["id"]), uid),
                            )
                    regenerate_future_plan(storage, uid)
                    st.success("Syllabus updated & future plan synced!")
                    st.rerun()
            else:
                render_empty_state("No syllabus topics", "Add topics manually or upload an Excel file.", "📖")

        # --- TAB 2: QUESTION BANK ---
        with tab_q:
            qc1, qc2, qc3 = st.columns(3)
            qc1.download_button(
                "📤 Export Questions Excel",
                data=export_course_questions_excel(storage, uid, course["id"]),
                file_name=f"{course['name']}_questions.xlsx",
                use_container_width=True,
            )
            with qc2.popover("📥 Upload / Replace Excel"):
                up_q = st.file_uploader("Upload Questions Excel/CSV", type=["xlsx", "xls", "csv"], key="up_q_file")
                replace_mode = st.checkbox("⚠️ Replace ALL existing questions in this course", value=False)
                if up_q:
                    prev_q = parse_and_validate_import(storage, uid, up_q.getvalue(), up_q.name, default_course_name=course["name"])
                    st.write(f"New: **{len(prev_q.questions)}** | Duplicates: **{prev_q.duplicate_count}** | Errors: **{prev_q.error_count}**")
                    if st.button("Commit Question Import", type="primary", key="btn_imp_q"):
                        res = commit_import(
                            storage, uid, prev_q,
                            duplicate_mode="skip",
                            replace_course_id=course["id"] if replace_mode else None,
                        )
                        st.success(f"Imported {res['added']} items (Batch `{res['batch_id']}`).")
                        st.rerun()
            with qc3.popover("🗑️ Delete All Questions"):
                typed_del = st.text_input("Type `DELETE ALL` to confirm", key="del_all_q_conf")
                if st.button("Delete All in Bank", type="primary", disabled=(typed_del != "DELETE ALL")):
                    storage.execute("UPDATE questions SET is_deleted = 1 WHERE user_id = ? AND course_id = ?", (uid, course["id"]))
                    st.success("All questions deleted.")
                    st.rerun()

            # Search & Filters + Pagination
            f1, f2, f3 = st.columns([2, 1, 1])
            search_txt = f1.text_input("🔍 Search question text or topic", key="qb_search")
            diff_filter = f2.selectbox("Difficulty", ["All", "Easy", "Medium", "Hard"], key="qb_diff")
            ver_filter = f3.selectbox("Verified", ["All", "Verified", "Unverified"], key="qb_ver")

            sql = "SELECT id, subject, topic, qtype, difficulty, question, verified, marks FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0"
            params: list = [uid, course["id"]]
            if search_txt.strip():
                sql += " AND (LOWER(question) LIKE ? OR LOWER(topic) LIKE ? OR LOWER(subject) LIKE ?)"
                like = f"%{search_txt.strip().lower()}%"
                params.extend([like, like, like])
            if diff_filter != "All":
                sql += " AND difficulty = ?"
                params.append(diff_filter)
            if ver_filter == "Verified":
                sql += " AND verified = 1"
            elif ver_filter == "Unverified":
                sql += " AND verified = 0"

            sql += " ORDER BY id DESC"
            all_qs = storage.query_all(sql, params)
            page_size = 25
            total_pages = max(1, (len(all_qs) + page_size - 1) // page_size)
            pg = st.number_input("Page", min_value=1, max_value=total_pages, value=1, key="qb_page")
            page_qs = all_qs[(pg - 1) * page_size : pg * page_size]
            st.caption(f"Showing {len(page_qs)} of {len(all_qs)} questions (Page {pg}/{total_pages})")
            if page_qs:
                df_q = pd.DataFrame(page_qs)
                df_q["delete"] = False
                ed_q = st.data_editor(df_q, use_container_width=True, hide_index=True, key="qb_editor")
                if st.button("💾 Save / Delete Checked Questions"):
                    for _, row in ed_q.iterrows():
                        if row["delete"]:
                            storage.execute("UPDATE questions SET is_deleted = 1 WHERE id = ? AND user_id = ?", (int(row["id"]), uid))
                        else:
                            storage.execute(
                                "UPDATE questions SET difficulty=?, verified=?, marks=? WHERE id=? AND user_id=?",
                                (row["difficulty"], int(bool(row["verified"])), float(row["marks"]), int(row["id"]), uid),
                            )
                    st.success("Question bank updated!")
                    st.rerun()

        # --- TAB 3: TESTS ---
        with tab_t:
            tests = storage.query_all(
                "SELECT id, test_name, test_type, duration_min, total_marks, pass_percent FROM tests WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
                (uid, course["id"]),
            )
            if not tests:
                render_empty_state("No tests in this course", "Upload tests via Excel or create a Custom Test on the Tests page.", "📝")
            else:
                st.dataframe(pd.DataFrame(tests), use_container_width=True, hide_index=True)

        # --- TAB 4: COURSE SETTINGS ---
        with tab_s:
            with st.form("course_settings_form"):
                new_n = st.text_input("Rename Course", value=course["name"])
                new_d = st.text_area("Description", value=course["description"])
                new_i = st.text_input("Icon", value=course["icon"])
                new_col = st.color_picker("Accent Color", value=course["color"])
                new_td = st.number_input("Target Days", min_value=1, max_value=365, value=int(course["target_days"]))
                if st.form_submit_button("Save Course Settings", type="primary"):
                    update_course(storage, uid, course["id"], new_n, new_d, new_i, new_col, int(new_td))
                    st.success("Course updated!")
                    st.rerun()
