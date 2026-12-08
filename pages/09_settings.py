"""Settings: Preferences, Strict/Lock defaults, Backup/Restore JSON, Remote Status, Reset & Delete Account."""

from __future__ import annotations

import json
from datetime import datetime

import streamlit as st

from core.auth import change_pin, delete_user_account, get_user_settings
from core.backup import export_user_backup_json, import_user_backup_json
from core.storage import get_remote_status, sync_backup_to_remote, today_str
from ui.components import get_storage, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)

st.title("⚙️ Settings & Data Backup")

# 1. Preparation Preferences
with st.form("settings_form"):
    st.subheader("🎯 Study & Discipline Preferences")
    c1, c2 = st.columns(2)
    today = today_str()
    start_d = c1.date_input("90-Day Start Date", value=datetime.strptime(settings.get("start_date", today), "%Y-%m-%d").date())
    drive_d = c2.date_input("Placement Drive Date", value=datetime.strptime(settings.get("drive_date", today), "%Y-%m-%d").date())
    target_co = c1.selectbox("Target Company Type", ["Product", "Service", "Startup"], index=["Product", "Service", "Startup"].index(settings.get("target_company", "Product")))
    lang = c2.selectbox("Coding Language", ["Python", "C++", "Java"], index=["Python", "C++", "Java"].index(settings.get("language", "Python")))
    hours = c1.slider("Daily Study Hours", 1.0, 12.0, float(settings.get("daily_hours", 4.0)), 0.5)
    passes = c2.number_input("Monthly Leave Passes", min_value=0, max_value=10, value=int(settings.get("monthly_leave_passes", 2)))
    strict_lvl = c1.selectbox("Strict Mode Level", ["Normal", "Strict", "Hardcore"], index=["Normal", "Strict", "Hardcore"].index(settings.get("strict_level", "Normal")))
    lock_lvl = c2.selectbox("Default Exam Lock Level", ["Practice", "Focus", "Strict", "Hardcore"], index=["Practice", "Focus", "Strict", "Hardcore"].index(settings.get("lock_level", "Focus")))
    tz_val = st.selectbox("Timezone", ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London"], index=0)

    weights_str = st.text_area(
        "Company Readiness Weights (JSON)",
        value=json.dumps(settings.get("company_weights", {}), indent=2),
        height=160,
    )
    if st.form_submit_button("💾 Save Settings", type="primary"):
        try:
            parsed_w = json.loads(weights_str)
            storage.execute(
                """
                UPDATE user_settings
                SET start_date=?, drive_date=?, target_company=?, daily_hours=?, language=?,
                    strict_level=?, lock_level=?, timezone=?, monthly_leave_passes=?, company_weights_json=?
                WHERE user_id = ?
                """,
                (
                    start_d.strftime("%Y-%m-%d"), drive_d.strftime("%Y-%m-%d"), target_co,
                    float(hours), lang, strict_lvl, lock_lvl, tz_val, int(passes),
                    json.dumps(parsed_w), uid,
                ),
            )
            st.success("Settings saved!")
            st.rerun()
        except Exception as exc:
            st.error(f"Invalid settings: {exc}")

st.markdown("---")
st.subheader("💾 Backup & Restore (Ephemeral Cloud Protection)")
rem_stat = get_remote_status()
st.info(f"**Storage Backend:** {rem_stat['provider']} — {rem_stat['details']}")

b1, b2 = st.columns(2)
with b1:
    backup_json = export_user_backup_json(storage, uid)
    st.download_button(
        "⬇️ Download Full JSON Backup",
        data=backup_json,
        file_name=f"placementpro_full_backup_{today_str()}.json",
        mime="application/json",
        use_container_width=True,
    )
    if rem_stat["configured"] and st.button("☁️ Sync Backup to Remote", use_container_width=True):
        ok, msg = sync_backup_to_remote(backup_json, st.session_state.get("username", "user"))
        if ok:
            st.success(msg)
        else:
            st.error(msg)

with b2:
    up_backup = st.file_uploader("Restore from JSON Backup", type=["json"], key="restore_json_up")
    if up_backup and st.button("♻️ Restore Backup Now", type="primary", use_container_width=True):
        ok, msg = import_user_backup_json(storage, uid, up_backup.getvalue().decode("utf-8"))
        if ok:
            st.success(msg)
            st.rerun()
        else:
            st.error(msg)

st.markdown("---")
st.subheader("🔐 Security & Account")
with st.form("change_pin_form"):
    old_p = st.text_input("Current 4-Digit PIN", type="password", max_chars=4)
    new_p = st.text_input("New 4-Digit PIN", type="password", max_chars=4)
    if st.form_submit_button("Update PIN"):
        ok, msg = change_pin(storage, uid, old_p, new_p)
        if ok:
            st.success(msg)
        else:
            st.error(msg)

st.caption("Privacy Note: All your study logs, attempts, and backups are isolated by your user_id and never shared.")

with st.expander("⚠️ Danger Zone: Reset Data or Delete Account"):
    conf_txt = st.text_input("Type `DELETE MY ACCOUNT` to permanently delete your account and all data")
    if st.button("Permanently Delete My Account", type="primary", disabled=(conf_txt != "DELETE MY ACCOUNT")):
        delete_user_account(storage, uid)
        st.session_state.clear()
        st.success("Account deleted.")
        st.rerun()
