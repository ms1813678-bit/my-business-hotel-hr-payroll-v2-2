"""Synthetic fixtures for the insurance entries PG tests (no real hotel data)."""
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.db import SessionLocal
from app.models import Department, Employee

MAIN = SimpleNamespace(sync_enabled=False, sync_device_role='main')
SECONDARY = SimpleNamespace(sync_enabled=True, sync_device_role='secondary')


def make_employee(hire=date(2024, 3, 15), years=None, entered_on=None, birth=None, dept_id=None):
    """Commit one synthetic employee (mirror columns set directly: no entries exist yet) and return its id."""
    tag = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        if dept_id is None:
            d = Department(name='syn-' + tag)
            db.add(d); db.flush(); dept_id = d.id
        e = Employee(code='SYN' + tag, full_name='Synthetic ' + tag, position='Synthetic', hire_date=hire,
                     department_id=dept_id, status='active', basic_salary=Decimal('1000'), daily_hours=8,
                     nationality='Synthetic', prior_insurance_years=years, insurance_years_entered_on=entered_on,
                     birth_date=birth)
        db.add(e); db.commit()
        return e.id


def add_receipts(employee_id, months):
    """Synthetic month receipts (replica role skips the FKs to selections and accounts; the rows are never read)."""
    with SessionLocal() as db:
        db.execute(text('SET LOCAL session_replication_role = replica'))
        for m in months:
            db.execute(text("INSERT INTO leave_month_earnings(id,employee_id,selection_id,month_start,actor_id,session_id,"
                            "session_version,source_digest,request_digest,source_json,result_json,result_digest,created_at) "
                            "VALUES (:i,:e,'x',:m,1,'s',1,'d','d','{}','{}','d',now())"),
                       dict(i=uuid.uuid4().hex, e=employee_id, m=m))
        db.commit()


def _pk_ids(conn):
    tables = conn.execute(text("SELECT c.relname, a.attname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "JOIN pg_index i ON i.indrelid = c.oid AND i.indisprimary JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0] "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' AND i.indnatts = 1")).all()
    return {t: (col, set(conn.execute(text(f'SELECT "{col}" FROM "{t}"')).scalars())) for t, col in tables}


@pytest.fixture
def insurance_leak_cleanup():
    """These tests commit rows (the services commit, as in production). Remove exactly what the test added so no later test in
    the shared database sees it (append-only guards and foreign keys are skipped with the replica role, test cleanup only)."""
    from app.db import engine
    with engine.connect() as conn:
        before = _pk_ids(conn)
    yield
    with engine.begin() as conn:
        conn.execute(text('SET LOCAL session_replication_role = replica'))
        after = _pk_ids(conn)
        for table, (col, ids) in after.items():
            new = ids - before.get(table, (col, set()))[1]
            if new:
                conn.execute(text(f'DELETE FROM "{table}" WHERE "{col}" = ANY(:ids)'), dict(ids=list(new)))
