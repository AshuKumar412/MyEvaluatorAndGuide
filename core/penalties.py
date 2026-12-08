"""Idempotent catch-up evaluation, strict-mode penalties, debt tasks, and Leave Passes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from core.scoring import compute_daily_score
from core.storage import Storage, now_utc_iso, today_str

STRICT_MULTIPLIERS = {
    "Normal": 1.0,
    "Strict": 1.5,
    "Hardcore": 2.5,
}
BASE_ABSENT_PENALTY = 50
BASE_WEAK_DAY_PENALTY = 20
MAX_DAILY_PENALTY = 150


def _level_from_xp(xp: int) -> int:
    """Map XP to level (1..5+)."""
    if xp >= 5000:
        return 5
    if xp >= 2500:
        return 4
    if xp >= 1000:
        return 3
    if xp >= 300:
        return 2
    return 1


def evaluate_missed_days(
    storage: Storage,
    user_id: int,
    reference_today: str | None = None,
) -> dict[str, Any]:
    """Evaluate all unevaluated past days up to yesterday (idempotent)."""
    settings = storage.query_one("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
    stats = storage.query_one("SELECT * FROM user_stats WHERE user_id = ?", (user_id,))
    if not settings or not stats:
        return {"evaluated": [], "red_alert": False}

    tz = settings.get("timezone", "Asia/Kolkata")
    today = reference_today or today_str(tz)
    today_dt = datetime.strptime(today, "%Y-%m-%d").date()
    yesterday_dt = today_dt - timedelta(days=1)

    start_date_str = settings.get("start_date") or today
    last_eval = stats.get("last_evaluated_date")
    if last_eval:
        cursor_dt = datetime.strptime(last_eval, "%Y-%m-%d").date() + timedelta(days=1)
    else:
        cursor_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()

    strict_level = settings.get("strict_level", "Normal")
    mult = STRICT_MULTIPLIERS.get(strict_level, 1.0)

    evaluated_dates: list[dict[str, Any]] = []
    xp = int(stats["xp"])
    streak = int(stats["streak"])
    best_streak = int(stats["best_streak"])
    freeze_tokens = int(stats["freeze_tokens"])
    now = now_utc_iso()

    while cursor_dt <= yesterday_dt:
        d_str = cursor_dt.strftime("%Y-%m-%d")
        existing = storage.query_one(
            "SELECT id FROM daily_evaluations WHERE user_id = ? AND eval_date = ?",
            (user_id, d_str),
        )
        if existing:
            cursor_dt += timedelta(days=1)
            continue

        # Check leave pass
        leave = storage.query_one(
            "SELECT * FROM leave_logs WHERE user_id = ? AND leave_date = ?",
            (user_id, d_str),
        )
        if leave:
            storage.execute(
                """
                INSERT INTO daily_evaluations(
                    user_id, eval_date, status, completion_pct, daily_score, grade,
                    xp_delta, penalty_applied, leave_used, freeze_used, details_json, evaluated_at
                )
                VALUES (?, ?, 'LEAVE', 100.0, 75.0, 'A', 0, 0, 1, 0, ?, ?)
                """,
                (user_id, d_str, json.dumps({"reason": leave["reason"]}), now),
            )
            evaluated_dates.append({"date": d_str, "status": "LEAVE", "penalty": 0})
            cursor_dt += timedelta(days=1)
            continue

        # Gather day's tasks, attempts, practice logs
        plans = storage.query_all(
            "SELECT * FROM daily_plans WHERE user_id = ? AND plan_date = ?",
            (user_id, d_str),
        )
        attempts = storage.query_all(
            "SELECT * FROM attempts WHERE user_id = ? AND attempt_date = ? AND status = 'submitted'",
            (user_id, d_str),
        )
        plogs = storage.query_all(
            "SELECT * FROM practice_logs WHERE user_id = ? AND log_date = ?",
            (user_id, d_str),
        )

        total_tasks = len(plans)
        done_tasks = sum(1 for p in plans if p["status"] == "done")
        if total_tasks > 0:
            comp_pct = round((done_tasks / total_tasks) * 100.0, 1)
        elif attempts or plogs:
            comp_pct = 100.0
        else:
            comp_pct = 0.0

        has_activity = done_tasks > 0 or len(attempts) > 0 or len(plogs) > 0
        avg_acc = (
            sum(float(a["accuracy"]) for a in attempts) / len(attempts)
            if attempts
            else (70.0 if plogs else 0.0)
        )
        score, grade = compute_daily_score(comp_pct, avg_acc, 80.0 if has_activity else 0.0, streak)

        penalty = 0
        freeze_used = 0
        if not has_activity and comp_pct == 0.0:
            status = "ABSENT"
            raw_pen = int(round(BASE_ABSENT_PENALTY * mult))
            penalty = min(MAX_DAILY_PENALTY, raw_pen)
            if freeze_tokens > 0:
                freeze_tokens -= 1
                freeze_used = 1
                penalty = 0
                storage.execute(
                    "INSERT OR IGNORE INTO leave_logs(user_id, leave_date, reason, pass_type, created_at) VALUES (?, ?, 'Auto Streak Freeze', 'freeze_token', ?)",
                    (user_id, d_str, now),
                )
            else:
                streak = 0
                # Convert pending tasks into DEBT tasks for today
                pending = [p for p in plans if p["status"] == "pending"]
                for p in pending:
                    storage.execute(
                        """
                        INSERT INTO daily_plans(
                            user_id, plan_date, day_no, course_id, topic_id, subject, topic,
                            title, task_type, est_minutes, status, is_debt, is_recovery, source_ref
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 1, 0, ?)
                        """,
                        (
                            user_id, today, p["day_no"], p["course_id"], p["topic_id"],
                            p["subject"], p["topic"], f"[DEBT] {p['title']}",
                            p["task_type"], p["est_minutes"], f"debt_from_{d_str}",
                        ),
                    )
                    storage.execute(
                        "UPDATE daily_plans SET status = 'missed' WHERE id = ?",
                        (p["id"],),
                    )
        elif comp_pct < 60.0:
            status = "WEAK_DAY"
            penalty = min(MAX_DAILY_PENALTY, int(round(BASE_WEAK_DAY_PENALTY * mult)))
        else:
            status = "PRESENT"
            streak += 1
            best_streak = max(best_streak, streak)

        xp_delta = -penalty
        xp = max(0, xp + xp_delta)
        if penalty > 0:
            storage.execute(
                """
                INSERT INTO xp_ledger(user_id, event_date, source, ref_id, xp_delta, reason, created_at)
                VALUES (?, ?, 'penalty', ?, ?, ?, ?)
                """,
                (user_id, d_str, d_str, xp_delta, f"{status} penalty ({strict_level})", now),
            )

        storage.execute(
            """
            INSERT INTO daily_evaluations(
                user_id, eval_date, status, completion_pct, daily_score, grade,
                xp_delta, penalty_applied, leave_used, freeze_used, details_json, evaluated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                user_id, d_str, status, comp_pct, score, grade,
                xp_delta, penalty, freeze_used,
                json.dumps({"strict_level": strict_level}), now,
            ),
        )
        evaluated_dates.append({"date": d_str, "status": status, "penalty": penalty})
        cursor_dt += timedelta(days=1)

    new_level = int(stats["level"])
    computed_lvl = _level_from_xp(xp)
    if strict_level == "Hardcore":
        new_level = computed_lvl
    else:
        new_level = max(new_level, computed_lvl)

    last_eval_str = yesterday_dt.strftime("%Y-%m-%d") if yesterday_dt >= datetime.strptime(start_date_str, "%Y-%m-%d").date() else stats.get("last_evaluated_date")
    storage.execute(
        """
        UPDATE user_stats
        SET xp = ?, level = ?, streak = ?, best_streak = ?, freeze_tokens = ?, last_evaluated_date = ?
        WHERE user_id = ?
        """,
        (xp, new_level, streak, best_streak, freeze_tokens, last_eval_str, user_id),
    )

    # Check 3 absents in last 7 days -> Red Alert + mandatory recovery
    week_ago = (today_dt - timedelta(days=7)).strftime("%Y-%m-%d")
    abs_row = storage.query_one(
        """
        SELECT COUNT(*) AS cnt FROM daily_evaluations
        WHERE user_id = ? AND eval_date >= ? AND status = 'ABSENT'
        """,
        (user_id, week_ago),
    )
    absents_7d = int(abs_row["cnt"]) if abs_row else 0
    red_alert = absents_7d >= 3

    if red_alert:
        existing_rec = storage.query_one(
            "SELECT id FROM daily_plans WHERE user_id = ? AND plan_date = ? AND is_recovery = 1",
            (user_id, today),
        )
        if not existing_rec:
            storage.execute(
                """
                INSERT INTO daily_plans(
                    user_id, plan_date, day_no, subject, topic, title,
                    task_type, est_minutes, status, is_debt, is_recovery, source_ref
                )
                VALUES (?, ?, 1, 'Recovery', 'Discipline Reset', 'Mandatory Recovery: Complete 20 Mixed Questions & Clear Debt', 'recovery', 45, 'pending', 1, 1, 'red_alert')
                """,
                (user_id, today),
            )

    return {"evaluated": evaluated_dates, "red_alert": red_alert, "absents_7d": absents_7d}


def get_leave_passes_remaining(storage: Storage, user_id: int, ref_date: str | None = None) -> int:
    """Return remaining Leave Passes for the current month."""
    settings = storage.query_one("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
    monthly = int(settings["monthly_leave_passes"]) if settings else 2
    tz = settings.get("timezone", "Asia/Kolkata") if settings else "Asia/Kolkata"
    d_str = ref_date or today_str(tz)
    month_prefix = d_str[:7]
    used_row = storage.query_one(
        """
        SELECT COUNT(*) AS cnt FROM leave_logs
        WHERE user_id = ? AND pass_type = 'leave_pass' AND leave_date LIKE ?
        """,
        (user_id, f"{month_prefix}%"),
    )
    used = int(used_row["cnt"]) if used_row else 0
    return max(0, monthly - used)


def use_leave_pass(
    storage: Storage, user_id: int, target_date: str, reason: str, ref_today: str | None = None
) -> tuple[bool, str]:
    """Consume a Leave Pass for today or yesterday (<=24h retroactive)."""
    settings = storage.query_one("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
    tz = settings.get("timezone", "Asia/Kolkata") if settings else "Asia/Kolkata"
    today = ref_today or today_str(tz)
    today_dt = datetime.strptime(today, "%Y-%m-%d").date()
    target_dt = datetime.strptime(target_date, "%Y-%m-%d").date()

    delta_days = (today_dt - target_dt).days
    if delta_days > 1 or delta_days < -7:
        return False, "Leave Pass can only be used for today, upcoming 7 days, or yesterday (within 24h)."

    if get_leave_passes_remaining(storage, user_id, today) <= 0:
        return False, "No Leave Passes remaining for this month."

    existing = storage.query_one(
        "SELECT id FROM leave_logs WHERE user_id = ? AND leave_date = ?",
        (user_id, target_date),
    )
    if existing:
        return False, f"Leave already logged for {target_date}."

    now = now_utc_iso()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO leave_logs(user_id, leave_date, reason, pass_type, created_at) VALUES (?, ?, ?, 'leave_pass', ?)",
            (user_id, target_date, reason.strip() or "Personal emergency", now),
        )
        # If yesterday was already evaluated as ABSENT, reverse penalty
        ev = conn.execute(
            "SELECT * FROM daily_evaluations WHERE user_id = ? AND eval_date = ? AND status = 'ABSENT'",
            (user_id, target_date),
        ).fetchone()
        if ev:
            refund = int(ev["penalty_applied"])
            conn.execute(
                "UPDATE daily_evaluations SET status = 'LEAVE', penalty_applied = 0, xp_delta = 0, leave_used = 1 WHERE id = ?",
                (ev["id"],),
            )
            if refund > 0:
                conn.execute(
                    "UPDATE user_stats SET xp = xp + ? WHERE user_id = ?",
                    (refund, user_id),
                )
    return True, f"Leave Pass applied for {target_date}. Streak protected!"
