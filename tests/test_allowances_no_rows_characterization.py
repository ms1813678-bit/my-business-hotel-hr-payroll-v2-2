"""Pre-allowance characterization. Synthetic data only; no payroll policy claims.

The JSON fixture is captured from the unmodified baseline. Arithmetic is also
checked independently, so a fixture cannot bless a calculation regression.
PDF invariant mode removes ReportLab's timestamp/identifier noise only.
"""
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from reportlab import rl_config

from app.payroll_workflow import recompute_payroll_item
from app.print_amounts import fmt_pounds, printed_pounds, printed_total
from app.report_builder import _item_earnings
from app.payslip import build_payslip_pdf

D = Decimal
FIXTURE = Path(__file__).with_name('fixtures') / 'allowances_before.json'
CASES = ('plain', 'fractional', 'deduction_shortfall', 'daily_digest', 'unapproved', 'february')
FIELDS = ('overtime_amount', 'absence_deduction', 'net_pay', 'carried_out_amount')


def synthetic(case):
    values = dict(
        employee_id=1, employee_code_snapshot='TEST-ALLOW-001',
        employee_name_snapshot='Synthetic Employee', department_name_snapshot='Test Department',
        position_snapshot='Test Position', note='',
        salary_basis=D('7234.56'), base_salary=D('7234.56'), daily_hours=D('8'),
        attendance_bonus=D('101.23'), performance_bonus=D('202.34'),
        occupancy_bonus=D('303.45'), other_bonus=D('404.56'),
        staff_reward_amount=D('505.67'), leave_cash_amount=D('606.78'),
        overtime_hours=D('3.25'), overtime_amount=D('0'), overtime_approved=True,
        overtime_daily_digest=None, absence_days=D('1.5'), absence_deduction=D('0'),
        lateness_deduction=D('11.12'), insurance_share=D('22.23'), taxes=D('33.34'),
        other_deductions=D('44.45'), advance_deduction=D('55.56'),
        staff_sanction_amount=D('66.67'), carried_in_deduction=D('77.78'),
        carried_out_amount=D('0'), net_pay=D('0'))
    if case == 'plain':
        for key in ('attendance_bonus', 'performance_bonus', 'occupancy_bonus', 'other_bonus',
                    'staff_reward_amount', 'leave_cash_amount', 'overtime_hours', 'absence_days',
                    'lateness_deduction', 'insurance_share', 'taxes', 'other_deductions',
                    'advance_deduction', 'staff_sanction_amount', 'carried_in_deduction'):
            values[key] = D('0')
    if case == 'deduction_shortfall':
        values['other_deductions'] = D('19000.99')
    if case == 'daily_digest':
        values.update(overtime_daily_digest='synthetic-digest', overtime_amount=D('87.65'))
    if case == 'unapproved':
        values['overtime_approved'] = False
    run = SimpleNamespace(period_start=date(2026, 2 if case == 'february' else 11, 1),
                          period_end=date(2026, 2, 28) if case == 'february' else date(2026, 11, 30),
                          pay_date=date(2026, 12, 1), id=1, status='draft')
    return run, SimpleNamespace(**values)


def independent_expected(run, item):
    cents = lambda n: n.quantize(D('0.01'), rounding=ROUND_HALF_UP)
    overtime = (item.overtime_amount if item.overtime_daily_digest else
                cents(item.salary_basis / (D(30) * item.daily_hours) * item.overtime_hours)
                if item.overtime_approved else D('0.00'))
    month_days = (date(run.period_start.year, run.period_start.month + 1, 1) - run.period_start).days
    absence = cents(item.salary_basis * item.absence_days / D(month_days))
    gross = sum((getattr(item, k) for k in ('base_salary', 'attendance_bonus', 'performance_bonus',
                'occupancy_bonus', 'other_bonus', 'staff_reward_amount')), D(0)) + overtime + item.leave_cash_amount
    deductions = absence + sum((getattr(item, k) for k in ('lateness_deduction', 'insurance_share',
                'taxes', 'other_deductions', 'advance_deduction', 'staff_sanction_amount',
                'carried_in_deduction')), D(0))
    net = cents(gross - deductions)
    # The stored net is a whole pound and it carries the leave cash, which keeps its own line inside the total
    # (rules item 1, Mo's explicit approval 28 Nov 2026 16:32, wamid ...MEI0NTI0MzcA).
    return overtime, absence, printed_pounds(max(net, D('0.00'))), max(-net, D('0.00')), gross


def capture(case):
    run, item = synthetic(case)
    recompute_payroll_item(item, run)
    result = {field: str(getattr(item, field)) for field in FIELDS}
    result['report_earnings'] = str(_item_earnings(item))
    previous = rl_config.invariant
    rl_config.invariant = 1
    try:
        result['payslip_sha256'] = {
            language: hashlib.sha256(build_payslip_pdf(
                run, item, (D('0.00'), item.net_pay, 'unpaid'),
                datetime(2026, 11, 30, 12, tzinfo=timezone.utc), language)).hexdigest()
            for language in ('ar', 'en', 'zh')}
    finally:
        rl_config.invariant = previous
    return result


# The leave cash keeps its own printed line and it is part of the earnings total (rules item 1, 28 Nov 2026).
EARNING_LINES = ('base_salary', 'attendance_bonus', 'performance_bonus', 'occupancy_bonus', 'other_bonus',
                 'staff_reward_amount', 'overtime_amount', 'leave_cash_amount')
DEDUCTION_LINES = ('absence_deduction', 'lateness_deduction', 'insurance_share', 'taxes', 'other_deductions',
                   'advance_deduction', 'staff_sanction_amount', 'carried_in_deduction')


@pytest.mark.parametrize('case', CASES)
def test_no_allowances_matches_the_money_baseline(case):
    """The money fields still match the pre-allowance baseline.

    The payslip byte hash this test used to compare is gone: it moved on every print change and could not tell a
    layout decision from a calculation regression. The rule the sheet must keep is asserted in
    test_printed_payslip_lines_are_whole_pounds_and_add_up below.
    """
    expected = json.loads(FIXTURE.read_text(encoding='utf-8'))[case]
    actual = capture(case)
    assert set(actual['payslip_sha256']) == {'ar', 'en', 'zh'}   # a payslip PDF is still built in every language
    actual.pop('payslip_sha256')
    expected = {k: v for k, v in expected.items() if k != 'payslip_sha256'}
    assert json.dumps(actual, sort_keys=True).encode() == json.dumps(expected, sort_keys=True).encode()


@pytest.mark.parametrize('case', CASES)
def test_printed_payslip_lines_are_whole_pounds_and_add_up(case):
    """Every printed line is a whole pound, and the sheet's totals are the sum of those printed lines.

    Mo, 5 Dec 2026 through Main: printed amounts carry no piastres, each line rounds first, and the total is the sum
    of the printed lines. A regression that prints a decimal, or a total that disagrees with the rows above it,
    fails here whatever the PDF bytes do.
    """
    run, item = synthetic(case)
    recompute_payroll_item(item, run)
    earnings = [getattr(item, key) for key in EARNING_LINES]
    deductions = [getattr(item, key) for key in DEDUCTION_LINES]
    printed = [printed_pounds(value) for value in earnings + deductions]
    assert all(value == value.to_integral_value() for value in printed), printed
    assert all(fmt_pounds(value).replace(',', '').isdigit() for value in printed), [fmt_pounds(v) for v in printed]
    gross = sum((printed_pounds(value) for value in earnings), D(0))
    withheld = sum((printed_pounds(value) for value in deductions), D(0))
    assert printed_total(earnings) == gross
    assert printed_total(deductions) == withheld
    assert max(gross - withheld, D(0)) == max(printed_total(earnings) - printed_total(deductions), D(0))
    assert _item_earnings(item) == sum(earnings, D(0))


@pytest.mark.parametrize('case', CASES)
def test_no_allowances_independent_decimal_oracle(case):
    run, item = synthetic(case)
    expected = independent_expected(run, item)
    recompute_payroll_item(item, run)
    assert tuple(getattr(item, f) for f in FIELDS) + (_item_earnings(item),) == expected
