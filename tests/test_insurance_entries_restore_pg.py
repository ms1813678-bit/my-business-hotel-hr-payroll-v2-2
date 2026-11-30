"""A populated database with insurance entries survives pg_dump/pg_restore with its history guards intact. Synthetic data."""
import os
import subprocess
import tempfile
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.backup_workflow import _find_pg_tool
from app.db import SessionLocal, engine
from app.insurance_entry_service import record_insurance_entry
from insurance_pg_helpers import MAIN, make_employee, insurance_leak_cleanup  # noqa: F401


pytestmark = pytest.mark.usefixtures('insurance_leak_cleanup')


def _major(tool):
    out = subprocess.run([tool, '--version'], capture_output=True, text=True).stdout.split()[-1]
    return int(out.split('.')[0])


def test_dump_and_restore_keep_rows_and_triggers():
    with engine.connect() as c:
        server_major = int(c.execute(text('SHOW server_version_num')).scalar_one()) // 10000
    if _major(_find_pg_tool('pg_dump')) != server_major:
        pytest.skip('pg_dump major version must match the server major version (run with the matching client tools on PATH)')
    emp = make_employee(years=Decimal(5), entered_on=date(2025, 1, 1), birth=date(1990, 1, 1))
    with SessionLocal() as db:
        record_insurance_entry(db, employee_id=emp, role='system_admin', actor='t', actor_id=None, whole_years=Decimal(9),
                               entered_on=date(2026, 11, 1), birth_date=date(1990, 1, 1), reason='r', settings=MAIN,
                               today=date(2026, 11, 30))
        db.commit()
    src = engine.url
    name = 'test_restore_' + uuid4().hex[:10]
    admin = create_engine(src.set(database='postgres'), isolation_level='AUTOCOMMIT')
    env = {**os.environ, 'PGPASSWORD': src.password or ''}
    conn_args = ['--host', src.host, '--port', str(src.port), '--username', src.username]
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        with tempfile.TemporaryDirectory() as tmp:
            dump = os.path.join(tmp, 'd.dump')
            subprocess.run([_find_pg_tool('pg_dump'), '--format=custom', '--no-owner', '--no-acl', '--no-password', '--file', dump,
                            *conn_args, '--dbname', src.database], env=env, check=True, capture_output=True)
            done = subprocess.run([_find_pg_tool('pg_restore'), '--no-owner', '--no-acl', '--exit-on-error', *conn_args,
                                   '--dbname', name, dump], env=env, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
        eng = create_engine(src.set(database=name))
        with eng.connect() as c:
            rows = c.execute(text("SELECT kind, whole_years, effective_month FROM employee_insurance_entries "
                                  "WHERE employee_id = :e ORDER BY id"), dict(e=emp)).all()
            assert [(r[0], r[1], r[2]) for r in rows] == [('baseline', Decimal('5.0000'), None),
                                                          ('entry', Decimal('9.0000'), rows[1][2])]
            assert rows[1][2] is not None and rows[1][2].day == 1
            names = set(c.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
            assert {'trg_insurance_entry_row_mutation', 'trg_insurance_entry_truncate', 'trg_insurance_entry_insert',
                    'trg_insurance_mirror_from_entry', 'trg_insurance_mirror_from_employee'} <= names
        with eng.connect() as c, pytest.raises(DBAPIError):
            c.execute(text("UPDATE employee_insurance_entries SET reason = 'x' WHERE employee_id = :e"), dict(e=emp)); c.commit()
        with eng.connect() as c, pytest.raises(DBAPIError):
            c.execute(text('UPDATE employees SET birth_date = :b WHERE id = :e'), dict(b=date(1970, 1, 1), e=emp)); c.commit()
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
