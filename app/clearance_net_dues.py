"""Clearance net dues, pure (item 9 backend, step 2).

Mo (WhatsApp 29 Nov, relayed by main): salary for worked days = monthly pay / ACTUAL days in the
month x days worked (12:32:44). ONLY basic salary enters all dues calculations and all deductions;
bonuses of any type are outside them (12:39:02, supersedes the earlier "approved bonuses count").
So there is no bonus input here at all.

Mo (29 Nov 12:41:42, relayed by main): the SYSTEM computes the amount received and HR reviews it
(RECEIVED_SOURCE).
WRITER DEFAULT (not a Mo decision):
- Round the salary line half-up to cents once.
- Advance (Mo, 12:35:02): the unrecovered advance is deducted IN FULL. If it exceeds the dues the
  remainder is a DEBT: the net stays negative (shown, never hidden or floored) and the clearance is
  NOT closed until the employee pays it. The advance balance is an input read by the caller; an
  unknown balance makes the net incomplete.
The leave valuation is basic only / 30 in clearance_dues.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from app.clearance_dues import ClearanceDuesError, ClearanceLeaveLine

RECEIVED_SOURCE = 'system_computed_hr_review'  # Mo's decision, 29 Nov 12:41:42
INCOMPLETE = 'incomplete'
COMPLETE = 'complete'


@dataclass(frozen=True)
class SalaryDueLine:
    status: str
    amount: Decimal | None
    reason: str


@dataclass(frozen=True)
class NetDues:
    status: str
    net: Decimal | None
    reason: str
    received_source: str = RECEIVED_SOURCE
    payable_to_employee: Decimal = Decimal('0.00')   # net when positive
    debt_owed_by_employee: Decimal = Decimal('0.00')  # -net when negative
    settlement_open: bool = False                      # True while a debt remains


def _money_input(value, field):
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ClearanceDuesError(f'{field} must be a finite nonnegative Decimal')
    return Fraction(value)


def _round_half_up(value: Fraction) -> Decimal:
    if value < 0:
        raise ClearanceDuesError('amount to round must not be negative')
    scaled = value * 100
    cents, rem = divmod(scaled.numerator, scaled.denominator)
    if rem * 2 >= scaled.denominator:
        cents += 1
    whole, frac = divmod(cents, 100)
    return Decimal(f'{whole}.{frac:02d}')


def salary_due_line(*, basic_salary, days_in_month, days_worked) -> SalaryDueLine:
    """Basic salary only / actual days in the month x days worked. No bonus parameter exists."""
    basic = _money_input(basic_salary, 'basic_salary')
    if not isinstance(days_in_month, int) or isinstance(days_in_month, bool) or not 28 <= days_in_month <= 31:
        raise ClearanceDuesError('days_in_month must be an integer from 28 to 31')
    worked = Fraction(days_worked)
    if worked < 0 or worked > days_in_month:
        raise ClearanceDuesError('days_worked must be between 0 and the days in the month')
    return SalaryDueLine(COMPLETE, _round_half_up(basic / days_in_month * worked), 'basic_actual_days_of_month')


def net_dues(salary: SalaryDueLine, leave: ClearanceLeaveLine, advance_deduction) -> NetDues:
    """salary + signed leave line - advance. Any unknown part gives incomplete, never a partial sum."""
    if salary.status != COMPLETE or salary.amount is None:
        return NetDues(INCOMPLETE, None, 'salary_incomplete')
    if leave.signed_amount is None:
        return NetDues(INCOMPLETE, None, 'leave_line_incomplete')
    if advance_deduction is None:
        return NetDues(INCOMPLETE, None, 'advance_balance_unknown', settlement_open=True)
    advance = _money_input(advance_deduction, 'advance_deduction')
    net = salary.amount + leave.signed_amount - _round_half_up(advance)
    debt = -net if net < 0 else Decimal('0.00')
    return NetDues(COMPLETE, net, 'ok', payable_to_employee=net if net > 0 else Decimal('0.00'),
        debt_owed_by_employee=debt, settlement_open=debt > 0)


def debt_remaining(debt, payments):
    """Pure: the debt still owed after recorded payments, and whether the settlement is still open.

    Payments are positive Decimals from append-only audit rows. A payment above what remains, or a
    non-positive one, is refused so the record never shows a negative remainder.
    """
    remaining = _round_half_up(_money_input(debt, 'debt'))
    for payment in payments:
        paid = _round_half_up(_money_input(payment, 'payment'))
        if paid <= 0:
            raise ClearanceDuesError('payment must be positive')
        if paid > remaining:
            raise ClearanceDuesError('payment exceeds the remaining debt')
        remaining -= paid
    return remaining, remaining > 0
