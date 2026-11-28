"""Approving an employee data change request with an effective date before the hire date is refused,
like the edit form and the transfer (Mo, 28 Nov 2026 18:32:42 on WhatsApp, "1-1", as relayed by Main)."""
from datetime import date

from sqlalchemy import select

from app.models import Employee, EmployeeChange, EmployeeDataChangeRequest
from tests.test_salary_change_closed_month import client  # noqa: F401
import re

MSG = "تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف."


def _review(client, request_id, effective):
    page = client.get("/employees")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    return client.post(f"/employee-data-change-requests/{request_id}/review", follow_redirects=False,
        data={"csrf_token": token, "decision": "apply", "decision_reason": "synthetic",
              "effective_date": effective.isoformat()})


def _request(client):
    with client.factory() as db:
        row = EmployeeDataChangeRequest(employee_id=client.emp_id, field_name="position",
            requested_value="Changed", request_reason="synthetic")
        db.add(row); db.commit()
        return row.id


def test_apply_dated_before_hire_is_refused_and_nothing_changes(client):
    request_id = _request(client)
    r = _review(client, request_id, date(2019, 12, 31))
    assert r.status_code == 400 and MSG in r.text
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).position == "P"
        assert db.get(EmployeeDataChangeRequest, request_id).status == "pending"
        assert db.scalars(select(EmployeeChange)).all() == []


def test_apply_dated_on_the_hire_date_is_accepted(client):
    request_id = _request(client)
    r = _review(client, request_id, date(2020, 1, 1))
    assert r.status_code == 303
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).position == "Changed"
        assert db.get(EmployeeDataChangeRequest, request_id).status != "pending"
