"""Mo, 4 Dec 2026 21:26 (answer "1", through Main): a correction of a CLOSED leave month is posted as an adjustment in
the current open period, and the closed month's receipt is untouched. Real PG, synthetic data, exact amounts."""
from datetime import date
from fractions import Fraction

import pytest
from sqlalchemy import func, select

from app.leave_closed_month_adjustment import (apply_closed_month_adjustment, review_closed_month_adjustment,
                                               verify_adjustment_receipt)
from app.leave_month_correction import verify_correction_receipt
from app.leave_month_earning import _verify_receipt
from app.leave_workflow import leave_balance
from app.models import (AuditLog, BackupRun, LeaveBalanceTransaction, LeaveMonthClose, LeaveMonthCorrection,
                        LeaveMonthEarning, utcnow)
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_cash_out import auth_of
from tests.test_leave_month_earning import monthly, post  # noqa: F401

REASON = 'Synthetic: wrong tier in a closed month, adjusted in the open month'


def setup(monthly):
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    return db, e, kinds, auth_of(args)


def close(db, year, month):
    backup = BackupRun(backup_type='manual', status='success', archive_path='synthetic-only', size_bytes=1,
                       initiated_by='synthetic')
    db.add(backup); db.flush()
    db.add(LeaveMonthClose(year=year, month=month, backup_run_id=backup.id, closed_by='synthetic',
                           closed_at=utcnow(), policy_snapshot_json='{}'))
    db.flush()


def call(e, auth, corrected, evaluated_on=date(2026, 3, 15)):
    return dict(employee_id=e.id, closed_month=date(2026, 2, 1), corrected_earned=corrected,
                evaluated_on=evaluated_on, **auth)


def snap(db):
    return (db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)),
            db.scalar(select(func.count()).select_from(LeaveMonthCorrection)),
            db.scalar(select(func.count()).select_from(AuditLog)))


def test_a_closed_month_correction_lands_in_the_open_month_and_the_closed_receipt_is_untouched(monthly):
    db, e, kinds, auth = setup(monthly)
    close(db, 2026, 2)
    receipt = db.scalar(select(LeaveMonthEarning))
    original = [(r.id, r.source_operation_key, r.days_delta, r.exact_numerator, r.exact_denominator)
                for r in db.scalars(select(LeaveBalanceTransaction).order_by(LeaveBalanceTransaction.id))]
    assert leave_balance(db, e.id, kinds['W']) == Fraction(4, 7)
    rv = review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)}))
    assert rv['posted'] is False and rv['posting_allowed'] is False
    assert rv['plan']['closed_month'] == '2026-02-01' and rv['plan']['adjustment_month'] == '2026-03-01'
    assert rv['plan']['lines'] == [{'code': 'W', 'leave_type_id': kinds['W'], 'old': '4/7', 'new': '3/7', 'delta': '-1/7'}]
    out = apply_closed_month_adjustment(db, operation_id='e' * 64, reviewed_digest=rv['reviewed_digest'],
                                        human_confirmed=True, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)}))
    assert [(i['role'], i['signed']) for i in out['ledger']] == [('adjustment', '-1/7')]
    assert leave_balance(db, e.id, kinds['W']) == Fraction(3, 7)          # 4/7 in the closed month, -1/7 in March
    after = [(r.id, r.source_operation_key, r.days_delta, r.exact_numerator, r.exact_denominator)
             for r in db.scalars(select(LeaveBalanceTransaction).order_by(LeaveBalanceTransaction.id))]
    assert after[:len(original)] == original and len(after) == len(original) + 1     # nothing edited in the closed month
    _verify_receipt(db, receipt)                                                     # the closed receipt still verifies
    row = db.get(LeaveMonthCorrection, 'e' * 64)
    assert row.month_start == date(2026, 3, 1)                                        # filed under the open month
    assert verify_adjustment_receipt(db, row) == out
    assert verify_correction_receipt(db, row) == out                                  # the shared verifier branches on kind
    ledger = db.get(LeaveBalanceTransaction, out['ledger'][0]['id'])
    assert ledger.transaction_type == 'adjustment' and ledger.earning_year == 2026 and ledger.released_on == date(2026, 3, 15)
    audit = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_closed_month_adjusted')).all()
    assert len(audit) == 1


def test_an_open_month_is_corrected_in_place_instead(monthly):
    db, e, kinds, auth = setup(monthly)
    with pytest.raises(ValueError, match='not closed'):
        review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)}))


def test_without_an_open_month_there_is_nowhere_to_post(monthly):
    db, e, kinds, auth = setup(monthly)
    close(db, 2026, 2)
    close(db, 2026, 3)
    with pytest.raises(ValueError, match='adjustment month is closed'):
        review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)}))


def test_the_adjustment_month_must_be_later_than_the_closed_month(monthly):
    db, e, kinds, auth = setup(monthly)
    close(db, 2026, 2)
    with pytest.raises(ValueError, match='later open month'):
        review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)},
                                                                 evaluated_on=date(2026, 2, 20)))


def test_a_downward_adjustment_moves_the_balance_down_exactly(monthly):
    db, e, kinds, auth = setup(monthly)
    close(db, 2026, 2)
    rv = review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(0)}))
    out = apply_closed_month_adjustment(db, operation_id='f' * 64, reviewed_digest=rv['reviewed_digest'],
                                        human_confirmed=True, reason=REASON, **call(e, auth, {'W': Fraction(0)}))
    assert [i['signed'] for i in out['ledger']] == ['-4/7']
    assert leave_balance(db, e.id, kinds['W']) == Fraction(0)


def test_equal_amounts_are_refused_and_an_exact_retry_is_identical(monthly):
    db, e, kinds, auth = setup(monthly)
    close(db, 2026, 2)
    with pytest.raises(ValueError, match='nothing to correct'):
        review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(4, 7)}))
    rv = review_closed_month_adjustment(db, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)}))
    out = apply_closed_month_adjustment(db, operation_id='d' * 64, reviewed_digest=rv['reviewed_digest'],
                                        human_confirmed=True, reason=REASON, **call(e, auth, {'W': Fraction(3, 7)}))
    before = snap(db)
    assert apply_closed_month_adjustment(db, operation_id='d' * 64, reviewed_digest=rv['reviewed_digest'],
                                         human_confirmed=True, reason=REASON,
                                         **call(e, auth, {'W': Fraction(3, 7)})) == out
    assert snap(db) == before
