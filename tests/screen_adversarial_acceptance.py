"""Adversarial HTTP coverage for the item-2 leave screens added after 530f0ed:
exact adjustment (leave_exact_adjustment_routes) and carry grant
(leave_carry_grant_routes). COMMITTING tests: run via
tests/test_leave_screens_adversarial_pg.py, which gives this file its own
throwaway migrated database (same pattern as test_leave_carry_grant_http_pg.py).

Gaps beyond the happy-path acceptance tests, each bound to the layer that must
refuse (spies prove the refusal happens before the next layer):
- duplicated form fields on review and confirm
- malformed scalar values (non-numeric ids/days, invalid calendar dates,
  zero delta, year > 9999) and a reversed carry window
- declined confirmation (human_confirmed='no')
- oversize proof refused BEFORE itsdangerous parsing (loads spy)
- proof replayed against another employee (kernel spy proves no kernel call)
- proof replayed against another selection (SessionLocal spy proves no DB work)
- cross-screen proof replay (wrong signer salt; loads spy proves BadSignature)
- same proof from a second HR session (identity binding)
Each test ends by confirming the untouched original proof still saves exactly
once, proving every refusal wrote nothing. Synthetic data only.
"""
import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

import itsdangerous
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import app.leave_carry_grant_routes as carry_routes
import app.leave_exact_adjustment_routes as adj_routes
from app import main
from app.config import settings
from app.db import SessionLocal
from app.models import (
    AdminAccount,
    AdminSession,
    Department,
    Employee,
    LeaveBalanceTransaction,
    LeaveCarryAllocation,
    LeaveType,
)
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_shift_day_http import token
from app.open_month import today_cairo

PASSWORD = 'Synthetic-ScreenAdv-1500!'
FORM = {'content-type': 'application/x-www-form-urlencoded'}


def _silence_login_alerts(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)


def _login(client, username):
    page = client.get('/login')
    assert client.post('/login', data=dict(csrf_token=token(page), username=username,
                       password=PASSWORD), follow_redirects=False).status_code == 303


def _proof(page):
    match = re.search(r'name="proof" value="([^"]+)"', page.text)
    assert match, 'proof field missing from review page'
    return match.group(1)


def _post_raw_form(client, url, fields):
    """POST a form with a deliberately duplicated field (httpx data=dict cannot)."""
    return client.post(url, content=urlencode(fields), headers=FORM)


class _spy:
    """Record calls to a wrapped callable; optionally block the real call."""

    def __init__(self, real, block=False):
        self.real, self.block, self.calls, self.raised = real, block, [], []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.block:
            raise RuntimeError('layer under test was reached')
        try:
            return self.real(*args, **kwargs)
        except Exception as exc:
            self.raised.append(exc)
            raise


def _seed_adjustment():
    with SessionLocal() as db:
        admin = AdminAccount(username='synthetic-adv2-hr', password_hash=hash_password(PASSWORD),
                             role='system_admin', active=True)
        db.add(admin)
        db.flush()
        db.add(AdminSession(id='synthetic-adv2-session', admin_account_id=admin.id))
        db.add(AdminAccount(username='synthetic-adv2-hr2',
                            password_hash=hash_password(PASSWORD), role='system_admin', active=True))
        department = Department(name='Synthetic screen adversarial department', active=True)
        db.add(department)
        db.flush()
        first = Employee(code='SYN-ADV2-A', full_name='Synthetic A', department_id=department.id,
                         position='Synthetic', hire_date=date(2025, 1, 1), status='active',
                         basic_salary=Decimal(3000), daily_hours=Decimal(8))
        second = Employee(code='SYN-ADV2-B', full_name='Synthetic B', department_id=department.id,
                          position='Synthetic', hire_date=date(2025, 1, 1), status='active',
                          basic_salary=Decimal(3000), daily_hours=Decimal(8))
        db.add_all([first, second])
        db.flush()
        kind = LeaveType(code='synthetic_adv2_type', name_ar='مخصص', name_en='Synthetic adv type',
                         tracks_balance=True, active=True)
        db.add(kind)
        db.flush()
        from app.leave_workflow import add_balance_entry
        add_balance_entry(db, employee_id=first.id, leave_type=kind, transaction_type='opening',
                          days_delta=Decimal(5), reason='Synthetic screen opening', actor=admin.username)
        db.commit()
        return first.id, second.id, kind.id


def test_adjustment_screen_rejects_malformed_and_replayed_evidence(monkeypatch):
    _silence_login_alerts(monkeypatch)
    employee_id, other_employee_id, type_id = _seed_adjustment()
    url = f'/leave/adjustment/{employee_id}'
    with TestClient(main.app) as client:
        _login(client, 'synthetic-adv2-hr')
        # GET on a missing employee refuses cleanly, not a 500.
        assert client.get('/leave/adjustment/99999999').status_code == 400
        page = client.get(url)
        assert page.status_code == 200
        good = dict(leave_type_id=str(type_id), days_delta='-2.5', earning_year='2026',
                    released_on='2026-12-01', operation_key='adj-synthetic-adv2-0001',
                    reason='Synthetic adversarial adjustment')
        # duplicated form field (multiplicity) refuses
        multi = [('csrf_token', token(page))] + list(good.items()) + [('leave_type_id', str(type_id))]
        assert _post_raw_form(client, url + '/review', multi).status_code == 400
        # malformed scalar values refuse
        for change in (dict(leave_type_id='abc'), dict(days_delta='abc'), dict(days_delta='1/2'),
                       dict(earning_year='year'), dict(earning_year='10000'),
                       dict(released_on='01-12-2026'), dict(released_on='2026-02-30'),
                       dict(days_delta='0'), dict(days_delta='0.00')):
            data = dict(good, csrf_token=token(client.get(url)), **change)
            assert client.post(url + '/review', data=data).status_code == 400, change
        # a valid review still succeeds after the refusals
        data = dict(good, csrf_token=token(client.get(url)))
        reviewed = client.post(url + '/review', data=data)
        assert reviewed.status_code == 200 and 'id="adjustment-review"' in reviewed.text
        proof = _proof(reviewed)
        # declined confirmation refuses
        assert client.post(url + '/confirm', data=dict(csrf_token=token(reviewed), proof=proof,
                           human_confirmed='no')).status_code == 400
        # oversize proof refuses BEFORE itsdangerous parsing (the 12000 cap is the layer)
        loads_spy = _spy(itsdangerous.URLSafeTimedSerializer.loads)
        monkeypatch.setattr(itsdangerous.URLSafeTimedSerializer, 'loads',
                            lambda self, *a, **k: loads_spy(self, *a, **k))
        assert client.post(url + '/confirm', data=dict(csrf_token=token(reviewed), proof='x' * 12001,
                           human_confirmed='yes')).status_code == 400
        monkeypatch.undo()
        assert loads_spy.calls == [], 'oversize proof reached the signer'
        # proof replayed against another employee refuses BEFORE the kernel
        kernel_spy = _spy(adj_routes.apply_reviewed_exact_adjustment, block=True)
        monkeypatch.setattr(adj_routes, 'apply_reviewed_exact_adjustment', kernel_spy)
        other_url = f'/leave/adjustment/{other_employee_id}'
        assert client.post(other_url + '/confirm', data=dict(
            csrf_token=token(client.get(other_url)), proof=proof, human_confirmed='yes')).status_code == 400
        monkeypatch.undo()
        assert kernel_spy.calls == [], 'cross-employee proof reached the adjustment kernel'
        # duplicated confirm field refuses
        dup = [('csrf_token', token(reviewed)), ('proof', proof), ('proof', proof),
               ('human_confirmed', 'yes')]
        assert _post_raw_form(client, url + '/confirm', dup).status_code == 400
        # the same proof from a second HR session (different identity) refuses
        with TestClient(main.app) as other:
            _login(other, 'synthetic-adv2-hr2')
            assert other.post(url + '/confirm', data=dict(
                csrf_token=token(other.get(url)), proof=proof, human_confirmed='yes')).status_code == 400
        # the untouched original confirmation still saves exactly once
        saved = client.post(url + '/confirm', data=dict(csrf_token=token(reviewed), proof=proof,
                            human_confirmed='yes'))
        assert saved.status_code == 200 and 'id="adjustment-saved"' in saved.text
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)
                .where(LeaveBalanceTransaction.transaction_type == 'adjustment')) == 1


def test_carry_grant_screen_rejects_malformed_and_replayed_evidence(prior_year, monkeypatch):  # noqa: F811
    _silence_login_alerts(monkeypatch)
    db, employee, kinds, args = prior_year
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.add(AdminAccount(username='synthetic-adv2-carry2',
                        password_hash=hash_password(PASSWORD), role='system_admin', active=True))
    db.flush()
    username = actor.username
    selection_id = args['selection_id']
    weekly_id = kinds['W']
    db.commit()
    root = '/leave/carry-grant/' + selection_id
    with TestClient(main.app) as client:
        _login(client, username)
        # non-canonical and unknown selection ids refuse cleanly
        assert client.get('/leave/carry-grant/not-hex').status_code == 400
        assert client.get('/leave/carry-grant/' + 'b' * 64).status_code == 400
        page = client.get(root)
        assert page.status_code == 200
        good = dict(leave_type_id=str(weekly_id), available_from=today_cairo().isoformat(),
                    available_through='2027-05-31', reason='Synthetic adversarial carry window')
        # duplicated form field refuses
        multi = ([('csrf_token', token(page))] + list(good.items())
                 + [('available_from', today_cairo().isoformat())])
        assert _post_raw_form(client, root + '/review', multi).status_code == 400
        # malformed dates and a reversed window refuse
        for change in (dict(leave_type_id='abc'), dict(available_from='not-a-date'),
                       dict(available_from='2027-02-30'),
                       dict(available_from='2027-06-01', available_through='2027-05-31')):
            data = dict(good, csrf_token=token(client.get(root)), **change)
            assert client.post(root + '/review', data=data).status_code == 400, change
        data = dict(good, csrf_token=token(client.get(root)))
        reviewed = client.post(root + '/review', data=data)
        assert reviewed.status_code == 200 and 'id="carry-review"' in reviewed.text
        proof = _proof(reviewed)
        # declined confirmation and oversize proof (pre-parse cap) refuse
        assert client.post(root + '/confirm', data=dict(csrf_token=token(reviewed), proof=proof,
                           human_confirmed='no')).status_code == 400
        loads_spy = _spy(itsdangerous.URLSafeTimedSerializer.loads)
        monkeypatch.setattr(itsdangerous.URLSafeTimedSerializer, 'loads',
                            lambda self, *a, **k: loads_spy(self, *a, **k))
        assert client.post(root + '/confirm', data=dict(csrf_token=token(reviewed), proof='x' * 12001,
                           human_confirmed='yes')).status_code == 400
        monkeypatch.undo()
        assert loads_spy.calls == [], 'oversize proof reached the signer'
        # proof replayed against a different (well-formed, unknown) selection refuses
        # BEFORE any database work: the selection binding is the refusing layer.
        session_spy = _spy(carry_routes.SessionLocal)
        monkeypatch.setattr(carry_routes, 'SessionLocal', session_spy)
        assert client.post('/leave/carry-grant/' + 'c' * 64 + '/confirm', data=dict(
            csrf_token=token(reviewed), proof=proof, human_confirmed='yes')).status_code == 400
        monkeypatch.undo()
        assert session_spy.calls == [], 'cross-selection proof reached the database layer'
        # a carry-shaped token signed with the ADJUSTMENT salt refuses at signature
        # parsing (BadSignature), even with a valid selection id in the path
        wrong_salt = itsdangerous.URLSafeTimedSerializer(settings.session_secret,
                                                         salt='exact-adjustment-v1')
        foreign = wrong_salt.dumps(dict(selection_id=selection_id, values=dict(good),
                                        reviewed_on=today_cairo().isoformat(), digest='0' * 64,
                                        operation_id='1' * 64, identity={}))
        loads_spy = _spy(itsdangerous.URLSafeTimedSerializer.loads)
        monkeypatch.setattr(itsdangerous.URLSafeTimedSerializer, 'loads',
                            lambda self, *a, **k: loads_spy(self, *a, **k))
        assert client.post(root + '/confirm', data=dict(csrf_token=token(reviewed), proof=foreign,
                           human_confirmed='yes')).status_code == 400
        monkeypatch.undo()
        assert len(loads_spy.raised) == 1 and isinstance(loads_spy.raised[0],
                                                         itsdangerous.BadSignature)
        # conversely the real carry proof cannot open the adjustment screen
        kernel_spy = _spy(adj_routes.apply_reviewed_exact_adjustment, block=True)
        monkeypatch.setattr(adj_routes, 'apply_reviewed_exact_adjustment', kernel_spy)
        assert client.post(f'/leave/adjustment/{employee.id}/confirm', data=dict(
            csrf_token=token(reviewed), proof=proof, human_confirmed='yes')).status_code == 400
        monkeypatch.undo()
        assert kernel_spy.calls == [], 'carry proof reached the adjustment kernel'
        # the same proof from a second HR session (different identity) refuses
        with TestClient(main.app) as other:
            _login(other, 'synthetic-adv2-carry2')
            assert other.post(root + '/confirm', data=dict(
                csrf_token=token(other.get(root)), proof=proof, human_confirmed='yes')).status_code == 400
        # the untouched original confirmation still saves exactly one allocation
        saved = client.post(root + '/confirm', data=dict(csrf_token=token(reviewed), proof=proof,
                            human_confirmed='yes'))
        assert saved.status_code == 200 and 'id="carry-saved"' in saved.text, saved.text[:250]
        with SessionLocal() as check:
            assert check.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 1
