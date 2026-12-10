"""0011: month and payroll approval are blocked until every staffed department has its returned file."""
import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai_error_display import known_reason
from app.department_file_requirement import (
    MissingDepartmentFilesError, missing_department_files, require_department_files,
)
from app.models import (
    AdminAccount, Base, Department, DepartmentWorkbookExport, DepartmentWorkbookPreparation, Employee,
    EmployeeServicePeriod,
)

pytestmark = pytest.mark.department_file_rule
START, END = date(2026, 11, 1), date(2026, 11, 30)


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine)() as session:
        session.add(AdminAccount(username="a", password_hash="x", active=True))
        session.flush()
        yield session


def _dept(db, name):
    d = Department(name=name, active=True)
    db.add(d)
    db.flush()
    return d


def _emp(db, dept, code, start=date(2024, 1, 1), end=None):
    e = Employee(code=code, full_name=code, department_id=dept.id, position="p", hire_date=start,
                 status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
    db.add(e)
    db.flush()
    db.add(EmployeeServicePeriod(employee_id=e.id, start_date=start, end_date=end))
    db.flush()
    return e


_n = [0]


def _file(db, dept_name, month=START, invalidated=False, imported=True):
    _n[0] += 1
    manifest = {"version": 1, "manifest": {"department": dept_name, "month_start": month.isoformat()}}
    export = DepartmentWorkbookExport(
        id=f"x{_n[0]}", actor_id=1, manifest_json=json.dumps(manifest), manifest_sha256="0" * 64,
        source_digest="0" * 64, created_at=datetime.now(timezone.utc),
        invalidated_at=datetime.now(timezone.utc) if invalidated else None)
    db.add(export)
    db.flush()
    prep = DepartmentWorkbookPreparation(export_id=export.id, return_sha256=f"{_n[0]:064d}", actor_id=1,
                                         evidence_json="{}", created_at=datetime.now(timezone.utc))
    db.add(prep)
    db.flush()
    if imported:
        from app.models import AuditLog
        db.add(AuditLog(actor="a", action="department_file_imported", entity_type="department_workbook_preparation",
                        entity_id=str(prep.id), reason="x"))
        db.flush()


def test_missing_departments_are_named_and_block(db):
    kitchen, bar = _dept(db, "Kitchen"), _dept(db, "Bar")
    _emp(db, kitchen, "K1"); _emp(db, bar, "B1")
    _file(db, "Kitchen")
    with pytest.raises(MissingDepartmentFilesError) as err:
        require_department_files(db, START, END)
    assert err.value.departments == ["Bar"]
    assert "Bar" in str(err.value) and "Kitchen" not in str(err.value)


def test_all_files_present_passes(db):
    kitchen = _dept(db, "Kitchen"); _emp(db, kitchen, "K1"); _file(db, "Kitchen")
    require_department_files(db, START, END)


def test_department_without_employees_is_skipped(db):
    kitchen = _dept(db, "Kitchen"); _dept(db, "Empty"); _emp(db, kitchen, "K1"); _file(db, "Kitchen")
    assert missing_department_files(db, START, END) == []


def test_leaver_before_month_and_future_hire_do_not_count(db):
    gone, later = _dept(db, "Gone"), _dept(db, "Later")
    _emp(db, gone, "G1", end=date(2026, 10, 31))
    _emp(db, later, "L1", start=date(2026, 12, 1))
    assert missing_department_files(db, START, END) == []


def test_leaver_during_month_and_new_hire_during_month_count(db):
    a, b = _dept(db, "Leaver"), _dept(db, "NewHire")
    _emp(db, a, "A1", end=date(2026, 11, 1))
    _emp(db, b, "B1", start=date(2026, 11, 30))
    assert missing_department_files(db, START, END) == ["Leaver", "NewHire"]


def test_file_for_other_month_or_invalidated_export_does_not_count(db):
    kitchen = _dept(db, "Kitchen"); _emp(db, kitchen, "K1")
    _file(db, "Kitchen", month=date(2026, 10, 1))
    _file(db, "Kitchen", invalidated=True)
    assert missing_department_files(db, START, END) == ["Kitchen"]
    _file(db, "Kitchen")
    assert missing_department_files(db, START, END) == []


def test_localized_message_names_departments():
    exc = MissingDepartmentFilesError(["Bar", "Kitchen"])
    for lang in ("ar", "en", "zh"):
        text = known_reason(exc, lang)
        assert "Bar" in text and "Kitchen" in text


def test_approve_attendance_month_calls_the_block(db, monkeypatch):
    import app.attendance_workflow as aw
    from app.models import AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth
    kitchen = _dept(db, "Kitchen"); emp = _emp(db, kitchen, "K1")
    batches = [AttendanceImportBatch(source_type=k, period_start=START, period_end=END, original_filename=k,
        file_sha256=s * 64, uploaded_by="a", status="parsed", row_count=0, issue_count=0)
        for k, s in (("program_report", "5"), ("fingerprint", "6"))]
    db.add_all(batches); db.flush()
    month = AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
        fingerprint_import_batch_id=batches[1].id, status="under_review", created_by="a")
    db.add(month); db.flush()
    db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=emp.id, work_date=START, program_import_batch_id=batches[0].id,
        fingerprint_import_batch_id=batches[1].id, status="approved"))
    db.flush()
    with pytest.raises(MissingDepartmentFilesError):
        aw.approve_attendance_month(db, month_id=month.id, actor="a", reason="reviewed", coverage_confirmed=True)
    assert month.status == "under_review"


def test_approve_payroll_run_calls_the_block(db):
    from app.models import AttendanceMonth, AttendanceImportBatch, PayrollRun
    from app.payroll_workflow import approve_payroll_run
    kitchen = _dept(db, "Kitchen"); _emp(db, kitchen, "K1")
    batches = [AttendanceImportBatch(source_type=k, period_start=START, period_end=END, original_filename=k,
        file_sha256=s * 64, uploaded_by="a", status="approved", row_count=0, issue_count=0)
        for k, s in (("program_report", "5"), ("fingerprint", "6"))]
    db.add_all(batches); db.flush()
    db.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
        fingerprint_import_batch_id=batches[1].id, status="approved", created_by="a"))
    run = PayrollRun(period_start=START, period_end=END, pay_date=date(2026, 12, 5), status="draft", created_by="a")
    db.add(run); db.flush()
    with pytest.raises(MissingDepartmentFilesError):
        approve_payroll_run(db, run, "a", today=date(2026, 12, 1))
    assert run.status == "draft"
    _file(db, "Kitchen")
    with pytest.raises(ValueError, match="without employee items"):
        approve_payroll_run(db, run, "a", today=date(2026, 12, 1))


def test_receipt_without_import_does_not_count(db):
    kitchen = _dept(db, "Kitchen"); _emp(db, kitchen, "K1")
    _file(db, "Kitchen", imported=False)
    assert missing_department_files(db, START, END) == ["Kitchen"]


def _move(db, employee, old, new, effective):
    from app.models import EmployeeChange
    employee.department_id = new.id
    db.add(EmployeeChange(employee_id=employee.id, field_name="department_id", old_value=str(old.id),
                          new_value=str(new.id), effective_date=effective, reason="move"))
    db.flush()


def test_mid_month_move_needs_both_departments_files(db):
    kitchen, bar = _dept(db, "Kitchen"), _dept(db, "Bar")
    e = _emp(db, kitchen, "M1")
    _move(db, e, kitchen, bar, date(2026, 11, 16))
    assert missing_department_files(db, START, END) == ["Bar", "Kitchen"]
    _file(db, "Kitchen")
    assert missing_department_files(db, START, END) == ["Bar"]
    _file(db, "Bar")
    assert missing_department_files(db, START, END) == []


def test_move_on_the_first_day_or_before_the_month_needs_only_the_new_department(db):
    kitchen, bar = _dept(db, "Kitchen"), _dept(db, "Bar")
    e = _emp(db, kitchen, "M1")
    _move(db, e, kitchen, bar, date(2026, 11, 1))
    assert missing_department_files(db, START, END) == ["Bar"]


def test_move_after_the_month_does_not_add_the_new_department(db):
    kitchen, bar = _dept(db, "Kitchen"), _dept(db, "Bar")
    e = _emp(db, kitchen, "M1")
    _move(db, e, kitchen, bar, date(2026, 12, 5))
    assert missing_department_files(db, START, END) == ["Kitchen"]


def test_unreadable_history_falls_back_to_current_department(db):
    from app.models import EmployeeChange
    kitchen, bar = _dept(db, "Kitchen"), _dept(db, "Bar")
    e = _emp(db, kitchen, "M1")
    db.add(EmployeeChange(employee_id=e.id, field_name="department_id", old_value="x", new_value="y",
                          effective_date=date(2026, 11, 16), reason="bad"))
    db.flush()
    assert missing_department_files(db, START, END) == ["Kitchen"]
