"""Cash-out page: leave types and payroll run statuses are localized, never raw codes.

The option check commits rows through the real login, so it runs in a throwaway database like the
other HTTP acceptance checks, never in the shared test database. The template-render check needs no database."""
import os
import re
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text

from app import main
from app.db import engine

AR = re.compile(r'[؀-ۿ]')


def test_cash_out_options_in_scratch_database(tmp_path):
    name = 'test_cashlang_' + uuid4().hex[:12]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    root = Path(__file__).resolve().parents[1]
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        env = {**os.environ, 'DATABASE_URL': engine.url.set(database=name).render_as_string(hide_password=False)}
        for args in [['-m', 'alembic', 'upgrade', 'head'],
                     ['-m', 'pytest', 'tests/cash_out_language_purity_acceptance.py', '-q', '--tb=short',
                      '--junitxml=' + str(tmp_path / 'http.xml')]]:
            result = subprocess.run([sys.executable, *args], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=300, encoding='utf-8')
            assert result.returncode == 0, result.stdout + result.stderr
        from xml.etree import ElementTree
        suites = list(ElementTree.parse(tmp_path / 'http.xml').getroot().iter('testsuite'))
        assert suites and sum(int(x.attrib['tests']) for x in suites) == 1
        assert all(int(x.attrib.get(k, '0')) == 0 for x in suites for k in ('errors', 'failures', 'skipped'))
    finally:
        with admin.connect() as c:
            c.execute(text('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=:n AND pid<>pg_backend_pid()'), dict(n=name))
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()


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
