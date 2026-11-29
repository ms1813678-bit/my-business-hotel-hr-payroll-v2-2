"""Item 4 step 2 on real PostgreSQL: the 0096 tables, their checks and the unique-per-item rule exist as migrated."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.test_g4_payroll_real_pg_flow import pgapp  # noqa: F401


def _seed_item(c):
    return c.execute(text("SELECT id, employee_id FROM payroll_items ORDER BY id LIMIT 1")).first()


def test_pg_debt_tables_and_checks(pgapp):
    eng = pgapp.engine if hasattr(pgapp, "engine") else None
    if eng is None:
        from app.db import engine as eng
    with eng.connect() as c:
        cols = {r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='employee_debts'"))}
        assert {"employee_id", "payroll_item_id", "amount", "status", "created_by", "paid_at"} <= cols
        pcols = {r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='employee_debt_payments'"))}
        assert {"debt_id", "amount", "method", "recorded_by"} <= pcols
        cons = {r[0] for r in c.execute(text("SELECT conname FROM pg_constraint WHERE conrelid IN ('employee_debts'::regclass,'employee_debt_payments'::regclass)"))}
        assert {"ck_employee_debts_amount", "ck_employee_debts_status", "uq_employee_debts_payroll_item_id",
                "ck_employee_debt_payments_amount", "ck_employee_debt_payments_method"} <= cons
