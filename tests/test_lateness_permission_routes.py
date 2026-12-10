"""HTTP guards of the lateness permission screen: roles and CSRF."""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import AdminAccount, AttendanceDailyRecord, Employee, LatenessPermission
from app.security import hash_password
from tests.test_advance_routes import advance_client, csrf  # noqa: F401

PW = "Role-Test-Password-123!"


def add_account(client, username, role):
    with client.test_session_factory() as db:
        db.add(AdminAccount(username=username, password_hash=hash_password(PW), active=True, role=role))
        db.commit()


def login_as(client, username):
    page = client.get("/login")
    r = client.post("/login", data={"username": username, "password": PW, "csrf_token": csrf(page)},
                    follow_redirects=False)
    assert r.status_code == 303


def seed(client):
    with client.test_session_factory() as db:
        emp = db.scalar(select(Employee))
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=emp.id, work_date=date(2026, 11, 3), scheduled_start_at=datetime(2026, 11, 3, 9, 0),
            scheduled_end_at=datetime(2026, 11, 3, 17, 0), approved_clock_in=datetime(2026, 11, 3, 9, 10),
            approved_clock_out=datetime(2026, 11, 3, 17, 0), status="approved"))
        db.commit()
        return emp.id


PERM = {"work_date": "2026-11-03", "kind": "late", "code": "P15", "reason": ""}


@pytest.mark.parametrize("username,role", [("fin", "finance")])
def test_finance_can_assign_lateness_permissions(advance_client, username, role):
    """Item 25: finance writes attendance like HR, so lateness permissions are open to finance."""
    client = advance_client
    eid = seed(client)
    add_account(client, username, role)
    login_as(client, username)
    page = client.get("/attendance/lateness-permissions")
    assert page.status_code == 200
    token = csrf(page)
    assert client.post("/attendance/lateness-permissions",
                       data={**PERM, "employee_id": eid, "csrf_token": token}).status_code in (200, 303)
    with client.test_session_factory() as db:
        assert db.scalars(select(LatenessPermission)).all() != []


def test_anonymous_cannot_open_or_post(advance_client):
    client = advance_client
    eid = seed(client)
    assert client.get("/attendance/lateness-permissions", follow_redirects=False).status_code in (303, 401)
    r = client.post("/attendance/lateness-permissions", data={**PERM, "employee_id": eid}, follow_redirects=False)
    assert r.status_code in (303, 401, 403)


def test_assistant_needs_csrf_then_can_assign(advance_client):
    client = advance_client
    eid = seed(client)
    add_account(client, "asst", "assistant_manager")
    login_as(client, "asst")
    page = client.get("/attendance/lateness-permissions")
    assert page.status_code == 200
    token = csrf(page)
    bad = client.post("/attendance/lateness-permissions", data={**PERM, "employee_id": eid}, follow_redirects=False)
    assert bad.status_code == 403
    ok = client.post("/attendance/lateness-permissions", data={**PERM, "employee_id": eid, "csrf_token": token},
                     follow_redirects=False)
    assert ok.status_code == 303
    again = client.post("/attendance/lateness-permissions", data={**PERM, "employee_id": eid, "csrf_token": token},
                        follow_redirects=False)
    assert again.status_code == 400


def test_database_refuses_second_p15_in_month_and_two_on_one_day(advance_client):
    from sqlalchemy.exc import IntegrityError
    client = advance_client
    eid = seed(client)
    with client.test_session_factory() as db:
        def row(day, kind, code):
            return LatenessPermission(employee_id=eid, work_date=date(2026, 11, day), month_start=date(2026, 11, 1),
                                      kind=kind, code=code, assigned_by="t")
        db.add(row(3, "late", "P15"))
        db.commit()
        db.add(row(9, "late", "P15"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        db.add(row(3, "early", "P120"))
        with pytest.raises(IntegrityError):
            db.commit()
