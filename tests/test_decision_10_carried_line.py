"""Decision 10: the amount a month could not deduct is shown as its own line, in Arabic, English and Chinese.

Real PG, py3.11. Synthetic data only. November deducts a 7000 installment from a 6000 basic, so net is held at
zero and 1000.00 carries to December; that 1000.00 is the figure these screens must show.
"""
import subprocess
import tempfile
import unicodedata
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run, _seed_month, _step
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")

CARRIED_LABEL = "مرحَّل إلى الشهر التالي"


def _pdf_text(client, url):
    response = client.get(url)
    assert response.status_code == 200 and response.content[:4] == b"%PDF"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "document.pdf"
        path.write_bytes(response.content)
        out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        assert out.returncode == 0, out.stderr
        # pdftotext gives Arabic in presentation forms, so a plain "صفر" would never match the printed word.
        return unicodedata.normalize("NFKC", out.stdout)


def _xlsx_values(client, url):
    response = client.get(url)
    assert response.status_code == 200 and response.content[:2] == b"PK"
    from io import BytesIO
    from openpyxl import load_workbook
    sheet = load_workbook(BytesIO(response.content), data_only=True).worksheets[0]
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def test_decision_10_carried_line_on_the_run_page_payslip_register_and_summary(pgapp):
    from app.models import PayrollItem, PayrollRun, utcnow
    from app.report_builder import _payroll_totals

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30), advance="7000.00")
    oct_id, tok = _run(c, 2026, 10)
    _step(c, oct_id, tok, "approve", "close")
    nov_id, tok = _run(c, 2026, 11)
    _step(c, nov_id, tok, "approve", "close")

    with c.factory() as db:
        run = db.get(PayrollRun, nov_id)
        run.finance_ready_at = utcnow()
        run.register_approved_at = utcnow()
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == nov_id))
        item_id, employee_id = item.id, item.employee_id
        db.commit()
        assert (item.net_pay, item.carried_out_amount) == (D("0.00"), D("1000.00"))
        totals = _payroll_totals(db, [employee_id], date(2026, 11, 1), date(2026, 11, 30))

    # The report summary reads this total and prints it as its own line, outside the net.
    assert totals["carried_out"] == D("1000.00")

    page = c.get(f"/payroll/runs/{nov_id}").text
    assert CARRIED_LABEL in page
    assert "1,000.00" in page

    slip = _pdf_text(c, f"/payroll/runs/{nov_id}/items/{item_id}/payslip.pdf")
    assert "1000" in slip.replace(",", "")
    # The net line never prints a negative figure, and the words say zero, the same on both sheets.
    assert "-1000" not in slip.replace(",", "").replace(" ", "")
    assert "صفر" in slip
    sheet = _xlsx_values(c, f"/payroll/runs/{nov_id}/items/{item_id}/payslip.xlsx")
    net_rows = [row for row in sheet if row and row[0] == "صافي المستحق"]
    assert net_rows and net_rows[0][1] == 0, net_rows
    assert not any(isinstance(v, (int, float)) and v < 0 for row in sheet for v in row), sheet
    assert any(row and "صفر" in str(row[0]) for row in sheet), sheet
    register = _pdf_text(c, f"/payroll/runs/{nov_id}/register.pdf")
    assert "1000" in register.replace(",", "")

    for lang, label in (("en", "Carried to next month"), ("zh", "结转至下月")):
        c.get(f"/language/{lang}", headers={"referer": f"http://testserver/payroll/runs/{nov_id}"},
              follow_redirects=False)
        page = c.get(f"/payroll/runs/{nov_id}").text
        assert label in page, lang
        assert CARRIED_LABEL not in page, lang
    c.get("/language/ar", headers={"referer": f"http://testserver/payroll/runs/{nov_id}"}, follow_redirects=False)


def test_decision_10_nothing_is_shown_when_no_amount_carries(pgapp):
    from app.models import PayrollItem, PayrollRun, utcnow

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)
    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        run.finance_ready_at = utcnow()
        run.register_approved_at = utcnow()
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        item_id = item.id
        db.commit()
        assert item.carried_out_amount == D("0.00")
    assert CARRIED_LABEL not in c.get(f"/payroll/runs/{run_id}").text
    # The register still renders; with nothing carried there is no carried column to fill.
    assert _pdf_text(c, f"/payroll/runs/{run_id}/register.pdf").strip()


def test_the_card_earnings_hold_the_cash_and_read_across_to_the_net(pgapp):
    """The run page's own card: earnings minus deductions equals the net it prints, with the cash inside both.

    The earlier version of this test set `leave_cash_amount` and then read the stored `net_pay` without recomputing, so
    it compared the page against a net that did not hold the cash and stayed green while the card left the cash out of
    its earnings (10 Dec 2026: a test that compares a function with itself protects nothing). This one recomputes
    the item first, so the net the page prints is the net the cash is in, and then adds up the figures as drawn.
    """
    import re

    from app.models import PayrollItem, PayrollRun
    from app.payroll_workflow import recompute_payroll_item

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    oct_id, tok = _run(c, 2026, 10)
    _step(c, oct_id, tok, "approve", "close")
    nov_id, tok = _run(c, 2026, 11)
    _step(c, nov_id, tok, "approve", "close")
    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == nov_id))
        item.leave_cash_amount = D("500.00")
        recompute_payroll_item(item, db.get(PayrollRun, nov_id))
        stored_net = D(item.net_pay)
        db.commit()

    page = c.get(f"/payroll/runs/{nov_id}").text
    card = page[page.index("payroll-card-figures"):page.index("payroll-card-actions")]
    # The deductions figure is a link to the deduction detail page (10 Dec 2026), so the value sits inside an
    # anchor on that one row: the pattern accepts the wrapper instead of losing the row it has to add up.
    # `<bdi>` carries a data-printed marker on the rows the printed sheet also has, so the pattern allows attributes.
    figures = dict(re.findall(r"<dt>([^<]+)</dt><dd[^>]*>(?:<strong>)?(?:<a[^>]*>)?<bdi[^>]*>([^<]+)</bdi>", card))

    def money(text):
        return D(text.replace(",", ""))

    # An approved, closed run prints whole pounds (the printed rule), so the card's figures are read through the
    # same rounding the screen uses instead of comparing against the stored piastres (11 Dec 2026).
    from app.print_amounts import printed_total

    printed_net = printed_total([stored_net])
    assert figures["بدل رصيد الإجازات"] == "500"
    assert money(figures["الصافي"]) == printed_net                      # the card's net is the stored net
    assert money(figures["المستحقات"]) - money(figures["الخصومات"]) == printed_net   # and it reads across
    # And the cash is inside the earnings, not beside them: take it out and the card falls exactly 500 short.
    assert money(figures["المستحقات"]) - money(figures["بدل رصيد الإجازات"]) - money(figures["الخصومات"]) == printed_net - D("500")


def test_the_report_prints_the_stored_net_with_the_carry_beside_it(pgapp):
    """REPORT-1 (9 Dec 2026, R-O3: decision 2 of 8 Dec is in force - printed = stored = paid).

    The report rewrote each row's net as printed earnings minus printed deductions and printed the carry as the
    remainder. Here the stored net is 0.00 and 1,000.00 carries, so the rewritten row printed a net of -1,000 while the
    payslip and the register printed 0 with the carry beside it, and the previous-month comparison used the stored
    figure anyway. One page held two different nets.
    """
    from app.models import PayrollItem, PayrollRun, utcnow
    from app.report_builder import ReportSelection, _build_payroll_result

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30), advance="7000.00")
    oct_id, tok = _run(c, 2026, 10)
    _step(c, oct_id, tok, "approve", "close")
    nov_id, tok = _run(c, 2026, 11)
    _step(c, nov_id, tok, "approve", "close")

    with c.factory() as db:
        run = db.get(PayrollRun, nov_id)
        run.finance_ready_at = utcnow()
        run.register_approved_at = utcnow()
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == nov_id))
        db.commit()
        stored = (item.net_pay, item.carried_out_amount)
        result = _build_payroll_result(
            db, ReportSelection(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30), approved_only=True),
            date(2026, 11, 1), date(2026, 11, 30))

    assert stored == (D("0.00"), D("1000.00")), stored
    row = next(row for group in result.groups for row in group.get("rows", ()))
    assert row["pay_net"] == D("0.00"), row          # the stored net, never a rewritten -1,000
    assert row["pay_carried_out"] == D("1000.00"), row
    # The carry is part of the row's arithmetic, not rounding: adding it here printed 2,000 of "rounding difference" on
    # a payroll with no rounding in it at all, beside a carried line of 1,000 (reviewer, 9 Dec 2026).
    assert row["pay_gap"] == D("0"), row
    assert "pay_gap" not in [key for key, _, _ in result.columns], result.columns


def test_the_piastre_net_prints_whole_and_the_row_closes_with_the_gap_column(pgapp):
    """9 Dec 2026 07:31 (item 3): 6,000.40 plus 100.30 prints a net of 6,101 and the row closes.

    Each money line rounds to whole pounds, so those two lines print 6,000 and 100 while the stored net of 6,100.70
    prints 6,101. The printed row was therefore a pound short of its own printed net with nothing to explain it. The
    rounding gap now has its own column, placed inside its own group the way the register prints it, and the row reads
    across: printed earnings - printed deductions - carried + gap = printed net.
    """
    from io import BytesIO

    from openpyxl import load_workbook
    from sqlalchemy import Numeric, delete

    from app.models import PayrollItem, PayrollItemAllowance, PayrollRun, utcnow
    from app.report_builder import ReportSelection, _build_payroll_result, build_custom_workbook

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    oct_id, tok = _run(c, 2026, 10)
    _step(c, oct_id, tok, "approve", "close")
    nov_id, tok = _run(c, 2026, 11)
    _step(c, nov_id, tok, "approve", "close")

    selection = ReportSelection(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30), approved_only=True)
    with c.factory() as db:
        run = db.get(PayrollRun, nov_id)
        run.finance_ready_at = utcnow()
        run.register_approved_at = utcnow()
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == nov_id))
        # The stored row the reviewer described: a basic of 6,000.40 and an attendance bonus of 100.30, so the stored
        # net is 6,100.70. Every other money component is cleared so the row has exactly those two printed earning
        # lines. The hours and days columns keep their values: daily_hours has a > 0 constraint.
        db.execute(delete(PayrollItemAllowance).where(PayrollItemAllowance.payroll_item_id == item.id))
        for column in PayrollItem.__table__.columns:
            if isinstance(column.type, Numeric) and column.key not in {"daily_hours", "overtime_hours", "absence_days"}:
                setattr(item, column.key, D("0.00"))
        item.base_salary = D("6000.40")
        item.attendance_bonus = D("100.30")
        item.net_pay = D("6100.70")
        db.commit()
        db.expire_all()   # the allowance rows were deleted behind the relationship's back
        result = _build_payroll_result(db, selection, date(2026, 11, 1), date(2026, 11, 30))
        workbook = build_custom_workbook(db, selection)

    row = next(row for group in result.groups for row in group.get("rows", ()))
    keys = [key for key, _, _ in result.columns]
    assert (row["pay_basic"], row["pay_allowances"]) == (D("6000"), D("100")), row
    assert row["pay_net"] == D("6101"), row                       # the stored 6,100.70 prints whole
    assert row["pay_gap"] == D("1"), row
    assert "pay_gap" in keys, keys
    assert keys.index("pay_gap") == keys.index("pay_net") - 1, keys   # inside the group, before the net
    assert "pay_carried_out" not in keys, keys                    # nothing carried, so no empty column
    assert (row["pay_basic"] + row["pay_allowances"] - row["pay_deductions"] - row["pay_advances"]
            - row["pay_carried_out"] + row["pay_gap"]) == row["pay_net"], row
    assert result.totals["pay_net"] == D("6101"), result.totals
    assert ("فرق التقريب", "1 ج.م") in result.summary, result.summary

    sheet = load_workbook(BytesIO(workbook), data_only=True).worksheets[0]
    printed = [list(values) for values in sheet.iter_rows(values_only=True)]
    header = next(values for values in printed if "فرق التقريب" in [str(cell) for cell in values])
    gap_at = [str(cell) for cell in header].index("فرق التقريب")
    net_at = [str(cell) for cell in header].index("صافي الراتب")
    body = next(values for values in printed if values and values[net_at] == 6101)
    assert body[gap_at] == 1, body
