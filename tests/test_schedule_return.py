"""Weekly schedule return (U3): a clean week is stored, every bad cell is reported without writing, and a file that is
not this week's own file is refused."""
from datetime import date, time
from decimal import Decimal
from io import BytesIO
import json

import pytest
from openpyxl import Workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import schedule_return as sr
from app.models import AdminAccount, AuditLog, Base, Department, Employee, LeaveType
from app.threeway_adapter_schedule import weekly_facts_for_month

WEEK_START = date(2026, 12, 5)          # a Saturday, so the week is 5..11 December 2026
SHEET, MANIFEST_SHEET = "الجدول", "البيان"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    # U1 owns these two tables (migration 0122); this local stand-in keeps the unit runnable before U1 merges.
    sr._META.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        housekeeping = Department(name="Housekeeping", active=True)
        reception = Department(name="Reception", active=True)
        session.add_all([housekeeping, reception])
        session.flush()
        for code, name_ar, name_en, paid in (("annual", "سنوية", "Annual", True), ("sick", "مرضية", "Sick", True),
                                             ("casual", "عارضة / طارئة", "Casual / Emergency", True),
                                             ("official_holiday", "عطلة رسمية", "Official Holiday", True),
                                             ("weekly_rest", "راحة أسبوعية", "Weekly Rest", True),
                                             ("unpaid", "بدون أجر", "Unpaid", False)):
            session.add(LeaveType(code=code, name_ar=name_ar, name_en=name_en, is_paid=paid,
                                  tracks_balance=paid, active=True))
        for code, name, department in (("H1", "أحمد", housekeeping), ("H2", "منى", housekeeping),
                                       ("R1", "سامي", reception)):
            session.add(Employee(code=code, full_name=name, department_id=department.id, position="Attendant",
                                 hire_date=date(2020, 1, 1), basic_salary=Decimal("6000"),
                                 daily_hours=Decimal("8")))
        session.commit()
        yield session


def actor():
    return AdminAccount(username="hr-manager", password_hash="x", active=True, role="assistant_manager")


def _ids(db, department="Housekeeping"):
    return [row[0] for row in db.execute(
        select(Employee.id).join(Department, Employee.department_id == Department.id)
        .where(Department.name == department).order_by(Employee.code)).all()]


def _week(db, department="Housekeeping", week_start=WEEK_START, export_id="exp-1", status="draft"):
    department_id = db.scalar(select(Department.id).where(Department.name == department))
    db.execute(sr.schedule_weeks.insert().values(department_id=department_id, week_start=week_start,
                                                 status=status, export_id=export_id, created_by="hr"))
    db.commit()
    return db.scalar(select(sr.schedule_weeks.c.id).where(sr.schedule_weeks.c.export_id == export_id))


def build_week(db, *, department="Housekeeping", week_start=WEEK_START, export_id="exp-1",
               values=None, digest=True, manifest_edit=None, employee_ids=None):
    """A returned week workbook laid out the way the export lays it out: 7 date columns from C, employees from row 7."""
    values = values or {}
    department_id = db.scalar(select(Department.id).where(Department.name == department))
    codes = {row[0]: row[1] for row in db.execute(select(Employee.id, Employee.code)).all()}
    names = {row[0]: row[1] for row in db.execute(select(Employee.id, Employee.full_name)).all()}
    employee_ids = employee_ids if employee_ids is not None else _ids(db, department)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = SHEET
    sheet["A1"] = "M.Y. BUSINESS HOTEL | " + department
    sheet["A2"] = f"الأسبوع: {week_start.isoformat()}"
    for offset in range(7):
        sheet.cell(6, 3 + offset, (week_start.toordinal() + offset))
    for index, employee_id in enumerate(employee_ids):
        sheet.cell(7 + index, 1, codes.get(employee_id, "?"))
        sheet.cell(7 + index, 2, names.get(employee_id, "?"))
        for offset in range(7):
            value = values.get((employee_id, offset))
            if value is not None:
                sheet.cell(7 + index, 3 + offset, value)
    manifest = {"version": 1, "export_id": export_id, "department_id": department_id,
                "week_start": week_start.isoformat(), "employee_ids": list(employee_ids),
                "first_employee_row": 7, "first_date_column": 3}
    if manifest_edit is not None:
        manifest_edit(manifest)
    if digest:
        manifest["immutable_digest"] = sr.immutable_digest(workbook, sr.decode_week_manifest(json.dumps(manifest)))
    hidden = workbook.create_sheet(MANIFEST_SHEET)
    hidden.sheet_state = "hidden"
    hidden["A1"] = json.dumps(manifest, ensure_ascii=False)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _cells(db, week_id):
    return db.execute(select(sr.schedule_cells).where(sr.schedule_cells.c.week_id == week_id)
                      .order_by(sr.schedule_cells.c.employee_id, sr.schedule_cells.c.work_date)).mappings().all()


def test_clean_return_stores_every_kind_and_marks_the_week_returned(db):
    first, second = _ids(db)
    week_id = _week(db)
    payload = build_week(db, values={(first, 0): "09:00", (first, 1): "سنوية", (first, 2): "OFF",
                                     (second, 0): "٠٨:٣٠", (second, 1): "Weekly Rest"})
    parsed = sr.parse_returned_week(db, payload)
    assert parsed.issues == ()
    sr.store_returned_week(db, parsed, actor())
    rows = {(row["employee_id"], row["work_date"].day): (row["kind"], row["shift_start"], row["leave_name"])
            for row in _cells(db, week_id)}
    assert rows[(first, 5)] == ("shift", time(9, 0), None)
    assert rows[(first, 6)] == ("leave", None, "annual")          # the leave type code, language neutral
    assert rows[(first, 7)] == ("off", None, None)
    assert rows[(second, 5)] == ("shift", time(8, 30), None)       # Arabic-Indic digits accepted
    assert rows[(second, 6)] == ("leave", None, "weekly_rest")     # English leave name accepted
    assert (second, 8) not in rows                                 # an empty cell is not recorded
    status = db.scalar(select(sr.schedule_weeks.c.status).where(sr.schedule_weeks.c.id == week_id))
    assert status == "returned"
    assert [row.action for row in db.scalars(select(AuditLog))] == ["schedule_week_returned"]


def test_bad_time_is_reported_per_cell_and_nothing_is_written(db):
    first = _ids(db)[0]
    week_id = _week(db)
    parsed = sr.parse_returned_week(db, build_week(db, values={(first, 0): "25:00", (first, 1): "9:70",
                                                               (first, 2): "9"}))
    assert parsed.cells == ()
    assert [(issue.code, issue.work_date.day, issue.cell) for issue in parsed.issues] == [
        ("invalid_time", 5, "C7"), ("invalid_time", 6, "D7"), ("invalid_time", 7, "E7")]
    with pytest.raises(sr.ScheduleReturnRefused):
        sr.store_returned_week(db, parsed, actor())
    assert _cells(db, week_id) == []


def test_unknown_leave_name_is_reported_and_nothing_is_written(db):
    first = _ids(db)[0]
    week_id = _week(db)
    parsed = sr.parse_returned_week(db, build_week(db, values={(first, 0): "إجازة زواج"}))
    assert parsed.cells == ()
    assert [(issue.code, issue.raw) for issue in parsed.issues] == [("unknown_leave", "إجازة زواج")]
    assert _cells(db, week_id) == []


def test_a_changed_protected_cell_is_refused_as_tampered(db):
    first = _ids(db)[0]
    week_id = _week(db)
    payload = bytearray(build_week(db, values={(first, 0): "09:00"}))
    # change the file after the export: an employee code in the protected area, and a title cell
    from openpyxl import load_workbook
    workbook = load_workbook(BytesIO(bytes(payload)))
    workbook[SHEET]["A1"] = "M.Y. BUSINESS HOTEL | Reception"
    stream = BytesIO()
    workbook.save(stream)
    with pytest.raises(sr.ScheduleReturnRefused, match="tampered_workbook"):
        sr.parse_returned_week(db, stream.getvalue())
    assert _cells(db, week_id) == []


def test_a_changed_employee_row_is_refused(db):
    first = _ids(db)[0]
    _week(db)
    payload = build_week(db, values={(first, 0): "09:00"})
    from openpyxl import load_workbook
    workbook = load_workbook(BytesIO(payload))
    workbook[SHEET]["A7"] = "H9"                      # an employee who is not in this department
    stream = BytesIO()
    workbook.save(stream)
    with pytest.raises(sr.ScheduleReturnRefused, match="tampered_workbook"):
        sr.parse_returned_week(db, stream.getvalue())


def test_foreign_and_wrong_department_files_are_refused(db):
    _week(db)
    with pytest.raises(sr.ScheduleReturnRefused, match="foreign_workbook"):
        sr.parse_returned_week(db, build_week(db, export_id="exp-unknown"))
    with pytest.raises(sr.ScheduleReturnRefused, match="wrong_department"):
        sr.parse_returned_week(db, build_week(db, department="Reception"))


def test_re_return_replaces_a_draft_but_not_an_approved_week(db):
    first = _ids(db)[0]
    week_id = _week(db)
    sr.store_returned_week(db, sr.parse_returned_week(db, build_week(db, values={(first, 0): "09:00"})), actor())
    second_parsed = sr.parse_returned_week(db, build_week(db, values={(first, 0): "10:00"}))
    sr.store_returned_week(db, second_parsed, actor())
    assert [(row["shift_start"], row["work_date"].day) for row in _cells(db, week_id)] == [(time(10, 0), 5)]
    db.execute(sr.schedule_weeks.update().where(sr.schedule_weeks.c.id == week_id).values(status="approved"))
    db.commit()
    with pytest.raises(sr.ScheduleReturnRefused, match="week_already_approved"):
        sr.parse_returned_week(db, build_week(db, values={(first, 0): "11:00"}))
    assert [(row["shift_start"], row["work_date"].day) for row in _cells(db, week_id)] == [(time(10, 0), 5)]


def test_weekly_facts_map_the_stored_week_and_ignore_a_draft(db):
    first, second = _ids(db)
    _week(db)
    sr.store_returned_week(db, sr.parse_returned_week(db, build_week(
        db, values={(first, 0): "09:00", (first, 1): "مرضية", (first, 2): "OFF"})), actor())
    facts = weekly_facts_for_month(db, WEEK_START, date(2026, 12, 11))
    shift = facts[(first, date(2026, 12, 5))]
    assert (shift.source, shift.shift_start, shift.is_off, shift.leave_code) == ("schedule", time(9, 0), False, None)
    assert facts[(first, date(2026, 12, 6))].leave_code == "sick"
    assert facts[(first, date(2026, 12, 7))].is_off is True
    assert (second, date(2026, 12, 5)) not in facts
    # a draft week that was never returned does not vote
    _week(db, week_start=date(2026, 12, 12), export_id="exp-2")
    db.execute(sr.schedule_cells.insert().values(week_id=db.scalar(select(sr.schedule_weeks.c.id).where(
        sr.schedule_weeks.c.export_id == "exp-2")), employee_id=first, work_date=date(2026, 12, 12),
        kind="shift", shift_start=time(8, 0)))
    db.commit()
    assert (first, date(2026, 12, 12)) not in weekly_facts_for_month(db, date(2026, 12, 1), date(2026, 12, 31))


def test_a_manifest_without_a_digest_still_returns_when_identity_matches(db):
    first = _ids(db)[0]
    week_id = _week(db)
    parsed = sr.parse_returned_week(db, build_week(db, values={(first, 0): "09:00"}, digest=False))
    assert parsed.issues == ()
    sr.store_returned_week(db, parsed, actor())
    assert [row["shift_start"] for row in _cells(db, week_id)] == [time(9, 0)]


def test_a_formula_cell_is_evidence_of_nothing(db):
    first = _ids(db)[0]
    week_id = _week(db)
    parsed = sr.parse_returned_week(db, build_week(db, values={(first, 0): "=TODAY()"}))
    assert parsed.cells == ()
    assert [issue.code for issue in parsed.issues] == ["formula_is_not_day_evidence"]
    assert _cells(db, week_id) == []


def test_an_excel_time_cell_and_an_iso_time_are_the_same_shift(db):
    first = _ids(db)[0]
    week_id = _week(db)
    payload = build_week(db, values={(first, 0): time(9, 30)})
    sr.store_returned_week(db, sr.parse_returned_week(db, payload), actor())
    assert [(row["shift_start"], row["work_date"].day) for row in _cells(db, week_id)] == [(time(9, 30), 5)]
