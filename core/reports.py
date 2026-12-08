"""Analytics aggregations, weekly/daily report, and WhatsApp-friendly Study Buddy export."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from core.storage import Storage, today_str


def get_weekly_summary(storage: Storage, user_id: int, ref_today: str | None = None) -> dict[str, Any]:
    """Compute 7-day summary: absents, penalties, XP gained/lost, and tomorrow's focus."""
    today = ref_today or today_str()
    today_dt = datetime.strptime(today, "%Y-%m-%d").date()
    week_ago = (today_dt - timedelta(days=7)).strftime("%Y-%m-%d")

    evals = storage.query_all(
        "SELECT * FROM daily_evaluations WHERE user_id = ? AND eval_date >= ? ORDER BY eval_date ASC",
        (user_id, week_ago),
    )
    xp_rows = storage.query_all(
        "SELECT xp_delta FROM xp_ledger WHERE user_id = ? AND event_date >= ?",
        (user_id, week_ago),
    )
    stats = storage.query_one("SELECT * FROM user_stats WHERE user_id = ?", (user_id,))
    user = storage.query_one("SELECT username FROM users WHERE id = ?", (user_id,))

    absents = sum(1 for e in evals if e["status"] == "ABSENT")
    penalties = sum(int(e["penalty_applied"]) for e in evals)
    xp_gained = sum(int(r["xp_delta"]) for r in xp_rows if int(r["xp_delta"]) > 0)
    xp_lost = abs(sum(int(r["xp_delta"]) for r in xp_rows if int(r["xp_delta"]) < 0))

    best_day = max(evals, key=lambda e: float(e["daily_score"]), default=None)
    worst_day = min(evals, key=lambda e: float(e["daily_score"]), default=None)

    return {
        "username": user["username"] if user else "Student",
        "streak": int(stats["streak"]) if stats else 0,
        "xp": int(stats["xp"]) if stats else 0,
        "absents": absents,
        "penalties": penalties,
        "xp_gained": xp_gained,
        "xp_lost": xp_lost,
        "best_day": best_day,
        "worst_day": worst_day,
        "evaluations": evals,
    }


def format_whatsapp_report(summary: dict[str, Any], readiness: float) -> str:
    """Format a WhatsApp-friendly Study Buddy accountability message."""
    return (
        f"🎯 *PlacementPro Weekly Check-in ({summary['username']})*\n"
        f"🔥 Streak: {summary['streak']} days | ⭐ Total XP: {summary['xp']}\n"
        f"📈 Placement Readiness: {readiness}%\n"
        f"✅ XP Gained (7d): +{summary['xp_gained']} | ❌ Lost: -{summary['xp_lost']}\n"
        f"🚫 Absents (7d): {summary['absents']}\n"
        f"Let's crush tomorrow's targets! 💪"
    )
