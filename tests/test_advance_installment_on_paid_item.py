"""Edge: an item of the draft already holds a payment, and an advance installment or a sanction is placed in that
month later.

The month-charged entry still comes off the unpaid remainder and the item's figures change (Main's decision of
2 Dec 2026: an advance is deducted in the payroll month it was paid in, even when the draft already exists), so the
approval refuses the figures the reviewer never saw; the installment is consumed at close and never reaches the next
month's draft. An item with nothing left unpaid refuses the entry instead of dropping it. Synthetic data only."""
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
DEC = date(2026, 12, 1)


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


def _pay_and_schedule(db, run, paid):
    """Record a payment of `paid` on the run's only item, then place a 1000 advance installment in November."""
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    db.add(PayrollPayment(payroll_item_id=item.id, amount=D(paid), paid_at=datetime(2026, 12, 1, 12, 0),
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
    return item


def test_installment_placed_in_the_month_of_an_item_that_already_holds_a_payment(db):
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay_and_schedule(db, run, "100.00")
    # The entry belongs to this month, so it comes off the unpaid remainder and the figures move.
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    assert D(item.advance_deduction) == D("1000.00")
    assert D(item.net_pay) == D("5000.00")
    # Figures the reviewer never saw: the approval refuses until the month is opened and reviewed again.
    with pytest.raises(pw.PayrollFiguresChangedError):
        pw.approve_payroll_run(db, run, "hr")
    inst = db.scalar(select(AdvanceInstallment))
    assert (inst.status, inst.applied_payroll_run_id) == ("scheduled", None)  # nothing consumed, nothing lost


def test_the_installment_is_consumed_at_close_and_not_carried_into_the_next_draft(db):
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay_and_schedule(db, run, "100.00")
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    pw.capture_reviewed_figures(db, run, "hr")   # the reviewer opens the run screen and sees 5000
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")
    inst = db.scalar(select(AdvanceInstallment))
    assert (inst.status, inst.applied_payroll_run_id) == ("applied", run.id)
    assert D(item.advance_deduction) == D("1000.00")
    # Next month's draft does not carry the installment again.
    db.add(AttendanceMonth(period_start=DEC, period_end=date(2026, 12, 31), status="approved",
                           created_by="hr", program_import_batch_id=2, fingerprint_import_batch_id=2))
    db.flush()
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    december_item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == december.id))
    assert D(december_item.advance_deduction) == D("0.00")
    assert pw.refresh_draft_for_month(db, DEC, "hr") == 0


def test_a_fully_paid_item_keeps_its_figures_and_the_close_refuses(db):
    """Paid in full: no remainder can absorb the installment, so the item keeps its figures, an audit row names the
    settlement, the installment stays scheduled, and the close refuses for that reason rather than as an unapproved run."""
    from app.models import AuditLog
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay_and_schedule(db, run, "6000.00")   # the payment equals the item's net, so nothing is left unpaid
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 0
    assert D(item.advance_deduction) == D("0.00")
    assert D(item.net_pay) == D("6000.00")
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_paid_item_deduction_needs_settlement"))
    assert audit is not None and "1000" in (audit.reason or "")
    inst = db.scalar(select(AdvanceInstallment))
    assert (inst.status, inst.applied_payroll_run_id) == ("scheduled", None)
    pw.approve_payroll_run(db, run, "hr")
    with pytest.raises(pw.AdvanceDeductionsChangedError):
        pw.close_payroll_run(db, run, "fin")


def test_a_sanction_on_a_paid_item_is_linked_and_named_but_never_marked_applied(db):
    """The entry is linked and evaluated so it always leaves a review row, the figures stay as they are because the
    payment left nothing to take it from, and the close never records the amount as deducted (Main, 8 Dec 2026).

    The approval is not refused here: linking alone changes no figure, so the figures comparison has nothing to refuse
    and the month can close with the amount neither deducted nor carried. That gap is what the owner's pending decision
    is about."""
    from app.models import AuditLog, StaffAction
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    db.add(PayrollPayment(payroll_item_id=item.id, amount=D("6000.00"), paid_at=datetime(2026, 12, 1, 12, 0),
                          method="cash", created_by="t"))
    db.flush()
    action = StaffAction(employee_id=1, kind="sanction", category="synthetic", title="Synthetic sanction",
                         is_financial=True, amount=D("500"), payroll_month=NOV, reason="synthetic",
                         status="approved", created_by="t")
    db.add(action)
    db.flush()
    pw.refresh_draft_for_month(db, NOV, "hr")
    assert action.payroll_run_id == run.id                      # linked, so it cannot slip to next month unseen
    assert D(item.staff_sanction_amount or 0) == D("0.00")      # nothing was taken
    assert D(item.net_pay) == D("6000.00")
    review = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_paid_item_deduction_needs_settlement"))
    assert review is not None and "E1" in review.reason and "500" in review.reason and f"#{action.id}" in review.reason
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")
    assert action.payroll_applied_at is None                    # the record does not claim the amount was deducted
    not_applied = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_entry_not_applied"))
    assert not_applied is not None and "E1" in not_applied.reason and f"#{action.id}" in not_applied.reason
