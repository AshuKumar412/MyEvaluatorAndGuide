"""Generate templates/Sample_Course.xlsx with 2 topics, 20 questions, and 1 test."""

from __future__ import annotations

from pathlib import Path
import openpyxl
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "templates" / "Sample_Course.xlsx"
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

wb = openpyxl.Workbook()
header_fill = PatternFill("solid", fgColor="1E293B")
header_font = Font(bold=True, color="FFFFFF")

# 1. Courses
ws_c = wb.active
ws_c.title = "Courses"
ws_c.append(["course_name", "description", "icon", "target_days"])
ws_c.append(["Sample DSA Sprint", "Sample course with 2 topics, 20 questions, 1 test", "🚀", 30])

# 2. Syllabus
ws_s = wb.create_sheet("Syllabus")
ws_s.append(["course_name", "subject", "topic", "subtopic", "day_no", "est_minutes", "priority", "resources_url"])
ws_s.append(["Sample DSA Sprint", "DSA", "Arrays", "Two Pointers & Prefix Sum", 1, 45, "High", ""])
ws_s.append(["Sample DSA Sprint", "DSA", "Strings", "Sliding Window & Hashing", 2, 45, "High", ""])

# 3. Questions (20 questions)
ws_q = wb.create_sheet("Questions")
ws_q.append([
    "course_name", "subject", "topic", "qtype", "difficulty", "question",
    "option_a", "option_b", "option_c", "option_d", "correct", "explanation",
    "marks", "negative_marks", "est_time_sec", "tags", "source",
])
for i in range(1, 11):
    ans = i * 2 * (i * 2 + 1) // 2
    ws_q.append([
        "Sample DSA Sprint", "DSA", "Arrays", "mcq_single", "Easy" if i <= 5 else "Medium",
        f"Sample Array Question #{i}: What is the sum of first {i*2} natural numbers?",
        str(ans),
        str(ans + 2),
        str(ans + 5),
        str(ans + 9),
        "A",
        f"Sum of first n natural numbers is n(n+1)/2 for n={i*2}.",
        1, 0.25, 45, "arrays,math", "Sample_Course",
    ])
for i in range(1, 11):
    ans = (i + 1) * (i + 2) // 2
    ws_q.append([
        "Sample DSA Sprint", "DSA", "Strings", "mcq_single", "Easy" if i <= 5 else "Medium",
        f"Sample String Question #{i}: How many substrings does a string of length {i+1} have (non-empty)?",
        str(ans),
        str(ans + 3),
        str(ans + 7),
        str(ans + 11),
        "A",
        f"A string of length n has n(n+1)/2 non-empty substrings.",
        1, 0.25, 45, "strings,combinatorics", "Sample_Course",
    ])

# 4. Tests
ws_t = wb.create_sheet("Tests")
ws_t.append([
    "test_name", "course_name", "duration_min", "total_marks", "negative_marking",
    "shuffle_questions", "shuffle_options", "sections", "instructions", "pass_percent",
])
ws_t.append([
    "Sample Arrays & Strings Mock", "Sample DSA Sprint", 20, 20, "Y", "Y", "Y",
    "Arrays,Strings", "No external help. Stay focused.", 40,
])

# 5. Test_Questions
ws_tq = wb.create_sheet("Test_Questions")
ws_tq.append(["test_name", "question_ref", "section", "order"])
for i in range(1, 11):
    ws_tq.append([
        "Sample Arrays & Strings Mock",
        f"Sample Array Question #{i}: What is the sum of first {i*2} natural numbers?",
        "Arrays",
        i,
    ])
for i in range(1, 11):
    ws_tq.append([
        "Sample Arrays & Strings Mock",
        f"Sample String Question #{i}: How many substrings does a string of length {i+1} have (non-empty)?",
        "Strings",
        10 + i,
    ])

for ws in wb.worksheets:
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

wb.save(OUT_PATH)
print(f"Wrote {OUT_PATH}")
