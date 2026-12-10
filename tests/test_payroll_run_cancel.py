"""A payroll run can be cancelled, and a month with nobody in service never creates one (Main, 10 Dec 2026).

An empty run was a one-click trap: it could be created, approval refused it, close needs an approved run, nothing
deletes a run, and the later-month guard then refused every month after it. The hotel would need a database to get out,
and its laptop does not allow that.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import AttendanceMonth, AuditLog, Department, Employee, PayrollItem, PayrollPayment, PayrollRun
from app.payroll_workflow import (
    NoEmployeeInServiceError, PayrollRunCancelRefused, cancel_payroll_run, create_payroll_run,
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with Session(engine, autoflush=False) as session:
        session.add(Department(name="Reception", active=True))
        session.flush()
        yield session


def _approved_month(db, year=2026, month=11):
    from calendar import monthrange
    db.add(AttendanceMonth(period_start=date(year, month, 1), period_end=date(year, month, monthrange(year, month)[1]),
                           status="approved", created_by="hr",
                           program_import_batch_id=1, fingerprint_import_batch_id=1))
    db.flush()


def _run(db, status="draft", month=11):
    from calendar import monthrange
    run = PayrollRun(period_start=date(2026, month, 1), period_end=date(2026, month, monthrange(2026, month)[1]),
                     pay_date=date(2026, month + 1, 5), status=status, created_by="hr")
    db.add(run)
    db.flush()
    return run


def test_a_month_with_nobody_in_service_creates_no_run(db):
    _approved_month(db)
    with pytest.raises(NoEmployeeInServiceError) as refusal:
        create_payroll_run(db, year=2026, month=11, actor="hr")
    assert "2026-11" in str(refusal.value)
    assert db.scalar(select(PayrollRun.id)) is None


def test_cancelling_a_draft_frees_the_month_and_writes_its_reason(db):
    run = _run(db)
    cancel_payroll_run(db, run, "hr", reason="اتعمل بالغلط قبل أول تعيين")
    db.flush()
    assert run.status == "cancelled"
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_run_cancelled"))
    assert audit is not None and audit.reason == "اتعمل بالغلط قبل أول تعيين"
    assert audit.old_value == "draft" and audit.new_value == "cancelled"


def test_a_cancelled_month_no_longer_blocks_the_month_after_it(db):
    cancelled = _run(db, status="cancelled", month=11)
    _approved_month(db, 2026, 12)
    # Nothing is in service, so the run is refused for that reason - not for an earlier open month.
    with pytest.raises(NoEmployeeInServiceError):
        create_payroll_run(db, year=2026, month=12, actor="hr")
    assert cancelled.status == "cancelled"


def test_a_run_that_carries_payments_refuses_the_cancel_and_names_the_real_step(db):
    run = _run(db)
    db.add(Employee(code="E1", full_name="A", department_id=1, position="p", hire_date=date(2025, 1, 1),
                    basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="E1",
                       employee_name_snapshot="A", department_name_snapshot="Reception",
                       position_snapshot="p", salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
                       daily_hours=Decimal("8"))
    db.add(item)
    db.flush()
    from datetime import datetime, timezone
    db.add(PayrollPayment(payroll_item_id=item.id, amount=Decimal("100"), method="cash",
                          paid_at=datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc), created_by="hr"))
    db.flush()
    with pytest.raises(PayrollRunCancelRefused) as refusal:
        cancel_payroll_run(db, run, "hr", reason="غلط")
    assert "payments panel" in str(refusal.value)
    assert run.status == "draft"


def test_a_cancel_without_a_reason_is_refused(db):
    run = _run(db)
    with pytest.raises(PayrollRunCancelRefused):
        cancel_payroll_run(db, run, "hr", reason="   ")
    assert run.status == "draft"


def test_only_a_draft_can_be_cancelled(db):
    run = _run(db, status="approved")
    with pytest.raises(PayrollRunCancelRefused):
        cancel_payroll_run(db, run, "hr", reason="غلط")
    assert run.status == "approved"


def test_the_run_page_offers_the_cancel_and_the_payroll_page_explains_the_empty_month():
    import pathlib
    run_page = pathlib.Path("app/templates/payroll_run.html").read_text(encoding="utf-8")
    assert '/cancel' in run_page and 'name="reason"' in run_page
    payroll = pathlib.Path("app/templates/payroll.html").read_text(encoding="utf-8")
    assert 'create_no_employees' in payroll


def test_the_same_month_can_be_created_again_after_its_run_was_cancelled(db):
    """The measured defect (Main, 10 Dec 2026): UNIQUE (period_start) kept the cancelled row holding November, so the
    month could never be rebuilt. Cancelling exists to rebuild a month with corrected figures."""
    from app.models import EmployeeServicePeriod
    _approved_month(db)
    db.add(Employee(code="E9", full_name="A", department_id=1, position="p", hire_date=date(2025, 1, 1),
                    basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
    db.flush()
    db.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=None))
    db.flush()
    first = create_payroll_run(db, year=2026, month=11, actor="hr")
    cancel_payroll_run(db, first, "hr", reason="أرقام غلط")
    db.flush()
    again = create_payroll_run(db, year=2026, month=11, actor="hr")
    db.flush()
    assert again.id != first.id
    assert first.status == "cancelled" and again.status == "draft"
