"""The payslip prints the installment plan beside the advance deduction, and refuses when the two disagree.

Main, 10 Dec 2026: no linked schedule prints the deduction line alone (no invented plan, never «installment 1 of 1»);
a linked schedule prints the installment taken this month with the last one taking the remainder (333/333/334 on
1,000); and a plan more than a pound away from `advance_deduction` refuses the page instead of printing a figure the
employee cannot reconcile. Synthetic data only.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import AdvanceInstallment, AdvanceRequest, Department, Employee, PayrollItem, PayrollRun
from app.payslip import PayslipAdvanceScheduleMismatch, advance_plan_note, deduction_entries

PERIOD = date(2026, 11, 1)


def _L(text):
    return text


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as session:
        department = Department(name="الاستقبال", name_en="Reception")
        session.add(department)
        session.flush()
        employee = Employee(code="MY-ADV-0001", full_name="مظفر تجريبي", department_id=department.id,
                            position="موظف", hire_date=date(2025, 1, 1), basic_salary=D("6000"),
                            daily_hours=D("8"), sync_uid=str(uuid.uuid4()))
        session.add(employee)
        session.flush()
        run = PayrollRun(period_start=PERIOD, period_end=date(2026, 11, 30), pay_date=date(2026, 12, 1),
                         status="approved", created_by="hr")
        session.add(run)
        session.flush()
        item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
                           employee_name_snapshot=employee.full_name, department_name_snapshot=department.name,
                           position_snapshot=employee.position, salary_basis=D("6000"), base_salary=D("6000"),
                           daily_hours=D("8"), advance_deduction=D("500"), net_pay=D("5500"))
        session.add(item)
        session.flush()
        yield session, employee, run, item


def _advance(db, employee, amounts, applied_index=0, run=None):
    request = AdvanceRequest(employee_id=employee.id, request_date=date(2026, 10, 20), payroll_month=PERIOD,
                             amount=sum(amounts, D(0)), advance_type="installment", salary_basis=D("6000"),
                             reason="سلفة تجريبية", status="approved", created_by="hr",
                             ordinary_percent_snapshot=D("25"), exceptional_percent_snapshot=D("100"),
                             payroll_run_id=run.id if run else None)
    db.add(request)
    db.flush()
    for number, amount in enumerate(amounts, 1):
        db.add(AdvanceInstallment(
            advance_request_id=request.id, installment_number=number, amount=amount,
            payroll_month=date(2026 + (10 + number - 1) // 12, (10 + number - 1) % 12 + 1, 1),
            scheduled_payment_date=date(2026 + (10 + number - 1) // 12, (10 + number - 1) % 12 + 1, 1),
            status="applied" if number - 1 == applied_index else "scheduled",
            applied_payroll_run_id=run.id if number - 1 == applied_index and run else None,
            created_at=datetime(2026, 10, 20, 12, 0)))
    db.flush()
    return request


def test_no_schedule_prints_the_plain_deduction_line(db):
    session, employee, run, item = db
    entries = deduction_entries(item, _L, "ar")
    advance = [entry for entry in entries if entry["label"].startswith("خصم السلف")]
    assert len(advance) == 1
    assert advance[0]["label"] == "خصم السلف"
    assert advance[0]["amount"] == D("500")


def test_a_linked_schedule_prints_the_installment_and_its_principal(db):
    session, employee, run, item = db
    _advance(session, employee, [D("500"), D("500"), D("500")], run=run)
    session.flush()
    note = advance_plan_note(item, _L)
    assert note[0] == "قسط 1 من 3 — 500 من 1,500"


def test_the_last_installment_takes_the_rounding_remainder(db):
    session, employee, run, item = db
    item.advance_deduction = D("334")
    _advance(session, employee, [D("333.34"), D("333.33"), D("333.33")], applied_index=2, run=run)
    session.flush()
    note = advance_plan_note(item, _L)
    # 1,000 split three ways prints 333 / 333 / 334: the last one absorbs the difference.
    assert "334 من 1,000" in note[0]
    assert "قسط 3 من 3" in note[0]


def test_a_schedule_more_than_a_pound_from_the_deduction_refuses_the_page(db):
    session, employee, run, item = db
    item.advance_deduction = D("500")
    _advance(session, employee, [D("400"), D("400")], run=run)
    session.flush()
    with pytest.raises(PayslipAdvanceScheduleMismatch) as refusal:
        advance_plan_note(item, _L)
    assert refusal.value.deducted == D("500")


def test_one_pound_of_rounding_is_still_printed(db):
    session, employee, run, item = db
    item.advance_deduction = D("501")
    _advance(session, employee, [D("500"), D("500")], run=run)
    session.flush()
    assert "قسط 1 من 2" in advance_plan_note(item, _L)[0]


def test_the_plan_speaks_the_sheet_language(db):
    session, employee, run, item = db
    _advance(session, employee, [D("500"), D("500")], run=run)
    session.flush()
    from app.i18n import translate_text
    english = advance_plan_note(item, lambda text: translate_text(text, "en"))
    assert english[0] == "installment 1 of 2 — 500 of 1,000"
