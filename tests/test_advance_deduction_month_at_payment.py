"""The first installment month follows the REAL payment date HR enters (Mo's text of 27 Nov 2026 23:51:32, read in
meaning, relayed by Main); window through the whole 5th of the next month, then current month with reason and label.
Synthetic data only."""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.advance_workflow import approve_advance, mark_advance_paid
from app.db import SessionLocal
from app.models import AdvanceInstallment, AdvanceRequest, AuditLog, Department, Employee, PayrollRun

_CREATED = []
_RUNS = []


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL session_replication_role = replica"))
        for run_id in _RUNS:
            db.execute(text("DELETE FROM payroll_items WHERE payroll_run_id = :r"), {"r": run_id})
            db.execute(text("DELETE FROM audit_logs WHERE entity_type='payroll_run' AND entity_id = :r"), {"r": str(run_id)})
            db.execute(text("DELETE FROM payroll_runs WHERE id = :r"), {"r": run_id})
        for request_id, employee_id, dept_id in _CREATED:
            db.execute(text("DELETE FROM audit_logs WHERE entity_type='advance_request' AND entity_id = :r"), {"r": str(request_id)})
            db.execute(text("DELETE FROM audit_logs WHERE entity_type='advance_installment' AND entity_id IN (SELECT CAST(id AS varchar) FROM advance_installments WHERE advance_request_id = :r)"), {"r": request_id})
            db.execute(text("DELETE FROM advance_installments WHERE advance_request_id = :r"), {"r": request_id})
            db.execute(text("DELETE FROM advance_requests WHERE id = :r"), {"r": request_id})
            db.execute(text("DELETE FROM employees WHERE id = :e"), {"e": employee_id})
            db.execute(text("DELETE FROM departments WHERE id = :d"), {"d": dept_id})
    _CREATED.clear()
    _RUNS.clear()


def _approved(kind="installment", count=3, amount="3000", request_date=date(2031, 11, 16)):
    code = "PAYM-" + uuid4().hex[:8]
    with SessionLocal.begin() as db:
        dept = Department(name="Pay month " + code, active=True)
        db.add(dept)
        db.flush()
        employee = Employee(code=code, full_name="Synthetic " + code, department_id=dept.id, position="P",
                            hire_date=date(2026, 1, 1), status="active",
                            basic_salary=Decimal("10000"), daily_hours=Decimal("8"))
        db.add(employee)
        db.flush()
        request = AdvanceRequest(employee_id=employee.id, request_date=request_date,
                                 payroll_month=date(request_date.year, request_date.month, 1),
                                 amount=Decimal(amount), advance_type=kind, salary_basis=Decimal("10000"),
                                 reason="synthetic", status="pending", created_by="synthetic")
        db.add(request)
        db.flush()
        _CREATED.append((request.id, employee.id, dept.id))
        approve_advance(db, request, "synthetic", count)
        return request.id


def _months(request_id):
    with SessionLocal() as db:
        rows = db.scalars(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == request_id)
                          .order_by(AdvanceInstallment.installment_number)).all()
        return [(r.payroll_month, r.scheduled_payment_date, Decimal(r.amount)) for r in rows]


def _pay(request_id, paid_on, today, reason=None, delay=0):
    with SessionLocal.begin() as db:
        return mark_advance_paid(db, db.get(AdvanceRequest, request_id), "synthetic",
                                 paid_on=paid_on, reason=reason, today=today, start_delay_months=delay)


def _row(request_id):
    with SessionLocal() as db:
        r = db.get(AdvanceRequest, request_id)
        return r.status, r.payroll_month, r.paid_date, r.retroactive_for_month, r.late_payment_reason


def test_before_payment_schedule_follows_request_then_payment_date_decides():
    rid = _approved()
    assert _months(rid)[0][0] == date(2031, 11, 1)
    _pay(rid, date(2031, 11, 28), date(2031, 11, 28))
    rows = _months(rid)
    assert [r[0] for r in rows] == [date(2031, 11, 1), date(2031, 12, 1), date(2032, 1, 1)]
    assert rows[0][1] == date(2031, 12, 5)
    assert sum(r[2] for r in rows) == Decimal("3000.00")


@pytest.mark.parametrize("paid,today", [(date(2031, 12, 2), date(2031, 12, 2)), (date(2031, 12, 5), date(2031, 12, 6))])
def test_paid_in_december_is_december_even_when_recorded_later(paid, today):
    rid = _approved()
    assert _pay(rid, paid, today) == date(2031, 12, 1)
    st, month, pdate, retro, reason = _row(rid)
    assert (st, pdate, retro) == ("paid", paid, None)


def test_payment_in_november_recorded_through_the_5th_stays_november_without_label():
    rid = _approved()
    assert _pay(rid, date(2031, 11, 25), date(2031, 12, 5)) == date(2031, 11, 1)
    st, month, pdate, retro, reason = _row(rid)
    assert (month, retro, reason) == (date(2031, 11, 1), None, None)
    assert _months(rid)[0][0] == date(2031, 11, 1)


def test_after_the_5th_needs_a_reason_and_goes_to_the_current_month_with_label():
    rid = _approved()
    with pytest.raises(ValueError, match="reason is required"):
        _pay(rid, date(2031, 11, 25), date(2031, 12, 6))
    assert _row(rid)[0] == "approved"
    assert _pay(rid, date(2031, 11, 25), date(2031, 12, 6), reason="forgotten") == date(2031, 12, 1)
    st, month, pdate, retro, reason = _row(rid)
    assert (month, pdate, retro, reason) == (date(2031, 12, 1), date(2031, 11, 25), date(2031, 11, 1), "forgotten")
    rows = _months(rid)
    assert [r[0] for r in rows] == [date(2031, 12, 1), date(2032, 1, 1), date(2032, 2, 1)]
    assert rows[0][1] == date(2032, 1, 5)


def test_future_date_and_date_before_request_are_refused():
    rid = _approved()
    with pytest.raises(ValueError, match="future"):
        _pay(rid, date(2031, 12, 3), date(2031, 12, 2))
    with pytest.raises(ValueError, match="before the request"):
        _pay(rid, date(2031, 11, 15), date(2031, 12, 2))
    assert _row(rid)[0] == "approved"


def test_closed_run_is_a_hard_lock_even_inside_the_window():
    rid = _approved(count=2, amount="1000")
    with SessionLocal.begin() as db:
        run = PayrollRun(period_start=date(2031, 11, 1), period_end=date(2031, 11, 30), pay_date=date(2031, 12, 5),
                         status="closed", created_by="synthetic")
        db.add(run)
        db.flush()
        _RUNS.append(run.id)
    with pytest.raises(ValueError, match="reason is required"):
        _pay(rid, date(2031, 11, 29), date(2031, 12, 3))
    _pay(rid, date(2031, 11, 29), date(2031, 12, 3), reason="run already closed")
    assert _row(rid)[3] == date(2031, 11, 1)
    assert [r[0] for r in _months(rid)] == [date(2031, 12, 1), date(2032, 1, 1)]


def test_year_end_rolls_over():
    rid = _approved(count=2, amount="1000")
    _pay(rid, date(2031, 12, 30), date(2031, 12, 30))
    assert [r[0] for r in _months(rid)] == [date(2031, 12, 1), date(2032, 1, 1)]


def test_used_installments_are_never_moved():
    rid = _approved(count=2, amount="1000")
    with SessionLocal.begin() as db:
        row = db.scalars(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == rid)).first()
        row.status = "applied"
    with pytest.raises(ValueError, match="already used"):
        _pay(rid, date(2031, 12, 2), date(2031, 12, 2))
    assert _row(rid)[0] == "approved"


def test_regular_advance_cap_is_checked_in_the_real_deduction_month():
    rid = _approved(kind="regular", count=1, amount="2500")
    other = _approved(kind="regular", count=1, amount="2500", request_date=date(2031, 12, 16))
    with SessionLocal.begin() as db:
        db.get(AdvanceRequest, rid).employee_id = db.get(AdvanceRequest, other).employee_id
    with pytest.raises(ValueError, match="limit"):
        _pay(rid, date(2031, 12, 3), date(2031, 12, 3))
    st, month, *_ = _row(rid)
    assert (st, month) == ("approved", date(2031, 11, 1))


def test_installment_advance_may_start_later_never_earlier():
    rid = _approved()
    assert _pay(rid, date(2031, 12, 2), date(2031, 12, 2), delay=2) == date(2032, 2, 1)
    rows = _months(rid)
    assert [r[0] for r in rows] == [date(2032, 2, 1), date(2032, 3, 1), date(2032, 4, 1)]
    assert rows[0][1] == date(2032, 3, 5)
    assert _row(rid)[3] is None


def test_delay_counts_from_the_placed_month_in_the_closed_month_case():
    rid = _approved()
    assert _pay(rid, date(2031, 11, 25), date(2031, 12, 8), reason="late", delay=1) == date(2032, 1, 1)
    assert _row(rid)[3] == date(2031, 11, 1)


@pytest.mark.parametrize("delay", [-1, 3])
def test_delay_out_of_range_is_refused(delay):
    rid = _approved()
    with pytest.raises(ValueError, match="between 0 and 2"):
        _pay(rid, date(2031, 12, 2), date(2031, 12, 2), delay=delay)
    assert _row(rid)[0] == "approved"


def test_regular_advance_cannot_start_later():
    rid = _approved(kind="regular", count=1, amount="1000")
    with pytest.raises(ValueError, match="Only an installment"):
        _pay(rid, date(2031, 11, 20), date(2031, 11, 20), delay=1)
    assert _row(rid)[0] == "approved"


def test_closed_current_month_run_sends_a_current_month_payment_to_the_next_month_with_label():
    rid = _approved(count=2, amount="1000")
    with SessionLocal.begin() as db:
        run = PayrollRun(period_start=date(2031, 12, 1), period_end=date(2031, 12, 31), pay_date=date(2032, 1, 5),
                         status="closed", created_by="synthetic")
        db.add(run)
        db.flush()
        _RUNS.append(run.id)
    with pytest.raises(ValueError, match="reason is required"):
        _pay(rid, date(2031, 12, 10), date(2031, 12, 20))
    assert _pay(rid, date(2031, 12, 10), date(2031, 12, 20), reason="December run already closed") == date(2032, 1, 1)
    assert _row(rid)[3] == date(2031, 12, 1)


def _draft_with_item(employee_id, month=date(2031, 12, 1), end=date(2031, 12, 28)):
    from app.models import PayrollItem
    from app.payroll_workflow import recompute_payroll_item
    with SessionLocal.begin() as db:
        run = PayrollRun(period_start=month, period_end=end, pay_date=end, status="draft", created_by="synthetic")
        db.add(run)
        db.flush()
        _RUNS.append(run.id)
        item = PayrollItem(payroll_run_id=run.id, employee_id=employee_id, employee_code_snapshot="X",
                           employee_name_snapshot="X", department_name_snapshot="X", position_snapshot="P",
                           salary_basis=Decimal("10000"), base_salary=Decimal("10000"), daily_hours=Decimal("8"),
                           net_pay=Decimal("0.00"))
        db.add(item)
        db.flush()
        recompute_payroll_item(item, run)
        return run.id, Decimal(item.net_pay)


def _employee_of(rid):
    with SessionLocal() as db:
        return db.get(AdvanceRequest, rid).employee_id


def test_installment_paid_while_the_month_is_a_draft_stays_in_the_payment_month():
    # Mo, 2 Dec 2026 18:45 (replaces the 28 Nov "next run" rule): paid in December means December payroll,
    # even though December's draft is already prepared. The draft takes the installment in.
    from app.models import PayrollItem
    rid = _approved(count=2, amount="1000")
    run_id, before = _draft_with_item(_employee_of(rid))
    assert _pay(rid, date(2031, 12, 3), date(2031, 12, 3)) == date(2031, 12, 1)
    assert _row(rid)[1] == date(2031, 12, 1)
    assert [m for m, _, _ in _months(rid)] == [date(2031, 12, 1), date(2032, 1, 1)]
    with SessionLocal() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert Decimal(item.advance_deduction) == Decimal("500.00")
        assert Decimal(item.net_pay) == before - Decimal("500.00")
        reason = db.scalars(select(AuditLog.reason).where(AuditLog.action == "advance_paid",
                                                          AuditLog.entity_id == str(rid))).one()
        assert "already prepared" not in reason and "next run" not in reason


def test_regular_advance_paid_while_the_month_is_a_draft_is_deducted_in_the_payment_month():
    rid = _approved(kind="regular", count=1, amount="1000")
    _draft_with_item(_employee_of(rid))
    assert _pay(rid, date(2031, 12, 3), date(2031, 12, 3)) == date(2031, 12, 1)
    assert [m for m, _, _ in _months(rid)] == [date(2031, 12, 1)]


def test_without_a_prepared_run_the_first_installment_stays_in_the_payment_month():
    rid = _approved(count=2, amount="1000")
    assert _pay(rid, date(2031, 12, 3), date(2031, 12, 3)) == date(2031, 12, 1)


def test_prepared_runs_do_not_push_the_first_installment_and_the_hr_delay_still_applies():
    rid = _approved(count=2, amount="1000")
    emp = _employee_of(rid)
    _draft_with_item(emp)
    _draft_with_item(emp, month=date(2032, 1, 1), end=date(2032, 1, 28))
    assert _pay(rid, date(2031, 12, 3), date(2031, 12, 3), delay=2) == date(2032, 2, 1)   # HR picks +2: unchanged rule
    assert [m for m, _, _ in _months(rid)] == [date(2032, 2, 1), date(2032, 3, 1)]


def test_a_draft_of_another_month_does_not_move_the_installment():
    rid = _approved(count=2, amount="1000")
    _draft_with_item(_employee_of(rid), month=date(2031, 11, 1), end=date(2031, 11, 28))
    assert _pay(rid, date(2031, 12, 3), date(2031, 12, 3)) == date(2031, 12, 1)


def test_installment_of_an_employee_without_an_item_moves_to_the_next_month_when_the_run_is_approved():
    from app.models import AdvanceInstallment
    from app.payroll_workflow import move_left_out_entries_to_next_month
    rid = _approved(count=3, amount="3000")
    assert _pay(rid, date(2031, 12, 3), date(2031, 12, 3)) == date(2031, 12, 1)
    with SessionLocal.begin() as db:
        run = PayrollRun(period_start=date(2031, 12, 1), period_end=date(2031, 12, 28), pay_date=date(2031, 12, 28),
                         status="draft", created_by="synthetic")
        db.add(run)
        db.flush()
        _RUNS.append(run.id)
        rows = db.scalars(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == rid)
                          .order_by(AdvanceInstallment.installment_number)).all()
        assert [r.payroll_month for r in rows] == [date(2031, 12, 1), date(2032, 1, 1), date(2032, 2, 1)]
        assert move_left_out_entries_to_next_month(db, run, "synthetic") == 1
        db.flush()
        assert rows[0].status == "cancelled"
        assert (rows[1].status, Decimal(rows[1].amount)) == ("scheduled", Decimal("2000.00"))
        assert move_left_out_entries_to_next_month(db, run, "synthetic") == 0
