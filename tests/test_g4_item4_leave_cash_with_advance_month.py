"""Item 4ت / 2ذ (synthetic data only, real PostgreSQL through the repo's session): one payroll item that has a
leave cash-out line AND a regular advance deduction in the same month, checked against a hand calculation.
Hand figures, March 2026: basic 3000.00, performance bonus 600.00, advance deduction 800.00
(inside the cap: 25% of (3000+600) = 900.00).
Cash-out of 2/7 of a day: (3000+600)/30 = 120.00 a day, 120 x 2/7 = 34.2857 -> 34.29, rounded once.
Net = 3000.00 + 600.00 + 34.29 - 800.00 = 2834.29. Syncing again never adds it twice."""
from datetime import date
from decimal import Decimal as D

from app.models import PayrollRun
from app.payroll_workflow import _sync_leave_cash_amount, recompute_payroll_item
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401
from tests.test_leave_cash_out import auth_of, cash, payroll


def test_net_has_cash_line_once_with_advance_deducted_in_the_same_month(monthly):
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    auth = auth_of(args)
    run, item = payroll(db, e, basic="3000.00", performance="600.00", status="draft")
    item.advance_deduction = D("800.00")
    recompute_payroll_item(item, run); db.flush()
    assert item.net_pay == D("3000.00") + D("600.00") - D("800.00")          # 2800.00 before the cash line
    cash(db, auth, e, kinds["W"], item, "2/7", operation="7" * 64)
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, run)
    assert item.leave_cash_amount == D("34.29")
    assert item.net_pay == D("2834.29")
    assert item.advance_deduction == D("800.00") and item.performance_bonus == D("600.00")
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, db.get(PayrollRun, item.payroll_run_id))
    assert item.net_pay == D("2834.29")                                       # no double count
