"""Lateness permissions P15/P120: assignment rules, locks, roles, and the payroll effect."""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import lateness_permission_service as svc
from app.db import Base
from app.models import AdminAccount, AttendanceDailyRecord, AuditLog, Department, Employee, LatenessPermission, PayrollRun
from app.payroll_workflow import _attendance_lateness, load_lateness_permissions


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        dept = Department(name="D", active=True)
        session.add(dept)
        session.flush()
        session.add(Employee(code="E1", full_name="Emp One", department_id=dept.id, position="P", hire_date=date(2020, 1, 1),
                         basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        session.commit()
        yield session


def actor(role="assistant_manager"):
    return AdminAccount(username="u", password_hash="x", active=True, role=role)


def day(db, d, late=0, early=0, status="approved"):
    start = datetime(2026, 11, d, 9, 0)
    end = datetime(2026, 11, d, 17, 0)
    emp = db.scalar(select(Employee))
    rec = AttendanceDailyRecord(
        employee_id=emp.id, work_date=date(2026, 11, d), scheduled_start_at=start, scheduled_end_at=end,
        approved_clock_in=datetime(2026, 11, d, 9, late), approved_clock_out=datetime(2026, 11, d, 16, 60 - early) if early else end,
        status=status)
    db.add(rec)
    db.commit()
    return emp.id


def test_assign_p15_and_audit(db):
    eid = day(db, 3, late=10)
    row = svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)
    assert row.code == "P15"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "lateness_permission_assigned")) is not None
    assert load_lateness_permissions(db, eid, date(2026, 11, 1), date(2026, 11, 30)) == {(date(2026, 11, 3), "late"): "P15"}


def test_roles(db):
    eid = day(db, 3, late=10)
    for role in ("finance", "viewer"):
        with pytest.raises(svc.PermissionRefused):
            svc.assign(db, actor=actor(role), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)
    svc.assign(db, actor=actor("system_admin"), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)


def test_p15_covers_an_early_leave_too(db):
    eid = day(db, 7, early=12)
    row = svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 7), kind="early", code="P15", reason=None)
    assert row.code == "P15" and row.kind == "early"
    day(db, 9, early=20)
    with pytest.raises(svc.PermissionRefused):      # a second P15 in the month is still refused
        svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 9), kind="early", code="P15", reason=None)


def test_refusals(db):
    eid = day(db, 3, late=10)
    day(db, 4, late=1)          # ignored size
    day(db, 5, late=30)         # above P15 limit
    day(db, 6, late=10)
    day(db, 7, early=20)
    day(db, 8, late=10, status="needs_review")
    a = actor()

    def go(d, kind, code):
        return svc.assign(db, actor=a, employee_id=eid, work_date=date(2026, 11, d), kind=kind, code=code, reason=None)

    with pytest.raises(svc.PermissionRefused):
        go(4, "late", "P15")        # nothing to cover
    with pytest.raises(svc.PermissionRefused):
        go(8, "late", "P15")        # day not approved
    with pytest.raises(svc.PermissionRefused):
        go(20, "late", "P15")       # no record
    go(3, "late", "P15")
    with pytest.raises(svc.PermissionRefused):
        go(6, "late", "P15")        # second P15 in the month
    with pytest.raises(svc.PermissionRefused):
        go(3, "late", "P120")       # same day as P15
    go(5, "late", "P120")           # P120 may cover 30 min, other day
    with pytest.raises(svc.PermissionRefused):
        go(7, "early", "P120")      # second P120


def test_locked_month_refuses_assign_and_remove(db):
    eid = day(db, 3, late=10)
    row = svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)
    db.add(PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                      status="approved", created_by="u"))
    db.commit()
    with pytest.raises(svc.PermissionRefused):
        svc.remove(db, actor=actor(), permission_id=row.id)
    day(db, 9, late=10)
    with pytest.raises(svc.PermissionRefused):
        svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 9), kind="early", code="P120", reason=None)


def test_remove_while_draft(db):
    eid = day(db, 3, late=10)
    row = svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)
    svc.remove(db, actor=actor(), permission_id=row.id)
    assert db.scalars(select(LatenessPermission)).all() == []
    assert db.scalar(select(AuditLog).where(AuditLog.action == "lateness_permission_removed")) is not None


def test_permission_changes_payroll_deduction(db):
    eid = day(db, 3, late=12)
    records = db.scalars(select(AttendanceDailyRecord)).all()
    basic, hours = Decimal("6000"), Decimal("8")
    assert _attendance_lateness(records, basic, hours)[2] == Decimal("5.00")
    covered = _attendance_lateness(records, basic, hours, {(date(2026, 11, 3), "late"): "P15"})
    assert covered[2] == Decimal("0.00") and covered[0] == 12
