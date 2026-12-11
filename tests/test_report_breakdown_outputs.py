"""The payroll report's breakdown, in the three shapes it comes out in: the screen, the PDF and the workbook.

The same employee, one run, two lines with piastres on them: 1,312.50 of overtime and 100.50 of other bonus. Each line
rounds up, so the printed lines come to a pound more than the printed net, and the report has to say so on its
«فرق التقريب» line in all three outputs instead of printing the piastres on the screen and rounding them on paper
(reviewer on 615f2ab8; the owner's rule is 6 Dec 2026: printed amounts carry no piastres).
"""
import unicodedata
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.dependencies import get_current_admin
from app.main import app
from app.models import AdminAccount, Department, Employee, PayrollItem, PayrollRun
from app.report_builder import (PAYROLL_BREAKDOWN_DEFS, ReportSelection, build_custom_pdf, build_custom_workbook,
                                build_report, payroll_has_drafts)

GAP = "فرق التقريب"
NET = "صافي الراتب"
PERIOD = {"report_type": "payroll", "period": "custom", "start_date": "2026-11-01", "end_date": "2026-11-30"}


def _engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        department = Department(name="قسم الاستقبال", active=True)
        db.add(department)
        db.flush()
        employee = Employee(code="MY-0001", full_name="أحمد علي", department_id=department.id, position="استقبال",
                            hire_date=date(2025, 5, 1), status="active", basic_salary=Decimal("6000"),
                            daily_hours=Decimal("8"), nationality="egyptian", national_id="29001010101134")
        db.add(employee)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                         status="approved", created_by="admin")
        db.add(run)
        db.flush()
        # 6,000 + 1,200 + 1,312.50 + 100.50 - 350 - 150 = 8,113 exactly; the lines print 6,000 + 1,200 + 1,313 + 101 - 500.
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
            employee_name_snapshot=employee.full_name, department_name_snapshot=department.name,
            position_snapshot=employee.position, salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
            daily_hours=Decimal("8"), attendance_bonus=Decimal("1200"), overtime_hours=Decimal("3"),
            overtime_amount=Decimal("1312.50"), other_bonus=Decimal("100.50"),
            staff_sanction_amount=Decimal("350"), advance_deduction=Decimal("150"), net_pay=Decimal("8113"),
        ))
    return engine, factory


@pytest.fixture()
def seeded():
    engine, factory = _engine()
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


def _selection():
    return ReportSelection(period_choice="custom", start_date=date(2026, 11, 1), end_date=date(2026, 11, 30))


def _ahmed(result):
    return next(row for group in result.groups for row in group["rows"] if row["emp_code"] == "MY-0001")


def test_the_preview_data_prints_whole_pounds_and_its_lines_read_across_to_the_net(seeded):
    with seeded() as db:
        result = build_report(db, _selection())
    breakdown = _ahmed(result)["breakdown"]
    values = dict((label, value) for label, value, _ in breakdown)
    assert values["الوقت الإضافي"] == Decimal("1313")
    assert values["مكافآت أخرى"] == Decimal("101")
    assert values[GAP] == Decimal("-1")
    assert values[NET] == Decimal("8113")
    printed_lines = sum((-value if deduction else value for label, value, deduction in breakdown if label != NET), Decimal(0))
    assert printed_lines == values[NET]


def test_the_workbook_prints_the_gap_column_and_no_piastres(seeded):
    with seeded() as db:
        data = build_custom_workbook(db, _selection())
    sheet = load_workbook(__import__("io").BytesIO(data), data_only=True)["تفصيل الحساب"]
    header = [cell.value for cell in sheet[1]]
    row = [cell.value for cell in sheet[2]]
    cells = dict(zip(header, row))
    assert cells[GAP] == -1
    assert cells[NET] == 8113
    money = [cells[label] for _, label, _ in PAYROLL_BREAKDOWN_DEFS]
    assert all(value == int(value) for value in money), money


def _pdftotext_usable() -> bool:
    """Whether this machine has a pdftotext that actually runs.

    Absence is the only thing that may skip: on the Windows runner `pdftotext` is on PATH but exits 1 without a version,
    so `which` finds a shim and the test fails on the tool rather than on the report. A real pdftotext that cannot read
    a real PDF still fails the test, which is the point of reading the text layer back.
    """
    import shutil
    import subprocess

    if shutil.which("pdftotext") is None:
        return False
    try:
        probe = subprocess.run(["pdftotext", "-v"], capture_output=True, text=True, check=False)
    except OSError:
        return False
    return "pdftotext version" in (probe.stdout + probe.stderr)


def _pdf_text(data: bytes) -> str:
    """The PDF's own text layer, read back with pdftotext (the same probe the wrapped-cell tests use)."""
    import subprocess
    import tempfile

    if not _pdftotext_usable():
        pytest.skip("pdftotext is not installed (or not runnable) on this machine")
    # The PDF goes to a closed file: NamedTemporaryFile keeps the handle open, and on Windows pdftotext cannot read a
    # file this process still holds open, so the probe failed there and passed on Linux. The text is decoded as UTF-8
    # for the same reason the rest of the harness is: cp1252 is the Windows default and it is not this document.
    import os

    handle, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(handle, "wb") as written:
            written.write(data)
        return subprocess.run(["pdftotext", path, "-"], capture_output=True, text=True,
                              encoding="utf-8", check=True).stdout
    finally:
        os.unlink(path)


def test_the_pdf_prints_whole_pounds_and_the_gap_line_it_draws_reads_across_to_the_net(seeded):
    from app.report_builder import report_paper_content

    with seeded() as db:
        result = build_report(db, _selection())
        data = build_custom_pdf(db, _selection())
    text = _pdf_text(data)
    assert "1,313" in text
    assert "8,113" in text
    assert "1,312.50" not in text
    assert "100.50" not in text
    # The gap row the PDF draws is the paper's component row: -1, so the printed lines read across to 8,113.
    components = dict((label, value) for label, value, _ in report_paper_content(result)["components_by_employee"][
        _ahmed(result)["employee_id"]])
    assert components[GAP] == Decimal("-1")
    assert components[NET] == Decimal("8113")


def test_the_screen_prints_the_gap_line_and_no_piastres(seeded, monkeypatch):
    monkeypatch.setattr("app.main.SessionLocal", seeded)
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(username="breakdown-admin", active=True)
    try:
        with TestClient(app) as client:
            response = client.get("/reports/view", params={**PERIOD, "fields": ["emp_name", "emp_code"]})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert GAP in response.text
    assert "1,313" in response.text
    assert "1,312.50" not in response.text
    assert "100.50" not in response.text


DRAFT_WARNING = {
    "ar": "تنبيه: التقرير يشمل مسودات",
    "en": "Warning: the report includes draft",
    "zh": "提示：报告包含工资单草稿",
}


def _squash(text):
    """Letters only: the PDF writes Arabic in presentation forms and in visual order, so marks and spaces are dropped."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text) if ch.isalpha())


def _pdf_has(text, sentence):
    """Whether the printed page carries the sentence, whatever form its Arabic letters took on the way out."""
    if sentence in text:
        return True
    needle = _squash(sentence)
    return needle in _squash(text) or needle[::-1] in _squash(text)


def _workbook_text(data):
    sheet = load_workbook(__import__("io").BytesIO(data), data_only=True).worksheets[0]
    return [cell.value for row in sheet.iter_rows() for cell in row if isinstance(cell.value, str)]


def test_an_approved_period_with_no_attendance_prints_no_draft_warning(seeded, monkeypatch):
    """The warning appears when the report includes drafts, not on every payroll report (Mo, 7 Dec 2026 11:30).

    Measured 11 Dec 2026: an approved export with no attendance rows at all printed "the figures shown are calculated
    on drafts" above the figures, in all three languages and in every output.
    """
    with seeded() as db:
        assert payroll_has_drafts(db, _selection().start_date, _selection().end_date) is False
        for language in ("ar", "en", "zh"):
            cells = _workbook_text(build_custom_workbook(db, _selection(), language=language))
            assert not any(DRAFT_WARNING[language] in value for value in cells), (language, cells[:6])
            assert not _pdf_has(_pdf_text(build_custom_pdf(db, _selection(), language=language)),
                                DRAFT_WARNING[language]), language
    monkeypatch.setattr("app.main.SessionLocal", seeded)
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(username="draft-admin", active=True)
    try:
        with TestClient(app) as client:
            for language in ("ar", "en", "zh"):
                client.cookies.set("my_hr_language", language)
                response = client.get("/reports/view", params={**PERIOD, "fields": ["emp_name"]})
                assert response.status_code == 200, response.status_code
                assert DRAFT_WARNING[language] not in response.text, language
    finally:
        app.dependency_overrides.clear()


def test_a_period_that_holds_a_draft_run_still_prints_the_warning(seeded, monkeypatch):
    """The other direction, on all three outputs: a draft in the period keeps the sentence in all three languages."""
    december = ReportSelection(period_choice="custom", start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))
    params = {"report_type": "payroll", "period": "custom", "start_date": "2026-12-01", "end_date": "2026-12-31"}
    with seeded() as db:
        db.add(PayrollRun(period_start=date(2026, 12, 1), period_end=date(2026, 12, 31), pay_date=date(2027, 1, 5),
                          status="draft", created_by="admin"))
        db.commit()
        assert payroll_has_drafts(db, december.start_date, december.end_date) is True
        assert payroll_has_drafts(db, _selection().start_date, _selection().end_date) is False, "November stays approved"
        for language in ("ar", "en", "zh"):
            cells = _workbook_text(build_custom_workbook(db, december, language=language))
            assert any(DRAFT_WARNING[language] in value for value in cells), (language, cells[:6])
            assert _pdf_has(_pdf_text(build_custom_pdf(db, december, language=language)),
                            DRAFT_WARNING[language]), language
    monkeypatch.setattr("app.main.SessionLocal", seeded)
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(username="draft-admin", active=True)
    try:
        with TestClient(app) as client:
            for language in ("ar", "en", "zh"):
                client.cookies.set("my_hr_language", language)
                response = client.get("/reports/view", params={**params, "fields": ["emp_name"]})
                assert response.status_code == 200, response.status_code
                assert DRAFT_WARNING[language] in response.text, language
    finally:
        app.dependency_overrides.clear()


def test_the_report_page_opens_with_no_parameters_in_every_language(seeded, monkeypatch):
    """/reports/view with no query at all: the default month, three languages, no crash (11 Dec 2026).

    The draft condition was handed the raw selection, whose dates are None until the period is resolved, so a page
    opened without dates raised inside SQLAlchemy and did not render at all. The i18n gate found it before pytest did.
    """
    monkeypatch.setattr("app.main.SessionLocal", seeded)
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(username="plain-admin", active=True)
    try:
        with TestClient(app) as client:
            for language in ("ar", "en", "zh"):
                client.cookies.set("my_hr_language", language)
                response = client.get("/reports/view")
                assert response.status_code == 200, (language, response.status_code)
                # No drafts in the fixture, so the default month prints no warning either.
                assert DRAFT_WARNING[language] not in response.text, language
    finally:
        app.dependency_overrides.clear()
