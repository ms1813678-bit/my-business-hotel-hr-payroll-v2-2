"""A weight-2 absence day counts as 2 unpaid days in leave accrual; no weight changes nothing."""
from datetime import date
from decimal import Decimal, localcontext

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import absence_weight_service as svc
from app.absence_weight_math import extra_unpaid
from app.db import Base
from app.leave_month_earning import _earning_binding
from app.leave_month_preview import preview_month_balances
from app.models import AdminAccount, Department, Employee, LeaveMonthClose, LeaveRegisterEntry
from tests.test_leave_month_preview import arguments


def test_extra_unpaid_counts_only_weighted_days_that_are_unpaid_days():
    heavy = {date(2026, 1, 3), date(2026, 1, 9)}
    assert extra_unpaid(heavy, [date(2026, 1, 3), date(2026, 1, 4)]) == 1
    assert extra_unpaid(set(), [date(2026, 1, 3)]) == 0
    assert extra_unpaid(heavy, []) == 0


def test_no_weight_gives_the_same_preview_as_before():
    base = preview_month_balances(**arguments())
    same = preview_month_balances(**arguments(), heavy_dates=frozenset())
    assert base == same


def test_weight_two_day_takes_one_more_day_from_the_weekly_counter_only():
    """The weighted absence day moves the weekly counter and leaves the annual accrual full.

    Mo, 4 Dec 2026 through Main, his own words: "الغياب ايا كان مسماه ايه بيتشال من العداد في الاسبوع، انما بيخش
    في السنوي عادي" (21:49 voice) and "المرضي مش بيتخصم من عداد السنوي ولكنه يخصم من عداد الاسبوعي" (22:04).
    This pin used to assert 15 * 29 / (12 * 31); the full month is the decision, not a bug.
    """
    args = arguments()                       # U on one day; W 2, H 1, A 1, S 1; tier 15; 31 employed days
    heavy = frozenset({date(2026, 1, 5)})
    result = preview_month_balances(**args, heavy_dates=heavy, unpaid_dates={date(2026, 1, 5)})
    with localcontext() as context:
        context.prec = 50
        assert result.weekly_accrued == Decimal(28) / 7                  # one more day off the weekly counter
        assert result.annual_accrued == Decimal(15) * 31 / (12 * 31)     # annual stays the whole month


def test_weight_on_a_day_outside_the_employed_days_changes_nothing():
    args = arguments()
    outside = frozenset({date(2025, 12, 31)})
    assert preview_month_balances(**args, heavy_dates=outside, unpaid_dates={date(2026, 1, 5)}) == preview_month_balances(**args)


def test_stale_weight_on_a_day_that_is_not_unpaid_adds_no_phantom_day():
    args = arguments()                       # the only U day is Jan 5; Jan 8 is employed but not U
    stale = frozenset({date(2026, 1, 8)})
    assert preview_month_balances(**args, heavy_dates=stale, unpaid_dates={date(2026, 1, 5)}) == preview_month_balances(**args)


def test_weights_without_unpaid_date_evidence_are_refused():
    with pytest.raises(ValueError):
        preview_month_balances(**arguments(), heavy_dates=frozenset({date(2026, 1, 5)}))


def _src(weights=None):
    body = dict(month_start='2026-02-01', employees=[], service_periods=[], register=[], holidays=[])
    if weights is not None:
        body['absence_weights'] = weights
    return body


def test_binding_is_identical_without_weights_and_changes_with_one():
    month = date(2026, 2, 1)
    assert _earning_binding(_src(), month) == _earning_binding(_src([]), month)
    w = [dict(employee_id=1, work_date='2026-02-10')]
    assert _earning_binding(_src(w), month) != _earning_binding(_src(), month)
    other_month = [dict(employee_id=1, work_date='2026-01-10')]
    assert _earning_binding(_src(other_month), month) == _earning_binding(_src(), month)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        dept = Department(name="D", active=True)
        session.add(dept)
        session.flush()
        session.add(Employee(code="E1", full_name="Emp One", department_id=dept.id, position="P",
                             hire_date=date(2020, 1, 1), basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        session.commit()
        yield session


def test_weight_refused_once_the_leave_month_is_closed(db):
    from datetime import datetime, timezone
    db.add(LeaveRegisterEntry(employee_id=1, work_date=date(2026, 11, 4), code="U", source="t", recorded_by="t"))
    db.add(LeaveRegisterEntry(employee_id=1, work_date=date(2026, 10, 4), code="U", source="t", recorded_by="t"))
    db.commit()
    actor = AdminAccount(username="u", password_hash="x", active=True, role="system_admin")
    svc.set_weight(db, actor=actor, employee_id=1, work_date=date(2026, 10, 4), weight=2)       # allowed before the close
    db.add(LeaveMonthClose(year=2026, month=11, backup_run_id=1, closed_by="t",
                           closed_at=datetime.now(timezone.utc), policy_snapshot_json="{}"))
    db.commit()
    with pytest.raises(svc.WeightRefused):
        svc.set_weight(db, actor=actor, employee_id=1, work_date=date(2026, 11, 4), weight=2)
    svc.set_weight(db, actor=actor, employee_id=1, work_date=date(2026, 10, 4), weight=1)       # another month stays editable
