"""Scratch-database acceptance, run by test_g8j_search_like_escape_pg through a throwaway database because it commits an admin account (accounts cannot be deleted). Item 8ج (real PostgreSQL, synthetic data only): the employee and audit
search boxes treat % and _ as literal text, not LIKE wildcards.

Before the escape patch, typing "_" returned every employee and every audit
row. These tests pin literal matching for both search boxes and that ordinary
substring search still works. Audit rows cannot be deleted (immutability
trigger), so the audit markers are inserted once and left in place, with
presence/absence assertions only.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db import SessionLocal, engine
from app.main import app
from app.models import AdminAccount, AuditLog, Department, Employee
from app.security import hash_password

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or engine.url.host not in {"127.0.0.1", "localhost"},
    reason="8ج search-escape pins run on the real loopback PostgreSQL only",
)

PW = "G8l-Synthetic-Pass-123!"
USERNAME = "g8l-admin"
AUDIT_UNDER = "G8L_AUDIT_WITH_UNDERSCORE"
AUDIT_PLAIN = "G8LXAUDITXPLAIN"


def _csrf(page_text):
    match = re.search(r'name="csrf_token" value="([^"]+)"', page_text)
    assert match
    return match.group(1)


@pytest.fixture(scope="module")
def client():
    with SessionLocal() as db:
        if db.scalar(select(AdminAccount.id).where(AdminAccount.username == USERNAME)) is None:
            db.add(AdminAccount(
                username=USERNAME, password_hash=hash_password(PW),
                display_name="g8l synthetic", role="system_admin", active=True,
            ))
            db.commit()
    with TestClient(app, follow_redirects=False) as c:
        login_page = c.get("/login")
        response = c.post("/login", data={
            "username": USERNAME, "password": PW, "csrf_token": _csrf(login_page.text),
        })
        assert response.status_code == 303, response.status_code
        yield c


@pytest.fixture()
def search_employees():
    with SessionLocal() as db:
        dept = Department(name="G8L Escape Dept", active=True)
        db.add(dept)
        db.flush()
        db.add_all([
            Employee(
                code="G8L-0001", full_name="G8L_UNDER SCORE", department_id=dept.id,
                position="synthetic", hire_date=date(2025, 1, 1),
                status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            ),
            Employee(
                code="G8L-0002", full_name="G8L PLAIN PERSON", department_id=dept.id,
                position="synthetic", hire_date=date(2025, 1, 1),
                status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            ),
        ])
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            db.execute(delete(Employee).where(Employee.code.like("G8L-%")))
            db.execute(delete(Department).where(Department.name == "G8L Escape Dept"))
            db.commit()


def test_employee_search_treats_underscore_and_percent_as_literal(client, search_employees):
    page = client.get("/employees", params={"q": "_"})
    assert page.status_code == 200
    assert "G8L-0001" in page.text        # the only name holding a literal underscore
    assert "G8L-0002" not in page.text

    page = client.get("/employees", params={"q": "%"})
    assert page.status_code == 200
    assert "G8L-0001" not in page.text    # no name holds a literal percent
    assert "G8L-0002" not in page.text

    page = client.get("/employees", params={"q": "G8L"})
    assert "G8L-0001" in page.text        # ordinary substring search still works
    assert "G8L-0002" in page.text

    page = client.get("/employees", params={"q": "\\"})
    assert page.status_code == 200        # a lone escape character must not break the query


def test_audit_search_treats_underscore_as_literal(client):
    with SessionLocal() as db:
        for action, entity_id, reason in (
            ("g8lprobeunder", "G8L-UNDER", AUDIT_UNDER),
            ("g8lprobeplain", "G8L-PLAIN", AUDIT_PLAIN),
        ):
            if db.scalar(select(AuditLog.id).where(AuditLog.reason == reason)) is None:
                db.add(AuditLog(
                    actor=USERNAME, action=action,
                    entity_type="synthetic", entity_id=entity_id, reason=reason,
                ))
        db.commit()
    page = client.get("/settings/audit", params={"q": "_"})
    assert page.status_code == 200
    assert AUDIT_UNDER in page.text       # the only row holding a literal underscore
    assert AUDIT_PLAIN not in page.text
