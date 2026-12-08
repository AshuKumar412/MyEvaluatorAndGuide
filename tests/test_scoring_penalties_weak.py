"""Tests for scoring, penalties, idempotency, leave passes, weak areas, and spaced repetition."""

from __future__ import annotations

from pathlib import Path

from core.auth import register_user
from core.gamification import award_xp
from core.penalties import evaluate_missed_days, use_leave_pass
from core.scoring import compute_daily_score
from core.spaced_rep import schedule_topic_review
from core.storage import Storage
from core.weak_areas import classify_accuracy


def test_daily_scoring() -> None:
    score, grade = compute_daily_score(100, 90, 90, 7)
    assert score >= 90 and grade == "S"
    score_f, grade_f = compute_daily_score(0, 0, 0, 0)
    assert score_f == 0 and grade_f == "F"


def test_missed_days_catchup_idempotency_and_leave_pass(tmp_path: Path) -> None:
    st = Storage(tmp_path / "pen.db")
    _, _, uid = register_user(st, "pen_user", "1234")
    assert uid is not None

    # Set start_date 5 days ago, Hardcore mode, 500 XP
    st.execute(
        "UPDATE user_settings SET start_date = '2026-12-01', strict_level = 'Hardcore' WHERE user_id = ?",
        (uid,),
    )
    st.execute("UPDATE user_stats SET xp = 500, streak = 4 WHERE user_id = ?", (uid,))

    # Apply leave pass for 2026-12-05 (yesterday if today is 2026-12-06)
    ok_lp, _ = use_leave_pass(st, uid, "2026-12-05", "Exam", ref_today="2026-12-06")
    assert ok_lp

    res1 = evaluate_missed_days(st, uid, reference_today="2026-12-06")
    # 4 absents (Dec 1..4) + 1 leave (Dec 5) -> Red Alert (>=3 absents)
    assert len(res1["evaluated"]) == 5
    assert res1["red_alert"] is True

    stats_after_1 = st.query_one("SELECT xp, streak FROM user_stats WHERE user_id = ?", (uid,))
    assert stats_after_1["streak"] == 0
    assert stats_after_1["xp"] < 500

    # Running evaluation again on same day must be idempotent (0 new evaluations, same XP)
    res2 = evaluate_missed_days(st, uid, reference_today="2026-12-06")
    assert len(res2["evaluated"]) == 0
    stats_after_2 = st.query_one("SELECT xp FROM user_stats WHERE user_id = ?", (uid,))
    assert stats_after_2["xp"] == stats_after_1["xp"]
    st.close()


def test_xp_diminishing_returns_and_caps(tmp_path: Path) -> None:
    st = Storage(tmp_path / "xp.db")
    _, _, uid = register_user(st, "xp_user", "1234")
    assert uid is not None

    g1 = award_xp(st, uid, "practice_question", 20, ref_id="q_1", event_date="2026-12-08")
    g2 = award_xp(st, uid, "practice_question", 20, ref_id="q_1", event_date="2026-12-08")
    g3 = award_xp(st, uid, "practice_question", 20, ref_id="q_1", event_date="2026-12-08")
    assert g1 == 20
    assert g2 == 5
    assert g3 == 0
    st.close()


def test_weak_area_min_sample_and_spaced_rep(tmp_path: Path) -> None:
    assert classify_accuracy(20.0, 3) == "Not enough data"
    assert classify_accuracy(40.0, 5) == "Weak"
    assert classify_accuracy(75.0, 6) == "Average"
    assert classify_accuracy(90.0, 10) == "Strong"

    st = Storage(tmp_path / "sr.db")
    _, _, uid = register_user(st, "sr_user", "1234")
    assert uid is not None

    r1 = schedule_topic_review(st, uid, "DSA", "Arrays", success=True, ref_date="2026-12-01")
    assert r1["interval_days"] == 3
    r2 = schedule_topic_review(st, uid, "DSA", "Arrays", success=True, ref_date="2026-12-04")
    assert r2["interval_days"] == 7
    r3 = schedule_topic_review(st, uid, "DSA", "Arrays", success=False, ref_date="2026-12-11")
    assert r3["interval_days"] == 1
    st.close()
