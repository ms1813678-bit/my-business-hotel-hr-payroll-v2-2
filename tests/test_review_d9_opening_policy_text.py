"""D9 - the opening-balance confirmation screen must not state a policy that is not in force.

The screen that HR uses to confirm an opening balance carries a hand-written sentence describing the
settings being confirmed. It says unpaid absence reduces the annual entitlement, while the owner's
default policy (4 Dec 2026) has annual_deduct_unpaid_absence = False, and the policy screen itself
says that option is cancelled. A person confirming a source against that sentence is confirming
against the opposite of the rule the system applies.
"""
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app import main
from app.db import SessionLocal
from app.leave_policy_store import OWNER_DEFAULT_POLICY
from app.models import AdminAccount, Department, Employee
from app.security import hash_password
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Review-D9-1500!'
# The sentence the screen prints today: "unpaid absence reduces the annual entitlement".
WRONG_CLAIM = 'الغياب يخصم'


def test_opening_confirmation_does_not_state_the_opposite_of_the_policy_in_force(monkeypatch):
    assert OWNER_DEFAULT_POLICY.annual_deduct_unpaid_absence is False  # the rule the screen must reflect

    with SessionLocal.begin() as db:
        department = Department(name='Synthetic review D9')
        db.add(department)
        db.flush()
        employee = Employee(code='D9-SYN', full_name='Synthetic D9', department_id=department.id,
            position='synthetic', hire_date=date(2025, 1, 1), status='active',
            basic_salary=Decimal(1), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        employee_id = employee.id
        db.add(AdminAccount(username='d9-synthetic-admin', password_hash=hash_password(PASSWORD),
            role='system_admin', active=True, must_change_password=False))

    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)

    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')),
            username='d9-synthetic-admin', password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.post('/leave/opening/review', data=dict(
            csrf_token=token(client.get('/leave/opening')), employee_id=str(employee_id),
            effective_start='2025-01-01', annual='10', weekly='5', holiday='0',
            reason='Synthetic opening for review D9'))
        assert page.status_code == 200, page.text[:300]
        # the review block that carries the settings sentence is on this page
        assert 'D9-SYN' in page.text

    assert WRONG_CLAIM not in page.text, 'the confirmation screen states unpaid absence reduces the annual entitlement'
