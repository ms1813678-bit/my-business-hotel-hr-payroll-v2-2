"""A decision records the amount it was made on, and a later move is audited, not silent (Main, 4 Dec 2026).

The record of what HR cancelled has to say which amount that was. When a rule re-run or a new absence day moves
the live figure, the stored amount follows it and the audit log says "cancelled amount changed from X to Y". A
cancelled line still reads zero in every total, whatever the amount now is.
"""
import json
from decimal import Decimal

from sqlalchemy import select

from app import payroll_workflow as pw
from app.models import AuditLog
from tests.test_lateness_after_draft_refresh import draft  # noqa: F401
from tests.test_payroll_routes import payroll_client  # noqa: F401


def _decisions(item):
    return json.loads(item.deduction_decisions)


def test_a_decision_records_the_amount_it_was_made_on(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount = Decimal(item.lateness_deduction)
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Covered", actor="hr")
    db.flush()
    assert _decisions(item)["lateness"]["amount"] == str(amount)
    assert pw.deduction_line_amount(item, "lateness_deduction") == Decimal("0.00")


def test_an_approved_decision_records_the_amount_it_approved(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount = Decimal(item.lateness_deduction)
    net_before = item.net_pay
    pw.decide_deduction_line(db, item, kind="lateness", approve=True, reason=None, actor="hr")
    db.flush()
    assert _decisions(item)["lateness"]["amount"] == str(amount)
    assert item.net_pay == net_before                 # approve records the decision and moves no money


def test_a_cancelled_amount_that_moves_is_audited_and_still_leaves_the_net_alone(draft):  # noqa: F811
    db, run, item, _employee = draft
    item.other_deductions = Decimal("50.00")
    pw.recompute_payroll_item(item, run)
    db.flush()
    pw.decide_deduction_line(db, item, kind="other", approve=False, reason="Waived by HR", actor="hr")
    db.flush()
    assert _decisions(item)["other"]["amount"] == "50.00"
    net_before = item.net_pay

    item.other_deductions = Decimal("80.00")          # the live figure moves after the decision
    pw.refresh_payroll_figures(db, run)
    db.flush()

    assert _decisions(item)["other"]["amount"] == "80.00"
    assert pw.deduction_line_amount(item, "other_deductions") == Decimal("0.00")
    assert item.net_pay == net_before                 # the cancelled line still leaves the net alone
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_deduction_amount_changed")).all()
    assert [row.reason for row in rows] == ["cancelled amount changed from 50.00 to 80.00"]
    assert rows[0].actor == "system"


def test_an_unmoved_amount_writes_no_audit_row(draft):  # noqa: F811
    db, run, item, _employee = draft
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Covered", actor="hr")
    db.flush()
    pw.refresh_payroll_figures(db, run)
    db.flush()
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_deduction_amount_changed")).all()
    assert rows == []


def test_reopening_writes_one_audit_row_for_each_cleared_decision(draft):  # noqa: F811
    db, run, item, _employee = draft
    item.other_deductions = Decimal("40.00")
    pw.recompute_payroll_item(item, run)
    db.flush()
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Covered", actor="hr")
    pw.decide_deduction_line(db, item, kind="other", approve=True, reason=None, actor="hr")
    db.flush()
    run.status = "closed"
    db.commit()
    pw.reopen_payroll_run(db, run, actor="hr", reason="start over")
    db.flush()
    assert item.deduction_decisions is None
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_deduction_decision_cleared")).all()
    assert len(rows) == 2
    cleared = sorted(json.loads(row.old_value).popitem()[0] for row in rows)
    assert cleared == ["lateness", "other"]
    assert {row.reason for row in rows} == {"start over"}


def test_a_typed_edit_after_a_cancel_moves_the_recorded_amount(payroll_client):
    """The reviewer's repro: other_deductions 50, cancel, then type 80 - the record must say 80, not 50."""
    from sqlalchemy import select as _select
    from app.models import PayrollItem, PayrollRun
    from tests.test_payroll_routes import create_test_payroll_run, csrf, login

    c = payroll_client
    login(c)
    run_id = create_test_payroll_run(c)
    tok = csrf(c.get(f"/payroll/runs/{run_id}"))
    with c.test_session_factory() as db:
        item = db.scalars(_select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)).first()
        item.other_deductions = Decimal("50.00")
        pw.recompute_payroll_item(item, db.get(PayrollRun, run_id))
        db.commit()
        item_id = item.id
    assert c.post(f"/payroll/items/{item_id}/deductions/other/cancel",
                  data={"csrf_token": tok, "reason": "Waived"}, follow_redirects=False).status_code == 303
    assert c.post(f"/payroll/items/{item_id}/update",
                  data={"csrf_token": tok, "other_deductions": "80.00"}, follow_redirects=False).status_code == 303
    with c.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert _decisions(item)["other"]["amount"] == "80.00"
        assert pw.deduction_line_amount(item, "other_deductions") == Decimal("0.00")
        rows = db.scalars(_select(AuditLog).where(AuditLog.action == "payroll_deduction_amount_changed")).all()
        assert [row.reason for row in rows] == ["cancelled amount changed from 50.00 to 80.00"]
