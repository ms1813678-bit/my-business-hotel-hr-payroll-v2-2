"""Mo, 29 Nov 2026 9:16:54, answer '1' (rest/leave punch note): a punch on a day with a registered CONFIRMED leave (including
weekly rest) or an official holiday gets a note from the registered data only. Draft and cancelled leave records do not.
Holidays are note-only: the row, its status and the worked time stay unchanged; HR decides."""
from datetime import date, datetime, time
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.attendance_workflow import prepare_and_persist_monthly_reconciliation
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendancePunch, AuditLog, Department, Employee, EmployeeServicePeriod, LeaveHoliday,
                        LeaveRecord, LeaveType, SecurityShiftAssignment, ShiftPattern)
from tests.test_attendance_workflow import db_session  # noqa: F401

DAY = date(2026, 11, 6)
NOTE = "attendance_on_official_holiday"
CONFLICT = "attendance_conflicts_with_confirmed_leave"


def run(db, leaves=(), holidays=(), type_code="weekly_rest"):
    dept = db.scalar(select(Department).where(Department.name == "Attendance Test"))
    security = Department(name="Security", active=True)
    db.add(security); db.flush()
    guards = []
    for index in (1, 2):                        # the reconciliation requires at least two active guards
        guard = Employee(code=f"SEC-{index}", full_name=f"Guard {index}", department_id=security.id, position="Security",
                         hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(guard); db.flush()
        db.add(EmployeeServicePeriod(employee_id=guard.id, start_date=date(2024, 1, 1), end_date=None, start_reason="Synthetic"))
        guards.append(guard)
    guard_shift = ShiftPattern(department_id=security.id, code="DAY", name="Day", start_time=time(8, 0), end_time=time(20, 0),
                               match_before_minutes=60, match_after_minutes=60, active=True)
    guard_night = ShiftPattern(department_id=security.id, code="NIGHT", name="Night", start_time=time(20, 0), end_time=time(8, 0),
                               match_before_minutes=60, match_after_minutes=60, active=True)
    db.add_all([guard_shift, guard_night]); db.flush()
    for guard, pattern in zip(guards, (guard_shift, guard_night)):
        db.add(SecurityShiftAssignment(employee_id=guard.id, work_date=DAY, shift_pattern_id=pattern.id))
    db.add(AuditLog(actor="hr-admin", action="security_roster_day_approved", entity_type="security_roster",
                    entity_id=DAY.isoformat(), reason="Synthetic roster approval"))
    db.add(ShiftPattern(department_id=dept.id, code="DAY", name="Day", start_time=time(8, 0), end_time=time(16, 0),
                        match_before_minutes=60, match_after_minutes=60, active=True))
    employee = db.scalar(select(Employee).where(Employee.code == "ATT-001"))
    leave_type = LeaveType(code=type_code, name_ar="راحة", name_en="Rest", is_paid=True, tracks_balance=True, active=True)
    db.add(leave_type); db.flush()
    ids = []
    for status, start, end in leaves:
        record = LeaveRecord(employee_id=employee.id, leave_type_id=leave_type.id, start_date=start, end_date=end,
                             calendar_days=(end - start).days + 1, charged_days=Decimal((end - start).days + 1),
                             reason="synthetic", status=status, created_by="hr-admin")
        db.add(record); db.flush(); ids.append(record.id)
    for day in holidays:
        db.add(LeaveHoliday(holiday_date=day, name="Synthetic holiday", created_by="hr-admin"))
    program = AttendanceImportBatch(source_type="program_report", period_start=DAY, period_end=DAY, original_filename="p.xlsx",
                                    file_sha256="a" * 64, uploaded_by="hr-admin", status="parsed", row_count=0, issue_count=0)
    finger = AttendanceImportBatch(source_type="fingerprint", period_start=DAY, period_end=DAY, original_filename="f.xlsx",
                                   file_sha256="b" * 64, uploaded_by="hr-admin", status="parsed", row_count=2, issue_count=0)
    db.add_all([program, finger]); db.flush()
    for index, hour in enumerate((8, 16)):
        db.add(AttendancePunch(import_batch_id=finger.id, employee_id=employee.id, raw_employee_code="ATT-001",
                               raw_employee_name="Test Employee", punch_at=datetime(2026, 11, 6, hour, 0), raw_timestamp=f"{hour}:00",
                               event_type="PUNCH", source_sheet="Att.log report", source_row=2 + index, event_index=0))
    prepare_and_persist_monthly_reconciliation(db, program_batch_id=program.id, fingerprint_batch_id=finger.id,
                                               period_start=DAY, period_end=DAY, actor="hr-admin")
    db.commit()
    return db.scalars(select(AttendanceDailyRecord).join(Employee, Employee.id == AttendanceDailyRecord.employee_id).where(Employee.code == "ATT-001")).one(), ids


def test_a_normal_punch_day_has_no_note(db_session):
    record, _ = run(db_session)
    assert (record.status, record.review_notes, record.worked_minutes) == ("ready_for_review", None, 480)


def test_mos_example_a_punch_on_a_registered_confirmed_rest_day_is_flagged_with_the_leave_record(db_session):
    record, ids = run(db_session, leaves=[("confirmed", DAY, DAY)])
    assert record.review_notes == f"{CONFLICT}:records={ids[0]}" and record.worked_minutes == 480


@pytest.mark.parametrize("status", ["draft", "cancelled"])
def test_draft_and_cancelled_leave_records_do_not_flag_the_day(db_session, status):
    record, _ = run(db_session, leaves=[(status, DAY, DAY)])
    assert (record.status, record.review_notes) == ("ready_for_review", None)


@pytest.mark.parametrize("start,end", [(date(2026, 11, 1), date(2026, 11, 5)), (date(2026, 11, 7), date(2026, 11, 9))])
def test_a_confirmed_leave_on_other_days_does_not_flag_the_day(db_session, start, end):
    record, _ = run(db_session, leaves=[("confirmed", start, end)])
    assert (record.status, record.review_notes) == ("ready_for_review", None)


@pytest.mark.parametrize("start,end", [(date(2026, 11, 6), date(2026, 11, 9)), (date(2026, 11, 1), date(2026, 11, 6))])
def test_a_confirmed_leave_that_starts_or_ends_on_the_day_flags_it(db_session, start, end):
    record, ids = run(db_session, leaves=[("confirmed", start, end)])
    assert record.review_notes == f"{CONFLICT}:records={ids[0]}"


def test_an_official_holiday_is_only_a_note_the_row_status_and_worked_time_do_not_change(db_session):
    record, _ = run(db_session, holidays=[DAY])
    assert (record.status, record.review_notes, record.worked_minutes) == ("ready_for_review", NOTE, 480)


def test_a_holiday_on_another_day_adds_no_note(db_session):
    record, _ = run(db_session, holidays=[date(2026, 11, 5), date(2026, 11, 7)])
    assert record.review_notes is None


def test_a_holiday_and_a_confirmed_leave_on_the_same_day_give_both_notes(db_session):
    record, ids = run(db_session, leaves=[("confirmed", DAY, DAY)], holidays=[DAY])
    assert record.status == "needs_review" and record.review_notes == f"{CONFLICT}:records={ids[0]}; {NOTE}"
