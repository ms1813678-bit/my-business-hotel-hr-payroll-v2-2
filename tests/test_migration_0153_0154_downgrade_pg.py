"""The 0153 and 0154 downgrades refuse while their evidence exists, and put the old shape back when it is gone.

0153 added the cash-out cancellation record and replaced the row-level immutability trigger. A downgrade would throw
away the record of a reversal that put real days back, so it refuses while one exists, and otherwise restores the old
statement trigger exactly. 0154 added the carry-in table; a downgrade would delete recorded carry-ins, so it refuses
while any row exists, and otherwise drops the table.

Real PostgreSQL: a downgrade needs the server, and both guards live inside the migration.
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

CASH_OUT_COLUMNS = ("id, employee_id, leave_type_id, payroll_item_id, payroll_run_id, evaluated_on, days_canonical, "
                    "daily_rate_canonical, cash_exact_canonical, cash_egp, basic_salary, performance_bonus, ledger_id, "
                    "actor_id, session_id, session_version, source_digest, request_digest, source_json, result_json, "
                    "result_digest, created_at")
CASH_OUT_VALUES = (":id, :employee, 1, :item, :run, '2026-01-05', '1/2', '1/1', '1/1', 100.00, 100.00, 0, 1, "
                   "1, 's', 1, :a, :b, '{}', '{}', :c, now()")


def _alembic(url, *args):
    return subprocess.run([sys.executable, "-m", "alembic", *args],
                          env=dict(os.environ, DATABASE_URL=url), capture_output=True, text=True)


def _insert_cash_out(conn, *, employee, item, run, receipt, cancelled):
    """A receipt row. Inserted with the table's own triggers off: the downgrade only counts rows that carry a
    cancellation, so the row is a fixture for that count, not a replay of the recording service."""
    conn.execute(text("ALTER TABLE leave_cash_outs DISABLE TRIGGER ALL"))
    extra = ", cancelled_at, cancelled_by, cancellation_reason, reversal_ledger_id" if cancelled else ""
    tail = ", now(), 'hr', 'Synthetic reversal', 1" if cancelled else ""
    conn.execute(text(f"INSERT INTO leave_cash_outs ({CASH_OUT_COLUMNS}{extra}) VALUES ({CASH_OUT_VALUES}{tail})"),
                 dict(id=receipt, employee=employee, item=item, run=run, a="a" * 64, b="b" * 64, c="c" * 64))
    conn.execute(text("ALTER TABLE leave_cash_outs ENABLE TRIGGER ALL"))


@pytest.fixture()
def migrated():
    """A disposable database at the head, holding one employee and one draft payroll item."""
    name = "dg_" + uuid.uuid4().hex[:12]
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" ENCODING UTF8 TEMPLATE template0'))
    engine = None
    try:
        url = ADMIN_URL.set(database=name).render_as_string(hide_password=False)
        init = subprocess.run([sys.executable, "-m", "scripts.initialize_database"],
                              env=dict(os.environ, DATABASE_URL=url), capture_output=True)
        assert init.returncode == 0, init.stderr[-2000:]
        engine = create_engine(url)
        from sqlalchemy.orm import sessionmaker

        from app.models import Department, Employee, EmployeeServicePeriod, PayrollItem, PayrollRun
        with sessionmaker(bind=engine)() as db:
            dep = Department(name="Reception", active=True); db.add(dep); db.flush()
            emp = Employee(code="E1", full_name="Synthetic", department_id=dep.id, position="p",
                           hire_date=date(2025, 1, 1), status="active", basic_salary=D("3000"), daily_hours=D("8"))
            db.add(emp); db.flush()
            db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2025, 1, 1), end_date=None))
            run = PayrollRun(period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
                             pay_date=date(2026, 2, 5), status="draft", created_by="hr")
            db.add(run); db.flush()
            item = PayrollItem(payroll_run_id=run.id, employee_id=emp.id, employee_code_snapshot="E1",
                               employee_name_snapshot="Synthetic", department_name_snapshot="Reception",
                               position_snapshot="p", salary_basis=D("3000"), base_salary=D("3000"),
                               daily_hours=D("8"))
            db.add(item); db.flush()
            ids = (emp.id, item.id, run.id)
            db.commit()
        # Closed before the test runs: an open session keeps an AccessShareLock on payroll_runs and payroll_items, and
        # the downgrade's DROP TABLE then waits on it forever instead of running (found by running it, 10 Dec 2026).
        yield url, engine, *ids
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_0153_downgrade_refuses_while_a_reversal_exists_then_restores_the_old_trigger(migrated):
    url, engine, employee, item, run = migrated
    with engine.begin() as conn:
        _insert_cash_out(conn, employee=employee, item=item, run=run, receipt="r" * 64, cancelled=True)

    refused = _alembic(url, "downgrade", "0152_run_month_partial_unique")
    assert refused.returncode != 0, "a downgrade must not throw away the record of a reversal"
    assert "Refusing downgrade: a reversed cash-out is evidence of a reversal." in refused.stderr
    with engine.connect() as conn:
        columns = set(conn.execute(text("SELECT column_name FROM information_schema.columns "
                                        "WHERE table_name='leave_cash_outs'")).scalars())
        triggers = set(conn.execute(text("SELECT tgname FROM pg_trigger WHERE tgrelid='leave_cash_outs'::regclass "
                                         "AND NOT tgisinternal")).scalars())
    assert {"cancelled_at", "cancelled_by", "cancellation_reason", "reversal_ledger_id"} <= columns
    assert "trg_leave_cash_out_cancel" in triggers, "a refused downgrade leaves nothing half applied"

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE leave_cash_outs DISABLE TRIGGER USER"))
        conn.execute(text("DELETE FROM leave_cash_outs"))
        conn.execute(text("ALTER TABLE leave_cash_outs ENABLE TRIGGER USER"))

    done = _alembic(url, "downgrade", "0152_run_month_partial_unique")
    assert done.returncode == 0, done.stderr[-2000:]
    with engine.connect() as conn:
        columns = set(conn.execute(text("SELECT column_name FROM information_schema.columns "
                                        "WHERE table_name='leave_cash_outs'")).scalars())
        triggers = set(conn.execute(text("SELECT tgname FROM pg_trigger WHERE tgrelid='leave_cash_outs'::regclass "
                                         "AND NOT tgisinternal")).scalars())
        function = conn.execute(text("SELECT count(*) FROM pg_proc "
                                     "WHERE proname='allow_only_leave_cash_out_cancellation'")).scalar()
    assert not columns & {"cancelled_at", "cancelled_by", "cancellation_reason", "reversal_ledger_id"}
    assert "trg_leave_cash_out_cancel" not in triggers
    assert "trg_leave_cash_out_update" in triggers, "the old statement trigger is back"
    assert function == 0

    # Proven, not just present: the restored trigger refuses an update again.
    with engine.begin() as conn:
        _insert_cash_out(conn, employee=employee, item=item, run=run, receipt="s" * 64, cancelled=False)
    with pytest.raises(Exception) as refusal:
        with engine.begin() as conn:
            conn.execute(text("UPDATE leave_cash_outs SET actor_id = actor_id"))
    assert "cash-out receipt is immutable" in str(refusal.value)


def test_0154_downgrade_refuses_while_a_carry_in_exists_then_drops_the_table(migrated):
    url, engine, employee, item, run = migrated
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO payroll_carry_ins (employee_id, source_item_id, target_item_id, amount, "
                          "created_at, created_by) VALUES (:employee, :item, :item, 100.00, now(), 'hr')"),
                     dict(employee=employee, item=item))

    refused = _alembic(url, "downgrade", "0153_leave_cash_out_cancelled")
    assert refused.returncode != 0, "a downgrade must not delete recorded carry-ins"
    assert "Refusing downgrade: recorded carry-ins exist." in refused.stderr
    with engine.connect() as conn:
        kept = conn.execute(text("SELECT count(*) FROM payroll_carry_ins")).scalar()
    assert kept == 1

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM payroll_carry_ins"))
    done = _alembic(url, "downgrade", "0153_leave_cash_out_cancelled")
    assert done.returncode == 0, done.stderr[-2000:]
    with engine.connect() as conn:
        tables = set(conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars())
        columns = set(conn.execute(text("SELECT column_name FROM information_schema.columns "
                                        "WHERE table_name='leave_cash_outs'")).scalars())
    assert "payroll_carry_ins" not in tables
    assert "cancelled_at" in columns, "0153 was not touched by the 0154 downgrade"
