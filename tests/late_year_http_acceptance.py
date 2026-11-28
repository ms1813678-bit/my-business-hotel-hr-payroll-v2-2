"""Actual normal database HTTP late-year preservation display: read-only, no posting."""
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import LeaveBalanceTransaction
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-LateYear-Only-1500!'


def test_real_late_year_preservation_http_readonly(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    # Second synthetic employee: hired in the earning year with a service period
    # but no register entries, so its row renders the blocked badge.
    from app.models import Employee, EmployeeServicePeriod
    blocked = Employee(code='SYN-LATEBLOCK', full_name='Synthetic blocked late',
        department_id=employee.department_id, position='Synthetic',
        hire_date=date(2025, 11, 10), status='active', basic_salary=1, daily_hours=8)
    db.add(blocked); db.flush()
    db.add(EmployeeServicePeriod(employee_id=blocked.id, start_date=blocked.hire_date))
    db.flush()
    actor = db.get(__import__('app.models', fromlist=['AdminAccount']).AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    with SessionLocal() as check:
        before = check.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    with TestClient(main.app) as client:
        assert client.get('/leave/late-year-preservation').status_code in (401, 403)
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        # The prior_year fixture employee was hired 2025-11-25: inside the exception.
        page = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert page.status_code == 200, page.text[:250]
        assert page.headers['cache-control'] == 'no-store'
        assert employee.code in page.text and '2025' in page.text
        # Only the unrecorded employee blocks; the fixture row renders preserved.
        assert page.text.count('colspan="6"') == 1
        assert 'SYN-LATEBLOCK' in page.text
        assert 'يُحفظ تلقائيا' in page.text
        # Unattributed usage (earning_year NULL) must flip the row to unresolved,
        # never silently keep the automatic-preservation badge. Seeded here by
        # the fixture, not over HTTP: the screen itself stays read-only.
        from app.models import LeaveType
        unattributed = LeaveBalanceTransaction(employee_id=employee.id,
            leave_type_id=db.scalar(select(LeaveType.id).where(LeaveType.code == 'annual')),
            transaction_type='leave_use', days_delta=-1,
            reason='Synthetic unattributed usage', created_by='synthetic')
        db.add(unattributed); db.commit()
        flip = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert flip.status_code == 200
        assert 'أدلة غير محسومة' in flip.text
        # Current earning year is not evaluable before its Dec 31.
        current = client.get('/leave/late-year-preservation', params={'year': '2026'})
        assert current.status_code == 200
        assert 'يُقيم حفظ أواخر السنة بعد نهاية سنة الاستحقاق.' in current.text
        assert client.get('/leave/late-year-preservation', params={'year': 'abcd'}).status_code == 400
        assert client.get('/leave/late-year-preservation', params={'year': '1999'}).status_code == 400
    with SessionLocal() as check:
        # Read-only: the only new ledger row is the one the fixture seeded.
        assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before + 1
