"""Course management: CRUD, soft-delete/30-day trash, restore, duplicate, reorder."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.storage import Storage, now_utc_iso


def list_courses(
    storage: Storage, user_id: int, include_archived: bool = False
) -> list[dict[str, Any]]:
    """Return user courses ordered by sort_order, id."""
    if include_archived:
        rows = storage.query_all(
            "SELECT * FROM courses WHERE user_id = ? ORDER BY sort_order ASC, id ASC",
            (user_id,),
        )
    else:
        rows = storage.query_all(
            """
            SELECT * FROM courses
            WHERE user_id = ? AND status != 'archived' AND deleted_at IS NULL
            ORDER BY sort_order ASC, id ASC
            """,
            (user_id,),
        )
    for r in rows:
        counts = get_course_counts(storage, user_id, r["id"])
        r.update(counts)
    return rows


def list_archived_courses(storage: Storage, user_id: int) -> list[dict[str, Any]]:
    """Return soft-deleted courses in Trash."""
    rows = storage.query_all(
        """
        SELECT * FROM courses
        WHERE user_id = ? AND (status = 'archived' OR deleted_at IS NOT NULL)
        ORDER BY deleted_at DESC
        """,
        (user_id,),
    )
    for r in rows:
        r.update(get_course_counts(storage, user_id, r["id"]))
    return rows


def get_course(storage: Storage, user_id: int, course_id: int) -> dict[str, Any] | None:
    """Fetch a single course scoped by user_id."""
    return storage.query_one(
        "SELECT * FROM courses WHERE id = ? AND user_id = ?",
        (course_id, user_id),
    )


def get_course_counts(storage: Storage, user_id: int, course_id: int) -> dict[str, Any]:
    """Return topic, question, test, attempt counts, progress %, and last_used."""
    t_row = storage.query_one(
        """
        SELECT COUNT(*) AS total, COALESCE(SUM(completed), 0) AS done
        FROM syllabus_topics
        WHERE user_id = ? AND course_id = ? AND is_deleted = 0
        """,
        (user_id, course_id),
    )
    q_row = storage.query_one(
        "SELECT COUNT(*) AS cnt FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
        (user_id, course_id),
    )
    test_row = storage.query_one(
        "SELECT COUNT(*) AS cnt FROM tests WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
        (user_id, course_id),
    )
    att_row = storage.query_one(
        "SELECT COUNT(*) AS cnt, MAX(started_at) AS last_used FROM attempts WHERE user_id = ? AND course_id = ?",
        (user_id, course_id),
    )
    total_topics = int(t_row["total"]) if t_row else 0
    done_topics = int(t_row["done"]) if t_row else 0
    progress_pct = round((done_topics / total_topics) * 100, 1) if total_topics > 0 else 0.0
    return {
        "topic_count": total_topics,
        "done_topic_count": done_topics,
        "question_count": int(q_row["cnt"]) if q_row else 0,
        "test_count": int(test_row["cnt"]) if test_row else 0,
        "attempt_count": int(att_row["cnt"]) if att_row else 0,
        "last_used": att_row["last_used"] if att_row else None,
        "progress_pct": progress_pct,
    }


def create_course(
    storage: Storage,
    user_id: int,
    name: str,
    description: str = "",
    icon: str = "🎯",
    color: str = "#7C3AED",
    target_days: int = 90,
) -> int:
    """Create a new active course and return its id."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Course name cannot be empty.")
    max_row = storage.query_one(
        "SELECT COALESCE(MAX(sort_order), 0) AS m FROM courses WHERE user_id = ?",
        (user_id,),
    )
    next_order = int(max_row["m"]) + 1 if max_row else 1
    now = now_utc_iso()
    cur = storage.execute(
        """
        INSERT INTO courses(
            user_id, name, description, icon, color, target_days,
            status, sort_order, deleted_at, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'active', ?, NULL, ?, ?)
        """,
        (user_id, clean_name, description.strip(), icon or "🎯", color or "#7C3AED", max(1, int(target_days)), next_order, now, now),
    )
    return int(cur.lastrowid)


def update_course(
    storage: Storage,
    user_id: int,
    course_id: int,
    name: str | None = None,
    description: str | None = None,
    icon: str | None = None,
    color: str | None = None,
    target_days: int | None = None,
) -> None:
    """Update editable fields of a course."""
    course = get_course(storage, user_id, course_id)
    if not course:
        raise ValueError("Course not found.")
    storage.execute(
        """
        UPDATE courses
        SET name = ?, description = ?, icon = ?, color = ?, target_days = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            (name.strip() if name is not None else course["name"]),
            (description.strip() if description is not None else course["description"]),
            (icon if icon is not None else course["icon"]),
            (color if color is not None else course["color"]),
            (max(1, int(target_days)) if target_days is not None else course["target_days"]),
            now_utc_iso(),
            course_id,
            user_id,
        ),
    )


def toggle_course_status(
    storage: Storage, user_id: int, course_id: int, status: str
) -> None:
    """Activate or deactivate a course ('active' or 'inactive')."""
    if status not in ("active", "inactive"):
        raise ValueError("Status must be 'active' or 'inactive'.")
    storage.execute(
        "UPDATE courses SET status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
        (status, now_utc_iso(), course_id, user_id),
    )


def soft_delete_course(storage: Storage, user_id: int, course_id: int) -> None:
    """Move course to 30-day Trash without destroying history."""
    now = now_utc_iso()
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE courses SET status = 'archived', deleted_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (now, now, course_id, user_id),
        )
        # Clean pending future plans for this course
        conn.execute(
            "DELETE FROM daily_plans WHERE user_id = ? AND course_id = ? AND status = 'pending'",
            (user_id, course_id),
        )


def restore_course(storage: Storage, user_id: int, course_id: int) -> None:
    """Restore an archived course from Trash."""
    storage.execute(
        "UPDATE courses SET status = 'active', deleted_at = NULL, updated_at = ? WHERE id = ? AND user_id = ?",
        (now_utc_iso(), course_id, user_id),
    )


def permanently_delete_course(
    storage: Storage, user_id: int, course_id: int, delete_history: bool = False
) -> None:
    """Permanently remove a course, optionally preserving past attempt & mistake analytics."""
    with storage.transaction() as conn:
        if delete_history:
            conn.execute(
                "DELETE FROM attempts WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
            conn.execute(
                "DELETE FROM mistakes WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
            conn.execute(
                "DELETE FROM practice_logs WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
            conn.execute(
                "DELETE FROM daily_plans WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
        else:
            # Preserve analytics/history by detaching course_id
            conn.execute(
                "UPDATE attempts SET course_id = NULL WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
            conn.execute(
                "UPDATE mistakes SET course_id = NULL WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
            conn.execute(
                "UPDATE practice_logs SET course_id = NULL WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
            conn.execute(
                "DELETE FROM daily_plans WHERE user_id = ? AND course_id = ? AND status = 'pending'",
                (user_id, course_id),
            )
            conn.execute(
                "UPDATE daily_plans SET course_id = NULL WHERE user_id = ? AND course_id = ?",
                (user_id, course_id),
            )
        conn.execute(
            "DELETE FROM courses WHERE id = ? AND user_id = ?",
            (course_id, user_id),
        )


def duplicate_course(
    storage: Storage, user_id: int, course_id: int, new_name: str | None = None
) -> int:
    """Deep-copy a course (syllabus, questions, tests, test_questions)."""
    src = get_course(storage, user_id, course_id)
    if not src:
        raise ValueError("Source course not found.")
    copy_name = (new_name or f"{src['name']} (Copy)").strip()
    new_course_id = create_course(
        storage,
        user_id,
        name=copy_name,
        description=src["description"],
        icon=src["icon"],
        color=src["color"],
        target_days=src["target_days"],
    )
    now = now_utc_iso()
    with storage.transaction() as conn:
        topics = conn.execute(
            "SELECT * FROM syllabus_topics WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
            (user_id, course_id),
        ).fetchall()
        for t in topics:
            conn.execute(
                """
                INSERT INTO syllabus_topics(
                    user_id, course_id, subject, topic, subtopic, day_no,
                    est_minutes, priority, resources_url, completed, is_deleted, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
                """,
                (
                    user_id,
                    new_course_id,
                    t["subject"],
                    t["topic"],
                    t["subtopic"],
                    t["day_no"],
                    t["est_minutes"],
                    t["priority"],
                    t["resources_url"],
                    now,
                ),
            )

        q_id_map: dict[int, int] = {}
        questions = conn.execute(
            "SELECT * FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
            (user_id, course_id),
        ).fetchall()
        for q in questions:
            cur = conn.execute(
                """
                INSERT INTO questions(
                    user_id, course_id, subject, topic, qtype, difficulty, question,
                    options_json, correct_json, explanation, marks, negative_marks,
                    est_time_sec, tags_json, source, image_url, tolerance, verified,
                    content_hash, is_deleted, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    user_id,
                    new_course_id,
                    q["subject"],
                    q["topic"],
                    q["qtype"],
                    q["difficulty"],
                    q["question"],
                    q["options_json"],
                    q["correct_json"],
                    q["explanation"],
                    q["marks"],
                    q["negative_marks"],
                    q["est_time_sec"],
                    q["tags_json"],
                    q["source"],
                    q["image_url"],
                    q["tolerance"],
                    q["verified"],
                    q["content_hash"],
                    now,
                ),
            )
            q_id_map[int(q["id"])] = int(cur.lastrowid)

        tests = conn.execute(
            "SELECT * FROM tests WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
            (user_id, course_id),
        ).fetchall()
        for tst in tests:
            t_cur = conn.execute(
                """
                INSERT INTO tests(
                    user_id, course_id, test_name, test_type, duration_min, total_marks,
                    negative_marking, shuffle_questions, shuffle_options, sections_json,
                    instructions, pass_percent, is_deleted, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    user_id,
                    new_course_id,
                    tst["test_name"],
                    tst["test_type"],
                    tst["duration_min"],
                    tst["total_marks"],
                    tst["negative_marking"],
                    tst["shuffle_questions"],
                    tst["shuffle_options"],
                    tst["sections_json"],
                    tst["instructions"],
                    tst["pass_percent"],
                    now,
                ),
            )
            new_test_id = int(t_cur.lastrowid)
            tqs = conn.execute(
                "SELECT * FROM test_questions WHERE user_id = ? AND test_id = ?",
                (user_id, tst["id"]),
            ).fetchall()
            for tq in tqs:
                mapped_qid = q_id_map.get(int(tq["question_id"]))
                if mapped_qid:
                    conn.execute(
                        """
                        INSERT INTO test_questions(user_id, test_id, question_id, section, sort_order)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (user_id, new_test_id, mapped_qid, tq["section"], tq["sort_order"]),
                    )
    return new_course_id


def reorder_courses(storage: Storage, user_id: int, ordered_ids: list[int]) -> None:
    """Update sort_order according to ordered_ids."""
    with storage.transaction() as conn:
        for idx, cid in enumerate(ordered_ids, start=1):
            conn.execute(
                "UPDATE courses SET sort_order = ? WHERE id = ? AND user_id = ?",
                (idx, cid, user_id),
            )


def purge_expired_trash(storage: Storage, user_id: int, days: int = 30) -> int:
    """Permanently delete archived courses older than `days`."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    expired = storage.query_all(
        "SELECT id FROM courses WHERE user_id = ? AND status = 'archived' AND deleted_at IS NOT NULL AND deleted_at < ?",
        (user_id, cutoff),
    )
    for row in expired:
        permanently_delete_course(storage, user_id, row["id"], delete_history=False)
    return len(expired)
