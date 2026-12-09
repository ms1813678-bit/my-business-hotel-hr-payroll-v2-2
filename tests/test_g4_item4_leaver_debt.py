"""Item 4 step 2: leaver debt (SQLite). Rule: all unpaid advance parts are deducted from the last payroll item; what the dues could not cover
is a debt at close; the settlement stays open until it is paid. Synthetic data. WRITER DEFAULTS: cash/bank transfer, no write-off."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.employee_debts import open_debt_total, record_debt_payment, remaining, settlement_can_finalize
from app.models import (AdvanceInstallment, AdvanceRequest, AttendanceMonth, AuditLog, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, PayrollItem)
import app.payroll_workflow as pw

pytestmark = pytest.mark.usefixtures("after_month_end")


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng, autoflush=False) as s:
        dep = Department(name="Reception")
        s.add(dep); s.flush()
        s.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                       basic_salary=D("6000"), daily_hours=D("8"), sync_uid="11111111-1111-4111-8111-111111111111"))
        s.add(Employee(code="E2", full_name="B", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                       basic_salary=D("6000"), daily_hours=D("8"), sync_uid="22222222-2222-4222-8222-222222222222"))
        s.add(AttendanceMonth(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), status="approved",
                              created_by="hr", program_import_batch_id=1, fingerprint_import_batch_id=1))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 11, 20), start_reason="s"))
        s.add(EmployeeServicePeriod(employee_id=2, start_date=date(2025, 1, 1), end_date=None, start_reason="s"))
        s.flush()
        yield s


def advance(db, emp, parts, months):
    adv = AdvanceRequest(employee_id=emp, request_date=date(2026, 8, 18), payroll_month=date(2026, 8, 1), amount=D(parts) * len(months),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="t", paid_by="t", paid_at=datetime.utcnow())
    db.add(adv); db.flush()
    for n, m in enumerate(months, start=1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=n, amount=D(parts), payroll_month=m,
                                  scheduled_payment_date=date(m.year, m.month, 5), status="scheduled", created_at=datetime.utcnow()))
    db.flush()
    return adv


NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


def item_of(db, run, emp):
    return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id, PayrollItem.employee_id == emp))


def closed(db):
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")
    return run


def _settlement_can_finalize(db, employee_id):
    """The session runs with autoflush off, so a payment just recorded must be flushed before the count is read."""
    db.flush()
    return settlement_can_finalize(db, employee_id)


def test_shortfall_becomes_debt_and_all_parts_are_applied(db):
    adv = advance(db, 1, "5000", [NOV, DEC, JAN])
    run = closed(db)
    it = item_of(db, run, 1)
    assert (it.advance_deduction, it.net_pay) == (D("15000.00"), D("0.00"))
    db.flush()
    debt = db.scalar(select(EmployeeDebt))
    assert (debt.employee_id, debt.payroll_item_id, debt.amount, debt.status) == (1, it.id, it.carried_out_amount, "open")
    assert debt.amount > 0
    assert {i.status for i in db.scalars(select(AdvanceInstallment)).all()} == {"applied"}
    assert adv.status == "deducted"
    assert not _settlement_can_finalize(db, 1) and open_debt_total(db, 1) == debt.amount
    assert "employee_debt_created" in [a.action for a in db.scalars(select(AuditLog))]


def test_no_debt_when_dues_cover_everything(db):
    advance(db, 1, "100", [NOV, DEC, JAN])
    closed(db)
    db.flush()
    assert db.scalars(select(EmployeeDebt)).all() == []
    assert _settlement_can_finalize(db, 1)


def test_continuing_employee_is_unchanged_only_this_month(db):
    advance(db, 2, "100", [NOV, DEC, JAN])
    run = closed(db)
    assert item_of(db, run, 2).advance_deduction == D("100.00")
    assert sorted(i.status for i in db.scalars(select(AdvanceInstallment)).all()) == ["applied", "scheduled", "scheduled"]


def test_leaver_deduction_ignores_the_cap_basis(db):
    advance(db, 1, "2500", [NOV, DEC, JAN])  # 7500 is above 25% of 6000 = 1500
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    assert item_of(db, run, 1).advance_deduction == D("7500.00")


def test_payments_close_the_debt_and_open_the_settlement(db):
    advance(db, 1, "5000", [NOV, DEC, JAN])
    closed(db)
    db.flush()
    debt = db.scalar(select(EmployeeDebt)); total = debt.amount
    record_debt_payment(db, debt.id, total - D("1.00"), "cash", "fin")
    assert debt.status == "open" and remaining(db, debt) == D("1.00") and not _settlement_can_finalize(db, 1)
    record_debt_payment(db, debt.id, "1.00", "bank_transfer", "fin", "ref-1")
    assert debt.status == "paid" and debt.paid_at is not None and _settlement_can_finalize(db, 1)
    with pytest.raises(ValueError, match="already paid"):
        record_debt_payment(db, debt.id, "1", "cash", "fin")


def test_payment_validation(db):
    advance(db, 1, "5000", [NOV, DEC, JAN])
    closed(db)
    db.flush()
    debt = db.scalar(select(EmployeeDebt))
    for amt, method, msg in (("0", "cash", "positive"), ("-5", "cash", "positive"), (str(debt.amount + 1), "cash", "more than"), ("5", "card", "must be one of")):
        with pytest.raises(ValueError, match=msg):
            record_debt_payment(db, debt.id, amt, method, "fin")
    assert db.scalars(select(AuditLog).where(AuditLog.action == "employee_debt_payment")).all() == []


def test_reopen_drops_unpaid_debt_and_close_rebuilds_it(db):
    advance(db, 1, "5000", [NOV, DEC, JAN])
    run = closed(db)
    db.flush()
    first = db.scalar(select(EmployeeDebt)).amount
    pw.reopen_payroll_run(db, run, "hr", "fix")
    db.flush()  # autoflush is off: the reopen's delete is still pending in the session
    db.flush()
    assert db.scalars(select(EmployeeDebt)).all() == []
    # Main, 9 Dec 2026: a reopen gives the installments back to the schedule instead of reversing them, so the close
    # collects them again and the debt comes back. `reversed` is kept for money actually returned.
    assert {i.status for i in db.scalars(select(AdvanceInstallment)).all()} == {"scheduled"}
    pw.approve_payroll_run(db, run, "hr"); pw.close_payroll_run(db, run, "fin")
    assert db.scalar(select(EmployeeDebt)).amount == first


def test_a_genuinely_reversed_installment_is_never_due_again(db):
    """Main, 9 Dec 2026: `reversed` means the money was actually returned, and such an installment is not due. A
    reopen does not produce it any more, so the two cases stay apart: here November was returned, the close collects
    December and January only, and the returned part is never charged again."""
    advance(db, 1, "5000", [NOV, DEC, JAN])
    returned = db.scalar(select(AdvanceInstallment).where(AdvanceInstallment.payroll_month == NOV))
    returned.status = "reversed"
    returned.reversed_at = datetime.utcnow()
    db.flush()
    run = closed(db)
    it = item_of(db, run, 1)
    assert it.advance_deduction == D("10000.00")                      # December and January, not November
    assert (returned.status, returned.applied_payroll_run_id) == ("reversed", None)
    # 10,000 of dues against a 6,000 net: the whole net is unpaid and carried, and the debt is exactly that net
    assert (D(it.carried_out_amount), db.scalar(select(EmployeeDebt)).amount) == (D("6000.00"), D("6000.00"))


def test_reopen_refused_once_a_payment_exists(db):
    advance(db, 1, "5000", [NOV, DEC, JAN])
    run = closed(db)
    record_debt_payment(db, db.scalar(select(EmployeeDebt)).id, "10", "cash", "fin")
    with pytest.raises(ValueError, match="payment recorded"):
        pw.reopen_payroll_run(db, run, "hr", "fix")
    assert run.status == "closed"


def test_mover_does_not_slide_installments_of_an_ended_service_but_still_moves_for_others(db):
    # employee 1 left in September (no item in November), employee 2 has no item either but is still employed
    db.get(EmployeeServicePeriod, 1).end_date = date(2026, 9, 30)
    db.get(Employee, 2).status = "inactive"
    advance(db, 1, "100", [NOV, DEC]); advance(db, 2, "100", [NOV, DEC])
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    db.query(PayrollItem).filter(PayrollItem.payroll_run_id == run.id, PayrollItem.employee_id == 2).delete()
    db.flush()
    pw._move_left_out_installments(db, run, DEC, "t")
    def mine(employee_id):
        # Sessions run with autoflush off, the way production does: a move the workflow just made is still in the
        # session, so it has to be flushed before this query can see the new month (autoflush review, 9 Dec 2026).
        db.flush()
        return sorted(i.payroll_month for i in db.scalars(select(AdvanceInstallment).join(
            AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id).where(
            AdvanceRequest.employee_id == employee_id, AdvanceInstallment.status != "cancelled")).all())
    assert mine(1) == [NOV, DEC]
    assert mine(2) == [DEC]  # merged: the old rule is kept for him


def test_employee_with_a_later_open_service_period_is_not_a_leaver(db):
    db.add(EmployeeServicePeriod(employee_id=1, start_date=date(2026, 12, 15), end_date=None, start_reason="rehire"))
    db.flush()
    advance(db, 1, "100", [NOV, DEC, JAN])
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    assert item_of(db, run, 1).advance_deduction == D("100.00")


def test_continuing_employee_with_a_carry_gets_no_debt_row(db):
    """His shortfall is carried to the next month by the old rule; only a leaver's shortfall is a debt."""
    advance(db, 2, "7000", [NOV])
    run = closed(db)
    it = item_of(db, run, 2)
    assert it.carried_out_amount > 0 and it.net_pay == D("0.00")
    db.flush()
    assert db.scalars(select(EmployeeDebt)).all() == []
