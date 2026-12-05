"""Real HTTP, real auth, real PostgreSQL: the 2026 tier recalculation review screen (option 2, Mo's choice via Main).
Only the HR manager (system_admin) reaches it. Synthetic data only."""
import re
from datetime import datetime, timezone

import pytest
from insurance_pg_helpers import insurance_leak_cleanup  # noqa: F401
from fastapi.testclient import TestClient

from app import main
from app import leave_tier_recalc_routes as routes
from app.db import SessionLocal
from app.models import AdminAccount
from app.security import hash_password

PASSWORD = 'Synthetic-Recalc-Only-77!'
BATCH = 'a' * 64
pytestmark = pytest.mark.usefixtures('insurance_leak_cleanup')


def csrf(response):
    m = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert m, 'CSRF field missing'
    return m.group(1)


def login(client, username):
    assert client.post('/login', data=dict(csrf_token=csrf(client.get('/login')), username=username, password=PASSWORD),
                       follow_redirects=False).status_code == 303


@pytest.fixture
def accounts(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    with SessionLocal() as db:
        for role in ('system_admin', 'assistant_manager', 'finance'):
            db.add(AdminAccount(username=f'syn-recalc-{role}', password_hash=hash_password(PASSWORD), role=role, active=True))
        db.commit()


def test_only_the_hr_manager_role_reaches_every_route(accounts):
    paths = [('get', '/leave/tier-recalc'), ('post', '/leave/tier-recalc/batches'), ('get', f'/leave/tier-recalc/batches/{BATCH}'),
             ('post', f'/leave/tier-recalc/batches/{BATCH}/decide')]
    with TestClient(main.app) as anon:
        for method, path in paths:
            assert getattr(anon, method)(path).status_code in (401, 403)
    for role in ('assistant_manager', 'finance'):
        with TestClient(main.app) as client:
            login(client, f'syn-recalc-{role}')
            token = csrf(client.get('/leave/insurance-years'))
            for method, path in paths:
                response = client.get(path) if method == 'get' else client.post(path, data=dict(csrf_token=token))
                if role == 'assistant_manager':
                    assert response.status_code == 403, (role, path)
                else:  # decision 25: finance writes like HR, so the role gate lets it through (the route may still refuse the input)
                    assert response.status_code in (200, 303, 400, 404, 422), (role, path)


def test_hr_manager_sees_empty_preview_and_refuses_empty_batch_and_bad_decisions(accounts):
    with TestClient(main.app) as client:
        login(client, 'syn-recalc-system_admin')
        page = client.get('/leave/tier-recalc')
        assert page.status_code == 200 and page.headers['cache-control'] == 'no-store' and 'recalc-counts' in page.text
        assert 'إنشاء دفعة مراجعة' not in page.text                                  # nothing to freeze
        token = csrf(page)
        empty = client.post('/leave/tier-recalc/batches', data=dict(csrf_token=token))
        assert empty.status_code == 400 and 'recalc-error' in empty.text
        assert client.post('/leave/tier-recalc/batches', data=dict(csrf_token=token, extra='x')).status_code == 400
        assert client.post('/leave/tier-recalc/batches', data={}).status_code in (400, 403)
        assert client.get('/leave/tier-recalc/batches/not-a-digest').status_code == 404
        decide = f'/leave/tier-recalc/batches/{BATCH}/decide'
        base = dict(csrf_token=token, employee_id='1', decision='accepted', reason='x', human_confirmed='yes')
        for bad in ({**base, 'human_confirmed': 'no'}, {**base, 'decision': 'maybe'}, {**base, 'employee_id': '0'},
                    {**base, 'extra': 'x'}):
            assert client.post(decide, data=bad).status_code == 400
        assert client.post(decide, data={k: v for k, v in base.items() if k != 'csrf_token'}).status_code in (400, 403)


def _cards():
    def row(month, state, decision=None, reason=None):
        return dict(id=1, employee_id=7, month_start=datetime(2026, month, 1).date(), state=state, old='7/4', new='189/124',
                    delta='-31/124', reason=reason, switch_day=15, tier_from=15, tier_to=21, decision=decision,
                    old_text='1.75', new_text='1.52', delta_text='-0.23', negative=True, month=f'2026-{month:02d}')
    return [dict(employee_id=7, code='SYN-7', name='Synthetic seven', total_text='-0.23', total_negative=True, applicable=True,
                 pending=True, rows=[row(5, 'actionable'), row(6, 'blocked', reason='closed_month')]),
            dict(employee_id=8, code='SYN-8', name='Synthetic eight', total_text='-0.23', total_negative=True, applicable=True,
                 pending=False, rows=[row(5, 'actionable', decision=('accepted', 'stale', 'closed_month'))])]


def test_batch_screen_renders_in_all_three_languages_without_leaks(accounts, monkeypatch):
    monkeypatch.setattr(routes, 'batch_values', lambda batch_id, auth: dict(cards=_cards(), batch_id=BATCH, short_id=BATCH[:12],
        created_at=datetime(2026, 12, 1, 10, 14, tzinfo=timezone.utc), counts={}))
    with TestClient(main.app) as client:
        login(client, 'syn-recalc-system_admin')
        ar = client.get(f'/leave/tier-recalc/batches/{BATCH}')
        assert ar.status_code == 200 and 'مدير الموارد البشرية' in ar.text
        assert ar.text.count('name="decision"') == 2                                 # one accept and one reject, pending card only
        assert f'/leave/tier-recalc/batches/{BATCH}/decide' in ar.text and '+0.' not in ar.text
        # The footer carries the developer credit, whose name alternates between two approved names in every
        # language (app/main.py _CREDIT_NAMES), so the credit element is dropped before the leak check.
        body = re.sub(r'<footer>.*?</footer>', '', ar.text.split('<main')[-1].split('>',1)[-1], flags=re.S)
        assert re.search('[A-Za-z]{4,}', re.sub(r'<script.*?</script>|<[^>]*>|SYN-\d|Synthetic \w+|[a-f0-9]{12}', '', body, flags=re.S)) is None
        for language, role, tier_word in (('en', 'HR Manager', 'Tier changed on day'), ('zh', '人力资源经理', '档次变更日')):
            client.cookies.set('my_hr_language', language)
            page = client.get(f'/leave/tier-recalc/batches/{BATCH}')
            assert role in page.text and tier_word in page.text
            assert not re.search('[\u0600-\u06ff]', page.text.split('<main')[-1]), language


def test_decide_on_an_unknown_batch_is_a_clean_404(accounts):
    with TestClient(main.app) as client:
        login(client, 'syn-recalc-system_admin')
        token = csrf(client.get('/leave/tier-recalc'))
        response = client.post(f'/leave/tier-recalc/batches/{"b" * 64}/decide',
                               data=dict(csrf_token=token, employee_id='1', decision='rejected', reason='x', human_confirmed='yes'))
        assert response.status_code == 404
        assert client.get(f'/leave/tier-recalc/batches/{"b" * 64}').status_code == 404


def test_every_refusal_code_shows_a_message_in_each_language(accounts, monkeypatch):
    codes = ('nothing_to_review', 'nothing_pending', 'batch_integrity', 'batch', 'input', 'identity', 'role', 'transaction', 'year',
             'some_future_code')

    def fake(code):
        def refuse(*a, **k):
            raise routes.RecalcRefused(code)
        return refuse
    with TestClient(main.app) as client:
        login(client, 'syn-recalc-system_admin')
        token = csrf(client.get('/leave/tier-recalc'))
        for language in ('ar', 'en', 'zh'):
            client.cookies.set('my_hr_language', language)
            for code in codes:
                monkeypatch.setattr(routes, 'create_batch', fake(code))
                page = client.post('/leave/tier-recalc/batches', data=dict(csrf_token=token))
                assert page.status_code == 400, code
                m = re.search(r'id="recalc-error"[^>]*><p><span>([^<]+)</span>', page.text)
                assert m and m.group(1).strip(), (language, code)
                if language != 'ar':
                    assert not re.search('[\u0600-\u06ff]', m.group(1)), (language, code)
