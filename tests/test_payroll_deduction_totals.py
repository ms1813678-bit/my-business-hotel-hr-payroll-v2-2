"""A cancelled deduction line must leave every total, not only the net (Main, 4 Dec 2026).

Cancelling used to reach the net through recompute_payroll_item alone: the payslip, the register, the reports,
the pre-payroll review, the run screen's financials and the assistant's payroll report each summed the stored
column and counted the cancelled money a second time. Every one of them now reads the one helper,
payroll_workflow.deduction_line_amount(s).
"""
from decimal import Decimal

from app import payroll_register
from app import payroll_workflow as pw
from app import pre_payroll_review, report_builder
from app.payslip import deduction_lines
from tests.test_lateness_after_draft_refresh import draft  # noqa: F401

LATENESS = "خصم تأخير/انصراف مبكر"
LATENESS_CANCELLED = "خصم تأخير/انصراف مبكر (ملغى)"


def _arabic(text):
    """The payslip labels are authored in Arabic; the Arabic page shows the key itself."""
    return text


def _dec(value):
    return Decimal(str(value or 0))


def _stored_total(item):
    return sum((_dec(getattr(item, column)) for column in (
        "absence_deduction", "lateness_deduction", "insurance_share", "taxes", "other_deductions",
        "advance_deduction", "staff_sanction_amount", "carried_in_deduction",
    )), Decimal("0"))


def _cancel_lateness(db, item):
    amount = _dec(item.lateness_deduction)
    assert amount > 0
    pw.decide_deduction_line(db, item, kind="lateness", approve=False, reason="Covered by HR", actor="hr")
    db.flush()
    return amount


def test_the_payslip_lists_a_cancelled_line_at_zero_and_the_lines_add_up_to_the_net(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount = _cancel_lateness(db, item)
    lines = deduction_lines(item, _arabic)
    assert (LATENESS_CANCELLED, Decimal("0.00")) in lines
    assert (LATENESS, amount) not in lines            # the old figure is not printed as money taken
    assert item.lateness_deduction == amount          # the item keeps the figure for the record
    listed = sum((value for _label, value in lines), Decimal("0"))
    assert item.net_pay == report_builder._item_earnings(item) - listed


def test_the_register_prints_and_totals_a_cancelled_line_at_zero(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount = _cancel_lateness(db, item)
    getters = {key: getter for key, _label, getter in payroll_register.DEDUCTION_COLUMNS}
    assert getters["lateness"](item) == Decimal("0.00")
    total = sum((getter(item) for _key, _label, getter in payroll_register.DEDUCTION_COLUMNS), Decimal("0"))
    assert item.net_pay == report_builder._item_earnings(item) - total
    assert item.lateness_deduction == amount


def test_report_and_review_totals_leave_the_cancelled_line_out(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount = _cancel_lateness(db, item)
    stored = _stored_total(item)
    assert report_builder._item_deductions(item) == stored - amount
    assert pre_payroll_review._reviewable_deductions(item) == (
        _dec(item.absence_deduction) + _dec(item.staff_sanction_amount) + _dec(item.other_deductions)
    )


def test_the_net_and_every_total_read_the_same_helper(draft):  # noqa: F811
    db, run, item, _employee = draft
    amount = _cancel_lateness(db, item)
    effective = pw.deduction_line_amounts(item)
    assert effective["lateness_deduction"] == Decimal("0.00")
    assert sum(effective.values(), Decimal("0")) == _stored_total(item) - amount
    assert item.net_pay == report_builder._item_earnings(item) - sum(effective.values(), Decimal("0"))


def test_a_simulation_preview_keeps_the_recorded_decisions(draft):  # noqa: F811
    from app import payroll_simulation

    assert "deduction_decisions" in payroll_simulation._ITEM_FIELDS
