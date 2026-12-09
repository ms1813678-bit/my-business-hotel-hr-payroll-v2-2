"""Exact approved annual cash-day split, no payroll/ledger posting.

Two bases. Earlier receipts: half of the full annual entitlement (15/21/30), explicit.
Current basis (earned_year_v1, Mo 30 Nov 2026 1:01:09 AM "يبقي 2" and 1:03:26 AM "توصيتك"): half of the annual days
actually earned that year, day-weighted, for every employee including a part-year hire. Both cap cash by the positive
remaining and keep the November/December new-hire annual preservation.
"""
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from app.leave_exact_amount import as_fraction


@dataclass(frozen=True)
class AnnualSettlementSplit:
    cash_days: Fraction
    carried_days: Fraction
    cleared_days: Fraction
    held_days: Fraction
    annual_full_entitlement: int | None
    late_year_preservation: bool


def annual_settlement_split(*, full_annual_entitlement=None, remaining, hire_date,
                            source_year, other_half_action,
                            annual_release_proven, earned_year_days=None,
                            cash_already_paid=Fraction()):
    earned_basis = full_annual_entitlement is None
    if earned_basis:
        if not isinstance(earned_year_days, Fraction) or earned_year_days < 0:
            raise ValueError('Earned-year basis needs the exact nonnegative earned annual days.')
    elif earned_year_days is not None:
        raise ValueError('One settlement basis only: entitlement or earned year.')
    if ((not earned_basis and (type(full_annual_entitlement) is not int or full_annual_entitlement not in (15, 21, 30, 45)))
            or type(source_year) is not int or not 1 <= source_year <= 9998
            or type(hire_date) is not date or hire_date > date(source_year, 12, 31)
            or type(annual_release_proven) is not bool):
        raise ValueError('Explicit supported full entitlement, source year and hire/release evidence required.')
    amount = as_fraction(remaining)
    # Mo 1 Dec 2026 19:28 (through Main): the cap is on the total cash for the source year, not per document, so
    # cash already paid against the same year comes off the half before this document's cash is taken.
    paid = as_fraction(cash_already_paid)
    if paid < 0:
        raise ValueError('Cash already paid for the source year must be nonnegative.')
    late = hire_date.year == source_year and hire_date.month in (11, 12)
    if amount <= 0:
        if other_half_action != 'carry':
            raise ValueError('Zero or debt remainder requires explicit carry, no cash or erasure.')
        return AnnualSettlementSplit(Fraction(), amount, Fraction(), Fraction(),
                                     full_annual_entitlement, late)
    if late:
        if other_half_action != 'carry':
            raise ValueError('November/December annual remainder is preserved, not cashed or cleared.')
        return AnnualSettlementSplit(Fraction(), amount, Fraction(),
                                     Fraction() if annual_release_proven else amount,
                                     full_annual_entitlement, True)
    if not annual_release_proven:
        raise ValueError('Unreleased annual remainder is not cash eligible.')
    if other_half_action not in ('carry', 'zero'):
        raise ValueError('Explicit HR carry or zero selection required.')
    half = earned_year_days / 2 if earned_basis else Fraction(full_annual_entitlement, 2)
    cash = min(amount, max(half - paid, Fraction()))
    excess = amount - cash
    return AnnualSettlementSplit(cash, excess if other_half_action == 'carry' else Fraction(),
                                 excess if other_half_action == 'zero' else Fraction(),
                                 Fraction(), full_annual_entitlement, False)
