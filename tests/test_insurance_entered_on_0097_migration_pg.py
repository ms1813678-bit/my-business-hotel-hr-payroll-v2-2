"""0097: employees.insurance_years_entered_on. Empty goes down and up; a populated column refuses the downgrade. Synthetic data only."""
import os, subprocess, sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.db import engine
from tests.migration_head import HEAD

ROOT = Path(__file__).resolve().parents[1]


def alembic(env, *a):
    return subprocess.run([sys.executable, '-m', 'alembic', *a], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def has_col(c):
    return c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name='employees' "
                          "AND column_name='insurance_years_entered_on'")).scalar_one()


def test_0097_down_up_and_populated_refusal():
    name = 'test_0097_' + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
        assert alembic(env, 'upgrade', 'head').returncode == 0
        eng = create_engine(url)
        with eng.connect() as c:
            assert has_col(c) == 1
            assert c.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == HEAD
        d = alembic(env, 'downgrade', '0096_leave_policy_year_2026'); assert d.returncode == 0, d.stdout + d.stderr
        with eng.connect() as c:
            assert has_col(c) == 0
        u = alembic(env, 'upgrade', 'head'); assert u.returncode == 0, u.stdout + u.stderr
        with eng.begin() as c:
            c.execute(text("SET session_replication_role = replica"))
            cols = c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='employees' "
                                  "AND is_nullable='NO' AND column_default IS NULL")).scalars().all()
            assert cols, 'employees has required columns to fill'
            values = {'code': 'SYN0097', 'full_name': 'Synthetic', 'position': 'Synthetic', 'hire_date': '2020-01-01',
                      'department_id': 1, 'status': 'active', 'basic_salary': 1, 'daily_hours': 8, 'created_at': 'now()',
                      'nationality': 'Synthetic'}
            use = [k for k in cols if k in values]
            missing = [k for k in cols if k not in values and k != 'id']
            if missing:
                import pytest
                pytest.skip('employees has required columns this synthetic insert does not know: ' + ','.join(missing))
            c.execute(text(f"INSERT INTO employees ({','.join(use)},insurance_years_entered_on) VALUES "
                           f"({','.join(('now()' if k == 'created_at' else ':' + k) for k in use)},'2026-01-01')"),
                      {k: values[k] for k in use if k != 'created_at'})
        bad = alembic(env, 'downgrade', '0096_leave_policy_year_2026')
        assert bad.returncode != 0 and 'Refusing downgrade' in bad.stdout + bad.stderr
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
