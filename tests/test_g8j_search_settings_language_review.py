"""Item 8ج (real PostgreSQL, synthetic data only): review pins for search, settings, the system language
control and cross-language consistency.

The checks commit an admin account, which can never be deleted (trigger), so they run in a throwaway
database like the other HTTP acceptance checks, never in the shared test database. The checks
themselves are in tests/g8j_search_settings_language_acceptance.py."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.db import engine


def test_search_settings_language_review_in_scratch_database(tmp_path):
    name = 'test_g8jreview_' + uuid4().hex[:12]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    root = Path(__file__).resolve().parents[1]
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        env = {**os.environ, 'DATABASE_URL': engine.url.set(database=name).render_as_string(hide_password=False)}
        for args in [['-m', 'alembic', 'upgrade', 'head'],
                     ['-m', 'pytest', 'tests/g8j_search_settings_language_acceptance.py', '-q', '--tb=short',
                      '--junitxml=' + str(tmp_path / 'http.xml')]]:
            result = subprocess.run([sys.executable, *args], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=300, encoding='utf-8')
            assert result.returncode == 0, result.stdout + result.stderr
        from xml.etree import ElementTree
        suites = list(ElementTree.parse(tmp_path / 'http.xml').getroot().iter('testsuite'))
        assert suites and sum(int(x.attrib['tests']) for x in suites) == 5
        assert all(int(x.attrib.get(k, '0')) == 0 for x in suites for k in ('errors', 'failures', 'skipped'))
    finally:
        with admin.connect() as c:
            c.execute(text('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=:n AND pid<>pg_backend_pid()'), dict(n=name))
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()
