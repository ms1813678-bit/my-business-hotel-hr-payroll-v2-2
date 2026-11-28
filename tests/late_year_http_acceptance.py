"""Actual normal database HTTP late-year preservation display: read-only, no posting."""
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
        assert 'colspan="6"' not in page.text  # complete confirmed register: no blocked rows
        assert 'يُحفظ تلقائيا' in page.text
        # Current earning year is not evaluable before its Dec 31.
        current = client.get('/leave/late-year-preservation', params={'year': '2026'})
        assert current.status_code == 200
        assert 'يُقيم حفظ أواخر السنة بعد نهاية سنة الاستحقاق.' in current.text
        assert client.get('/leave/late-year-preservation', params={'year': 'abcd'}).status_code == 400
        assert client.get('/leave/late-year-preservation', params={'year': '1999'}).status_code == 400
    with SessionLocal() as check:
        # Read-only: the display posts nothing.
        assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before
