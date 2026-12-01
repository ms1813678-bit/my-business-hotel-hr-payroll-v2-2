"""Mo 30 Nov 2026 9:35 PM (answer 1): once an employee's leave year is closed (year-transition checkpoint or annual
settlement for that year), the months of that year can no longer be corrected or recalculated. Synthetic, real PG."""
from datetime import date, datetime
from fractions import Fraction
import pytest
from sqlalchemy import select, func
from app.leave_month_correction import review_month_correction, apply_month_correction
from app.models import (AuditLog, CAIRO_TZ, LeaveAnnualSettlement, LeaveBalanceTransaction, LeaveMonthCorrection,
                        LeaveYearTransition)
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401
from tests.test_leave_cash_out import auth_of

REASON = 'Synthetic: correction after year close'


def prep(monthly):
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    return db, e, kinds, auth_of(args)


def call(e, auth):
    return dict(employee_id=e.id, month_start=date(2026, 2, 1), corrected_earned={'W': Fraction(3, 7)},
                evaluated_on=date(2026, 3, 1), **auth)


def snap(db):
    return (db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)),
            db.scalar(select(func.count()).select_from(LeaveMonthCorrection)),
            db.scalar(select(func.count()).select_from(AuditLog)))


def add_transition(db, e, year):
    db.add(LeaveYearTransition(id=f't{year}' + '0' * 59, employee_id=e.id, source_year=year, target_year=year + 1,
                               source_digest='0' * 64, request_json='{}', request_digest='0' * 64,
                               result_json='{}', result_digest='0' * 64, created_at=datetime.now(CAIRO_TZ)))
    db.flush()


def test_control_correction_is_allowed_before_any_year_close(monthly):
    db, e, kinds, auth = prep(monthly)
    rv = review_month_correction(db, reason=REASON, **call(e, auth))
    assert rv['plan']['lines']


def test_year_transition_for_that_year_refuses_review_and_apply_without_writes(monthly):
    db, e, kinds, auth = prep(monthly)
    rv = review_month_correction(db, reason=REASON, **call(e, auth))     # reviewed while still open
    add_transition(db, e, 2026)
    before = snap(db)
    with pytest.raises(ValueError, match='Closed leave year'):
        review_month_correction(db, reason=REASON, **call(e, auth))
    with pytest.raises(ValueError, match='Closed leave year'):
        apply_month_correction(db, operation_id='b' * 64, reviewed_digest=rv['reviewed_digest'], human_confirmed=True,
                               reason=REASON, **call(e, auth))
    assert snap(db) == before


def test_transition_of_another_year_does_not_block_2026(monthly):
    db, e, kinds, auth = prep(monthly)
    add_transition(db, e, 2025)
    assert review_month_correction(db, reason=REASON, **call(e, auth))['plan']['lines']


def test_tier_recalc_reports_the_month_blocked_after_year_close(monthly):
    from app.leave_tier_recalc import _gates
    db, e, kinds, auth = prep(monthly)
    add_transition(db, e, 2026)
    with pytest.raises(ValueError, match='Closed'):
        _gates(db, e.id, date(2026, 2, 1))


@pytest.mark.parametrize('kind', ['carry', 'zero'])
def test_carry_allocation_or_zero_decision_for_that_year_refuses_correction(monthly, kind):
    from app.models import LeaveCarryAllocation, LeaveZeroDecision
    db, e, kinds, auth = prep(monthly)
    ledger = db.scalar(select(LeaveBalanceTransaction).where(LeaveBalanceTransaction.employee_id == e.id).limit(1))
    common = dict(employee_id=e.id, leave_type_id=ledger.leave_type_id, source_year=2026, request_digest='0' * 64,
                  source_digest='0' * 64, result_digest='0' * 64, request_json='{}', result_json='{}')
    db.add(LeaveCarryAllocation(id='c' * 64, **common) if kind == 'carry'
           else LeaveZeroDecision(id='d' * 64, ledger_id=ledger.id, **common))
    db.flush()
    with pytest.raises(ValueError, match='Closed leave year'):
        review_month_correction(db, reason=REASON, **call(e, auth))
