"""Review D10: the same leaver shortfall must not be collected twice.

A leaver's shortfall is recorded as an EmployeeDebt at the close of his last month, and the item keeps the same
amount in carried_out_amount. The next payroll item for that employee reads carried_out_amount as its
carried_in_deduction, so the pay is taken for money a recorded debt already covers, and the debt stays open.
If he leaves again, a second debt is created on top of the first.

The rule this file pins: once an excess is a recorded debt, it is not a carry. The debt is the one instrument.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.employee_debts import open_debt_total, settlement_can_finalize
from app.models import (AdvanceInstallment, AdvanceRequest, AttendanceMonth, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, PayrollItem)
from tests.conftest import seed_department_file


@pytest.fixture(autouse=True)
def after_month_end(monkeypatch):
    """Pin the payroll approval clock far after the synthetic months (the month-end approval rule)."""
    import datetime as _dt
    monkeypatch.setattr(pw, "_approval_today", lambda: _dt.date(2099, 1, 10))

NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng, autoflush=False) as s:
        dep = Department(name="Reception")
        s.add(dep)
        s.flush()
        s.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                       basic_salary=D("6000"), daily_hours=D("8"), sync_uid="11111111-1111-4111-8111-111111111111"))
        for start, end in ((NOV, date(2026, 11, 30)), (DEC, date(2026, 12, 31))):
            s.add(AttendanceMonth(period_start=start, period_end=end, status="approved",
                                  created_by="hr", program_import_batch_id=1, fingerprint_import_batch_id=1))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 11, 20),
                                    start_reason="s"))
        s.flush()
        seed_department_file(s, NOV, "Reception")
        yield s


def advance(db, parts, months):
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 8, 18), payroll_month=date(2026, 8, 1),
                         amount=D(parts) * len(months), salary_basis=D("6000"), reason="r", status="paid",
                         created_by="t", paid_by="t", paid_at=datetime.utcnow())
    db.add(adv)
    db.flush()
    for n, m in enumerate(months, start=1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=n, amount=D(parts),
                                  payroll_month=m, scheduled_payment_date=date(m.year, m.month, 5),
                                  status="scheduled", created_at=datetime.utcnow()))
    db.flush()
    return adv


def item_of(db, run):
    return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id, PayrollItem.employee_id == 1))


def closed(db, year, month):
    run = pw.create_payroll_run(db, year=year, month=month, actor="hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")
    return run


def test_next_payroll_does_not_collect_a_recorded_debt_again(db):
    """15,000 advance, 4,000 of November pay: 11,000 is a debt. The rehire's December pay must not be taken for it."""
    advance(db, "5000", [NOV, DEC, JAN])
    nov = closed(db, 2026, 11)
    debt_amount = db.scalar(select(EmployeeDebt.amount))
    assert (item_of(db, nov).carried_out_amount, debt_amount) == (D("11000.00"), D("11000.00"))

    db.add(EmployeeServicePeriod(employee_id=1, start_date=DEC, end_date=None, start_reason="rehire"))
    db.flush()
    seed_department_file(db, DEC, "Reception")
    dec = closed(db, 2026, 12)
    dec_item = item_of(db, dec)
    # The debt already covers the 11,000. Nothing of it may be taken off the December pay a second time.
    assert dec_item.carried_in_deduction == D("0.00")
    assert dec_item.net_pay == D("6000.00")
    assert open_debt_total(db, 1) == debt_amount
    assert not settlement_can_finalize(db, 1)


def test_a_corrected_last_work_day_does_not_create_a_second_debt(db):
    """The last work day moves from 20 Nov to 31 Dec after November closed: one shortfall, one debt, never two."""
    advance(db, "5000", [NOV, DEC, JAN])
    closed(db, 2026, 11)
    assert open_debt_total(db, 1) == D("11000.00")

    db.scalar(select(EmployeeServicePeriod)).end_date = date(2026, 12, 31)
    db.flush()
    seed_department_file(db, DEC, "Reception")
    closed(db, 2026, 12)
    debts = db.scalars(select(EmployeeDebt)).all()
    assert len(debts) == 1
    # The advance was 15,000; November pay took 4,000 and December pay must take nothing more for it.
    assert open_debt_total(db, 1) == D("11000.00")
