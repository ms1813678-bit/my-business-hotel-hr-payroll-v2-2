"""Migration 0133 on real PostgreSQL, disposable schema, synthetic rows.

An installment an old reopen marked `reversed` goes back to `scheduled` and is collected again; a reversed row with
any other reference is a real return and is left exactly as it is. No money is recalculated by the migration.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.db import engine as configured_engine
from app.models import AdvanceInstallment, AdvanceRequest, Department, Employee

ROOT = Path(__file__).resolve().parents[1]
PREV, REV = "0132_employee_unpaid_accruals", "0133_release_reopened"
NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)


@pytest.fixture()
def iso():
    if configured_engine.dialect.name != "postgresql":
        pytest.skip("Migrated PostgreSQL required")
    schema = "reopen_m_" + uuid.uuid4().hex[:12]
    with configured_engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    e = create_engine(configured_engine.url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield e
    finally:
        e.dispose()
        with configured_engine.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def mig(e, rev, down=False):
    cfg = Config(str(ROOT / "alembic.ini"))
    with e.begin() as c:
        cfg.attributes["connection"] = c
        (command.downgrade if down else command.upgrade)(cfg, rev)


def _seed(e):
    """One advance of 2,000 in two parts: November was reversed by an old reopen, December is still scheduled."""
    with Session(e) as s:
        dep = Department(name="Reception")
        s.add(dep)
        s.flush()
        s.add(Employee(code="MY-9301", full_name="Synthetic", department_id=dep.id, position="p",
                       hire_date=date(2025, 1, 1), basic_salary=D("3000"), daily_hours=D("8"),
                       sync_uid="33333333-3333-4333-8333-333333333333"))
        s.flush()
        adv = AdvanceRequest(employee_id=1, request_date=date(2026, 8, 18), payroll_month=date(2026, 8, 1),
                             amount=D("2000"), salary_basis=D("3000"), reason="r", status="paid",
                             created_by="t", paid_by="t", paid_at=datetime(2026, 8, 18, 10, 0))
        s.add(adv)
        s.flush()
        s.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=D("1000"),
                                 payroll_month=NOV, scheduled_payment_date=date(2026, 11, 5), status="reversed",
                                 reversal_reference="payroll-run:7:reopened-by:hr", reversed_at=datetime(2026, 11, 9, 9, 0),
                                 created_at=datetime(2026, 8, 18, 10, 0)))
        s.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=2, amount=D("1000"),
                                 payroll_month=DEC, scheduled_payment_date=date(2026, 12, 5), status="scheduled",
                                 created_at=datetime(2026, 8, 18, 10, 0)))
        s.flush()
        # a second advance whose part was genuinely returned: it must not be touched
        second = AdvanceRequest(employee_id=1, request_date=date(2026, 8, 19), payroll_month=date(2026, 8, 1),
                                amount=D("500"), salary_basis=D("3000"), reason="r2", status="paid",
                                created_by="t", paid_by="t", paid_at=datetime(2026, 8, 19, 10, 0))
        s.add(second)
        s.flush()
        s.add(AdvanceInstallment(advance_request_id=second.id, installment_number=1, amount=D("500"),
                                 payroll_month=NOV, scheduled_payment_date=date(2026, 11, 5), status="reversed",
                                 reversal_reference="refund:receipt-11", reversed_at=datetime(2026, 11, 10, 9, 0),
                                 created_at=datetime(2026, 8, 19, 10, 0)))
        s.commit()


def _rows(e):
    with e.connect() as c:
        return {(r.installment_number, r.payroll_month, r.amount): (r.status, r.reversed_at, r.reversal_reference)
                for r in c.execute(text("SELECT installment_number, payroll_month, amount, status, reversed_at,"
                                        " reversal_reference FROM advance_installments"))}


def test_a_reopened_installment_is_released_and_a_returned_one_is_left(iso):
    mig(iso, PREV)
    _seed(iso)
    mig(iso, REV)
    rows = _rows(iso)
    released = rows[(1, NOV, D("1000.00"))]
    assert released[0] == "scheduled" and released[1] is None
    assert released[2] == "payroll-run:7:reopened-by:hr"          # the reference stays as the record of the reopen
    returned = [v for k, v in rows.items() if v[2] == "refund:receipt-11"][0]
    assert returned[0] == "reversed" and returned[1] is not None  # a real return is untouched
    assert rows[(2, DEC, D("1000.00"))][0] == "scheduled"


def test_the_released_installment_is_collected_once(iso):
    mig(iso, PREV)
    _seed(iso)
    mig(iso, REV)
    due = "SELECT count(*), coalesce(sum(amount), 0) FROM advance_installments WHERE payroll_month = :m" \
          " AND status = 'scheduled' AND applied_payroll_run_id IS NULL"
    with iso.connect() as c:
        assert c.execute(text(due), {"m": NOV}).one() == (1, D("1000.00"))   # November is due again, once
        assert c.execute(text(due), {"m": DEC}).one() == (1, D("1000.00"))   # December was never touched


def test_the_release_refuses_to_run_backwards(iso):
    mig(iso, PREV)
    _seed(iso)
    mig(iso, REV)
    with pytest.raises(RuntimeError, match="cannot be told apart"):
        mig(iso, PREV, down=True)
