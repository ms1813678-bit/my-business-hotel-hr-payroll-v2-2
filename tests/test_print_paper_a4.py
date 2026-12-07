"""Batch 47 H: a hotel prints A4. Every PDF and every Excel export asks for A4, landscape where the width needs it."""
import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.print_layout import _fit_to_one_page_wide

A4_SHORT = 595.3  # A4 in points, rounded as the PDF writes it
A4_LONG = 841.9


def _media_box(pdf):
    match = re.search(rb"/MediaBox \[ ([^]]+) \]", pdf)
    assert match, "the PDF carries no MediaBox"
    return [round(float(value), 1) for value in match.group(1).split()]


def _assert_a4(pdf, landscape):
    box = _media_box(pdf)
    assert box[2:] == ([A4_LONG, A4_SHORT] if landscape else [A4_SHORT, A4_LONG]), box


def test_fit_to_one_page_sets_a4_in_both_orientations():
    sheet = Workbook().active
    _fit_to_one_page_wide(sheet, "1:4")
    assert int(sheet.page_setup.paperSize) == int(sheet.PAPERSIZE_A4) == 9
    assert sheet.page_setup.orientation == "landscape"
    portrait = Workbook().active
    _fit_to_one_page_wide(portrait, "1:4", orientation="portrait")
    assert int(portrait.page_setup.paperSize) == 9
    assert portrait.page_setup.orientation == "portrait"


@pytest.fixture()
def payroll():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False, autocommit=False)() as db:
        department = Department(name="الاستقبال", active=True)
        db.add(department)
        db.flush()
        employee = Employee(
            code="MY-0001", full_name="موظف تجريبي", department_id=department.id,
            position="موظف استقبال", hire_date=date(2026, 1, 1),
            basic_salary=Decimal("6000.00"), daily_hours=Decimal("8.00"), status="active",
        )
        db.add(employee)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                         pay_date=date(2026, 12, 1), status="approved", created_by="print-test")
        db.add(run)
        db.flush()
        item = PayrollItem(
            payroll_run_id=run.id, employee_id=employee.id,
            employee_code_snapshot="MY-0001", employee_name_snapshot="موظف تجريبي",
            department_name_snapshot="الاستقبال", position_snapshot="موظف استقبال",
            salary_basis=Decimal("6000.00"), base_salary=Decimal("6000.00"), daily_hours=Decimal("8.00"),
            attendance_bonus=Decimal("300.00"), overtime_hours=Decimal("4.00"), overtime_amount=Decimal("100.00"),
            absence_days=Decimal("1.00"), absence_deduction=Decimal("200.00"),
            insurance_share=Decimal("150.00"), net_pay=Decimal("6050.00"),
        )
        db.add(item)
        db.commit()
        yield db, run, item


def test_the_payslip_is_a4_portrait(payroll):
    from app.payslip import build_payslip_pdf
    db, run, item = payroll
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                            datetime.now(timezone.utc), language="ar")
    _assert_a4(pdf, landscape=False)


def test_the_payroll_register_is_a4_landscape(payroll):
    from app.payroll_register import build_payroll_register_pdf
    db, run, _item = payroll
    pdf = build_payroll_register_pdf(db, run, datetime.now(timezone.utc), language="ar")
    _assert_a4(pdf, landscape=True)


def test_the_custom_report_is_a4_landscape(payroll):
    from app.report_builder import ReportSelection, build_custom_pdf
    db, _run, _item = payroll
    pdf = build_custom_pdf(db, ReportSelection(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30)),
                           language="ar")
    _assert_a4(pdf, landscape=True)


def test_the_monthly_report_is_a4_landscape(payroll):
    from app.report_builder import build_monthly_pdf
    db, _run, _item = payroll
    pdf = build_monthly_pdf(db, date(2026, 11, 1), {1, 2}, language="ar")
    _assert_a4(pdf, landscape=True)


def test_the_hr_report_is_a4_landscape(payroll):
    from app.reports import build_hr_pdf
    db, _run, _item = payroll
    pdf = build_hr_pdf(db, date(2026, 11, 1), date(2026, 11, 30), language="ar")
    _assert_a4(pdf, landscape=True)
