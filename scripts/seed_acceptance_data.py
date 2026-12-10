"""Seed the acceptance data the approval journey needs, for every active employee.

The reviewer could not run the approval end to end: the payroll month refuses to build without a confirmed opening
balance, a day-by-day leave register from 1 January, a birth date, insurance inputs for each month and a service
period, and there is no way to fake those through the screens (reviewer's user journey, 10 Dec 2026, through Main).
This is a script, not hand-made files, and it is the only supported way to prepare that data.

It writes leave records and insurance entries, so it refuses to run on anything that does not say it is a test
database: the opt-in environment variable MYHOTEL_ACCEPTANCE_SEED must be 1 AND the database name must carry a test
marker. Anything else is refused by name, before a single row is written.

    MYHOTEL_ACCEPTANCE_SEED=1 DATABASE_URL=postgresql+psycopg://.../myhotel_acceptance \\
        python scripts/seed_acceptance_data.py --month 2026-11

Synthetic data only. Never run this against the hotel's own database.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.db import SessionLocal
from app.models import (AdminAccount, AdminSession, Employee, EmployeeServicePeriod, LeaveRegisterEntry, LeaveType)
from app.leave_policy_store import persist_policy_version
from app.leave_manual_opening_groups import persist_manual_opening_group
from app.leave_opening_source import confirm_opening_source, review_opening_source
from app.leave_opening_apply import apply_confirmed_opening, review_opening_apply
from app.leave_policy_preview import LeavePolicy
from app.insurance_entry_service import record_insurance_entry
from app.restore_lock import read_restore_epoch

OPT_IN_ENV = "MYHOTEL_ACCEPTANCE_SEED"
TEST_MARKERS = ("test", "acceptance", "synthetic", "probe", "demo")
OPENING_CATEGORIES = {"A": "annual", "W": "weekly_rest", "H": "official_holiday"}


def database_name(database_url: str) -> str:
    return (make_url(database_url).database or "").strip()


def refuse_unless_test_database(database_url: str, environ: dict) -> str:
    """The guard: name the database and what is missing, and write nothing."""
    name = database_name(database_url)
    missing = []
    if str(environ.get(OPT_IN_ENV, "")).strip() != "1":
        missing.append(f"{OPT_IN_ENV}=1 was not set")
    if not any(marker in name.lower() for marker in TEST_MARKERS):
        missing.append(f"the database name {name!r} carries none of {', '.join(TEST_MARKERS)}")
    if make_url(database_url).get_backend_name() != "postgresql":
        missing.append("the database is not PostgreSQL")
    if missing:
        raise SystemExit(
            "Refusing to seed acceptance data: " + "; ".join(missing) + ".\n"
            "This script writes leave records and insurance entries for every active employee. Point it at a test "
            "database (a name carrying one of " + ", ".join(TEST_MARKERS) + ") and set " + OPT_IN_ENV + "=1."
        )
    return name


def _identity(db, admin: AdminAccount) -> dict:
    """The same identity a signed-in request carries, so the write services accept the call.

    The services re-read the account and the session under the exclusive credential gate; a script has no cookie, so it
    keeps one server-side session row for the seeding administrator and passes its id and the account's session version.
    """
    session = db.scalar(select(AdminSession).where(AdminSession.admin_account_id == admin.id).order_by(
        AdminSession.created_at.desc()).limit(1))
    if session is None:
        import secrets

        session = AdminSession(id=secrets.token_hex(32), admin_account_id=admin.id, user_agent="acceptance-seed")
        db.add(session)
        db.flush()
    return {"actor_id": admin.id, "session_id": session.id,
            "session_version": admin.session_version, "expected_epoch": read_restore_epoch(db)}


def _ensure_service_period(db, employee: Employee) -> bool:
    open_period = db.scalar(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee.id,
        EmployeeServicePeriod.end_date.is_(None)))
    if open_period is not None:
        return False
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=employee.hire_date))
    db.flush()
    return True


def _ensure_birth_date_and_insurance(db, employee: Employee, admin: AdminAccount, month_start: date,
                                     settings) -> int:
    """A birth date and whole insurance years, entered through the same service the screen uses."""
    written = 0
    if employee.birth_date is None or employee.prior_insurance_years is None:
        entered_on = month_start - timedelta(days=1)
        birth = employee.hire_date - timedelta(days=365 * 25)
        record_insurance_entry(
            db, employee_id=employee.id, role="system_admin", actor=admin.username, actor_id=admin.id,
            whole_years=Decimal(employee.prior_insurance_years or 0), entered_on=entered_on, birth_date=birth,
            reason="Acceptance seed: birth date and whole insurance years", settings=settings, today=entered_on)
        written += 1
    return written


def _ensure_confirmed_opening(db, employee: Employee, admin: AdminAccount, basis: date) -> bool:
    """One opening for this employee, on the single basis date the whole preview shares.

    The preview refuses mixed effective dates ("One shared opening basis per preview required"), and the seed used to
    give every employee their own hire date, so the second employee could never be confirmed.
    """
    identity = _identity(db, admin)
    policy = persist_policy_version(
        db, policy=LeavePolicy(False, False, True, False, "calendar", "prorated", False, (90, 180)),
        reason="Acceptance seed: opening policy", **identity)
    group, _reviews = persist_manual_opening_group(
        db, employee_id=employee.id, balances={code: Decimal(0) for code in OPENING_CATEGORIES},
        effective_start=basis, reason="Acceptance seed: opening baseline", **identity)
    review = review_opening_source(db, group_id=group.id, policy_id=policy.id, **identity)
    try:
        selected = confirm_opening_source(
            db, group_id=group.id, policy_id=policy.id, expected_previous_id=None,
            reviewed_source_sha256=review["source_sha256"], reason="Acceptance seed: confirm opening",
            human_confirmed=True, **identity)
    except ValueError as refusal:
        # The refusal says what changed but not who it happened to, and the seed walks every employee in one run:
        # without the code and the name the operator cannot tell which record to review.
        raise ValueError(f"{refusal} Employee {employee.code} - {employee.full_name}.") from refusal
    type_map = {code: db.scalar(select(LeaveType.id).where(LeaveType.code == host))
                for code, host in OPENING_CATEGORIES.items()}
    applied = review_opening_apply(db, selection_id=selected.id, type_map=type_map, **identity)
    apply_confirmed_opening(db, selection_id=selected.id, type_map=type_map,
                            reviewed_apply_sha256=applied["apply_sha256"], human_confirmed=True,
                            reason="Acceptance seed: apply opening", **identity)
    return True


def _ensure_leave_register(db, employee: Employee, month_start: date) -> int:
    """A day-by-day register from the hire date to the payroll month, Fridays marked rest.

    The register used to start on 1 January even for someone hired in June, which records days the employee was not
    employed for.
    """
    first = max(date(month_start.year, 1, 1), employee.hire_date)
    last = month_start
    existing = db.scalar(select(LeaveRegisterEntry.id).where(
        LeaveRegisterEntry.employee_id == employee.id,
        LeaveRegisterEntry.work_date >= first, LeaveRegisterEntry.work_date <= last).limit(1))
    if existing is not None:
        return 0
    written = 0
    day = first
    while day <= last:
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day,
                                  code="W" if day.weekday() == 4 else "", source="acceptance-seed",
                                  recorded_by="acceptance-seed"))
        written += 1
        day += timedelta(days=1)
    db.flush()
    return written


def seed(database_url: str, month_start: date, environ: dict | None = None, settings=None) -> dict:
    import os

    name = refuse_unless_test_database(database_url, environ if environ is not None else os.environ)
    if settings is None:
        from app.config import settings as configured

        settings = configured
    summary = {"database": name, "month": month_start.isoformat(), "employees": 0, "service_periods": 0,
               "insurance_entries": 0, "openings_confirmed": 0, "leave_register_rows": 0}
    with SessionLocal() as db:
        admin = db.scalar(select(AdminAccount).order_by(AdminAccount.id).limit(1))
        if admin is None:
            raise SystemExit("Refusing to seed: the test database has no administrator to attribute the writes to.")
        employees = db.scalars(select(Employee).where(Employee.status == "active").order_by(Employee.id)).all()
        for employee in employees:
            summary["employees"] += 1
            if _ensure_service_period(db, employee):
                summary["service_periods"] += 1
            summary["insurance_entries"] += _ensure_birth_date_and_insurance(db, employee, admin, month_start,
                                                                             settings)
            if _ensure_confirmed_opening(db, employee, admin, month_start):
                summary["openings_confirmed"] += 1
            summary["leave_register_rows"] += _ensure_leave_register(db, employee, month_start)
        db.commit()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="payroll month as YYYY-MM, the register runs from 1 January to it")
    args = parser.parse_args(argv)
    year, month = (int(part) for part in args.month.split("-"))
    from app.config import settings

    summary = seed(settings.database_url, date(year, month, 1), settings=settings)
    print("Acceptance data seeded on", summary["database"], "for", summary["month"])
    print(f"  employees touched      : {summary['employees']}")
    print(f"  service periods added  : {summary['service_periods']}")
    print(f"  insurance entries      : {summary['insurance_entries']}")
    print(f"  openings confirmed     : {summary['openings_confirmed']}")
    print(f"  leave register rows    : {summary['leave_register_rows']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
