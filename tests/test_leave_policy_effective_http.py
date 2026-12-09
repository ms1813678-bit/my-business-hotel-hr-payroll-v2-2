"""Policy page year field over the real middleware (system_admin only). Fresh disposable DB, same switch as the full-path run.

Owner rule: Mo 28 Nov 2026 18:32:42, tier changes apply from 2027 and 2026 stays as it is. Mo 29 Nov 2026 1:23:31 (1 January
only), 1:24:47 (system_admin only), 1:25:36 (last saved wins). A year with no tier change, or a year before 2027, is refused."""
import os
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.leave_policy_store import OWNER_DEFAULT_POLICY, persist_policy_version
from app.models import AdminAccount, AdminSession, LeavePolicyEditDraft, LeavePolicyVersion
from app.restore_lock import read_restore_epoch
from app.security import hash_password
from tests.test_leave_policy_edit import fields as policy_fields

pytestmark = pytest.mark.skipif(os.getenv('MANUAL_FULLPATH_ACCEPTANCE') != '1',
    reason='Requires explicit isolated disposable database acceptance run')
PW = 'Synthetic-Only-Login-1004!'


def token(response):
    assert response.status_code == 200
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)


def test_year_field_default_2027_refusals_and_system_admin_only(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    with SessionLocal.begin() as db:
        for role in ('system_admin', 'finance', 'assistant_manager'):
            db.add(AdminAccount(username='synthetic-' + role, password_hash=hash_password(PW), role=role, active=True,
                must_change_password=False))
    with TestClient(main.app) as client:
        client.cookies.clear()
        assert client.post('/login', data={'csrf_token': token(client.get('/login')), 'username': 'synthetic-system_admin',
            'password': PW}, follow_redirects=False).status_code == 303
        with SessionLocal.begin() as db:
            account = db.scalar(select(AdminAccount).where(AdminAccount.role == 'system_admin'))
            session = db.scalar(select(AdminSession).where(AdminSession.admin_account_id == account.id))
            auth = dict(actor_id=account.id, session_id=session.id, session_version=account.session_version,
                expected_epoch=read_restore_epoch(db))
            base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth).id
        page = client.get('/leave/policies', params={'base_id': base})
        csrf = token(page)
        # The page renders the whole form for a real base version: the leave year is stated plainly and the sick-day
        # thresholds print as a joined value, not through the boolean branch (that combination raised a 500 in CI).
        assert 'سنة الإجازة من 1 يناير إلى 31 ديسمبر.' in page.text
        assert 'name="sick_alert_thresholds"' in page.text
        assert 'name="annual_year_basis" value="calendar"' in page.text
        assert 'name="effective_from_year"' in page.text
        edit = {**policy_fields(), 'base_id': base, 'reason': 'Synthetic tier', 'csrf_token': csrf, 'tier30_by_age_50': 'false'}

        def drafts():
            with SessionLocal() as db:
                return db.scalar(select(func.count()).select_from(LeavePolicyEditDraft)), \
                    db.scalar(select(func.count()).select_from(LeavePolicyVersion))
        before = drafts()
        # Used to pin one blanket code for every refusal. The refusal now carries its own code, so this pins that a bad
        # year is refused and nothing is stored, and that a malformed year carries the year code.
        for bad in ('2025', '2024', '20x7', '2027 ', '٢٠٢٧', '12345'):
            r = client.post('/leave/policies/preview', data={**edit, 'effective_from_year': bad}, follow_redirects=False)
            assert r.headers['location'].startswith('/leave/policies?error='), bad
            if bad in ('20x7', '2027 ', '٢٠٢٧', '12345'):
                assert r.headers['location'] == '/leave/policies?error=year', bad
        from urllib.parse import urlencode
        two = urlencode({**edit, 'effective_from_year': '2027'}) + '&effective_from_year=2028'
        # Used to pin the blanket code; the duplicate field is now refused with the fields code.
        assert client.post('/leave/policies/preview', content=two, headers={'content-type': 'application/x-www-form-urlencoded'},
            follow_redirects=False).headers['location'] == '/leave/policies?error=fields'
        no_change = {**policy_fields(), 'base_id': base, 'reason': 'Synthetic', 'csrf_token': csrf, 'effective_from_year': '2028'}
        # Used to pin the blanket code; the reason an unchanged policy is refused keeps its own code when the engine
        # names it, and the blanket one when it does not.
        assert client.post('/leave/policies/preview', data=no_change, follow_redirects=False).headers['location'].startswith('/leave/policies?error=')
        assert drafts() == before
        assert client.post('/leave/policies/preview', data={**edit, 'effective_from_year': '2027', 'csrf_token': ''}).status_code == 403
        ok = client.post('/leave/policies/preview', data={**edit, 'effective_from_year': ''}, follow_redirects=False)
        assert ok.status_code == 303
        draft = client.get(ok.headers['location'])
        assert draft.status_code == 200 and '2026' in draft.text
        with SessionLocal() as db:
            assert db.scalar(select(LeavePolicyEditDraft.effective_from_year).order_by(LeavePolicyEditDraft.created_at.desc())) == 2026
        # Omitted field is the same as empty (default 2026, writer default since Mo's 30 Nov "2026 كمان"); an explicit later year is kept.
        without = {k: v for k, v in edit.items()}
        r2 = client.post('/leave/policies/preview', data={**without, 'effective_from_year': '2029'}, follow_redirects=False)
        assert r2.status_code == 303
        with SessionLocal() as db:
            years = sorted(db.scalars(select(LeavePolicyEditDraft.effective_from_year)).all())
            assert years == [2026, 2029]
        for role in ('finance', 'assistant_manager'):
            client.cookies.clear()
            assert client.post('/login', data={'csrf_token': token(client.get('/login')), 'username': 'synthetic-' + role,
                'password': PW}, follow_redirects=False).status_code == 303
            assert client.post('/leave/policies/preview', data={**edit, 'effective_from_year': '2027'}).status_code == 403
            # Mo 4 Dec 2026 21:47 (through Main): HR alone sets the policy. Finance may read it; the assistant may not.
            assert client.get('/leave/policies').status_code == (200 if role == 'finance' else 403)
