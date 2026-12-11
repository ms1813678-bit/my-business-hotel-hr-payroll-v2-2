"""Lateness is charged against a shift a schedule assigned, never against one inferred from the punch itself.

A Reception employee who arrived at 09:00 was matched to the 07:00 shift (120 minutes is the matching window) and
charged two hours of lateness for arriving at the hour the match was derived from: 75.00 on a 9,000 basic, every day
of a month with no schedule at all. The window now carries its source, and a window the punch suggested charges
nothing (Instinct, 10 Dec 2026).
"""
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from datetime import time

from app.attendance_reconciliation import build_monthly_reconciliation_proposals
from app.attendance_workflow import persist_daily_attendance_proposal
from app.lateness_rules import month_lateness_limits
from app.payroll_workflow import _attendance_lateness, record_late_early_minutes

BASIC = Decimal("9000")
DAILY_HOURS = Decimal("8")
PERIOD_START = date(2026, 11, 1)


def _record(day: int, source, clock_in_hour: int = 9):
    return SimpleNamespace(
        status="approved",
        work_date=PERIOD_START + timedelta(days=day - 1),
        schedule_source=source,
        scheduled_start_at=datetime(2026, 11, day, 7, 0),
        scheduled_end_at=datetime(2026, 11, day, 15, 0),
        approved_clock_in=datetime(2026, 11, day, clock_in_hour, 0),
        approved_clock_out=datetime(2026, 11, day, 17, 0),
        first_clock_in=None, last_clock_out=None,
        program_clock_in=None, program_clock_out=None,
        review_notes=None, worked_minutes=None,
    )


def _month(records):
    cancel_at, tolerated = month_lateness_limits(len(records), 30)
    return _attendance_lateness(records, BASIC, DAILY_HOURS, {}, (set(), False), cancel_at, tolerated)


def test_a_day_whose_window_came_from_the_punch_charges_no_lateness():
    records = [_record(day, "inferred") for day in range(1, 31)]
    late, early, deduction, by_day = _month(records)
    assert (late, early, deduction) == (0, 0, Decimal("0"))
    assert by_day == {}
    assert record_late_early_minutes(records[0]) == (0, 0)


def test_a_day_with_a_scheduled_shift_still_charges_the_minutes_it_always_did():
    """The rule itself is untouched: a scheduled 07:00 against a 09:00 punch is still two hours a day."""
    records = [_record(day, "schedule") for day in range(1, 31)]
    late, early, deduction, by_day = _month(records)
    assert late == 120 * 30
    assert deduction == Decimal("2250.00")
    assert len(by_day) == 30
    assert record_late_early_minutes(records[0]) == (120, 0)


def test_one_scheduled_day_is_the_75_00_the_reviewer_saw():
    late, early, deduction, by_day = _month([_record(1, "schedule")])
    assert (late, deduction) == (120, Decimal("75.00"))


def test_a_day_the_schedule_calls_rest_charges_no_lateness_even_with_a_shift():
    """The schedule says rest or leave and the day carries punches: no lateness until HR reviews the day."""
    late, early, deduction, by_day = _month([_record(1, "schedule_off_conflict")])
    assert (late, deduction, by_day) == (0, Decimal("0"), {})
    assert record_late_early_minutes(_record(1, "schedule_off_conflict")) == (0, 0)


def test_a_row_with_no_recorded_source_is_priced_at_zero():
    """A row from before the column carries a window nobody can trace to a schedule: no deduction rests on a guess."""
    late, early, deduction, by_day = _month([_record(1, None)])
    assert (late, early, deduction, by_day) == (0, 0, Decimal("0"), {})


def test_the_assistant_and_payroll_report_the_same_minutes():
    """HR takes decisions on the assistant's figure, so it reads payroll's rule instead of recomputing it."""
    from app.ai_hr_queries import _classify_attendance_row

    inferred = _record(1, "inferred")
    flags = dict(_classify_attendance_row(inferred))
    assert "late_in" not in flags
    assert flags.get("lateness_not_charged") == "inferred"
    assert record_late_early_minutes(inferred) == (0, 0)

    scheduled = _record(1, "schedule")
    flags = dict(_classify_attendance_row(scheduled))
    assert flags.get("late_in") == 120
    assert "lateness_not_charged" not in flags
    assert record_late_early_minutes(scheduled) == (120, 0)


def test_a_day_the_schedule_calls_rest_is_reported_as_not_charged():
    from app.ai_hr_queries import _classify_attendance_row

    flags = dict(_classify_attendance_row(_record(1, "schedule_off_conflict")))
    assert "late_in" not in flags
    assert flags.get("lateness_not_charged") == "schedule_off_conflict"


RECEPTION = {"id": 7, "name": "REC-0700", "start_time": time(7, 0), "end_time": time(15, 0),
             "match_before_minutes": 120, "match_after_minutes": 120}


def _proposals(**overrides):
    arguments = dict(
        employees=[{"id": 1, "department_id": 10}],
        period_start=date(2026, 11, 1), period_end=date(2026, 11, 1),
        program_events=[],
        fingerprint_events=[{"employee_id": 1, "punch_at": datetime(2026, 11, 1, 9, 0)},
                            {"employee_id": 1, "punch_at": datetime(2026, 11, 1, 17, 0)}],
        patterns_by_department={10: [RECEPTION]},
        security_assignments=[],
        security_department_id=99,
        security_approved_dates=set(),
    )
    arguments.update(overrides)
    return build_monthly_reconciliation_proposals(**arguments)


def test_the_reconciliation_says_when_the_window_came_from_the_punch():
    proposals = _proposals()
    assert len(proposals) == 1
    proposal = proposals[0]["proposal"]
    assert proposal["scheduled_start_at"] == datetime(2026, 11, 1, 7, 0)
    assert proposal["schedule_source"] == "inferred"


def test_a_roster_day_is_a_scheduled_shift():
    proposals = _proposals(employees=[{"id": 1, "department_id": 99}], patterns_by_department={99: [RECEPTION]},
                           security_assignments=[{"id": 5, "employee_id": 1, "work_date": date(2026, 11, 1),
                                                  "shift_pattern_id": 7}],
                           security_department_id=99)
    assert proposals[0]["proposal"]["schedule_source"] == "schedule"


@pytest.fixture()
def session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base
    from app.models import Department, Employee

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    department = Department(name="الاستقبال", name_en="Reception", active=True)
    db.add(department)
    db.flush()
    db.add(Employee(code="MY-0003", full_name="موظف استقبال", department_id=department.id,
                    position="موظف استقبال", hire_date=date(2025, 1, 1), status="active",
                    basic_salary=BASIC, daily_hours=DAILY_HOURS))
    db.commit()
    try:
        yield db
    finally:
        db.close()


def test_the_stored_day_carries_the_source_and_the_reason(session):
    from app.models import AttendanceDailyRecord

    db_session = session
    record = persist_daily_attendance_proposal(
        db_session, employee_id=1,
        proposal={"work_date": date(2026, 11, 1), "status": "ready_for_review", "issues": [],
                  "shift_pattern_id": None, "scheduled_start_at": datetime(2026, 11, 1, 7, 0),
                  "scheduled_end_at": datetime(2026, 11, 1, 15, 0), "schedule_source": "inferred",
                  "program_clock_in": None, "program_clock_out": None, "first_clock_in": None,
                  "last_clock_out": None, "worked_minutes": None},
        actor="hr-admin")
    stored = db_session.get(AttendanceDailyRecord, record.id)
    assert stored.schedule_source == "inferred"
    # No sentence is written on an ordinary day: the reason belongs on the three-source review item and the month
    # warning, not on a row that only says "the punch chose this window" (Instinct, 10 Dec 2026, after Instinct withdrew
    # the earlier instruction to write source_missing here).
    assert stored.review_notes is None
    assert stored.status == "ready_for_review"


def _day_facts(shift_start=None, shift_end=None, is_off=False, leave_code=None):
    from app.threeway_types import DayFacts

    return DayFacts(source="schedule", employee_id=1, work_date=date(2026, 11, 1), shift_start=shift_start,
                    shift_end=shift_end, is_off=is_off, leave_code=leave_code)


def test_the_schedule_sets_the_window_and_the_source():
    """The schedule says the shift starts at 09:00; the punch at 09:00 is on time, not two hours late."""
    nine = {"id": 8, "name": "HK-0900", "start_time": time(9, 0), "end_time": time(17, 0),
            "match_before_minutes": 120, "match_after_minutes": 120}
    proposals = _proposals(patterns_by_department={10: [RECEPTION, nine]},
                           schedule_facts={(1, date(2026, 11, 1)): _day_facts(shift_start=time(9, 0))})
    proposal = proposals[0]["proposal"]
    assert proposal["scheduled_start_at"] == datetime(2026, 11, 1, 9, 0)
    assert proposal["schedule_source"] == "schedule"
    assert record_late_early_minutes(SimpleNamespace(
        schedule_source=proposal["schedule_source"], scheduled_start_at=proposal["scheduled_start_at"],
        scheduled_end_at=proposal["scheduled_end_at"], approved_clock_in=datetime(2026, 11, 1, 9, 0),
        approved_clock_out=datetime(2026, 11, 1, 17, 0), first_clock_in=None, last_clock_in=None,
        last_clock_out=None, program_clock_in=None, program_clock_out=None)) == (0, 0)


def test_a_scheduled_07_00_shift_still_charges_the_two_hours():
    proposals = _proposals(schedule_facts={(1, date(2026, 11, 1)): _day_facts(shift_start=time(7, 0))})
    proposal = proposals[0]["proposal"]
    assert proposal["scheduled_start_at"] == datetime(2026, 11, 1, 7, 0)
    assert proposal["schedule_source"] == "schedule"
    assert record_late_early_minutes(SimpleNamespace(
        schedule_source=proposal["schedule_source"], scheduled_start_at=proposal["scheduled_start_at"],
        scheduled_end_at=proposal["scheduled_end_at"], approved_clock_in=datetime(2026, 11, 1, 9, 0),
        approved_clock_out=datetime(2026, 11, 1, 17, 0), first_clock_in=None, last_clock_in=None,
        last_clock_out=None, program_clock_in=None, program_clock_out=None)) == (120, 0)


def test_a_day_the_schedule_calls_off_is_not_a_scheduled_shift():
    proposals = _proposals(schedule_facts={(1, date(2026, 11, 1)): _day_facts(is_off=True)})
    assert proposals[0]["proposal"]["schedule_source"] == "inferred"


def test_a_leave_day_is_not_a_scheduled_shift():
    proposals = _proposals(schedule_facts={(1, date(2026, 11, 1)): _day_facts(leave_code="A")})
    assert proposals[0]["proposal"]["schedule_source"] == "inferred"


SCHEDULE_0800 = SimpleNamespace(shift_start=time(8, 0), shift_end=None, is_off=False, leave_code=None)


def _schedule_proposals(**overrides):
    """One 08:00 day the schedule assigned, with punches inside the window it should have."""
    arguments = {
        "employees": [{"id": 1, "department_id": 10, "daily_hours": 8}],
        "patterns_by_department": {},
        "fingerprint_events": [{"employee_id": 1, "punch_at": datetime(2026, 11, 1, 8, 0)},
                               {"employee_id": 1, "punch_at": datetime(2026, 11, 1, 16, 0)}],
        "schedule_facts": {(1, date(2026, 11, 1)): SCHEDULE_0800},
    }
    arguments.update(overrides)
    return build_monthly_reconciliation_proposals(
        period_start=date(2026, 11, 1), period_end=date(2026, 11, 1), program_events=[],
        security_assignments=[], security_department_id=99, security_approved_dates=set(), **arguments)


def test_a_schedule_start_with_no_department_pattern_takes_its_length_from_the_contract():
    """A night shift that starts at 20:00 with eight contract hours ends at 04:00, on the hour (11 Dec 2026)."""
    proposal = _schedule_proposals(
        schedule_facts={(1, date(2026, 11, 1)): SimpleNamespace(shift_start=time(20, 0), shift_end=None,
                                                               is_off=False, leave_code=None)},
        fingerprint_events=[{"employee_id": 1, "punch_at": datetime(2026, 11, 1, 20, 5)},
                            {"employee_id": 1, "punch_at": datetime(2026, 11, 2, 4, 0)}],
    )[0]["proposal"]
    assert proposal["scheduled_start_at"] == datetime(2026, 11, 1, 20, 0)
    assert proposal["scheduled_end_at"] == datetime(2026, 11, 2, 4, 0)
    assert proposal["schedule_source"] == "schedule"


def test_a_matching_department_pattern_still_wins_over_the_contract_hours():
    proposal = _schedule_proposals(
        patterns_by_department={10: [{"id": 4, "name": "MORNING", "start_time": time(8, 0), "end_time": time(14, 0),
                                      "match_before_minutes": 60, "match_after_minutes": 60}]},
    )[0]["proposal"]
    assert proposal["scheduled_end_at"] == datetime(2026, 11, 1, 14, 0)
    assert proposal["schedule_source"] == "schedule"


def test_without_contract_hours_the_schedule_names_no_window():
    """No pattern and no contract hours means no window, so the day is not turned into a scheduled shift."""
    proposal = _schedule_proposals(employees=[{"id": 1, "department_id": 10}])[0]["proposal"]
    assert proposal.get("scheduled_start_at") is None and proposal.get("scheduled_end_at") is None
    assert proposal.get("schedule_source") in (None, "inferred")
