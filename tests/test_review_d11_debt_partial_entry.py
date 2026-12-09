"""Review D11: a debt must settle the entries whose money it holds, even when it cannot cover one whole.

Two approved entries the November pay could not take (2,000 and 1,000) against a 500 pay: the 2,500 shortfall is the
debt, and that 2,500 is exactly entry #1's remaining 1,500 plus entry #2's 1,000. Once the employee pays the debt, both
entries are settled money and the clearance must finalize.

Current behaviour: the debt settles only an entry it covers in full (2,000 of 2,500), leaves the 1,000 entry open,
and after the debt is paid in full settlement_can_finalize stays False forever.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.employee_debts import open_debt_total, record_debt_payment, settlement_can_finalize
from app.models import (AttendanceImportBatch, AttendanceMonth, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, PayrollItem, StaffAction)
from tests.conftest import seed_department_file

NOV = date(2026, 11, 1)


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
                       status="active", basic_salary=D("750"), daily_hours=D("8"),
                       sync_uid="11111111-1111-4111-8111-111111111111"))
        s.flush()
        batches = []
        for kind in ("program_report", "fingerprint"):
            b = AttendanceImportBatch(source_type=kind, period_start=NOV, period_end=date(2026, 11, 30),
                                      original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64,
                                      uploaded_by="t", status="approved", row_count=1, issue_count=0)
            s.add(b)
            batches.append(b)
        s.flush()
        s.add(AttendanceMonth(period_start=NOV, period_end=date(2026, 11, 30),
                              program_import_batch_id=batches[0].id,
                              fingerprint_import_batch_id=batches[1].id, status="approved", created_by="hr",
                              approved_by="hr", approved_at=datetime.utcnow(), approval_reason="t"))
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 11, 20),
                                    start_reason="s"))
        s.flush()
        seed_department_file(s, NOV, "Reception")
        yield s


def test_a_paid_debt_settles_every_entry_it_holds(db):
    for amount in ("2000", "1000"):
        db.add(StaffAction(employee_id=1, kind="sanction", category="discipline", title=f"sanction {amount}",
                           is_financial=True, amount=D(amount), payroll_month=NOV, reason="r", status="approved",
                           created_by="hr", approved_by="hr", approved_at=datetime.utcnow()))
    db.flush()
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")

    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.employee_id == 1))
    assert (item.base_salary, item.carried_out_amount, debt.amount) == (D("500.00"), D("2500.00"), D("2500.00"))
    assert open_debt_total(db, 1) == D("2500.00")

    record_debt_payment(db, debt.id, debt.amount, "cash", "fin")
    db.flush()
    assert open_debt_total(db, 1) == D("0.00")
    entries = db.scalars(select(StaffAction).order_by(StaffAction.id)).all()
    open_entries = [(e.id, str(e.amount)) for e in entries
                    if e.payroll_applied_at is None and e.settled_by_debt_at is None]
    assert open_entries == [], f"entries still open after the debt was paid in full: {open_entries}"
    assert settlement_can_finalize(db, 1) is True
