"""Loader for the default 'Placement Core' seed course from data/seed/*.json."""

from __future__ import annotations

import json
from pathlib import Path

from core.courses import create_course
from core.importer import compute_question_hash
from core.storage import Storage, now_utc_iso

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"


def install_seed_course(storage: Storage, user_id: int) -> int | None:
    """Install the default 'Placement Core' course for a user if not already present."""
    existing = storage.query_one(
        "SELECT id FROM courses WHERE user_id = ? AND name = 'Placement Core' AND deleted_at IS NULL",
        (user_id,),
    )
    if existing:
        return int(existing["id"])

    if not SEED_DIR.exists():
        return None

    course_id = create_course(
        storage,
        user_id,
        name="Placement Core",
        description="Complete 90-day campus placement prep: DSA, Core CS, SQL, Quant, Reasoning, Verbal & Interview Guides.",
        icon="🎯",
        color="#7C3AED",
        target_days=90,
    )
    now = now_utc_iso()

    with storage.transaction() as conn:
        # 1. Syllabus
        syl_path = SEED_DIR / "syllabus.json"
        if syl_path.exists():
            syllabus = json.loads(syl_path.read_text(encoding="utf-8"))
            for s in syllabus:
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
                        course_id,
                        s["subject"],
                        s["topic"],
                        s.get("subtopic", ""),
                        s.get("day_no"),
                        s.get("est_minutes", 45),
                        s.get("priority", "Medium"),
                        s.get("resources_url", ""),
                        now,
                    ),
                )

        # 2. Questions
        inserted_qids: list[int] = []
        for jf in sorted(SEED_DIR.glob("*.json")):
            if jf.name == "syllabus.json":
                continue
            qlist = json.loads(jf.read_text(encoding="utf-8"))
            for q in qlist:
                opts = q.get("options", [])
                chash = compute_question_hash(q["question"], opts)
                cur = conn.execute(
                    """
                    INSERT INTO questions(
                        user_id, course_id, subject, topic, qtype, difficulty, question,
                        options_json, correct_json, explanation, marks, negative_marks,
                        est_time_sec, tags_json, source, image_url, tolerance, verified,
                        content_hash, is_deleted, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 0.01, ?, ?, 0, ?)
                    """,
                    (
                        user_id,
                        course_id,
                        q["subject"],
                        q["topic"],
                        q.get("qtype", "mcq_single"),
                        q.get("difficulty", "Medium"),
                        q["question"],
                        json.dumps(opts, ensure_ascii=False),
                        json.dumps(q["correct"], ensure_ascii=False),
                        q.get("explanation", ""),
                        q.get("marks", 1.0),
                        q.get("negative_marks", 0.25),
                        q.get("est_time_sec", 60),
                        json.dumps(q.get("tags", []), ensure_ascii=False),
                        q.get("source", "PlacementPro Seed"),
                        1 if q.get("verified", True) else 0,
                        chash,
                        now,
                    ),
                )
                inserted_qids.append(int(cur.lastrowid))

        # 3. Sample Weekly Mock Test (first 30 questions)
        if inserted_qids:
            t_cur = conn.execute(
                """
                INSERT INTO tests(
                    user_id, course_id, test_name, test_type, duration_min, total_marks,
                    negative_marking, shuffle_questions, shuffle_options, sections_json,
                    instructions, pass_percent, is_deleted, created_at
                )
                VALUES (?, ?, 'Placement Core – Starter Mock', 'Full Mock', 30, 30, 1, 1, 1, '["Mixed"]', 'Read each question carefully. Focus lock active.', 40.0, 0, ?)
                """,
                (user_id, course_id, now),
            )
            test_id = int(t_cur.lastrowid)
            for idx, qid in enumerate(inserted_qids[:30], start=1):
                conn.execute(
                    """
                    INSERT INTO test_questions(user_id, test_id, question_id, section, sort_order)
                    VALUES (?, ?, ?, 'Mixed', ?)
                    """,
                    (user_id, test_id, qid, idx),
                )

    return course_id
