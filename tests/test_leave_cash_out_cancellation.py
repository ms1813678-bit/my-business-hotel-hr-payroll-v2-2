"""A recorded cash-out is reversed, never deleted: a counter credit, a reason, an audit row.

The receipt is immutable by design and its ledger debit is what every other module verifies, so deleting it would break
the ledger proof. Reversing it credits the days back with its own source key, records who cancelled it and why, and
leaves the debit in place (Main, 10 Dec 2026). A cash-out whose payroll item already carries a payment cannot be
reversed: the money moved.

Real migrated PostgreSQL, reusing the same verified opening and month earning the cash-out suite uses.
"""
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy import func, select

from app.leave_cash_out import cancel_cash_out
from app.leave_exact_amount import ledger_amount
from app.leave_termination_decision import cashout_status
from app.leave_workflow import leave_balance
from app.models import AuditLog, LeaveBalanceTransaction, LeaveCashOut, PayrollPayment
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_cash_out import auth_of, cash, payroll  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401


def test_reversing_a_cash_out_puts_the_days_back_and_keeps_the_debit(monthly):
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    review, result = cash(db, auth, e, kinds['A'], item, '3/7')
    assert leave_balance(db, e.id, kinds['A']) == 0
    assert cashout_status(db, e.id) == (Fraction(3, 7), 0), "the termination cap counts it while it stands"
    ledger_before = db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))

    reversed_row = cancel_cash_out(db, operation_id='d' * 64, reason='الخصم اتحسب على نوع الإجازة الغلط', **auth)
    db.flush()

    assert reversed_row['days'] == '3/7'
    assert leave_balance(db, e.id, kinds['A']) == Fraction(3, 7), "the days came back"
    receipt = db.get(LeaveCashOut, 'd' * 64, populate_existing=True)
    assert receipt.cancelled_at is not None and receipt.cancelled_by
    assert receipt.cancellation_reason == 'الخصم اتحسب على نوع الإجازة الغلط'
    assert receipt.ledger_id == result['ledger_id'], "the original debit stays where it was"
    credit = db.get(LeaveBalanceTransaction, receipt.reversal_ledger_id, populate_existing=True)
    debit = db.get(LeaveBalanceTransaction, receipt.ledger_id, populate_existing=True)
    # Not just "a row is linked": the exact opposite of the debit, on the same employee, leave type, earning year and
    # release date. Anything else is a different movement wearing the right key.
    assert credit.id != debit.id
    assert credit.source_operation_key == 'leave_cashout_reversal:' + 'd' * 64
    assert credit.source_digest != debit.source_digest
    assert ledger_amount(credit) == -ledger_amount(debit) == Fraction(3, 7)
    assert (credit.employee_id, credit.leave_type_id) == (e.id, kinds['A'])
    assert (credit.employee_id, credit.leave_type_id) == (debit.employee_id, debit.leave_type_id)
    assert credit.earning_year == debit.earning_year
    assert credit.released_on == debit.released_on == date(2026, 4, 2)
    assert credit.created_by == debit.created_by
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == ledger_before + 1
    audit = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_cash_out_cancelled')).all()
    assert len(audit) == 1 and audit[0].reason == 'الخصم اتحسب على نوع الإجازة الغلط'
    assert cashout_status(db, e.id) == (Fraction(0), 0), "a reversed cash-out must not eat the termination cap"


def test_a_cash_out_cannot_be_reversed_twice(monthly):
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    cash(db, auth, e, kinds['A'], item, '3/7')
    cancel_cash_out(db, operation_id='d' * 64, reason='خطأ في الإدخال', **auth)
    with pytest.raises(ValueError, match='already reversed'):
        cancel_cash_out(db, operation_id='d' * 64, reason='محاولة تانية', **auth)


def test_a_reason_is_required(monthly):
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    cash(db, auth, e, kinds['A'], item, '3/7')
    with pytest.raises(ValueError, match='bounded reason'):
        cancel_cash_out(db, operation_id='d' * 64, reason='   ', **auth)
    receipt = db.get(LeaveCashOut, 'd' * 64, populate_existing=True)
    assert receipt.cancelled_at is None


def test_a_paid_item_refuses_the_reversal_and_says_why(monthly):
    """Once the payroll item carries a payment the money moved, so the reversal is refused before anything is written."""
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    cash(db, auth, e, kinds['A'], item, '3/7')
    db.add(PayrollPayment(payroll_item_id=item.id, amount=Decimal('100.00'), paid_at=date(2026, 4, 5),
                          method='cash', created_by='synthetic'))
    db.flush()
    ledger_before = db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    with pytest.raises(ValueError, match='Reverse the payment first'):
        cancel_cash_out(db, operation_id='d' * 64, reason='خطأ', **auth)
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == ledger_before
    assert db.get(LeaveCashOut, 'd' * 64, populate_existing=True).cancelled_at is None


def test_a_cancelled_receipt_is_not_a_liability_on_the_payroll_item(monthly):
    from app.leave_cash_payroll_view import verified_cash_liabilities
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    cash(db, auth, e, kinds['A'], item, '3/7')
    assert verified_cash_liabilities(db, payroll_item_id=item.id)['total_cash_egp'] == '42.86'
    cancel_cash_out(db, operation_id='d' * 64, reason='خطأ', **auth)
    db.flush()
    view = verified_cash_liabilities(db, payroll_item_id=item.id)
    assert (view['receipts'], view['total_cash_egp']) == ([], '0.00'), "a reversed cash-out owes nothing"
