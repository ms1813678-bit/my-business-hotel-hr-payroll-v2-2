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
from tests.test_lateness_after_draft_refresh import draft  # noqa: F401


def test_cancelling_a_line_takes_it_out_of_the_net_and_keeps_the_amount(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount, net_before = item.lateness_deduction, item.net_pay
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Late arrival was covered",
                             actor="hr")
    db.flush()
    assert item.lateness_deduction == amount          # the line keeps its figure for the record
    assert item.net_pay == net_before + amount        # and leaves the net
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
