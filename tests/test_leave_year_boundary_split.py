"""A leave request that crosses the year boundary writes one ledger row per earning year (Main, 9 Dec 2026).

The year close reads the ledger by earning year. A December-to-January request used to be one row with no earning
year, so neither year could say what it had given away. Both rows carry the same leave_record_id, so the request still
reads as one thing, and the parts always add up to the charged days.
"""
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.leave_workflow import leave_days_by_earning_year
from app.models import Department, Employee, LeaveType


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as session:
        dep = Department(name="Reception")
        session.add(dep)
        session.flush()
        session.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2024, 1, 1),
                             basic_salary=D("6000"), daily_hours=D("8"),
                             sync_uid="33333333-3333-4333-8333-333333333333"))
        session.add(LeaveType(code="annual", name_ar="سنوية", name_en="Annual", name_zh="年假", tracks_balance=True,
                              active=True))
        session.flush()
        yield session


def _record(start, end, charged):
    return SimpleNamespace(id=77, employee_id=1, start_date=start, end_date=end, charged_days=D(charged))


def test_a_request_across_new_year_splits_by_the_days_in_each_year():
    parts = leave_days_by_earning_year(_record(date(2026, 12, 29), date(2027, 1, 3), "6"))
    assert [year for year, _ in parts] == [2026, 2027]
    assert [days for _, days in parts] == [D("3"), D("3")]
    assert sum(days for _, days in parts) == D("6"), "the split never invents or loses a day"


def test_a_request_inside_one_year_stays_one_part():
    assert leave_days_by_earning_year(_record(date(2026, 3, 2), date(2026, 3, 4), "3")) == [(2026, D("3"))]


def test_the_parts_always_add_up_to_the_charged_days():
    for charged in ("5", "7", "10.5"):
        parts = leave_days_by_earning_year(_record(date(2026, 12, 30), date(2027, 1, 2), charged))
        assert sum(days for _, days in parts) == D(charged)


def test_the_ledger_accepts_a_leave_row_with_a_year_and_no_source_identity(db):
    """The constraint keeps the full source identity for imported rows and lets a leave row carry its year alone."""
    from app.leave_workflow import add_balance_entry
    from app.models import LeaveBalanceTransaction

    leave_type = db.get(LeaveType, 1)
    add_balance_entry(db, employee_id=1, leave_type=leave_type, transaction_type="leave_use", days_delta=D("-2"),
                      reason="Confirmed leave record #77 (earning year 2027)", actor="hr", leave_record_id=77,
                      earning_year=2027)
    row = db.scalars(select(LeaveBalanceTransaction)).one()
    assert row.earning_year == 2027 and row.source_operation_key is None

    # An imported row without its source identity is still refused.
    db.add(LeaveBalanceTransaction(employee_id=1, leave_type_id=1, transaction_type="adjustment",
                                   days_delta=D("1"), earning_year=2027, reason="imported without identity",
                                   created_by="hr"))
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError, match="ck_leave_ledger_source_identity"):
        db.flush()
