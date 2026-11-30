"""A migrated secondary that already holds mirror values keeps accepting pull-style mirror updates (reviewer 3 blocker 1).
DB at 0099, employee with 5 / 2025-01-01 / 1990-01-01, upgrade to 0100, then pull UPDATEs. Synthetic data only."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.db import engine

ROOT = Path(__file__).resolve().parents[1]


def alembic(env, *a):
    return subprocess.run([sys.executable, '-m', 'alembic', *a], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def test_pull_update_on_a_secondary_with_a_baseline_succeeds_and_hr_entry_rows_are_still_guarded():
    name = 'test_secpull_' + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
        r = alembic(env, 'upgrade', '0099_debt_repayment_plan'); assert r.returncode == 0, r.stdout + r.stderr
        eng = create_engine(url)
        with eng.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO employees (code, full_name, position, hire_date, department_id, status, basic_salary, "
                           "daily_hours, created_at, nationality, prior_insurance_years, insurance_years_entered_on, birth_date) "
                           "VALUES ('SYNPULL1','Synthetic','Synthetic','2020-01-01',1,'active',1,8,now(),'Synthetic',5,"
                           "'2025-01-01','1990-01-01')"))
        r = alembic(env, 'upgrade', 'head'); assert r.returncode == 0, r.stdout + r.stderr
        with eng.connect() as c:
            base = c.execute(text("SELECT kind, whole_years, entered_on, birth_date FROM employee_insurance_entries")).all()
            assert len(base) == 1 and base[0][0] == 'baseline' and str(base[0][1]) == '5.0000'
        # the pull-style update (no HR entry exists on a secondary): accepted, committed
        with eng.begin() as c:
            c.execute(text("UPDATE employees SET prior_insurance_years = 12, insurance_years_entered_on = '2026-01-01', "
                           "birth_date = '1985-05-05' WHERE code = 'SYNPULL1'"))
        with eng.connect() as c:
            assert str(c.execute(text("SELECT prior_insurance_years FROM employees WHERE code='SYNPULL1'")).scalar_one()) == '12.0000'
        # an HR entry row makes the employee guarded again (main only): a direct mirror change is refused at commit
        with eng.begin() as c:
            c.execute(text("INSERT INTO employee_insurance_entries(employee_id,kind,whole_years,entered_on,birth_date,effective_month,reason) "
                           "SELECT id,'entry',12,'2026-01-01','1985-05-05','2026-01-01','Synthetic' FROM employees WHERE code='SYNPULL1'"))
        with eng.connect() as c, pytest.raises(DBAPIError):
            c.execute(text("UPDATE employees SET birth_date = '1970-01-01' WHERE code = 'SYNPULL1'")); c.commit()
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
