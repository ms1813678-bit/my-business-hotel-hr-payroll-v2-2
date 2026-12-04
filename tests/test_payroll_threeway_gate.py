"""U11: the payroll gate after the program report was removed.

Mo, 4 Dec 2026: attendance and leave come from three sources, and the program-report upload is gone. The gate therefore
asks for an approved attendance month, the fingerprint batch (the primary source) linked to it, and no unresolved
three-source review item for the month. It no longer asks for a program-report batch.
"""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow
from app.db import Base
from app.models import AttendanceImportBatch, AttendanceMonth, PayrollRun

PERIOD_START = date(2026, 10, 1)
PERIOD_END = date(2026, 10, 31)


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        yield session


def _approved_month(db, *, fingerprint_batch=True):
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


def test_open_review_items_block(db, monkeypatch):
    _open_items(monkeypatch, 3)
    _approved_month(db)
    with pytest.raises(ValueError, match="must be fully approved"):
        payroll_workflow.create_payroll_run(db, year=2026, month=10, actor="hr-test")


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
