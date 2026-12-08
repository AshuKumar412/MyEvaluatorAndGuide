# PlacementPro – Architecture & Design Document

## 1. Overview
**PlacementPro** is a strict, gamified, course-based student performance analysis and exam platform built in Python with Streamlit. It is designed for a 90-day campus placement preparation journey, featuring:
- Multi-user authentication (username + 4-digit salted-hash PIN with rate limiting).
- Course & Content Management with an Excel/CSV ETL importer, validation, preview, deduplication, and batch rollback.
- Proctored-style locked exam engine with server-side grading, server-side deadlines, and a bidirectional HTML/JS focus-lock component.
- Daily mission dashboard, Pomodoro timer, strict-mode catch-up penalties, debt scheduling, and leave/freeze passes.
- Confidence-weighted Weak-Area Engine, Spaced Repetition (1/3/7/14-day intervals), and Mistake Notebook with Revenge Rounds.
- Gamification (XP, levels, streaks, badges, Mystery Chest, Boss Challenges, Question of the Day).
- Plotly Analytics & Placement Readiness Score with company-type readiness gauges.
- Zero-setup deployment on Streamlit Community Cloud with SQLite persistence, full JSON backup/restore, and optional remote storage (Supabase/GitHub Gist via `st.secrets`).

---

## 2. System Architecture

### 2.1 Directory Layout
```
PlacementPro/
├── app.py                      # Entrypoint, auth gate, st.navigation, catch-up trigger, sidebar
├── .streamlit/config.toml      # Dark theme default & server config
├── requirements.txt            # Pinned minimal dependencies
├── docs/DESIGN.md              # This architecture & loophole mitigation document
├── ui/
│   ├── styles.py               # Glassmorphism CSS, gradients, responsive mobile rules
│   └── components.py           # Reusable metric cards, badges, empty states, backup banner
├── components/
│   └── exam_lock/
│       ├── __init__.py         # Streamlit custom component declaration
│       └── index.html          # Bidirectional HTML/JS focus lock (fullscreen, visibility, shortcuts)
├── core/
│   ├── storage.py              # Storage abstraction (SQLite + optional Supabase/Gist sync)
│   ├── migrations.py           # Schema migrations tracked via schema_version table
│   ├── auth.py                 # User registration, scrypt/pbkdf2 PIN hashing, 5-min lockout
│   ├── courses.py              # Course CRUD, soft-delete/trash, restore, duplicate, reorder
│   ├── importer.py             # Excel/CSV ETL pipeline, validation, dedupe, batch rollback
│   ├── exporter.py             # Excel/CSV/HTML report & template exports
│   ├── planner.py              # 90-day syllabus planner, future-only regeneration, debt tasks
│   ├── scoring.py              # Daily Score (0-100) & grade (S/A/B/C/F) calculation
│   ├── penalties.py            # Idempotent catch-up evaluation, strict multipliers, leave passes
│   ├── weak_areas.py           # Confidence-weighted topic/subject classification & repair tasks
│   ├── spaced_rep.py           # 1/3/7/14-day spaced repetition scheduler
│   ├── gamification.py         # XP, levels, diminishing returns, daily caps, badges, chest
│   ├── exam_engine.py          # Attempt lifecycle, server deadlines, grading, violation policy
│   ├── reports.py              # Analytics aggregations, WhatsApp summary, CSV/HTML exports
│   ├── readiness.py            # Placement Readiness Score, linear-slope ETA, company gauges
│   └── backup.py               # Full JSON export/import with schema version & validation
├── pages/
│   ├── 01_today.py             # Today's Mission, Pomodoro, Daily Quiz, Manual Log
│   ├── 02_courses.py           # Course cards, Trash, Tabs (Syllabus, Questions, Tests, Settings)
│   ├── 03_plan.py              # 90-day roadmap, phase breakdown, debt & recovery view
│   ├── 04_tests.py             # Test hub, locked exam runner, result analysis
│   ├── 05_analytics.py         # Plotly 90-day heatmap, radar, readiness gauges, trends
│   ├── 06_weak_areas.py        # Top 5 weak areas, confidence badges, "Fix now" launcher
│   ├── 07_mistakes.py          # Mistake Notebook, Revenge Round, mastered tracking
│   ├── 08_badges.py            # Achievements, levels, Mystery Chest, weekly self-league
│   ├── 09_settings.py          # Preferences, Leave Passes, backup/restore, account deletion
│   └── 10_admin_content.py     # Excel Hub: templates, multi-course import, batch rollback, bulk delete
├── data/seed/                  # Pre-built JSON question & syllabus bank ("Placement Core")
├── templates/                  # Generated PlacementPro_Template.xlsx & Sample_Course.xlsx
├── scripts/                    # validate_bank.py, make_templates.py, make_sample_workbook.py
└── tests/                      # Comprehensive pytest suite + AppTest smoke tests
```

### 2.2 Database Schema (SQLite + Migrations)
Every user-owned table includes `user_id` and is queried exclusively with parameterized SQL (`?` placeholders).
Core tables:
- `schema_version(version, applied_at)`
- `users(id, username, pin_hash, pin_salt, failed_attempts, locked_until, created_at)`
- `user_settings(user_id, start_date, drive_date, target_company, daily_hours, language, strict_level, lock_level, timezone, monthly_leave_passes, company_weights_json, last_backup_at, last_upload_at)`
- `user_stats(user_id, xp, level, streak, best_streak, freeze_tokens, last_active_date, last_chest_date, last_login_reward_date)`
- `courses(id, user_id, name, description, icon, color, target_days, status, sort_order, deleted_at, created_at, updated_at)`
- `syllabus_topics(id, user_id, course_id, subject, topic, subtopic, day_no, est_minutes, priority, resources_url, import_batch_id, is_deleted)`
- `questions(id, user_id, course_id, subject, topic, qtype, difficulty, question, options_json, correct_json, explanation, marks, negative_marks, est_time_sec, tags_json, source, image_url, verified, content_hash, import_batch_id, is_deleted, created_at)`
- `tests(id, user_id, course_id, test_name, test_type, duration_min, total_marks, negative_marking, shuffle_questions, shuffle_options, sections_json, instructions, pass_percent, import_batch_id, is_deleted, created_at)`
- `test_questions(id, test_id, question_id, section, sort_order)`
- `attempts(id, user_id, test_id, course_id, test_type, status, started_at, deadline_at, submitted_at, attempt_token, idempotency_key, seed, lock_level, violations_json, answers_json, time_spent_json, score, max_score, accuracy, result_json)`
- `daily_plans(id, user_id, plan_date, day_no, course_id, topic_id, title, task_type, est_minutes, status, is_debt, source_ref)`
- `daily_evaluations(id, user_id, eval_date, status, completion_pct, daily_score, grade, xp_delta, penalty_applied, leave_used, freeze_used, details_json, evaluated_at)`
- `mistakes(id, user_id, course_id, question_id, subject, topic, wrong_count, correct_streak, mastered, user_note, tags_json, last_wrong_at, next_review_date)`
- `spaced_rep_queue(id, user_id, course_id, topic_id, subject, topic, interval_days, next_review_date, repetitions, last_quality)`
- `practice_logs(id, user_id, log_date, course_id, subject, topic, problems_solved, problems_wrong, minutes_spent, notes, created_at)`
- `badges_earned(id, user_id, badge_key, earned_at, metadata_json)`
- `xp_ledger(id, user_id, event_date, source, ref_id, xp_delta, reason, created_at)`
- `import_batches(id, user_id, filename, rows_added, rows_updated, rows_failed, status, created_at)`
- `leave_logs(id, user_id, leave_date, reason, pass_type, created_at)`

---

## 3. Loopholes & Mitigations (1–22)

1. **Ephemeral Streamlit Cloud storage**:
   - Full JSON backup/restore (`core/backup.py`) captures all user tables.
   - Sidebar shows a persistent reminder if >3 days since last backup or immediately after any Excel import/upload.
   - `core/storage.py` checks `st.secrets` for optional Supabase or GitHub Gist credentials to sync DB snapshots remotely.

2. **No background jobs on Streamlit**:
   - On every authenticated app load, `penalties.evaluate_missed_days()` runs a deterministic catch-up loop from `last_evaluated_date + 1` up to `yesterday` (in user's configured timezone).
   - Stores one row per date in `daily_evaluations` so re-running never double-penalizes.

3. **Browser lock cannot be OS-level**:
   - UI explicitly labels Lock Mode as *"Browser-based focus lock (not OS-level)"*.
   - `components/exam_lock` monitors multiple signals: `fullscreenchange`, `visibilitychange`, `window.blur`, `beforeunload`, contextmenu, copy/cut/paste, and shortcut keys (`F12`, `Ctrl+C/V/U/P/S`).
   - Events are sent to Python via Streamlit component value; Python enforces violation thresholds (`Focus`: warn, `Strict`: 3 -> auto-submit, `Hardcore`: 1 -> XP penalty, 2 -> auto-submit) and logs timestamps in `attempts.violations_json`.

4. **Client clock tampering**:
   - All deadlines (`deadline_at`) and `started_at` / `submitted_at` timestamps are generated and validated exclusively using server UTC/configured `zoneinfo` time (`datetime.now(ZoneInfo(tz))`). Client timestamps are ignored.

5. **Answer leakage to browser in exam mode**:
   - In `exam` mode (`Strict`, `Hardcore`, `Focus`, or `Full Mock`/`Sectional`), `exam_engine.get_question_for_client()` strips `correct_json` and `explanation` before rendering.
   - Grading occurs strictly on the server after submission. Explanations are revealed only once `attempt.status == 'submitted'`.

6. **Refresh / close mid-test or lost internet**:
   - Every answer change, mark-for-review toggle, and navigation action immediately persists `answers_json` and `time_spent_json` to SQLite.
   - Reopening the Tests page detects an `in_progress` attempt, restores state, and computes remaining time from the server-stored `deadline_at`. If `now >= deadline_at`, it auto-submits immediately.

7. **Double submit / two tabs**:
   - Each attempt has a unique `attempt_token` (regenerated on resume/open) and an `idempotency_key` for submission.
   - A newer tab's `attempt_token` invalidates an older tab's token; stale tabs are blocked from mutating answers.
   - Submission checks `status == 'in_progress'` inside a DB transaction (`UPDATE ... WHERE id=? AND status='in_progress'`).

8. **Bad / huge / malicious Excel files**:
   - Extension whitelist: `.xlsx`, `.xls`, `.csv` only (`.xlsm` macro files explicitly rejected).
   - Max file size: 10 MB; max rows: 20,000.
   - `openpyxl.load_workbook(..., data_only=True, read_only=True)` avoids formula evaluation; merged cells are safely handled; blank rows and hidden sheets are skipped.
   - Formula injection neutralization: string cells starting with `=`, `+`, `-`, `@` are prefixed/stored safely as plain text and stripped of HTML/script tags.
   - UTF-8 / Unicode (including Hindi) supported end-to-end.
   - Per-row validation produces a downloadable error report Excel with row numbers and reasons; import runs inside a single DB transaction with `import_batch_id` for 1-click rollback.

9. **Re-uploading same sheet doubles data**:
   - Each question has a `content_hash` (SHA-256 of normalized lowercase, collapsed-whitespace, punctuation-stripped question + options).
   - Dedupe scoped per `(user_id, course_id)`. Preview shows New / Duplicate / Invalid counts, and user chooses Skip / Update / Import All.

10. **Deleting a course breaks history/analytics**:
    - Default "Remove Course" is a Soft Delete (`status='archived'`, `deleted_at=now`) moving it to a 30-day Trash with 1-click Restore.
    - Confirmation `st.dialog` shows exact counts (topics, questions, tests, attempts) and requires typing the course name.
    - Permanent delete defaults to preserving historical `attempts` and `daily_evaluations` unless "Delete history too" is explicitly checked.

11. **Removing syllabus mid-plan corrupts the plan**:
    - `planner.regenerate_future_plan()` only touches `plan_date >= today`. Past days are immutable.
    - Removing a topic cleans up `pending` future tasks for that topic while preserving past completed/missed records and analytics.

12. **Streak unfairness (illness, exams, travel)**:
    - Configurable monthly Leave Passes in Settings (default 2/month). Can be applied to today or yesterday (within 24h) with a logged reason; prevents `ABSENT` penalty and preserves streak.
    - Mystery Chests can award `Streak Freeze` tokens, which auto-consume on a missed day if available (configurable/logged in `leave_logs`).

13. **Gaming the XP system**:
    - `gamification.award_xp()` enforces:
      - Difficulty-weighted XP (Easy: 10, Medium: 20, Hard: 35).
      - Diminishing returns per `question_id` per day/week (100% first correct, 25% second, 0% thereafter).
      - Daily XP cap per source (e.g., max 300 XP/day from practice questions, max 150 XP/day from manual logs).

14. **Guessing / random clicking**:
    - `exam_engine` compares `time_spent_sec` against `est_time_sec`.
    - Answers submitted in `< 20%` of `est_time_sec` (min 2s) are flagged as `"guess"` (reduced XP); wrong answers in `< 30%` of `est_time_sec` are flagged as `"silly_mistake"` in the result breakdown.

15. **Small-sample bias in weak-area classification**:
    - `weak_areas.classify_topic()` requires `total_attempts >= 5` (configurable `MIN_SAMPLE_SIZE = 5`). Topics below threshold are labeled `"Not enough data"` instead of `"Weak"`.

16. **PIN brute force / data leak between users**:
    - PINs are hashed with `hashlib.scrypt` using a random 16-byte per-user salt (`os.urandom(16)`).
    - After 5 consecutive failed PIN attempts, `locked_until` is set to `now + 5 minutes`.
    - Every SQL query is parameterized (`?`) and includes `WHERE user_id = ?`.

17. **Slow app with large question banks**:
    - DB indexes on `(user_id, course_id, subject, topic)`, `(user_id, content_hash)`, `(user_id, plan_date)`, `(user_id, status)`.
    - `st.cache_data` with user/version cache keys for read-heavy static/seed lookups.
    - Pagination (25/50 rows per page) in Question Bank and Mistake Notebook; lazy loading of test questions.

18. **Session state loss on rerun**:
    - Active test answers, timer deadline, and Pomodoro state are persisted in SQLite (`attempts` / `user_settings`) as well as `st.session_state`, so Streamlit reruns or browser refreshes seamlessly restore state.

19. **DST / timezone / midnight rollover during a test**:
    - All dates use `ZoneInfo(user_timezone)` (default `Asia/Kolkata`).
    - An attempt belongs to the local date on which `started_at` occurred; daily evaluation uses stored `plan_date` / `eval_date` strings (`YYYY-MM-DD`).

20. **Corrupt DB / JSON import**:
    - `backup.import_json()` validates JSON structure, required keys, and `schema_version` compatibility before touching the DB.
    - Automatically creates an in-memory/file pre-import snapshot and runs the restore inside a single SQLite transaction (rolls back on any error), showing a friendly recovery message.

21. **Mobile layout**:
    - `ui/styles.py` includes `@media (max-width: 768px)` CSS rules, responsive card grids, and compact metric layouts.
    - Today and Tests pages avoid wide multi-column `st.dataframe` tables, using stacked cards and compact buttons instead.

22. **Accidental destructive clicks**:
    - Course deletion, "Delete all in tab", "Replace all via Excel", "Reset all data", and "Delete my account" all require explicit confirmation dialogs (`st.dialog`) with typed confirmation phrases or course names, plus Undo/rollback for Excel imports and 30-day Trash for courses.
