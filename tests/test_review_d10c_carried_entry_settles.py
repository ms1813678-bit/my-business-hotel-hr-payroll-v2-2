"""Review of D10, 9 Dec 2026: a carried sanction must be settled by the debt that absorbs it, and the account must
become settleable once that debt is paid.

The reviewer ran two months on PG. A November sanction the pay could not take was carried to December, and a carried
entry is detached from its run on purpose (`payroll_run_id` is NULL). The debt built at the December close never
matched it, so the ledger kept saying the sanction was never deducted, and `settlement_can_finalize` counted the
detached entry as open forever: an employee who paid everything in full could never be settled.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.employee_debts import record_debt_payment, settlement_can_finalize
from app.models import (AdvanceInstallment, AdvanceRequest, AttendanceMonth, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, StaffAction)
from tests.conftest import seed_department_file

NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


@pytest.fixture(autouse=True)
def after_month_end(monkeypatch):
    import datetime as _dt
    monkeypatch.setattr(pw, "_approval_today", lambda: _dt.date(2099, 1, 10))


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
            s.add(AttendanceMonth(period_start=start, period_end=end, status="approved", created_by="hr",
                                  program_import_batch_id=1, fingerprint_import_batch_id=1))
        s.flush()
        # The service ends on 20 December, so November is an ordinary month and December is the leaver's last.
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 12, 20),
                                    start_reason="s"))
        s.flush()
        seed_department_file(s, NOV, "Reception")
        seed_department_file(s, DEC, "Reception")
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


def close(db, year, month):
    run = pw.create_payroll_run(db, year=year, month=month, actor="hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")
    db.flush()
    return run


def test_a_carried_sanction_is_settled_by_the_debt_and_the_account_then_finalizes(db):
    advance(db, "5000", [NOV, DEC, JAN])
    db.add(StaffAction(employee_id=1, kind="sanction", category="discipline", title="Absence without notice",
                       is_financial=True, amount=D("3000"), payroll_month=NOV, reason="r", status="approved",
                       created_by="hr", approved_by="hr", approved_at=datetime.utcnow()))
    db.flush()
    close(db, 2026, 11)
    entry = db.scalar(select(StaffAction))
    db.refresh(entry)
    assert entry.payroll_run_id is None, "a carried entry is detached from its run on purpose"
    assert entry.settled_by_debt_at is None and entry.payroll_applied_at is None

    close(db, 2026, 12)
    debt = db.scalar(select(EmployeeDebt))
    db.refresh(entry)
    assert debt is not None and debt.amount > 0
    assert entry.settled_by_debt_at is not None and entry.debt_id == debt.id, (
        "the carried sanction is inside the debt, but the ledger still says it was never deducted")
    db.flush()
    assert not settlement_can_finalize(db, 1), "an open debt still blocks the settlement"

    record_debt_payment(db, debt.id, debt.amount, "cash", "fin")
    db.flush()
    assert debt.status == "paid"
    assert settlement_can_finalize(db, 1), (
        "everything is paid, so the carried entry must no longer count as an open item")
