"""Item 2 evidence run on synthetic data in a disposable database: one employee, one month, earned leave,
a leave cash-out entered once, payroll sync, and a printed evidence table (run with pytest -s to see it).
With EVIDENCE_PAYSLIP_DIR set it also writes the real payslip PDFs (AR, EN, ZH); those PDFs are meant to be read
by a person and are not asserted here. The cash formula is checked only against the value 28.57 for these inputs;
no message from the owner gives that figure. Synthetic only. Not acceptance."""
from datetime import date
from decimal import Decimal
from sqlalchemy import func, select
from app.payroll_workflow import _sync_leave_cash_amount, recompute_payroll_item
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401
from tests.test_leave_cash_out import auth_of, cash, payroll


def test_evidence_table_opening_earned_cash_into_net_once(monthly):
    db, e, kinds, args = monthly
    from app.models import LeaveCashOut
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    run, item = payroll(db, e, status='draft')
    recompute_payroll_item(item, run); db.flush()
    net0 = item.net_pay
    cash(db, auth_of(args), e, kinds['W'], item, '2/7', operation='9' * 64)
    db.flush()
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, run)
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, run)   # a second sync must change nothing
    receipt = db.scalars(select(LeaveCashOut).where(LeaveCashOut.payroll_item_id == item.id)).one()
    rows = [
        ("payroll item (read from the item)", f"{item.employee_code_snapshot} / {item.department_name_snapshot} / {run.period_start:%B %Y}"),
        ("basic salary", item.base_salary), ("performance bonus", item.performance_bonus),
        ("cash-out receipts for this item (counted)", db.scalar(select(func.count()).select_from(LeaveCashOut).where(LeaveCashOut.payroll_item_id == item.id))),
        ("cash days (input of this test, entered as 2/7)", "2/7"),
        ("cash EGP = basic / 30 x days", receipt.cash_egp),
        ("payroll net before the cash line", net0),
        ("payroll net after sync (run twice)", item.net_pay),
    ]
    print("\n==== ITEM 2 EVIDENCE (synthetic data) ====")
    for k, v in rows:
        print(f"{k}: {v}")
    import os
    if os.environ.get("EVIDENCE_PAYSLIP_DIR"):   # optional: write the real payslip PDF for each language
        from datetime import datetime, timezone
        from app.payslip import build_payslip_pdf
        from app.payroll_workflow import payment_totals
        for lang in ("ar", "en", "zh"):
            pdf = build_payslip_pdf(run, item, payment_totals(db, item), datetime.now(timezone.utc), language=lang)
            open(os.path.join(os.environ["EVIDENCE_PAYSLIP_DIR"], f"payslip-{lang}.pdf"), "wb").write(pdf)
    assert receipt.cash_egp == Decimal("28.57") and item.leave_cash_amount == receipt.cash_egp
    # The cash is inside the net (rules item 1, 26 Nov 2026: Mo's «موافق» 4:32:30 م,
    # wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUyNkZCRUMyODA0ODQ4RjkwMUM1QUY5MEI0NTI0MzcA), and the net rounds to the
    # whole pound it is paid in (decision 12), so the stored net is the old net plus the cash, rounded.
    assert item.net_pay == (net0 + receipt.cash_egp).quantize(Decimal("1"))
