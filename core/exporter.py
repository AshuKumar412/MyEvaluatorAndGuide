"""Excel, CSV, and HTML export helpers for PlacementPro."""

from __future__ import annotations

import io
import json
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill

from core.storage import Storage


def build_template_workbook_bytes() -> bytes:
    """Generate the official PlacementPro_Template.xlsx workbook with instruction rows."""
    wb = openpyxl.Workbook()
    header_fill = PatternFill("solid", fgColor="4C1D95")
    header_font = Font(bold=True, color="FFFFFF")
    instr_font = Font(italic=True, color="64748B")

    sheets_spec = [
        (
            "Courses",
            ["course_name", "description", "icon", "target_days"],
            ["Instruction: Add one row per course", "Short description", "Emoji icon", "Target days (e.g. 90)"],
        ),
        (
            "Syllabus",
            ["course_name", "subject", "topic", "subtopic", "day_no", "est_minutes", "priority", "resources_url"],
            ["Instruction: Must match course_name", "e.g. DSA", "e.g. Arrays", "Optional subtopic", "Optional 1..90", "45", "High/Medium/Low", "https://..."],
        ),
        (
            "Questions",
            [
                "course_name", "subject", "topic", "qtype", "difficulty", "question",
                "option_a", "option_b", "option_c", "option_d", "option_e", "option_f",
                "correct", "explanation", "marks", "negative_marks", "est_time_sec", "tags", "source", "image_url",
            ],
            [
                "Instruction: Target course", "DSA/Quant/etc.", "Arrays/etc.", "mcq_single|mcq_multi|numeric|true_false",
                "Easy|Medium|Hard", "Question text", "Opt A", "Opt B", "Opt C", "Opt D", "Optional", "Optional",
                "B or A,C or 42", "Why answer is correct", "1", "0.25", "60", "tag1,tag2", "Optional source", "Optional URL",
            ],
        ),
        (
            "Tests",
            [
                "test_name", "course_name", "duration_min", "total_marks", "negative_marking",
                "shuffle_questions", "shuffle_options", "sections", "instructions", "pass_percent",
            ],
            [
                "Instruction: Unique test name", "Target course", "60", "50", "Y/N", "Y/N", "Y/N",
                "Aptitude:20,Coding:40", "Read carefully", "40",
            ],
        ),
        (
            "Test_Questions",
            ["test_name", "question_ref", "section", "order"],
            ["Instruction: Matches Tests.test_name", "Question ID or exact question text", "Section name", "1"],
        ),
    ]

    for idx, (title, headers, instr) in enumerate(sheets_spec):
        ws = wb.active if idx == 0 else wb.create_sheet(title=title)
        ws.title = title
        ws.append(headers)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
        ws.append(instr)
        for cell in ws[2]:
            cell.font = instr_font

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_course_questions_excel(storage: Storage, user_id: int, course_id: int) -> bytes:
    """Export all questions of a course to an Excel workbook."""
    course = storage.query_one(
        "SELECT name FROM courses WHERE id = ? AND user_id = ?", (course_id, user_id)
    )
    cname = course["name"] if course else "Course"
    rows = storage.query_all(
        "SELECT * FROM questions WHERE user_id = ? AND course_id = ? AND is_deleted = 0 ORDER BY id",
        (user_id, course_id),
    )
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Questions"
    ws.append(
        [
            "id", "course_name", "subject", "topic", "qtype", "difficulty", "question",
            "option_a", "option_b", "option_c", "option_d", "correct", "explanation",
            "marks", "negative_marks", "est_time_sec", "tags", "source",
        ]
    )
    for r in rows:
        opts = json.loads(r.get("options_json") or "[]")
        corr = json.loads(r.get("correct_json") or "[]")
        tags = json.loads(r.get("tags_json") or "[]")
        ws.append(
            [
                r["id"], cname, r["subject"], r["topic"], r["qtype"], r["difficulty"], r["question"],
                opts[0] if len(opts) > 0 else "",
                opts[1] if len(opts) > 1 else "",
                opts[2] if len(opts) > 2 else "",
                opts[3] if len(opts) > 3 else "",
                ",".join(str(x) for x in corr),
                r["explanation"], r["marks"], r["negative_marks"], r["est_time_sec"],
                ",".join(tags), r["source"],
            ]
        )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_course_syllabus_excel(storage: Storage, user_id: int, course_id: int) -> bytes:
    """Export syllabus topics of a course to Excel."""
    course = storage.query_one(
        "SELECT name FROM courses WHERE id = ? AND user_id = ?", (course_id, user_id)
    )
    cname = course["name"] if course else "Course"
    rows = storage.query_all(
        "SELECT * FROM syllabus_topics WHERE user_id = ? AND course_id = ? AND is_deleted = 0 ORDER BY day_no, id",
        (user_id, course_id),
    )
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Syllabus"
    ws.append(["course_name", "subject", "topic", "subtopic", "day_no", "est_minutes", "priority", "resources_url"])
    for r in rows:
        ws.append(
            [cname, r["subject"], r["topic"], r["subtopic"], r["day_no"], r["est_minutes"], r["priority"], r["resources_url"]]
        )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_mistakes_html(mistakes: list[dict[str, Any]]) -> str:
    """Generate a printable PDF-ready HTML document for Mistake Notebook."""
    items_html = []
    for i, m in enumerate(mistakes, start=1):
        items_html.append(
            f"""
            <div style="border:1px solid #cbd5e1;border-radius:8px;padding:12px;margin-bottom:12px;">
              <div><strong>#{i} [{m.get('subject','')} / {m.get('topic','')}]</strong> (Wrong {m.get('wrong_count',1)}x)</div>
              <p style="margin:8px 0;">{m.get('question','')}</p>
              <p style="color:#15803d;"><strong>Correct:</strong> {m.get('correct_display','')}</p>
              <p style="color:#334155;"><strong>Explanation:</strong> {m.get('explanation','')}</p>
              {f"<p><em>Note: {m.get('user_note')}</em></p>" if m.get('user_note') else ""}
            </div>
            """
        )
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>PlacementPro Mistake Notebook</title>
<style>body{{font-family:system-ui,sans-serif;max-width:800px;margin:24px auto;padding:0 16px;}}</style>
</head><body>
<h1>PlacementPro – Mistake Notebook</h1>
{''.join(items_html) if items_html else '<p>No mistakes recorded.</p>'}
</body></html>"""
