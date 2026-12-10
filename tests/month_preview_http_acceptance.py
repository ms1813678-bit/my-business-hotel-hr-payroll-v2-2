"""Actual normal database HTTP month projection: authenticated HR, read-only, no posting."""
import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import LeaveBalanceTransaction
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Preview-Only-1500!'


def test_real_month_preview_http_readonly(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    from datetime import date
    from app.models import Employee, EmployeeServicePeriod
    # Second synthetic employee: employed in December 2025 with no register
    # entries, so its row must render the blocked badge while the confirmed
    # register employee still renders computed numbers.
    blocked = Employee(code='SYN-BLOCKED', full_name='Synthetic blocked',
        department_id=employee.department_id, position='Synthetic',
        hire_date=date(2025, 12, 1), status='active', basic_salary=1, daily_hours=8)
    db.add(blocked); db.flush()
    db.add(EmployeeServicePeriod(employee_id=blocked.id, start_date=blocked.hire_date))
    # Mid-month hire with a complete register from hire date: pins the hire-month
    # service-year clamp (the row must render computed numbers, never block).
    midmonth = Employee(code='SYN-MIDMONTH', full_name='Synthetic midmonth',
        department_id=employee.department_id, position='Synthetic',
        hire_date=date(2025, 12, 10), status='active', basic_salary=1, daily_hours=8)
    db.add(midmonth); db.flush()
    db.add(EmployeeServicePeriod(employee_id=midmonth.id, start_date=midmonth.hire_date))
    from datetime import timedelta
    from app.models import LeaveRegisterEntry
    day = date(2025, 12, 10)
    while day <= date(2025, 12, 31):
        db.add(LeaveRegisterEntry(employee_id=midmonth.id, work_date=day, code='',
            source='synthetic', recorded_by='synthetic'))
        day += timedelta(days=1)
    # The prior-year chain brings its own employee onto this screen (SYN-HISTORY, hired 1 Jan 2025), and a row with no
    # register entries for the shown month is blocked for unknown days - the same rule this test pins for SYN-BLOCKED.
    # Its December register is completed here so the number of blocked rows stays the one this test is about.
    # (Main, 10 Dec 2026 12:31 AM: option B; the assertion below is not touched.)
    history = db.scalar(select(Employee).where(Employee.code == 'SYN-HISTORY'))
    if history is not None:
        # The app gives every employee a service period on hire (app/main.py:6474); this fixture employee arrives
        # without one, and the screen blocks a row whose service evidence is missing.
        if db.scalar(select(EmployeeServicePeriod.id).where(
                EmployeeServicePeriod.employee_id == history.id)) is None:
            db.add(EmployeeServicePeriod(employee_id=history.id, start_date=history.hire_date,
                start_reason='Initial employment'))
            db.flush()
        day = date(2025, 12, 1)
        while day <= date(2025, 12, 31):
            db.add(LeaveRegisterEntry(employee_id=history.id, work_date=day, code='',
                source='synthetic', recorded_by='synthetic'))
            day += timedelta(days=1)
    db.flush()
    actor = db.get(__import__('app.models', fromlist=['AdminAccount']).AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    before = 0
    with SessionLocal() as check:
        before = check.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    with TestClient(main.app) as client:
        assert client.get('/leave/month-preview').status_code in (401, 403)
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.get('/leave/month-preview', params={'month': '2025-12'})
        assert page.status_code == 200, page.text[:250]
        assert page.headers['cache-control'] == 'no-store'
        assert employee.code in page.text and '2025-12' in page.text
        # The unrecorded employee renders exactly one blocked badge row; the
        # confirmed-register employee still renders alongside it.
        assert 'SYN-BLOCKED' in page.text
        assert 'أيام غير محسومة أو أدلة ناقصة — تُحسم المراجعة أولًا' in page.text
        assert page.text.count('colspan="7"') == 1
        # The mid-month hire renders computed numbers alongside: exactly one
        # blocked row total, and the hire-month clamp keeps this row unblocked.
        assert 'SYN-MIDMONTH' in page.text
        # The fixture employee carries no age/insurance evidence, so the annual-tier
        # warning badge is expected; computed numbers still render alongside it.
        assert 'فئة السنوي بأدلة ناقصة' in page.text
        # Mo, 5 Dec 2026 00:50 (through Main, item 53): every employee under six months of service carries the star and the
        # red background on the annual balance in the whole sheet, and nobody else does. Only the December hire has a
        # rendered balance here; the year-old hire is not marked, and the blocked row has no number to mark.
        # Both December hires (1 Dec and 10 Dec 2025) are under six months at the month end and are marked; the January
        # hire is over six months and is not.
        assert page.text.count('six-month-balance') == 2
        assert page.text.count('★') == 2
        assert client.get('/leave/month-preview', params={'month': 'bad'}).status_code == 400
        assert client.get('/leave/month-preview', params={'month': '2025-13'}).status_code == 400
    with SessionLocal() as check:
        # Read-only: the projection posts nothing.
        assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before
