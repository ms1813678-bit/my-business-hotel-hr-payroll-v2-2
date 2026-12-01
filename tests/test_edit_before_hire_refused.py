"""An employee edit dated before the hire date is refused, same as a department transfer
(Mo, 28 Nov 2026 18:32:42 on WhatsApp, "1-1", as relayed by Main)."""
from datetime import date
from sqlalchemy import select

from app.i18n import EN as TRANSLATIONS_EN, ZH as TRANSLATIONS_ZH
from app.models import Employee, EmployeeChange
from tests.test_salary_change_closed_month import _post, client  # noqa: F401

MSG = "تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف."


def test_edit_dated_before_hire_is_refused_and_nothing_changes(client):
    r = _post(client, position="Changed", effective_date=date(2019, 12, 31).isoformat())
    assert r.status_code == 400 and MSG in r.text
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).position == "P"
        assert db.scalars(select(EmployeeChange).where(EmployeeChange.employee_id == client.emp_id)).all() == []


def test_edit_dated_on_the_hire_date_is_not_refused_by_this_rule(client):
    r = _post(client, position="Changed", effective_date=date(2020, 1, 1).isoformat())
    assert MSG not in r.text


def test_refusal_message_is_translated_whole_in_each_language():
    assert TRANSLATIONS_EN[MSG] == "Effective date cannot be before the employee's hire date."
    assert TRANSLATIONS_ZH[MSG] == "生效日期不能早于员工入职日期。"


def _ai(client, monkeypatch):
    import app.ai_agent as ai
    monkeypatch.setattr(ai, "SessionLocal", client.factory)
    return ai.execute_plan


def test_ai_edit_before_hire_is_refused_and_same_day_is_allowed(client, monkeypatch):
    import pytest
    run = _ai(client, monkeypatch)
    with pytest.raises(ValueError, match="لا يمكن أن يسبق تاريخ تعيين الموظف"):
        run({"action": "edit_employee", "employee_id": client.emp_id, "position": "Changed",
             "effective_date": "2019-12-31", "reason": "synthetic"}, "tester")
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).position == "P"
        assert db.scalars(select(EmployeeChange)).all() == []
    run({"action": "edit_employee", "employee_id": client.emp_id, "position": "Changed",
         "effective_date": "2020-01-01", "reason": "synthetic"}, "tester")
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).position == "Changed"


def test_ai_transfer_before_hire_is_refused_and_same_day_is_allowed(client, monkeypatch):
    import pytest
    from app.models import Department
    run = _ai(client, monkeypatch)
    with client.factory() as db:
        other = Department(name="Other dept", active=True)
        db.add(other); db.commit(); other_id = other.id
    with pytest.raises(ValueError, match="لا يمكن أن يسبق تاريخ تعيين الموظف"):
        run({"action": "transfer_employee", "employee_id": client.emp_id, "department_id": other_id,
             "effective_date": "2019-12-31", "reason": "synthetic"}, "tester")
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).department_id == client.dept_id
        assert db.scalars(select(EmployeeChange)).all() == []
    run({"action": "transfer_employee", "employee_id": client.emp_id, "department_id": other_id,
         "effective_date": "2020-01-01", "reason": "synthetic"}, "tester")
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).department_id == other_id
