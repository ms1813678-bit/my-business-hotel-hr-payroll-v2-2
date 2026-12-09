"""A secondary device shows no month or late-year figure from a visible mirror (real auth, read-only)."""
from datetime import date

from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.models import AdminAccount
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Secondary-Only-1500!'
# The one sentence both preview screens print, taken from the catalog instead of retyped, so the test fails if the
# sentence changes without the screens following it.
from app.refusal_messages import DEVICE_SENTENCES
NOTE = DEVICE_SENTENCES['device_history']


def _login(client, username):
    assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                       password=PASSWORD), follow_redirects=False).status_code == 303


def _setup(prior_year, monkeypatch):  # noqa: F811
    db, employee, kinds, args = prior_year
    # A visible mirror with the evidence a main device would compute a figure from.
    employee.prior_insurance_years = 10
    employee.insurance_years_entered_on = date(2025, 1, 1)
    employee.birth_date = date(1980, 1, 1)
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    username = actor.username
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    return employee, username


def test_month_and_late_year_previews_have_no_figure_on_a_secondary(prior_year, monkeypatch):  # noqa: F811
    employee, username = _setup(prior_year, monkeypatch)
    with TestClient(main.app) as client:
        _login(client, username)
        on_main = client.get('/leave/month-preview', params={'month': '2025-12'})
        assert on_main.status_code == 200 and employee.code in on_main.text and NOTE not in on_main.text
        monkeypatch.setattr(settings, 'sync_enabled', True)
        monkeypatch.setattr(settings, 'sync_device_role', 'secondary')
        page = client.get('/leave/month-preview', params={'month': '2025-12'})
        assert page.status_code == 200 and employee.code in page.text
        assert NOTE in page.text or 'Not available on this device' in page.text
        monkeypatch.setattr(settings, 'sync_device_role', 'main')
        monkeypatch.setattr(settings, 'sync_enabled', False)
        # Sync disabled: a secondary role setting alone does not block (explicit device state only).
        monkeypatch.setattr(settings, 'sync_device_role', 'secondary')
        again = client.get('/leave/month-preview', params={'month': '2025-12'})
        assert NOTE not in again.text
        monkeypatch.setattr(settings, 'sync_device_role', 'main')
        on_main = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert on_main.status_code == 200
        before = on_main.text.count('colspan="6"')
        monkeypatch.setattr(settings, 'sync_enabled', True)
        monkeypatch.setattr(settings, 'sync_device_role', 'secondary')
        page = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert page.status_code == 200
        assert page.text.count('colspan="6"') == before + 1
        assert NOTE in page.text
        assert 'أيام غير محسومة أو أدلة ناقصة' not in page.text.split(employee.code)[1].split('</tr>')[0]
