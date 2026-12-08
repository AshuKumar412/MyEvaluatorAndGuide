"""Database schema and migrations for PlacementPro."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

SCHEMA_VERSION = 1

MIGRATION_V1_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pin_hash TEXT NOT NULL,
    pin_salt TEXT NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER PRIMARY KEY,
    start_date TEXT NOT NULL,
    drive_date TEXT NOT NULL,
    target_company TEXT NOT NULL DEFAULT 'Product',
    daily_hours REAL NOT NULL DEFAULT 4.0,
    language TEXT NOT NULL DEFAULT 'Python',
    strict_level TEXT NOT NULL DEFAULT 'Normal',
    lock_level TEXT NOT NULL DEFAULT 'Focus',
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    monthly_leave_passes INTEGER NOT NULL DEFAULT 2,
    company_weights_json TEXT NOT NULL,
    pomodoro_state_json TEXT NOT NULL DEFAULT '{}',
    last_backup_at TEXT,
    last_upload_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_stats (
    user_id INTEGER PRIMARY KEY,
    xp INTEGER NOT NULL DEFAULT 0,
    level INTEGER NOT NULL DEFAULT 1,
    streak INTEGER NOT NULL DEFAULT 0,
    best_streak INTEGER NOT NULL DEFAULT 0,
    freeze_tokens INTEGER NOT NULL DEFAULT 0,
    last_active_date TEXT,
    last_evaluated_date TEXT,
    last_chest_date TEXT,
    last_login_reward_date TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT '🎯',
    color TEXT NOT NULL DEFAULT '#7C3AED',
    target_days INTEGER NOT NULL DEFAULT 90,
    status TEXT NOT NULL DEFAULT 'active',
    sort_order INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS syllabus_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    course_id INTEGER NOT NULL,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    subtopic TEXT NOT NULL DEFAULT '',
    day_no INTEGER,
    est_minutes INTEGER NOT NULL DEFAULT 45,
    priority TEXT NOT NULL DEFAULT 'Medium',
    resources_url TEXT NOT NULL DEFAULT '',
    completed INTEGER NOT NULL DEFAULT 0,
    import_batch_id TEXT,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    course_id INTEGER NOT NULL,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    qtype TEXT NOT NULL DEFAULT 'mcq_single',
    difficulty TEXT NOT NULL DEFAULT 'Medium',
    question TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    correct_json TEXT NOT NULL DEFAULT '[]',
    explanation TEXT NOT NULL DEFAULT '',
    marks REAL NOT NULL DEFAULT 1.0,
    negative_marks REAL NOT NULL DEFAULT 0.25,
    est_time_sec INTEGER NOT NULL DEFAULT 60,
    tags_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    tolerance REAL NOT NULL DEFAULT 0.01,
    verified INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL,
    import_batch_id TEXT,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    course_id INTEGER NOT NULL,
    test_name TEXT NOT NULL,
    test_type TEXT NOT NULL DEFAULT 'Custom',
    duration_min INTEGER NOT NULL DEFAULT 30,
    total_marks REAL NOT NULL DEFAULT 0,
    negative_marking INTEGER NOT NULL DEFAULT 1,
    shuffle_questions INTEGER NOT NULL DEFAULT 1,
    shuffle_options INTEGER NOT NULL DEFAULT 1,
    sections_json TEXT NOT NULL DEFAULT '[]',
    instructions TEXT NOT NULL DEFAULT '',
    pass_percent REAL NOT NULL DEFAULT 40.0,
    import_batch_id TEXT,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS test_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    test_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    section TEXT NOT NULL DEFAULT 'General',
    sort_order INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE,
    FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    test_id INTEGER,
    course_id INTEGER,
    test_name TEXT NOT NULL DEFAULT '',
    test_type TEXT NOT NULL DEFAULT 'Practice',
    attempt_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'in_progress',
    started_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    submitted_at TEXT,
    attempt_token TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    seed INTEGER NOT NULL DEFAULT 42,
    lock_level TEXT NOT NULL DEFAULT 'Focus',
    question_ids_json TEXT NOT NULL DEFAULT '[]',
    option_orders_json TEXT NOT NULL DEFAULT '{}',
    sections_map_json TEXT NOT NULL DEFAULT '{}',
    violations_json TEXT NOT NULL DEFAULT '[]',
    answers_json TEXT NOT NULL DEFAULT '{}',
    marked_review_json TEXT NOT NULL DEFAULT '[]',
    visited_json TEXT NOT NULL DEFAULT '[]',
    time_spent_json TEXT NOT NULL DEFAULT '{}',
    current_idx INTEGER NOT NULL DEFAULT 0,
    score REAL NOT NULL DEFAULT 0,
    max_score REAL NOT NULL DEFAULT 0,
    accuracy REAL NOT NULL DEFAULT 0,
    result_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS daily_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    plan_date TEXT NOT NULL,
    day_no INTEGER NOT NULL DEFAULT 1,
    course_id INTEGER,
    topic_id INTEGER,
    subject TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    task_type TEXT NOT NULL DEFAULT 'study',
    est_minutes INTEGER NOT NULL DEFAULT 45,
    status TEXT NOT NULL DEFAULT 'pending',
    is_debt INTEGER NOT NULL DEFAULT 0,
    is_recovery INTEGER NOT NULL DEFAULT 0,
    source_ref TEXT NOT NULL DEFAULT '',
    completed_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS daily_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    eval_date TEXT NOT NULL,
    status TEXT NOT NULL,
    completion_pct REAL NOT NULL DEFAULT 0,
    daily_score REAL NOT NULL DEFAULT 0,
    grade TEXT NOT NULL DEFAULT 'F',
    xp_delta INTEGER NOT NULL DEFAULT 0,
    penalty_applied INTEGER NOT NULL DEFAULT 0,
    leave_used INTEGER NOT NULL DEFAULT 0,
    freeze_used INTEGER NOT NULL DEFAULT 0,
    details_json TEXT NOT NULL DEFAULT '{}',
    evaluated_at TEXT NOT NULL,
    UNIQUE(user_id, eval_date),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    course_id INTEGER,
    question_id INTEGER NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT '',
    wrong_count INTEGER NOT NULL DEFAULT 1,
    correct_streak INTEGER NOT NULL DEFAULT 0,
    mastered INTEGER NOT NULL DEFAULT 0,
    user_note TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    last_wrong_at TEXT NOT NULL,
    next_review_date TEXT NOT NULL,
    UNIQUE(user_id, question_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS spaced_rep_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    course_id INTEGER,
    topic_id INTEGER,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    interval_days INTEGER NOT NULL DEFAULT 1,
    next_review_date TEXT NOT NULL,
    repetitions INTEGER NOT NULL DEFAULT 0,
    last_quality INTEGER NOT NULL DEFAULT 3,
    UNIQUE(user_id, subject, topic),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS practice_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    log_date TEXT NOT NULL,
    course_id INTEGER,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    problems_solved INTEGER NOT NULL DEFAULT 0,
    problems_wrong INTEGER NOT NULL DEFAULT 0,
    minutes_spent INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS badges_earned (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    badge_key TEXT NOT NULL,
    earned_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(user_id, badge_key),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS xp_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    event_date TEXT NOT NULL,
    source TEXT NOT NULL,
    ref_id TEXT NOT NULL DEFAULT '',
    xp_delta INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS import_batches (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    filename TEXT NOT NULL,
    rows_added INTEGER NOT NULL DEFAULT 0,
    rows_updated INTEGER NOT NULL DEFAULT 0,
    rows_failed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'committed',
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS leave_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    leave_date TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    pass_type TEXT NOT NULL DEFAULT 'leave_pass',
    created_at TEXT NOT NULL,
    UNIQUE(user_id, leave_date),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_courses_user ON courses(user_id, status, deleted_at);
CREATE INDEX IF NOT EXISTS idx_syllabus_user_course ON syllabus_topics(user_id, course_id, is_deleted);
CREATE INDEX IF NOT EXISTS idx_questions_user_course ON questions(user_id, course_id, subject, topic, is_deleted);
CREATE INDEX IF NOT EXISTS idx_questions_hash ON questions(user_id, course_id, content_hash);
CREATE INDEX IF NOT EXISTS idx_tests_user_course ON tests(user_id, course_id, is_deleted);
CREATE INDEX IF NOT EXISTS idx_attempts_user_status ON attempts(user_id, status, attempt_date);
CREATE INDEX IF NOT EXISTS idx_plans_user_date ON daily_plans(user_id, plan_date, status);
CREATE INDEX IF NOT EXISTS idx_eval_user_date ON daily_evaluations(user_id, eval_date);
CREATE INDEX IF NOT EXISTS idx_mistakes_user ON mistakes(user_id, mastered, next_review_date);
CREATE INDEX IF NOT EXISTS idx_xp_user_date ON xp_ledger(user_id, event_date, source);
"""


def run_migrations(conn: sqlite3.Connection) -> int:
    """Apply pending schema migrations idempotently and return current version."""
    conn.execute("PRAGMA foreign_keys = ON;")
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'"
    )
    if cur.fetchone() is None:
        current_version = 0
    else:
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current_version = int(row[0]) if row and row[0] is not None else 0

    if current_version < 1:
        conn.executescript(MIGRATION_V1_SQL)
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT OR REPLACE INTO schema_version(version, applied_at) VALUES (?, ?)",
            (1, now_iso),
        )
        conn.commit()
        current_version = 1

    return current_version
