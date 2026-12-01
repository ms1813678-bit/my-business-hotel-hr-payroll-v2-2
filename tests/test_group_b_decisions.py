"""Retro adjustment salary (server and page), rejected manual row, Windows launcher scripts (synthetic data only)."""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.attendance_workflow import approve_attendance_month
from app.db import Base
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, AuditLog, Department, Employee,
                        EmployeeChange)
from app.staff_actions_workflow import create_attendance_adjustment

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        dept = Department(name="Group B", active=True)
        session.add(dept)
        session.flush()
        session.add(Employee(code="GB-1", full_name="Synthetic One", department_id=dept.id, position="P",
                             hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("7500"),
                             daily_hours=Decimal("8")))
        session.add(Employee(code="GB-2", full_name="Synthetic Two", department_id=dept.id, position="P",
                             hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
                             daily_hours=Decimal("8")))
        session.commit()
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


# (d) retro adjustment uses the adjusted month's salary
def _raise(db, old, new, effective):
    emp = db.get(Employee, 1)
    db.add(EmployeeChange(employee_id=1, field_name="basic_salary", old_value=str(old), new_value=str(new),
                          effective_date=effective, reason="synthetic raise"))
    emp.basic_salary = Decimal(str(new))
    db.flush()


def test_retro_adjustment_uses_the_adjusted_months_salary_not_the_current_one(db):
    _raise(db, "6000", "7500", date(2026, 11, 1))
    # October (31 days) was paid on 6000: 2 days = 6000 * 2 / 31 = 387.10 on the October salary, 483.87 on the current one.
    # Month with 30 days and 6000 vs 7500: pick November adjusted in December instead for the plain 400 / 500 check.
    action = create_attendance_adjustment(db, employee_id=1, attendance_month=date(2026, 10, 1), adjustment="overpaid",
                                          days=2, amount=None, reason="synthetic", actor="hr", today=date(2026, 12, 3))
    assert Decimal(action.amount) == Decimal("387.10")


def test_retro_adjustment_example_two_days_is_400_on_a_6000_salary_in_a_30_day_month(db):
    _raise(db, "6000", "7500", date(2026, 11, 1))
    action = create_attendance_adjustment(db, employee_id=1, attendance_month=date(2026, 9, 1), adjustment="missed",
                                          days=2, amount=None, reason="synthetic", actor="hr", today=date(2026, 12, 3))
    assert Decimal(action.amount) == Decimal("400.00")


def test_retro_adjustment_for_the_current_salary_month_is_unchanged(db):
    _raise(db, "6000", "7500", date(2026, 11, 1))
    action = create_attendance_adjustment(db, employee_id=1, attendance_month=date(2026, 11, 1), adjustment="overpaid",
                                          days=2, amount=None, reason="synthetic", actor="hr", today=date(2026, 12, 3))
    assert Decimal(action.amount) == Decimal("500.00")


def test_an_amount_typed_by_hr_still_wins(db):
    _raise(db, "6000", "7500", date(2026, 11, 1))
    action = create_attendance_adjustment(db, employee_id=1, attendance_month=date(2026, 9, 1), adjustment="overpaid",
                                          days=2, amount="123.45", reason="synthetic", actor="hr", today=date(2026, 12, 3))
    assert Decimal(action.amount) == Decimal("123.45")


# (e) a rejected daily row does not block month approval and stays in the record
def _month(db, statuses):
    day = date(2026, 11, 1)
    program = AttendanceImportBatch(source_type="program_report", period_start=day, period_end=day,
        original_filename="p.xlsx", file_sha256="a" * 64, uploaded_by="hr", status="parsed")
    finger = AttendanceImportBatch(source_type="fingerprint", period_start=day, period_end=day,
        original_filename="f.xlsx", file_sha256="b" * 64, uploaded_by="hr", status="parsed")
    db.add_all([program, finger])
    db.flush()
    month = AttendanceMonth(period_start=day, period_end=day, program_import_batch_id=program.id,
        fingerprint_import_batch_id=finger.id, status="under_review", created_by="hr")
    db.add(month)
    for employee_id, status in statuses.items():
        db.add(AttendanceDailyRecord(employee_id=employee_id, work_date=day, status=status,
            program_import_batch_id=program.id, fingerprint_import_batch_id=finger.id,
            review_notes="Manager rejection: synthetic reason" if status == "rejected" else None))
    db.flush()
    return month


def test_rejected_row_does_not_block_month_approval_and_stays_in_the_record(db):
    month = _month(db, {1: "approved", 2: "rejected"})
    approve_attendance_month(db, month_id=month.id, actor="hr", reason="Reviewed", coverage_confirmed=True)
    assert month.status == "approved"
    rows = {r.employee_id: r for r in db.scalars(select(AttendanceDailyRecord)).all()}
    assert rows[2].status == "rejected" and "synthetic reason" in rows[2].review_notes
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "attendance_month_approved"))
    assert "rejected_records=1" in audit.new_value


def test_a_pending_row_still_blocks_even_next_to_a_rejected_one(db):
    month = _month(db, {1: "needs_review", 2: "rejected"})
    with pytest.raises(ValueError, match="attendance_month_has_unapproved_daily_records"):
        approve_attendance_month(db, month_id=month.id, actor="hr", reason="Reviewed", coverage_confirmed=True)
    assert month.status == "under_review"


def test_a_rejected_manual_row_without_batch_ids_does_not_block(db):
    month = _month(db, {1: "approved"})
    db.add(AttendanceDailyRecord(employee_id=2, work_date=date(2026, 11, 1), status="rejected",
        manual_entered_by="hr", manual_entered_at=datetime(2026, 11, 2), manual_entry_reason="evidence"))
    db.flush()
    approve_attendance_month(db, month_id=month.id, actor="hr", reason="Reviewed", coverage_confirmed=True)
    assert month.status == "approved"


def test_payroll_counts_only_approved_daily_rows():
    source = (ROOT / "app" / "payroll_workflow.py").read_text(encoding="utf-8")
    assert 'AttendanceDailyRecord.status == "approved"' in source
    assert 'if record.status != "approved":' in source


# (h) Windows launcher scripts (no PowerShell on the test machine: the script text is checked)
START = (ROOT / "scripts" / "windows" / "start.ps1").read_text(encoding="utf-8")
STOP = (ROOT / "scripts" / "windows" / "stop.ps1").read_text(encoding="utf-8")


def test_start_opens_the_browser_only_after_the_health_check_passes():
    assert START.index("Test-AppHealthy") < START.index("-NoNewWindow -PassThru")
    opened = START.index("Start-Process $AppUrl")
    assert START.index("if ($healthy)") < opened
    loop = START[START.index("$deadline"):opened]
    assert "Test-AppHealthy" in loop and "$server.HasExited" in loop
    assert START.count("Start-Process $AppUrl") == 1
    assert '"/health"' in START


def test_start_gives_up_with_a_message_when_the_server_never_becomes_healthy():
    assert "did not become ready" in START and "Stop-Process -Id $server.Id" in START
    assert "stopped before it was ready" in START


def test_second_start_fails_fast_with_an_already_running_message():
    first = START.index("if (Test-AppHealthy)")
    assert first < START.index("Start-Process -FilePath")
    block = START[first:START.index("Write-Host \"Starting locally")]
    assert "already running" in block and "exit 1" in block
    assert "Get-NetTCPConnection -State Listen -LocalPort 8000" in block and "already in use" in block


def test_start_stays_local_and_records_its_server_id():
    assert "--host 127.0.0.1" in START and "--port 8000" in START and "uvicorn app.main:app" in START
    assert 'Join-Path $varDir "start.pid"' in START


def test_stop_also_stops_the_server_started_by_start_ps1_and_only_this_installs():
    assert "app.main:app" in STOP and "uvicorn" in STOP and 'var\\start.pid' in STOP
    assert 'ExecutablePath.StartsWith($root + "\\"' in STOP
    assert "$startRecorded -gt 0 -and $_.ProcessId -eq $startRecorded" in STOP
    assert "ParentProcessId" in STOP
    assert STOP.index("foreach ($p in $servers) { Stop-Process") > STOP.index("if ($closed)")
    assert "Remove-Item" not in STOP and STOP.rstrip().endswith("exit 0")


# (d) the page prefill uses the month's salary too (the browser always posts the suggested amount)
from tests.test_staff_actions_routes import csrf, login, staff_action_client  # noqa: E402,F401


def _timeline_on_page(client):
    import html as htmllib
    import json
    import re
    page = client.get("/staff-actions")
    assert page.status_code == 200
    assert "data-basic" not in page.text, "no current-salary prefill may remain"
    match = re.search(r"data-timeline='([^']*)'", page.text)
    assert match
    return page.text, json.loads(htmllib.unescape(match.group(1)))


def _salary_for(timeline, month):
    """What the page script does: the last step on or before the first day of the chosen month."""
    first, value = month + "-01", timeline["base"]
    for day, new in timeline["steps"]:
        if day <= first:
            value = new
    return Decimal(value)


def test_adjustment_page_prefills_the_chosen_months_salary_not_todays(staff_action_client):
    client = staff_action_client
    factory = client.test_session_factory
    with factory() as db:
        emp = db.get(Employee, client.test_employee_id)
        db.add(EmployeeChange(employee_id=emp.id, field_name="basic_salary", old_value="6000.00", new_value="7500.00",
                              effective_date=date(2026, 11, 1), reason="synthetic raise"))
        emp.basic_salary = Decimal("7500.00")
        db.commit()
    login(client)
    text, timeline = _timeline_on_page(client)
    assert _salary_for(timeline, "2026-10") == Decimal("6000.00")
    assert _salary_for(timeline, "2026-11") == Decimal("7500.00")
    assert _salary_for(timeline, "2026-12") == Decimal("7500.00")
    # 2 days of a 30-day month: 400 on the old salary, 500 on the new one
    assert _salary_for(timeline, "2026-09") * 2 / 30 == Decimal("400")
    # the script reads the timeline by month and holds no fixed salary
    assert "dataset.timeline" in text and "dataset.basic" not in text
    # page data and the server rule agree for every month
    from app.payroll_workflow import _employee_snapshot_on_date
    with factory() as db:
        emp = db.get(Employee, client.test_employee_id)
        for month in ("2026-08", "2026-10", "2026-11", "2027-01"):
            server = _employee_snapshot_on_date(db, emp, date.fromisoformat(month + "-01"))[0]["basic_salary"]
            assert _salary_for(timeline, month) == Decimal(server)


def test_adjustment_page_without_history_uses_the_current_salary(staff_action_client):
    login(staff_action_client)
    _, timeline = _timeline_on_page(staff_action_client)
    assert timeline == {"base": "5000.00", "steps": []}
    assert _salary_for(timeline, "2026-10") == Decimal("5000.00")
