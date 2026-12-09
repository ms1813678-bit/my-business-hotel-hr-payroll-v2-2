"""Mo's overtime divisor rule (5 Dec 2026 through Main): 8 hours for everyone, 9 for the departments HR names."""
import pytest
from app.models import Department, Employee
from app.overtime_divisor import (DIVISOR, MAINTENANCE_DIVISOR, rate_divisor,
    save_departments, saved_department_ids)
from tests.test_pay_basis_source import setup
from tests.test_leave_historical_evidence import history_context  # noqa:F401
from tests.test_department_workbook_store import context  # noqa:F401


def department_of(db, item):
    return db.get(Department, db.get(Employee, item.employee_id).department_id)


def test_default_is_eight_and_a_maintenance_name_is_nine(history_context):
    db, auth, item, run = setup(history_context)
    assert saved_department_ids(db) is None
    assert rate_divisor(db, item.employee_id) == DIVISOR
    department = department_of(db, item)
    department.name = 'قسم الصيانة'
    department.name_en = 'Maintenance Dept'
    db.flush()
    assert rate_divisor(db, item.employee_id) == MAINTENANCE_DIVISOR


def test_a_saved_list_wins_even_when_it_is_empty(history_context):
    db, auth, item, run = setup(history_context)
    department = department_of(db, item)
    department.name = 'Maintenance'
    department.name_en = 'Maintenance'
    db.flush()
    save_departments(db, department_ids=[], reason='No department divides by 9', actor='pg-admin')
    assert saved_department_ids(db) == []
    assert rate_divisor(db, item.employee_id) == DIVISOR
    save_departments(db, department_ids=[department.id], reason='Maintenance divides by 9', actor='pg-admin')
    assert rate_divisor(db, item.employee_id) == MAINTENANCE_DIVISOR


def test_an_unknown_department_or_a_missing_reason_is_refused(history_context):
    db, auth, item, run = setup(history_context)
    with pytest.raises(ValueError, match='Unknown department'):
        save_departments(db, department_ids=[999999], reason='Unknown', actor='pg-admin')
    with pytest.raises(ValueError, match='reason'):
        save_departments(db, department_ids=[], reason='   ', actor='pg-admin')


def test_a_corrupt_saved_department_list_falls_back_to_the_names(history_context):
    """reviewer3 M12, 9 Dec 2026: int() on a stored list that cannot be read raised ValueError out of the page."""
    from datetime import datetime, timezone
    from app.models import OvertimeDivisorSetting
    db, auth, item, run = setup(history_context)
    db.add(OvertimeDivisorSetting(department_ids='12,abc', saved_by='hr',
                                  saved_at=datetime.now(timezone.utc)))
    db.flush()
    assert saved_department_ids(db) is None
    assert rate_divisor(db, item.employee_id) == DIVISOR
