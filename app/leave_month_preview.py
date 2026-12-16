"""Pure explicit-month accrual preview, not payroll or ledger integration.

Unresolved register days prevent a balance result. Callers must supply an
already confirmed report period, annual tier, opening balances, employment and
holiday evidence. This module chooses no accounting year, cycle or operator.
"""
from app.absence_weight_math import extra_unpaid
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from app.leave_day_calculations import (
    annual_month_accrued,
    day_balance,
    holiday_credit,
    weekly_accrued,
)
from app.leave_policy_preview import LeavePolicy, annual_deductible_count
from app.leave_read_model import RegisterEvidenceSummary


@dataclass(frozen=True)
class MonthBalancePreview:
    """Earned-only projection, NOT released/usable credit or posting authority.

    New-hire release timing awaits its exact calendar-month rule. No field in
    this preview establishes that an employee can spend accrued annual days.
    """
    weekly_accrued: Decimal
    holiday_credited: Decimal
    annual_accrued: Decimal
    weekly_balance: Decimal
    holiday_balance: Decimal
    annual_balance: Decimal


def shown_balance(*, ledger_balance, month_contribution, posted: bool):
    """The balance to show for one leave type in the selected month.

    The ledger balance already holds a month that is posted, so its accrual and usage are in it: adding the
    month's projection on top counts them twice. A posted month therefore shows the ledger itself, and an
    unposted month shows the ledger plus this month's projected movement (review item 25, 4 Dec 2026).
    """
    ledger = Fraction(ledger_balance)
    return ledger if posted else ledger + Fraction(month_contribution)


def preview_month_balances(*, evidence: RegisterEvidenceSummary, annual_tier: int,
                           month_start: date, employed: frozenset[date],
                           holidays: set[date], sick_dates: set[date],
                           opening_weekly: Decimal, opening_holiday: Decimal,
                           opening_annual: Decimal, policy: LeavePolicy,
                           annual_segments: tuple[tuple[int, int, int], ...] | None = None,
                           unpaid_dates: set[date] | None = None,
                           heavy_dates: frozenset[date] = frozenset()) -> MonthBalancePreview:
    """Opening balances are supplied once, not guessed from another ledger.

    W and A accrual here are for this explicitly supplied month, not cumulative
    year-to-date. Caller remains responsible for selecting and binding the
    exact evidence period before future authorized posting.
    """
    if month_start.day != 1:
        raise ValueError('Explicit first day of the selected month required.')
    days_in_month = monthrange(month_start.year, month_start.month)[1]
    if any((day.year, day.month) != (month_start.year, month_start.month)
           for day in employed | holidays | sick_dates):
        raise ValueError('Date evidence must belong to the selected month.')
    if evidence.service_evidence_missing:
        raise ValueError('Employment evidence is missing.')
    if evidence.unknown_days or evidence.conflicting_dates:
        raise ValueError('Resolve unknown or conflicting register evidence first.')
    expected_codes = {'W', 'H', 'A', 'S', 'U'}
    if set(evidence.codes) != expected_codes:
        raise ValueError('Complete normalized day-code counts are required.')
    counts = [evidence.employed_days, evidence.present_days, *evidence.codes.values()]
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in counts):
        raise ValueError('Evidence counts must be nonnegative integers.')
    if evidence.present_days + sum(evidence.codes.values()) != evidence.employed_days:
        raise ValueError('Register coverage does not reconcile to employed days.')
    if len(employed) != evidence.employed_days:
        raise ValueError('Employment date coverage does not reconcile.')
    if not sick_dates <= employed or len(sick_dates) != evidence.codes['S']:
        raise ValueError('Sick date coverage does not reconcile.')
    # A weight-2 absence day counts as 2 unpaid days in accrual (heavy_dates: weighted U days of this month).
    # Only weights on recorded U days count: a stale weight on a day that is no longer U adds nothing.
    if heavy_dates and unpaid_dates is None:
        raise ValueError('Unpaid date evidence is required when absence weights exist.')
    extra = extra_unpaid(heavy_dates, (unpaid_dates or set()) & employed)
    weekly = weekly_accrued(evidence.employed_days, evidence.codes['U'] + extra, evidence.codes['S'])
    if annual_segments is None:
        annual = annual_month_accrued(annual_tier, days_in_month, evidence.employed_days,
            annual_deductible_count(evidence.codes['U'] + extra, evidence.codes['S'], policy))
    else:
        # Same day-exact shape as the month earning: tier * (employed - deductible) / (12 * days_in_month) per run.
        if unpaid_dates is None or not unpaid_dates <= employed or len(unpaid_dates) != evidence.codes['U']:
            raise ValueError('Unpaid date coverage does not reconcile.')
        # The first and last day being right does not prove coverage: a gap between two runs left those days out of the
        # accrual while the month still printed a balance on the days that were counted (16 Dec 2026).
        if not annual_segments or (annual_segments[0][1], annual_segments[-1][2]) != (1, days_in_month):
            raise ValueError('Tier day runs must cover the whole month.')
        for previous, following in zip(annual_segments, annual_segments[1:]):
            if following[1] != previous[2] + 1:
                raise ValueError('Tier day runs must cover the whole month.')
        if any(last_day < first_day for _tier, first_day, last_day in annual_segments):
            raise ValueError('Tier day runs must cover the whole month.')
        annual = Decimal(0)
        for tier, first_day, last_day in annual_segments:
            run = {d for d in employed if first_day <= d.day <= last_day}
            annual += annual_month_accrued(tier, days_in_month, len(run), annual_deductible_count(
                len(run & unpaid_dates) + extra_unpaid(heavy_dates, run & unpaid_dates), len(run & sick_dates), policy))
    holiday = holiday_credit(holidays, employed, sick_dates,
                            credit_during_sick=policy.holiday_credit_during_sick)
    return MonthBalancePreview(weekly, holiday, annual,
        day_balance(opening_weekly, weekly, Decimal(evidence.codes['W'])),
        day_balance(opening_holiday, holiday, Decimal(evidence.codes['H'])),
        day_balance(opening_annual, annual, Decimal(evidence.codes['A'])))
