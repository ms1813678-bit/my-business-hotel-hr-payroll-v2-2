"""Batch 47 K to O: names, department headers, the hotel name spelling, dates and numbers in the printed reports."""
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.report_builder import ReportSelection, build_custom_pdf, build_custom_workbook
from tests.test_salary_change_closed_month import client  # noqa: F401  (the admin client and its database factory)

ARABIC_NAME = "أحمد محمد علي"
LATIN_NAME = "Ahmed Mohamed Ali"


@pytest.fixture()
def payroll():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False, autocommit=False)() as db:
        department = Department(name="الصيانة", name_en="Maintenance", active=True)
        db.add(department)
        db.flush()
        employee = Employee(
            code="MY-0001", full_name=ARABIC_NAME, full_name_latin=LATIN_NAME,
            department_id=department.id, position="فني صيانة", position_en="Maintenance Technician",
            position_zh="维修技术员", hire_date=date(2024, 3, 1),
            basic_salary=Decimal("6000.00"), daily_hours=Decimal("8.00"), status="active",
        )
        db.add(employee)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                         pay_date=date(2026, 12, 1), status="approved", created_by="batch47")
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=employee.id,
            employee_code_snapshot="MY-0001", employee_name_snapshot=ARABIC_NAME,
            employee_name_latin_snapshot=LATIN_NAME,
            department_name_snapshot="الصيانة", department_name_en_snapshot="Maintenance",
            position_snapshot="فني صيانة", position_en_snapshot="Maintenance Technician",
            salary_basis=Decimal("6000.00"), base_salary=Decimal("6000.00"), daily_hours=Decimal("8.00"),
            attendance_bonus=Decimal("300.00"), absence_days=Decimal("1.00"),
            absence_deduction=Decimal("200.00"), insurance_share=Decimal("150.00"),
            net_pay=Decimal("5950.00"),
        ))
        db.commit()
        yield db


def _selection(**overrides):
    selection = ReportSelection(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30))
    for key, value in overrides.items():
        setattr(selection, key, value)
    return selection


def _rows(db, selection, language):
    """The row values the report builder produces, before any PDF or workbook formatting."""
    from app.report_builder import build_report
    return build_report(db, selection, language=language)


def _cell_values(xlsx, row_marker):
    book = load_workbook(BytesIO(xlsx))
    sheet = book.worksheets[0]
    for row in sheet.iter_rows(values_only=True):
        if row and row[0] == row_marker:
            return row
    return None


def test_an_english_report_prints_the_latin_name(payroll):
    """Item K: the EN report printed the Arabic name while the payslip printed the Latin one."""
    result = _rows(payroll, _selection(), "en")
    names = [row["emp_name"] for group in result.groups for row in group["rows"]]
    assert names == [LATIN_NAME]


def test_an_arabic_report_keeps_the_arabic_name(payroll):
    result = _rows(payroll, _selection(), "ar")
    names = [row["emp_name"] for group in result.groups for row in group["rows"]]
    assert names == [ARABIC_NAME]


def test_a_bilingual_report_still_prints_the_latin_name_only(payroll):
    """The bilingual behaviour is unchanged (Main, 7 Dec 2026)."""
    from app.bilingual_reports import build_bilingual

    def builder(language):
        result = _rows(payroll, _selection(), language)
        return result.groups[0]["rows"][0]["emp_name"]

    assert build_bilingual(("ar", "zh"), builder, pdf=True) == LATIN_NAME


def test_the_department_group_header_matches_the_department_column(payroll):
    """Item M: the header stayed Arabic while the column beside it was translated."""
    result = _rows(payroll, _selection(), "en")
    assert [group["department"] for group in result.groups] == ["Maintenance"]
    assert result.groups[0]["rows"][0]["emp_department"] == "Maintenance"


def test_the_hotel_name_is_spelled_one_way_in_every_document():
    """Item N: 'M.Y. BUSINESS HOTEL' on the job application and three workbooks, 'M.Y. Business Hotel' everywhere else."""
    printers = ["forms_job_application.py", "schedule_workbook.py", "security_month_workbook.py",
                "department_workbook.py"]
    offenders = sorted(name for name in printers
                       if "M.Y. BUSINESS HOTEL" in (Path("app") / name).read_text(encoding="utf-8"))
    assert offenders == []
    from app.forms_job_application import BRAND
    assert BRAND == "M.Y. Business Hotel"


def test_the_hire_date_prints_as_dd_mm_yyyy(payroll):
    """Item O: the custom reports printed 2024-03-01 while the register and payslip print dd/mm/yyyy."""
    result = _rows(payroll, _selection(fields={"emp_name", "emp_hire_date"}), "en")
    assert result.groups[0]["rows"][0]["emp_hire_date"] == "01/03/2024"


def test_the_custom_workbook_carries_the_same_date_and_number_formats(payroll):
    xlsx = build_custom_workbook(payroll, _selection(fields={"emp_name", "emp_hire_date", "pay_basic"}), language="en")
    row = _cell_values(xlsx, LATIN_NAME)
    assert row is not None
    assert "01/03/2024" in row
    book = load_workbook(BytesIO(xlsx))
    sheet = book.worksheets[0]
    money = [cell for row_cells in sheet.iter_rows() for cell in row_cells
             if cell.value == 6000]
    # Item D (Main, 7 Dec 2026, 12:10 PM) supersedes batch 48 item T: the custom workbook printed 7,000.00 while
    # the PDF prints 7,000, so a money column now carries the approved whole-pound format, not two decimals.
    assert money and all(cell.number_format == "#,##0" for cell in money)


def test_the_pdf_number_formatter_keeps_thousands_separators_and_whole_hours():
    """Item O: the PDF path formats through _fmt_number; the workbook now matches it."""
    from app.report_builder import _fmt_number
    assert _fmt_number(Decimal("6000.00")) == "6,000"
    assert _fmt_number(Decimal("8.00")) == "8"
    assert _fmt_number(Decimal("45.50")) == "45.50"


def test_creating_an_employee_stores_the_typed_english_and_chinese_titles(client):
    """Item L: the create form accepted position_en and position_zh, then stored the Arabic title in both."""
    import re

    from app.models import Department, Employee

    def create(client):
        from app.models import EmployeeCodeCounter
        with client.factory() as db:
            department_id = db.query(Department).first().id
            if db.get(EmployeeCodeCounter, 1) is None:
                db.add(EmployeeCodeCounter(id=1, last_number=0))
                db.commit()
        page = client.get("/employees")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = client.post("/employees", follow_redirects=False, data={
            "csrf_token": token,
            "submission_key": "batch47-item-l-0000000000000000000001",
            "full_name": "سامي محمود عبد الله",
            "full_name_latin": "Sami Mahmoud Abdallah",
            "department_id": str(department_id),
            "position": "Maintenance Technician",
            "position_en": "Maintenance Technician",
            "position_zh": "维修技术员",
            "hire_date": "2026-01-01",
            "basic_salary": "6000",
            "daily_hours": "8",
        })
        assert response.status_code in (200, 303), response.text[:400]
        with client.factory() as db:
            return db.query(Employee).filter(Employee.full_name == "سامي محمود عبد الله").one()

    employee = create(client)
    assert employee.position_en == "Maintenance Technician"
    assert employee.position_zh == "维修技术员"


def test_the_amount_column_prints_whole_pounds_like_its_total():
    """REPORT-3 (reviewer, 9 Dec 2026): the advances and staff-action 'amount' column was not in MONEY_FIELDS, so its
    cells printed piastres while the total printed whole pounds - 333.34 + 333.33 + 333.33 printed 1,000.00 against a
    total of 999. The column rounds on its own now and the total is the sum of those printed lines."""
    from decimal import Decimal as D

    from app.print_amounts import fmt_pounds, printed_total
    from app.report_builder import MONEY_FIELDS

    assert "amount" in MONEY_FIELDS
    lines = [D("333.34"), D("333.33"), D("333.33")]
    printed = [fmt_pounds(value) for value in lines]
    assert printed == ["333", "333", "333"], printed
    assert fmt_pounds(printed_total(lines)) == "999"
    assert sum(int(text) for text in printed) == int(fmt_pounds(printed_total(lines)))


def test_the_detail_sheet_holds_the_whole_pounds_it_prints(payroll):
    """REPORT-4 (reviewer, 9 Dec 2026): the detail sheet wrote the exact piastre figures and formatted the columns
    #,##0, so a cell displayed 6,000 while holding 5,999.60. Summing that column in Excel disagreed with the figures
    the sheet printed. Each line is now the printed whole pound, the same rule every other money cell follows."""
    from io import BytesIO

    from openpyxl import load_workbook
    from sqlalchemy import select

    from app.models import PayrollItem
    from app.report_builder import build_custom_workbook

    item = payroll.scalar(select(PayrollItem))
    item.base_salary = Decimal("5999.60")
    payroll.commit()
    workbook = load_workbook(BytesIO(build_custom_workbook(payroll, _selection(), language="ar")))
    sheet = workbook["تفصيل الحساب"]
    header = [cell.value for cell in sheet[1]]
    column = header.index("الأساسي بعد التناسب")
    body = next(row for row in sheet.iter_rows(min_row=2) if row[column].value is not None)
    assert body[column].value == 6000, body[column].value        # the printed figure, not 5,999.60 behind a #,##0 display
    assert body[column].number_format == "#,##0"
