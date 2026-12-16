"""Self-contained wrapper: a disposable database of its own, then the two-connection cases run against it.

The cases need two real connections and real commits, which one rolled-back test transaction cannot give them, so they
lived behind MANUAL_ATTENDANCE_CONCURRENCY and never ran (16 Dec 2026). This wrapper creates test_evidence_concurrency_<random>
from DATABASE_URL, upgrades it with alembic, runs the inner module in a subprocess pointed at it, and always drops it.
It never touches the shared database.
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
INNER = "tests/attendance_evidence_concurrency_inner.py"


def test_two_connection_evidence_cases_run_against_a_database_of_their_own():
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL required")
    name = "test_evidence_concurrency_" + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        env = {**os.environ, "DATABASE_URL": engine.url.set(database=name).render_as_string(hide_password=False)}
        up = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=300)
        assert up.returncode == 0, up.stdout + up.stderr
        run = subprocess.run([sys.executable, "-m", "pytest", INNER, "-q", "-p", "no:cacheprovider", "--tb=short"],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]
        assert "2 passed" in run.stdout, run.stdout[-600:]
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
