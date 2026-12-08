"""An entry placed in a month whose payroll item already holds a payment: deduct what the item takes, carry the rest.

The owner decided on 8 Dec 2026 (relayed through Main): the part of an entry the item cannot absorb is never
dropped and never stops the month from closing. A sanction is deducted as far as the item takes it and the rest
carries to the next month as a named deduction; an advance installment is never split, so it moves whole and stays
scheduled; the next month takes the carried amount once and records it applied. An installment of the month that
nobody applied and nobody carried is still the one thing that stops the close. Synthetic data only."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.models import (AdvanceInstallment, AdvanceRequest, AttendanceMonth, AuditLog, Department, Employee,
                        EmployeeServicePeriod, PayrollItem, PayrollPayment, StaffAction)

pytestmark = pytest.mark.usefixtures("after_month_end")
NOV = date(2026, 11, 1)
DEC = date(2026, 12, 1)
JAN = date(2027, 1, 1)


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


def _item(db, run):
    return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))


def _pay(db, run, amount):
    """Record a payment of `amount` on the run's only item."""
    item = _item(db, run)
    db.add(PayrollPayment(payroll_item_id=item.id, amount=D(amount), paid_at=datetime(2026, 12, 1, 12, 0),
                          method="cash", created_by="t"))
    db.flush()
    return item


def _schedule_installment(db, amount="1000", month=NOV):
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 20), payroll_month=month, amount=D(amount),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="t", paid_by="t",
                         paid_at=datetime.utcnow())
    db.add(adv)
    db.flush()
    db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=D(amount), payroll_month=month,
                              scheduled_payment_date=date(2026, 12, 5), status="scheduled",
                              created_at=datetime.utcnow()))
    db.flush()
    return adv


def _month(db, start, end, batch):
    db.add(AttendanceMonth(period_start=start, period_end=end, status="approved", created_by="hr",
                           program_import_batch_id=batch, fingerprint_import_batch_id=batch))
    db.flush()


def _close_cleanly(db, run):
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")


def _audits(db, action):
    return db.scalars(select(AuditLog).where(AuditLog.action == action)).all()


def test_an_installment_the_remainder_cannot_take_moves_whole_and_the_month_closes(db):
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay(db, run, "6000.00")          # the payment equals the item's net: nothing is left unpaid
    _schedule_installment(db, "1000")
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 0
    assert D(item.advance_deduction) == D("0.00")
    assert D(item.net_pay) == D("6000.00")
    inst = db.scalar(select(AdvanceInstallment))
    assert inst.payroll_month == DEC                      # carried whole, in its own month
    assert (inst.status, inst.applied_payroll_run_id) == ("scheduled", None)   # scheduled, not applied
    assert D(inst.amount) == D("1000.00")                 # never split
    moved = _audits(db, "advance_installment_month_moved")
    assert moved and "moved to 2026-12-01" in (moved[0].reason or "")
    _close_cleanly(db, run)                               # the carry does not stop the lock
    assert run.status == "closed"
    assert (inst.status, inst.applied_payroll_run_id) == ("scheduled", None)


def test_an_installment_nobody_carried_still_stops_the_close(db):
    """The one refusal left: a scheduled installment of the month that is neither applied nor carried.

    It arrives after the approval, so no refresh carried it; the item does not hold it either."""
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay(db, run, "6000.00")
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    _schedule_installment(db, "1000")
    assert D(item.advance_deduction) == D("0.00")
    with pytest.raises(pw.AdvanceDeductionsChangedError):
        pw.close_payroll_run(db, run, "fin")
    assert db.scalar(select(AdvanceInstallment)).payroll_month == NOV   # untouched by the refusal


def test_the_installment_is_consumed_at_close_and_not_carried_into_the_next_draft(db):
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay(db, run, "100.00")
    _schedule_installment(db, "1000")
    # The remainder can take the installment whole, so it comes off it and the figures move.
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    assert D(item.advance_deduction) == D("1000.00")
    assert D(item.net_pay) == D("5000.00")
    _close_cleanly(db, run)
    inst = db.scalar(select(AdvanceInstallment))
    assert (inst.status, inst.applied_payroll_run_id) == ("applied", run.id)
    # Next month's draft does not carry the installment again.
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    assert D(_item(db, december).advance_deduction) == D("0.00")
    assert pw.refresh_draft_for_month(db, DEC, "hr") == 0


def _carry_setup(db):
    """A sanction of 250 on an item with 100 left unpaid: 100 taken, 150 carried to December by name."""
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay(db, run, "5900.00")          # 6000 net, 100 left unpaid
    action = StaffAction(employee_id=1, kind="sanction", category="synthetic", title="Synthetic sanction",
                         is_financial=True, amount=D("250"), payroll_month=NOV, reason="synthetic",
                         status="approved", created_by="t")
    db.add(action)
    db.flush()
    return run, item, action


def test_a_sanction_bigger_than_the_remainder_is_deducted_as_far_as_the_item_takes_it(db):
    run, item, action = _carry_setup(db)
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    assert D(item.staff_sanction_amount) == D("250.00")   # the month's charge stays whole on the item
    assert D(item.net_pay) == D("5900.00")                # the net never prints below what was paid
    assert D(item.carried_out_amount) == D("150.00")      # what the payment left undeducted, on the existing column
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_paid_item_deduction_carried"))
    assert audit is not None and "E1" in audit.reason and "150" in audit.reason and f"#{action.id}" in audit.reason
    _close_cleanly(db, run)
    assert run.status == "closed"                         # the carry does not stop the lock
    # Only 100 of the 250 came off the pay, so the entry is not recorded as deducted.
    assert action.payroll_applied_at is None
    not_applied = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_entry_not_applied"))
    assert not_applied is not None and f"#{action.id}" in not_applied.reason


def test_the_next_month_takes_the_carried_amount_once_and_records_it_applied(db):
    run, item, action = _carry_setup(db)
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    _close_cleanly(db, run)
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    dec_item = _item(db, december)
    assert D(dec_item.carried_in_deduction) == D("150.00")    # taken once, in the next month, on its own line
    assert D(dec_item.net_pay) == D("5850.00")
    assert D(dec_item.carried_out_amount) == D("0.00")
    _close_cleanly(db, december)
    # Reopen and close again: the carried amount is not deducted twice.
    pw.reopen_payroll_run(db, december, "hr", "synthetic reopen")
    assert pw.refresh_draft_for_month(db, DEC, "hr") == 0
    _close_cleanly(db, december)
    assert D(dec_item.carried_in_deduction) == D("150.00")
    assert D(dec_item.net_pay) == D("5850.00")


def test_a_carried_amount_does_not_vanish_when_the_next_month_is_skipped(db):
    """November carries 150 and December never runs; the next item that does open still takes it, once."""
    run, item, action = _carry_setup(db)
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    _close_cleanly(db, run)
    assert D(item.carried_out_amount) == D("150.00")          # still named on the closed month
    _month(db, JAN, date(2027, 1, 31), 3)
    january = pw.create_payroll_run(db, year=2027, month=1, actor="hr")
    jan_item = _item(db, january)
    assert D(jan_item.carried_in_deduction) == D("150.00")
    assert D(jan_item.net_pay) == D("5850.00")
    # And it is not taken a second time by the month after that.
    assert pw.refresh_draft_for_month(db, JAN, "hr") == 0
    assert D(jan_item.carried_in_deduction) == D("150.00")
