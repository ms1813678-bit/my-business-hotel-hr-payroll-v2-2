"""An entry placed in a month whose payroll item already holds a payment: deduct what the item takes, carry the rest.

The owner decided on 8 Dec 2026 (relayed through Main): the part of an entry the item cannot absorb is never
dropped and never stops the month from closing. A sanction is deducted as far as the item takes it and the rest
carries to the next month as a named deduction; an advance installment is never split, so it moves whole and stays
scheduled; the next month takes the carried amount once and records it applied. An installment of the month that
nobody applied and nobody carried is still the one thing that stops the close. Synthetic data only."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, func, select, update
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
    with Session(eng, autoflush=False) as s:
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
    # Sessions run with autoflush off, the way production does: the audit the workflow just added is still in the
    # session, so it must be flushed before a query can see it (autoflush review, Main, 9 Dec 2026).
    db.flush()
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


def test_an_installment_placed_after_the_approval_is_carried_and_the_month_closes(db):
    """The window between approval and close is not a dead end: the installment carries to the next month."""
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay(db, run, "6000.00")
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    _schedule_installment(db, "1000")
    assert D(item.advance_deduction) == D("0.00")
    pw.close_payroll_run(db, run, "fin")                      # no refusal: the carry is the answer
    assert run.status == "closed"
    inst = db.scalar(select(AdvanceInstallment))
    assert inst.payroll_month == DEC
    assert (inst.status, inst.applied_payroll_run_id) == ("scheduled", None)
    moved = [a for a in _audits(db, "advance_installment_month_moved")
             if "placed after the payroll was approved" in (a.reason or "")]
    assert moved and "moved to 2026-12-01" in moved[0].reason
    # The next month takes it, once.
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    assert D(_item(db, december).advance_deduction) == D("1000.00")
    _close_cleanly(db, december)
    assert (inst.status, inst.applied_payroll_run_id) == ("applied", december.id)


def test_a_reversed_installment_is_not_due(db):
    """Main, 9 Dec 2026: a reversed installment is not due. The reversal means the money was given back, so counting
    it again would ask the employee to pay it twice. Only a scheduled installment feeds the month's deduction."""
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _item(db, run)
    _schedule_installment(db, "1000")
    second = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 20), payroll_month=NOV, amount=D("500"),
                            salary_basis=D("6000"), reason="r2", status="paid", created_by="t", paid_by="t",
                            paid_at=datetime.utcnow())
    db.add(second)
    db.flush()
    gone = AdvanceInstallment(advance_request_id=second.id, installment_number=1, amount=D("500"), payroll_month=NOV,
                              scheduled_payment_date=date(2026, 12, 5), status="reversed",
                              reversal_reference="payroll-run:1:reopened-by:hr", reversed_at=datetime.utcnow(),
                              created_at=datetime.utcnow())
    db.add(gone)
    db.flush()
    pw.refresh_draft_for_month(db, NOV, "hr")
    assert D(item.advance_deduction) == D("1000.00")          # the scheduled one only
    assert (gone.status, D(gone.amount), gone.payroll_month) == ("reversed", D("500"), NOV)  # untouched


def test_the_only_refusal_left_is_a_carry_that_cannot_be_recorded(db):
    """The next month already holds an applied installment of the same advance, so the carry has nowhere to go."""
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    _pay(db, run, "6000.00")
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    adv = _schedule_installment(db, "1000")
    db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=2, amount=D("1000"),
                              payroll_month=DEC, scheduled_payment_date=date(2027, 1, 5), status="applied",
                              applied_payroll_run_id=999, applied_at=datetime.utcnow(),
                              created_at=datetime.utcnow()))
    db.flush()
    with pytest.raises(pw.AdvanceDeductionsChangedError):
        pw.close_payroll_run(db, run, "fin")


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
    db.flush()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_paid_item_deduction_carried"))
    assert audit is not None and "E1" in audit.reason and "150" in audit.reason and f"#{action.id}" in audit.reason
    _close_cleanly(db, run)
    assert run.status == "closed"                         # the carry does not stop the lock
    # Only 100 of the 250 came off the pay, so the entry is not recorded as deducted.
    assert action.payroll_applied_at is None
    db.flush()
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
    # The money was collected, so the record says so: the November entry is applied and the audit names the run.
    assert action.payroll_applied_at is not None
    db.flush()
    collected = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_carried_sanction_collected"))
    assert collected is not None and "E1" in collected.reason and "150" in collected.reason
    assert f"#{december.id}" in collected.reason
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


def test_the_audit_numbers_come_from_the_live_figures_not_a_stale_net(db):
    """A stored net behind the figures must not make the audit claim a different amount was carried."""
    run, item, action = _carry_setup(db)
    item.net_pay = D("6100.00")          # stale: the figures say 6000, the payment was 5900
    db.flush()
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    assert D(item.carried_out_amount) == D("150.00")      # the real carry
    assert D(item.net_pay) == D("5900.00")                # never below what was paid
    db.flush()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_paid_item_deduction_carried"))
    assert "100" in audit.reason and "150" in audit.reason
    assert "250 is carried" not in audit.reason


def _run_with_scheduled_installment(db, amount="1000"):
    """A November run whose item holds the month's scheduled installment, then approved."""
    adv = _schedule_installment(db, amount)
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _item(db, run)
    assert D(item.advance_deduction) == D(amount)
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    return run, item, adv


def test_a_late_reduced_installment_returns_the_difference_to_the_advance_balance(db):
    """1000 held, 900 scheduled after the approval: the 100 goes back onto the advance's own balance.

    Mo, 8 Dec 2026, through Main: the installment records what the payroll actually took, the balance left on the
    advance falls by the difference, and no reward is approved automatically.
    """
    run, item, adv = _run_with_scheduled_installment(db)
    db.execute(update(AdvanceInstallment).values(amount=D("900.00")))
    db.flush()
    pw.close_payroll_run(db, run, "fin")
    assert run.status == "closed"
    row = db.scalar(select(AdvanceInstallment))
    assert row.status == "applied"
    assert D(row.amount) == D("1000.00")                    # the row records what the payroll took
    assert db.scalar(select(StaffAction)) is None           # no automatic reward anywhere
    db.flush()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "advance_difference_credited_to_balance"))
    assert audit is not None and "100" in audit.reason and f"#{row.id}" in audit.reason
    # December takes nothing and pays nothing extra: the advance is settled.
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    pw.refresh_draft_for_month(db, DEC, "hr")
    dec_item = _item(db, december)
    assert D(dec_item.staff_reward_amount or 0) == D("0.00")
    assert D(dec_item.advance_deduction or 0) == D("0.00")


def test_a_difference_bigger_than_the_whole_balance_waits_as_a_draft_reward(db):
    """The close never stops for it: the balance goes to zero and the rest waits as a draft reward for HR."""
    run, item, adv = _run_with_scheduled_installment(db)
    item.advance_deduction = D("1300.00")                   # the pay took 300 more than the whole advance
    db.flush()
    pw.close_payroll_run(db, run, "fin")
    assert run.status == "closed"
    reward = db.scalar(select(StaffAction).where(StaffAction.kind == "reward"))
    assert reward is not None
    assert (D(reward.amount), reward.status, reward.payroll_month, reward.retroactive_for_month) == (
        D("300.00"), "draft", DEC, NOV)                     # a draft: HR decides, never automatic
    assert reward.approved_at is None and reward.approved_by is None
    assert reward.title == pw.EXCESS_ADVANCE_TITLE
    assert reward.reason == pw.EXCESS_ADVANCE_REASON
    db.flush()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_advance_excess_reward_drafted"))
    assert audit is not None and "300" in audit.reason and f"#{reward.id}" in audit.reason
    # December does not pay it until HR approves.
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    pw.refresh_draft_for_month(db, DEC, "hr")
    assert D(_item(db, december).staff_reward_amount or 0) == D("0.00")
    assert reward.status == "draft"


def test_a_late_increased_installment_waits_for_hr_approval_next_month(db):
    """1000 held, 1100 scheduled: the 100 owed becomes a draft deduction next month, visible and unapproved."""
    run, item, adv = _run_with_scheduled_installment(db)
    db.execute(update(AdvanceInstallment).values(amount=D("1100.00")))
    db.flush()
    pw.close_payroll_run(db, run, "fin")
    assert run.status == "closed"
    deduction = db.scalar(select(StaffAction).where(StaffAction.kind == "sanction"))
    assert deduction is not None
    assert (D(deduction.amount), deduction.status, deduction.payroll_month, deduction.retroactive_for_month) == (
        D("100.00"), "draft", DEC, NOV)
    assert deduction.approved_at is None and deduction.payroll_run_id is None
    assert deduction.title == pw.CARRIED_ADVANCE_TITLE
    assert deduction.reason == pw.CARRIED_ADVANCE_REASON
    # December does not take it until HR approves it.
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    pw.refresh_draft_for_month(db, DEC, "hr")
    assert D(_item(db, december).staff_sanction_amount or 0) == D("0.00")
    assert deduction.status == "draft"                      # still waiting, never lost
    deduction.status = "approved"
    deduction.approved_by = "hr"
    deduction.approved_at = datetime.utcnow()
    db.flush()
    pw.refresh_draft_for_month(db, DEC, "hr")
    assert D(_item(db, december).staff_sanction_amount) == D("100.00")
    assert D(_item(db, december).net_pay) == D("5900.00")


def test_the_owner_example_a_thousand_reduced_to_eight_hundred_lowers_the_balance_by_two_hundred(db):
    """The example Mo gave (8 Dec 2026, through Main): an installment of 1,000 deducted and adjusted to 800 leaves
    the advance balance 200 lower, the coming installments equal to it, and no reward paid back."""
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 20), payroll_month=NOV, amount=D("3000"),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="t", paid_by="t",
                         paid_at=datetime.utcnow())
    db.add(adv)
    db.flush()
    for number, month in enumerate((NOV, DEC, JAN), start=1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=number, amount=D("1000.00"),
                                  payroll_month=month, scheduled_payment_date=date(2026, 12, 5),
                                  status="scheduled", created_at=datetime.utcnow()))
    db.flush()
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _item(db, run)
    assert D(item.advance_deduction) == D("1000.00")
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    db.execute(update(AdvanceInstallment).where(AdvanceInstallment.payroll_month == NOV).values(amount=D("800.00")))
    db.flush()
    pw.close_payroll_run(db, run, "fin")
    assert run.status == "closed"
    nov = db.scalar(select(AdvanceInstallment).where(AdvanceInstallment.payroll_month == NOV))
    assert nov.status == "applied" and D(nov.amount) == D("1000.00")   # records what the payroll took
    applied = D(str(db.scalar(select(func.coalesce(func.sum(AdvanceInstallment.amount), 0)).where(
        AdvanceInstallment.advance_request_id == adv.id, AdvanceInstallment.status == "applied"))))
    assert applied == D("1000.00")
    assert D(adv.amount) - applied == D("2000.00")                      # the balance fell by the 200
    coming = db.scalars(select(AdvanceInstallment).where(AdvanceInstallment.status == "scheduled")
                        .order_by(AdvanceInstallment.installment_number)).all()
    assert [D(row.amount) for row in coming] == [D("1000.00"), D("1000.00")]   # equal to the balance
    assert db.scalar(select(StaffAction)) is None
    db.flush()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "advance_difference_credited_to_balance"))
    assert audit is not None and "200" in audit.reason


def test_the_carried_advance_row_is_in_the_catalog_in_three_languages(db):
    """The row shows in an Arabic-first table, so its title and reason are catalog entries, not code sentences."""
    from app.i18n import EN, ZH
    assert pw.CARRIED_ADVANCE_TITLE in EN and pw.CARRIED_ADVANCE_TITLE in ZH
    assert pw.CARRIED_ADVANCE_REASON in EN and pw.CARRIED_ADVANCE_REASON in ZH
    assert EN[pw.CARRIED_ADVANCE_TITLE] != pw.CARRIED_ADVANCE_TITLE


@pytest.fixture
def production_db():
    """The production shape: a session with autoflush off, as app/db.py builds it."""
    from sqlalchemy.orm import sessionmaker
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False)
    with factory() as s:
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


def _three_installments(db, amounts):
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 20), payroll_month=NOV, amount=D("1000"),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="t", paid_by="t",
                         paid_at=datetime.utcnow())
    db.add(adv)
    db.flush()
    for number, (month, amount) in enumerate(zip((NOV, DEC, JAN), amounts), 1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=number, amount=D(amount),
                                  payroll_month=month, scheduled_payment_date=date(2026, 12, 5),
                                  status="scheduled", created_at=datetime.utcnow()))
    db.flush()
    return adv


def test_the_ai_command_path_closes_the_month_with_the_same_numbers(tmp_path, monkeypatch):
    """Main, 9 Dec 2026: close_payroll_run has three callers - the button (app/main.py), the register flow and the AI
    command path. Passing a session to execute_plan takes the nullcontext branch and never opens SessionLocal, so it
    proves nothing about the path it is named for. This one calls execute_plan without a session, so
    SessionLocal.begin() runs, with app.ai_agent.SessionLocal pointed at a database of this test's own, and it pins the
    production session shape first: autoflush off, the same as app/db.py."""
    from sqlalchemy.orm import sessionmaker

    import app.ai_agent as ai_agent
    from app.ai_agent import execute_plan
    from app.db import SessionLocal

    assert SessionLocal.kw.get("autoflush") is False        # the shape the app really runs on
    engine = create_engine(f"sqlite:///{tmp_path / 'ai_close.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(ai_agent, "SessionLocal", factory)
    with factory() as db:
        dep = Department(name="Reception")
        db.add(dep)
        db.flush()
        db.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                        basic_salary=D("6000"), daily_hours=D("8"),
                        sync_uid="11111111-1111-4111-8111-111111111111"))
        db.add(AttendanceMonth(period_start=NOV, period_end=date(2026, 11, 30), status="approved", created_by="hr",
                               program_import_batch_id=1, fingerprint_import_batch_id=1))
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=None, start_reason="s"))
        db.flush()
        run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
        _three_installments(db, ("400", "375", "375"))
        pw.refresh_draft_for_month(db, NOV, "hr")
        pw.capture_reviewed_figures(db, run, "hr")
        pw.approve_payroll_run(db, run, "hr")
        november = db.scalars(select(AdvanceInstallment).order_by(AdvanceInstallment.installment_number)).first()
        november.amount = D("250.00")
        db.commit()
        run_id = run.id
    execute_plan({"action": "close_payroll_run", "payroll_run_id": run_id}, "hr")
    with factory() as db:
        rows = db.scalars(select(AdvanceInstallment).order_by(AdvanceInstallment.installment_number)).all()
        assert [D(row.amount) for row in rows] == [D("400.00"), D("225.00"), D("375.00")]
        assert rows[0].status == "applied" and rows[1].status == "scheduled"
        reduced = db.scalars(select(AuditLog).where(
            AuditLog.action == "advance_difference_credited_to_balance")).all()
        assert reduced and "225.00" in reduced[0].reason


def test_a_difference_bigger_than_the_balance_leaves_the_row_alone_on_a_production_session(production_db):
    """Main, 9 Dec 2026: when the whole advance is already applied the difference has no room to go back onto.
    Without the flush the balance reads the 1,000 the row still carries in the database instead of the 0 left after
    it was applied, so the row is raised to 1,300 on a 1,000 advance: the employee is charged money the advance never
    had. With the flush the row records the 1,000 the payroll took and the 300 waits as a draft reward for HR."""
    db = production_db
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 20), payroll_month=NOV, amount=D("1000"),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="t", paid_by="t",
                         paid_at=datetime.utcnow())
    db.add(adv)
    db.flush()
    db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=D("1000.00"),
                              payroll_month=NOV, scheduled_payment_date=date(2026, 12, 5),
                              status="scheduled", created_at=datetime.utcnow()))
    db.flush()
    pw.refresh_draft_for_month(db, NOV, "hr")
    item = _item(db, run)
    assert D(item.advance_deduction) == D("1000.00")
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    item.advance_deduction = D("1300.00")                  # the pay took 300 more than the whole advance
    db.flush()
    pw.close_payroll_run(db, run, "fin")
    assert run.status == "closed"
    row = db.scalar(select(AdvanceInstallment))
    assert row.status == "applied"
    assert D(row.amount) == D("1000.00")                    # not 1,300: the balance was already zero
    assert not _audits(db, "advance_difference_credited_to_balance")
    reward = db.scalar(select(StaffAction).where(StaffAction.kind == "reward"))
    assert (D(reward.amount), reward.status, reward.payroll_month) == (D("300.00"), "draft", DEC)
    assert reward.approved_at is None and reward.approved_by is None
    assert _audits(db, "payroll_advance_excess_reward_drafted")


def test_coming_installments_are_reduced_on_a_production_session(production_db):
    """Main, 9 Dec 2026, measured on PostgreSQL: the difference returns to the balance but the coming installments do
    not shrink, so the employee pays it twice. A 1,000 advance on 400 / 375 / 375 closed November at 400 and left
    December at 375, so 1,150 was collected on a 1,000 advance. The session here is the production shape
    (autoflush=False): the installment status change is still pending when the loop reads the balance, so without a
    flush the balance reads 1,000 and no excess is found. This test fails on the code before that flush."""
    db = production_db
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _item(db, run)
    _three_installments(db, ("400", "375", "375"))
    pw.refresh_draft_for_month(db, NOV, "hr")
    assert D(item.advance_deduction) == D("400.00")
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")
    # The schedule was revised after the approval, so the approved item still holds 400 while November now records
    # 250: closing owes the advance a difference of 150 and the coming installments have to fit what is left of it.
    november = db.scalars(select(AdvanceInstallment).order_by(AdvanceInstallment.installment_number)).first()
    november.amount = D("250.00")
    db.flush()
    pw.close_payroll_run(db, run, "fin")
    rows = db.scalars(select(AdvanceInstallment).order_by(AdvanceInstallment.installment_number)).all()
    # The coming installment is the defect: it stayed at 375 without the flush and reads 225 with it.
    assert D(rows[1].amount) == D("225.00")
    assert rows[0].status == "applied" and rows[1].status == "scheduled" and rows[2].status == "scheduled"
    reduced = _audits(db, "advance_difference_credited_to_balance")
    assert reduced, "no credited-difference row was written"
    assert "coming installments reduced" in (reduced[0].reason or "") and "225.00" in reduced[0].reason
    assert not db.scalars(select(StaffAction).where(StaffAction.kind == "reward")).all()
    # Measured on both engines with this setup (approve first, then revise): SQLite and PostgreSQL give the same rows,
    # so the advance is collected once and the month's own row records what the payroll took.
    assert D(rows[0].amount) == D("400.00")
    assert sum(D(row.amount) for row in rows) == D("1000.00")


def test_an_entry_added_before_the_screen_is_recorded_is_not_a_change_on_a_production_session(production_db):
    """Main, 9 Dec 2026: the watermark is only as good as the database's view. An entry added in the same request and
    not yet flushed is invisible to the two max() queries, so its id sits above the watermark and the approval refuses
    a change nobody made - a refusal HR cannot get past. The flush lives inside _seen_entry_keys for that reason, and
    this test adds the entry without flushing it."""
    db = production_db
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    db.add(StaffAction(employee_id=1, kind="reward", category="financial_reward", title="extra", is_financial=True,
                       amount=D("50.00"), payroll_month=NOV, reason="r", status="approved", created_by="hr",
                       approved_by="hr", approved_at=datetime.utcnow(), acknowledgement_status="pending"))
    # deliberately not flushed: the watermark has to flush it itself
    pw.capture_reviewed_figures(db, run, "hr")
    pw.approve_payroll_run(db, run, "hr")           # must not raise PayrollFiguresChangedError
    assert run.status == "approved"
    assert D(_item(db, run).staff_reward_amount or 0) == D("50.00")


def test_a_collection_that_only_paid_the_loan_leaves_the_sanction_unapplied(db):
    """HYP-1: the carried amount is the month's whole shortfall, so a collection that covered the advance is not
    sanction money. The sanction used to be marked applied with money that paid a loan."""
    november = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    nov_item = _item(db, november)
    nov_item.staff_sanction_amount = D("2000.00")
    nov_item.carried_out_amount = D("5000.00")      # 3000 of an advance + 2000 of sanction
    nov_item.net_pay = D("0.00")
    november.status = "closed"
    db.flush()
    action = StaffAction(employee_id=1, kind="sanction", category="synthetic", title="Synthetic sanction",
                         is_financial=True, amount=D("2000"), payroll_month=NOV, reason="synthetic",
                         status="approved", created_by="t", payroll_run_id=november.id)
    db.add(action)
    db.flush()
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    dec_item = _item(db, december)
    dec_item.carried_in_deduction = D("5000.00")
    dec_item.carried_out_amount = D("2000.00")      # this month collected 3000: the advance only
    db.flush()
    assert pw._record_carried_sanction_collection(db, december, [dec_item], "fin", datetime.utcnow()) == 0
    assert action.payroll_applied_at is None, "the sanction was not collected, so it is not applied"
    assert _audits(db, "payroll_carried_sanction_collected") == []
    # The next collection covers the rest of the shortfall, so the sanction money did arrive.
    dec_item.carried_out_amount = D("0.00")
    db.flush()
    assert pw._record_carried_sanction_collection(db, december, [dec_item], "fin", datetime.utcnow()) == 1
    assert action.payroll_applied_at is not None
    collected = _audits(db, "payroll_carried_sanction_collected")
    assert len(collected) == 1 and "2000" in collected[0].reason


def test_an_unapplied_entry_leaves_the_locked_month_and_is_collected_next_month(db):
    """HYP-2: an entry the closing month could not deduct is detached from that run and waits, with its original
    month, for the month that collects the carried amount. It is not charged a second time."""
    run, item, action = _carry_setup(db)
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    _close_cleanly(db, run)
    assert action.payroll_applied_at is None
    assert action.payroll_run_id is None, "it must not stay pinned to the run that could not apply it"
    assert action.payroll_month == NOV and action.retroactive_for_month == NOV
    db.flush()
    moved = db.scalar(select(AuditLog).where(AuditLog.action == "sanction_month_moved"))
    assert moved is not None and f"#{action.id}" in moved.reason and "E1" in moved.reason
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    dec_item = _item(db, december)
    assert D(dec_item.carried_in_deduction) == D("150.00")
    assert D(dec_item.staff_sanction_amount) == D("0.00"), "the money is already the carried-in deduction"
    _close_cleanly(db, december)
    assert action.payroll_applied_at is not None
    assert _audits(db, "payroll_carried_sanction_collected")


def test_a_sanction_entered_after_a_reopen_cannot_vanish_into_a_paid_next_month(db):
    """Main, 10 Dec 2026, from Grok's run on 0d52d2f2: the money must not disappear.

    November is paid 5900 of its 6000, December opens on a carry of 0.00 and is paid too, November is reopened, and a
    250 sanction is then approved in November, which leaves 150 carried out. The paid December item can never take that
    150 - its carried_in_deduction was written once, when it was created - so the approval has to refuse rather than
    close the month and lose the amount with no debt and no applied entry.
    """
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    item = _pay(db, run, "5900.00")                       # 100 of the 6000 left unpaid
    _close_cleanly(db, run)
    assert D(item.carried_out_amount) == D("0.00")        # nothing carried out when November closed
    _month(db, DEC, date(2026, 12, 31), 2)
    december = pw.create_payroll_run(db, year=2026, month=12, actor="hr")
    dec_item = _item(db, december)
    assert D(dec_item.carried_in_deduction) == D("0.00")
    _pay(db, december, "5850.00")                         # December is paid as well
    pw.reopen_payroll_run(db, run, "hr", "synthetic reopen")
    action = StaffAction(employee_id=1, kind="sanction", category="synthetic", title="Synthetic sanction",
                         is_financial=True, amount=D("250"), payroll_month=NOV, reason="synthetic",
                         status="approved", created_by="t")
    db.add(action)
    db.flush()
    assert pw.refresh_draft_for_month(db, NOV, "hr") == 1
    assert D(item.carried_out_amount) == D("150.00")      # 150 has nowhere to go in the paid December item
    # HR opens the month and approves it, as the screen does: the review records the figures it shows.
    pw.capture_reviewed_figures(db, run, "hr")
    with pytest.raises(ValueError, match="later month must be recreated"):
        pw.approve_payroll_run(db, run, "hr")
    assert action.payroll_applied_at is None, "nothing was collected, so the entry must not read as deducted"
