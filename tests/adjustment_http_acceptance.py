"""Actual normal database HTTP exact adjustment, authenticated HR, CSRF, real kernel.

Seeds one custom tracked type through the real audit-chain opening writer
(add_balance_entry), commits, then drives the real routes. Synthetic data only.
"""
import re
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.leave_workflow import leave_balance
from app.models import (AdminAccount, AdminSession, Department, Employee,
                        LeaveBalanceTransaction, LeaveType)
from app.security import hash_password

PASSWORD = 'Synthetic-Adjust-Only-1500!'


def csrf(page):
    match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    assert match, 'CSRF field missing from page'
    return match.group(1)


def seed():
    with SessionLocal() as db:
        admin = AdminAccount(username='synthetic-adjust-hr', password_hash=hash_password(PASSWORD),
                             role='system_admin', active=True)
        db.add(admin); db.flush()
        db.add(AdminSession(id='synthetic-adjust-session', admin_account_id=admin.id))
        department = Department(name='Synthetic adjustment department', active=True)
        db.add(department); db.flush()
        employee = Employee(code='SYN-ADJ', full_name='Synthetic only', department_id=department.id,
                            position='Synthetic', hire_date=date(2025, 1, 1), status='active',
                            basic_salary=Decimal(3000), daily_hours=Decimal(8))
        db.add(employee); db.flush()
        custom = LeaveType(code='synthetic_adj_type', name_ar='مخصص', name_en='Synthetic adjust type',
                           tracks_balance=True, active=True)
        db.add(custom); db.flush()
        from app.leave_workflow import add_balance_entry
        add_balance_entry(db, employee_id=employee.id, leave_type=custom,
                          transaction_type='opening', days_delta=Decimal(5),
                          reason='Synthetic adjustment opening', actor=admin.username)
        for role in ('assistant_manager', 'finance'):
            db.add(AdminAccount(username='synthetic-adjust-' + role,
                                password_hash=hash_password(PASSWORD), role=role, active=True))
        db.commit()
        return employee.id, custom.id


def login(client, username):
    page = client.get('/login')
    assert client.post('/login', data=dict(csrf_token=csrf(page), username=username,
                       password=PASSWORD), follow_redirects=False).status_code == 303


def test_real_http_adjustment_review_confirm_retry_and_roles(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    employee_id, type_id = seed()
    assert not main.app.dependency_overrides
    url = f'/leave/adjustment/{employee_id}'
    with TestClient(main.app) as client:
        assert client.get(url).status_code in (401, 403)
        login(client, 'synthetic-adjust-hr')
        page = client.get(url)
        assert page.status_code == 200 and page.headers['cache-control'] == 'no-store'
        data = dict(csrf_token=csrf(page), leave_type_id=str(type_id), days_delta='-2.5',
                    earning_year='2026', released_on='2026-12-01',
                    operation_key='adj-synthetic-0001', reason='Synthetic exact adjustment review')
        assert client.post(url + '/review', data={k: v for k, v in data.items() if k != 'csrf_token'}).status_code == 403
        assert client.post(url + '/review', data=data | {'extra': '1'}).status_code == 400
        reviewed = client.post(url + '/review', data=data)
        assert reviewed.status_code == 200 and 'id="adjustment-review"' in reviewed.text
        assert '5.00' in reviewed.text and '2.50' in reviewed.text
        proof = re.search(r'name="proof" value="([^"]+)"', reviewed.text).group(1)
        confirm = dict(csrf_token=csrf(reviewed), proof=proof, human_confirmed='yes')
        assert client.post(url + '/confirm', data=confirm | {'proof': proof + 'x'}).status_code == 400
        assert client.post(url + '/confirm', data={k: v for k, v in confirm.items() if k != 'human_confirmed'}).status_code == 400
        saved = client.post(url + '/confirm', data=confirm)
        assert saved.status_code == 200 and 'id="adjustment-saved"' in saved.text, saved.text[:250]
        # Exact retry with the same proof: 200, still exactly one adjustment entry.
        assert client.post(url + '/confirm', data=confirm).status_code == 200
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)
                .where(LeaveBalanceTransaction.transaction_type == 'adjustment')) == 1
            assert leave_balance(check, employee_id, type_id) == Decimal('2.5')
    # item 25: finance writes leave like HR; only the assistant is refused
    for role, expected in (('assistant_manager', 403), ('finance', 200)):
        with TestClient(main.app) as other:
            login(other, 'synthetic-adjust-' + role)
            assert other.get(url).status_code == expected, role
