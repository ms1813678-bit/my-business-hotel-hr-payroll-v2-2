from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal, localcontext

import pytest

from app.leave_month_preview import preview_month_balances
from app.leave_policy_preview import LeavePolicy
from app.leave_read_model import RegisterEvidenceSummary


def arguments():
    return {
        'evidence': RegisterEvidenceSummary(False, 31, 0, 25,
            {'W': 2, 'H': 1, 'A': 1, 'S': 1, 'U': 1}, (), ()),
        'annual_tier': 15, 'month_start': date(2026, 1, 1),
        'employed': frozenset(date(2026, 1, 1) + timedelta(days=n) for n in range(31)),
        'holidays': {date(2026, 1, 7)}, 'sick_dates': {date(2026, 1, 2)},
        'opening_weekly': Decimal(-4), 'opening_holiday': Decimal(0), 'opening_annual': Decimal(0),
        'policy': LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))}


def test_month_preview_composes_explicit_day_evidence_without_posting():
    args = arguments()
    result = preview_month_balances(**args)
    with localcontext() as context:
        context.prec = 50
        assert result.weekly_accrued == Decimal(29) / 7
        # Mo 4 Dec 2026 21:05 (through Main): the unpaid day no longer reduces annual, even with the policy flag on.
        assert result.annual_accrued == Decimal(15) * 31 / (12 * 31)
    assert result.holiday_credited == 1
    assert result.holiday_balance == 0
    assert result.weekly_balance < 0
    assert args['evidence'].codes['W'] == 2


@pytest.mark.parametrize('changes', [
    {'unknown_days': 1}, {'conflicting_dates': (date(2026, 1, 1),)},
    {'service_evidence_missing': True}, {'present_days': 26}, {'employed_days': True},
])
def test_incomplete_or_conflicting_evidence_never_becomes_balance(changes):
    args = arguments()
    args['evidence'] = replace(args['evidence'], **changes)
    with pytest.raises(ValueError):
        preview_month_balances(**args)


@pytest.mark.parametrize('changes', [
    {'month_start': date(2026, 1, 2)},
    {'holidays': {date(2026, 2, 1)}},
    {'sick_dates': set()},
    {'employed': frozenset()},
])
def test_date_scope_and_count_mismatches_are_not_silently_clipped(changes):
    with pytest.raises(ValueError):
        preview_month_balances(**(arguments() | changes))


def test_posted_month_shows_the_ledger_instead_of_counting_the_month_twice():
    """Item 25, the review's repro: opening 0, September earns 4 and uses 3, posted, ledger holds 1."""
    from fractions import Fraction
    from app.leave_month_preview import shown_balance
    month = Fraction(4) - Fraction(3)
    assert shown_balance(ledger_balance=Fraction(1), month_contribution=month, posted=True) == Fraction(1)
    assert shown_balance(ledger_balance=Fraction(0), month_contribution=month, posted=False) == Fraction(1)
    # The old arithmetic added the month on top of a ledger that already held it: 1 + 1.
    assert shown_balance(ledger_balance=Fraction(1), month_contribution=month, posted=False) == Fraction(2)
    assert shown_balance(ledger_balance=Decimal('2.5'), month_contribution=Decimal('0.25'), posted=True) == Fraction(5, 2)


def test_the_screen_refuses_the_annual_figure_under_six_months():
    """Article 124 of law 14/2025 (Main, 9 Dec 2026): under six months of service there is no annual-leave
    entitlement, and the screen says so in words instead of printing a number.

    This pins the wiring - both annual cells print the refusal when the row is under six months, and the route hands
    the sentence to the page - because the rendered page needs a seeded database this module does not carry.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    page = (root / 'app' / 'templates' / 'leave_month_preview.html').read_text(encoding='utf-8')
    assert page.count('{% if r.under_six %}<span class="badge badge-warning">{{ annual_refusal }}</span>') == 2
    assert '<bdi>{{ r.annual_accrued }}</bdi>' in page and '<bdi>{{ r.annual_balance }}</bdi>' in page
    route = (root / 'app' / 'leave_month_preview_routes.py').read_text(encoding='utf-8')
    assert 'annual_refusal=' in route
    assert 'لم تكتمل مدة الخدمة المطلوبة قانونًا لاستحقاق الإجازة السنوية' in route


def test_a_month_of_the_45_day_category_earns_from_45():
    """Article 124 of law 14/2025: 45 days is the disability category, and the month accrues from it.

    Before the fix the tier was resolved as 45 and the month's runs were rebuilt without the flag, so the accrual used
    21 and the screens showed 45 (reviewer, 9 Dec 2026).
    """
    from app.department_workbook_tiers import day_tier, month_segments
    from app.leave_policy_preview import LeavePolicy as _Policy

    policy = _Policy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))
    assert day_tier(policy=policy, hired=date(2025, 1, 1), born=date(1990, 1, 1), insured=Decimal(0),
                    day=date(2026, 1, 1), disability=True) == 45
    assert month_segments(policy=policy, hired=date(2025, 1, 1), born=date(1990, 1, 1), insured=Decimal(0),
                          month=date(2026, 1, 1), disability=True) == ((45, 1, 31),)
    args = arguments()
    args['annual_tier'] = 45
    result = preview_month_balances(**args)
    with localcontext() as context:
        context.prec = 50
        assert result.annual_accrued == Decimal(45) * 31 / (12 * 31)
    assert result.annual_accrued == Decimal('3.75')
