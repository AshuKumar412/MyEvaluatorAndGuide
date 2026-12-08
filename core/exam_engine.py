"""Server-authoritative Exam Engine: deadlines, anti-leakage, lock policy, grading & mistakes."""

from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from core.gamification import award_xp
from core.spaced_rep import schedule_topic_review
from core.storage import Storage, now_utc_iso, today_str

DIFFICULTY_XP = {"Easy": 10, "Medium": 20, "Hard": 35}


def start_attempt(
    storage: Storage,
    user_id: int,
    question_ids: list[int],
    test_name: str,
    test_type: str = "Practice",
    duration_min: int = 30,
    lock_level: str = "Focus",
    course_id: int | None = None,
    test_id: int | None = None,
    shuffle_q: bool = True,
    shuffle_opts: bool = True,
    tz_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Create a new in-progress attempt with server-side deadline and unique tokens."""
    if not question_ids:
        raise ValueError("Cannot start a test with 0 questions.")

    seed = random.randint(1, 999999)
    rng = random.Random(seed)
    qids = list(question_ids)
    if shuffle_q:
        rng.shuffle(qids)

    # Precompute option permutations per question so grading maps back cleanly
    option_orders: dict[str, list[int]] = {}
    placeholders = ",".join("?" for _ in qids)
    qrows = storage.query_all(
        f"SELECT id, qtype, options_json FROM questions WHERE user_id = ? AND id IN ({placeholders})",
        [user_id, *qids],
    )
    for qr in qrows:
        opts = json.loads(qr["options_json"] or "[]")
        idxs = list(range(len(opts)))
        if shuffle_opts and qr["qtype"] in ("mcq_single", "mcq_multi") and len(idxs) > 1:
            rng.shuffle(idxs)
        option_orders[str(qr["id"])] = idxs

    now_utc = datetime.now(timezone.utc)
    deadline_utc = now_utc + timedelta(minutes=max(1, int(duration_min)))
    attempt_token = str(uuid.uuid4())
    idempotency_key = str(uuid.uuid4())
    local_date = today_str(tz_name)

    cur = storage.execute(
        """
        INSERT INTO attempts(
            user_id, test_id, course_id, test_name, test_type, attempt_date,
            status, started_at, deadline_at, attempt_token, idempotency_key,
            seed, lock_level, question_ids_json, option_orders_json,
            sections_map_json, violations_json, answers_json, marked_review_json,
            visited_json, time_spent_json, current_idx
        )
        VALUES (?, ?, ?, ?, ?, ?, 'in_progress', ?, ?, ?, ?, ?, ?, ?, ?, '{}', '[]', '{}', '[]', '[0]', '{}', 0)
        """,
        (
            user_id, test_id, course_id, test_name, test_type, local_date,
            now_utc.isoformat(), deadline_utc.isoformat(), attempt_token, idempotency_key,
            seed, lock_level, json.dumps(qids), json.dumps(option_orders),
        ),
    )
    return storage.query_one("SELECT * FROM attempts WHERE id = ?", (int(cur.lastrowid),))  # type: ignore[return-value]


def get_active_attempt(storage: Storage, user_id: int) -> dict[str, Any] | None:
    """Return latest in-progress attempt for user, if any."""
    return storage.query_one(
        "SELECT * FROM attempts WHERE user_id = ? AND status = 'in_progress' ORDER BY id DESC LIMIT 1",
        (user_id,),
    )


def get_remaining_seconds(attempt: dict[str, Any]) -> int:
    """Compute remaining seconds strictly from server-stored deadline_at."""
    deadline = datetime.fromisoformat(attempt["deadline_at"])
    now_utc = datetime.now(timezone.utc)
    return max(0, int((deadline - now_utc).total_seconds()))


def get_questions_for_client(
    storage: Storage,
    user_id: int,
    attempt: dict[str, Any],
    reveal_answers: bool = False,
) -> list[dict[str, Any]]:
    """Return ordered questions for the attempt. Strips answers/explanations unless reveal_answers=True."""
    qids = json.loads(attempt["question_ids_json"] or "[]")
    if not qids:
        return []
    option_orders = json.loads(attempt["option_orders_json"] or "{}")
    placeholders = ",".join("?" for _ in qids)
    rows = storage.query_all(
        f"SELECT * FROM questions WHERE user_id = ? AND id IN ({placeholders})",
        [user_id, *qids],
    )
    by_id = {int(r["id"]): r for r in rows}
    ordered: list[dict[str, Any]] = []
    for qid in qids:
        r = by_id.get(int(qid))
        if not r:
            continue
        raw_opts = json.loads(r["options_json"] or "[]")
        perm = option_orders.get(str(qid), list(range(len(raw_opts))))
        disp_opts = [raw_opts[i] for i in perm if i < len(raw_opts)]
        item: dict[str, Any] = {
            "id": r["id"],
            "subject": r["subject"],
            "topic": r["topic"],
            "qtype": r["qtype"],
            "difficulty": r["difficulty"],
            "question": r["question"],
            "options": disp_opts,
            "option_perm": perm,
            "marks": r["marks"],
            "negative_marks": r["negative_marks"],
            "est_time_sec": r["est_time_sec"],
            "image_url": r["image_url"],
        }
        if reveal_answers:
            item["correct"] = json.loads(r["correct_json"] or "[]")
            item["explanation"] = r["explanation"]
        ordered.append(item)
    return ordered


def save_attempt_progress(
    storage: Storage,
    user_id: int,
    attempt_id: int,
    answers: dict[str, Any],
    marked_review: list[int],
    visited: list[int],
    time_spent: dict[str, float],
    current_idx: int,
    attempt_token: str | None = None,
) -> bool:
    """Persist attempt answers and navigation state to DB. Rejects stale tab tokens."""
    att = storage.query_one(
        "SELECT status, attempt_token FROM attempts WHERE id = ? AND user_id = ?",
        (attempt_id, user_id),
    )
    if not att or att["status"] != "in_progress":
        return False
    if attempt_token and att["attempt_token"] != attempt_token:
        return False
    storage.execute(
        """
        UPDATE attempts
        SET answers_json = ?, marked_review_json = ?, visited_json = ?, time_spent_json = ?, current_idx = ?
        WHERE id = ? AND user_id = ? AND status = 'in_progress'
        """,
        (
            json.dumps(answers),
            json.dumps(marked_review),
            json.dumps(visited),
            json.dumps(time_spent),
            int(current_idx),
            attempt_id,
            user_id,
        ),
    )
    return True


def record_violation(
    storage: Storage,
    user_id: int,
    attempt_id: int,
    v_type: str,
    v_detail: str = "",
) -> dict[str, Any]:
    """Log a focus-lock violation and enforce server-side policy by lock_level."""
    att = storage.query_one(
        "SELECT status, lock_level, violations_json FROM attempts WHERE id = ? AND user_id = ?",
        (attempt_id, user_id),
    )
    if not att or att["status"] != "in_progress":
        return {"count": 0, "auto_submit": False, "xp_penalty": 0}

    violations = json.loads(att["violations_json"] or "[]")
    violations.append({"ts": now_utc_iso(), "type": v_type, "detail": v_detail})
    count = len(violations)
    storage.execute(
        "UPDATE attempts SET violations_json = ? WHERE id = ? AND user_id = ?",
        (json.dumps(violations), attempt_id, user_id),
    )

    lock = att["lock_level"]
    auto_submit = False
    xp_penalty = 0
    if lock == "Strict" and count >= 3:
        auto_submit = True
    elif lock == "Hardcore":
        if count == 1:
            xp_penalty = 25
            storage.execute(
                "UPDATE user_stats SET xp = MAX(0, xp - 25) WHERE user_id = ?",
                (user_id,),
            )
        elif count >= 2:
            auto_submit = True

    return {"count": count, "auto_submit": auto_submit, "xp_penalty": xp_penalty}


def _grade_single_question(
    qrow: dict[str, Any],
    user_ans: Any,
    perm: list[int],
    negative_marking: bool,
) -> tuple[bool, bool, float, str]:
    """Return (is_attempted, is_correct, marks_delta, correct_display)."""
    qtype = qrow["qtype"]
    correct_raw = json.loads(qrow["correct_json"] or "[]")
    raw_opts = json.loads(qrow["options_json"] or "[]")
    marks = float(qrow["marks"])
    neg = float(qrow["negative_marks"]) if negative_marking else 0.0

    if qtype == "numeric":
        if user_ans is None or str(user_ans).strip() == "":
            return False, False, 0.0, str(correct_raw[0])
        try:
            u_val = float(str(user_ans).strip())
            c_val = float(str(correct_raw[0]).strip())
            tol = float(qrow.get("tolerance") or 0.01)
            ok = abs(u_val - c_val) <= tol
            return True, ok, (marks if ok else -neg), str(correct_raw[0])
        except ValueError:
            return True, False, -neg, str(correct_raw[0])

    # Map displayed letter(s) back to original option index
    if not user_ans:
        corr_texts = [raw_opts[ord(c) - 65] for c in correct_raw if 0 <= ord(c) - 65 < len(raw_opts)]
        return False, False, 0.0, ", ".join(f"{c}: {t}" for c, t in zip(correct_raw, corr_texts))

    if isinstance(user_ans, str):
        disp_letters = [user_ans]
    elif isinstance(user_ans, list):
        disp_letters = [str(x) for x in user_ans]
    else:
        disp_letters = [str(user_ans)]

    orig_letters: set[str] = set()
    for dl in disp_letters:
        d_idx = ord(dl.upper()) - 65
        if 0 <= d_idx < len(perm):
            orig_idx = perm[d_idx]
            orig_letters.add(chr(65 + orig_idx))

    expected_set = {str(c).upper() for c in correct_raw}
    ok = orig_letters == expected_set
    corr_texts = [raw_opts[ord(c) - 65] for c in correct_raw if 0 <= ord(c) - 65 < len(raw_opts)]
    corr_disp = ", ".join(f"{c}: {t}" for c, t in zip(correct_raw, corr_texts))
    return True, ok, (marks if ok else -neg), corr_disp


def submit_attempt(
    storage: Storage,
    user_id: int,
    attempt_id: int,
    idempotency_key: str | None = None,
    submit_reason: str = "manual",
) -> dict[str, Any] | None:
    """Grade attempt on server, prevent double-submit, push mistakes & update weak areas."""
    att = storage.query_one(
        "SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id)
    )
    if not att:
        return None
    if att["status"] != "in_progress":
        # Already submitted; return stored result idempotently
        return att

    now = now_utc_iso()
    # Atomic state transition to prevent double submit
    cur = storage.execute(
        """
        UPDATE attempts SET status = 'submitted', submitted_at = ?
        WHERE id = ? AND user_id = ? AND status = 'in_progress'
        """,
        (now, attempt_id, user_id),
    )
    if cur.rowcount == 0:
        return storage.query_one("SELECT * FROM attempts WHERE id = ?", (attempt_id,))

    qids = json.loads(att["question_ids_json"] or "[]")
    option_orders = json.loads(att["option_orders_json"] or "{}")
    answers = json.loads(att["answers_json"] or "{}")
    time_spent = json.loads(att["time_spent_json"] or "{}")

    negative_marking = att["test_type"] != "Practice"
    if att.get("test_id"):
        trow = storage.query_one("SELECT negative_marking FROM tests WHERE id = ?", (att["test_id"],))
        if trow is not None:
            negative_marking = bool(trow["negative_marking"])

    placeholders = ",".join("?" for _ in qids)
    qrows = storage.query_all(
        f"SELECT * FROM questions WHERE user_id = ? AND id IN ({placeholders})",
        [user_id, *qids],
    )
    by_id = {int(r["id"]): r for r in qrows}

    total_score = 0.0
    max_score = 0.0
    correct_count = 0
    attempted_count = 0
    silly_mistakes = 0
    guesses = 0
    items_breakdown: list[dict[str, Any]] = []
    topic_perf: dict[tuple[str, str], list[int]] = {}
    xp_earned = 0

    for qid in qids:
        qr = by_id.get(int(qid))
        if not qr:
            continue
        max_score += float(qr["marks"])
        u_ans = answers.get(str(qid))
        perm = option_orders.get(str(qid), list(range(len(json.loads(qr["options_json"] or "[]")))))
        t_sec = float(time_spent.get(str(qid), 0.0))
        est_sec = int(qr["est_time_sec"] or 60)

        is_att, is_corr, m_delta, corr_disp = _grade_single_question(qr, u_ans, perm, negative_marking)
        total_score += m_delta
        if is_att:
            attempted_count += 1
        if is_corr:
            correct_count += 1

        is_guess = is_att and t_sec > 0 and t_sec < max(2.0, 0.20 * est_sec)
        is_silly = is_att and not is_corr and t_sec > 0 and t_sec < max(3.0, 0.30 * est_sec)
        if is_guess:
            guesses += 1
        if is_silly:
            silly_mistakes += 1

        # Award XP per correct answer (reduced if guessed)
        if is_corr:
            base_xp = DIFFICULTY_XP.get(qr["difficulty"], 15)
            if is_guess:
                base_xp = max(2, base_xp // 4)
            xp_earned += award_xp(
                storage,
                user_id,
                "practice_question",
                base_xp,
                reason=f"Solved {qr['topic']}",
                ref_id=f"q_{qid}",
                event_date=att["attempt_date"],
            )

        # Track topic performance for spaced repetition
        tkey = (qr["subject"], qr["topic"])
        topic_perf.setdefault(tkey, [0, 0])
        topic_perf[tkey][0] += 1
        if is_corr:
            topic_perf[tkey][1] += 1

        # Mistake Notebook push
        if is_att and not is_corr:
            existing_m = storage.query_one(
                "SELECT * FROM mistakes WHERE user_id = ? AND question_id = ?",
                (user_id, qid),
            )
            if existing_m:
                storage.execute(
                    """
                    UPDATE mistakes
                    SET wrong_count = wrong_count + 1, correct_streak = 0, mastered = 0,
                        last_wrong_at = ?, next_review_date = ?
                    WHERE id = ?
                    """,
                    (now, att["attempt_date"], existing_m["id"]),
                )
            else:
                storage.execute(
                    """
                    INSERT INTO mistakes(
                        user_id, course_id, question_id, subject, topic,
                        wrong_count, correct_streak, mastered, user_note, tags_json,
                        last_wrong_at, next_review_date
                    )
                    VALUES (?, ?, ?, ?, ?, 1, 0, 0, '', ?, ?, ?)
                    """,
                    (user_id, att.get("course_id"), qid, qr["subject"], qr["topic"], qr["tags_json"], now, att["attempt_date"]),
                )
        elif is_corr and att["test_type"] == "Revenge Round":
            # Mastered after 2 correct retries
            existing_m = storage.query_one(
                "SELECT * FROM mistakes WHERE user_id = ? AND question_id = ?",
                (user_id, qid),
            )
            if existing_m:
                new_cs = int(existing_m["correct_streak"]) + 1
                mastered = 1 if new_cs >= 2 else 0
                storage.execute(
                    "UPDATE mistakes SET correct_streak = ?, mastered = ? WHERE id = ?",
                    (new_cs, mastered, existing_m["id"]),
                )

        items_breakdown.append(
            {
                "question_id": qid,
                "subject": qr["subject"],
                "topic": qr["topic"],
                "difficulty": qr["difficulty"],
                "question": qr["question"],
                "user_answer": u_ans,
                "correct_display": corr_disp,
                "explanation": qr["explanation"],
                "is_attempted": is_att,
                "is_correct": is_corr,
                "marks_delta": round(m_delta, 2),
                "time_spent_sec": round(t_sec, 1),
                "est_time_sec": est_sec,
                "is_guess": is_guess,
                "is_silly_mistake": is_silly,
            }
        )

    for (subj, top), (tot, corr) in topic_perf.items():
        schedule_topic_review(
            storage, user_id, subj, top,
            success=(corr / tot >= 0.6) if tot > 0 else False,
            course_id=att.get("course_id"),
            ref_date=att["attempt_date"],
        )

    accuracy = round((correct_count / len(qids)) * 100.0, 1) if qids else 0.0

    # Percentile vs own past submitted attempts
    past = storage.query_all(
        "SELECT accuracy FROM attempts WHERE user_id = ? AND status = 'submitted' AND id != ?",
        (user_id, attempt_id),
    )
    if past:
        below = sum(1 for p in past if float(p["accuracy"]) <= accuracy)
        percentile = round((below / len(past)) * 100.0, 1)
    else:
        percentile = 100.0

    result_obj = {
        "submit_reason": submit_reason,
        "total_questions": len(qids),
        "attempted": attempted_count,
        "correct": correct_count,
        "unattempted": len(qids) - attempted_count,
        "silly_mistakes": silly_mistakes,
        "guesses": guesses,
        "percentile": percentile,
        "xp_earned": xp_earned,
        "items": items_breakdown,
    }

    storage.execute(
        """
        UPDATE attempts
        SET score = ?, max_score = ?, accuracy = ?, result_json = ?
        WHERE id = ? AND user_id = ?
        """,
        (round(total_score, 2), round(max_score, 2), accuracy, json.dumps(result_obj, ensure_ascii=False), attempt_id, user_id),
    )
    return storage.query_one("SELECT * FROM attempts WHERE id = ?", (attempt_id,))
