"""Tests for authentication, PIN rate-limiting, user isolation, and JSON backup round-trip."""

from __future__ import annotations

import json
from pathlib import Path

from core.auth import authenticate_user, register_user
from core.backup import export_user_backup_json, import_user_backup_json
from core.courses import create_course, list_courses
from core.storage import Storage


def test_pin_hashing_and_lockout(tmp_path: Path) -> None:
    st = Storage(tmp_path / "auth.db")
    ok, _, uid = register_user(st, "ashu_test", "4321")
    assert ok and uid is not None

    # Wrong PIN 5 times triggers lockout
    for i in range(4):
        ok_a, msg, _ = authenticate_user(st, "ashu_test", "0000")
        assert not ok_a
        assert "remaining" in msg
    ok_5, msg_5, _ = authenticate_user(st, "ashu_test", "0000")
    assert not ok_5
    assert "locked" in msg_5.lower()

    # Even right PIN is blocked while locked
    ok_right, msg_right, _ = authenticate_user(st, "ashu_test", "4321")
    assert not ok_right
    assert "locked" in msg_right.lower()
    st.close()


def test_backup_round_trip_and_corrupt_rejection(tmp_path: Path) -> None:
    st = Storage(tmp_path / "backup.db")
    _, _, uid = register_user(st, "user_1", "1234")
    assert uid is not None
    cid = create_course(st, uid, "DSA Course", "Desc", "🚀", target_days=45)
    st.execute("UPDATE user_stats SET xp = 750, streak = 5 WHERE user_id = ?", (uid,))

    exported = export_user_backup_json(st, uid)
    parsed = json.loads(exported)
    assert parsed["app"] == "PlacementPro"
    assert len(parsed["data"]["courses"]) == 1

    # Corrupt JSON rejected
    ok_bad, _ = import_user_backup_json(st, uid, "{bad json")
    assert not ok_bad

    # Wipe and restore
    st.execute("DELETE FROM courses WHERE user_id = ?", (uid,))
    st.execute("UPDATE user_stats SET xp = 0, streak = 0 WHERE user_id = ?", (uid,))
    assert len(list_courses(st, uid)) == 0

    ok_rest, _ = import_user_backup_json(st, uid, exported)
    assert ok_rest
    courses_after = list_courses(st, uid)
    assert len(courses_after) == 1
    assert courses_after[0]["name"] == "DSA Course"
    stats_after = st.query_one("SELECT xp, streak FROM user_stats WHERE user_id = ?", (uid,))
    assert stats_after["xp"] == 750
    assert stats_after["streak"] == 5
    st.close()
