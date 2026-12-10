"""The acceptance seeder refuses anything that is not a test database.

It writes leave records and insurance entries for every active employee. Run by mistake against the hotel's own
database it would pollute real data, and nothing in the script can undo that (Main, 10 Dec 2026), so the refusal is the
first thing it does and it names what is missing.
"""

import pytest

from scripts.seed_acceptance_data import OPT_IN_ENV, refuse_unless_test_database

TEST_URL = "postgresql+psycopg://postgres@127.0.0.1:55432/myhotel_acceptance"
OPTED_IN = {OPT_IN_ENV: "1"}


def test_a_test_database_with_the_opt_in_is_accepted():
    assert refuse_unless_test_database(TEST_URL, OPTED_IN) == "myhotel_acceptance"


def test_it_refuses_without_the_opt_in_and_names_it():
    with pytest.raises(SystemExit) as refusal:
        refuse_unless_test_database(TEST_URL, {})
    assert OPT_IN_ENV in str(refusal.value)


def test_it_refuses_a_database_whose_name_says_nothing_about_testing():
    url = "postgresql+psycopg://postgres@127.0.0.1:55432/myhotel"
    with pytest.raises(SystemExit) as refusal:
        refuse_unless_test_database(url, OPTED_IN)
    message = str(refusal.value)
    assert "'myhotel'" in message and "acceptance" in message


def test_it_refuses_a_non_postgresql_database():
    with pytest.raises(SystemExit) as refusal:
        refuse_unless_test_database("sqlite:///acceptance.db", OPTED_IN)
    assert "PostgreSQL" in str(refusal.value)


def test_the_refusal_says_what_it_would_have_written():
    with pytest.raises(SystemExit) as refusal:
        refuse_unless_test_database("postgresql+psycopg://postgres@127.0.0.1:55432/hotel", {})
    message = str(refusal.value)
    assert "leave records and insurance entries" in message
    assert "MYHOTEL_ACCEPTANCE_SEED=1" in message or OPT_IN_ENV in message


# The seeding body writes leave registers and insurance entries for every active employee, so it runs only against a
# database the caller has explicitly declared disposable (the same shape as the other destructive-on-data tests here).
import os  # noqa: E402

SEED_URL = os.getenv("MYHOTEL_ACCEPTANCE_SEED_URL")


@pytest.mark.skipif(not SEED_URL, reason="Set MYHOTEL_ACCEPTANCE_SEED_URL to a disposable PostgreSQL test database")
def test_seeding_a_disposable_database_prepares_every_family():
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AdminAccount, Department, Employee, EmployeeServicePeriod, LeaveRegisterEntry
    from app.security import hash_password
    from scripts.seed_acceptance_data import seed

    with SessionLocal() as db:
        if db.scalar(select(AdminAccount.id).limit(1)) is None:
            db.add(AdminAccount(username="seed-admin", password_hash=hash_password("Seed-Pass-123!"), active=True,
                                role="system_admin"))
            db.flush()
        dept = db.scalar(select(Department).limit(1))
        if dept is None:
            dept = Department(name="Acceptance seed department", active=True)
            db.add(dept)
            db.flush()
        db.add(Employee(code="SEED-GUARD-1", full_name="Seed Employee", department_id=dept.id,
                        position="Receptionist", hire_date=date(2025, 3, 1), status="active",
                        basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        db.commit()

    summary = seed(SEED_URL, date(2026, 11, 1), {OPT_IN_ENV: "1"})
    assert summary["employees"] >= 1
    assert summary["service_periods"] >= 1
    assert summary["insurance_entries"] >= 1
    assert summary["openings_confirmed"] >= 1
    assert summary["leave_register_rows"] >= 1

    with SessionLocal() as db:
        employee = db.scalar(select(Employee).where(Employee.code == "SEED-GUARD-1"))
        assert employee.birth_date is not None
        assert db.scalar(select(EmployeeServicePeriod.id).where(
            EmployeeServicePeriod.employee_id == employee.id)) is not None
        assert db.scalar(select(LeaveRegisterEntry.id).where(
            LeaveRegisterEntry.employee_id == employee.id)) is not None
