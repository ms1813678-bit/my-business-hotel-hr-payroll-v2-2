"""Migration 0090 downgrade must refuse while unique_collision conflict rows exist (scratch PostgreSQL).

Reviewer 2 finding (relayed via main, 29 Nov 2026): with such a row present, re-adding the
4-reason CHECK failed with a raw CheckViolation. Sync migrations refuse instead
('Refusing downgrade: ...', e.g. 0088), never deleting conflict evidence."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.db import engine

ROOT = Path(__file__).resolve().parents[1]
MIG97 = '0090_sync_conflict_unique_reason'
MIG89 = '0089_sync_incomplete_employees'


def run_alembic(env, *args):
    return subprocess.run([sys.executable, '-m', 'alembic', *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=600)


@pytest.fixture()
def scratch():
    name = 'test_sync_mig97_' + uuid4().hex[:12]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
        up = run_alembic(env, 'upgrade', MIG97)
        assert up.returncode == 0, up.stdout + up.stderr
        assert MIG97 in run_alembic(env, 'current').stdout   # upgraded explicitly to the migration under test (later migrations sit above it)
        yield env, url
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _insert_conflict(db, reason):
    db.execute(text(
        "INSERT INTO sync_conflicts (device_id, origin_counter, entity, uid, field, reason,"
        " status, received_at) VALUES ('synthetic-device', 1, 'employees', 'synthetic-uid',"
        " 'national_id', :reason, 'pending', now())"), {"reason": reason})


def test_downgrade_refuses_with_unique_collision_rows_and_keeps_them(scratch):
    env, url = scratch
    with create_engine(url).begin() as db:
        _insert_conflict(db, 'unique_collision')
    down = run_alembic(env, 'downgrade', MIG89)
    assert down.returncode != 0, down.stdout + down.stderr
    assert 'Refusing downgrade: unique_collision conflict rows exist.' in down.stdout + down.stderr
    # state stays at 0090 and the evidence row is untouched
    assert MIG97 in run_alembic(env, 'current').stdout
    with create_engine(url).connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sync_conflicts"
                              " WHERE reason = 'unique_collision'")) == 1


def test_downgrade_without_unique_collision_rows_works(scratch):
    env, url = scratch
    with create_engine(url).begin() as db:
        _insert_conflict(db, 'same_field_changed')   # another reason must not block the downgrade
    down = run_alembic(env, 'downgrade', MIG89)
    assert down.returncode == 0, down.stdout + down.stderr
    assert MIG89 in run_alembic(env, 'current').stdout
    scratch_engine = create_engine(url)
    with scratch_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sync_conflicts"
                              " WHERE reason = 'same_field_changed'")) == 1
    # and the re-added 4-reason CHECK now rejects a unique_collision row
    with scratch_engine.connect() as db:
        with pytest.raises(IntegrityError):
            db.execute(text(
                "INSERT INTO sync_conflicts (device_id, origin_counter, entity, uid, field,"
                " reason, status, received_at) VALUES ('synthetic-device', 2, 'employees',"
                " 'synthetic-uid', 'code', 'unique_collision', 'pending', now())"))
    scratch_engine.dispose()
