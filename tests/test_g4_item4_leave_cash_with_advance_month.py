"""Item 4ت / 2ذ (synthetic data only, real PostgreSQL through the repo's session): one payroll item that has a
leave cash-out line AND a regular advance deduction in the same month, checked against a hand calculation.
Hand figures, March 2026: basic 3000.00, performance bonus 600.00, advance deduction 700.00
(inside the cap: 25% of 3000 = 750.00).
Cash-out of 2/7 of a day: 3000/30 = 100.00 a day (basic only, no bonus), 100 x 2/7 = 28.5714 -> 28.57, rounded once.
Net = 3000.00 + 600.00 + 28.57 - 700.00 = 2928.57. Syncing again never adds it twice."""
from datetime import date
from decimal import Decimal as D

from app.models import PayrollRun
from app.payroll_workflow import _sync_leave_cash_amount, recompute_payroll_item
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401
from tests.test_leave_cash_out import auth_of, cash, payroll


def test_net_has_cash_line_once_with_advance_deducted_in_the_same_month(monthly):
    """The cash line is its own line and it is inside the net (rules item 1, Mo's explicit approval 28 Nov 2026 16:32,
    wamid ...MEI0NTI0MzcA). It used to sit outside the net, which left it printed under a net that payment_totals()
    then refused to pay (Main, 10 Dec 2026)."""
    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    auth = auth_of(args)
    run, item = payroll(db, e, basic="3000.00", performance="600.00", status="draft")
    item.advance_deduction = D("700.00")
    recompute_payroll_item(item, run); db.flush()
    assert item.net_pay == D("3000.00") + D("600.00") - D("700.00")          # 2900.00 before the cash line
    cash(db, auth, e, kinds["W"], item, "2/7", operation="7" * 64)
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, run)
    assert item.leave_cash_amount == D("28.57")
    assert item.net_pay == D("2929.00")          # 2900 salary net + the 28.57 cash line, rounded to whole pounds
    assert item.advance_deduction == D("700.00") and item.performance_bonus == D("600.00")
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, db.get(PayrollRun, item.payroll_run_id))
    assert item.net_pay == D("2929.00") and item.leave_cash_amount == D("28.57")   # no double count


def test_the_article_125_warning_is_judged_on_the_year_the_cash_draws_from(monthly):
    """A payment made in January against days earned in the year that ended is judged on that year.

    The routes passed no source year, so the warning read the payment year: a January 2027 cash-out for 2026 days was
    judged on 2027's empty year and raised both article 125 warnings with no cause, and the audit recorded
    leave_year=2027 (reviewer 3 through Main, 8 Dec 2026).
    """
    from app.article_125 import cash_out_year, drawn_year
    from app.leave_cash_out import drawn_source_year

    db, e, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    auth = auth_of(args)
    run, item = payroll(db, e, basic="3000.00", performance="600.00", status="draft")
    recompute_payroll_item(item, run); db.flush()
    cash(db, auth, e, kinds["W"], item, "2/7", operation="8" * 64)

    # The released balance was earned in 2026, so January 2027 is judged on 2026, and the audit line records that year.
    assert drawn_source_year(db, employee_id=e.id, leave_type_id=kinds["W"]) == 2026
    assert cash_out_year(db, e.id, kinds["W"], date(2027, 1, 10)) == 2026
    # The fallback still holds when nothing in the ledger names a year: the payment year is used.
    assert drawn_year(date(2027, 1, 10)) == 2027
