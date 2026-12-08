"""Excel/CSV ETL pipeline: validation, sanitization, preview, dedupe, transactional import & rollback."""

from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import openpyxl
import pandas as pd

from core.courses import create_course
from core.storage import Storage, now_utc_iso

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ROWS = 20000
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}

ALLOWED_QTYPES = {"mcq_single", "mcq_multi", "numeric", "true_false"}
ALLOWED_DIFFICULTIES = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}

HTML_TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_RE = re.compile(r"(?is)<script.*?>.*?</script>")
PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
WS_RE = re.compile(r"\s+")
NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?$")

COLUMN_ALIASES: dict[str, str] = {
    "course": "course_name",
    "course name": "course_name",
    "coursename": "course_name",
    "desc": "description",
    "module": "subject",
    "sub": "subject",
    "subject name": "subject",
    "topic name": "topic",
    "sub_topic": "subtopic",
    "day": "day_no",
    "day no": "day_no",
    "est_min": "est_minutes",
    "minutes": "est_minutes",
    "resource": "resources_url",
    "resources": "resources_url",
    "url": "resources_url",
    "type": "qtype",
    "q_type": "qtype",
    "question_type": "qtype",
    "diff": "difficulty",
    "level": "difficulty",
    "qn": "question",
    "ques": "question",
    "question text": "question",
    "question_text": "question",
    "prompt": "question",
    "a": "option_a",
    "opt_a": "option_a",
    "option a": "option_a",
    "b": "option_b",
    "opt_b": "option_b",
    "option b": "option_b",
    "c": "option_c",
    "opt_c": "option_c",
    "option c": "option_c",
    "d": "option_d",
    "opt_d": "option_d",
    "option d": "option_d",
    "e": "option_e",
    "opt_e": "option_e",
    "option e": "option_e",
    "f": "option_f",
    "opt_f": "option_f",
    "option f": "option_f",
    "ans": "correct",
    "answer": "correct",
    "correct_ans": "correct",
    "correct_option": "correct",
    "expl": "explanation",
    "solution": "explanation",
    "mark": "marks",
    "neg_marks": "negative_marks",
    "negative": "negative_marks",
    "time_sec": "est_time_sec",
    "est_time": "est_time_sec",
    "tag": "tags",
    "test": "test_name",
    "duration": "duration_min",
    "neg_marking": "negative_marking",
    "q_ref": "question_ref",
    "question_id": "question_ref",
}


def sanitize_text(val: Any, allow_negative_number: bool = False) -> str:
    """Strip HTML/scripts, trim whitespace, and neutralize Excel formula injection."""
    if val is None:
        return ""
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return ""
    s = SCRIPT_RE.sub("", s)
    s = HTML_TAG_RE.sub("", s).strip()
    if s and s[0] in ("=", "+", "-", "@"):
        if allow_negative_number and s[0] == "-" and NUMERIC_RE.match(s):
            return s
        # Neutralize formula injection by stripping leading trigger characters
        s = s.lstrip("=+-@").strip()
    return s


def normalize_col(name: Any) -> str:
    """Normalize column header using lowercase, underscore, and alias table."""
    raw = str(name or "").strip().lower()
    raw = WS_RE.sub(" ", raw)
    underscored = raw.replace(" ", "_")
    return COLUMN_ALIASES.get(raw, COLUMN_ALIASES.get(underscored, underscored))


def compute_question_hash(question: str, options: list[str] | None = None) -> str:
    """Compute idempotent SHA-256 hash of normalized question text + options."""
    base = question or ""
    if options:
        base += " | " + " | ".join(options)
    norm = base.lower()
    norm = PUNCT_RE.sub(" ", norm)
    norm = WS_RE.sub(" ", norm).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


@dataclass
class ValidationErrorRow:
    sheet: str
    row_number: int
    reason: str
    raw_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ImportPreview:
    filename: str
    courses: list[dict[str, Any]] = field(default_factory=list)
    syllabus: list[dict[str, Any]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    duplicate_questions: list[dict[str, Any]] = field(default_factory=list)
    tests: list[dict[str, Any]] = field(default_factory=list)
    test_questions: list[dict[str, Any]] = field(default_factory=list)
    errors: list[ValidationErrorRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    total_rows_scanned: int = 0

    @property
    def valid_count(self) -> int:
        return (
            len(self.courses)
            + len(self.syllabus)
            + len(self.questions)
            + len(self.tests)
            + len(self.test_questions)
        )

    @property
    def duplicate_count(self) -> int:
        return len(self.duplicate_questions)

    @property
    def error_count(self) -> int:
        return len(self.errors)

    def to_error_excel(self) -> bytes:
        """Generate an Excel file listing every invalid row and reason."""
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Import_Errors"
        ws.append(["Sheet", "Row Number", "Error Reason", "Raw Data"])
        for err in self.errors:
            ws.append(
                [
                    err.sheet,
                    err.row_number,
                    err.reason,
                    json.dumps(err.raw_data, ensure_ascii=False),
                ]
            )
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()


def _read_sheets_from_bytes(
    file_bytes: bytes, filename: str, progress_cb: Callable[[float], None] | None = None
) -> dict[str, list[tuple[int, dict[str, Any]]]]:
    """Read sheets from .xlsx, .xls, or .csv safely without executing formulas or macros."""
    lower = filename.lower()
    ext = "." + lower.rsplit(".", 1)[-1] if "." in lower else ""
    if ext == ".xlsm":
        raise ValueError("Macro-enabled .xlsm files are rejected for security. Save as .xlsx or .csv.")
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: .xlsx, .xls, .csv.")
    if len(file_bytes) > MAX_FILE_BYTES:
        raise ValueError("File exceeds 10 MB limit.")

    sheets: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    total_rows = 0

    if ext == ".csv":
        df = pd.read_csv(io.BytesIO(file_bytes), dtype=str, keep_default_na=False)
        if len(df) > MAX_ROWS:
            raise ValueError(f"File exceeds {MAX_ROWS:,} rows limit.")
        cols = [normalize_col(c) for c in df.columns]
        rows_list = []
        for idx, row in df.iterrows():
            row_dict = {cols[i]: row.iloc[i] for i in range(len(cols))}
            if any(str(v).strip() for v in row_dict.values()):
                rows_list.append((int(idx) + 2, row_dict))
        sheets["Questions"] = rows_list
        return sheets

    if ext == ".xls":
        xl = pd.read_excel(io.BytesIO(file_bytes), sheet_name=None, dtype=str, keep_default_na=False)
        for sname, df in xl.items():
            total_rows += len(df)
            if total_rows > MAX_ROWS:
                raise ValueError(f"Workbook exceeds {MAX_ROWS:,} rows limit.")
            cols = [normalize_col(c) for c in df.columns]
            rows_list = []
            for idx, row in df.iterrows():
                row_dict = {cols[i]: row.iloc[i] for i in range(len(cols))}
                if any(str(v).strip() for v in row_dict.values()):
                    rows_list.append((int(idx) + 2, row_dict))
            sheets[sname] = rows_list
        return sheets

    # .xlsx via openpyxl (data_only=True, never evaluates formulas)
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    try:
        visible_sheets = [
            ws for ws in wb.worksheets if getattr(ws, "sheet_state", "visible") == "visible"
        ]
        for s_idx, ws in enumerate(visible_sheets):
            raw_rows = list(ws.iter_rows(values_only=True))
            if not raw_rows:
                continue
            # Find first non-empty row as header
            header_idx = None
            for i, r in enumerate(raw_rows):
                if any(c is not None and str(c).strip() != "" for c in r):
                    header_idx = i
                    break
            if header_idx is None:
                continue
            headers = [normalize_col(c) for c in raw_rows[header_idx]]
            rows_list = []
            for r_offset, r in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
                # Skip instruction rows
                first_cell = str(r[0] or "").strip().lower() if r else ""
                if first_cell.startswith("instruction:") or first_cell.startswith("#"):
                    continue
                if not any(c is not None and str(c).strip() != "" for c in r):
                    continue
                total_rows += 1
                if total_rows > MAX_ROWS:
                    raise ValueError(f"Workbook exceeds {MAX_ROWS:,} rows limit.")
                row_dict = {}
                for c_idx, h in enumerate(headers):
                    if h:
                        val = r[c_idx] if c_idx < len(r) else None
                        row_dict[h] = val
                rows_list.append((r_offset, row_dict))
            sheets[ws.title] = rows_list
            if progress_cb:
                progress_cb(min(0.4, (s_idx + 1) / max(1, len(visible_sheets)) * 0.4))
    finally:
        wb.close()

    return sheets


def _detect_sheet_role(sheet_name: str, rows: list[tuple[int, dict[str, Any]]]) -> str:
    """Map sheet name or columns to canonical role."""
    s = sheet_name.strip().lower().replace(" ", "_")
    if s in ("courses", "course"):
        return "courses"
    if s in ("syllabus", "topics"):
        return "syllabus"
    if s in ("questions", "question_bank", "question"):
        return "questions"
    if s in ("tests", "test"):
        return "tests"
    if s in ("test_questions", "testquestions"):
        return "test_questions"
    # Fallback by column inspection for single-sheet mode
    if rows:
        cols = set(rows[0][1].keys())
        if "question" in cols and ("option_a" in cols or "correct" in cols):
            return "questions"
        if "topic" in cols and "subject" in cols and "question" not in cols:
            return "syllabus"
        if "test_name" in cols and "duration_min" in cols:
            return "tests"
        if "test_name" in cols and "question_ref" in cols:
            return "test_questions"
        if "course_name" in cols and "target_days" in cols:
            return "courses"
    return "unknown"


def _validate_question_row(
    row: dict[str, Any], default_course_name: str
) -> tuple[dict[str, Any] | None, str | None]:
    course_name = sanitize_text(row.get("course_name")) or default_course_name
    subject = sanitize_text(row.get("subject"))
    topic = sanitize_text(row.get("topic"))
    question = sanitize_text(row.get("question"))
    qtype = sanitize_text(row.get("qtype") or "mcq_single").lower()
    diff_raw = sanitize_text(row.get("difficulty") or "Medium").lower()
    difficulty = ALLOWED_DIFFICULTIES.get(diff_raw)
    correct_raw = sanitize_text(row.get("correct"), allow_negative_number=True)

    if not subject:
        return None, "Missing required 'subject'."
    if not topic:
        return None, "Missing required 'topic'."
    if not question:
        return None, "Missing required 'question'."
    if len(question) > 4000:
        return None, "Question exceeds 4000 characters."
    if qtype not in ALLOWED_QTYPES:
        return None, f"Invalid qtype '{qtype}'. Allowed: {', '.join(sorted(ALLOWED_QTYPES))}."
    if not difficulty:
        return None, f"Invalid difficulty '{diff_raw}'. Allowed: Easy, Medium, Hard."
    if not correct_raw:
        return None, "Missing required 'correct' answer."

    # Options validation
    opt_keys = ["option_a", "option_b", "option_c", "option_d", "option_e", "option_f"]
    raw_opts = [sanitize_text(row.get(k)) for k in opt_keys]

    if qtype == "true_false":
        options = [o for o in raw_opts if o] or ["True", "False"]
        norm_c = correct_raw.strip().lower()
        if norm_c in ("a", "true", "t", "1"):
            correct_list = ["A"]
        elif norm_c in ("b", "false", "f", "0"):
            correct_list = ["B"]
        else:
            return None, f"Invalid true_false answer '{correct_raw}'."
    elif qtype == "numeric":
        options = []
        try:
            float(correct_raw)
        except ValueError:
            return None, f"Numeric question answer '{correct_raw}' is not a valid number."
        correct_list = [correct_raw]
    else:
        # Check no empty options in the middle
        seen_empty = False
        options = []
        for idx, opt in enumerate(raw_opts):
            if opt:
                if seen_empty:
                    return None, f"Empty option before option_{chr(97 + idx)}."
                if len(opt) > 1000:
                    return None, f"Option {chr(65 + idx)} exceeds 1000 characters."
                options.append(opt)
            else:
                seen_empty = True
        if len(options) < 2:
            return None, "MCQ must have at least 2 options (option_a, option_b)."
        if len({o.lower() for o in options}) != len(options):
            return None, "Duplicate options detected."

        letters = [chr(65 + i) for i in range(len(options))]
        parts = [p.strip().upper() for p in correct_raw.split(",") if p.strip()]
        if not parts:
            return None, "Empty correct answer."
        if qtype == "mcq_single" and len(parts) != 1:
            return None, "mcq_single must have exactly one correct option (e.g. 'B')."
        for p in parts:
            if p not in letters:
                return None, f"Correct answer '{p}' does not exist among provided options ({', '.join(letters)})."
        correct_list = parts

    try:
        marks = float(sanitize_text(row.get("marks") or "1") or 1.0)
    except ValueError:
        return None, "Invalid 'marks' value."
    if marks <= 0:
        return None, "Marks must be > 0."

    try:
        neg_marks = float(sanitize_text(row.get("negative_marks") or "0.25") or 0.0)
    except ValueError:
        return None, "Invalid 'negative_marks' value."
    if neg_marks < 0:
        return None, "negative_marks cannot be negative."

    try:
        est_time = int(float(sanitize_text(row.get("est_time_sec") or "60") or 60))
    except ValueError:
        est_time = 60

    try:
        tol = float(sanitize_text(row.get("tolerance") or "0.01") or 0.01)
    except ValueError:
        tol = 0.01

    tags_raw = sanitize_text(row.get("tags"))
    tags = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else []

    cleaned = {
        "course_name": course_name,
        "subject": subject,
        "topic": topic,
        "qtype": qtype,
        "difficulty": difficulty,
        "question": question,
        "options": options,
        "correct": correct_list,
        "explanation": sanitize_text(row.get("explanation")),
        "marks": marks,
        "negative_marks": neg_marks,
        "est_time_sec": max(5, est_time),
        "tags": tags,
        "source": sanitize_text(row.get("source")),
        "image_url": sanitize_text(row.get("image_url")),
        "tolerance": tol,
        "content_hash": compute_question_hash(question, options),
    }
    return cleaned, None


def parse_and_validate_import(
    storage: Storage,
    user_id: int,
    file_bytes: bytes,
    filename: str,
    default_course_name: str = "Placement Core",
    progress_cb: Callable[[float], None] | None = None,
) -> ImportPreview:
    """Parse Excel/CSV, validate all rows, detect duplicates, and return an ImportPreview."""
    preview = ImportPreview(filename=filename)
    sheets = _read_sheets_from_bytes(file_bytes, filename, progress_cb=progress_cb)
    if not sheets:
        preview.warnings.append("No readable non-empty sheets found in workbook.")
        return preview

    # Existing question hashes per course name
    existing_courses = {
        c["name"].lower(): c["id"]
        for c in storage.query_all(
            "SELECT id, name FROM courses WHERE user_id = ? AND deleted_at IS NULL",
            (user_id,),
        )
    }
    existing_hashes: dict[str, set[str]] = {}
    for cname_lower, cid in existing_courses.items():
        rows = storage.query_all(
            "SELECT content_hash FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0",
            (user_id, cid),
        )
        existing_hashes[cname_lower] = {r["content_hash"] for r in rows}

    seen_in_file: dict[str, set[str]] = {}

    for s_idx, (sheet_name, rows) in enumerate(sheets.items()):
        role = _detect_sheet_role(sheet_name, rows)
        if role == "unknown":
            preview.warnings.append(f"Skipped unrecognized sheet '{sheet_name}'.")
            continue

        for row_num, raw in rows:
            preview.total_rows_scanned += 1
            if role == "courses":
                cname = sanitize_text(raw.get("course_name"))
                if not cname:
                    preview.errors.append(
                        ValidationErrorRow(sheet_name, row_num, "Missing course_name.", raw)
                    )
                    continue
                try:
                    tdays = int(float(sanitize_text(raw.get("target_days") or "90") or 90))
                except ValueError:
                    tdays = 90
                preview.courses.append(
                    {
                        "name": cname,
                        "description": sanitize_text(raw.get("description")),
                        "icon": sanitize_text(raw.get("icon")) or "🎯",
                        "target_days": max(1, tdays),
                    }
                )
            elif role == "syllabus":
                cname = sanitize_text(raw.get("course_name")) or default_course_name
                subj = sanitize_text(raw.get("subject"))
                top = sanitize_text(raw.get("topic"))
                if not subj or not top:
                    preview.errors.append(
                        ValidationErrorRow(sheet_name, row_num, "Missing subject or topic.", raw)
                    )
                    continue
                day_raw = sanitize_text(raw.get("day_no"))
                day_no = int(float(day_raw)) if day_raw and NUMERIC_RE.match(day_raw) else None
                try:
                    est_min = int(float(sanitize_text(raw.get("est_minutes") or "45") or 45))
                except ValueError:
                    est_min = 45
                preview.syllabus.append(
                    {
                        "course_name": cname,
                        "subject": subj,
                        "topic": top,
                        "subtopic": sanitize_text(raw.get("subtopic")),
                        "day_no": day_no,
                        "est_minutes": max(5, est_min),
                        "priority": sanitize_text(raw.get("priority")) or "Medium",
                        "resources_url": sanitize_text(raw.get("resources_url")),
                    }
                )
            elif role == "questions":
                cleaned, err_msg = _validate_question_row(raw, default_course_name)
                if err_msg or cleaned is None:
                    preview.errors.append(
                        ValidationErrorRow(sheet_name, row_num, err_msg or "Invalid row", raw)
                    )
                    continue
                cname_l = cleaned["course_name"].lower()
                h = cleaned["content_hash"]
                is_dup = h in existing_hashes.get(cname_l, set()) or h in seen_in_file.get(cname_l, set())
                seen_in_file.setdefault(cname_l, set()).add(h)
                if is_dup:
                    preview.duplicate_questions.append(cleaned)
                else:
                    preview.questions.append(cleaned)
            elif role == "tests":
                tname = sanitize_text(raw.get("test_name"))
                cname = sanitize_text(raw.get("course_name")) or default_course_name
                if not tname:
                    preview.errors.append(
                        ValidationErrorRow(sheet_name, row_num, "Missing test_name.", raw)
                    )
                    continue
                try:
                    dur = int(float(sanitize_text(raw.get("duration_min") or "30") or 30))
                except ValueError:
                    dur = 30
                try:
                    tmarks = float(sanitize_text(raw.get("total_marks") or "0") or 0)
                except ValueError:
                    tmarks = 0.0
                try:
                    pass_pct = float(sanitize_text(raw.get("pass_percent") or "40") or 40)
                except ValueError:
                    pass_pct = 40.0
                neg_flag = sanitize_text(raw.get("negative_marking") or "Y").upper() in ("Y", "YES", "1", "TRUE")
                shuf_q = sanitize_text(raw.get("shuffle_questions") or "Y").upper() in ("Y", "YES", "1", "TRUE")
                shuf_o = sanitize_text(raw.get("shuffle_options") or "Y").upper() in ("Y", "YES", "1", "TRUE")
                preview.tests.append(
                    {
                        "test_name": tname,
                        "course_name": cname,
                        "duration_min": max(1, dur),
                        "total_marks": max(0.0, tmarks),
                        "negative_marking": 1 if neg_flag else 0,
                        "shuffle_questions": 1 if shuf_q else 0,
                        "shuffle_options": 1 if shuf_o else 0,
                        "sections": sanitize_text(raw.get("sections")),
                        "instructions": sanitize_text(raw.get("instructions")),
                        "pass_percent": pass_pct,
                    }
                )
            elif role == "test_questions":
                tname = sanitize_text(raw.get("test_name"))
                qref = sanitize_text(raw.get("question_ref"))
                if not tname or not qref:
                    preview.errors.append(
                        ValidationErrorRow(sheet_name, row_num, "Missing test_name or question_ref.", raw)
                    )
                    continue
                try:
                    order_val = int(float(sanitize_text(raw.get("order") or "0") or 0))
                except ValueError:
                    order_val = 0
                preview.test_questions.append(
                    {
                        "test_name": tname,
                        "question_ref": qref,
                        "section": sanitize_text(raw.get("section")) or "General",
                        "order": order_val,
                    }
                )
        if progress_cb:
            progress_cb(0.4 + 0.6 * ((s_idx + 1) / max(1, len(sheets))))

    return preview


def commit_import(
    storage: Storage,
    user_id: int,
    preview: ImportPreview,
    duplicate_mode: str = "skip",  # 'skip' | 'update' | 'import_all'
    auto_create_courses: bool = True,
    replace_course_id: int | None = None,
) -> dict[str, Any]:
    """Commit an ImportPreview in a single database transaction with batch_id for rollback."""
    batch_id = str(uuid.uuid4())[:12]
    now = now_utc_iso()
    added = 0
    updated = 0

    course_map = {
        c["name"].lower(): c["id"]
        for c in storage.query_all(
            "SELECT id, name FROM courses WHERE user_id = ? AND deleted_at IS NULL",
            (user_id,),
        )
    }

    # Pre-create courses outside or inside transaction
    for c in preview.courses:
        cname_l = c["name"].lower()
        if cname_l not in course_map:
            cid = create_course(
                storage,
                user_id,
                name=c["name"],
                description=c["description"],
                icon=c["icon"],
                target_days=c["target_days"],
            )
            course_map[cname_l] = cid
            added += 1

    def _resolve_course_id(cname: str) -> int | None:
        key = cname.lower()
        if key in course_map:
            return course_map[key]
        if auto_create_courses:
            cid = create_course(storage, user_id, name=cname)
            course_map[key] = cid
            return cid
        return None

    # Resolve all course IDs needed
    all_cnames = (
        {s["course_name"] for s in preview.syllabus}
        | {q["course_name"] for q in preview.questions}
        | {q["course_name"] for q in preview.duplicate_questions}
        | {t["course_name"] for t in preview.tests}
    )
    for cn in all_cnames:
        _resolve_course_id(cn)

    with storage.transaction() as conn:
        if replace_course_id is not None:
            conn.execute(
                "UPDATE syllabus_topics SET is_deleted = 1 WHERE user_id = ? AND course_id = ?",
                (user_id, replace_course_id),
            )
            conn.execute(
                "UPDATE questions SET is_deleted = 1 WHERE user_id = ? AND course_id = ?",
                (user_id, replace_course_id),
            )
            conn.execute(
                "UPDATE tests SET is_deleted = 1 WHERE user_id = ? AND course_id = ?",
                (user_id, replace_course_id),
            )

        for s in preview.syllabus:
            cid = course_map.get(s["course_name"].lower())
            if not cid:
                continue
            conn.execute(
                """
                INSERT INTO syllabus_topics(
                    user_id, course_id, subject, topic, subtopic, day_no,
                    est_minutes, priority, resources_url, completed, import_batch_id, is_deleted, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, ?)
                """,
                (
                    user_id, cid, s["subject"], s["topic"], s["subtopic"], s["day_no"],
                    s["est_minutes"], s["priority"], s["resources_url"], batch_id, now,
                ),
            )
            added += 1

        def _insert_question(q: dict[str, Any]) -> None:
            nonlocal added
            cid = course_map.get(q["course_name"].lower())
            if not cid:
                return
            conn.execute(
                """
                INSERT INTO questions(
                    user_id, course_id, subject, topic, qtype, difficulty, question,
                    options_json, correct_json, explanation, marks, negative_marks,
                    est_time_sec, tags_json, source, image_url, tolerance, verified,
                    content_hash, import_batch_id, is_deleted, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 0, ?)
                """,
                (
                    user_id, cid, q["subject"], q["topic"], q["qtype"], q["difficulty"],
                    q["question"], json.dumps(q["options"], ensure_ascii=False),
                    json.dumps(q["correct"], ensure_ascii=False), q["explanation"],
                    q["marks"], q["negative_marks"], q["est_time_sec"],
                    json.dumps(q["tags"], ensure_ascii=False), q["source"],
                    q["image_url"], q["tolerance"], q["content_hash"], batch_id, now,
                ),
            )
            added += 1

        for q in preview.questions:
            _insert_question(q)

        if duplicate_mode == "import_all":
            for q in preview.duplicate_questions:
                _insert_question(q)
        elif duplicate_mode == "update":
            for q in preview.duplicate_questions:
                cid = course_map.get(q["course_name"].lower())
                if not cid:
                    continue
                cur = conn.execute(
                    """
                    UPDATE questions
                    SET subject = ?, topic = ?, difficulty = ?, explanation = ?,
                        marks = ?, negative_marks = ?, est_time_sec = ?, tags_json = ?
                    WHERE user_id = ? AND course_id = ? AND content_hash = ? AND is_deleted = 0
                    """,
                    (
                        q["subject"], q["topic"], q["difficulty"], q["explanation"],
                        q["marks"], q["negative_marks"], q["est_time_sec"],
                        json.dumps(q["tags"], ensure_ascii=False),
                        user_id, cid, q["content_hash"],
                    ),
                )
                updated += cur.rowcount

        test_id_map: dict[str, int] = {}
        for t in preview.tests:
            cid = course_map.get(t["course_name"].lower())
            if not cid:
                continue
            cur = conn.execute(
                """
                INSERT INTO tests(
                    user_id, course_id, test_name, test_type, duration_min, total_marks,
                    negative_marking, shuffle_questions, shuffle_options, sections_json,
                    instructions, pass_percent, import_batch_id, is_deleted, created_at
                )
                VALUES (?, ?, ?, 'Uploaded', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    user_id, cid, t["test_name"], t["duration_min"], t["total_marks"],
                    t["negative_marking"], t["shuffle_questions"], t["shuffle_options"],
                    json.dumps([s.strip() for s in t["sections"].split(",") if s.strip()]),
                    t["instructions"], t["pass_percent"], batch_id, now,
                ),
            )
            test_id_map[t["test_name"].lower()] = int(cur.lastrowid)
            added += 1

        for tq in preview.test_questions:
            tid = test_id_map.get(tq["test_name"].lower())
            if not tid:
                existing_t = conn.execute(
                    "SELECT id FROM tests WHERE user_id = ? AND LOWER(test_name) = ? AND is_deleted = 0",
                    (user_id, tq["test_name"].lower()),
                ).fetchone()
                if existing_t:
                    tid = int(existing_t["id"])
            if not tid:
                continue

            qref = tq["question_ref"]
            qid = None
            if qref.isdigit():
                qrow = conn.execute(
                    "SELECT id FROM questions WHERE id = ? AND user_id = ? AND is_deleted = 0",
                    (int(qref), user_id),
                ).fetchone()
                if qrow:
                    qid = int(qrow["id"])
            if qid is None:
                qrow = conn.execute(
                    "SELECT id FROM questions WHERE user_id = ? AND content_hash = ? AND is_deleted = 0",
                    (user_id, qref),
                ).fetchone()
                if qrow:
                    qid = int(qrow["id"])
            if qid is None:
                qrow = conn.execute(
                    "SELECT id FROM questions WHERE user_id = ? AND LOWER(question) = ? AND is_deleted = 0",
                    (user_id, qref.lower()),
                ).fetchone()
                if qrow:
                    qid = int(qrow["id"])
            if qid:
                conn.execute(
                    """
                    INSERT INTO test_questions(user_id, test_id, question_id, section, sort_order)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, tid, qid, tq["section"], tq["order"]),
                )
                added += 1

        conn.execute(
            """
            INSERT INTO import_batches(id, user_id, filename, rows_added, rows_updated, rows_failed, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'committed', ?)
            """,
            (batch_id, user_id, preview.filename, added, updated, preview.error_count, now),
        )
        conn.execute(
            "UPDATE user_settings SET last_upload_at = ? WHERE user_id = ?",
            (now, user_id),
        )

    return {
        "batch_id": batch_id,
        "added": added,
        "updated": updated,
        "failed": preview.error_count,
    }


def rollback_import_batch(storage: Storage, user_id: int, batch_id: str) -> dict[str, int]:
    """Undo an import batch by soft/hard removing rows tagged with import_batch_id."""
    with storage.transaction() as conn:
        c1 = conn.execute(
            "DELETE FROM syllabus_topics WHERE user_id = ? AND import_batch_id = ?",
            (user_id, batch_id),
        ).rowcount
        c2 = conn.execute(
            "DELETE FROM questions WHERE user_id = ? AND import_batch_id = ?",
            (user_id, batch_id),
        ).rowcount
        c3 = conn.execute(
            "DELETE FROM tests WHERE user_id = ? AND import_batch_id = ?",
            (user_id, batch_id),
        ).rowcount
        conn.execute(
            "UPDATE import_batches SET status = 'rolled_back' WHERE id = ? AND user_id = ?",
            (batch_id, user_id),
        )
    return {"syllabus_removed": c1, "questions_removed": c2, "tests_removed": c3}


def bulk_delete_from_excel(
    storage: Storage, user_id: int, file_bytes: bytes, filename: str
) -> dict[str, Any]:
    """Delete questions/topics matching IDs or exact names from an uploaded Excel/CSV."""
    sheets = _read_sheets_from_bytes(file_bytes, filename)
    q_ids: list[int] = []
    q_texts: list[str] = []
    topics: list[str] = []
    for rows in sheets.values():
        for _, r in rows:
            qid = sanitize_text(r.get("question_id") or r.get("id") or r.get("question_ref"))
            if qid.isdigit():
                q_ids.append(int(qid))
            qtxt = sanitize_text(r.get("question"))
            if qtxt:
                q_texts.append(qtxt.lower())
            tname = sanitize_text(r.get("topic"))
            if tname and not qtxt and not qid:
                topics.append(tname.lower())

    deleted_q = 0
    deleted_t = 0
    with storage.transaction() as conn:
        for qid in q_ids:
            deleted_q += conn.execute(
                "UPDATE questions SET is_deleted = 1 WHERE id = ? AND user_id = ? AND is_deleted = 0",
                (qid, user_id),
            ).rowcount
        for qt in q_texts:
            deleted_q += conn.execute(
                "UPDATE questions SET is_deleted = 1 WHERE LOWER(question) = ? AND user_id = ? AND is_deleted = 0",
                (qt, user_id),
            ).rowcount
        for tp in topics:
            deleted_t += conn.execute(
                "UPDATE syllabus_topics SET is_deleted = 1 WHERE LOWER(topic) = ? AND user_id = ? AND is_deleted = 0",
                (tp, user_id),
            ).rowcount
    return {"questions_deleted": deleted_q, "topics_deleted": deleted_t}
