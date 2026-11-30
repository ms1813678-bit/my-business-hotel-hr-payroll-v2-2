"""0099: employee_debts repayment plan columns. Down and up when empty; a recorded plan refuses the downgrade; the CHECK rejects
an unknown plan. Synthetic data only, fresh database per run."""
import os, subprocess, sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.db import engine

ROOT = Path(__file__).resolve().parents[1]
COLS = ('repayment_plan', 'repayment_note', 'repayment_plan_by', 'repayment_plan_at')


def alembic(env, *a):
    return subprocess.run([sys.executable, '-m', 'alembic', *a], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def n_cols(c):
    return c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name='employee_debts' "
                          "AND column_name = ANY(:n)"), dict(n=list(COLS))).scalar_one()


def test_0099_chain_down_up_check_and_populated_refusal():
    name = 'test_0099_' + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
        assert alembic(env, 'upgrade', 'head').returncode == 0
        eng = create_engine(url)
        with eng.connect() as c:
            assert n_cols(c) == 4
        d = alembic(env, 'downgrade', '0098_sync_refused_pushes'); assert d.returncode == 0, d.stdout + d.stderr
        with eng.connect() as c:
            assert n_cols(c) == 0
        u = alembic(env, 'upgrade', 'head'); assert u.returncode == 0, u.stdout + u.stderr
        with eng.begin() as c:
            c.execute(text("SET session_replication_role = replica"))
            c.execute(text("INSERT INTO employee_debts (employee_id, payroll_item_id, amount, status, created_by, created_at) "
                           "VALUES (1, 1, 5, 'open', 'syn', now())"))
        try:
            with eng.begin() as c:
                c.execute(text("SET session_replication_role = replica"))
                c.execute(text("UPDATE employee_debts SET repayment_plan='cash' WHERE payroll_item_id=1"))
            raise AssertionError('the CHECK accepted an unknown plan')
        except IntegrityError:
            pass
        with eng.begin() as c:
            c.execute(text("SET session_replication_role = replica"))
            c.execute(text("UPDATE employee_debts SET repayment_plan='other', repayment_note='n' WHERE payroll_item_id=1"))
        bad = alembic(env, 'downgrade', '0098_sync_refused_pushes')
        assert bad.returncode != 0 and 'Refusing downgrade' in bad.stdout + bad.stderr
        with eng.connect() as c:
            assert n_cols(c) == 4
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
