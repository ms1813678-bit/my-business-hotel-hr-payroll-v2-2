"""A negative basic salary is refused by the table itself, not only by the form (MOD-1, review 9 Dec 2026)."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from tests.test_g4_payroll_real_pg_flow import pgapp  # noqa: F401 - the fixture


def test_the_database_refuses_a_negative_basic_salary(pgapp):
    from app.models import Department, Employee

    with pgapp.factory() as db:
        department = Department(name="MOD-1 synthetic", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(code="MOD-1-NEG", full_name="Synthetic negative", department_id=department.id,
                        position="Synthetic", hire_date=date(2026, 1, 1), status="active",
                        basic_salary=Decimal("-1"), daily_hours=Decimal(8)))
        with pytest.raises(IntegrityError) as refused:
            db.commit()
    assert "ck_employee_basic" in str(refused.value)


def test_a_zero_basic_salary_is_still_allowed_by_the_table(pgapp):
    """The constraint is about negative figures only: zero is refused by the salary rules elsewhere, not here, so an
    employee record created before a salary is agreed still saves."""
    from app.models import Department, Employee

    with pgapp.factory() as db:
        department = Department(name="MOD-1 zero", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(code="MOD-1-ZERO", full_name="Synthetic zero", department_id=department.id,
                        position="Synthetic", hire_date=date(2026, 1, 1), status="active",
                        basic_salary=Decimal("0"), daily_hours=Decimal(8)))
        db.commit()
