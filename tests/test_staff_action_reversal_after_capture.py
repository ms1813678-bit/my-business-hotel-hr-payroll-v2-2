"""An entry a draft payroll run already took can be cancelled and given back; an approved one cannot.

The run captures a financial entry before anyone approves the month, and cancelling refused any entry with a run or an
applied timestamp. So an entry carried into a draft month could not be withdrawn: the money sat in a month nobody
wanted it in, and the only exit was cancelling the whole run (Main, 10 Dec 2026). The cancellation now releases it from
the draft, audits the release, and rebuilds the draft without it. Once the month is approved the money is committed and
the refusal names the step that exists: an opposite entry in next month's run.

Synthetic data only.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import AuditLog, Department, Employee, EmployeeServicePeriod, PayrollRun
from app.staff_actions_workflow import cancel_staff_action, create_staff_action

MONTH = date(2026, 11, 1)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with Session(engine, autoflush=False) as session:
        session.add(Department(name="Reception", active=True))
        session.flush()
        session.add(Employee(code="E1", full_name="Synthetic", department_id=1, position="p",
                             hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("6000"),
                             daily_hours=Decimal("8")))
        session.flush()
        session.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=None))
        session.flush()
        yield session


def _captured_entry(db, run_status):
    run = PayrollRun(period_start=MONTH, period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                     status=run_status, created_by="hr")
    db.add(run); db.flush()
    item = create_staff_action(db, employee_id=1, kind="reward", category="financial_reward",
                               title="مكافأة أداء", is_financial=True, amount=Decimal("300"),
                               payroll_month=MONTH, reason="أداء متميز", actor="hr")
    item.status = "approved"
    item.payroll_run_id = run.id
    item.payroll_applied_at = datetime(2026, 11, 30, 9, 0)
    db.flush()
    return run, item


def test_a_draft_run_gives_the_entry_back_and_the_draft_rebuilds_without_it(db):
    run, item = _captured_entry(db, "draft")
    cancel_staff_action(db, item, "hr", "المكافأة اتسجلت لموظف غلط")
    db.flush()
    assert item.status == "cancelled"
    assert item.payroll_run_id is None and item.payroll_applied_at is None
    assert item.cancellation_reason == "المكافأة اتسجلت لموظف غلط"
    actions = db.scalars(select(AuditLog.action).where(AuditLog.entity_id == str(item.id))).all()
    assert "reward_released_from_run" in actions and "reward_cancelled" in actions


def test_an_approved_run_refuses_and_names_the_step_that_exists(db):
    run, item = _captured_entry(db, "approved")
    with pytest.raises(ValueError) as refusal:
        cancel_staff_action(db, item, "hr", "سبب واضح")
    message = str(refusal.value)
    assert "approved or closed" in message and "next month" in message
    assert item.status == "approved" and item.payroll_run_id == run.id


def test_a_closed_run_refuses_too(db):
    run, item = _captured_entry(db, "closed")
    with pytest.raises(ValueError):
        cancel_staff_action(db, item, "hr", "سبب واضح")
    assert item.payroll_run_id == run.id


def test_an_uncaptured_entry_still_cancels_without_touching_any_run(db):
    item = create_staff_action(db, employee_id=1, kind="sanction", category="salary_deduction",
                               title="خصم", is_financial=True, amount=Decimal("50"), payroll_month=MONTH,
                               reason="تأخير", actor="hr")
    item.status = "approved"
    db.flush()
    cancel_staff_action(db, item, "hr", "الخصم اتلغى")
    assert item.status == "cancelled" and item.payroll_run_id is None


def test_a_cancellation_without_a_reason_is_refused(db):
    run, item = _captured_entry(db, "draft")
    with pytest.raises(ValueError, match="reason"):
        cancel_staff_action(db, item, "hr", "   ")
    assert item.status == "approved" and item.payroll_run_id == run.id
