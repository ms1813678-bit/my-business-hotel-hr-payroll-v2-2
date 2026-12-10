"""Weekly schedule return (U3): a clean week is stored, every bad cell is reported without writing, and a file that is
not this week's own file is refused. Runs on the migrated PostgreSQL database, so U1's real tables and triggers apply."""
import json
import random
from datetime import date, time
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import delete, select

from app import schedule_return as sr
from app.db import SessionLocal
from app.models import AdminAccount, AuditLog, Department, Employee, ScheduleCell, ScheduleWeek
from app.threeway_adapter_schedule import weekly_facts_for_month

WEEK_START = date(2026, 12, 5)          # a Saturday, so the week is 5..11 December 2026
SHEET, MANIFEST_SHEET = "الجدول", "البيان"


@pytest.fixture()
def db():
    token = uuid4().hex[:8]
    session = SessionLocal()
    housekeeping = Department(name=f"Housekeeping-{token}", active=True)
    reception = Department(name=f"Reception-{token}", active=True)
    session.add_all([housekeeping, reception])
    session.flush()
    employees = {}
    for code, name, department in (("H1", "أحمد", housekeeping), ("H2", "منى", housekeeping),
                                   ("R1", "سامي", reception)):
        employees[code] = Employee(code=f"{code}-{token}", full_name=name, department_id=department.id,
                                   position="Attendant", hire_date=date(2020, 1, 1),
                                   basic_salary=Decimal(6000), daily_hours=Decimal(8))
    session.add_all(employees.values())
    session.commit()
    departments = [housekeeping.id, reception.id]
    yield session, {"token": token, "departments": departments,
                    "housekeeping": housekeeping.id, "reception": reception.id,
                    "employees": {code: row.id for code, row in employees.items()}}
    session.rollback()
    week_ids = [row[0] for row in session.execute(
        select(ScheduleWeek.id).where(ScheduleWeek.department_id.in_(departments))).all()]
    if week_ids:
        session.execute(delete(ScheduleCell).where(ScheduleCell.week_id.in_(week_ids)))
        # audit_logs are immutable by trigger; the rows stay as the test's own record
        session.execute(delete(ScheduleWeek).where(ScheduleWeek.id.in_(week_ids)))
    session.execute(delete(Employee).where(Employee.department_id.in_(departments)))
    session.execute(delete(Department).where(Department.id.in_(departments)))
    session.commit()
    session.close()


def actor():
    return AdminAccount(username="hr-manager", password_hash="x", active=True, role="assistant_manager")


def _export_id():
    return random.randint(1, 999_999_999)


def _week(db, seed, *, department="housekeeping", week_start=WEEK_START, export_id=None, status="draft"):
    export_id = export_id or _export_id()
    week = ScheduleWeek(department_id=seed[department], week_start=week_start, status=status,
                        export_id=export_id, created_by="hr")
    db.add(week)
    db.commit()
    return week.id, export_id


def build_week(db, seed, *, department="housekeeping", week_start=WEEK_START, export_id=None,
               values=None, digest=True, employee_ids=None, layout=True, wrap=False):
    """A returned week workbook laid out the way the export lays it out: 7 date columns from C, employees from row 7."""
    values = values or {}
    codes = {code: row for code, row in seed["employees"].items()}
    employee_ids = employee_ids or [codes["H1"], codes["H2"]]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = SHEET
    sheet["A1"] = "M.Y. BUSINESS HOTEL | " + department
    sheet["A2"] = f"الأسبوع: {week_start.isoformat()}"
    for offset in range(7):
        sheet.cell(6, 3 + offset, f"{(week_start.toordinal() + offset)}")
    for index, employee_id in enumerate(employee_ids):
        code = next((code for code, value in codes.items() if value == employee_id), "?")
        sheet.cell(7 + index, 1, f"{code}-{seed['token']}")
        sheet.cell(7 + index, 2, "موظف")
        for offset in range(7):
            value = values.get((employee_id, offset))
            if value is not None:
                sheet.cell(7 + index, 3 + offset, value)
    manifest = {"version": 1, "export_id": export_id, "department_id": seed[department],
                "week_start": week_start.isoformat(), "employee_ids": list(employee_ids)}
    if layout:
        manifest.update(first_employee_row=7, first_date_column=3)
    if digest:
        manifest["immutable_digest"] = sr.immutable_digest(workbook, sr.decode_week_manifest(json.dumps(manifest)))
    hidden = workbook.create_sheet(MANIFEST_SHEET)
    hidden.sheet_state = "hidden"
    hidden["A1"] = json.dumps({"version": 1, "manifest": manifest} if wrap else manifest, ensure_ascii=False)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _cells(db, week_id):
    return db.execute(select(ScheduleCell).where(ScheduleCell.week_id == week_id)
                      .order_by(ScheduleCell.employee_id, ScheduleCell.work_date)).scalars().all()


def test_clean_return_stores_every_kind_and_marks_the_week_returned(db):
    session, seed = db
    first, second = seed["employees"]["H1"], seed["employees"]["H2"]
    week_id, export_id = _week(session, seed)
    payload = build_week(session, seed, export_id=export_id,
                         values={(first, 0): "09:00", (first, 1): "سنوية", (first, 2): "OFF",
                                 (second, 0): "٠٨:٣٠", (second, 1): "Weekly Rest"})
    parsed = sr.parse_returned_week(session, payload)
    assert parsed.issues == ()
    sr.store_returned_week(session, parsed, actor())
    rows = {(row.employee_id, row.work_date.day): (row.kind, row.shift_start, row.leave_name)
            for row in _cells(session, week_id)}
    assert rows[(first, 5)] == ("shift", time(9, 0), None)
    assert rows[(first, 6)] == ("leave", None, "annual")          # the leave type code, language neutral
    assert rows[(first, 7)] == ("off", None, None)
    assert rows[(second, 5)] == ("shift", time(8, 30), None)       # Arabic-Indic digits accepted
    assert rows[(second, 6)] == ("leave", None, "weekly_rest")     # English leave name accepted
    assert (second, 8) not in rows                                 # an empty cell is not recorded
    assert session.get(ScheduleWeek, week_id).status == "returned"
    assert [row.action for row in session.scalars(
        select(AuditLog).where(AuditLog.entity_type == "schedule_week",
                               AuditLog.entity_id == str(week_id)))] == ["schedule_week_returned"]


def test_bad_time_is_reported_per_cell_and_nothing_is_written(db):
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    parsed = sr.parse_returned_week(session, build_week(
        session, seed, export_id=export_id, values={(first, 0): "25:00", (first, 1): "9:70", (first, 2): "9"}))
    assert parsed.cells == ()
    assert [(issue.code, issue.work_date.day, issue.cell) for issue in parsed.issues] == [
        ("invalid_time", 5, "C7"), ("invalid_time", 6, "D7"), ("invalid_time", 7, "E7")]
    with pytest.raises(sr.ScheduleReturnRefused):
        sr.store_returned_week(session, parsed, actor())
    assert _cells(session, week_id) == []


def test_unknown_leave_name_is_reported_and_nothing_is_written(db):
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    parsed = sr.parse_returned_week(session, build_week(
        session, seed, export_id=export_id, values={(first, 0): "إجازة زواج"}))
    assert parsed.cells == ()
    assert [(issue.code, issue.raw) for issue in parsed.issues] == [("unknown_leave", "إجازة زواج")]
    assert _cells(session, week_id) == []


def test_a_changed_protected_cell_is_refused_as_tampered(db):
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    workbook = load_workbook(BytesIO(build_week(session, seed, export_id=export_id, values={(first, 0): "09:00"})))
    workbook[SHEET]["A1"] = "M.Y. BUSINESS HOTEL | Reception"      # a protected cell changed after the export
    stream = BytesIO()
    workbook.save(stream)
    with pytest.raises(sr.ScheduleReturnRefused, match="tampered_workbook"):
        sr.parse_returned_week(session, stream.getvalue())
    assert _cells(session, week_id) == []


def test_a_changed_employee_row_is_refused(db):
    session, seed = db
    first = seed["employees"]["H1"]
    _week_id, export_id = _week(session, seed)
    workbook = load_workbook(BytesIO(build_week(session, seed, export_id=export_id, values={(first, 0): "09:00"})))
    workbook[SHEET]["A7"] = "H9-unknown"                            # an employee who is not in this department
    stream = BytesIO()
    workbook.save(stream)
    with pytest.raises(sr.ScheduleReturnRefused, match="tampered_workbook"):
        sr.parse_returned_week(session, stream.getvalue())


def test_foreign_and_wrong_department_files_are_refused(db):
    session, seed = db
    _week_id, export_id = _week(session, seed)
    with pytest.raises(sr.ScheduleReturnRefused, match="foreign_workbook"):
        sr.parse_returned_week(session, build_week(session, seed, export_id=_export_id()))
    with pytest.raises(sr.ScheduleReturnRefused, match="wrong_department"):
        sr.parse_returned_week(session, build_week(session, seed, department="reception", export_id=export_id))


def test_re_return_replaces_an_earlier_return(db):
    """The approved-week half of this test pinned a status nothing ever sets; it moved to the archive branch."""
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    sr.store_returned_week(session, sr.parse_returned_week(
        session, build_week(session, seed, export_id=export_id, values={(first, 0): "09:00"})), actor())
    sr.store_returned_week(session, sr.parse_returned_week(
        session, build_week(session, seed, export_id=export_id, values={(first, 0): "10:00"})), actor())
    assert [(row.shift_start, row.work_date.day) for row in _cells(session, week_id)] == [(time(10, 0), 5)]


def test_weekly_facts_map_the_stored_week_and_ignore_a_draft(db):
    session, seed = db
    first, second = seed["employees"]["H1"], seed["employees"]["H2"]
    _week_id, export_id = _week(session, seed)
    sr.store_returned_week(session, sr.parse_returned_week(session, build_week(
        session, seed, export_id=export_id,
        values={(first, 0): "09:00", (first, 1): "مرضية", (first, 2): "OFF"})), actor())
    facts = weekly_facts_for_month(session, WEEK_START, date(2026, 12, 11))
    shift = facts[(first, date(2026, 12, 5))]
    assert (shift.source, shift.shift_start, shift.is_off, shift.leave_code) == ("schedule", time(9, 0), False, None)
    assert facts[(first, date(2026, 12, 6))].leave_code == "sick"
    assert facts[(first, date(2026, 12, 7))].is_off is True
    assert (second, date(2026, 12, 5)) not in facts
    # a draft week that was never returned does not vote
    draft_id, _ = _week(session, seed, week_start=date(2026, 12, 12))
    session.add(ScheduleCell(week_id=draft_id, employee_id=first, work_date=date(2026, 12, 12),
                             kind="shift", shift_start=time(8, 0)))
    session.commit()
    assert (first, date(2026, 12, 12)) not in weekly_facts_for_month(session, date(2026, 12, 1), date(2026, 12, 31))


def test_a_manifest_without_a_digest_still_returns_when_the_identity_matches(db):
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    parsed = sr.parse_returned_week(session, build_week(session, seed, export_id=export_id,
                                                        values={(first, 0): "09:00"}, digest=False))
    assert parsed.issues == ()
    sr.store_returned_week(session, parsed, actor())
    assert [row.shift_start for row in _cells(session, week_id)] == [time(9, 0)]


def test_a_formula_cell_is_evidence_of_nothing(db):
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    parsed = sr.parse_returned_week(session, build_week(session, seed, export_id=export_id,
                                                        values={(first, 0): "=TODAY()"}))
    assert parsed.cells == ()
    assert [issue.code for issue in parsed.issues] == ["formula_is_not_day_evidence"]
    assert _cells(session, week_id) == []


def test_an_excel_time_cell_is_a_shift(db):
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    sr.store_returned_week(session, sr.parse_returned_week(
        session, build_week(session, seed, export_id=export_id, values={(first, 0): time(9, 30)})), actor())
    assert [(row.shift_start, row.work_date.day) for row in _cells(session, week_id)] == [(time(9, 30), 5)]


def test_a_manifest_in_the_department_codec_shape_is_accepted(db):
    """U2 was told to follow the department workbook codec, which wraps its fields under "manifest" and need not name
    the layout: the parser accepts that shape and finds the employee grid itself."""
    session, seed = db
    first = seed["employees"]["H1"]
    week_id, export_id = _week(session, seed)
    parsed = sr.parse_returned_week(session, build_week(
        session, seed, export_id=export_id, values={(first, 0): "09:00"}, layout=False, wrap=True))
    assert parsed.issues == ()
    sr.store_returned_week(session, parsed, actor())
    assert [(row.shift_start, row.work_date.day) for row in _cells(session, week_id)] == [(time(9, 0), 5)]


def test_a_cell_just_before_midnight_clips_to_the_last_minute():
    """SCH-2 (9 Dec 2026): 0.9999 is 23:59:51 in Excel. It used to round to 1440 minutes and time(24, 0) raised a raw
    English ValueError that reached the user as the issue code."""
    from datetime import time

    assert sr._cell_time(0.9999) == time(23, 59)
    assert sr._cell_time(0.999999) == time(23, 59)
    assert sr._cell_time(0.5) == time(12, 0)
    for fraction in (0.99999, 0.9999, 0.9995, 0.9986, 0.0, 0.25):
        assert sr._cell_time(fraction) is not None, f"{fraction} is a clock time, not a refusal"


SCHEDULE_REFUSAL_CODES = (
    "foreign_workbook", "wrong_department", "wrong_week", "manifest_missing", "manifest_invalid", "manifest_layout",
    "manifest_version", "manifest_export_id", "manifest_department", "manifest_employees", "manifest_week_start",
    "manifest_sheet_missing", "manifest_duplicate_key", "week_sheet_missing", "week_grid_missing",
    "tampered_workbook", "unreadable_workbook", "unsafe_workbook", "issues_must_be_cleared",
    "invalid_time", "unknown_employee_code", "unknown_leave", "invalid_cell_value", "formula_is_not_day_evidence",
)


def test_every_refusal_code_has_a_sentence_in_all_three_languages():
    """SCH-3 (9 Dec 2026): nineteen of these codes reached the user as the raw English code in every language."""
    import re

    from app.attendance_reasons import reason_text

    for code in SCHEDULE_REFUSAL_CODES:
        for language in ("ar", "en", "zh"):
            shown = reason_text(code, language)
            assert shown != code, f"{code} has no {language} sentence"
            assert shown.strip(), f"{code} has an empty {language} sentence"
        assert not re.search(r"[A-Za-z]{4,}_", reason_text(code, "ar")), f"{code} leaks its code into Arabic"


def test_an_unknown_code_prints_a_sentence_not_the_code():
    from app.schedule_routes import UNKNOWN_ISSUE, _code_text

    for language in ("ar", "en", "zh"):
        shown = _code_text("some_future_code", language)
        assert shown == UNKNOWN_ISSUE[language]
        assert "some_future_code" not in shown


def test_an_approved_week_stays_in_the_schedule_evidence(db):
    """Review, 10 Dec 2026: week_cells() read returned weeks only, so approving a week silently removed it from the
    schedule evidence while the month view still showed its cells."""
    session, seed = db
    approved_week, _ = _week(session, seed, status="approved")
    returned_week, _ = _week(session, seed, week_start=date(2026, 12, 12), status="returned")
    draft_week, _ = _week(session, seed, week_start=date(2026, 12, 19), status="draft")
    employee = seed["employees"]["H1"]
    for week_id, work_date in ((approved_week, date(2026, 12, 6)), (returned_week, date(2026, 12, 13)),
                               (draft_week, date(2026, 12, 20))):
        session.add(ScheduleCell(week_id=week_id, employee_id=employee, work_date=work_date, kind="shift",
                                 shift_start=time(8, 0)))
    session.commit()
    rows = sr.week_cells(session, date(2026, 12, 5), date(2026, 12, 25))
    dates = {row[1] for row in rows}
    assert date(2026, 12, 6) in dates, "an approved week is the manager's answer and belongs in the evidence"
    assert date(2026, 12, 13) in dates
    assert date(2026, 12, 20) not in dates, "a draft is not the manager's answer"
