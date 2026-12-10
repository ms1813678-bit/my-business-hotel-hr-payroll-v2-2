"""Group 4 / 4ب: regular-advance cap = 25% of BASIC only; a performance bonus never changes it (owner answer "1",
29 Nov 2026 12:41:54). SQLite stand-in DB like the g4 advance characterization tests."""
from datetime import date
from decimal import Decimal as D

import pytest

import app.advance_workflow as aw
from app.models import PayrollItem, PayrollRun
from tests.test_g4_payroll_advance_characterization import db, mk  # noqa: F401


def month_item(db, performance, start=date(2026, 11, 1), employee_id=1):
    run = PayrollRun(period_start=start, period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                     status="draft", created_by="t")
    db.add(run); db.flush()
    db.add(PayrollItem(payroll_run_id=run.id, employee_id=employee_id, employee_code_snapshot="E1",
                       employee_name_snapshot="A", department_name_snapshot="d", position_snapshot="p",
                       salary_basis=D("6000"), base_salary=D("6000"), daily_hours=D("8"),
                       performance_bonus=D(performance), net_pay=D("0"), overtime_amount=D("0")))
    db.flush()


def test_no_month_item_means_basic_only(db):
    mk(db, "1500.00")
    with pytest.raises(ValueError, match="limit is 1500.00"):
        mk(db, "0.01")


def test_month_item_performance_bonus_does_not_change_cap(db):
    month_item(db, "600.00")                       # 6000*25% = 1500, the 600 bonus is ignored
    mk(db, "1500.00")
    with pytest.raises(ValueError, match="limit is 1500.00"):
        mk(db, "0.01")


def test_other_months_item_is_ignored_and_over_cap_by_a_cent_refused(db):
    month_item(db, "600.00", start=date(2026, 10, 1))
    with pytest.raises(ValueError, match="limit is 1500.00"):
        mk(db, "1500.01")


def test_approval_rechecks_with_same_basis(db):
    month_item(db, "600.00")
    req = mk(db, "1500.00")
    aw.approve_advance(db, req, "hr")              # same basis at approval: no refusal
    assert req.status == "approved"


# An installment advance (1-36 months) is deliberately outside the 25% cap and stays that way: rules item 4,
# Mo's recorded decision 28 Nov 2026 16:32 «Installment advances (1-36 months, outside the 25% cap) stay».
# A test here used to assert the opposite, from a general "do the right thing" answer rather than a recorded
# decision (Main, 10 Dec 2026).
