"""Tests for Exam Engine: anti-leakage, server deadline, violations, grading & double-submit."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.auth import register_user
from core.courses import create_course
from core.exam_engine import (
    get_questions_for_client,
    get_remaining_seconds,
    record_violation,
    save_attempt_progress,
    start_attempt,
    submit_attempt,
)
from core.importer import compute_question_hash
from core.storage import Storage, now_utc_iso


def test_exam_engine_full_lifecycle(tmp_path: Path) -> None:
    st = Storage(tmp_path / "exam.db")
    _, _, uid = register_user(st, "ex_user", "1234")
    assert uid is not None
    cid = create_course(st, uid, "Test Course")

    qids = []
    for i in range(4):
        qtxt = f"2 + {i} = ?"
        opts = [str(2 + i), "99", "98", "97"]
        cur = st.execute(
            """
            INSERT INTO questions(
                user_id, course_id, subject, topic, qtype, difficulty, question,
                options_json, correct_json, explanation, marks, negative_marks,
                est_time_sec, content_hash, created_at
            )
            VALUES (?, ?, 'Quant', 'Math', 'mcq_single', 'Easy', ?, ?, '["A"]', 'Basic sum', 2.0, 0.5, 30, ?, ?)
            """,
            (uid, cid, qtxt, json.dumps(opts), compute_question_hash(qtxt, opts), now_utc_iso()),
        )
        qids.append(int(cur.lastrowid))

    att = start_attempt(
        st, uid, qids, "Mock 1", test_type="Full Mock", duration_min=10,
        lock_level="Strict", course_id=cid, shuffle_q=False, shuffle_opts=False,
    )
    assert get_remaining_seconds(att) > 0

    # Anti-leakage: client payload must NOT have correct or explanation
    client_qs = get_questions_for_client(st, uid, att, reveal_answers=False)
    assert len(client_qs) == 4
    for cq in client_qs:
        assert "correct" not in cq
        assert "explanation" not in cq

    # Save progress & resume
    ans = {str(qids[0]): "A", str(qids[1]): "B"}  # 1 right (+2.0), 1 wrong (-0.5)
    assert save_attempt_progress(st, uid, att["id"], ans, [2], [0, 1], {str(qids[0]): 15}, 1, attempt_token=att["attempt_token"])
    # Stale tab token rejected
    assert not save_attempt_progress(st, uid, att["id"], ans, [], [0], {}, 0, attempt_token="wrong-token")

    # Strict violation policy: 3 violations -> auto_submit
    assert not record_violation(st, uid, att["id"], "tab_switch")["auto_submit"]
    assert not record_violation(st, uid, att["id"], "tab_switch")["auto_submit"]
    assert record_violation(st, uid, att["id"], "tab_switch")["auto_submit"]

    # Submit & double-submit idempotency
    res1 = submit_attempt(st, uid, att["id"], submit_reason="violation_limit")
    assert res1 is not None and res1["status"] == "submitted"
    assert res1["score"] == 1.5  # +2.0 - 0.5

    res2 = submit_attempt(st, uid, att["id"])
    assert res2 is not None and res2["score"] == 1.5

    # Wrong answer pushed to Mistakes
    mistakes = st.query_all("SELECT * FROM mistakes WHERE user_id = ?", (uid,))
    assert len(mistakes) == 1
    assert mistakes[0]["question_id"] == qids[1]

    # Server-side expired deadline check
    att2 = start_attempt(st, uid, qids, "Expired Mock", duration_min=1, lock_level="Focus", course_id=cid)
    past_dl = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    st.execute("UPDATE attempts SET deadline_at = ? WHERE id = ?", (past_dl, att2["id"]))
    att2_refreshed = st.query_one("SELECT * FROM attempts WHERE id = ?", (att2["id"],))
    assert get_remaining_seconds(att2_refreshed) == 0
    st.close()
