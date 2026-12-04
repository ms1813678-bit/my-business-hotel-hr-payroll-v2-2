"""U6: the fingerprint adapter gives one DayFacts per employee-day from the month's fingerprint batch only."""
from datetime import date, datetime, time
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, ShiftPattern
from app.threeway_adapter_fingerprint import facts_for_month
from tests.helpers.month_fixture import seed_month_batches

START, END = date(2026, 11, 1), date(2026, 11, 30)


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        day_dept = Department(name="Housekeeping", active=True)
        night_dept = Department(name="Reception", active=True)
        session.add_all([day_dept, night_dept])
        session.flush()
        session.add_all([
            ShiftPattern(department_id=day_dept.id, code="D", name="Day", start_time=time(8), end_time=time(16),
                         match_before_minutes=60, match_after_minutes=60, active=True),
            ShiftPattern(department_id=night_dept.id, code="N", name="Night", start_time=time(23), end_time=time(7),
                         match_before_minutes=60, match_after_minutes=60, active=True)])
        for code, dept in (("E1", day_dept), ("E2", night_dept)):
            session.add(Employee(code=code, full_name=code, department_id=dept.id, position="x", hire_date=date(2024, 1, 1),
                                 status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8")))
        session.commit()
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


def seed(db, employee_id, *moments, start=START, end=END):
    seed_month_batches(db, period_start=start, period_end=end,
                       punches=[(employee_id, f"E{employee_id}", f"E{employee_id}", m) for m in moments])
    db.commit()


def dt(day, h, m=0):
    return datetime(2026, 11, day, h, m)


def test_normal_day_has_first_in_last_out_and_count(db):
    seed(db, 1, dt(10, 8, 2), dt(10, 12), dt(10, 16, 5))
    f = facts_for_month(db, START, END)[(1, date(2026, 11, 10))]
    assert (f.source, f.punch_count, f.clock_in, f.clock_out) == ("fingerprint", 3, dt(10, 8, 2), dt(10, 16, 5))
    assert f.evidence_ref.startswith("fingerprint_batch:")


def test_overnight_shift_keeps_its_start_date(db):
    seed(db, 2, dt(10, 23, 2), dt(11, 7, 4))
    facts = facts_for_month(db, START, END)
    f = facts[(2, date(2026, 11, 10))]
    assert (f.punch_count, f.clock_in, f.clock_out) == (2, dt(10, 23, 2), dt(11, 7, 4))
    assert facts[(2, date(2026, 11, 11))].punch_count == 0      # the morning out is not a new day


def test_last_night_of_month_takes_its_out_from_the_first_of_next_month(db):
    seed(db, 2, dt(30, 23, 5), datetime(2026, 12, 1, 7, 3), end=END)
    # the fingerprint file of this month runs one day past the month end
    from app.models import AttendanceImportBatch
    for b in db.query(AttendanceImportBatch).filter_by(source_type="fingerprint"):
        b.period_end = date(2026, 12, 1)
    db.commit()
    facts = facts_for_month(db, START, END)
    f = facts[(2, END)]
    assert (f.punch_count, f.clock_in, f.clock_out) == (2, dt(30, 23, 5), datetime(2026, 12, 1, 7, 3))
    assert max(day for (_, day) in facts) == END


def test_previous_nights_out_on_the_first_is_not_this_months_punch(db):
    seed(db, 2, dt(30, 23, 5), datetime(2026, 12, 1, 7, 3), start=date(2026, 12, 1), end=date(2026, 12, 31))
    f = facts_for_month(db, date(2026, 12, 1), date(2026, 12, 31))[(2, date(2026, 12, 1))]
    assert f.punch_count == 0 and f.clock_in is None


def test_duplicate_identical_punches_count_once(db):
    seed(db, 1, dt(10, 8), dt(10, 8), dt(10, 16), dt(10, 16))
    f = facts_for_month(db, START, END)[(1, date(2026, 11, 10))]
    assert (f.punch_count, f.clock_in, f.clock_out) == (2, dt(10, 8), dt(10, 16))


def test_only_duplicates_of_one_moment_is_a_single_punch_without_out(db):
    seed(db, 1, dt(10, 8), dt(10, 8))
    f = facts_for_month(db, START, END)[(1, date(2026, 11, 10))]
    assert (f.punch_count, f.clock_in, f.clock_out) == (1, dt(10, 8), None)


def test_single_punch_gives_in_only(db):
    seed(db, 1, dt(10, 8, 1))
    f = facts_for_month(db, START, END)[(1, date(2026, 11, 10))]
    assert (f.punch_count, f.clock_in, f.clock_out) == (1, dt(10, 8, 1), None)


def test_no_punches_gives_zero_count_not_a_missing_source(db):
    seed(db, 1, dt(10, 8), dt(10, 16))
    facts = facts_for_month(db, START, END)
    f = facts[(1, date(2026, 11, 12))]
    assert (f.punch_count, f.clock_in, f.clock_out) == (0, None, None)
    assert (2, date(2026, 11, 12)) in facts           # an employee with no punch all month still has a fact for each day


def test_no_fingerprint_batch_gives_nothing_and_the_program_batch_is_never_read(db):
    assert facts_for_month(db, START, END) == {}
    from app.models import AttendanceImportBatch
    seed(db, 1, dt(10, 8), dt(10, 16))
    for b in db.query(AttendanceImportBatch).filter_by(source_type="fingerprint"):
        b.status = "needs_review"
    db.commit()
    assert facts_for_month(db, START, END) == {}      # the program batch has the same punches and is ignored
