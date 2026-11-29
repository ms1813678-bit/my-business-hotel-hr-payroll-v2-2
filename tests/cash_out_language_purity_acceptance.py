"""Scratch-database acceptance: cash-out page options show no raw leave codes or run statuses. Run by test_leave_cash_out_language_purity_pg through a throwaway database, because it commits rows through the real login."""
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.models import AdminAccount, LeaveType, PayrollItem, PayrollRun
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Cash-Language-1500!'
AR = re.compile(r'[؀-ۿ]')


def add_item(db, employee, status, month):
    run = PayrollRun(period_start=date(2025, month, 1), period_end=date(2025, month, 28),
        pay_date=date(2025, month, 28), status=status, created_by='synthetic')
    db.add(run); db.flush()
    db.add(PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
        employee_name_snapshot=employee.full_name, department_name_snapshot='Synthetic',
        position_snapshot='Synthetic', salary_basis=Decimal('3000.00'), base_salary=Decimal('3000.00'),
        daily_hours=Decimal(8), performance_bonus=Decimal('600.00')))


def options(html):
    return re.findall(r'<option value="\d+"[^>]*>([^<]*)</option>', html)


def test_cash_out_options_show_no_raw_type_codes_or_statuses(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    for number, status in enumerate(('draft', 'approved', 'closed', 'reopened'), start=1):
        add_item(db, employee, status, number)
    actor = db.get(AdminAccount, args['actor_id']); actor.password_hash = hash_password(PASSWORD)
    username, employee_id = actor.username, employee.id
    codes = [t.code for t in db.scalars(select(LeaveType).where(
        LeaveType.active.is_(True), LeaveType.tracks_balance.is_(True))).all()]
    assert len(codes) >= 3
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        pages = {}
        for language in ('ar', 'en', 'zh'):
            client.cookies.set('my_hr_language', language)
            pages[language] = client.get(f'/leave/cash-out/{employee_id}')
    for language, page in pages.items():
        assert page.status_code == 200
        shown = options(page.text)
        assert len(shown) >= len(codes) + 4
        joined = ' | '.join(shown)
        for code in codes:
            assert f'({code})' not in joined, (language, code, joined)
            if language != 'en':
                assert not re.search(rf'(?<![A-Za-z]){re.escape(code)}(?![A-Za-z])', joined), (language, code, joined)
        for status in ('draft', 'approved', 'closed', 'reopened'):
            assert status not in joined, (language, status, joined)
        if language != 'ar':
            assert not AR.search(joined), joined
