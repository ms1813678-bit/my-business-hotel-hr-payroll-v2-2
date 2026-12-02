"""Edge: an item of the draft already holds a payment (refresh never touches it) and an advance installment is
placed in that month later. What close does with it. Synthetic data only."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.models import (AdvanceInstallment, AdvanceRequest, AttendanceMonth, Department, Employee,
                        EmployeeServicePeriod, PayrollItem, PayrollPayment)

pytestmark = pytest.mark.usefixtures("after_month_end")
NOV = date(2026, 11, 1)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        dep = Department(name="Reception")
        s.add(dep)
        s.flush()
        s.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                       basic_salary=D("6000"), daily_hours=D("8"), sync_uid="11111111-1111-4111-8111-111111111111"))
        s.add(AttendanceMonth(period_start=NOV, period_end=date(2026, 11, 30), status="approved",
                              created_by="hr", program_import_batch_id=1, fingerprint_import_batch_id=1))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=None, start_reason="s"))
        s.flush()
        yield s


def test_installment_placed_in_the_month_of_an_item_that_already_holds_a_payment(db):
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    db.add(PayrollPayment(payroll_item_id=item.id, amount=D("100.00"), paid_at=datetime(2026, 12, 1, 12, 0),
                          method="cash", created_by="t"))
    db.flush()
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 20), payroll_month=NOV, amount=D("1000"),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="t", paid_by="t",
                         paid_at=datetime.utcnow())
    db.add(adv)
    db.flush()
    db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=D("1000"), payroll_month=NOV,
                              scheduled_payment_date=date(2026, 12, 5), status="scheduled",
                              created_at=datetime.utcnow()))
    db.flush()
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 0  # the item holds a payment, so refresh skips it
    assert D(item.advance_deduction) == D("0.00")
    pw.approve_payroll_run(db, run, "hr")
    with pytest.raises(ValueError, match="Advance deductions changed after payroll draft"):
        pw.close_payroll_run(db, run, "fin")
    inst = db.scalar(select(AdvanceInstallment))
    assert (inst.status, inst.applied_payroll_run_id) == ("scheduled", None)  # nothing consumed, nothing lost
