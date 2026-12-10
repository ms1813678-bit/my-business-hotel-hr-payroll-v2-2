"""A register hole in the MIDDLE of the month is refused, not only one at either end.

The full review said the coverage checks compare the two ends of the period, so a month missing a day in the middle
printed balances over incomplete days (Muse, 10 Dec 2026). The refusal is real, but it comes from `unknown_days`: an
employed date with no register row. These tests pin both halves - the builder counts the middle hole, and the preview
refuses it - and the builder test fails if the count goes back to looking at the ends only.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.leave_month_preview import preview_month_balances
from app.leave_policy_preview import LeavePolicy
from app.leave_read_model import RegisterEvidenceSummary, register_evidence_summary
from app.models import Department, Employee, EmployeeServicePeriod, LeaveRegisterEntry

MONTH = date(2026, 12, 1)
END = date(2026, 12, 31)


def _factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False), engine


def _employee_with_a_hole(missing_day: int):
    factory, engine = _factory()
    db = factory()
    department = Department(name="Housekeeping", active=True)
    db.add(department)
    db.flush()
    employee = Employee(code="MY-0005", full_name="موظف", department_id=department.id,
                        position="Room Attendant", hire_date=date(2024, 1, 1),
                        basic_salary=Decimal("5000.00"), daily_hours=Decimal("8.00"), status="active")
    db.add(employee)
    db.flush()
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2024, 1, 1)))
    for day in range(1, 32):
        if day != missing_day:
            db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 12, day), code="",
                                      source="test", recorded_by="hr"))
    db.commit()
    return db, employee, engine


@pytest.mark.parametrize("missing_day", [1, 15, 31])
def test_a_missing_register_day_is_counted_wherever_it_falls(missing_day):
    """Day 15 is the middle one: the count must not look at the two ends of the month only."""
    db, employee, engine = _employee_with_a_hole(missing_day)
    try:
        evidence = register_evidence_summary(db, employee.id, MONTH, END)
        assert evidence.unknown_days == 1, missing_day
        assert evidence.employed_days == 31
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_the_preview_refuses_a_month_with_one_unknown_day():
    evidence = RegisterEvidenceSummary(
        service_evidence_missing=False, employed_days=31, unknown_days=1, present_days=30,
        codes={"W": 0, "H": 0, "A": 0, "S": 0, "U": 0}, notes=(), conflicting_dates=(),
    )
    with pytest.raises(ValueError, match="unknown or conflicting"):
        preview_month_balances(
            evidence=evidence, annual_tier=21, month_start=MONTH,
            employed=frozenset(date(2026, 12, day) for day in range(1, 32)),
            holidays=set(), sick_dates=set(), opening_weekly=Decimal(0), opening_holiday=Decimal(0),
            opening_annual=Decimal(0),
            policy=LeavePolicy(False, False, True, False, "calendar", "prorated", False, (90, 180)),
            annual_segments=None,
        )
