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
    rec = AttendanceDailyRecord(schedule_source="schedule", 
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
    # item 25: finance writes attendance like HR; only unknown roles are refused
    for role in ("viewer",):
        with pytest.raises(svc.PermissionRefused):
            svc.assign(db, actor=actor(role), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)
    svc.assign(db, actor=actor("system_admin"), employee_id=eid, work_date=date(2026, 11, 3), kind="late", code="P15", reason=None)


def test_refusals(db):
    eid = day(db, 3, late=10)
    day(db, 4, late=3)          # at the ignore limit: late 1-3 are ignored (item 26)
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
        go(7, "early", "P15")       # P15 is arrival only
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


# ---- 0014: cancel a deduction (money only) ----
from app.lateness_rules import LATE, LatenessEvent, evaluate_month  # noqa: E402
from app.payroll_workflow import load_lateness_waivers  # noqa: E402


def _calc(db, eid):
    recs = db.scalars(select(AttendanceDailyRecord).order_by(AttendanceDailyRecord.work_date)).all()
    emp = db.get(Employee, eid)
    return _attendance_lateness(recs, emp.basic_salary, emp.daily_hours, {},
                                load_lateness_waivers(db, eid, date(2026, 11, 1), date(2026, 11, 30)))


def test_waive_one_day_removes_only_its_money_and_survives_recalculation(db):
    eid = day(db, 3, late=10)
    day(db, 4, late=20)
    full = _calc(db, eid)[2]
    svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), reason="manager error")
    after = _calc(db, eid)[2]
    assert 0 < after < full
    assert _calc(db, eid)[2] == after          # recalculating again never brings it back
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "lateness_waiver_day"))
    assert audit.reason == "manager error"


def test_waive_month_zeroes_the_deduction(db):
    eid = day(db, 3, late=10)
    day(db, 4, early=20)
    svc.waive_month(db, actor=actor("system_admin"), employee_id=eid, month_start=date(2026, 11, 17), reason="system fault")
    assert _calc(db, eid)[2] == Decimal("0.00")
    assert db.scalar(select(AuditLog).where(AuditLog.action == "lateness_waiver_month")) is not None


def test_waived_days_no_longer_count_toward_the_nine_or_the_warnings():
    """Mo, 4 Dec 2026: a waived day is forgiven completely, so one waiver drops the counter to 8 and no cancel.

    Built on the tolerated band since 10 Dec 2026, when a delegated decision said a 9+ minute late does not move the counter:
    the band is the only uncovered late that counts.
    """
    days = [date(2026, 11, d) for d in range(1, 10)]
    events = [LatenessEvent(d, LATE, 4, None, waived=(i == 0)) for i, d in enumerate(days)]
    res = evaluate_month(events, Decimal("6000"), Decimal("8"))
    # the warning counts the charged events only: the six tolerated lates stay out of it
    assert res.counted_events == 8 and res.cancelled is False and res.warning_events == 2
    plain = evaluate_month([LatenessEvent(d, LATE, 4) for d in days], Decimal("6000"), Decimal("8"))
    assert plain.counted_events == 9 and plain.cancelled
    assert res.deducted_minutes == 2 * 4         # six tolerated cost nothing; the 7th and 8th are charged at once
    allw = evaluate_month([LatenessEvent(d, LATE, 4, None, waived=True) for d in days], Decimal("6000"), Decimal("8"))
    assert allw.deducted_minutes == 0 and allw.counted_events == 0 and allw.warning_events == 0


def test_waiver_needs_reason_role_and_open_month(db):
    eid = day(db, 3, late=10)
    for kw in ({"reason": ""}, {"reason": None}):
        with pytest.raises(svc.PermissionRefused):
            svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), **kw)
    with pytest.raises(svc.PermissionRefused):
        svc.waive_month(db, actor=actor("viewer"), employee_id=eid, month_start=date(2026, 11, 1), reason="x")
    assert db.scalar(select(AuditLog).where(AuditLog.action.like("lateness_waiver%"))) is None
    # finance waives like HR (item 25), and that success is what writes the first waiver audit row
    svc.waive_day(db, actor=actor("finance"), employee_id=eid, work_date=date(2026, 11, 3), reason="x")
    assert db.scalar(select(AuditLog).where(AuditLog.action.like("lateness_waiver%"))) is not None
    db.add(PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 1), created_by="t", status="approved"))
    db.commit()
    with pytest.raises(svc.PermissionRefused):
        svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), reason="x")
    with pytest.raises(svc.PermissionRefused):
        svc.waive_month(db, actor=actor(), employee_id=eid, month_start=date(2026, 11, 1), reason="x")


def test_remove_waiver_and_day_without_event(db):
    eid = day(db, 3, late=10)
    day(db, 5, late=1)
    with pytest.raises(svc.PermissionRefused):
        svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 5), reason="x")
    row = svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), reason="x")
    with pytest.raises(svc.PermissionRefused):
        svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), reason="again")
    svc.remove_waiver(db, actor=actor(), waiver_id=row.id)
    assert _calc(db, eid)[2] > 0


def test_waive_day_refuses_when_a_permission_already_covers_the_event(db):
    """Decision 20: nothing to waive once the day's deduction is already cancelled."""
    eid = day(db, 4, late=10)
    svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), kind="late", code="P15", reason=None)
    with pytest.raises(svc.PermissionRefused, match="لا يوجد خصم لهذا اليوم حتى يُعفى منه."):
        svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), reason="waive it")


def test_ignore_limits_come_from_the_decided_bands(db):
    """Item 26: late 1-3 and early 1-6 are ignored, read from app/lateness_rules.py, never restated."""
    from app.lateness_rules import IGNORE_EARLY_MAX, IGNORE_LATE_MAX
    assert svc.IGNORE_LIMIT == {"late": IGNORE_LATE_MAX, "early": IGNORE_EARLY_MAX} == {"late": 3, "early": 6}
    eid = day(db, 4, late=3)                      # last ignored late: no permission may be assigned
    with pytest.raises(svc.PermissionRefused):
        svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), kind="late", code="P15", reason=None)
    day(db, 5, late=4)                            # first late that needs one
    svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 5), kind="late", code="P15", reason=None)
    day(db, 6, early=6)                           # last ignored early
    with pytest.raises(svc.PermissionRefused):
        svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 6), kind="early", code="P120", reason=None)
    day(db, 7, early=7)                           # first early that needs one
    svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 7), kind="early", code="P120", reason=None)


def test_waive_day_needs_every_deducted_event_covered(db):
    """Item 27: a P15-covered 10-minute late must not block waiving an uncovered 40-minute early leave."""
    eid = day(db, 4, late=10, early=40)
    svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), kind="late", code="P15", reason=None)
    row = svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), reason="the early leave was agreed")
    assert row.scope == "day"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "lateness_waiver_day")) is not None


def test_waive_day_allows_the_uncovered_excess_of_a_partial_permission(db):
    """A P15 on a 20-minute late leaves 5 minutes deducted, so that day can still be waived."""
    eid = day(db, 4, late=20)
    svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), kind="late", code="P15", reason=None)
    svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), reason="clinic visit")


def test_waive_day_still_refuses_when_the_only_deducted_event_is_covered(db):
    """The ignore band needs no waiver, so a covered late alone leaves nothing to waive."""
    eid = day(db, 4, late=10, early=5)
    svc.assign(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), kind="late", code="P15", reason=None)
    with pytest.raises(svc.PermissionRefused, match="لا يوجد خصم لهذا اليوم حتى يُعفى منه."):
        svc.waive_day(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 4), reason="waive it")
