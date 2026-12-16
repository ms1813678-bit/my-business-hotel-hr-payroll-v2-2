"""Real HTTP, real auth, real PostgreSQL: the insurance years screen (option 1). The router is mounted at test time with
the same call the assembler adds to main.py. Synthetic data only."""
import re
from datetime import date
from decimal import Decimal

import pytest
from insurance_pg_helpers import insurance_leak_cleanup  # noqa: F401
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.config import settings
from app.db import SessionLocal
from app.insurance_years_routes import insurance_years_router
from app.models import AdminAccount, AuditLog, Department, Employee, EmployeeInsuranceEntry
from app.security import hash_password

PASSWORD = 'Synthetic-Insurance-Only-77!'


pytestmark = pytest.mark.usefixtures('insurance_leak_cleanup')


@pytest.fixture(scope='module', autouse=True)
def mounted():
    if not any(getattr(r, 'path', '') == '/leave/insurance-years' for r in main.app.routes):
        main.app.include_router(insurance_years_router(main.templates))


@pytest.fixture(scope='module', autouse=True)
def login_route_reads_this_database():
    """The login route and this file must read the same database, whoever ran before them in the same process.

    The 401 of 10 Dec 2026 came back with the account row present, the password verifying and the flag off, and with
    `main.SessionLocal` bound to an in-memory SQLite database while this file's `app.db.SessionLocal` was the real one.
    Some earlier file in the same pytest process replaced `main.SessionLocal` and did not put it back, so the route
    looked up the account in a database that has no accounts. Restoring the binding here makes the file independent of
    that, and the module-level note records what it had to correct, so the leak is named instead of silently absorbed.
    """
    import app.db as appdb

    if main.SessionLocal is not appdb.SessionLocal:
        leaked = _bind_name(main.SessionLocal)
        main.SessionLocal = appdb.SessionLocal
        print(f"main.SessionLocal was left pointing at {leaked!r} by an earlier file; the login route was rebound "
              f"to {_bind_name(appdb.SessionLocal)!r} for this module")
    yield


def csrf(response):
    m = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert m, 'CSRF field missing'
    return m.group(1)


def _bind_name(factory):
    """The database a session factory points at, by name only.

    A name, not a dump: this exists to say whether the login route and the test are looking at the same database at
    all, which is the one thing the row-and-password answer could not settle (10 Dec 2026).
    """
    try:
        bind = factory.kw.get("bind") if getattr(factory, "kw", None) else getattr(factory, "bind", None)
        url = bind.engine.url if hasattr(bind, "engine") else bind.url
        return url.database
    except Exception:  # noqa: BLE001 - a diagnosis must never be what fails the test
        return "unknown"


def _login_diagnosis(username):
    """Why a sign-in could answer 401: the row, its flag, the passphrase requirement, and the two databases.

    The 401 of 10 Dec 2026 came with the row present and the password verifying, so the row was not the answer. The
    two binds are: the route reads `main.SessionLocal` and the test reads `app.db.SessionLocal`, and a file that
    replaces one of them and not the other makes the same login succeed and fail in the same run.
    """
    from sqlalchemy import text
    from app.models import AdminAccount
    from app.security import verify_password
    with SessionLocal() as db:
        rows = db.scalars(select(AdminAccount).where(AdminAccount.username == username)).all()
        flag = db.execute(text("SELECT value FROM system_settings WHERE key = 'post_restore_passphrase_required'")).scalar()
        return dict(rows=[(r.username, r.active) for r in rows],
                    password_ok=bool(rows) and verify_password(PASSWORD, rows[0].password_hash),
                    passphrase_flag=flag,
                    route_bind=_bind_name(main.SessionLocal), test_bind=_bind_name(SessionLocal))


def login(client, username):
    response = client.post('/login', data=dict(csrf_token=csrf(client.get('/login')), username=username, password=PASSWORD),
                           follow_redirects=False)
    # The body and the state behind it, so a red run on another runner says why instead of only 401.
    assert response.status_code == 303, f'{response.status_code} {_login_diagnosis(username)} {response.text[:400]}'


def seed(tag):
    with SessionLocal() as db:
        for role in ('system_admin', 'assistant_manager', 'finance'):
            db.add(AdminAccount(username=f'syn-ins-{role}-{tag}', password_hash=hash_password(PASSWORD), role=role, active=True))
        d = Department(name='syn-ins-' + tag, active=True)
        db.add(d); db.flush()
        e = Employee(code='SYN-INS-' + tag, full_name='Synthetic ins ' + tag, department_id=d.id, position='Synthetic',
                     hire_date=date(2024, 3, 15), status='active', basic_salary=Decimal(3000), daily_hours=Decimal(8),
                     nationality='Synthetic', prior_insurance_years=Decimal(5), insurance_years_entered_on=date(2025, 1, 1),
                     birth_date=date(1990, 5, 1))
        db.add(e); db.commit()
        return e.id, e.code


def test_screen_roles_review_save_and_secondary(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    tag = 'a1'
    eid, code = seed(tag)
    url = '/leave/insurance-years'
    with TestClient(main.app) as anon:
        assert anon.get(url).status_code in (401, 403)
        assert anon.post(f'{url}/{eid}/save', data={}).status_code in (401, 403)
    # finance: reads (sees the birth date) and, with decision 25 (finance writes like HR), gets the edit link too
    with TestClient(main.app) as fin:
        login(fin, f'syn-ins-finance-{tag}')
        page = fin.get(url)
        assert page.status_code == 200 and code in page.text and '01/05/1990' in page.text
        assert f'{url}/{eid}' in page.text
        assert page.headers['cache-control'] == 'no-store'
        assert fin.get(f'{url}/{eid}').status_code == 200
        assert fin.post(f'{url}/{eid}/review', data=dict(csrf_token='x')).status_code == 403   # CSRF still required
    # assistant: types, reviews, saves
    with TestClient(main.app) as asst:
        login(asst, f'syn-ins-assistant_manager-{tag}')
        page = asst.get(url)
        assert f'{url}/{eid}' in page.text and '01/05/1990' in page.text
        form = asst.get(f'{url}/{eid}')
        assert form.status_code == 200 and 'insurance-edit' in form.text
        token = csrf(form)
        fields = dict(csrf_token=token, years='9', entered_on='2026-11-20', birth_date='1990-05-01', reason='Synthetic fix',
                      human_confirmed='no')
        assert asst.post(f'{url}/{eid}/review', data={k: v for k, v in fields.items() if k != 'csrf_token'}).status_code == 403
        review = asst.post(f'{url}/{eid}/review', data=fields)
        assert review.status_code == 200 and 'insurance-preview' in review.text and '20/11/2026' in review.text
        with SessionLocal() as db:   # review writes nothing
            assert db.scalars(select(EmployeeInsuranceEntry).where(EmployeeInsuranceEntry.employee_id == eid)).all() == []
        no_confirm = asst.post(f'{url}/{eid}/save', data={**fields, 'csrf_token': csrf(review)})
        assert no_confirm.status_code == 400
        bad = asst.post(f'{url}/{eid}/save', data={**fields, 'csrf_token': csrf(review), 'human_confirmed': 'yes', 'reason': ' '})
        assert bad.status_code == 400
        monkeypatch.setattr(settings, 'sync_enabled', True)
        monkeypatch.setattr(settings, 'sync_device_role', 'secondary')
        sec = asst.post(f'{url}/{eid}/save', data={**fields, 'csrf_token': csrf(review), 'human_confirmed': 'yes'})
        assert sec.status_code == 400 and 'الجهاز الرئيسي' in sec.text
        listing = asst.get(url)
        assert 'insurance-unavailable' in listing.text and code not in listing.text   # no numbers on a secondary
        monkeypatch.setattr(settings, 'sync_device_role', 'main')
        monkeypatch.setattr(settings, 'sync_enabled', False)
        done = asst.post(f'{url}/{eid}/save', data={**fields, 'csrf_token': csrf(review), 'human_confirmed': 'yes'})
        assert done.status_code == 200 and 'insurance-saved' in done.text and '2024-03' in done.text
    with SessionLocal() as db:
        e = db.get(Employee, eid)
        assert (e.prior_insurance_years, e.insurance_years_entered_on) == (Decimal('9.0000'), date(2026, 11, 20))
        rows = db.scalars(select(EmployeeInsuranceEntry).where(EmployeeInsuranceEntry.employee_id == eid).order_by(EmployeeInsuranceEntry.id)).all()
        assert [r.kind for r in rows] == ['baseline', 'entry'] and rows[1].reason == 'Synthetic fix'
        assert db.scalars(select(AuditLog).where(AuditLog.entity_id == str(eid), AuditLog.action == 'insurance_entry_recorded')).one().actor.endswith(tag)

def test_a_review_refuses_an_entry_date_before_the_birth_date(monkeypatch):
    """The preview accepted the pair the save refused, so HR filled the form twice and no field was named
    (review I2, 16 Dec 2026). Both screens now say the same sentence and nothing is written."""
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    tag = 'i2'
    eid, _code = seed(tag)
    url = '/leave/insurance-years'
    with TestClient(main.app) as asst:
        login(asst, f'syn-ins-assistant_manager-{tag}')
        token = csrf(asst.get(f'{url}/{eid}'))
        fields = dict(csrf_token=token, years='9', entered_on='1989-01-01', birth_date='1990-05-01',
                      reason='Synthetic entry before birth', human_confirmed='no')
        review = asst.post(f'{url}/{eid}/review', data=fields)
        assert review.status_code == 400, review.text[:400]
        assert 'تاريخ الإدخال لا يسبق تاريخ الميلاد' in review.text, review.text[:400]
        saved = asst.post(f'{url}/{eid}/save', data={**fields, 'human_confirmed': 'yes'})
        assert saved.status_code == 400 and 'تاريخ الإدخال لا يسبق تاريخ الميلاد' in saved.text, saved.text[:400]
    with SessionLocal() as db:
        assert db.scalars(select(EmployeeInsuranceEntry)
                          .where(EmployeeInsuranceEntry.employee_id == eid)).all() == []
