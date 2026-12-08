"""Spaced repetition scheduler (1 -> 3 -> 7 -> 14 day intervals)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from core.storage import Storage, today_str

INTERVALS = [1, 3, 7, 14]


def schedule_topic_review(
    storage: Storage,
    user_id: int,
    subject: str,
    topic: str,
    success: bool,
    course_id: int | None = None,
    topic_id: int | None = None,
    ref_date: str | None = None,
) -> dict[str, Any]:
    """Update spaced repetition interval: expands on success, resets to 1 day on failure."""
    today = ref_date or today_str()
    today_dt = datetime.strptime(today, "%Y-%m-%d").date()

    existing = storage.query_one(
        "SELECT * FROM spaced_rep_queue WHERE user_id = ? AND subject = ? AND topic = ?",
        (user_id, subject, topic),
    )

    if not existing:
        next_interval = 3 if success else 1
        reps = 1 if success else 0
        next_date = (today_dt + timedelta(days=next_interval)).strftime("%Y-%m-%d")
        storage.execute(
            """
            INSERT INTO spaced_rep_queue(
                user_id, course_id, topic_id, subject, topic, interval_days,
                next_review_date, repetitions, last_quality
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, course_id, topic_id, subject, topic, next_interval, next_date, reps, 5 if success else 1),
        )
        return {"interval_days": next_interval, "next_review_date": next_date, "repetitions": reps}

    curr_interval = int(existing["interval_days"])
    reps = int(existing["repetitions"])

    if success:
        reps += 1
        # Advance to next step in [1, 3, 7, 14]
        next_interval = INTERVALS[-1]
        for iv in INTERVALS:
            if iv > curr_interval:
                next_interval = iv
                break
    else:
        reps = 0
        next_interval = 1

    next_date = (today_dt + timedelta(days=next_interval)).strftime("%Y-%m-%d")
    storage.execute(
        """
        UPDATE spaced_rep_queue
        SET interval_days = ?, next_review_date = ?, repetitions = ?, last_quality = ?
        WHERE id = ?
        """,
        (next_interval, next_date, reps, 5 if success else 1, existing["id"]),
    )
    return {"interval_days": next_interval, "next_review_date": next_date, "repetitions": reps}


def get_due_reviews(storage: Storage, user_id: int, ref_date: str | None = None) -> list[dict[str, Any]]:
    """Return topics due for spaced repetition review on or before ref_date."""
    today = ref_date or today_str()
    return storage.query_all(
        """
        SELECT * FROM spaced_rep_queue
        WHERE user_id = ? AND next_review_date <= ?
        ORDER BY next_review_date ASC
        """,
        (user_id, today),
    )
