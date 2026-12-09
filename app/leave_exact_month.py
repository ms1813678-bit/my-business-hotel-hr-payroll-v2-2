"""Exact rational monthly earning kernel, no persistence or release authority.

Finite manual decimal values and recurring accrual fractions stay exact. Only
an explicitly named display conversion may approximate; no Decimal context
or formatting precision participates in earning or balance arithmetic.
"""
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction


@dataclass(frozen=True)
class ExactMonthEarned:
    annual: Fraction
    weekly: Fraction
    holiday: Fraction


def exact_decimal(value: Decimal) -> Fraction:
    if not isinstance(value,Decimal) or not value.is_finite():
        raise ValueError('Exact finite decimal required.')
    parts=value.as_tuple()
    if len(parts.digits)>4096 or abs(parts.exponent)>4096:
        raise ValueError('Exact arithmetic resource bound exceeded.')
    return Fraction(value)


def calculate_exact_month(*,tier,days_in_month,employed_days,unpaid_days,sick_days,
                          annual_deduct_unpaid,annual_deduct_sick,holiday_days):
    """Counts must come from disjoint complete authoritative month evidence."""
    if type(tier) is not int or tier not in (15,21,30,45):
        raise ValueError('Resolved annual tier required.')
    if type(days_in_month) is not int or days_in_month not in (28,29,30,31):
        raise ValueError('Explicit calendar month length required.')
    for n in (employed_days,unpaid_days,sick_days,holiday_days):
        if type(n) is not int or not 0<=n<=days_in_month:
            raise ValueError('Bounded whole-day evidence required.')
    if employed_days>days_in_month or unpaid_days+sick_days>employed_days or holiday_days>employed_days:
        raise ValueError('Month evidence coverage conflicts.')
    if type(annual_deduct_unpaid) is not bool or type(annual_deduct_sick) is not bool:
        raise ValueError('Explicit deduction policy required.')
    # Mo 4 Dec 2026 21:05 and 22:04 (through Main): neither unpaid absence nor sickness reduces the annual accrual. The
    # annual part is the full tier by employed days, no more and no less. Weekly rest and the holiday counter keep their
    # own rules: sickness still comes off weekly rest, and a sick day on an official holiday is not credited as a holiday.
    deductible=0
    return ExactMonthEarned(Fraction(tier*(employed_days-deductible),12*days_in_month),
        Fraction(employed_days-unpaid_days-sick_days,7),Fraction(holiday_days))


def calculate_exact_month_segments(*,segments,days_in_month,holiday_days,weekly_employed,weekly_unpaid,weekly_sick,
                                   annual_deduct_unpaid,annual_deduct_sick):
    """Same month, but the annual tier may change on a day inside it (day-exact tier switch).

    segments: iterable of (tier, employed_days, unpaid_days, sick_days) for disjoint day runs of the one month.
    Every term keeps the fixed shape tier*(employed-deductible)/(12*days_in_month), so the exact-reconstruction
    denominator of the projection check still holds. One segment equals calculate_exact_month."""
    if type(days_in_month) is not int or days_in_month not in (28,29,30,31):
        raise ValueError('Explicit calendar month length required.')
    if type(annual_deduct_unpaid) is not bool or type(annual_deduct_sick) is not bool:
        raise ValueError('Explicit deduction policy required.')
    annual=Fraction(0)
    total=0
    for tier,employed,unpaid,sick in segments:
        if type(tier) is not int or tier not in (15,21,30,45):
            raise ValueError('Resolved annual tier required.')
        for n in (employed,unpaid,sick):
            if type(n) is not int or not 0<=n<=days_in_month:
                raise ValueError('Bounded whole-day evidence required.')
        if unpaid+sick>employed:
            raise ValueError('Month evidence coverage conflicts.')
        total+=employed
        # Neither unpaid absence nor sickness reduces the annual accrual (Mo 4 Dec 2026 21:05 and 22:04).
        annual+=Fraction(tier*employed,12*days_in_month)
    if total>days_in_month or type(holiday_days) is not int or not 0<=holiday_days<=total:
        raise ValueError('Month evidence coverage conflicts.')
    return ExactMonthEarned(annual,Fraction(weekly_employed-weekly_unpaid-weekly_sick,7),Fraction(holiday_days))
