"""Actual HTTP reversal of a recorded cash-out: real auth, real CSRF, no guard monkeypatch.

The receipt is recorded through the real review/confirm routes first, then reversed through the cancel route, so the
screen HR actually uses is what is tested (Main, 10 Dec 2026). Synthetic data only.
"""
import re
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.db import SessionLocal
from app.leave_workflow import leave_balance
from app.models import AuditLog, LeaveCashOut
from tests.cash_out_http_acceptance import PASSWORD, csrf, login, seed


def test_real_http_cash_out_reversal_roles_reason_and_days_back(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    employee_id, type_id, item_id = seed()
    assert not main.app.dependency_overrides
    url = f'/leave/cash-out/{employee_id}'
    with TestClient(main.app) as client:
        login(client, 'synthetic-cashout-hr')
        page = client.get(url)
        reviewed = client.post(url + '/review', data=dict(
            csrf_token=csrf(page), leave_type_id=str(type_id), payroll_item_id=str(item_id),
            days='2', evaluated_on='2026-04-02', reason='Synthetic explicit cash-out review'))
        proof = re.search(r'name="proof" value="([^"]+)"', reviewed.text).group(1)
        saved = client.post(url + '/confirm', data=dict(csrf_token=csrf(reviewed), proof=proof, human_confirmed='yes'))
        assert saved.status_code == 200
        # Everything the flow needs comes off the screens, so no session of ours sits between the requests: a prepared
        # transaction left open would hold the write gate and turn the next write into a busy answer.
        page = client.get(url)
        assert 'id="cash-out-receipts"' in page.text, "the screen must show the recorded receipt and the reversal box"
        receipt_id = re.search(r'/receipts/([0-9a-f]{64})/cancel', page.text).group(1)
        cancel_url = url + f'/receipts/{receipt_id}/cancel'
        with SessionLocal() as db:
            assert leave_balance(db, employee_id, type_id) == Decimal(3)

        # A blank reason is refused before anything is written.
        client.cookies.clear()
        login(client, 'synthetic-cashout-hr')
        page = client.get(url)
        blank = client.post(cancel_url, data={'csrf_token': csrf(page), 'reason': '   '})
        assert blank.status_code == 400
        with SessionLocal() as db:
            assert db.get(LeaveCashOut, receipt_id).cancelled_at is None

        done = client.post(cancel_url, data={'csrf_token': csrf(page), 'reason': 'الإيصال اتحسب غلط'})

        assert done.status_code == 200 and 'id="cash-out-cancelled"' in done.text, done.text[:600]
        with SessionLocal() as db:
            receipt = db.get(LeaveCashOut, receipt_id, populate_existing=True)
            assert receipt.cancelled_at is not None and receipt.cancellation_reason == 'الإيصال اتحسب غلط'
            assert leave_balance(db, employee_id, type_id) == Decimal(5), "the days are back"
            notes = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_cash_out_cancelled')).all()
            assert len(notes) == 1 and notes[0].reason == 'الإيصال اتحسب غلط'

        # Nobody signed in, and a role that cannot write: both refused.
        with TestClient(main.app) as anonymous:
            assert anonymous.post(cancel_url, data={'csrf_token': 'x', 'reason': 'x'}).status_code in (401, 403)
        client.cookies.clear()
        login(client, 'synthetic-cashout-assistant_manager')
        # The assistant cannot open this screen either, so the token comes from a page it can see: what is under test
        # is the route's own authorisation, not the page's.
        refused = client.post(cancel_url, data={'csrf_token': csrf(client.get('/login')), 'reason': 'محاولة'})
        assert refused.status_code == 403
