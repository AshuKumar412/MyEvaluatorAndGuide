"""Confidence-weighted Weak-Area Engine with minimum sample threshold."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from core.storage import Storage, today_str

MIN_SAMPLE_SIZE = 5


def classify_accuracy(accuracy: float, total_attempts: int, min_samples: int = MIN_SAMPLE_SIZE) -> str:
    """Classify topic/subject as Weak (<60%), Average (60-80%), Strong (>80%), or Not enough data."""
    if total_attempts < min_samples:
        return "Not enough data"
    if accuracy < 60.0:
        return "Weak"
    if accuracy <= 80.0:
        return "Average"
    return "Strong"


def compute_topic_stats(
    storage: Storage,
    user_id: int,
    active_course_ids: list[int] | None = None,
    min_samples: int = MIN_SAMPLE_SIZE,
) -> list[dict[str, Any]]:
    """Aggregate per-subject/topic accuracy, avg time, and 7-day trend from attempts & practice_logs."""
    attempts = storage.query_all(
        """
        SELECT course_id, attempt_date, result_json
        FROM attempts
        WHERE user_id = ? AND status = 'submitted'
        """,
        (user_id,),
    )
    plogs = storage.query_all(
        "SELECT course_id, log_date, subject, topic, problems_solved, problems_wrong, minutes_spent FROM practice_logs WHERE user_id = ?",
        (user_id,),
    )

    week_ago = (datetime.strptime(today_str(), "%Y-%m-%d").date() - timedelta(days=7)).strftime("%Y-%m-%d")
    buckets: dict[tuple[str, str], dict[str, Any]] = {}

    def _get_bucket(subj: str, top: str, cid: int | None) -> dict[str, Any]:
        key = (subj or "General", top or "General")
        if key not in buckets:
            buckets[key] = {
                "subject": key[0],
                "topic": key[1],
                "course_id": cid,
                "total": 0,
                "correct": 0,
                "time_sum": 0.0,
                "recent_total": 0,
                "recent_wrong": 0,
            }
        return buckets[key]

    for att in attempts:
        if active_course_ids is not None and att.get("course_id") not in active_course_ids:
            continue
        try:
            res = json.loads(att.get("result_json") or "{}")
        except Exception:
            continue
        for item in res.get("items", []):
            b = _get_bucket(item.get("subject", ""), item.get("topic", ""), att.get("course_id"))
            b["total"] += 1
            if item.get("is_correct"):
                b["correct"] += 1
            elif att.get("attempt_date", "") >= week_ago:
                b["recent_wrong"] += 1
            if att.get("attempt_date", "") >= week_ago:
                b["recent_total"] += 1
            b["time_sum"] += float(item.get("time_spent_sec", 0))

    for pl in plogs:
        if active_course_ids is not None and pl.get("course_id") not in active_course_ids:
            continue
        solved = int(pl["problems_solved"])
        wrong = int(pl["problems_wrong"])
        if solved <= 0:
            continue
        b = _get_bucket(pl["subject"], pl["topic"], pl.get("course_id"))
        b["total"] += solved
        b["correct"] += max(0, solved - wrong)
        b["time_sum"] += float(pl["minutes_spent"]) * 60.0
        if pl.get("log_date", "") >= week_ago:
            b["recent_total"] += solved
            b["recent_wrong"] += wrong

    results: list[dict[str, Any]] = []
    for b in buckets.values():
        tot = b["total"]
        acc = round((b["correct"] / tot) * 100.0, 1) if tot > 0 else 0.0
        avg_t = round(b["time_sum"] / tot, 1) if tot > 0 else 0.0
        status = classify_accuracy(acc, tot, min_samples=min_samples)
        err_7d = round((b["recent_wrong"] / b["recent_total"]) * 100.0, 1) if b["recent_total"] > 0 else 0.0
        results.append(
            {
                "subject": b["subject"],
                "topic": b["topic"],
                "course_id": b["course_id"],
                "total_attempts": tot,
                "correct": b["correct"],
                "accuracy": acc,
                "avg_time_sec": avg_t,
                "error_rate_7d": err_7d,
                "classification": status,
            }
        )

    results.sort(key=lambda r: (0 if r["classification"] == "Weak" else 1, r["accuracy"], -r["total_attempts"]))
    return results


def get_top_weak_areas(
    storage: Storage, user_id: int, limit: int = 5, active_course_ids: list[int] | None = None
) -> list[dict[str, Any]]:
    """Return top N Weak topics (excluding 'Not enough data')."""
    stats = compute_topic_stats(storage, user_id, active_course_ids=active_course_ids)
    weak = [s for s in stats if s["classification"] == "Weak"]
    return weak[:limit]
