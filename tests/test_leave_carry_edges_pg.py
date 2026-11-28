"""Extra edge cases for carry availability and the calendar sick window. Characterization only.

Real migrated PostgreSQL for the first group, pure for the rest. Synthetic data only. These pin what the
code does today; they decide no leave rule. Reuses the fixtures and helpers of test_leave_carry_availability.
Not covered: consumption, expiry, cash-out, payroll, Windows.
"""
from datetime import date, datetime
from fractions import Fraction

import pytest
from sqlalchemy import func, select

from app.leave_carry_availability import evaluate_carry_window, read_carry_availability
from app.models import AuditLog, LeaveBalanceTransaction, LeaveCarryAllocation
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_leave_carry_availability import OPERATION, _custom_allocation


def _read(db, employee, kind, identity, day):
    return read_carry_availability(db, allocation_id=OPERATION, employee_id=employee.id,
                                   leave_type_id=kind.id, work_date=day, **identity)


def _counts(db):
    return tuple(db.scalar(select(func.count()).select_from(m))
                 for m in (LeaveBalanceTransaction, LeaveCarryAllocation, AuditLog))


YEAR_EDGES = [date(2025, 12, 31), date(2026, 1, 1), date(2026, 12, 31), date(2027, 1, 1), date(2028, 2, 29)]


@pytest.mark.parametrize('day', YEAR_EDGES)
def test_debt_carry_is_the_same_on_every_date_across_year_boundaries_and_writes_nothing(prior_year, day):
    db, employee, kind, identity = _custom_allocation(prior_year, '-0.125')
    before = _counts(db)
    r = _read(db, employee, kind, identity, day)
    assert (r['kind'], r['eligible'], r['within_window']) == ('debt', False, None)
    assert r['source_amount'] == '-1/8' and r['debt_amount'] == '1/8'
    assert r['available_grant_ceiling'] == '0/1' and r['preserved_unavailable'] == '0/1'
    assert r['posting_allowed'] is False and r['operational_spending_allowed'] is False
    assert _counts(db) == before and not db.new and not db.dirty and not db.deleted


@pytest.mark.parametrize('day', YEAR_EDGES)
def test_zero_carry_is_the_same_on_every_date_across_year_boundaries(prior_year, day):
    db, employee, kind, identity = _custom_allocation(prior_year, None)
    r = _read(db, employee, kind, identity, day)
    assert (r['kind'], r['eligible']) == ('zero', False)
    assert r['source_amount'] == '0/1' and r['debt_amount'] == '0/1' and r['available_grant_ceiling'] == '0/1'


@pytest.mark.parametrize('day,eligible', [
    (date(2025, 12, 31), False), (date(2026, 1, 1), True), (date(2026, 4, 30), True),
    (date(2026, 5, 1), False), (date(2027, 1, 1), False)])
def test_exact_decimal_carry_keeps_17_over_8_on_both_sides_of_the_window_and_after_year_rollover(
        prior_year, day, eligible):
    db, employee, kind, identity = _custom_allocation(prior_year, '2.125')
    r = _read(db, employee, kind, identity, day)
    assert r['eligible'] is eligible and r['source_amount'] == '17/8'
    assert r['available_grant_ceiling'] == ('17/8' if eligible else '0/1')
    assert r['preserved_unavailable'] == ('0/1' if eligible else '17/8')
    assert r['debt_amount'] == '0/1'


# --- pure kernel ---------------------------------------------------------------------------------

def test_single_day_window_is_inclusive_on_exactly_that_day():
    w = dict(carried_amount=Fraction(1, 3), available_from=date(2026, 12, 31), available_through=date(2026, 12, 31))
    assert evaluate_carry_window(work_date=date(2026, 12, 31), **w)['eligible']
    assert not evaluate_carry_window(work_date=date(2026, 12, 30), **w)['eligible']
    assert not evaluate_carry_window(work_date=date(2027, 1, 1), **w)['eligible']


def test_window_spanning_a_year_end_is_eligible_on_both_sides_of_the_boundary():
    w = dict(carried_amount=Fraction(37, 7), available_from=date(2026, 12, 15), available_through=date(2027, 2, 28))
    for d in (date(2026, 12, 15), date(2026, 12, 31), date(2027, 1, 1), date(2027, 2, 28)):
        assert evaluate_carry_window(work_date=d, **w)['eligible'], d
    for d in (date(2026, 12, 14), date(2027, 3, 1)):
        r = evaluate_carry_window(work_date=d, **w)
        assert not r['eligible'] and r['preserved_unavailable'] == Fraction(37, 7)


@pytest.mark.parametrize('amount', [Fraction(-1, 10 ** 30), Fraction(-10 ** 30, 7), Fraction(-5)])
def test_tiny_and_huge_negative_exact_carry_is_debt_with_the_exact_magnitude(amount):
    r = evaluate_carry_window(carried_amount=amount, available_from=None, available_through=None,
                              work_date=date(2027, 1, 1))
    assert r['kind'] == 'debt' and r['debt_amount'] == -amount and r['eligible'] is False
    assert r['available_grant_ceiling'] == 0 and r['preserved_unavailable'] == 0


def test_tiny_positive_exact_carry_is_kept_exactly():
    tiny = Fraction(1, 10 ** 30)
    r = evaluate_carry_window(carried_amount=tiny, available_from=date(2026, 1, 1),
                              available_through=date(2026, 1, 1), work_date=date(2026, 1, 1))
    assert r['available_grant_ceiling'] == tiny


def test_reversed_window_and_non_date_work_day_are_refused():
    with pytest.raises(ValueError):
        evaluate_carry_window(carried_amount=Fraction(1), available_from=date(2026, 5, 1),
                              available_through=date(2026, 4, 30), work_date=date(2026, 5, 1))
    with pytest.raises(ValueError):
        evaluate_carry_window(carried_amount=Fraction(1), available_from=date(2026, 1, 1),
                              available_through=date(2026, 4, 30), work_date=datetime(2026, 2, 1))
    with pytest.raises(ValueError):
        evaluate_carry_window(carried_amount=Fraction(1), available_from=datetime(2026, 1, 1),
                              available_through=date(2026, 4, 30), work_date=date(2026, 2, 1))
