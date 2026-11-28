"""Item 4ب (synthetic data only): a 900 installment advance of three equal parts runs through three real
payroll runs on PostgreSQL. Hand figures, employee basic 6000: October already has 1000 advance, 300
reward-free sanction 200 is in the seed: 6000+300-1000-200-300 = 4800.00; November 6000-300 = 5700.00;
December 6000-300 = 5700.00. The advance stays "paid" until the third part is deducted."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run, _seed_month, _step  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def test_installment_advance_is_deducted_one_part_per_run_and_only_then_closed(pgapp):
    from app.models import AdvanceInstallment, AdvanceRequest, Employee, PayrollItem, PayrollRun
    c = pgapp; _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    _seed_month(c, date(2026, 12, 1), date(2026, 12, 31))
    now = datetime.utcnow()
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        a = AdvanceRequest(employee_id=emp, request_date=date(2026, 9, 16), payroll_month=date(2026, 10, 1),
                           amount=D("900.00"), salary_basis=D("6000.00"), reason="r", status="paid",
                           created_by="pg-admin", paid_by="pg-admin", paid_at=now)
        db.add(a); db.flush()
        for n, m in enumerate((10, 11, 12), start=1):
            db.add(AdvanceInstallment(advance_request_id=a.id, installment_number=n, amount=D("300.00"),
                                      payroll_month=date(2026, m, 1), scheduled_payment_date=date(2026, m, 5),
                                      status="scheduled", created_at=now))
        adv_id = a.id
        db.commit()
    expected = {10: D("4800.00"), 11: D("5700.00"), 12: D("5700.00")}
    for month in (10, 11, 12):
        run_id, tok = _run(c, 2026, month)
        with c.factory() as db:
            item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
            assert item.net_pay == expected[month]
        _step(c, run_id, tok, "approve", "close")
        with c.factory() as db:
            parts = db.scalars(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == adv_id)
                               .order_by(AdvanceInstallment.installment_number)).all()
            assert [p.status for p in parts] == ["applied"] * month_index(month) + ["scheduled"] * (3 - month_index(month))
            assert db.get(AdvanceRequest, adv_id).status == ("deducted" if month == 12 else "paid")
            assert db.get(PayrollRun, run_id).status == "closed"


def month_index(month):
    return month - 9
