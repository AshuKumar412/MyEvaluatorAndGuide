"""Admin / Content Manager: Excel ETL Hub, Preview, Dedupe, Import History & Rollback."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from core.backup import export_user_backup_json
from core.exporter import build_template_workbook_bytes
from core.importer import (
    bulk_delete_from_excel,
    commit_import,
    parse_and_validate_import,
    rollback_import_batch,
)
from core.planner import regenerate_future_plan
from core.storage import today_str
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()

st.title("📥 Admin / Content Manager (Excel Hub)")
st.caption("Upload multi-sheet Excel workbooks (.xlsx/.xls/.csv) to add courses, syllabus, questions, and tests with full validation & rollback.")

t1, t2, t3 = st.tabs(["📤 Upload & Import Excel", "📜 Import History & Rollback", "🗑️ Bulk Remove via Excel"])

with t1:
    st.download_button(
        "⬇️ Download Official PlacementPro_Template.xlsx",
        data=build_template_workbook_bytes(),
        file_name="PlacementPro_Template.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    uploaded = st.file_uploader(
        "Upload Excel (.xlsx, .xls) or CSV (.csv) — Max 10 MB / 20,000 rows (.xlsm rejected)",
        type=["xlsx", "xls", "csv"],
        key="admin_excel_up",
    )

    if uploaded:
        prog_bar = st.progress(0.0, text="Validating workbook...")
        try:
            preview = parse_and_validate_import(
                storage,
                uid,
                uploaded.getvalue(),
                uploaded.name,
                progress_cb=lambda p: prog_bar.progress(p, text="Scanning & validating rows..."),
            )
            prog_bar.progress(1.0, text="Validation complete!")

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Rows Scanned", preview.total_rows_scanned)
            m2.metric("New Valid Rows", preview.valid_count)
            m3.metric("Duplicates Detected", preview.duplicate_count)
            m4.metric("Invalid Rows", preview.error_count)

            for w in preview.warnings:
                st.warning(w)

            if preview.errors:
                st.error(f"{preview.error_count} row(s) failed validation.")
                err_df = pd.DataFrame(
                    [{"Sheet": e.sheet, "Row": e.row_number, "Reason": e.reason} for e in preview.errors[:20]]
                )
                st.dataframe(err_df, use_container_width=True, hide_index=True)
                st.download_button(
                    "⬇️ Download Full Error Report Excel",
                    data=preview.to_error_excel(),
                    file_name="import_errors.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )

            if preview.questions:
                st.subheader("Preview: First 20 New Questions")
                st.dataframe(
                    pd.DataFrame(preview.questions[:20])[["course_name", "subject", "topic", "difficulty", "question", "correct"]],
                    use_container_width=True,
                    hide_index=True,
                )

            st.markdown("---")
            dup_mode = st.radio(
                "Duplicate Handling",
                ["skip", "update", "import_all"],
                format_func=lambda x: {"skip": "Skip duplicates (Recommended)", "update": "Update existing questions", "import_all": "Import all anyway"}[x],
                horizontal=True,
            )
            auto_create = st.checkbox("Auto-create missing courses referenced in sheets", value=True)

            c_go, c_cancel = st.columns(2)
            if c_go.button("✅ Commit Valid Rows in One Transaction", type="primary", use_container_width=True, disabled=(preview.valid_count == 0 and dup_mode == "skip")):
                res = commit_import(storage, uid, preview, duplicate_mode=dup_mode, auto_create_courses=auto_create)
                regenerate_future_plan(storage, uid)
                st.success(f"Import committed! Batch `{res['batch_id']}` — Added: {res['added']}, Updated: {res['updated']}, Skipped/Failed: {res['failed']}.")
                # Offer immediate post-upload backup download
                b_json = export_user_backup_json(storage, uid)
                st.download_button(
                    "💾 Download Post-Import JSON Backup",
                    data=b_json,
                    file_name=f"placementpro_after_import_{today_str()}.json",
                    mime="application/json",
                )
            if c_cancel.button("❌ Cancel", use_container_width=True):
                st.info("Import cancelled. Nothing was written to the database.")
        except Exception as exc:
            prog_bar.empty()
            st.error(f"Could not process file: {exc}")

with t2:
    batches = storage.query_all(
        "SELECT * FROM import_batches WHERE user_id = ? ORDER BY created_at DESC LIMIT 30",
        (uid,),
    )
    if not batches:
        render_empty_state("No import history yet", "Uploaded Excel batches will appear here with 1-click rollback.", "📜")
    else:
        for b in batches:
            bc1, bc2 = st.columns([4, 1])
            bc1.markdown(
                f"**{b['filename']}** (`{b['id']}`) • Status: `{b['status']}` • Added: {b['rows_added']} | Updated: {b['rows_updated']} | Failed: {b['rows_failed']} • {b['created_at'][:19]}"
            )
            if b["status"] == "committed":
                if bc2.button("↩️ Rollback", key=f"rb_{b['id']}", use_container_width=True):
                    rb_res = rollback_import_batch(storage, uid, b["id"])
                    regenerate_future_plan(storage, uid)
                    st.success(f"Rolled back batch `{b['id']}`: {rb_res}")
                    st.rerun()

with t3:
    st.warning("Upload an Excel/CSV with `question_id` (or `question` text, or `topic`) to bulk-delete matching items.")
    del_up = st.file_uploader("Upload Bulk Delete Sheet", type=["xlsx", "xls", "csv"], key="bulk_del_up")
    if del_up:
        confirm_bulk = st.checkbox("I confirm I want to delete all matching items from my bank.")
        if st.button("🗑️ Execute Bulk Delete", type="primary", disabled=not confirm_bulk):
            dres = bulk_delete_from_excel(storage, uid, del_up.getvalue(), del_up.name)
            st.success(f"Deleted {dres['questions_deleted']} questions and {dres['topics_deleted']} topics.")
