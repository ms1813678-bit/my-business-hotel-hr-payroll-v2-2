"""Real HTTP: reverse a posted carry and a posted zero from the receipt page (HR manager only, CSRF, one receipt)."""
import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import AdminAccount, LeaveCarryAllocation, LeaveConsumptionReversal, LeaveZeroDecision
from app.open_month import today_cairo
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Reversal-Only-1500!'


def _login(client, username):
    assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                       password=PASSWORD), follow_redirects=False).status_code == 303


def test_reverse_zero_then_carry_through_the_receipt_pages(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    actor = db.get(AdminAccount, args['actor_id']); actor.password_hash = hash_password(PASSWORD)
    username, employee_id, selection_id, wid = actor.username, employee.id, args['selection_id'], kinds['W']
    reviewed_on = args['reviewed_on'].isoformat()
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    zroot, croot = f'/leave/zero-decision/{employee_id}', f'/leave/carry-grant/{selection_id}'
    with TestClient(main.app) as client:
        _login(client, username)
        # ---- zero: save, then reverse from the saved page
        data = dict(csrf_token=token(client.get(zroot)), choice=f'{wid}:2025', reviewed_on=reviewed_on, reason='Synthetic zero')
        reviewed = client.post(zroot + '/review', data=data)
        proof = re.search('name="proof" value="([^"]+)"', reviewed.text).group(1)
        saved = client.post(zroot + '/confirm', data=dict(csrf_token=token(reviewed), proof=proof, human_confirmed='yes'))
        assert saved.status_code == 200 and 'id="zero-reverse-form"' in saved.text
        receipt = re.search('name="receipt_id" value="([0-9a-f]{64})"', saved.text).group(1)
        body = dict(csrf_token=token(saved), receipt_id=receipt, reason='Synthetic reversal', human_confirmed='yes')
        assert client.post(zroot + '/reverse', data={k: v for k, v in body.items() if k != 'csrf_token'}).status_code == 403
        assert client.post(zroot + '/reverse', data={k: v for k, v in body.items() if k != 'human_confirmed'}).status_code == 400
        assert client.post(zroot + '/reverse', data=body | {'extra': 'x'}).status_code == 400
        assert client.post(zroot + '/reverse', data=body | {'reason': ' '}).status_code == 400
        assert client.post(f'/leave/zero-decision/{employee_id + 1}/reverse', data=body).status_code == 400
        done = client.post(zroot + '/reverse', data=body)
        assert done.status_code == 200 and 'id="zero-reversed"' in done.text and done.headers['cache-control'] == 'no-store'
        assert client.post(zroot + '/reverse', data=body).status_code == 200            # exact retry, still one reversal
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveConsumptionReversal)) == 1
            assert check.scalar(select(func.count()).select_from(LeaveZeroDecision)) == 1
        # ---- carry the same year after the reversal, then reverse that too
        cdata = dict(csrf_token=token(client.get(croot)), leave_type_id=str(wid), available_from=today_cairo().isoformat(),
                     available_through='2027-05-31', reason='Synthetic explicit carry window')
        reviewed = client.post(croot + '/review', data=cdata)
        assert reviewed.status_code == 200, reviewed.text[:300]
        proof = re.search(r'name="proof" value="([^"]+)"', reviewed.text).group(1)
        saved = client.post(croot + '/confirm', data=dict(csrf_token=token(reviewed), proof=proof, human_confirmed='yes'))
        assert saved.status_code == 200 and 'id="carry-reverse-form"' in saved.text
        receipt = re.search('name="receipt_id" value="([0-9a-f]{64})"', saved.text).group(1)
        body = dict(csrf_token=token(saved), receipt_id=receipt, reason='Synthetic carry reversal', human_confirmed='yes')
        assert client.post(croot + '/reverse', data=body | {'receipt_id': 'f' * 64}).status_code == 400
        done = client.post(croot + '/reverse', data=body)
        assert done.status_code == 200 and 'id="carry-reversed"' in done.text
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveConsumptionReversal)) == 2
            assert check.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 1

    _finance_and_assistant_get_403_on_both_reverse_routes(db, employee_id, selection_id, monkeypatch)


def _finance_and_assistant_get_403_on_both_reverse_routes(db, employee_id, selection_id, monkeypatch):
    for role in ('finance', 'assistant_manager'):
        db.add(AdminAccount(username='synthetic-rev-' + role, password_hash=hash_password(PASSWORD), role=role,
                            active=True, must_change_password=False))
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    with SessionLocal() as check:
        before = check.scalar(select(func.count()).select_from(LeaveConsumptionReversal))
    paths = [f'/leave/zero-decision/{employee_id}/reverse', f"/leave/carry-grant/{selection_id}/reverse"]
    # item 25: finance writes leave like HR; only the assistant is refused at the role gate
    for role, refused in (('finance', False), ('assistant_manager', True)):
        with TestClient(main.app) as client:
            _login(client, 'synthetic-rev-' + role)
            csrf = token(client.get('/'))
            for path in paths:
                response = client.post(path, data=dict(csrf_token=csrf, receipt_id='0' * 64, reason='Synthetic',
                                                       human_confirmed='yes'))
                assert (response.status_code == 403) == refused, (role, path, response.status_code)
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveConsumptionReversal)) == before
