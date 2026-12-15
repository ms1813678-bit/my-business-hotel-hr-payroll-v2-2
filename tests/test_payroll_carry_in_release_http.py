"""Releasing a carried-in deduction is a real HTTP request, not only a service call.

The service is covered; the route that the screen posts to was not. It takes the monthly lock scope, finds the applied
carry for the target item, refuses a blank reason with the page's own message and writes the audit row (10 Dec
2026, item 6). Synthetic data only.
"""

import re
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

import app.payroll_workflow as pw
from app.db import Base, get_db
from app.main import app
from app.models import (AdminAccount, AuditLog, Department, Employee, PayrollCarryIn, PayrollItem, PayrollRun)
from app.payroll_carry_in import APPLIED, RELEASED
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Carry-Release-Http-123!"
NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)
REASON = "الزيادة اتحسبت مرتين في مسير نوفمبر"


def _one_day():
    return timedelta(days=1)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_payroll_carry_in_release_http.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add(AdminAccount(username="carry-admin", password_hash=hash_password(PASSWORD), active=True,
                            role="system_admin"))
        dep = Department(name="Reception", active=True)
        db.add(dep)
        db.flush()
        db.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                        status="active", basic_salary=D("6000"), daily_hours=D("8"),
                        sync_uid="11111111-1111-4111-8111-111111111111"))
        db.flush()
        nov_run, nov_item = _run_with_item(db, NOV, carried_out="150.00")
        dec_run, dec_item = _run_with_item(db, DEC, carried_in=str(pw._carry_in_for(db, 1, DEC)))
        carry = PayrollCarryIn(employee_id=1, source_item_id=nov_item.id, target_item_id=dec_item.id,
                              amount=D("150.00"), state=APPLIED, created_by="hr")
        db.add(carry)
        db.commit()
        ids = {"run": dec_run.id, "item": dec_item.id, "carry": carry.id}

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as test_client:
            test_client.test_session_factory = factory
            test_client.carry_ids = ids
            yield test_client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _run_with_item(db, start, *, carried_out="0", carried_in="0"):
    end = date(start.year + (start.month == 12), (start.month % 12) + 1, 1)
    run = PayrollRun(period_start=start, period_end=end - _one_day(), pay_date=start, status="draft", created_by="hr")
    db.add(run)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="E1",
                       employee_name_snapshot="A", department_name_snapshot="Reception", position_snapshot="p",
                       salary_basis=D("6000"), base_salary=D("6000"), daily_hours=D("8"), net_pay=D("6000"),
                       carried_out_amount=D(carried_out), carried_in_deduction=D(carried_in))
    db.add(item)
    db.flush()
    return run, item


def _csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.text[:400]
    return match.group(1)


def _login(client):
    page = client.get("/login")
    response = client.post("/login", data={"username": "carry-admin", "password": PASSWORD,
                                           "csrf_token": _csrf(page)}, follow_redirects=False)
    assert response.status_code == 303
    return _csrf(client.get("/"))


def _carry(client):
    with client.test_session_factory() as db:
        return db.get(PayrollCarryIn, client.carry_ids["carry"])


def _audit(client, action):
    with client.test_session_factory() as db:
        return db.scalar(select(AuditLog).where(AuditLog.action == action))


def test_releasing_through_the_route_releases_the_carry_and_audits_it(client):
    token = _login(client)
    response = client.post(f"/payroll/items/{client.carry_ids['item']}/carry-in/release",
                           data={"reason": REASON, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/payroll/runs/{client.carry_ids['run']}"
    carry = _carry(client)
    assert carry.state == RELEASED
    assert carry.release_reason == REASON
    assert carry.released_by == "carry-admin"
    audit = _audit(client, "payroll_carry_in_released")
    assert audit is not None and audit.reason == REASON


def test_a_blank_reason_is_refused_with_the_page_message_and_changes_nothing(client):
    token = _login(client)
    response = client.post(f"/payroll/items/{client.carry_ids['item']}/carry-in/release",
                           data={"reason": "   ", "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/payroll/runs/{client.carry_ids['run']}?error=carry_release_reason"
    assert _carry(client).state == APPLIED
    assert _audit(client, "payroll_carry_in_released") is None


def test_an_item_with_no_applied_carry_says_so_instead_of_releasing_anything(client):
    token = _login(client)
    with client.test_session_factory() as db:
        nov_item = db.scalar(select(PayrollItem).where(PayrollItem.carried_out_amount > 0))
        target = nov_item.id
    response = client.post(f"/payroll/items/{target}/carry-in/release",
                           data={"reason": REASON, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert "error=carry_release" in response.headers["location"]
    assert _carry(client).state == APPLIED


def test_an_unknown_item_returns_to_the_payroll_list(client):
    token = _login(client)
    response = client.post("/payroll/items/99999/carry-in/release",
                           data={"reason": REASON, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/payroll?error=run"


def test_the_release_route_requires_the_csrf_token(client):
    _login(client)
    response = client.post(f"/payroll/items/{client.carry_ids['item']}/carry-in/release",
                           data={"reason": REASON}, follow_redirects=False)
    assert response.status_code in (400, 403)
    assert _carry(client).state == APPLIED


def _set_run_status(client, status):
    with client.test_session_factory() as db:
        run = db.get(PayrollRun, client.carry_ids["run"])
        run.status = status
        db.commit()


def _run_page(client):
    return client.get(f"/payroll/runs/{client.carry_ids['run']}")


def test_the_release_is_offered_while_the_month_is_a_draft(client):
    _login(client)
    page = _run_page(client)
    assert page.status_code == 200
    assert f"/payroll/items/{client.carry_ids['item']}/carry-in/release" in page.text


@pytest.mark.parametrize("status", ["approved", "closed"])
def test_an_approved_or_closed_month_is_not_offered_the_release(client, status):
    """The button on an approved month reads as "release" while the money stays deducted (Grok, 11 Dec 2026)."""
    _login(client)
    _set_run_status(client, status)
    page = _run_page(client)
    assert page.status_code == 200
    assert f"/payroll/items/{client.carry_ids['item']}/carry-in/release" not in page.text
    assert "الإفراج عن الخصم المرحَّل متاح قبل اعتماد الشهر بس" in page.text


@pytest.mark.parametrize("status", ["approved", "closed"])
def test_the_release_route_refuses_after_approval_and_changes_nothing(client, status):
    token = _login(client)
    _set_run_status(client, status)
    with client.test_session_factory() as db:
        before = db.get(PayrollItem, client.carry_ids["item"]).carried_in_deduction
    response = client.post(f"/payroll/items/{client.carry_ids['item']}/carry-in/release",
                           data={"reason": REASON, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/payroll/runs/{client.carry_ids['run']}?error=carry_release"
    assert _carry(client).state == APPLIED
    with client.test_session_factory() as db:
        assert db.get(PayrollItem, client.carry_ids["item"]).carried_in_deduction == before
    assert _audit(client, "payroll_carry_in_released") is None
    assert _audit(client, "payroll_carry_in_released_after_approval") is None


@pytest.mark.parametrize("status", ["draft", "reopened"])
def test_a_release_before_approval_takes_the_money_off_and_clears_the_source(client, status):
    """Reopened is editable, so the release must work there too: it used to mark the carry released and keep the money.

    Measured shape (Grok review, 11 Dec 2026): November carried 150, December took it and was approved, closed and
    paid, December was reopened, and the release left `carried_in` at 150 with the carry marked released - so the
    employee stayed 150 short with no debt and no second chance to release it.
    """
    token = _login(client)
    _set_run_status(client, status)
    with client.test_session_factory() as db:
        dec_item = db.get(PayrollItem, client.carry_ids["item"])
        assert dec_item.carried_in_deduction == D("150.00")
        # The measured shape: the later month paid its net with the carry already taken out of it.
        dec_item.net_pay = D("5850.00")
        db.commit()
    response = client.post(f"/payroll/items/{client.carry_ids['item']}/carry-in/release",
                           data={"reason": REASON, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/payroll/runs/{client.carry_ids['run']}"
    with client.test_session_factory() as db:
        dec_item = db.get(PayrollItem, client.carry_ids["item"])
        assert dec_item.carried_in_deduction == D("0.00")
        assert dec_item.net_pay == D("6000.00"), "the money the carry took must come back to the month"
        source = db.get(PayrollItem, db.get(PayrollCarryIn, client.carry_ids["carry"]).source_item_id)
        assert source.carried_out_amount == D("0.00"), 'the source month must stop claiming a carry that was released'
    assert _carry(client).state == RELEASED
