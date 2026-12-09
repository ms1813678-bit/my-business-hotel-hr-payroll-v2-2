"""The late-year screen's blocked row on a real migrated database, in a database of its own.

Main, 9 Dec 2026: «رسالة ضايعة معناها الموظف مش فاهم ليه العملية رفضت». The screen blocked a row per employee and printed
one generic badge for every cause. The SQLite harness could not show the row at all (zero rows), so this runs against a
migrated PostgreSQL database that the test creates and drops.
"""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.db import engine


def test_a_blocked_late_year_row_names_its_cause_on_a_real_database(tmp_path):
    name = 'test_late_year_' + uuid4().hex[:12]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    root = Path(__file__).resolve().parents[1]
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        env = {**os.environ, 'DATABASE_URL': engine.url.set(database=name).render_as_string(hide_password=False)}
        for args in (['-m', 'alembic', 'upgrade', 'head'],
                     ['-m', 'pytest', 'tests/late_year_blocked_note_acceptance.py', '-q', '--tb=short',
                      '--junitxml=' + str(tmp_path / 'late.xml')]):
            result = subprocess.run([sys.executable, *args], cwd=root, env=env, capture_output=True, text=True,
                timeout=300)
            assert result.returncode == 0, result.stdout + result.stderr
        from xml.etree import ElementTree
        suites = list(ElementTree.parse(tmp_path / 'late.xml').getroot().iter('testsuite'))
        assert suites and sum(int(x.attrib['tests']) for x in suites) == 1
        assert all(int(x.attrib.get(k, '0')) == 0 for x in suites for k in ('errors', 'failures', 'skipped'))
    finally:
        with admin.connect() as c:
            c.execute(text('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=:n AND pid<>pg_backend_pid()'), dict(n=name))
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()
