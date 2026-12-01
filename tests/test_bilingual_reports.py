"""Bilingual reports: both languages on the same page (titles, headers, labels); data stays single; payroll refused."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.bilingual_reports import PAIRS, build_bilingual, pair_from
from app.db import Base
from app.models import AttendanceDailyRecord, Department, Employee
from app.report_builder import (
    REPORT_TYPE_ATTENDANCE, ReportSelection, _L, _BL, build_custom_pdf, build_custom_workbook,
)
from app.reports import bl_resolve


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        d = Department(name="Kitchen", name_en="Kitchen", name_zh="厨房", active=True)
        s.add(d); s.flush()
        e = Employee(code="MY-1", full_name="سارة علي", full_name_latin="Sara Ali", department_id=d.id, position="Cook",
                     hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("1"), daily_hours=Decimal("8"))
        s.add(e); s.flush()
        s.add(AttendanceDailyRecord(employee_id=e.id, work_date=date(2026, 10, 1), status="approved", worked_minutes=480))
        s.commit()
        yield s


def _sel():
    return ReportSelection(report_type=REPORT_TYPE_ATTENDANCE, start_date=date(2026, 10, 1), end_date=date(2026, 10, 31),
                           period_choice="custom", compare_like_for_like=False)


def test_pair_values():
    assert pair_from("") is None and pair_from(None) is None
    assert pair_from("ar_zh") == ("ar", "zh") and pair_from("en_zh") == ("en", "zh")
    with pytest.raises(ValueError):
        pair_from("fr_de")


def test_label_is_joined_only_inside_a_bilingual_build():
    assert _L("الملخص", "ar") == "الملخص"
    token = _BL.set(("ar", "en"))
    try:
        assert bl_resolve(_L("الملخص", "ar"), " · ") == "الملخص · Summary"
    finally:
        _BL.reset(token)
    assert _L("الملخص", "en") == "Summary"  # outside a bilingual build nothing changes


def test_unmarked_text_is_untouched_and_equal_halves_collapse():
    assert bl_resolve("MY-001") == "MY-001"
    assert bl_resolve("\ue000Front\ue001Front\ue002") == "Front"


@pytest.mark.parametrize("pair", list(PAIRS.values()))
def test_pdf_builds_one_document_for_each_pair(db, pair):
    pdf = build_bilingual(pair, lambda lg: build_custom_pdf(db, _sel(), language=lg), pdf=True)
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 1
    single = build_custom_pdf(db, _sel(), language="ar")
    assert pdf != single


def test_workbook_cells_have_both_languages_and_no_marker_characters(db):
    from io import BytesIO
    from openpyxl import load_workbook
    data = build_bilingual(("ar", "zh"), lambda lg: build_custom_workbook(db, _sel(), language=lg), pdf=False)
    book = load_workbook(BytesIO(data))
    values = [c.value for sheet in book.worksheets for row in sheet.iter_rows() for c in row if isinstance(c.value, str)]
    assert not any("\ue000" in v or "\ue001" in v or "\ue002" in v for v in values)
    assert any("اسم الموظف · 员工姓名" == v for v in values)
    assert all(len(sheet.title) <= 31 for sheet in book.worksheets)
    assert any("Sara Ali" == v for v in values) and not any("سارة" in v for v in values)  # English name only (Mo, 13:46)


from tests.test_payslip import client, factory, login  # noqa: E402,F401

_Q = "start_date=2026-10-01&end_date=2026-10-31&period_choice=custom"


@pytest.mark.parametrize("path", ["/reports/export.pdf", "/reports/export.xlsx"])
def test_routes_refuse_bilingual_for_payroll_and_comprehensive(client, path):
    login(client)
    for kind in ("payroll", "comprehensive"):
        r = client.get(f"{path}?{_Q}&report_type={kind}&bilingual=ar_zh")
        assert r.status_code == 400, (path, kind, r.status_code)
    assert client.get(f"{path}?{_Q}&report_type=attendance&bilingual=xx_yy").status_code == 400


def test_routes_build_bilingual_attendance_pdf_and_xlsx(client):
    login(client)
    pdf = client.get(f"/reports/export.pdf?{_Q}&report_type=attendance&bilingual=ar_en")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    xlsx = client.get(f"/reports/export.xlsx?{_Q}&report_type=attendance&bilingual=en_zh")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
