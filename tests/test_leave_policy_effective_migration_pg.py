"""0094: effective_from_year on leave_policy_versions and leave_policy_edit_drafts. Empty tables go down and up;
a version with a year refuses the downgrade; the check constraint refuses a year below 2026 (Mo 30 Nov 12:08:51 AM "2026 كمان"; was 2027 from his 28 Nov 18:32:42 answer)."""
import os, subprocess, sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.db import engine

ROOT = Path(__file__).resolve().parents[1]
HEAD = '0121_payroll_deduction_decisions'  # 0099 adds the debt repayment plan columns, 0098 adds the refused-push record (0097 adds employees.insurance_years_entered_on)


def alembic(env, *a):
    return subprocess.run([sys.executable, '-m', 'alembic', *a], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def columns(c):
    return c.execute(text("SELECT table_name FROM information_schema.columns WHERE column_name='effective_from_year' ORDER BY 1")).scalars().all()


def test_0094_down_up_check_constraint_and_populated_refusal():
    name = 'test_0094_' + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
        assert alembic(env, 'upgrade', 'head').returncode == 0
        eng = create_engine(url)
        with eng.connect() as c:
            assert columns(c) == ['leave_policy_edit_drafts', 'leave_policy_versions']
            assert c.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == HEAD
        d = alembic(env, 'downgrade', '0093_payment_methods_four'); assert d.returncode == 0, d.stdout + d.stderr
        with eng.connect() as c:
            assert columns(c) == []
        u = alembic(env, 'upgrade', 'head'); assert u.returncode == 0, u.stdout + u.stderr

        def insert(year):
            with eng.begin() as c:
                c.execute(text("SET session_replication_role = replica"))      # synthetic row, no admin account needed
                c.execute(text("INSERT INTO leave_policy_versions (id,actor_id,policy_json,policy_sha256,reason,created_at,effective_from_year) "
                               "VALUES (:i,1,'{}',:h,'Synthetic',now(),:y)"), dict(i=uuid4().hex, h=uuid4().hex + uuid4().hex, y=year))
        with pytest.raises(DBAPIError):
            insert(2025)
        insert(None)                                    # old-style row, no year, goes down and up
        d = alembic(env, 'downgrade', '0093_payment_methods_four'); assert d.returncode == 0, d.stdout + d.stderr
        u = alembic(env, 'upgrade', 'head'); assert u.returncode == 0, u.stdout + u.stderr
        insert(2027)
        bad = alembic(env, 'downgrade', '0093_payment_methods_four')
        assert bad.returncode != 0 and 'Refusing downgrade' in bad.stdout + bad.stderr
        insert(2026)                                    # 2026 is allowed since 0096
        bad = alembic(env, 'downgrade', '0095_job_applications')
        assert bad.returncode != 0 and 'effective in 2026' in bad.stdout + bad.stderr
        with eng.connect() as c:
            assert columns(c) == ['leave_policy_edit_drafts', 'leave_policy_versions']
            assert c.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == HEAD
            assert c.execute(text('SELECT count(*) FROM leave_policy_versions')).scalar_one() == 3
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
