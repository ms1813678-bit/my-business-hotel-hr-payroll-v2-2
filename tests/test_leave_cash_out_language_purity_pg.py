"""Cash-out page: leave types and payroll run statuses are localized, never raw codes."""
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


def test_review_and_saved_blocks_show_no_raw_status_or_code_in_any_language():
    """The review block after a review POST and the saved receipt block, rendered from the real
    template with the route's own status label function (no database needed)."""
    from types import SimpleNamespace as S
    from starlette.requests import Request
    from app.i18n import translate_html
    from app.leave_cash_out_routes import localized_run_status
    for status in ('draft', 'reopened'):
        for language in ('ar', 'en', 'zh'):
            request = Request({'type': 'http', 'method': 'POST', 'path': '/leave/cash-out/1/review',
                'headers': [], 'scheme': 'http', 'server': ('localhost', 80), 'root_path': '',
                'query_string': b''})
            request.state.language = language
            request.state.admin_role = 'system_admin'
            plan = S(balance='5', held_excluded='0', days='2', basis=S(basis_date='2026-04-01', run_status=status),
                cash=S(daily_rate_exact='100', basic_salary='3000.00', performance_bonus='600.00', cash_egp='200.00'))
            html = main.templates.get_template('leave_cash_out.html').render(request=request, admin='Synthetic',
                csrf_token='x', employee=S(id=1, code='SYN', full_name='Synthetic'), leave_types=[],
                payroll_items=[], review=S(plan=plan), proof='proof-token', saved=S(ledger=[S(amount='2')],
                cash_egp='200.00', ledger_id=7), reason='Synthetic reason', evaluated_on='', days='',
                selected_type=None, selected_item=None, run_status=lambda s: localized_run_status(s, language))
            text = re.sub(r'<(script|style)\b.*?</\1>', '', translate_html(html, language), flags=re.S)
            text = re.sub(r'<[^>]*>', '\n', text)
            assert status not in text.replace('Synthetic', ''), (language, status)
            if language != 'ar':
                assert not AR.search(text), (language, sorted({l for l in text.split('\n') if AR.search(l)})[:3])
