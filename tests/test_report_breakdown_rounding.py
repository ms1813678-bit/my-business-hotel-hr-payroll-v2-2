"""The payroll report's breakdown prints whole pounds line by line and reads across to the printed net.

Found on 615f2ab8 by a reviewer: the screen printed the overtime line as 1,312.50 beside a printed total of 3,813, while the
PDF and the workbook rounded each line, so the same report came out in two shapes and one of them broke the hotel owner's
rule that printed amounts carry no piastres (6 Dec 2026). The rounding now happens once, in `_payroll_breakdown`, and the
difference it leaves is its own signed «فرق التقريب» line, the way the payslip and the register print it.

The limit is the payslip's own: each line that prints and carries an amount can be off by half a pound, so rounding can
explain at most half the number of such lines. A zero line adds no error, and the net is not a summand.
"""
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from app.print_amounts import printed_pounds
from app.report_builder import (PAYROLL_BREAKDOWN_DEFS, ReportBreakdownDoesNotAddUp, _breakdown_amounts,
                                _fmt_number, _lines_carrying_an_amount, _payroll_breakdown, breakdown_rounding)

MONEY = ("base_salary", "attendance_bonus", "performance_bonus", "occupancy_bonus", "overtime_amount", "other_bonus",
         "staff_reward_amount", "leave_cash_amount", "carried_in_deduction", "absence_deduction", "lateness_deduction",
         "insurance_share", "taxes", "other_deductions", "advance_deduction", "staff_sanction_amount", "net_pay",
         "carried_out_amount")
GAP = "فرق التقريب"
NET = "صافي الراتب"


def item(catalog="0", **amounts):
    values = {name: D("0") for name in MONEY}
    values.update({name: D(str(value)) for name, value in amounts.items()})
    return SimpleNamespace(_allowance_snapshot=D(catalog), deduction_decisions_json=None, **values)


def exact_net(subject):
    earned = sum((getattr(subject, key) for key, _, deduction in PAYROLL_BREAKDOWN_DEFS
                  if key not in ("net_pay", "rounding_gap", "catalog_allowances") and not deduction), D(0)) + subject._allowance_snapshot
    spent = sum((getattr(subject, key) for key, _, deduction in PAYROLL_BREAKDOWN_DEFS if deduction), D(0))
    return earned - spent


def lines_of(rows):
    by_label = {label: value for label, value, _ in rows}
    signed = sum((-value if deduction else value for label, value, deduction in rows if label not in (NET,)), D(0))
    return by_label, signed


def test_overtime_1312_50_prints_without_piastres_and_the_lines_read_across_to_the_net():
    subject = item(catalog="2500.00", base_salary="1000", overtime_amount="1312.50", other_bonus="0.50")
    subject.net_pay = exact_net(subject)
    rows = _payroll_breakdown([subject])
    by_label, signed = lines_of(rows)
    assert by_label["الوقت الإضافي"] == D("1313")
    assert all(value == value.to_integral_value() for _, value, _ in rows)
    assert all("." not in _fmt_number(value) for _, value, _ in rows)
    # lines + gap = printed net, exactly
    assert signed == by_label[NET] == printed_pounds(subject.net_pay)


def test_the_gap_line_is_the_printed_net_minus_the_printed_lines_not_a_second_calculation():
    subject = item(base_salary="1000", overtime_amount="1312.50", other_bonus="0.50")
    subject.net_pay = exact_net(subject)
    rows = _payroll_breakdown([subject])
    printed_lines = sum((-printed_pounds(getattr(subject, key)) if deduction else printed_pounds(getattr(subject, key))
                         for key, _, deduction in PAYROLL_BREAKDOWN_DEFS
                         if key not in ("net_pay", "rounding_gap", "catalog_allowances")), D(0))
    gap = dict((label, value) for label, value, _ in rows)[GAP]
    assert gap == printed_pounds(subject.net_pay) - printed_lines
    assert gap == printed_pounds(exact_net(subject)) - printed_lines
    assert gap == D("-1")  # 1313 + 1 printed against a net of 2313


@pytest.mark.parametrize("lines", range(1, 10))
def test_the_gap_never_exceeds_half_the_lines_that_print(lines):
    """The worst case for rounding up: every line is x.50. The limit is the number of lines carrying an amount, halved."""
    names = ["base_salary", "attendance_bonus", "performance_bonus", "occupancy_bonus", "overtime_amount", "other_bonus",
             "staff_reward_amount", "leave_cash_amount", "taxes"][:lines]
    subject = item(**{name: "100.50" for name in names})
    subject.net_pay = exact_net(subject)
    gap, limit = breakdown_rounding(_breakdown_amounts([subject]), _lines_carrying_an_amount(_breakdown_amounts([subject])), D(0))
    assert limit == D(lines) / 2
    assert abs(gap) <= limit, (gap, limit)


def test_two_runs_are_added_up_exactly_and_rounded_once_so_their_rounding_does_not_stack():
    """Two runs of 100.50 each add to 201 exactly: a report that rounded each run first would print 202 and invent a gap."""
    runs = [item(base_salary="100.50", other_bonus="100.50", net_pay="201") for _ in range(2)]
    amounts = _breakdown_amounts(runs)
    gap, limit = breakdown_rounding(amounts, _lines_carrying_an_amount(amounts), D(0))
    assert amounts["base_salary"] == D("201")
    assert (gap, limit) == (D("0"), D("1"))


def test_a_net_that_disagrees_with_its_own_lines_refuses_instead_of_printing_a_rounding_line():
    subject = item(base_salary="1000", net_pay="5000")
    with pytest.raises(ReportBreakdownDoesNotAddUp):
        _payroll_breakdown([subject])


def test_a_carried_shortfall_is_never_called_rounding():
    subject = item(base_salary="1000", absence_deduction="1001", carried_out_amount="1")
    subject.net_pay = D("0")
    rows = _payroll_breakdown([subject])
    assert dict((label, value) for label, value, _ in rows)[GAP] == D("0")


def test_the_breakdown_keeps_one_row_per_definition_so_the_workbook_columns_line_up():
    rows = _payroll_breakdown([item(base_salary="1000", net_pay="1000")])
    assert [label for label, _, _ in rows] == [label for _, label, _ in PAYROLL_BREAKDOWN_DEFS]
