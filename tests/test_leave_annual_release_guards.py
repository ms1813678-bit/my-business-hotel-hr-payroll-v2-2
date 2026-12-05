"""Release-only guard coverage, synthetic real PostgreSQL fixtures."""
from datetime import date
from fractions import Fraction
import json

import pytest
from sqlalchemy import func, select

from app.leave_month_earning import review_annual_release
from app.models import AuditLog, LeaveBalanceTransaction, LeaveMonthEarning, LeaveType
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401


def held(monthly):
    db, employee, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    post(db, args(date(2026, 3, 1), date(2026, 3, 31)), 'b' * 64)
    return db, args(date(2026, 3, 1), date(2026, 4, 1))


def snapshot(db):
    return tuple(db.scalar(select(func.count()).select_from(model)) for model in
                 (LeaveMonthEarning, LeaveBalanceTransaction, AuditLog))


def test_release_requires_elapsed_full_month_and_posted_source(monthly):
    db, employee, kinds, args = monthly
    before = snapshot(db)
    with pytest.raises(ValueError, match='Full first calendar month'):
        review_annual_release(db, **args(date(2026, 2, 1), date(2026, 2, 28)))
    assert snapshot(db) == before
    # Even elapsed service does not substitute for the selected month's receipt.
    with pytest.raises(ValueError, match='Post completed source month'):
        review_annual_release(db, **args(date(2026, 2, 1), date(2026, 4, 1)))
    assert snapshot(db) == before


def released(monthly):
    """The real state after the rule change: the second post is past the first full calendar month, so that post
    releases its own annual days and the earlier held month in the same transaction (Mo 23 Nov 18:43, 4 Dec 20:55)."""
    db, employee, kinds, args = monthly
    february = post(db, args(date(2026, 2, 1), date(2026, 2, 28)))[1]
    assert february['held_annual'] != '0/1'          # before the first full month: held, not credited
    march = post(db, args(date(2026, 3, 1), date(2026, 4, 1)), 'b' * 64)[1]
    assert march['held_annual'] == '0/1'             # the posting month itself is credited, not held
    return db, args(date(2026, 3, 1), date(2026, 4, 1)), march


def annual_keys(db):
    return [key for key in db.scalars(select(LeaveBalanceTransaction.source_operation_key)) if key and
            key.startswith('month_earning:') and key.endswith(':A:earned')]


def test_the_post_releases_each_held_month_exactly_once(monthly):
    """The release is part of the month posting: one ledger row per earned month, the earlier held month released too."""
    db, selection, march = released(monthly)
    keys = annual_keys(db)
    assert len(keys) == len(set(keys)), keys                    # no month released twice
    assert len([key for key in keys if key.split(':')[2] == '2026-02-01']) == 1
    assert len([key for key in keys if key.split(':')[2] == '2026-03-01']) == 1
    assert sorted(item['earning_month'] for item in march['ledger']
                  if item['category'] == 'A' and item['kind'] == 'earned') == ['2026-02-01', '2026-03-01']


def test_a_standalone_release_refuses_and_writes_nothing(monthly):
    """Nothing is held once the post has released the year, so the release-only review refuses and mutates nothing."""
    db, selection, _march = released(monthly)
    before = snapshot(db)
    for _attempt in range(2):
        with pytest.raises(ValueError, match='No unreleased annual earning remains'):
            review_annual_release(db, **selection)
        assert snapshot(db) == before


def test_the_ledger_holds_every_earned_annual_day_and_no_held_row_is_left(monthly):
    """After the release the annual days live in the ledger, not in a held receipt, and no release-only audit exists."""
    db, selection, _march = released(monthly)
    kinds = {k.id: k.code for k in db.scalars(select(LeaveType))}
    annual = [row for row in db.scalars(select(LeaveBalanceTransaction))
              if kinds.get(row.leave_type_id) == 'annual' and row.source_operation_key
              and row.source_operation_key.endswith(':A:earned')]
    from app.leave_exact_amount import ledger_amount
    assert annual and all(ledger_amount(row) > 0 for row in annual)
    # A receipt records what it held at its own posting time, so the held figure on the earlier receipt stays; what
    # must not survive is an unreleased month in the ledger, and no release-only audit was ever written.
    receipts = db.scalars(select(LeaveMonthEarning)).all()
    assert json.loads(receipts[-1].result_json)['held_annual'] == '0/1'
    assert db.scalars(select(AuditLog).where(AuditLog.action == 'leave_annual_released')).all() == []
