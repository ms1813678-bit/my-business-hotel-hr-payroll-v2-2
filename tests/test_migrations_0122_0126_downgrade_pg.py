"""0122 and 0126: a downgrade refuses rather than lose recorded schedules or write a status that is not true.

0122 dropped schedule_weeks and schedule_cells whatever they held; 0126 wrote 'failed' over a backup the user had
deleted, because the earlier schema has no value that says "deleted" (review, 16 Dec 2026). Both now refuse while the
data they cannot carry is there, and both still go back cleanly when the tables are empty. Real PostgreSQL: a
downgrade needs the server. Synthetic data only.
"""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from app.db import engine

ROOT = Path(__file__).resolve().parents[1]
if engine.url.host not in ("127.0.0.1", "localhost", "::1"):
    pytest.skip("needs a local PostgreSQL", allow_module_level=True)


def _alembic(env, *args):
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=300)


def _fresh():
    name = "test_dg_" + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = engine.url.set(database=name)
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    return name, admin, url, env


def _drop(admin, name):
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def test_0122_refuses_to_drop_recorded_schedule_weeks():
    name, admin, url, env = _fresh()
    try:
        up = _alembic(env, "upgrade", "head")
        assert up.returncode == 0, up.stdout + up.stderr
        eng = create_engine(url)
        with eng.begin() as c:
            c.execute(text("SET session_replication_role = replica"))
            c.execute(text("INSERT INTO schedule_weeks (department_id, week_start) VALUES (1, '2026-10-03')"))
            week_id = c.execute(text("SELECT id FROM schedule_weeks")).scalar_one()
            c.execute(text("INSERT INTO schedule_cells (week_id, employee_id, work_date, kind) "
                           "VALUES (:w, 1, '2026-10-03', 'off')"), {"w": week_id})
        down = _alembic(env, "downgrade", "0121_payroll_deduction_decisions")
        assert down.returncode != 0
        assert "Refusing downgrade 0122_schedule_weeks" in down.stdout + down.stderr
        with eng.begin() as c:
            assert c.execute(text("SELECT count(*) FROM schedule_cells")).scalar_one() == 1
            c.execute(text("DELETE FROM schedule_cells"))
            c.execute(text("DELETE FROM schedule_weeks"))
        down = _alembic(env, "downgrade", "0121_payroll_deduction_decisions")
        assert down.returncode == 0, down.stdout + down.stderr
        eng.dispose()
    finally:
        _drop(admin, name)


def test_0126_refuses_to_call_a_deleted_backup_failed():
    name, admin, url, env = _fresh()
    try:
        up = _alembic(env, "upgrade", "head")
        assert up.returncode == 0, up.stdout + up.stderr
        eng = create_engine(url)
        with eng.begin() as c:
            c.execute(text("INSERT INTO backup_runs (backup_type, status, size_bytes, created_at, initiated_by) "
                           "VALUES ('manual', 'deleted', 0, now(), 'synthetic')"))
        down = _alembic(env, "downgrade", "0125_item_overtime_divisor")
        assert down.returncode != 0
        assert "Refusing downgrade 0126_backup_deleted_status" in down.stdout + down.stderr
        with eng.begin() as c:
            assert c.execute(text("SELECT status FROM backup_runs")).scalar_one() == "deleted"
            c.execute(text("UPDATE backup_runs SET status = 'success'"))
        down = _alembic(env, "downgrade", "0125_item_overtime_divisor")
        assert down.returncode == 0, down.stdout + down.stderr
        eng.dispose()
    finally:
        _drop(admin, name)
