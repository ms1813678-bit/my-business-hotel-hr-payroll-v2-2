"""Actual normal database HTTP carry grant, authenticated HR, CSRF, real store.

Uses the real completed-year fixture chain (prior_year), then drives the real
routes. Synthetic data only.
"""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import LeaveCarryAllocation
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token
from app.open_month import today_cairo

PASSWORD = 'Synthetic-Carry-Only-1500!'


def test_real_carry_grant_http_review_confirm_and_retry(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    actor = db.get(__import__('app.models', fromlist=['AdminAccount']).AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    selection_id = args['selection_id']
    weekly_id = kinds['W']
    annual_id = kinds['A']
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    root = '/leave/carry-grant/' + selection_id
    with TestClient(main.app) as client:
        assert client.get(root).status_code in (401, 403)
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.get(root)
        assert page.status_code == 200 and page.headers['cache-control'] == 'no-store'
        data = dict(csrf_token=token(page), leave_type_id=str(weekly_id),
                    available_from=today_cairo().isoformat(), available_through='2027-05-31',
                    reason='Synthetic explicit carry window')
        assert client.post(root + '/review', data={k: v for k, v in data.items() if k != 'csrf_token'}).status_code == 403
        assert client.post(root + '/review', data=data | {'extra': '1'}).status_code == 400
        reviewed = client.post(root + '/review', data=data)
        assert reviewed.status_code == 200, reviewed.text[:250]
        assert 'id="carry-review"' in reviewed.text and '5.29' in reviewed.text  # 37/7 rounded once
        proof = re.search(r'name="proof" value="([^"]+)"', reviewed.text).group(1)
        confirm = dict(csrf_token=token(reviewed), proof=proof, human_confirmed='yes')
        assert client.post(root + '/confirm', data=confirm | {'proof': proof + 'x'}).status_code == 400
        assert client.post(root + '/confirm', data={k: v for k, v in confirm.items() if k != 'human_confirmed'}).status_code == 400
        saved = client.post(root + '/confirm', data=confirm)
        assert saved.status_code == 200 and 'id="carry-saved"' in saved.text, saved.text[:250]
        # Exact retry with the same proof: 200, still exactly one receipt.
        assert client.post(root + '/confirm', data=confirm).status_code == 200
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 1
        # Positive annual is refused by the store and surfaces as a clean 400.
        annual = client.post(root + '/review', data=data | {'csrf_token': token(client.get(root)),
                             'leave_type_id': str(annual_id)})
        assert annual.status_code == 400
