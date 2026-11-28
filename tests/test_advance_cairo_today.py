"""Advance request dates are judged on the Cairo calendar day, not the server's day."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.advance_workflow as advance_workflow
import app.open_month as open_month
from app.advance_workflow import ADVANCE_CAP_RATE, create_advance
from app.db import Base
from app.models import Department, Employee


@pytest.fixture()
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False, autocommit=False)() as db:
        dept = Department(name="Cairo day test", active=True)
        db.add(dept)
        db.flush()
        employee = Employee(code="MY-TEST-CAIRO-0001", full_name="Synthetic Cairo", department_id=dept.id,
                            position="P", hire_date=date(2024, 1, 1), status="active",
                            basic_salary=Decimal("10000"), daily_hours=Decimal("8"))
        db.add(employee)
        db.commit()
        db.test_employee_id = employee.id
        yield db


def _freeze_utc(monkeypatch, year, month, day, hour, minute):
    instant = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(open_month, "datetime", FrozenDateTime)
    # A server running on UTC would use this day. It must not decide anything.
    utc_day = instant.date()

    class UtcServerDate(date):
        @classmethod
        def today(cls):
            return cls(utc_day.year, utc_day.month, utc_day.day)

    monkeypatch.setattr(advance_workflow, "date", UtcServerDate)


def _request(db, request_date):
    return create_advance(db, employee_id=db.test_employee_id, request_date=request_date, amount=Decimal("100"),
                          reason="synthetic", advance_type="regular", actor="synthetic")


def test_cap_rate_constant_is_a_quarter():
    assert ADVANCE_CAP_RATE == Decimal("0.25")


def test_cairo_day_ahead_of_utc_accepts_that_day(session, monkeypatch):
    # 16 Nov 22:30 UTC is 17 Nov 00:30 in Cairo: a request dated the 17th is today, not the future.
    _freeze_utc(monkeypatch, 2026, 11, 16, 22, 30)
    assert _request(session, date(2026, 11, 17)).request_date == date(2026, 11, 17)


def test_cairo_next_day_still_refuses_the_following_date(session, monkeypatch):
    _freeze_utc(monkeypatch, 2026, 11, 16, 22, 30)
    with pytest.raises(ValueError, match="future"):
        _request(session, date(2026, 11, 18))


def test_cairo_month_rollover_refuses_old_month(session, monkeypatch):
    # 30 Nov 22:30 UTC is 1 Dec in Cairo: a November request is no longer in the current month.
    _freeze_utc(monkeypatch, 2026, 11, 30, 22, 30)
    with pytest.raises(ValueError, match="current month"):
        _request(session, date(2026, 11, 20))


def test_day_23_is_refused_and_day_22_accepted_on_that_day(session, monkeypatch):
    # The window is day 15 to 22. On 23 Nov (Cairo) a request dated the 23rd is outside it.
    _freeze_utc(monkeypatch, 2026, 11, 23, 10, 0)
    with pytest.raises(ValueError, match="day 15 through day 22"):
        _request(session, date(2026, 11, 23))
    assert _request(session, date(2026, 11, 22)).request_date == date(2026, 11, 22)
