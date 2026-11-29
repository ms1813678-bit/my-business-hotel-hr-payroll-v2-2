"""Item 4: four payment methods on real PostgreSQL: both CHECKs, payments through the route, and the 0098 downgrade refusal."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from tests.test_g4_payroll_real_pg_chain import _run, _step  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")
ROOT = Path(__file__).resolve().parents[1]


def _defs(c):
    with c.factory() as db:
        return {r[0]: r[1] for r in db.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conname IN "
            "('ck_payroll_payments_method','ck_employee_debt_payments_method')"))}


def test_pg_both_checks_list_the_four_methods(pgapp):
    defs = _defs(pgapp)
    assert set(defs) == {"ck_payroll_payments_method", "ck_employee_debt_payments_method"}
    for d in defs.values():
        assert all(m in d for m in ("cash", "bank_transfer", "wallet", "wechat"))


def _closed(c):
    _login(c)
    run_id, tok = _run(c, 2026, 10)
    _step(c, run_id, tok, "approve", "close")
    from app.models import PayrollItem
    with c.factory() as db:
        return run_id, tok, db.scalar(select(PayrollItem.id).where(PayrollItem.payroll_run_id == run_id))


def test_pg_every_method_is_stored_and_a_fifth_is_refused(pgapp):
    from app.models import PayrollPayment
    c = pgapp
    run_id, tok, item_id = _closed(c)
    for m in ("cash", "bank_transfer", "wallet", "wechat", "card"):
        r = c.post(f"/payroll/items/{item_id}/payments", data={"csrf_token": tok, "amount": "10", "paid_date": "2026-11-05",
                   "method": m, "reference": m}, follow_redirects=False)
        assert ("error=payment" in r.headers["location"]) is (m == "card"), m
    with c.factory() as db:
        assert [p.method for p in db.scalars(select(PayrollPayment).order_by(PayrollPayment.id))] == ["cash", "bank_transfer", "wallet", "wechat"]
        with pytest.raises(IntegrityError, match="ck_payroll_payments_method"):
            db.execute(text("UPDATE payroll_payments SET method='card' WHERE method='cash'"))


def _migration():
    spec = importlib.util.spec_from_file_location("m0093", ROOT / "alembic/versions/0093_payment_methods_four.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_pg_0093_downgrade_refuses_while_wallet_or_wechat_rows_exist(pgapp):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    c = pgapp
    _closed_ = _closed(c)
    run_id, tok, item_id = _closed_
    c.post(f"/payroll/items/{item_id}/payments", data={"csrf_token": tok, "amount": "10", "paid_date": "2026-11-05",
           "method": "wallet", "reference": "w"}, follow_redirects=False)
    mod = _migration()
    eng = c.factory().get_bind()
    with eng.connect() as conn:
        tx = conn.begin()
        try:
            with Operations.context(MigrationContext.configure(conn)):
                with pytest.raises(RuntimeError, match="Refusing downgrade"):
                    mod.downgrade()
        finally:
            tx.rollback()
    with eng.connect() as conn:
        tx = conn.begin()
        try:
            conn.execute(text("DELETE FROM payroll_payments WHERE method IN ('wallet','wechat')"))
            with Operations.context(MigrationContext.configure(conn)):
                mod.downgrade()
            d = conn.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname='ck_payroll_payments_method'")).scalar_one()
            assert "wallet" not in d and "bank_transfer" in d
        finally:
            tx.rollback()
