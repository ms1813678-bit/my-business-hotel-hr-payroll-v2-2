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
from sqlalchemy import func, select, text

from app.leave_cash_out import (_verify_cash_receipt, cancel_cash_out, cash_receipt_ledger_ids,
                                verified_released_balance)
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


def _cancelled_receipt(db, e, kinds, args):
    """A recorded cash-out, then reversed, ready for a read that has to survive both."""
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    cash(db, auth, e, kinds['A'], item, '3/7')
    cancel_cash_out(db, operation_id='d' * 64, reason='خطأ في الإدخال', **auth)
    db.flush()
    return db.get(LeaveCashOut, 'd' * 64, populate_existing=True), auth


def test_a_reversed_receipt_still_verifies_and_the_balance_reads_again(monthly):
    """The credit cancel_cash_out writes is a verified source, not an unrelated ledger row.

    This is the read that broke: after one reversal, verified_released_balance refused the whole pair, so every verified
    balance screen for that employee raised instead of showing the days back (reviewer on edd85a1f, 10 Dec 2026).
    """
    db, e, kinds, args = monthly
    receipt, auth = _cancelled_receipt(db, e, kinds, args)
    assert _verify_cash_receipt(db, receipt)['ledger_id'] == receipt.ledger_id
    balance = verified_released_balance(db, employee_id=e.id, leave_type_id=kinds['A'], identity=auth)
    assert balance['balance'] == Fraction(3, 7), "the reversed days are the verified balance again"
    assert receipt.reversal_ledger_id in balance['ledger_ids']


def _mutate(db, credit_id, sql):
    """Write straight to the ledger row. Its immutability trigger is disabled for exactly this statement."""
    db.execute(text('ALTER TABLE leave_balance_transactions DISABLE TRIGGER USER'))
    try:
        db.execute(text(f'UPDATE leave_balance_transactions SET {sql} WHERE id = :i'), {'i': credit_id})
    finally:
        db.execute(text('ALTER TABLE leave_balance_transactions ENABLE TRIGGER USER'))
    db.flush()


def _amount_column(credit):
    return 'exact_numerator' if credit.exact_numerator is not None else 'days_delta'


@pytest.mark.parametrize('field', ['amount', 'sign', 'earning_year', 'released_on', 'key', 'digest'])
def test_every_part_of_the_reversal_proof_refuses_when_it_is_broken(monthly, field):
    """Each condition in _verify_cash_reversal, broken on its own, must refuse. A condition that stays green is not
    covered by anything and is not a proof."""
    db, e, kinds, args = monthly
    receipt, _auth = _cancelled_receipt(db, e, kinds, args)
    credit = db.get(LeaveBalanceTransaction, receipt.reversal_ledger_id, populate_existing=True)
    column = _amount_column(credit)
    sql = {
        'amount': f'{column} = {column} + 1',
        'sign': f'{column} = -{column}',
        'earning_year': 'earning_year = earning_year + 1',
        'released_on': "released_on = released_on + 1",
        'key': "source_operation_key = source_operation_key || 'x'",
        'digest': "source_digest = repeat('a', 64)",
    }[field]
    _mutate(db, credit.id, sql)
    with pytest.raises(ValueError):
        _verify_cash_receipt(db, db.get(LeaveCashOut, 'd' * 64, populate_existing=True))


def test_closing_the_month_still_passes_after_a_reversal(monthly):
    """The close reads the same rows through the same definition, so a reversed receipt cannot block it.

    Measured before the fix: April closed fine, and after one reversal the same close refused with "Existing unrelated
    ledger requires separate reviewed reconciliation" (reviewer on edd85a1f, 10 Dec 2026).
    """
    from app.models import LeaveRegisterEntry
    db, e, kinds, args = monthly
    receipt, _auth = _cancelled_receipt(db, e, kinds, args)
    for day in range(1, 31):
        db.add(LeaveRegisterEntry(employee_id=e.id, work_date=date(2026, 4, day), code='',
                                  source='reviewed-return', recorded_by='synthetic'))
    db.flush()
    _review, result = post(db, args(date(2026, 4, 1), date(2026, 4, 30)), 'c' * 64)
    assert result['held_annual']
    assert receipt.reversal_ledger_id in cash_receipt_ledger_ids(db, employee_id=e.id)


def test_the_shared_provenance_reader_knows_the_reversal_row(monthly):
    """The fourth reader: proven_ledger_ids feeds the carry source and the late-year routes, and it used to know only
    the debit, so it refused the pair as unrelated."""
    from app.leave_ledger_provenance import proven_ledger_ids
    db, e, kinds, args = monthly
    receipt, _auth = _cancelled_receipt(db, e, kinds, args)
    proven = proven_ledger_ids(db, e.id, kinds['A'])
    assert {receipt.ledger_id, receipt.reversal_ledger_id} <= proven
