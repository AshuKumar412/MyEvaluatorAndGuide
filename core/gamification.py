"""Gamification: XP with daily caps & diminishing returns, levels, badges, Mystery Chest, QOTD."""

from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime
from typing import Any

from core.storage import Storage, now_tz, now_utc_iso, today_str

LEVEL_THRESHOLDS = [
    (5000, 5, "Offer Letter", "🏆"),
    (2500, 4, "Placement Ready", "🚀"),
    (1000, 3, "Hacker", "⚡"),
    (300, 2, "Coder", "💻"),
    (0, 1, "Rookie", "🌱"),
]

DAILY_SOURCE_CAPS = {
    "practice_question": 300,
    "manual_log": 150,
    "daily_task": 250,
    "test": 500,
    "bonus": 300,
}

HINGLISH_MOTIVATIONS = [
    "Aaj ka ek ghanta, kal ka Dream Offer! Lag jao!",
    "Consistency > Talent. Roz thoda, par roz pakka!",
    "Campus placement mein luck nahi, preparation bolti hai!",
    "Error aaya toh kya? Debug karo aur aage badho!",
    "Kal se better aaj banna hai — Beat your yesterday!",
    "DSA aur Core CS dono strong rakho, Offer Letter door nahi!",
    "Ek aur mock, ek aur step closer to your dream company!",
    "Comfort zone chhodo, aaj Boss Challenge fod do!",
]

BADGE_DEFINITIONS = {
    "streak_7": ("7-Day Streak", "🔥", "Maintained a 7-day study streak"),
    "streak_30": ("30-Day Unstoppable", "🌋", "Maintained a 30-day study streak"),
    "speed_demon": ("Speed Demon", "⚡", "Finished a test with >80% accuracy under 70% est. time"),
    "no_mistake": ("Flawless Victory", "💎", "Scored 100% accuracy in a test/quiz (>=5 Qs)"),
    "comeback_kid": ("Comeback Kid", "🦅", "Completed a recovery/debt task after a missed day"),
    "early_bird": ("Early Bird", "🌅", "Completed a task or test before 8:00 AM"),
    "night_owl": ("Night Owl", "🦉", "Completed a task or test after 10:00 PM"),
    "mock_warrior": ("Mock Warrior", "🛡️", "Completed 5 or more mock/sectional tests"),
    "topic_master": ("Topic Master", "🎓", "Achieved >85% accuracy on a topic with 10+ attempts"),
}


def get_level_info(xp: int) -> tuple[int, str, str, int, int]:
    """Return (level, title, icon, current_floor, next_threshold)."""
    for idx, (thresh, lvl, title, icon) in enumerate(LEVEL_THRESHOLDS):
        if xp >= thresh:
            next_t = LEVEL_THRESHOLDS[idx - 1][0] if idx > 0 else thresh + 2500
            return lvl, title, icon, thresh, next_t
    return 1, "Rookie", "🌱", 0, 300


def get_daily_motivation(day_no: int) -> str:
    """Return deterministic Hinglish motivational quote for the day."""
    return HINGLISH_MOTIVATIONS[(max(1, day_no) - 1) % len(HINGLISH_MOTIVATIONS)]


def award_xp(
    storage: Storage,
    user_id: int,
    source: str,
    delta: int,
    reason: str = "",
    ref_id: str = "",
    event_date: str | None = None,
) -> int:
    """Award XP with anti-gaming daily source cap and per-ref diminishing returns."""
    if delta <= 0:
        return 0

    d_str = event_date or today_str()
    actual_delta = int(delta)

    # Diminishing returns for repeated same ref_id on the same day
    if ref_id:
        prior = storage.query_one(
            """
            SELECT COUNT(*) AS cnt FROM xp_ledger
            WHERE user_id = ? AND event_date = ? AND source = ? AND ref_id = ?
            """,
            (user_id, d_str, source, ref_id),
        )
        cnt = int(prior["cnt"]) if prior else 0
        if cnt == 1:
            actual_delta = max(1, int(round(actual_delta * 0.25)))
        elif cnt >= 2:
            return 0

    # Daily cap per source
    cap = DAILY_SOURCE_CAPS.get(source, 400)
    earned_row = storage.query_one(
        """
        SELECT COALESCE(SUM(xp_delta), 0) AS total FROM xp_ledger
        WHERE user_id = ? AND event_date = ? AND source = ? AND xp_delta > 0
        """,
        (user_id, d_str, source),
    )
    already_earned = int(earned_row["total"]) if earned_row else 0
    remaining_cap = max(0, cap - already_earned)
    actual_delta = min(actual_delta, remaining_cap)
    if actual_delta <= 0:
        return 0

    now = now_utc_iso()
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO xp_ledger(user_id, event_date, source, ref_id, xp_delta, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, d_str, source, ref_id, actual_delta, reason, now),
        )
        stats = conn.execute(
            "SELECT xp FROM user_stats WHERE user_id = ?", (user_id,)
        ).fetchone()
        new_xp = (int(stats["xp"]) if stats else 0) + actual_delta
        lvl, _, _, _, _ = get_level_info(new_xp)
        conn.execute(
            "UPDATE user_stats SET xp = ?, level = ?, last_active_date = ? WHERE user_id = ?",
            (new_xp, lvl, d_str, user_id),
        )
    return actual_delta


def claim_daily_login_reward(storage: Storage, user_id: int, ref_today: str | None = None) -> int:
    """Grant +25 XP once per day on first login."""
    today = ref_today or today_str()
    stats = storage.query_one("SELECT last_login_reward_date FROM user_stats WHERE user_id = ?", (user_id,))
    if stats and stats.get("last_login_reward_date") == today:
        return 0
    gained = award_xp(storage, user_id, "bonus", 25, "Daily Login Reward", ref_id=f"login_{today}", event_date=today)
    storage.execute(
        "UPDATE user_stats SET last_login_reward_date = ? WHERE user_id = ?",
        (today, user_id),
    )
    return gained


def open_mystery_chest(storage: Storage, user_id: int, ref_today: str | None = None) -> tuple[bool, str]:
    """Open daily Mystery Chest if not already opened today."""
    today = ref_today or today_str()
    stats = storage.query_one("SELECT last_chest_date FROM user_stats WHERE user_id = ?", (user_id,))
    if stats and stats.get("last_chest_date") == today:
        return False, "Mystery Chest already opened today! Come back tomorrow."

    roll = random.random()
    storage.execute("UPDATE user_stats SET last_chest_date = ? WHERE user_id = ?", (today, user_id))
    if roll < 0.25:
        storage.execute(
            "UPDATE user_stats SET freeze_tokens = freeze_tokens + 1 WHERE user_id = ?",
            (user_id,),
        )
        return True, "🎁 Mystery Chest: You won +1 Streak Freeze Token!"
    bonus = random.choice([50, 75, 100, 150])
    award_xp(storage, user_id, "bonus", bonus, "Mystery Chest Reward", ref_id=f"chest_{today}", event_date=today)
    return True, f"🎁 Mystery Chest: You won +{bonus} Bonus XP!"


def check_and_award_badges(storage: Storage, user_id: int, tz_name: str = "Asia/Kolkata") -> list[str]:
    """Evaluate badge criteria and award any newly unlocked badges."""
    existing = {
        r["badge_key"]
        for r in storage.query_all("SELECT badge_key FROM badges_earned WHERE user_id = ?", (user_id,))
    }
    stats = storage.query_one("SELECT * FROM user_stats WHERE user_id = ?", (user_id,))
    newly_earned: list[str] = []
    now = now_utc_iso()
    local_hour = now_tz(tz_name).hour

    def _grant(key: str) -> None:
        if key not in existing:
            storage.execute(
                "INSERT OR IGNORE INTO badges_earned(user_id, badge_key, earned_at, metadata_json) VALUES (?, ?, ?, '{}')",
                (user_id, key, now),
            )
            existing.add(key)
            newly_earned.append(key)

    if stats:
        if int(stats["streak"]) >= 7:
            _grant("streak_7")
        if int(stats["streak"]) >= 30:
            _grant("streak_30")

    if local_hour < 8:
        _grant("early_bird")
    elif local_hour >= 22:
        _grant("night_owl")

    sub_attempts = storage.query_all(
        "SELECT accuracy, result_json FROM attempts WHERE user_id = ? AND status = 'submitted'",
        (user_id,),
    )
    if len(sub_attempts) >= 5:
        _grant("mock_warrior")
    for att in sub_attempts:
        try:
            res = json.loads(att.get("result_json") or "{}")
            items = res.get("items", [])
            if len(items) >= 5 and float(att["accuracy"]) >= 99.9:
                _grant("no_mistake")
            if len(items) >= 5 and float(att["accuracy"]) >= 80.0:
                tot_est = sum(i.get("est_time_sec", 60) for i in items)
                tot_act = sum(i.get("time_spent_sec", 60) for i in items)
                if tot_est > 0 and tot_act <= 0.7 * tot_est:
                    _grant("speed_demon")
        except Exception:
            pass

    rec_done = storage.query_one(
        "SELECT id FROM daily_plans WHERE user_id = ? AND is_debt = 1 AND status = 'done' LIMIT 1",
        (user_id,),
    )
    if rec_done:
        _grant("comeback_kid")

    return newly_earned


def get_question_of_the_day(storage: Storage, user_id: int, ref_today: str | None = None) -> dict[str, Any] | None:
    """Return a deterministic daily Question of the Day from active courses."""
    today = ref_today or today_str()
    rows = storage.query_all(
        """
        SELECT q.* FROM questions q
        JOIN courses c ON q.course_id = c.id
        WHERE q.user_id = ? AND q.is_deleted = 0 AND c.status = 'active' AND c.deleted_at IS NULL
        ORDER BY q.id ASC
        """,
        (user_id,),
    )
    if not rows:
        return None
    seed_int = int(hashlib.sha256(f"{user_id}:{today}".encode()).hexdigest(), 16)
    return rows[seed_int % len(rows)]
