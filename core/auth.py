"""Multi-user authentication with salted scrypt PIN hashing and rate-limited lockout."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from core.storage import Storage, now_utc_iso, today_str

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
PIN_RE = re.compile(r"^\d{4}$")

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 5

DEFAULT_COMPANY_WEIGHTS = {
    "Service": {"Quant": 0.25, "Reasoning": 0.25, "Verbal": 0.20, "DSA": 0.15, "Core CS": 0.15},
    "Product": {"DSA": 0.45, "Core CS": 0.25, "Quant": 0.10, "Reasoning": 0.10, "Verbal": 0.10},
    "Startup": {"DSA": 0.35, "Core CS": 0.30, "System Design": 0.15, "Verbal": 0.10, "Reasoning": 0.10},
}


def _hash_pin(pin: str, salt_hex: str | None = None) -> tuple[str, str]:
    """Hash a 4-digit PIN using scrypt with a 16-byte random salt."""
    salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
    digest = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return digest.hex(), salt.hex()


def verify_pin(pin: str, stored_hash: str, salt_hex: str) -> bool:
    """Constant-time PIN verification."""
    computed, _ = _hash_pin(pin, salt_hex)
    return hmac.compare_digest(computed, stored_hash)


def register_user(
    storage: Storage,
    username: str,
    pin: str,
    timezone_name: str = "Asia/Kolkata",
) -> tuple[bool, str, int | None]:
    """Create a new user with default settings and stats."""
    uname = username.strip()
    if not USERNAME_RE.match(uname):
        return False, "Username must be 3–24 characters (letters, numbers, underscore).", None
    if not PIN_RE.match(pin.strip()):
        return False, "PIN must be exactly 4 digits.", None

    existing = storage.query_one("SELECT id FROM users WHERE username = ?", (uname,))
    if existing:
        return False, "Username already exists. Please sign in.", None

    pin_hash, salt_hex = _hash_pin(pin.strip())
    created = now_utc_iso()
    start_d = today_str(timezone_name)
    drive_d = (datetime.strptime(start_d, "%Y-%m-%d") + timedelta(days=90)).strftime("%Y-%m-%d")

    with storage.transaction() as conn:
        cur = conn.execute(
            """
            INSERT INTO users(username, pin_hash, pin_salt, failed_attempts, locked_until, created_at)
            VALUES (?, ?, ?, 0, NULL, ?)
            """,
            (uname, pin_hash, salt_hex, created),
        )
        user_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO user_settings(
                user_id, start_date, drive_date, target_company, daily_hours,
                language, strict_level, lock_level, timezone, monthly_leave_passes,
                company_weights_json, pomodoro_state_json
            )
            VALUES (?, ?, ?, 'Product', 4.0, 'Python', 'Normal', 'Focus', ?, 2, ?, '{}')
            """,
            (user_id, start_d, drive_d, timezone_name, json.dumps(DEFAULT_COMPANY_WEIGHTS)),
        )
        conn.execute(
            """
            INSERT INTO user_stats(
                user_id, xp, level, streak, best_streak, freeze_tokens,
                last_active_date, last_evaluated_date
            )
            VALUES (?, 0, 1, 0, 0, 0, ?, NULL)
            """,
            (user_id, start_d),
        )

    return True, f"Account '{uname}' created! Welcome to PlacementPro.", user_id


def authenticate_user(storage: Storage, username: str, pin: str) -> tuple[bool, str, dict[str, Any] | None]:
    """Authenticate username + 4-digit PIN with 5-attempt / 5-minute lockout."""
    uname = username.strip()
    user = storage.query_one("SELECT * FROM users WHERE username = ?", (uname,))
    if not user:
        return False, "Invalid username or PIN.", None

    now_utc = datetime.now(timezone.utc)
    if user.get("locked_until"):
        locked_dt = datetime.fromisoformat(user["locked_until"])
        if now_utc < locked_dt:
            remaining_sec = int((locked_dt - now_utc).total_seconds()) + 1
            mins, secs = divmod(remaining_sec, 60)
            return False, f"Account locked due to too many failed PIN attempts. Try again in {mins}m {secs}s.", None
        storage.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
            (user["id"],),
        )
        user["failed_attempts"] = 0

    if not PIN_RE.match(pin.strip()) or not verify_pin(pin.strip(), user["pin_hash"], user["pin_salt"]):
        attempts = int(user["failed_attempts"]) + 1
        if attempts >= MAX_FAILED_ATTEMPTS:
            locked_until = (now_utc + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
            storage.execute(
                "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                (attempts, locked_until, user["id"]),
            )
            return False, f"5 failed PIN attempts. Account locked for {LOCKOUT_MINUTES} minutes.", None
        storage.execute(
            "UPDATE users SET failed_attempts = ? WHERE id = ?",
            (attempts, user["id"]),
        )
        left = MAX_FAILED_ATTEMPTS - attempts
        return False, f"Invalid PIN. {left} attempt(s) remaining before 5-minute lockout.", None

    storage.execute(
        "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
        (user["id"],),
    )
    return True, "Signed in successfully.", user


def change_pin(storage: Storage, user_id: int, old_pin: str, new_pin: str) -> tuple[bool, str]:
    """Change user PIN after verifying current PIN."""
    user = storage.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if not user:
        return False, "User not found."
    if not verify_pin(old_pin.strip(), user["pin_hash"], user["pin_salt"]):
        return False, "Current PIN is incorrect."
    if not PIN_RE.match(new_pin.strip()):
        return False, "New PIN must be exactly 4 digits."
    new_hash, new_salt = _hash_pin(new_pin.strip())
    storage.execute(
        "UPDATE users SET pin_hash = ?, pin_salt = ? WHERE id = ?",
        (new_hash, new_salt, user_id),
    )
    return True, "PIN updated successfully."


def get_user_settings(storage: Storage, user_id: int) -> dict[str, Any]:
    """Fetch user settings with parsed company_weights."""
    row = storage.query_one("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
    if not row:
        return {}
    try:
        row["company_weights"] = json.loads(row.get("company_weights_json") or "{}")
    except Exception:
        row["company_weights"] = DEFAULT_COMPANY_WEIGHTS
    return row


def delete_user_account(storage: Storage, user_id: int) -> None:
    """Permanently delete a user and all user-scoped data via ON DELETE CASCADE."""
    storage.execute("DELETE FROM users WHERE id = ?", (user_id,))
