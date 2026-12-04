"""Mo, 5 Dec 2026 00:38 (through Main, option 1): a hire date after today is rejected with a clear message.

The wording is his, approved 00:40 in Arabic, English and Chinese. Every write path that takes a hire date uses the same
check: the employee form, the AI create/rehire plans and the rehire form.
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import ai_agent
from app.hire_date_rule import HIRE_DATE_IN_FUTURE, HireDateInFuture, check_hire_date
from app.models import Department, Employee, EmployeeCodeCounter
from app.open_month import today_cairo
from tests.test_ai_atomic_corrections import synthetic  # noqa: F401
from tests.test_payslip import client, csrf, factory, login  # noqa: F401


def test_today_and_earlier_are_accepted_and_a_later_date_is_rejected():
    today = date(2026, 12, 5)
    assert check_hire_date(today, today) == today
    assert check_hire_date(today - timedelta(days=400), today) == today - timedelta(days=400)
    with pytest.raises(HireDateInFuture) as later:
        check_hire_date(today + timedelta(days=1), today)
    assert str(later.value) == HIRE_DATE_IN_FUTURE["ar"]
    with pytest.raises(HireDateInFuture):
        check_hire_date(date(2099, 1, 1), today)
    assert HIRE_DATE_IN_FUTURE["en"] in str(HireDateInFuture("en"))
    assert HIRE_DATE_IN_FUTURE["zh"] in str(HireDateInFuture("zh"))


def _employee_form(hire_date):
    return {"full_name": "موظف اختبار التاريخ", "position": "Reception", "department_id": "1",
            "hire_date": hire_date, "basic_salary": "1", "daily_hours": "8"}


def test_the_employee_form_rejects_tomorrow_and_accepts_today(client):  # noqa: F811
    with client.test_session_factory() as db:
        if db.get(EmployeeCodeCounter, 1) is None:
            db.add(EmployeeCodeCounter(id=1, last_number=500)); db.commit()
    login(client)
    token = csrf(client.get("/employees"))
    tomorrow = (today_cairo() + timedelta(days=1)).isoformat()
    rejected = client.post("/employees", data={"csrf_token": token, **_employee_form(tomorrow)}, follow_redirects=False)
    assert rejected.status_code == 400
    assert HIRE_DATE_IN_FUTURE["ar"] in rejected.text
    far = client.post("/employees", data={"csrf_token": token, **_employee_form("2099-01-01")}, follow_redirects=False)
    assert far.status_code == 400 and HIRE_DATE_IN_FUTURE["ar"] in far.text
    accepted = client.post("/employees", data={"csrf_token": token, **_employee_form(today_cairo().isoformat())},
                           follow_redirects=False)
    assert accepted.status_code in (302, 303), accepted.text[:300]
    with client.test_session_factory() as db:
        employee = db.scalar(select(Employee).where(Employee.full_name == "موظف اختبار التاريخ"))
        assert employee is not None and employee.hire_date == today_cairo()


def test_the_ai_create_plan_rejects_a_future_hire_date(synthetic):  # noqa: F811
    with synthetic.begin() as db:
        department_id = db.scalar(select(Department.id).order_by(Department.id))
        with pytest.raises(HireDateInFuture) as later:
            ai_agent.execute_plan({"action": "create_employee", "full_name": "Synthetic Future", "position": "Synthetic",
                                   "department_id": department_id, "hire_date": "2099-01-01",
                                   "basic_salary": 1000, "daily_hours": 8, "reason": "Synthetic"}, "synthetic", db=db)
        assert str(later.value) == HIRE_DATE_IN_FUTURE["ar"]
