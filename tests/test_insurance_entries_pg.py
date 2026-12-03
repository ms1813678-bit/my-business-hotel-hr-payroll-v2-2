"""Insurance entries on PostgreSQL: domain, service, history guards. Synthetic data only."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db import SessionLocal
from app.insurance_entry_service import InsuranceEntryRefused, effective_month_for, record_insurance_entry
from app.models import AuditLog, Employee, EmployeeInsuranceEntry
from insurance_pg_helpers import MAIN, SECONDARY, add_receipts, make_employee, insurance_leak_cleanup  # noqa: F401

TODAY = date(2026, 11, 30)


pytestmark = pytest.mark.usefixtures('insurance_leak_cleanup')


def record(emp, years=Decimal(10), entered=date(2026, 11, 20), birth=date(1990, 5, 1), reason='تصحيح', role='system_admin',
           settings=MAIN):
    with SessionLocal() as db:
        month = record_insurance_entry(db, employee_id=emp, role=role, actor='tester', actor_id=None, whole_years=years,
                                       entered_on=entered, birth_date=birth, reason=reason, settings=settings, today=TODAY)
        db.commit()
        return month


def refused(emp, **kw):
    with pytest.raises(InsuranceEntryRefused) as exc:
        record(emp, **kw)
    return str(exc.value)


def test_domain_hire_month_when_no_receipts_and_after_last_receipt():
    emp = make_employee(hire=date(2024, 3, 15))
    with SessionLocal() as db:
        assert effective_month_for(db, db.get(Employee, emp)) == date(2024, 3, 1)
    add_receipts(emp, [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)])
    with SessionLocal() as db:
        assert effective_month_for(db, db.get(Employee, emp)) == date(2027, 1, 1)  # December to January


def test_domain_gap_refused_including_an_earlier_tail_gap():
    emp = make_employee()
    add_receipts(emp, [date(2026, 1, 1), date(2026, 2, 1), date(2026, 4, 1)])
    assert 'شهر ناقص' in refused(emp)
    emp2 = make_employee()
    add_receipts(emp2, [date(2025, 11, 1), date(2026, 2, 1), date(2026, 3, 1)])  # earlier-year tail gap, later-year receipts
    assert 'شهر ناقص' in refused(emp2)


def test_entry_recorded_with_mirror_audit_and_baseline_kept():
    emp = make_employee(years=Decimal(5), entered_on=date(2025, 1, 1), birth=date(1990, 5, 1))
    add_receipts(emp, [date(2026, 9, 1), date(2026, 10, 1)])
    month = record(emp)
    assert month == date(2026, 11, 1)
    with SessionLocal() as db:
        e = db.get(Employee, emp)
        assert (e.prior_insurance_years, e.insurance_years_entered_on) == (Decimal('10.0000'), date(2026, 11, 20))
        rows = db.scalars(select(EmployeeInsuranceEntry).where(EmployeeInsuranceEntry.employee_id == emp)
                          .order_by(EmployeeInsuranceEntry.id)).all()
        assert [(r.kind, r.effective_month) for r in rows] == [('baseline', None), ('entry', date(2026, 11, 1))]
        assert rows[0].whole_years == Decimal('5.0000') and rows[0].entered_on == date(2025, 1, 1)
        log = db.scalars(select(AuditLog).where(AuditLog.entity_id == str(emp), AuditLog.action == 'insurance_entry_recorded')).one()
        assert '"whole_years": "5.0000"' in log.old_value and '2026-11-01' in log.new_value and log.reason == 'تصحيح'


def test_validation_and_role_refusals():
    emp = make_employee()
    assert 'سبب' in refused(emp, reason='  ')
    assert 'معا' in refused(emp, years=Decimal(3), entered=None)
    assert 'معا' in refused(emp, years=None, entered=date(2026, 1, 1))
    assert 'صحيحا' in refused(emp, years=Decimal('3.5'))
    assert 'صحيحا' in refused(emp, years=Decimal(-1))
    assert 'المستقبل' in refused(emp, entered=date(2026, 12, 1))
    assert 'الميلاد' in refused(emp, birth=date(2027, 1, 1))
    assert record(emp, role='finance')  # decision 25: finance writes like HR
    emp = make_employee()
    assert 'الجهاز الرئيسي' in refused(emp, settings=SECONDARY)
    record(emp)
    assert 'تغيير' in refused(emp)  # same values again
    assert record(emp, years=Decimal(11), role='assistant_manager')  # assistant may write
    with SessionLocal() as db:
        assert db.scalar(select(text('count(*)')).select_from(EmployeeInsuranceEntry)
                         .where(EmployeeInsuranceEntry.employee_id == emp)) == 2


def test_history_is_append_only_and_mirror_guard_holds():
    emp = make_employee(years=Decimal(5), entered_on=date(2025, 1, 1))
    record(emp)
    for sql in ("UPDATE employee_insurance_entries SET reason='x' WHERE employee_id=:e",
                "DELETE FROM employee_insurance_entries WHERE employee_id=:e", "TRUNCATE employee_insurance_entries"):
        with SessionLocal() as db, pytest.raises(DBAPIError):
            db.execute(text(sql), dict(e=emp)); db.commit()
    # main changes the mirror directly: refused at commit
    with SessionLocal() as db, pytest.raises(DBAPIError):
        db.execute(text('UPDATE employees SET birth_date = :b WHERE id = :e'), dict(b=date(1980, 1, 1), e=emp)); db.commit()
    # an entry inserted without the matching mirror: refused at commit
    with SessionLocal() as db, pytest.raises(DBAPIError):
        db.execute(text("INSERT INTO employee_insurance_entries(employee_id,kind,whole_years,entered_on,effective_month,reason)"
                        " VALUES (:e,'entry',99,'2026-11-01','2030-01-01','x')"), dict(e=emp)); db.commit()
    # an earlier effective month than an existing entry: refused
    with SessionLocal() as db, pytest.raises(DBAPIError):
        db.execute(text("INSERT INTO employee_insurance_entries(employee_id,kind,whole_years,entered_on,effective_month,reason)"
                        " VALUES (:e,'entry',10,'2026-11-20','2000-01-01','x')"), dict(e=emp)); db.commit()
    # a pull-style change on an employee that has no history is accepted (secondary devices have an empty table)
    other = make_employee()
    with SessionLocal() as db:
        db.execute(text('UPDATE employees SET birth_date = :b, prior_insurance_years = 7 WHERE id = :e'), dict(b=date(1980, 1, 1), e=other))
        db.commit()
    # constraint probes
    for vals in ("'entry',3.5,'2026-11-01','2026-12-01','x'", "'entry',3,'2026-11-01','2026-12-15','x'",
                 "'entry',3,'2026-11-01','2026-12-01','  '", "'entry',3,NULL,'2026-12-01','x'",
                 "'baseline',3,'2026-11-01','2026-12-01','x'"):
        with SessionLocal() as db, pytest.raises(DBAPIError):
            db.execute(text("INSERT INTO employee_insurance_entries(employee_id,kind,whole_years,entered_on,effective_month,reason)"
                            f" VALUES ({other},{vals})")); db.commit()


def test_two_session_race_entry_and_month_earning_exclude_each_other():
    """Month earning locks leave_month_earnings and the entries table SHARE ROW EXCLUSIVE; so does the entry service."""
    emp = make_employee()
    a, b = SessionLocal(), SessionLocal()
    try:
        record_insurance_entry(a, employee_id=emp, role='system_admin', actor='t', actor_id=None, whole_years=Decimal(4),
                               entered_on=date(2026, 11, 1), birth_date=None, reason='r', settings=MAIN, today=TODAY)
        # session A holds its locks uncommitted: the earning's own lock statement cannot run
        b.execute(text("SET lock_timeout = '300ms'"))
        with pytest.raises(DBAPIError):
            b.execute(text('LOCK TABLE leave_month_earnings IN SHARE ROW EXCLUSIVE MODE'))
        b.rollback()
        a.commit()
        # after A commits, B sees the entry, and while B holds the earning lock a second entry waits (times out here)
        b.execute(text('LOCK TABLE leave_month_earnings IN SHARE ROW EXCLUSIVE MODE'))
        assert b.scalar(text('SELECT count(*) FROM employee_insurance_entries WHERE employee_id = :e'), dict(e=emp)) == 1
        a.execute(text("SET lock_timeout = '300ms'"))
        with pytest.raises(DBAPIError):
            record_insurance_entry(a, employee_id=emp, role='system_admin', actor='t', actor_id=None, whole_years=Decimal(5),
                                   entered_on=date(2026, 11, 2), birth_date=None, reason='r', settings=MAIN, today=TODAY)
    finally:
        a.rollback(); b.rollback(); a.close(); b.close()


def test_entry_date_before_birth_date_is_refused_without_writes():
    emp = make_employee()
    assert 'لا يسبق تاريخ الميلاد' in refused(emp, entered=date(1990, 1, 1), birth=date(1995, 5, 1))
    with SessionLocal() as db:
        assert db.scalar(select(EmployeeInsuranceEntry.id).where(EmployeeInsuranceEntry.employee_id == emp)) is None
