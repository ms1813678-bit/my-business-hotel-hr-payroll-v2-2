"""Attendance months page lists the records that block month close; EN/ZH renders stay pure (synthetic data)."""
import re
from datetime import date, datetime
from decimal import Decimal

import pytest

from tests.test_routes_security import client, login  # noqa: F401

ARABIC = re.compile("[\u0600-\u06ff]")


def _seed(client):
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, Employee
    with SessionLocal.begin() as db:
        employee = Employee(code="ATT-BLOCK-1", full_name="موظف حجب", full_name_latin="Blocking Latin",
            department_id=client.test_department_id, position="Test", hire_date=date(2024, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(employee)
        db.flush()
        batches = []
        for kind, sha in (("program_report", "5" * 64), ("fingerprint", "6" * 64)):
            batches.append(AttendanceImportBatch(source_type=kind, period_start=date(2026, 11, 1),
                period_end=date(2026, 11, 1), original_filename=kind + ".xlsx", file_sha256=sha,
                uploaded_by="integration-admin", status="parsed", row_count=0, issue_count=0))
        db.add_all(batches)
        db.flush()
        db.add(AttendanceMonth(period_start=date(2026, 11, 1), period_end=date(2026, 11, 1),
            program_import_batch_id=batches[0].id, fingerprint_import_batch_id=batches[1].id,
            status="under_review", created_by="integration-admin"))
        db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=employee.id, work_date=date(2026, 11, 1),
            program_import_batch_id=batches[0].id, fingerprint_import_batch_id=batches[1].id,
            status="needs_review", review_notes="dst_wall_clock_duration_uncertain"))


def _block(html):
    start = html.index("<ul>", html.index("<strong>"))
    return html[html.rindex("<p><strong>", 0, start):html.index("</ul>", start)]


@pytest.mark.parametrize("lang,title,dst,name", [
    ("en", "Records blocking the month close", "Daylight-saving clock change", "Blocking Latin"),
    ("zh", "阻止关闭月份的记录", "夏令时切换", "Blocking Latin"),
])
def test_blocking_records_are_pure_in_en_and_zh(client, lang, title, dst, name):
    _seed(client)
    assert login(client).status_code == 303
    client.cookies.set("my_hr_language", lang)
    html = client.get("/attendance/months").text
    block = _block(html)
    assert title in block and dst in block and name in block and "ATT-BLOCK-1" in block
    assert not ARABIC.search(block), block


def test_blocking_records_in_arabic(client):
    _seed(client)
    assert login(client).status_code == 303
    html = client.get("/attendance/months").text
    block = _block(html)
    assert "سجلات تمنع إغلاق الشهر" in block and "موظف حجب" in block and "ساعة تغيير التوقيت الصيفي" in block


def test_excel_only_employee_is_not_listed_as_a_blocker(client):
    from app.main import SessionLocal
    from app.models import AttendanceExcelOnly, Employee
    from sqlalchemy import select
    _seed(client)
    assert login(client).status_code == 303
    assert "ATT-BLOCK-1" in client.get("/attendance/months").text
    with SessionLocal.begin() as db:
        eid = db.scalar(select(Employee.id).where(Employee.code == "ATT-BLOCK-1"))
        db.add(AttendanceExcelOnly(employee_id=eid, set_by="hr"))
    html = client.get("/attendance/months").text
    assert "ATT-BLOCK-1" not in html and "سجلات تمنع إغلاق الشهر" not in html
