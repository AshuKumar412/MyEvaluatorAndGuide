"""Tests for Course soft-delete/restore and Excel ETL importer."""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pytest

from core.auth import register_user
from core.courses import (
    list_archived_courses,
    list_courses,
    restore_course,
    soft_delete_course,
)
from core.importer import (
    MAX_ROWS,
    commit_import,
    parse_and_validate_import,
    rollback_import_batch,
)
from core.storage import Storage

ROOT = Path(__file__).resolve().parent.parent


def _make_xlsx_bytes(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    for idx, (name, rows) in enumerate(sheets.items()):
        ws = wb.active if idx == 0 else wb.create_sheet(name)
        ws.title = name
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_sample_course_import_dedupe_and_rollback(tmp_path: Path) -> None:
    st = Storage(tmp_path / "imp.db")
    _, _, uid = register_user(st, "imp_user", "1111")
    assert uid is not None

    sample_path = ROOT / "templates" / "Sample_Course.xlsx"
    sample_bytes = sample_path.read_bytes()

    prev1 = parse_and_validate_import(st, uid, sample_bytes, "Sample_Course.xlsx")
    assert prev1.error_count == 0
    assert len(prev1.questions) == 20
    res1 = commit_import(st, uid, prev1)
    assert res1["added"] > 20

    # Re-uploading same workbook yields 0 new questions (idempotent dedupe)
    prev2 = parse_and_validate_import(st, uid, sample_bytes, "Sample_Course.xlsx")
    assert len(prev2.questions) == 0
    assert prev2.duplicate_count == 20

    # Rollback removes imported rows
    rb = rollback_import_batch(st, uid, res1["batch_id"])
    assert rb["questions_removed"] == 20
    st.close()


def test_importer_security_and_validation(tmp_path: Path) -> None:
    st = Storage(tmp_path / "sec.db")
    _, _, uid = register_user(st, "sec_user", "2222")
    assert uid is not None

    # 1. Macro .xlsm rejected
    with pytest.raises(ValueError, match="xlsm"):
        parse_and_validate_import(st, uid, b"dummy", "evil.xlsm")

    # 2. Formula injection (CSV & XLSX), Hindi unicode, & bad rows
    csv_bytes = (
        "course_name,subject,topic,qtype,difficulty,question,option_a,option_b,correct\n"
        "Hindi Course,Quant,प्रतिशत,mcq_single,Easy,\"=CMD('calc') 10% of 50?\",5,10,A\n"
        "Hindi Course,Quant,Test,mcq_single,InvalidDiff,Q2?,1,2,Z\n"
    ).encode("utf-8")
    prev = parse_and_validate_import(st, uid, csv_bytes, "test.csv")
    assert len(prev.questions) == 1
    assert not prev.questions[0]["question"].startswith("=")
    assert prev.questions[0]["topic"] == "प्रतिशत"
    assert prev.error_count == 1
    assert len(prev.to_error_excel()) > 0
    st.close()


def test_course_soft_delete_and_restore(tmp_path: Path) -> None:
    st = Storage(tmp_path / "crs.db")
    _, _, uid = register_user(st, "crs_user", "3333")
    assert uid is not None

    sample_bytes = (ROOT / "templates" / "Sample_Course.xlsx").read_bytes()
    prev = parse_and_validate_import(st, uid, sample_bytes, "Sample_Course.xlsx")
    commit_import(st, uid, prev)

    active = list_courses(st, uid)
    assert len(active) == 1
    cid = active[0]["id"]

    soft_delete_course(st, uid, cid)
    assert len(list_courses(st, uid)) == 0
    assert len(list_archived_courses(st, uid)) == 1

    restore_course(st, uid, cid)
    assert len(list_courses(st, uid)) == 1
    st.close()
