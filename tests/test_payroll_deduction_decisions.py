"""Mo's per-line approve/cancel control on a payroll item's deduction lines (4 Dec 2026, mockup 1).

Approve records the decision and never moves money by itself; cancel keeps the line's amount for the record
and takes it out of the deduction total and the net, and needs a reason. Insurance share, taxes and the
advance deduction are deliberately outside this control.
"""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import payroll_workflow as pw
from app.models import AuditLog
from app.print_amounts import printed_pounds
from tests.test_lateness_after_draft_refresh import draft  # noqa: F401


def test_cancelling_a_line_takes_it_out_of_the_net_and_keeps_the_amount(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount, net_before = item.lateness_deduction, item.net_pay
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Late arrival was covered",
                             actor="hr")
    db.flush()
    assert item.lateness_deduction == amount          # the line keeps its figure for the record
    assert item.net_pay == printed_pounds(net_before + amount)   # and leaves the net, in whole pounds
    assert pw.deduction_decisions(item)["lateness"]["status"] == "cancelled"
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_deduction_cancelled",
                                              AuditLog.entity_id == str(item.id))).all()
    assert len(audit) == 1 and audit[0].reason == "Late arrival was covered"


def test_approving_records_the_decision_and_moves_no_money(draft):  # noqa: F811
    db, run, item, _employee = draft
    net_before = item.net_pay
    pw.decide_deduction_line(db, item, kind="lateness", approve=True, reason=None, actor="hr")
    db.flush()
    assert item.net_pay == net_before
    assert pw.deduction_decisions(item)["lateness"]["status"] == "approved"
    assert item.lateness_manual is False              # approve is not a pin


def test_cancelling_needs_a_reason(draft):  # noqa: F811
    db, run, item, _employee = draft
    with pytest.raises(ValueError, match="A reason is required to cancel a deduction."):
        pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="  ", actor="hr")


@pytest.mark.parametrize("kind", ["insurance", "taxes", "advance"])
def test_statutory_and_debt_lines_cannot_be_decided_here(draft, kind):  # noqa: F811
    db, run, item, _employee = draft
    with pytest.raises(ValueError, match="Field deduction_decisions cannot be edited."):
        pw.decide_deduction_line(db, item, kind=kind, approve=False, reason="t", actor="hr")


def test_reopening_clears_every_decision(draft):  # noqa: F811
    db, run, item, _employee = draft
    net_before = item.net_pay
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Covered", actor="hr")
    db.flush()
    run.status = "closed"
    db.commit()
    pw.reopen_payroll_run(db, run, actor="hr", reason="start over")
    db.flush()
    assert item.deduction_decisions is None
    pw.refresh_payroll_figures(db, run)
    db.flush()
    assert item.net_pay == net_before


def test_approving_leaves_every_figure_untouched_even_when_the_stored_net_is_stale(draft):  # noqa: F811
    """Approve records the decision only. It must not re-run the engine and quietly correct a stale figure."""
    db, run, item, _employee = draft
    item.net_pay = Decimal("1.23")            # deliberately stale, as if the stored figure had drifted
    db.flush()
    before = (item.net_pay, item.absence_deduction, item.lateness_deduction, item.overtime_amount)
    pw.decide_deduction_line(db, item, kind="lateness", approve=True, reason=None, actor="hr")
    db.flush()
    assert (item.net_pay, item.absence_deduction, item.lateness_deduction, item.overtime_amount) == before
    assert item.net_pay == Decimal("1.23")


def test_undoing_a_cancel_puts_the_money_back_and_the_lines_still_add_up(draft):  # noqa: F811
    """The reviewer's route-level finding: cancel 40, then approve the same line.

    Approve used to record the decision without re-running the figures, so the line counted as 40 again while the
    net still had it out - the employee was overpaid by 40 and gross minus the listed lines no longer matched the
    net. Approving a cancelled line is HR undoing that cancel, so it recomputes.
    """
    from app.report_builder import _item_earnings

    db, run, item, _employee = draft
    item.other_deductions = Decimal("40.00")
    pw.recompute_payroll_item(item, run)
    db.flush()
    net_before = item.net_pay
    pw.decide_deduction_line(db, item, kind="other", approve=False, reason="Waived", actor="hr")
    db.flush()
    assert item.net_pay == printed_pounds(net_before + Decimal("40.00"))
    pw.decide_deduction_line(db, item, kind="other", approve=True, reason=None, actor="hr")
    db.flush()
    assert item.net_pay == net_before
    listed = sum(pw.deduction_line_amounts(item).values(), Decimal("0"))
    assert printed_pounds(_item_earnings(item) - listed) == item.net_pay   # the stored net is a whole pound


def test_undoing_a_cancel_on_the_lateness_line_after_a_rule_rerun(draft):  # noqa: F811
    """The lateness figure can be re-run between the cancel and the undo; the lines must still add up to the net."""
    from app.report_builder import _item_earnings

    db, run, item, _employee = draft
    net_before = item.net_pay
    amount = Decimal(item.lateness_deduction)
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Covered", actor="hr")
    db.flush()
    assert item.net_pay == printed_pounds(net_before + amount)
    pw.refresh_payroll_figures(db, run)          # the rules own the figure again
    db.flush()
    pw.decide_deduction_line(db, item, kind="lateness", approve=True, reason=None, actor="hr")
    db.flush()
    assert item.net_pay == net_before
    listed = sum(pw.deduction_line_amounts(item).values(), Decimal("0"))
    assert printed_pounds(_item_earnings(item) - listed) == item.net_pay   # the stored net is a whole pound

