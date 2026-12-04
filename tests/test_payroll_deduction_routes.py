"""The run screen's approve and cancel controls for a deduction line (Mo, 4 Dec 2026, mockup 1).

Same gate as editing the item by hand, the cancelled line stays on the screen at zero with its reason, and the
amount it took out of the net comes back.
"""
from decimal import Decimal

from sqlalchemy import select

from app.models import PayrollItem, PayrollRun
from tests.test_payroll_routes import (  # noqa: F401
    create_test_payroll_run, csrf, login, payroll_client)


def _draft_item(c):
    login(c)
    run_id = create_test_payroll_run(c)
    tok = csrf(c.get(f"/payroll/runs/{run_id}"))
    with c.test_session_factory() as db:
        from app.payroll_workflow import recompute_payroll_item
        item = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)).first()
        item.other_deductions = Decimal("40.00")
        recompute_payroll_item(item, db.get(PayrollRun, run_id))   # the figure is in the net before the test
        db.commit()
        return run_id, item.id, tok


def test_cancelling_a_line_from_the_run_screen_keeps_it_visible_at_zero(payroll_client):
    c = payroll_client
    run_id, item_id, tok = _draft_item(c)
    assert "اعتماد الخصومات وإلغاؤها" in c.get(f"/payroll/runs/{run_id}").text
    with c.test_session_factory() as db:
        net_before = db.get(PayrollItem, item_id).net_pay

    r = c.post(f"/payroll/items/{item_id}/deductions/other/cancel",
               data={"csrf_token": tok, "reason": "Waived by HR"}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]

    page = c.get(f"/payroll/runs/{run_id}").text
    assert "Waived by HR" in page and "ملغى" in page
    with c.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item.other_deductions == Decimal("40.00")            # the record keeps the figure
        assert item.net_pay == net_before + Decimal("40.00")        # and it leaves the net


def test_cancelling_needs_a_reason_and_approving_moves_no_money(payroll_client):
    c = payroll_client
    run_id, item_id, tok = _draft_item(c)
    r = c.post(f"/payroll/items/{item_id}/deductions/other/cancel",
               data={"csrf_token": tok, "reason": " "}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    with c.test_session_factory() as db:
        net_before = db.get(PayrollItem, item_id).net_pay

    r = c.post(f"/payroll/items/{item_id}/deductions/other/approve",
               data={"csrf_token": tok}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]
    with c.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item.net_pay == net_before
        assert "approved" in item.deduction_decisions
    assert "معتمد" in c.get(f"/payroll/runs/{run_id}").text


def test_the_statutory_lines_have_no_control_on_the_screen(payroll_client):
    c = payroll_client
    run_id, item_id, tok = _draft_item(c)
    for kind in ("insurance", "taxes", "advance"):
        r = c.post(f"/payroll/items/{item_id}/deductions/{kind}/cancel",
                   data={"csrf_token": tok, "reason": "x"}, follow_redirects=False)
        assert "error=" in r.headers["location"]
