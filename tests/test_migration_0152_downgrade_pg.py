"""The 0152 downgrade survives a month that was cancelled and rebuilt.

A downgrade runs in reverse order, so 0152 restores the full UNIQUE (period_start) before 0150 (which deletes the
cancelled rows) has run. On any database where a run was ever cancelled and the month rebuilt, the constraint was
restored while both rows were still there: a unique violation raised from inside the migration (review, 10 Dec 2026).
The cancelled rows now go first, with their items, and the log says how many.

Real PostgreSQL: a downgrade needs the server, and the ordering bug only exists there.
"""
import os
import subprocess
import sys
import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ADMIN_URL = (make_url(os.environ["G4_PG_ADMIN_URL"]) if os.environ.get("G4_PG_ADMIN_URL")
             else make_url(os.environ["DATABASE_URL"]).set(database="postgres"))
if ADMIN_URL.host not in ("127.0.0.1", "localhost", "::1"):
    pytest.skip("needs a local PostgreSQL", allow_module_level=True)


def _alembic(url, *args):
    return subprocess.run([sys.executable, "-m", "alembic", *args],
                          env=dict(os.environ, DATABASE_URL=url), capture_output=True, text=True)


@pytest.fixture()
def migrated():
    """A database at the head, holding one cancelled November and the draft that replaced it."""
    name = "dg_" + uuid.uuid4().hex[:12]
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" ENCODING UTF8 TEMPLATE template0'))
    engine = None
    try:
        url = ADMIN_URL.set(database=name).render_as_string(hide_password=False)
        init = subprocess.run([sys.executable, "-m", "scripts.initialize_database"],
                              env=dict(os.environ, DATABASE_URL=url), check=True, capture_output=True)
        assert init.returncode == 0
        engine = create_engine(url)
        from sqlalchemy.orm import sessionmaker

        from app.models import Department, Employee, EmployeeServicePeriod, PayrollItem, PayrollRun
        with sessionmaker(bind=engine)() as db:
            dep = Department(name="Reception", active=True); db.add(dep); db.flush()
            emp = Employee(code="E1", full_name="Synthetic", department_id=dep.id, position="p",
                           hire_date=date(2025, 1, 1), status="active", basic_salary=D("3000"), daily_hours=D("8"))
            db.add(emp); db.flush()
            db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2025, 1, 1), end_date=None))
            cancelled = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                                   pay_date=date(2026, 12, 5), status="cancelled", created_by="hr")
            db.add(cancelled); db.flush()
            # A cancelled run created through the app holds items, and payroll_items.payroll_run_id is RESTRICT.
            db.add(PayrollItem(payroll_run_id=cancelled.id, employee_id=emp.id, employee_code_snapshot="E1",
                               employee_name_snapshot="Synthetic", department_name_snapshot="Reception",
                               position_snapshot="p", salary_basis=D("3000"), base_salary=D("3000"),
                               daily_hours=D("8")))
            db.add(PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                              pay_date=date(2026, 12, 5), status="draft", created_by="hr"))
            db.commit()
        yield url, engine
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_downgrading_through_0152_removes_the_cancelled_run_and_keeps_the_live_one(migrated):
    url, engine = migrated
    done = _alembic(url, "downgrade", "0151_debt_payment_reversal")
    assert done.returncode == 0, done.stderr[-2000:]
    assert "removing 1 cancelled payroll run" in done.stderr
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT status FROM payroll_runs ORDER BY id")).scalars().all()
        items = conn.execute(text("SELECT count(*) FROM payroll_items")).scalar()
        constraint = conn.execute(text(
            "SELECT count(*) FROM pg_constraint WHERE conname = 'uq_payroll_runs_period_start'")).scalar()
    assert rows == ["draft"], "the live run survives and the cancelled one is gone"
    assert items == 0, "the cancelled run's items went with it"
    assert constraint == 1, "the old full constraint is back"
