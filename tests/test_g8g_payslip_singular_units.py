"""Patch G: payslip overtime/absence lines read '(1 hour)' and '(1 day)' in
English, not '(1 hours)'/'(1 days)'. Same derived-singular pattern as patch
D. Arabic and Chinese forms do not inflect and stay unchanged. Asserted on
extracted PDF text (space-normalized: the probe drops spaces at cell-run
boundaries).
"""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.payslip import build_payslip_pdf
from tests.pdf_text_probe import text_by_font


def _payslip_pdf(language, overtime_hours, absence_days):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8G قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8G-0001", full_name="موظف اختبار المفرد G8G",
            department_id=dept.id, position="موظف", hire_date=date(2025, 1, 1),
            status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 5), status="approved", created_by="g8g",
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=emp.id,
            employee_name_snapshot=emp.full_name, employee_code_snapshot=emp.code,
            department_name_snapshot=dept.name, position_snapshot="موظف",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
            daily_hours=Decimal("8"),
            overtime_hours=Decimal(overtime_hours), overtime_amount=Decimal("100"),
            absence_days=Decimal(absence_days), absence_deduction=Decimal("200"),
            # The stored net has to be the sum of the sheet's own lines: basic 6,000 + overtime 100 - absence 200.
            # It read 6,000 with lines totalling 5,900, which the payslip now refuses to print (Main, 10 Dec 2026).
            net_pay=Decimal("5900"),
        ))
    try:
        with factory() as db:
            run = db.scalar(select(PayrollRun))
            item = db.scalar(select(PayrollItem))
            pdf = build_payslip_pdf(
                run, item, (Decimal("0"), item.net_pay, "unpaid"),
                datetime.now(timezone.utc), language=language,
            )
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    return pdf


def _text(pdf):
    return " ".join("".join(text_by_font(pdf).values()).split())


def _compact(text):
    """The probe drops the space between a number and the word after it, so the unit checks ignore spacing."""
    return text.replace(" ", "")


def test_english_singular_hour_and_day():
    text = _text(_payslip_pdf("en", "1.00", "1.00"))
    assert "(1hour)" in _compact(text)
    assert "(1day)" in _compact(text)
    assert "1hours" not in _compact(text)
    assert "1days" not in _compact(text)


def test_english_plural_unchanged():
    text = _text(_payslip_pdf("en", "2.00", "3.00"))
    assert "(2hours)" in _compact(text)
    assert "(3days)" in _compact(text)


@pytest.mark.parametrize("language", ["ar", "zh"])
def test_arabic_and_chinese_units_do_not_inflect(language):
    text = _text(_payslip_pdf(language, "1.00", "1.00"))
    # The EN singular/plural branch must not leak into ar/zh documents.
    assert " day" not in text and " hour" not in text
    if language == "zh":
        assert "小时" in text and "天" in text
    # Arabic extracts as reshaped presentation forms; checked visually in the patch-E renders.
