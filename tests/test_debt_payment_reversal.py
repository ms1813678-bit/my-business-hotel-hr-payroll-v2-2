"""A debt payment recorded by mistake can be reversed, and the month it closed can reopen (Main, 10 Dec 2026).

Before this, a wrong payment closed the month for good: the reopen refuses a debt that carries a payment, nothing
deleted or reversed the payment, and the debt read as settled while the employee may never have paid.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.employee_debts import paid_total, record_debt_payment, remaining, reverse_debt_payment
from app.models import AuditLog, Department, Employee, EmployeeDebt, EmployeeDebtPayment


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with Session(engine, autoflush=False) as session:
        session.add(Department(name="Reception", active=True))
        session.flush()
        session.add(Employee(code="E1", full_name="A", department_id=1, position="p", hire_date=date(2025, 1, 1),
                             basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        session.flush()
        from app.models import PayrollItem, PayrollRun
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                         pay_date=date(2026, 12, 5), status="closed", created_by="hr")
        session.add(run)
        session.flush()
        item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="E1",
                           employee_name_snapshot="A", department_name_snapshot="Reception",
                           position_snapshot="p", salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
                           daily_hours=Decimal("8"), carried_out_amount=Decimal("500.00"))
        session.add(item)
        session.flush()
        debt = EmployeeDebt(employee_id=1, payroll_item_id=item.id, amount=Decimal("500.00"), created_by="hr")
        session.add(debt)
        session.flush()
        yield session, debt


def test_a_payment_that_closed_the_debt_reopens_it_when_reversed(db):
    session, debt = db
    payment = record_debt_payment(session, debt.id, Decimal("500.00"), "cash", "hr")
    session.flush()
    assert debt.status == "paid" and remaining(session, debt) == Decimal("0.00")
    reverse_debt_payment(session, payment.id, "hr", reason="الدفعة اتسجلت على الموظف الغلط")
    session.flush()
    assert debt.status == "open" and debt.paid_at is None
    assert paid_total(session, debt.id) == Decimal("0.00")
    assert remaining(session, debt) == Decimal("500.00")


def test_the_reversal_keeps_the_payment_and_says_who_reversed_it_and_why(db):
    session, debt = db
    payment = record_debt_payment(session, debt.id, Decimal("200.00"), "cash", "hr")
    session.flush()
    reverse_debt_payment(session, payment.id, "finance", reason="مبلغ غلط")
    session.flush()
    row = session.scalar(select(EmployeeDebtPayment).where(EmployeeDebtPayment.id == payment.id))
    assert row is not None and row.amount == Decimal("200.00")     # nothing deleted
    assert row.reversed_by == "finance" and row.reversal_reason == "مبلغ غلط" and row.reversed_at is not None
    audit = session.scalar(select(AuditLog).where(AuditLog.action == "employee_debt_payment_reversed"))
    assert audit is not None and audit.reason == "مبلغ غلط"


def test_a_reversal_needs_a_reason_and_happens_once(db):
    session, debt = db
    payment = record_debt_payment(session, debt.id, Decimal("100.00"), "cash", "hr")
    session.flush()
    with pytest.raises(ValueError, match="written reason"):
        reverse_debt_payment(session, payment.id, "hr", reason="   ")
    reverse_debt_payment(session, payment.id, "hr", reason="غلط")
    session.flush()
    with pytest.raises(ValueError, match="already reversed"):
        reverse_debt_payment(session, payment.id, "hr", reason="تاني")


def test_the_reopen_refusal_now_names_the_reversal():
    import pathlib
    source = pathlib.Path("app/employee_debts.py").read_text(encoding="utf-8")
    assert "Reverse that " in source and "payment on the employee debts page" in source
    page = pathlib.Path("app/templates/employee_debts.html").read_text(encoding="utf-8")
    assert "/reverse" in page and "name=\"reason\"" in page
