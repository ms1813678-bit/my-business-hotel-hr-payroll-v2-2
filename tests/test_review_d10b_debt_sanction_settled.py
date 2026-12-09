"""Review D10b: a sanction that ends up inside the leaver's debt must be marked as settled.

The leaver's last pay cannot carry the advance and the sanction, so the shortfall becomes an EmployeeDebt that
includes the sanction. The staff-action ledger must not keep saying that sanction was never deducted: the money
moved from the pay to the debt, it did not disappear.

Requires: the debt records its parts, and the StaffAction is marked settled by the debt.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.employee_debts import open_debt_total
from app.models import (AdvanceInstallment, AdvanceRequest, AttendanceMonth, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, PayrollItem, StaffAction)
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
        s.add(AttendanceMonth(period_start=NOV, period_end=date(2026, 11, 30), status="approved",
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


def settled(action) -> bool:
    """Any of the ways the ledger may record it: the existing payroll mark, or a debt mark added with the fix."""
    if action.payroll_applied_at is not None:
        return True
    for field in ("settled_by_debt", "settled_by_debt_at", "debt_id"):
        if getattr(action, field, None) not in (None, False):
            return True
    return False


def test_a_sanction_inside_the_debt_is_marked_settled(db):
    advance(db, "5000", [NOV, DEC, JAN])
    db.add(StaffAction(employee_id=1, kind="sanction", category="discipline", title="Absence without notice",
                       is_financial=True, amount=D("3000"), payroll_month=NOV, reason="r", status="approved",
                       created_by="hr", approved_by="hr", approved_at=datetime.utcnow()))
    db.flush()
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")

    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    # 4,000 of pay against a 15,000 advance and a 3,000 sanction: the debt holds both, 14,000.
    assert item.carried_out_amount == D("14000.00")
    assert open_debt_total(db, 1) == D("14000.00")
    action = db.scalar(select(StaffAction))
    assert settled(action), (
        "the 3,000 sanction is inside the 14,000 debt, but the staff-action ledger still says it was never "
        "deducted (payroll_applied_at is None and there is no debt mark)")
