"""Readers that count a cash-out's money or its consumption must see the reversal, and the reversal is written down.

A reversed receipt has its days back in the balance, so it is not cash paid against the source-year half cap and it no
longer consumes a grant. A settlement or a recorded year source built before the reversal keeps its frozen figure and the
reversal is recorded as needing review, in the same transaction (Main, 10 Dec 2026). Synthetic data only.
"""
from datetime import date
from fractions import Fraction

import pytest
from sqlalchemy import select

from app.leave_annual_settlement_source import cash_paid_for_source_year
from app.leave_carry_consumption import _refuse_unallocated_later_cash
from app.leave_cash_out import cancel_cash_out
from app.leave_month_earning import canonical
from app.leave_workflow import leave_balance
from app.models import AuditLog, LeaveAnnualSettlement, LeaveCashOut
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_cash_out import auth_of, cash, payroll
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401


def _recorded_cash_out(db, e, kinds, args, *, source_year=None):
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)
    _run, item = payroll(db, e)
    auth = auth_of(args)
    if source_year is None:
        return cash(db, auth, e, kinds['A'], item, '3/7'), auth
    from app.leave_cash_out import apply_cash_out, review_cash_out
    fields = dict(employee_id=e.id, leave_type_id=kinds['A'], days=Fraction(3, 7), payroll_item_id=item.id,
                  evaluated_on=date(2026, 12, 5), source_year=source_year, **auth)
    review = review_cash_out(db, **fields)
    result = apply_cash_out(db, operation_id='d' * 64, reviewed_digest=review['reviewed_digest'],
                            human_confirmed=True, reason='Synthetic reviewed cash-out', **fields)
    return result, auth


def test_a_reversed_receipt_is_not_cash_paid_and_its_days_are_back(monthly):
    """One number, not an inference: the cap stops counting the receipt and the balance holds the days again."""
    db, e, kinds, args = monthly
    _result, auth = _recorded_cash_out(db, e, kinds, args, source_year=2025)
    assert cash_paid_for_source_year(db, employee_id=e.id, leave_type_id=kinds['A'], source_year=2025) == Fraction(3, 7)
    assert leave_balance(db, e.id, kinds['A']) == 0

    cancel_cash_out(db, operation_id='d' * 64, reason='خطأ في الإدخال', **auth)
    db.flush()

    assert cash_paid_for_source_year(db, employee_id=e.id, leave_type_id=kinds['A'], source_year=2025) == Fraction(0)
    assert leave_balance(db, e.id, kinds['A']) == Fraction(3, 7), "the same days are back in the balance, not also paid"


def test_a_reversed_receipt_no_longer_blocks_grant_attribution(monthly):
    """A later cash debit the grant's source does not carry blocks attribution. Once reversed it is not a later debit."""
    db, e, kinds, args = monthly
    _result, auth = _recorded_cash_out(db, e, kinds, args)
    settlement = LeaveAnnualSettlement(id='e' * 64, employee_id=e.id, leave_type_id=kinds['A'], source_year=2026,
                                       cash_out_id=None, source_digest='0' * 64, request_json=canonical({'x': 1}),
                                       request_digest='0' * 64, result_digest='0' * 64,
                                       result_json=canonical({'plan': {'annual': {'source': {'source': {'rows': []}}}}}))
    db.add(settlement)
    db.flush()
    grant = dict(grant_kind='annual', grant_id=settlement.id, employee_id=e.id, leave_type_id=kinds['A'])
    with pytest.raises(ValueError, match='lacks grant allocation'):
        _refuse_unallocated_later_cash(db, **grant)

    cancel_cash_out(db, operation_id='d' * 64, reason='خطأ في الإدخال', **auth)
    db.flush()

    assert _refuse_unallocated_later_cash(db, **grant) is None, "a reversed receipt is not phantom consumption"


def test_the_reversal_note_names_the_settlement_and_lives_in_the_cancellation(monthly):
    db, e, kinds, args = monthly
    _result, auth = _recorded_cash_out(db, e, kinds, args)
    settlement = LeaveAnnualSettlement(id='e' * 64, employee_id=e.id, leave_type_id=kinds['A'], source_year=2026,
                                       cash_out_id='d' * 64, source_digest='0' * 64, request_json=canonical({'x': 1}),
                                       request_digest='0' * 64, result_digest='0' * 64,
                                       result_json=canonical({'plan': {'annual': {'source': {'source': {'rows': []}}}}}))
    db.add(settlement)
    db.flush()
    frozen = (settlement.result_json, settlement.result_digest, settlement.source_digest)

    cancel_cash_out(db, operation_id='d' * 64, reason='خطأ في الإدخال', **auth)
    db.flush()

    notes = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_cash_out_reversal_needs_review')).all()
    assert len(notes) == 1 and notes[0].old_value == settlement.id
    assert (settlement.result_json, settlement.result_digest, settlement.source_digest) == frozen, \
        "the settlement keeps the figure it was built on; the reversal is what needs review"


def test_a_rolled_back_cancellation_leaves_no_reversal_note(monthly):
    """The note is written in the cancellation's own transaction, so it cannot outlive a cancellation that rolled back."""
    db, e, kinds, args = monthly
    _result, auth = _recorded_cash_out(db, e, kinds, args)
    db.add(LeaveAnnualSettlement(id='e' * 64, employee_id=e.id, leave_type_id=kinds['A'], source_year=2026,
                                 cash_out_id='d' * 64, source_digest='0' * 64, request_json=canonical({'x': 1}),
                                 request_digest='0' * 64, result_digest='0' * 64,
                                 result_json=canonical({'plan': {'annual': {'source': {'source': {'rows': []}}}}})))
    db.flush()

    with pytest.raises(RuntimeError):
        with db.begin_nested():
            cancel_cash_out(db, operation_id='d' * 64, reason='خطأ في الإدخال', **auth)
            raise RuntimeError('roll back the whole cancellation')

    db.expire_all()
    assert db.get(LeaveCashOut, 'd' * 64).cancelled_at is None
    assert db.scalars(select(AuditLog).where(AuditLog.action == 'leave_cash_out_reversal_needs_review')).all() == []
