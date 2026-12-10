"""U11: the payroll gate after the program report was removed.

Mo, 4 Dec 2026: attendance and leave come from three sources, and the program-report upload is gone. The gate therefore
asks for an approved attendance month and the fingerprint batch (the primary source) linked to it. It no longer asks
for a program-report batch.

Mo, 5 Dec 2026: unresolved three-source review items no longer refuse the run (the 2026 retroactive load has no review,
and the refusal would lock every 2026 month). They ask for an explicit acknowledgement, and the run is created once
the user gives it. The old pin here asserted the refusal.
"""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow
from app.db import Base
from app.models import (AttendanceImportBatch, AttendanceMonth, AuditLog, Department, Employee,
                         EmployeeServicePeriod, PayrollRun)

PERIOD_START = date(2026, 10, 1)
PERIOD_END = date(2026, 10, 31)


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        yield session


def _in_service_employee(db):
    """A payroll run needs someone to pay. The empty-run trap refuses a month with no employee in service, and that
    refusal is the point of the guard: the test supplies the staff instead of the guard being loosened (Main, 10 Dec
    2026)."""
    department = Department(name="Reception", active=True)
    db.add(department); db.flush()
    employee = Employee(code="E1", full_name="Synthetic Employee", department_id=department.id, position="p",
                        hire_date=date(2025, 1, 1), status="active", basic_salary=3000, daily_hours=8)
    db.add(employee); db.flush()
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2025, 1, 1), end_date=None))
    db.flush()
    return employee


def _approved_month(db, *, fingerprint_batch=True):
    _in_service_employee(db)
    batch_id = None
    if fingerprint_batch:
        batch = AttendanceImportBatch(source_type="fingerprint", period_start=PERIOD_START, period_end=PERIOD_END,
                                      original_filename="f.xlsx", file_sha256="a" * 64, uploaded_by="test",
                                      status="parsed")
        db.add(batch)
        db.flush()
        batch_id = batch.id
    db.add(AttendanceMonth(period_start=PERIOD_START, period_end=PERIOD_END, status="approved",
                           created_by="test", fingerprint_import_batch_id=batch_id))
    db.flush()


def _open_items(monkeypatch, count):
    monkeypatch.setattr(payroll_workflow, "_open_threeway_review_items", lambda db, start, end: count)


def test_no_attendance_month_blocks(db, monkeypatch):
    _open_items(monkeypatch, 0)
    with pytest.raises(ValueError, match="must be fully approved"):
        payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")


def test_an_unapproved_month_blocks(db, monkeypatch):
    _open_items(monkeypatch, 0)
    _approved_month(db)
    db.query(AttendanceMonth).one().status = "under_review"
    db.flush()
    with pytest.raises(ValueError, match="must be fully approved"):
        payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")


def test_a_month_without_the_fingerprint_batch_blocks(db, monkeypatch):
    _open_items(monkeypatch, 0)
    _approved_month(db, fingerprint_batch=False)
    with pytest.raises(ValueError, match="must be fully approved"):
        payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")


def test_open_review_items_ask_for_an_acknowledgement(db, monkeypatch):
    """Replaces the old refusal pin: open items now warn and wait for the acknowledgement."""
    _open_items(monkeypatch, 3)
    _approved_month(db)
    with pytest.raises(ValueError, match="must be acknowledged"):
        payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")


def test_an_acknowledged_month_creates_the_run(db, monkeypatch):
    _open_items(monkeypatch, 3)
    _approved_month(db)
    run = payroll_workflow.create_payroll_run(
        db, year=2026, month=10, actor="hr-test", threeway_acknowledged=True
    )
    assert isinstance(run, PayrollRun) and run.status == "draft"


def _ack_rows(db):
    db.flush()
    return db.query(AuditLog).filter(AuditLog.action == "payroll_threeway_acknowledged").all()


def test_the_acknowledgement_is_written_to_the_audit_trail(db, monkeypatch):
    """Main, 5 Dec 2026: the acknowledgement is a decision that carries the month, so the trail records who, when and
    which month."""
    _open_items(monkeypatch, 3)
    _approved_month(db)
    run = payroll_workflow.create_payroll_run(
        db, year=2026, month=10, actor="hr-manager", threeway_acknowledged=True
    )
    rows = _ack_rows(db)
    assert len(rows) == 1
    row = rows[0]
    assert row.actor == "hr-manager"
    assert row.entity_type == "payroll_run" and row.entity_id == str(run.id)
    assert row.new_value == f"{PERIOD_START}|{PERIOD_END}|open_review_items=3"
    assert row.created_at is not None
    assert row.reason == (
        "HR administrator acknowledged the open three-source review items for this month before creating the run."
    )


def test_no_acknowledgement_row_when_nothing_was_open(db, monkeypatch):
    _open_items(monkeypatch, 0)
    _approved_month(db)
    payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")
    assert _ack_rows(db) == []


def test_the_acknowledgement_row_has_an_arabic_label_and_translations():
    from app.audit_display import ACTION_LABELS, REASON_LABELS_AR
    from app.i18n import translate_text

    label = ACTION_LABELS["payroll_threeway_acknowledged"]
    assert label == "إقرار مراجعة المصادر الثلاثة"
    assert translate_text(label, "en") == "Three-source review acknowledged"
    assert translate_text(label, "zh") == "已确认三来源审核"
    reason = REASON_LABELS_AR[(
        "payroll_threeway_acknowledged",
        "HR administrator acknowledged the open three-source review items for this month before creating the run.",
    )]
    assert translate_text(reason, "en").startswith("HR administrator acknowledged")
    assert translate_text(reason, "zh").startswith("人力资源管理员")


def test_a_program_report_batch_is_no_longer_required(db, monkeypatch):
    """The whole point of the change: approved month plus fingerprint batch is enough."""
    _open_items(monkeypatch, 0)
    _approved_month(db)
    run = payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")
    assert isinstance(run, PayrollRun) and run.status == "draft"
    assert run.period_start == PERIOD_START and run.period_end == PERIOD_END


def test_the_gate_asks_the_review_store_for_the_month(monkeypatch, db):
    seen = {}

    def fake(db_, start, end):
        seen["period"] = (start, end)
        return 0

    monkeypatch.setattr(payroll_workflow, "_open_threeway_review_items", fake)
    _approved_month(db)
    payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")
    assert seen["period"] == (PERIOD_START, PERIOD_END)
