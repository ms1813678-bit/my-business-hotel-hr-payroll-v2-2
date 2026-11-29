"""Scratch-database acceptance: the termination screen passes the Cairo date as release_evaluated_on (frozen clock). Run by test_leave_termination_release_date through a throwaway database, because it commits."""
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import leave_termination_routes, main
from app.db import SessionLocal
from app.models import AdminAccount, EmployeeServicePeriod
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Termination-Only-1500!'
FROZEN = date(2031, 2, 3)


def test_release_evaluated_on_is_cairo_today(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    period = db.scalar(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee.id))
    period.end_date = date(2025, 12, 31)
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username, selection_id = actor.username, args['selection_id']
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    monkeypatch.setattr(leave_termination_routes, 'today_cairo', lambda: FROZEN)
    seen = []
    real = leave_termination_routes.read_termination_evidence

    def spy(*a, **k):
        seen.append(k['release_evaluated_on'])
        return real(*a, **k)

    monkeypatch.setattr(leave_termination_routes, 'read_termination_evidence', spy)
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.get(f'/leave/termination-evidence/{selection_id}', params={'end_work_date': '2025-12-31'})
        assert page.status_code == 200, page.text[:250]
    assert seen == [FROZEN]
