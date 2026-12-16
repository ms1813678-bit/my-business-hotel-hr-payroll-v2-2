"""0027: the migration adds the nationality column and writes nothing into it.

It used to fill 'egyptian' into every existing row, so the employee record claimed a nationality nobody entered
(review, 16 Dec 2026). Real PostgreSQL: a migration needs the server. Synthetic data only.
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


def test_0027_leaves_existing_employees_without_a_nationality():
    name = "test_0027_" + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
        up = _alembic(env, "upgrade", "0026_ai_conversation_messages")
        assert up.returncode == 0, up.stdout + up.stderr
        eng = create_engine(url)
        with eng.begin() as c:
            c.execute(text("SET session_replication_role = replica"))
            cols = c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='employees' "
                                  "AND is_nullable='NO' AND column_default IS NULL")).scalars().all()
            values = {"code": "SYN0027", "full_name": "Synthetic", "position": "Synthetic", "hire_date": "2020-01-01",
                      "department_id": 1, "status": "active", "basic_salary": 1, "daily_hours": 8,
                      "created_at": "now()"}
            use = [k for k in cols if k in values]
            missing = [k for k in cols if k not in values and k != "id"]
            if missing:
                pytest.skip("employees has required columns this synthetic insert does not know: " + ",".join(missing))
            c.execute(text(f"INSERT INTO employees ({','.join(use)}) VALUES "
                           f"({','.join(('now()' if k == 'created_at' else ':' + k) for k in use)})"),
                      {k: values[k] for k in use if k != "created_at"})
        up = _alembic(env, "upgrade", "0027_employee_nationality")
        assert up.returncode == 0, up.stdout + up.stderr
        with eng.connect() as c:
            assert c.execute(text("SELECT nationality FROM employees WHERE code='SYN0027'")).scalar_one() is None
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
