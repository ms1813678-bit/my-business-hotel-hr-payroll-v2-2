"""Item 25: a sanction moved out of its locked month must be settled by the debt the leaver's last pay leaves.

Chain: November cannot take a 7,000 sanction out of a 6,000 pay, so the entry is detached from that run
(payroll_run_id = None, retroactive label November) and its 1,000 shortfall is carried into December. December is the
leaver's last month and its pay (193.55) cannot take the carried 1,000, so the 806.45 that is left becomes the debt -
which is exactly the entry's uncollected remainder. Paying the debt settles the entry, and the clearance finalizes.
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

NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)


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
                       status="active", basic_salary=D("6000"), daily_hours=D("8"),
                       sync_uid="11111111-1111-4111-8111-111111111111"))
        s.flush()
        for start, end in ((NOV, date(2026, 11, 30)), (DEC, date(2026, 12, 31))):
            batches = []
            for kind in ("program_report", "fingerprint"):
                b = AttendanceImportBatch(source_type=kind, period_start=start, period_end=end,
                                          original_filename=f"{kind}-{start:%m}",
                                          file_sha256=(f"{kind[0]}-{start:%Y%m}" + "0" * 64)[:64],
                                          uploaded_by="t", status="approved", row_count=1, issue_count=0)
                s.add(b)
                batches.append(b)
            s.flush()
            s.add(AttendanceMonth(period_start=start, period_end=end, program_import_batch_id=batches[0].id,
                                  fingerprint_import_batch_id=batches[1].id, status="approved", created_by="hr",
                                  approved_by="hr", approved_at=datetime.utcnow(), approval_reason="t"))
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 12, 1),
                                    start_reason="s"))
        s.flush()
        seed_department_file(s, NOV, "Reception")
        seed_department_file(s, DEC, "Reception")
        yield s


def test_a_moved_entry_is_settled_by_the_debt_of_the_last_month(db):
    db.add(StaffAction(employee_id=1, kind="sanction", category="discipline", title="sanction 7000",
                       is_financial=True, amount=D("7000"), payroll_month=NOV, reason="r", status="approved",
                       created_by="hr", approved_by="hr", approved_at=datetime.utcnow()))
    db.flush()
    entry = db.scalar(select(StaffAction))

    nov = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    pw.approve_payroll_run(db, nov, "hr")
    pw.close_payroll_run(db, nov, "fin")
    db.flush()
    nov_item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == nov.id))
    assert nov_item.carried_out_amount == D("1000.00")
    assert entry.payroll_run_id is None, "the entry should have left the locked month"
    assert entry.settled_by_debt_at is None and entry.payroll_applied_at is None

    dec = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    pw.approve_payroll_run(db, dec, "hr")
    pw.close_payroll_run(db, dec, "fin")
    db.flush()
    dec_item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == dec.id))
    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.employee_id == 1))
    assert dec_item.carried_in_deduction == D("1000.00")
    assert debt is not None and debt.amount == dec_item.carried_out_amount and debt.amount > 0

    record_debt_payment(db, debt.id, debt.amount, "cash", "fin")
    db.flush()
    assert open_debt_total(db, 1) == D("0.00")
    db.refresh(entry)
    assert entry.settled_by_debt_at is not None, (
        "the debt holds the entry's uncollected remainder, but the entry is still open "
        f"(run_id={entry.payroll_run_id}, debt={debt.amount})")
    assert entry.debt_id == debt.id
    assert settlement_can_finalize(db, 1) is True
