"""Actual normal database HTTP termination evidence display: read-only, no posting."""
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import EmployeeServicePeriod, LeaveBalanceTransaction
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Termination-Only-1500!'


def test_real_termination_evidence_http_readonly(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    # Record the final service end so termination evidence can reconcile it.
    period = db.scalar(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee.id))
    period.end_date = date(2025, 12, 31)
    actor = db.get(__import__('app.models', fromlist=['AdminAccount']).AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    selection_id = args['selection_id']
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    with SessionLocal() as check:
        before = check.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    with TestClient(main.app) as client:
        url = f'/leave/termination-evidence/{selection_id}'
        assert client.get(url).status_code in (401, 403)
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        # Form only, no evidence before the recorded final date is supplied.
        page = client.get(url)
        assert page.status_code == 200 and employee.code in page.text
        assert 'بصمة حزمة الأدلة' not in page.text
        # Computed boundary: hire 2025-11-25 plus six calendar months is
        # 2026-05-25, and the 2025-12-31 service end is before it, so the screen
        # states under six months by itself. No manual choice is offered.
        page = client.get(url, params={'end_work_date': '2025-12-31'})
        assert page.status_code == 200, page.text[:250]
        assert page.headers['cache-control'] == 'no-store'
        assert 'بصمة حزمة الأدلة' in page.text
        assert 'أقل من ستة أشهر' in page.text
        assert 'ستة أشهر أو أكثر' not in page.text
        assert '2026-05-25' in page.text
        assert 'name="under_six"' not in page.text and 'بانتظار قرارك' not in page.text
        # A final date that does not match the recorded service end is flagged.
        mismatch = client.get(url, params={'end_work_date': '2025-12-30'})
        assert mismatch.status_code == 200
        assert 'تاريخ نهاية العمل لا يطابق نهاية آخر فترة خدمة مسجلة' in mismatch.text
        assert 'أيام الخدمة منذ التعيين</td><td><bdi>' in page.text
        # Hire date after the service end: incomplete, never a negative count.
        with SessionLocal() as edit:
            edit.get(type(employee), employee.id).hire_date = date(2026, 2, 1)
            edit.commit()
        bad = client.get(url, params={'end_work_date': '2025-12-31'})
        assert bad.status_code == 200, bad.text[:250]
        assert 'أيام الخدمة منذ التعيين</td><td>غير مكتمل' in bad.text
        assert '<bdi>-' not in bad.text
        assert client.get('/leave/termination-evidence/not-hex').status_code == 400
        assert client.get(url, params={'end_work_date': '31-12-2025'}).status_code == 400
    with SessionLocal() as check:
        # Read-only: the display posts nothing.
        assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before
