"""90-day syllabus planner with future-only regeneration, debt & weak-topic integration."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from core.spaced_rep import get_due_reviews
from core.storage import Storage, now_utc_iso, today_str
from core.weak_areas import get_top_weak_areas

PHASES = [
    (1, 30, "Phase 1: Foundations & Core DSA"),
    (31, 60, "Phase 2: Problem Solving & Core CS"),
    (61, 90, "Phase 3: Speed, Mocks & Company Drills"),
]


def get_day_number_and_phase(start_date_str: str, ref_date_str: str) -> tuple[int, str]:
    """Return clamped Day X/90 and phase name."""
    s_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    r_dt = datetime.strptime(ref_date_str, "%Y-%m-%d").date()
    day_no = max(1, (r_dt - s_dt).days + 1)
    phase = PHASES[-1][2]
    for lo, hi, label in PHASES:
        if lo <= day_no <= hi:
            phase = label
            break
    return day_no, phase


def clean_orphan_tasks_for_topic(storage: Storage, user_id: int, topic_id: int, ref_today: str | None = None) -> int:
    """Remove pending future tasks for a deleted syllabus topic while keeping past history."""
    today = ref_today or today_str()
    cur = storage.execute(
        """
        DELETE FROM daily_plans
        WHERE user_id = ? AND topic_id = ? AND status = 'pending' AND plan_date >= ?
        """,
        (user_id, topic_id, today),
    )
    return cur.rowcount


def regenerate_future_plan(
    storage: Storage, user_id: int, reference_today: str | None = None
) -> int:
    """Regenerate ONLY future pending non-debt tasks (>= today); never rewrite past days."""
    settings = storage.query_one("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
    tz = settings.get("timezone", "Asia/Kolkata") if settings else "Asia/Kolkata"
    today = reference_today or today_str(tz)
    start_date_str = settings.get("start_date", today) if settings else today
    today_dt = datetime.strptime(today, "%Y-%m-%d").date()
    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()

    active_courses = storage.query_all(
        "SELECT id FROM courses WHERE user_id = ? AND status = 'active' AND deleted_at IS NULL",
        (user_id,),
    )
    active_ids = [c["id"] for c in active_courses]

    with storage.transaction() as conn:
        # Remove only pending non-debt, non-recovery future tasks
        conn.execute(
            """
            DELETE FROM daily_plans
            WHERE user_id = ? AND plan_date >= ? AND status = 'pending' AND is_debt = 0 AND is_recovery = 0
            """,
            (user_id, today),
        )

        if not active_ids:
            return 0

        placeholders = ",".join("?" for _ in active_ids)
        topics = conn.execute(
            f"""
            SELECT * FROM syllabus_topics
            WHERE user_id = ? AND course_id IN ({placeholders}) AND is_deleted = 0 AND completed = 0
            ORDER BY COALESCE(day_no, 999) ASC,
                     CASE priority WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END ASC,
                     id ASC
            """,
            [user_id, *active_ids],
        ).fetchall()

        inserted = 0
        for idx, top in enumerate(topics):
            target_day_no = top["day_no"] if top["day_no"] else (idx + 1)
            planned_dt = start_dt + timedelta(days=max(0, int(target_day_no) - 1))
            if planned_dt < today_dt:
                # Spread overdue uncompleted syllabus items starting from today
                planned_dt = today_dt + timedelta(days=idx % 14)
            plan_date_str = planned_dt.strftime("%Y-%m-%d")
            d_no = max(1, (planned_dt - start_dt).days + 1)
            conn.execute(
                """
                INSERT INTO daily_plans(
                    user_id, plan_date, day_no, course_id, topic_id, subject, topic,
                    title, task_type, est_minutes, status, is_debt, is_recovery, source_ref
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'study', ?, 'pending', 0, 0, 'syllabus')
                """,
                (
                    user_id,
                    plan_date_str,
                    d_no,
                    top["course_id"],
                    top["id"],
                    top["subject"],
                    top["topic"],
                    f"Study {top['subject']}: {top['topic']}" + (f" ({top['subtopic']})" if top["subtopic"] else ""),
                    top["est_minutes"],
                ),
            )
            inserted += 1
    return inserted


def get_today_missions(
    storage: Storage, user_id: int, ref_today: str | None = None
) -> list[dict[str, Any]]:
    """Fetch today's missions, auto-populating syllabus, spaced-rep, and weak-area repair tasks."""
    settings = storage.query_one("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
    tz = settings.get("timezone", "Asia/Kolkata") if settings else "Asia/Kolkata"
    today = ref_today or today_str(tz)

    existing = storage.query_all(
        """
        SELECT * FROM daily_plans
        WHERE user_id = ? AND plan_date = ?
        ORDER BY is_recovery DESC, is_debt DESC, status ASC, id ASC
        """,
        (user_id, today),
    )

    # Ensure due spaced repetition reviews appear for today
    due_sr = get_due_reviews(storage, user_id, today)
    existing_refs = {p.get("source_ref") for p in existing}
    for sr in due_sr[:2]:
        ref = f"sr_{sr['id']}"
        if ref not in existing_refs:
            storage.execute(
                """
                INSERT INTO daily_plans(
                    user_id, plan_date, day_no, course_id, topic_id, subject, topic,
                    title, task_type, est_minutes, status, is_debt, is_recovery, source_ref
                )
                VALUES (?, ?, 1, ?, ?, ?, ?, ?, 'revisit', 20, 'pending', 0, 0, ?)
                """,
                (
                    user_id, today, sr.get("course_id"), sr.get("topic_id"),
                    sr["subject"], sr["topic"],
                    f"Spaced Revisit ({sr['interval_days']}d): {sr['topic']}", ref,
                ),
            )

    # Ensure top weak topic repair task if any
    weak_list = get_top_weak_areas(storage, user_id, limit=1)
    if weak_list:
        w = weak_list[0]
        wref = f"weak_{w['subject']}_{w['topic']}"
        if wref not in existing_refs:
            storage.execute(
                """
                INSERT INTO daily_plans(
                    user_id, plan_date, day_no, course_id, subject, topic,
                    title, task_type, est_minutes, status, is_debt, is_recovery, source_ref
                )
                VALUES (?, ?, 1, ?, ?, ?, ?, 'weak_repair', 25, 'pending', 0, 0, ?)
                """,
                (
                    user_id, today, w.get("course_id"), w["subject"], w["topic"],
                    f"Weak Topic Repair: {w['topic']} ({w['accuracy']}%)", wref,
                ),
            )

    if not existing:
        regenerate_future_plan(storage, user_id, reference_today=today)

    return storage.query_all(
        """
        SELECT * FROM daily_plans
        WHERE user_id = ? AND plan_date = ?
        ORDER BY is_recovery DESC, is_debt DESC, status ASC, id ASC
        """,
        (user_id, today),
    )


def mark_task_status(
    storage: Storage, user_id: int, plan_id: int, done: bool
) -> dict[str, Any] | None:
    """Toggle daily plan task status and sync underlying syllabus topic if applicable."""
    task = storage.query_one(
        "SELECT * FROM daily_plans WHERE id = ? AND user_id = ?", (plan_id, user_id)
    )
    if not task:
        return None
    new_status = "done" if done else "pending"
    comp_at = now_utc_iso() if done else None
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE daily_plans SET status = ?, completed_at = ? WHERE id = ? AND user_id = ?",
            (new_status, comp_at, plan_id, user_id),
        )
        if task.get("topic_id") and task.get("task_type") == "study":
            conn.execute(
                "UPDATE syllabus_topics SET completed = ? WHERE id = ? AND user_id = ?",
                (1 if done else 0, task["topic_id"], user_id),
            )
    return task
