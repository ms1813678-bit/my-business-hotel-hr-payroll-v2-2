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
        # Mo 4 Dec 2026 21:05 : the unpaid day no longer reduces annual, even with the policy flag on.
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
    """Article 124 of law 14/2025: under six months of service there is no annual-leave
    entitlement, and the screen says so in words instead of printing a number.

    Asserted on the rendered row, not on the template's own text: the refusal badge prints in both
    annual cells, and the six-month star prints once per under-six row in the annual balance - the same star the
    acceptance page counts for its two under-six hires. A row above six months prints the numbers and neither mark.
    """
    from pathlib import Path
    from types import SimpleNamespace

    import jinja2

    root = Path(__file__).resolve().parents[1]
    source = (root / 'app' / 'templates' / 'leave_month_preview.html').read_text(encoding='utf-8')
    env = jinja2.Environment(loader=jinja2.DictLoader({
        'base.html': '{% block content %}{% endblock %}',
        'leave_month_preview.html': source,
    }), autoescape=True)
    env.globals.update(page_intro=lambda key: '', field_hint=lambda key, name: '', annual_refusal='REFUSED')
    # The environment carries the app's own filters and globals: a hand-built one starts empty, and the page then
    # cannot render here while it renders in the app.
    from tests.app_template_env import configured
    configured(env)

    def row(under_six, annual_accrued='0', annual_balance='0'):
        return SimpleNamespace(code='E1', name='A', blocked=False, worked='31', weekly_accrued='4',
                               holiday_accrued='1', under_six=under_six, annual_accrued=annual_accrued,
                               weekly_balance='4', holiday_balance='1', annual_balance=annual_balance,
                               tier_unresolved=False, note='')

    page = env.get_template('leave_month_preview.html').render(rows=[row(True), row(True)], month_label='2026-01')
    assert page.count('REFUSED') == 4          # the badge in both annual cells of both under-six rows
    assert page.count('six-month-star') == 2   # one star per under-six row, in the annual balance
    above = env.get_template('leave_month_preview.html').render(
        rows=[row(False, '1.25', '1.25')], month_label='2026-01')
    assert 'REFUSED' not in above and 'six-month-star' not in above and '1.25' in above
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


def test_the_preview_and_the_workbook_agree_on_the_45_day_category():
    """The screen and the workbook must print the same figure for the same employee (reviewer, 9 Dec 2026).

    The route built its employee dictionary without the disability flag, so `preview_month_segments` read it as absent
    and the month preview and the late-year screen printed 1.75 days where the workbook and the posting printed 3.75.
    """
    from app.leave_policy_preview import LeavePolicy as _Policy
    from app.leave_preview_segments import preview_month_segments

    policy = _Policy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))
    employee = dict(hire_date=date(2025, 1, 1), birth_date=date(1990, 1, 1), prior_insurance_years=Decimal(0),
                    insurance_years_entered_on=None, disability_category=True, hazardous_work=False)
    shown = preview_month_segments(employee=employee, entries=[], month=date(2026, 1, 1), policy=policy)
    assert shown.segments == ((45, 1, 31),)
    args = arguments()
    args['annual_tier'] = shown.segments[0][0]
    assert preview_month_balances(**args).annual_accrued == Decimal('3.75')


def test_every_screen_that_shows_a_month_passes_the_disability_flag():
    """A third route must not repeat the same omission: every call site of preview_month_segments carries the flag."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    call_sites = 0
    for path in (root / 'app').glob('*.py'):
        text = path.read_text(encoding='utf-8')
        start = 0
        while True:
            at = text.find('preview_month_segments(', start)
            if at == -1:
                break
            if 'def ' not in text[max(0, at - 6):at]:  # skip the definition itself
                call_sites += 1
                window = text[at:at + 1200]
                assert 'disability_category' in window, f'{path.name} shows a month without the disability flag'
            start = at + 1
    assert call_sites >= 2

@pytest.mark.parametrize('segments', [
    ((15, 1, 10), (21, 20, 31)),      # a hole in the middle: days 11 to 19 would earn nothing
    ((15, 1, 15), (21, 10, 31)),      # two runs that overlap
    ((21, 2, 31),),                   # the month does not start on day 1
    ((15, 1, 30),),                   # the month does not end on its last day
    ((15, 5, 3),),                    # a run that ends before it starts
    (),                               # no runs at all
])
def test_tier_runs_must_cover_every_day_of_the_month(segments):
    """The edges alone do not prove coverage: the month may not print a balance built on days that were left out."""
    args = arguments()
    args['annual_segments'] = segments
    args['unpaid_dates'] = {date(2026, 1, 5)}
    with pytest.raises(ValueError, match='Tier day runs must cover the whole month'):
        preview_month_balances(**args)


def test_a_complete_split_of_the_month_still_earns():
    """The guard refuses gaps without refusing a real split: two adjacent runs earn from their own tiers."""
    args = arguments()
    args['annual_segments'] = ((15, 1, 10), (21, 11, 31))
    args['unpaid_dates'] = {date(2026, 1, 5)}
    result = preview_month_balances(**args)
    # The second run earns from its own tier, so the month lands between a whole month of 15 and a whole month of 21.
    assert Decimal(15) * 31 / (12 * 31) < result.annual_accrued < Decimal(21) * 31 / (12 * 31)
