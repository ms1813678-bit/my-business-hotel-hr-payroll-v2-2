"""Archive, transfer and the employees page judge "today" on the Cairo calendar day, not the server's."""
import re
from datetime import date as real_date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.open_month as open_month
from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, Department, Employee, EmployeeCodeCounter, EmployeeServicePeriod
from app.security import hash_password


class ForbiddenServerDate(real_date):
    @classmethod
    def today(cls):
        raise AssertionError("the server date must not be used")


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        admin = AdminAccount(username="cairo-admin", password_hash=hash_password("Cairo-Test-Password-123!"), active=True)
        old_dept = Department(name="Cairo old department", active=True)
        new_dept = Department(name="Cairo new department", active=True)
        db.add_all([admin, old_dept, new_dept, EmployeeCodeCounter(id=1, last_number=0)])
        db.flush()
        employee = Employee(code="MY-TEST-CAIRO-0002", full_name="Synthetic Cairo Employee",
                            department_id=old_dept.id, position="P", hire_date=real_date(2024, 1, 1),
                            status="active", basic_salary=5000, daily_hours=8)
        db.add(employee)
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=real_date(2024, 1, 1)))
        db.commit()
        ids = (employee.id, new_dept.id)

    def override_get_db():
        with factory() as db:
            yield db

    instant = datetime(2026, 11, 30, 22, 30, tzinfo=timezone.utc)  # already 1 Dec 2026 in Cairo

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    monkeypatch.setattr(open_month, "datetime", FrozenDateTime)
    monkeypatch.setattr("app.main.today_cairo", open_month.today_cairo)
    monkeypatch.setattr("app.main.date", ForbiddenServerDate)
    try:
        with TestClient(app) as test_client:
            test_client.employee_id, test_client.new_department_id = ids
            test_client.factory = factory
            page = test_client.get("/login")
            token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            response = test_client.post("/login", data={"username": "cairo-admin",
                                        "password": "Cairo-Test-Password-123!", "csrf_token": token},
                                        follow_redirects=False)
            assert response.status_code == 303
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _token(client):
    page = client.get("/employees")
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)


def test_employees_page_loads_without_the_server_date(client):
    assert client.get("/employees").status_code == 200


def test_archive_ends_the_service_period_on_the_cairo_day(client):
    response = client.post(f"/employees/{client.employee_id}/archive",
                           data={"reason": "synthetic", "csrf_token": _token(client)}, follow_redirects=False)
    assert response.status_code == 303
    with client.factory() as db:
        period = db.scalar(select(EmployeeServicePeriod))
        assert period.end_date == real_date(2026, 12, 1)


def test_transfer_effective_today_in_cairo_is_accepted(client):
    response = client.post(f"/employees/{client.employee_id}/transfer",
                           data={"department_id": client.new_department_id, "effective_date": "2026-12-01",
                                 "reason": "synthetic", "csrf_token": _token(client)}, follow_redirects=False)
    assert response.status_code == 303


def test_transfer_effective_after_cairo_today_is_refused(client):
    response = client.post(f"/employees/{client.employee_id}/transfer",
                           data={"department_id": client.new_department_id, "effective_date": "2026-12-02",
                                 "reason": "synthetic", "csrf_token": _token(client)}, follow_redirects=False)
    assert response.status_code == 400
