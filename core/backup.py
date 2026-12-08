"""Full JSON backup export/restore with schema validation and backup reminder logic."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from core.migrations import SCHEMA_VERSION
from core.storage import Storage, now_utc_iso

BACKUP_TABLES = [
    "user_settings",
    "user_stats",
    "courses",
    "syllabus_topics",
    "questions",
    "tests",
    "test_questions",
    "attempts",
    "daily_plans",
    "daily_evaluations",
    "mistakes",
    "spaced_rep_queue",
    "practice_logs",
    "badges_earned",
    "xp_ledger",
    "import_batches",
    "leave_logs",
]


def export_user_backup_json(storage: Storage, user_id: int) -> str:
    """Export all user-scoped data into a versioned JSON string."""
    user = storage.query_one("SELECT id, username, created_at FROM users WHERE id = ?", (user_id,))
    data: dict[str, Any] = {}
    for tbl in BACKUP_TABLES:
        data[tbl] = storage.query_all(f"SELECT * FROM {tbl} WHERE user_id = ?", (user_id,))

    payload = {
        "app": "PlacementPro",
        "schema_version": SCHEMA_VERSION,
        "exported_at": now_utc_iso(),
        "username": user["username"] if user else "",
        "data": data,
    }
    storage.execute(
        "UPDATE user_settings SET last_backup_at = ? WHERE user_id = ?",
        (now_utc_iso(), user_id),
    )
    return json.dumps(payload, indent=2, ensure_ascii=False)


def import_user_backup_json(
    storage: Storage, user_id: int, raw_json: str
) -> tuple[bool, str]:
    """Validate and restore a JSON backup atomically inside a single transaction."""
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return False, f"Invalid JSON file: {exc}"

    if not isinstance(payload, dict) or payload.get("app") != "PlacementPro":
        return False, "Unrecognized backup format (missing PlacementPro header)."

    ver = payload.get("schema_version")
    if not isinstance(ver, int) or ver > SCHEMA_VERSION:
        return False, f"Incompatible schema_version: {ver} (supported <= {SCHEMA_VERSION})."

    data = payload.get("data")
    if not isinstance(data, dict):
        return False, "Corrupt backup: missing 'data' object."

    # Restore inside one atomic transaction (rolls back on any error)
    try:
        with storage.transaction() as conn:
            # Clear existing user data in reverse dependency order
            for tbl in reversed(BACKUP_TABLES):
                conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (user_id,))

            for tbl in BACKUP_TABLES:
                rows = data.get(tbl, [])
                if not isinstance(rows, list):
                    raise ValueError(f"Corrupt table '{tbl}' in backup.")
                if not rows:
                    continue
                for r in rows:
                    r_copy = dict(r)
                    r_copy["user_id"] = user_id
                    cols = list(r_copy.keys())
                    placeholders = ",".join("?" for _ in cols)
                    col_sql = ",".join(cols)
                    conn.execute(
                        f"INSERT INTO {tbl} ({col_sql}) VALUES ({placeholders})",
                        [r_copy[c] for c in cols],
                    )
        return True, "Backup restored successfully! All courses, questions, attempts, and XP recovered."
    except Exception as exc:
        return False, f"Restore aborted & rolled back safely: {exc}"


def needs_backup_reminder(storage: Storage, user_id: int) -> tuple[bool, str]:
    """Return True if >3 days since last backup or a big upload happened after last backup."""
    s = storage.query_one(
        "SELECT last_backup_at, last_upload_at FROM user_settings WHERE user_id = ?",
        (user_id,),
    )
    if not s:
        return False, ""
    last_b = s.get("last_backup_at")
    last_u = s.get("last_upload_at")
    if not last_b:
        return True, "No backup downloaded yet. Cloud storage is ephemeral!"
    try:
        b_dt = datetime.fromisoformat(last_b)
        if last_u and datetime.fromisoformat(last_u) > b_dt:
            return True, "New content uploaded since your last backup!"
        if (datetime.now(timezone.utc) - b_dt).days >= 3:
            return True, "It's been 3+ days since your last JSON backup."
    except Exception:
        return True, "Download a fresh JSON backup."
    return False, ""
