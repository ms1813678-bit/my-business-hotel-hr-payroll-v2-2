"""Tests for the multi-sheet Excel reporting export."""
from datetime import date, datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from decimal import Decimal

from app.db import Base
from app.dependencies import get_current_admin
from app.main import app
from app.models import AdminAccount
from app.models import (
    AttendanceDailyRecord,
    Department,
    Employee,
    CAIRO_TZ,
    LeaveBalanceTransaction,
    LeaveRecord,
    LeaveType,
    PayrollItem,
    PayrollRun,
)
from app.reports import build_hr_pdf, build_hr_workbook, validate_workbook
from tests.shared_test_db import file_backed_engine


def test_hr_report_contains_all_expected_sheets():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31))
        names = validate_workbook(content)
        assert names == [
            "Employees",
            "Attendance",
            "Leave",
            "Leave balances",
            "Sanctions rewards",
            "Advances",
            "Payroll",
            "Departments",
        ]
        workbook = load_workbook(BytesIO(content), read_only=False, data_only=True)
        try:
            assert workbook["Employees"].freeze_panes == "A5"
            assert workbook["Payroll"].max_row == 4  # title, period, blank, header
            assert workbook["Attendance"].max_row == 4
        finally:
            workbook.close()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_hr_report_can_filter_to_one_employee():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            department = Department(name="Synthetic Filter Department", active=True)
            db.add(department)
            db.flush()
            first = Employee(code="MY-FILTER-0001", full_name="First Report Employee",
                department_id=department.id, position="Reception", hire_date=date(2026, 1, 1),
                status="active", basic_salary=Decimal("7000.00"), daily_hours=Decimal("8"))
            second = Employee(code="MY-FILTER-0002", full_name="Second Report Employee",
                department_id=department.id, position="Reception", hire_date=date(2026, 1, 1),
                status="active", basic_salary=Decimal("8000.00"), daily_hours=Decimal("8"))
            db.add_all([first, second])
            db.commit()
            content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31), employee_id=first.id)
            workbook = load_workbook(BytesIO(content), read_only=False, data_only=True)
            try:
                assert workbook["Employees"].max_row == 5
                assert workbook["Employees"].cell(5, 1).value == "MY-FILTER-0001"
            finally:
                workbook.close()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_hr_report_rejects_reversed_date_range():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            with pytest.raises(ValueError, match="End date"):
                build_hr_workbook(db, date(2026, 11, 1), date(2026, 10, 1))
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()



def test_hr_report_preserves_employee_and_payroll_history():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            department = Department(name="Synthetic Reports Department", active=True)
            db.add(department)
            db.flush()
            employee = Employee(
                code="MY-REPORT-0001",
                full_name="Synthetic Report Employee",
                department_id=department.id,
                position="Receptionist",
                hire_date=date(2026, 1, 1),
                status="active",
                basic_salary=Decimal("8000.00"),
                daily_hours=Decimal("8"),
            )
            leave_type = LeaveType(
                code="annual",
                name_ar="سنوية",
                name_en="Annual",
                is_paid=True,
                tracks_balance=True,
                active=True,
            )
            db.add_all([employee, leave_type])
            db.flush()
            db.add(AttendanceDailyRecord(schedule_source="schedule", 
                employee_id=employee.id,
                work_date=date(2026, 10, 5),
                status="approved",
                worked_minutes=480,
            ))
            db.add(LeaveRecord(
                employee_id=employee.id,
                leave_type_id=leave_type.id,
                start_date=date(2026, 10, 10),
                end_date=date(2026, 10, 11),
                calendar_days=2,
                charged_days=Decimal("2.00"),
                reason="Synthetic annual leave",
                status="confirmed",
                created_by="test-admin",
            ))
            run = PayrollRun(
                period_start=date(2026, 10, 1),
                period_end=date(2026, 10, 31),
                pay_date=date(2026, 11, 5),
                status="closed",
                created_by="test-admin",
            )
            db.add(run)
            db.flush()
            db.add(PayrollItem(
                payroll_run_id=run.id,
                employee_id=employee.id,
                employee_code_snapshot="MY-REPORT-0001",
                employee_name_snapshot="Name at payroll time",
                department_name_snapshot="Department at payroll time",
                position_snapshot="Position at payroll time",
                salary_basis=Decimal("8000.00"),
                base_salary=Decimal("8000.00"),
                daily_hours=Decimal("8"),
                net_pay=Decimal("8000.00"),
            ))
            db.commit()

            content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31))
            workbook = load_workbook(BytesIO(content), read_only=False, data_only=True)
            try:
                assert workbook["Employees"].cell(5, 1).value == "MY-REPORT-0001"  # data starts under the header row
                assert workbook["Attendance"].cell(5, 2).value == "MY-REPORT-0001"
                # The English workbook prints the English leave type: Mo's rule is that each language's page is pure
                # in its own language (7 Dec 2026, pack finding 4: the Arabic "تقرير الإجازات" titles and this
                # Arabic leave type in an EN export). The old pin expected Arabic inside an EN workbook.
                assert workbook["Leave"].cell(5, 3).value == "Annual"
                assert workbook["Payroll"].cell(5, 5).value == "MY-REPORT-0001"
                assert workbook["Payroll"].cell(5, 6).value == "Name at payroll time"
            finally:
                workbook.close()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()



def test_leave_balance_transaction_codes_are_translated_in_every_language():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            department = Department(name="Synthetic Ledger Department", active=True)
            db.add(department)
            db.flush()
            employee = Employee(code="MY-LEDGER-0001", full_name="Synthetic Ledger Employee",
                department_id=department.id, position="Receptionist", hire_date=date(2026, 1, 1),
                status="active", basic_salary=Decimal("7000.00"), daily_hours=Decimal("8"))
            leave_type = LeaveType(code="annual", name_ar="سنوية", name_en="Annual", is_paid=True,
                                   tracks_balance=True, active=True)
            db.add_all([employee, leave_type])
            db.flush()
            for code in ("opening", "adjustment", "leave_use", "leave_reversal"):
                db.add(LeaveBalanceTransaction(employee_id=employee.id, leave_type_id=leave_type.id,
                                               transaction_type=code, days_delta=Decimal("1.00"),
                                               reason="Synthetic movement", created_by="test-admin",
                                               created_at=datetime(2026, 10, 5, 9, 0, tzinfo=CAIRO_TZ)))
            db.commit()
            shown = {}
            for language in ("ar", "en", "zh"):
                content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31), language=language)
                workbook = load_workbook(BytesIO(content))
                sheet = workbook["Leave balances" if language == "en" else workbook.sheetnames[3]]
                headers = [cell.value for cell in sheet[4]]
                column = headers.index({"ar": "الحركة", "en": "Transaction", "zh": "交易"}[language])
                shown[language] = sorted({row[column].value for row in sheet.iter_rows(min_row=5)})
            assert shown["en"] == ["Adjustment", "Leave reversal", "Leave used", "Opening balance"]
            assert shown["ar"] == sorted(["رصيد افتتاحي", "تسوية", "خصم إجازة", "إرجاع إجازة"])
            assert shown["zh"] == sorted(["期初余额", "调整", "休假扣减", "休假冲回"])
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()



def test_hr_pdf_export_creates_a_valid_pdf_document():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            content = build_hr_pdf(db, date(2026, 10, 1), date(2026, 10, 31))
        assert content.startswith(b"%PDF-")
        assert len(content) > 1000
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()



def test_dashboard_displays_live_hr_workflow_metrics(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_reports.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_admin():
        return AdminAccount(username="dashboard-admin", active=True, role="system_admin")

    app.dependency_overrides[get_current_admin] = override_admin
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as client:
            response = client.get("/")
        assert response.status_code == 200
        assert "الموظفون النشطون" in response.text
        assert "مسيرات رواتب مفتوحة" in response.text
        assert "0" in response.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()



def _report_route_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        department = Department(name="Synthetic Route Reports", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(
            code="MY-ROUTE-0001", full_name="Route Report Employee",
            department_id=department.id, position="Reception",
            hire_date=date(2026, 1, 1), status="active",
            basic_salary=Decimal("7000"), daily_hours=Decimal("8"),
        ))
        db.add(Employee(
            code="MY-ROUTE-0002", full_name="Other Route Employee",
            department_id=department.id, position="Reception",
            hire_date=date(2026, 1, 1), status="active",
            basic_salary=Decimal("7200"), daily_hours=Decimal("8"),
        ))
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(
        username="report-test-admin", active=True, role="system_admin"
    )
    monkeypatch.setattr("app.main.SessionLocal", factory)
    return engine


def test_reports_page_passes_employee_list_to_template(monkeypatch):
    engine = _report_route_client(monkeypatch)
    try:
        with TestClient(app) as client:
            response = client.get("/reports")
        assert response.status_code == 200
        assert "MY-ROUTE-0001" in response.text
        assert "Route Report Employee" in response.text
        assert "Other Route Employee" in response.text
        assert 'name="employee_id"' in response.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_excel_and_pdf_exports_are_saved_locally_without_overwriting(monkeypatch, tmp_path):
    engine = _report_route_client(monkeypatch)
    monkeypatch.setattr("app.main.REPORTS_DIR", tmp_path / "reports")
    params = {"start_date": "2026-10-01", "end_date": "2026-10-31", "employee_id": "1"}
    try:
        with TestClient(app) as client:
            # English UI language: legacy export sheet names stay English.
            client.cookies.set("my_hr_language", "en")
            excel = client.get("/reports/export.xlsx", params=params)
            pdf = client.get("/reports/export.pdf", params=params)
        assert excel.status_code == 200
        assert pdf.status_code == 200
        assert excel.content.startswith(b"PK")
        workbook = load_workbook(BytesIO(excel.content), read_only=True, data_only=True)
        try:
            assert workbook["Employees"].max_row == 5  # title block, header, then the one employee
            assert workbook["Employees"].cell(5, 1).value == "MY-ROUTE-0001"
        finally:
            workbook.close()
        assert pdf.content.startswith(b"%PDF-")
        saved = sorted((tmp_path / "reports").iterdir())
        assert len(saved) == 2
        assert {item.suffix for item in saved} == {".xlsx", ".pdf"}
        assert all(item.stat().st_size > 0 for item in saved)
        assert len({item.name for item in saved}) == 2
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_local_report_save_failure_returns_clear_service_error(monkeypatch, tmp_path):
    engine = _report_route_client(monkeypatch)
    reports_path = tmp_path / "not-a-directory"
    reports_path.write_text("block directory creation", encoding="utf-8")
    monkeypatch.setattr("app.main.REPORTS_DIR", reports_path)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/reports/export.xlsx",
                params={"start_date": "2026-10-01", "end_date": "2026-10-31"},
            )
        assert response.status_code == 503
        assert "تعذر حفظ نسخة التقرير محليًا" in response.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_excel_datetime_writes_cairo_wall_time_not_utc():
    from datetime import datetime, timezone

    from app.reports import _excel_datetime

    value = datetime(2026, 10, 31, 22, 30, tzinfo=timezone.utc)
    written = _excel_datetime(value)
    assert written.tzinfo is None
    assert written == datetime(2026, 11, 1, 0, 30)  # Cairo is UTC+2 in November
    assert written != value.replace(tzinfo=None)  # the raw UTC wall time is the old wrong value
    assert _excel_datetime(datetime(2026, 10, 31, 9, 0)) == datetime(2026, 10, 31, 9, 0)  # naive kept



def test_all_modules_workbook_builds_a_partial_period_and_states_the_payroll_month():
    """Mo, 6 Dec 2026 22:18 (answer to item 4): any file is built for the chosen period with all of
    its calculations correct. The payroll sheet keeps the whole payroll month's figures and states that month's
    own period beside the month, so a partial request never prints a whole month under a partial header. The
    payroll report itself still refuses a partial month (tests/test_report_builder.py)."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            department = Department(name="Synthetic Partial Department", active=True)
            db.add(department)
            db.flush()
            employee = Employee(code="MY-PARTIAL-0001", full_name="Partial Period Employee",
                department_id=department.id, position="Reception", hire_date=date(2026, 1, 1),
                status="active", basic_salary=Decimal("8000.00"), daily_hours=Decimal("8"))
            db.add(employee)
            db.flush()
            db.add_all([
                AttendanceDailyRecord(schedule_source="schedule", employee_id=employee.id, work_date=date(2026, 10, 5),
                                      status="approved", worked_minutes=480),
                AttendanceDailyRecord(schedule_source="schedule", employee_id=employee.id, work_date=date(2026, 10, 15),
                                      status="approved", worked_minutes=480),
            ])
            run = PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
                             pay_date=date(2026, 11, 5), status="closed", created_by="test-admin")
            db.add(run)
            db.flush()
            db.add(PayrollItem(
                payroll_run_id=run.id, employee_id=employee.id,
                employee_code_snapshot=employee.code, employee_name_snapshot=employee.full_name,
                department_name_snapshot=department.name, position_snapshot=employee.position,
                salary_basis=Decimal("8000.00"), base_salary=Decimal("8000.00"),
                attendance_bonus=Decimal("500.00"), daily_hours=Decimal("8"),
                net_pay=Decimal("8500.00"),
            ))
            db.commit()

            start, end = date(2026, 10, 10), date(2026, 10, 20)
            content = build_hr_workbook(db, start, end)
            workbook = load_workbook(BytesIO(content), read_only=False, data_only=True)
            try:
                payroll = workbook["Payroll"]
                # the payroll month, whole (openpyxl reads a date cell back as a datetime)
                assert payroll.cell(5, 1).value.date() == date(2026, 10, 1)
                # its own period, beside the month, in the workbook's language (English by default)
                assert payroll.cell(5, 2).value == "01/10/2026 to 31/10/2026"
                assert payroll.cell(5, 5).value == employee.code
                assert float(payroll.cell(5, 7).value) == 8000.0  # Basic, the whole month's figure
                assert float(payroll.cell(5, 8).value) == 8000.0  # Base after proration
                assert float(payroll.cell(5, 26).value) == 8500.0  # Net pay, the whole month's figure
                attendance = workbook["Attendance"]
                dates = [attendance.cell(row, 1).value.date() for row in range(5, attendance.max_row + 1)]
                assert dates == [date(2026, 10, 15)]  # attendance still cuts to the chosen days
            finally:
                workbook.close()
            assert build_hr_pdf(db, start, end).startswith(b"%PDF")
            # Whole months still run, single month and several.
            assert validate_workbook(build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31)))
            assert validate_workbook(build_hr_workbook(db, date(2026, 10, 1), date(2026, 12, 31)))
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_build_document_turns_a_layout_refusal_into_the_approved_refusal():
    """reportlab's LayoutError must not reach the clerk as a server error (7 Dec 2026)."""
    from reportlab.platypus.doctemplate import LayoutError

    from app.reports import LAYOUT_REFUSED, build_document

    class Doc:
        def build(self, story, **kwargs):
            raise LayoutError("a cell taller than the page")

    assert LAYOUT_REFUSED == "تعذر إكمال العملية."
    with pytest.raises(ValueError, match="تعذر إكمال العملية"):
        build_document(Doc(), [])


def test_pdf_layout_refusal_is_a_clear_400_not_a_server_error(monkeypatch):
    """The PDF route answers with the approved refusal when reportlab cannot lay the report out."""
    from reportlab.platypus.doctemplate import BaseDocTemplate, LayoutError

    engine = _report_route_client(monkeypatch)

    def refuse(self, *args, **kwargs):
        raise LayoutError("a cell taller than the page")

    monkeypatch.setattr(BaseDocTemplate, "build", refuse)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/reports/export.pdf",
                params={"start_date": "2026-10-01", "end_date": "2026-10-31"},
            )
        assert response.status_code == 400
        assert "تعذر إكمال العملية." in response.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_a_count_prints_plain_and_money_keeps_its_separator():
    """REP-2 (reviewer, 9 Dec 2026): the separator was applied to numbers that are not money. A real render of the
    attendance page with worked_minutes 1235 printed "Worked minutes 1,235" beside Basic 6,000, so a count read as an
    amount. The count prints plain now, and money keeps the separator it always had."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    from app.report_builder import _fmt_count, _fmt_number

    assert _fmt_count(1235) == "1235"
    assert _fmt_count(Decimal("1235.00")) == "1235"
    assert _fmt_number(6000) == "6,000"
    assert _fmt_number(Decimal("6000.00")) == "6,000"
    if shutil.which("pdftotext") is None:  # pragma: no cover - the tool is in the image the suite runs in
        pytest.skip("pdftotext is not installed")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            department = Department(name="Synthetic REP-2 Department", active=True)
            db.add(department)
            db.flush()
            employee = Employee(
                code="MY-REP2-0001",
                full_name="Synthetic REP2 Employee",
                department_id=department.id,
                position="Receptionist",
                hire_date=date(2026, 1, 1),
                status="active",
                basic_salary=Decimal("6000.00"),
                daily_hours=Decimal("8"),
            )
            db.add(employee)
            db.flush()
            db.add(AttendanceDailyRecord(schedule_source="schedule", 
                employee_id=employee.id,
                work_date=date(2026, 10, 5),
                status="approved",
                worked_minutes=1235,
            ))
            db.commit()
            content = build_hr_pdf(db, date(2026, 10, 1), date(2026, 10, 31), language="en")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "report.pdf"
        path.write_bytes(content)
        text = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    assert "1235" in text
    assert "1,235" not in text

def test_the_leave_sheet_says_which_month_a_retroactive_entry_was_about():
    """A moved entry prints the month it was really about beside its new dates, and an ordinary entry prints nothing."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            department = Department(name="Synthetic")
            db.add(department)
            db.flush()
            employee = Employee(code="RPT-1", full_name="Synthetic One", department_id=department.id,
                                position="Testing", hire_date=date(2020, 1, 1), status="active",
                                basic_salary=Decimal("100"), daily_hours=Decimal("8"))
            kind = LeaveType(code="annual", name_ar="سنوية", name_en="Annual", active=True)
            db.add_all([employee, kind])
            db.flush()
            db.add_all([
                LeaveRecord(employee_id=employee.id, leave_type_id=kind.id, start_date=date(2026, 10, 10),
                            end_date=date(2026, 10, 12), calendar_days=3, charged_days=Decimal("3"),
                            reason="Moved", status="draft", created_by="hr",
                            retroactive_for_month=date(2026, 9, 1)),
                LeaveRecord(employee_id=employee.id, leave_type_id=kind.id, start_date=date(2026, 10, 20),
                            end_date=date(2026, 10, 20), calendar_days=1, charged_days=Decimal("1"),
                            reason="Ordinary", status="draft", created_by="hr"),
            ])
            db.commit()
            content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31))
            arabic_content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31), language="ar")
            chinese_content = build_hr_workbook(db, date(2026, 10, 1), date(2026, 10, 31), language="zh")
        # The same wording the leave screen prints, in each report's own language.
        for payload, header in ((arabic_content, "بأثر رجعي عن شهر"), (chinese_content, "追溯至月份")):
            other = load_workbook(BytesIO(payload))
            found = any(header in [cell.value for cell in row]
                        for worksheet in other.worksheets for row in worksheet.iter_rows(max_row=5))
            assert found, header
        workbook = load_workbook(BytesIO(content))
        sheet = workbook["Leave"]
        header_row = next(row for row in range(1, 6)
                          if "Employee code" in [cell.value for cell in sheet[row]])
        headers = [cell.value for cell in sheet[header_row]]
        assert "Retroactive for month" in headers, headers
        column = headers.index("Retroactive for month") + 1
        by_reason = {sheet.cell(row, headers.index("Reason") + 1).value: sheet.cell(row, column).value
                     for row in range(header_row + 1, sheet.max_row + 1)}
        assert by_reason["Moved"] == "2026-09", by_reason
        assert by_reason["Ordinary"] in (None, ""), by_reason
    finally:
        engine.dispose()

def test_every_report_header_reads_in_the_three_languages():
    """A header written in English showed up inside an Arabic and a Chinese report because nothing checked it. Every
    column title the export writes must be in the label map, with its Arabic and Chinese wording (16 Dec 2026)."""
    import ast
    from pathlib import Path as _Path

    from app.reports import _LEGACY_LABELS

    source = _Path('app/reports.py').read_text(encoding='utf-8')
    headers, titles = set(), set()
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'sheet'):
            continue
        if len(node.args) >= 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            titles.add(node.args[0].value)
        if len(node.args) >= 2:
            for element in ast.walk(node.args[1]):
                if isinstance(element, ast.Constant) and isinstance(element.value, str) and element.value:
                    headers.add(element.value)
    assert headers and titles, 'the scan found no sheet() calls, so it proves nothing'
    missing = sorted(text for text in headers | titles if text not in _LEGACY_LABELS)
    assert not missing, f'report labels with no Arabic and Chinese wording: {missing}'
    thin = sorted(text for text in headers | titles
                  if not all(isinstance(part, str) and part.strip() for part in _LEGACY_LABELS[text]))
    assert not thin, f'report labels with an empty translation: {thin}'
