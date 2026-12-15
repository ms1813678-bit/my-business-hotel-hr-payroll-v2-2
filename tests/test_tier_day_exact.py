"""Day-exact tier switch (Mo, WhatsApp 30 Nov 2026: 12:35:25 AM rule "the tier is decided from the hire date, the switch is on the
anniversary day, pro rata"; 12:41:15 AM answer "1" = change the switch to the exact day; 12:43:22 AM 30 days at 10 years of service
or 10 insurance years). Synthetic data only.

Writer defaults (not Mo's words): months stay 12 equal shares; (Mo 5:08 AM "28 فبراير" for the hire anniversary; the
birthday and the entry date follow the same rule as a writer default) a 29 February anniversary counts on 28 February in a non-leap year; the 10-years-of-service 30-day tier follows the tier30_by_insurance_years switch; insurance years stay one value per month."""
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from app.department_workbook_tiers import day_tier, month_segments, receipt_tier_rule_matches, WorkbookTierEvidence
from app.leave_exact_month import calculate_exact_month, calculate_exact_month_segments
from app.leave_policy_preview import LeavePolicy

OFF = LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))
AGE = LeavePolicy(False, True, True, False, 'calendar', 'prorated', False, (90, 180))
INS = LeavePolicy(True, False, True, False, 'calendar', 'prorated', False, (90, 180))


def seg(policy, hired, month, born=None, insured=None):
    return month_segments(policy=policy, hired=hired, born=born, insured=insured, month=month)


def test_15_may_hire_switches_on_15_may_2027_and_not_before_or_after():
    hired = date(2026, 5, 15)
    assert seg(OFF, hired, date(2026, 5, 1)) == ((15, 1, 31),)
    assert seg(OFF, hired, date(2027, 4, 1)) == ((15, 1, 30),)
    assert seg(OFF, hired, date(2027, 5, 1)) == ((15, 1, 14), (21, 15, 31))
    assert seg(OFF, hired, date(2027, 6, 1)) == ((21, 1, 30),)
    assert day_tier(policy=OFF, hired=hired, born=None, insured=None, day=date(2027, 5, 14)) == 15
    assert day_tier(policy=OFF, hired=hired, born=None, insured=None, day=date(2027, 5, 15)) == 21


def test_first_of_month_anniversary_does_not_split_and_leap_day_anniversary_is_28_february():
    assert seg(OFF, date(2026, 5, 1), date(2027, 5, 1)) == ((21, 1, 31),)
    assert seg(OFF, date(2024, 2, 29), date(2025, 1, 1)) == ((15, 1, 31),)       # before the first anniversary
    assert seg(OFF, date(2024, 2, 29), date(2025, 2, 1)) == ((15, 1, 27), (21, 28, 28))   # Mo: 28 February in a common year
    assert seg(OFF, date(2024, 2, 29), date(2025, 3, 1)) == ((21, 1, 31),)
    assert seg(OFF, date(2024, 2, 29), date(2028, 2, 1)) == ((21, 1, 29),)       # leap year: the 29th is the day itself


def test_age_50_switches_on_the_birthday_only_when_the_switch_is_on():
    born, hired = date(1976, 7, 10), date(2020, 1, 1)
    assert seg(AGE, hired, date(2026, 7, 1), born=born) == ((21, 1, 9), (30, 10, 31))
    assert seg(OFF, hired, date(2026, 7, 1), born=born) == ((21, 1, 31),)
    assert seg(AGE, hired, date(2026, 6, 1), born=born) == ((21, 1, 30),)
    assert seg(AGE, hired, date(2026, 8, 1), born=born) == ((30, 1, 31),)


def test_ten_years_of_service_is_30_from_the_tenth_anniversary_independent_of_the_insurance_switch():
    hired = date(2016, 5, 15)
    assert seg(INS, hired, date(2026, 5, 1)) == ((21, 1, 14), (30, 15, 31))
    # Mo (relayed 30 Nov 1:25 AM): 10 completed hotel service years give 30 on their own, with the insurance switch off too.
    assert seg(OFF, hired, date(2026, 5, 1)) == ((21, 1, 14), (30, 15, 31))
    assert seg(OFF, hired, date(2026, 4, 1)) == ((21, 1, 30),)
    assert seg(INS, date(2016, 5, 15), date(2026, 4, 1)) == ((21, 1, 30),)


def test_insurance_years_keep_the_per_month_value_whole_month_30():
    assert seg(INS, date(2020, 3, 3), date(2026, 5, 1), insured=Decimal(10)) == ((30, 1, 31),)
    assert seg(INS, date(2020, 3, 3), date(2026, 5, 1), insured=Decimal('9.9')) == ((21, 1, 31),)


def test_thirty_overrides_and_adjacent_equal_tiers_merge():
    born, hired = date(1976, 5, 20), date(2025, 5, 10)                 # both switches fall in May 2026
    assert seg(AGE, hired, date(2026, 5, 1), born=born) == ((15, 1, 9), (21, 10, 19), (30, 20, 31))


def test_15_may_example_total_for_2027_is_exactly_the_in_month_day_split():
    hired = date(2026, 5, 15)
    total = Fraction(0)
    for m in range(1, 13):
        month = date(2027, m, 1)
        days = (date(2027 + (m == 12), m % 12 + 1, 1) - month).days
        parts = [(t, b - a + 1, 0, 0) for t, a, b in seg(OFF, hired, month)]
        total += calculate_exact_month_segments(segments=parts, days_in_month=days, holiday_days=0, weekly_employed=days,
            weekly_unpaid=0, weekly_sick=0, annual_deduct_unpaid=True, annual_deduct_sick=False).annual
    expected = 4 * Fraction(15, 12) + Fraction(14, 31) * Fraction(15, 12) + Fraction(17, 31) * Fraction(21, 12) + 7 * Fraction(21, 12)
    assert total == expected and round(float(total), 3) == 18.774


def test_one_segment_equals_the_whole_month_kernel_and_deductions_follow_their_segment():
    one = calculate_exact_month_segments(segments=[(21, 31, 2, 1)], days_in_month=31, holiday_days=1, weekly_employed=31,
        weekly_unpaid=2, weekly_sick=1, annual_deduct_unpaid=True, annual_deduct_sick=True)
    assert one == calculate_exact_month(tier=21, days_in_month=31, employed_days=31, unpaid_days=2, sick_days=1,
        holiday_days=1, annual_deduct_unpaid=True, annual_deduct_sick=True)
    two = calculate_exact_month_segments(segments=[(15, 14, 1, 0), (21, 17, 1, 0)], days_in_month=31, holiday_days=0,
        weekly_employed=31, weekly_unpaid=2, weekly_sick=0, annual_deduct_unpaid=True, annual_deduct_sick=False)
    # Mo 4 Dec 2026 22:04 : unpaid absence does not reduce annual either, so each segment carries its full
    # employed days (14 and 17), not the days left after the absence.
    assert two.annual == Fraction(15 * 14 + 21 * 17, 12 * 31)
    for bad in ([(15, 20, 0, 0), (21, 20, 0, 0)], [(22, 5, 0, 0)], [(15, 5, 6, 0)]):
        with pytest.raises(ValueError):
            calculate_exact_month_segments(segments=bad, days_in_month=31, holiday_days=0, weekly_employed=5,
                weekly_unpaid=0, weekly_sick=0, annual_deduct_unpaid=True, annual_deduct_sick=False)


def test_receipt_without_the_marker_stays_valid_and_one_with_it_must_match():
    key = (1, date(2027, 5, 1))
    live = WorkbookTierEvidence({key: 21}, (), {key: ((15, 1, 14), (21, 15, 31))})
    assert receipt_tier_rule_matches({'tier': 21}, live, key)                                  # posted before the rule
    good = {'tier': 21, 'tier_rule': 'day_exact_v1', 'tier_segments': [[15, 1, 14], [21, 15, 31]]}
    assert receipt_tier_rule_matches(good, live, key)
    assert not receipt_tier_rule_matches({**good, 'tier_segments': [[15, 1, 15], [21, 16, 31]]}, live, key)
    assert not receipt_tier_rule_matches({**good, 'tier_rule': 'other'}, live, key)
    assert not receipt_tier_rule_matches(good, WorkbookTierEvidence({key: 21}, (), {}), key)


def test_age_50_before_the_anniversary_in_the_same_month_never_steps_back():
    born, hired = date(1976, 5, 5), date(2025, 5, 20)                  # 50th birthday first, anniversary later
    assert seg(AGE, hired, date(2026, 5, 1), born=born) == ((15, 1, 4), (30, 5, 31))
    assert seg(AGE, hired, date(2026, 6, 1), born=born) == ((30, 1, 30),)


def test_segments_cover_every_day_once_for_many_dates_and_stay_in_the_allowed_tiers():
    from calendar import monthrange
    for hired in (date(2016, 2, 29), date(2020, 1, 31), date(2025, 12, 31), date(2026, 1, 1)):
        for born in (None, date(1976, 2, 29), date(1976, 12, 31)):
            for policy in (OFF, AGE, INS):
                for year in (2026, 2027, 2028):
                    for m in range(1, 13):
                        runs = seg(policy, hired, date(year, m, 1), born=born, insured=Decimal(3))
                        last = monthrange(year, m)[1]
                        assert runs[0][1] == 1 and runs[-1][2] == last
                        assert all(b + 1 == c for (_t, _a, b), (_u, c, _d) in zip(runs, runs[1:]))
                        assert all(t in (15, 21, 30) and a <= b for t, a, b in runs)
                        assert all(runs[i][0] != runs[i + 1][0] for i in range(len(runs) - 1))


def _year_total(policy, hired, born, year):
    from calendar import monthrange
    total = Fraction(0)
    for m in range(1, 13):
        dim = monthrange(year, m)[1]
        total += calculate_exact_month_segments(segments=[(t, b - a + 1, 0, 0) for t, a, b in seg(policy, hired, date(year, m, 1), born=born)],
            days_in_month=dim, holiday_days=0, weekly_employed=dim, weekly_unpaid=0, weekly_sick=0,
            annual_deduct_unpaid=True, annual_deduct_sick=False).annual
    return total


def test_a_full_year_at_one_tier_is_exactly_the_tier_and_a_change_year_is_a_weighted_mean_of_the_tiers_in_force():
    """Mo 30 Nov 2026 12:48:28 AM "no more and no less". Exact fractions, no rounding. Every day weighs 1/(12*days in month) and the
    weights of one calendar year sum to exactly 1, so the total is a weighted mean of the tiers in force that year: never above the
    highest tier in force. It is "between the two tiers" only for a switch inside a full year; a hire year can be below 15 (it is
    pro rata), and a switch on 1 January gives exactly the upper tier."""
    assert _year_total(OFF, date(2020, 1, 1), None, 2027) == 21
    assert _year_total(OFF, date(2026, 1, 1), None, 2026) == 15
    assert _year_total(AGE, date(2020, 1, 1), date(1970, 1, 1), 2027) == 30
    worst = Fraction(0)
    from datetime import timedelta
    day = date(2026, 1, 2)
    while day.year == 2026:                                            # every possible anniversary day of 2027
        total = _year_total(OFF, day, None, 2027)
        assert 15 <= total <= 21
        pro_rata = Fraction((date(2027, day.month, day.day) - date(2027, 1, 1)).days * 15
                            + (date(2028, 1, 1) - date(2027, day.month, day.day)).days * 21, 365)
        worst = max(worst, abs(total - pro_rata))
        day += timedelta(days=1)
    assert worst < Fraction(1, 20)                                      # 12 equal shares vs days/365: under 0.05 day
    for born in (date(1977, 3, 10), date(1976, 12, 31), date(1976, 2, 29)):
        assert 21 <= _year_total(AGE, date(2020, 6, 15), born, 2026) <= 30
        assert 15 <= _year_total(AGE, date(2025, 6, 15), born, 2026) <= 30


def count(policy, hired, month, prior, entered_on, born=None, insured=None):
    return month_segments(policy=policy, hired=hired, born=born, insured=insured, month=month, prior=Decimal(prior), entered_on=entered_on)


def test_insurance_counter_reaches_10_on_the_exact_day_and_a_month_without_entry_date_is_unchanged():
    """Mo 30 Nov 2026 12:43:22 AM and 12:45:45 AM: whole years entered by HR, plus one per completed year; 30 days from the day it reaches 10."""
    from app.department_workbook_tiers import counted_insurance_years
    hired, entered = date(2022, 1, 1), date(2026, 3, 20)
    assert counted_insurance_years(prior=Decimal(7), entered_on=entered, day=date(2026, 3, 19)) is None       # before the entry date
    assert counted_insurance_years(prior=Decimal(7), entered_on=entered, day=date(2026, 3, 20)) == 7
    assert counted_insurance_years(prior=Decimal(7), entered_on=entered, day=date(2029, 3, 19)) == 9
    assert counted_insurance_years(prior=Decimal(7), entered_on=entered, day=date(2029, 3, 20)) == 10
    assert count(INS, hired, date(2029, 3, 1), 7, entered) == ((21, 1, 19), (30, 20, 31))
    assert count(INS, hired, date(2029, 2, 1), 7, entered) == ((21, 1, 28),)
    assert count(INS, hired, date(2029, 4, 1), 7, entered) == ((30, 1, 30),)
    assert count(OFF, hired, date(2029, 3, 1), 7, entered) == ((21, 1, 31),)                                # switch off
    assert count(INS, hired, date(2029, 3, 1), 7, None) == ((21, 1, 31),)                                   # no entry date: per-month rule
    assert count(INS, hired, date(2026, 3, 1), 10, entered, insured=Decimal(3)) == ((21, 1, 19), (30, 20, 31))


def test_entered_ten_already_is_30_from_the_entry_date_and_a_leap_day_entry_counts_on_28_february():
    hired, entered = date(2022, 1, 1), date(2026, 3, 20)
    assert count(INS, hired, date(2026, 3, 1), 10, entered) == ((21, 1, 19), (30, 20, 31))
    leap = date(2024, 2, 29)
    assert count(INS, hired, date(2025, 2, 1), 9, leap) == ((21, 1, 27), (30, 28, 28))                      # 28 February in a common year
    assert count(INS, hired, date(2025, 3, 1), 9, leap) == ((30, 1, 31),)


def test_earning_binding_covers_entry_date_and_ignores_absent_key():
    from datetime import date
    from app.leave_month_earning import _earning_binding
    base={'id':1,'hire_date':'2020-01-01','birth_date':'1990-01-01','prior_insurance_years':'4'}
    def src(**extra):
        return {'employees':[{**base,**extra}],'service_periods':[],'register':[],'holidays':[]}
    month=date(2026,5,1)
    plain=_earning_binding(src(),month)
    a=_earning_binding(src(insurance_years_entered_on='2026-01-01'),month)
    b=_earning_binding(src(insurance_years_entered_on='2026-02-01'),month)
    assert plain!=a and a!=b


def test_year_total_edge_cases_exact_values():
    """Synthetic edge cases, checked by hand: day weight 1/(12 * days in month), switch day at the new tier, hire day counted."""
    assert _year_total(OFF, date(2026, 5, 15), None, 2027) == Fraction(5, 4) * 4 + Fraction(5, 4) * Fraction(14, 31) + Fraction(7, 4) * Fraction(17, 31) + Fraction(7, 4) * 7
    assert _year_total(OFF, date(2025, 1, 1), None, 2026) == 21                    # switch on 1 January: the whole year at the upper tier
    assert _year_total(OFF, date(2025, 12, 31), None, 2026) == 15 + Fraction(1, 12 * 31) * 6   # switch on 31 December: one day at 21
    # the age-50 birthday on 31 December vs 1 January in the same year: a cliff of about 9 days (reported to the owner as a question)
    late = _year_total(AGE, date(2020, 1, 1), date(1976, 12, 31), 2026)
    early = _year_total(AGE, date(2020, 1, 1), date(1976, 1, 1), 2026)
    assert early == 30 and 21 < late < 21.03 and early - late > 8.9


@pytest.mark.parametrize('hired,entered,start,tier_day', [
    (date(2020, 3, 15), (0, date(2020, 3, 15)), date(2019, 1, 1), date(2030, 3, 15)),      # service and insurance tie
    (date(2020, 3, 15), (9, date(2025, 3, 14)), date(2019, 1, 1), date(2026, 3, 14)),      # one completed year after the entry date
    (date(2015, 1, 1), (10, date(2024, 6, 1)), date(2019, 1, 1), date(2024, 6, 1)),        # 10 entered: applies from the entry date
    (date(2022, 9, 1), (5, date(2020, 9, 1)), date(2022, 9, 1), date(2025, 9, 1)),         # entry date before hire
    (date(2018, 4, 1), (2, date(2021, 4, 1)), date(2019, 1, 1), date(2028, 4, 1)),         # service wins
    (date(2018, 1, 1), (5, date(2022, 1, 1)), date(2019, 1, 1), date(2027, 1, 1)),         # a later entry date delays the tier
    (date(2019, 1, 1), (6, date(2020, 1, 1)), date(2019, 1, 1), date(2024, 1, 1)),         # edited years restart from the entry date
    (date(2010, 5, 5), (12, date(2026, 1, 10)), date(2019, 1, 1), date(2020, 5, 5)),       # 10 service years passed before the entry date
])
def test_first_30_day_matches_independently_worked_dates(hired, entered, start, tier_day):
    """Dates worked by hand and re-checked by a day scan (round-2 rows, no 29 Feb case), switch on, no age rule."""
    from datetime import timedelta
    from app.department_workbook_tiers import counted_insurance_years
    day, first = start, None
    while day <= date(2040, 1, 1) and first is None:
        insured = counted_insurance_years(prior=Decimal(entered[0]), entered_on=entered[1], day=day)
        if day_tier(policy=INS, hired=hired, born=None, insured=insured, day=day) == 30:
            first = day
        day += timedelta(days=1)
    assert first == tier_day


def test_29_february_entry_date_counts_on_28_february_in_a_non_leap_year():
    """Mo (5:08 AM) decided 28 February for a hire anniversary; the same rule for the entry date is a writer extension."""
    from app.department_workbook_tiers import counted_insurance_years
    entered = date(2024, 2, 29)
    count = lambda d: counted_insurance_years(prior=Decimal(3), entered_on=entered, day=d)
    assert count(date(2024, 2, 29)) == 3 and count(date(2025, 2, 27)) == 3 and count(date(2025, 2, 28)) == 4 and count(date(2025, 3, 1)) == 4
    assert count(date(2028, 2, 28)) == 6 and count(date(2028, 2, 29)) == 7
    assert counted_insurance_years(prior=Decimal(3), entered_on=entered, day=date(2024, 2, 28)) is None


def test_29_february_birthday_turns_50_on_28_february_in_a_common_year():
    """Writer extension of Mo's 28 February answer (asked for the hire anniversary only)."""
    born, hired = date(1976, 2, 29), date(2020, 1, 1)
    assert seg(AGE, hired, date(2026, 2, 1), born=born) == ((21, 1, 27), (30, 28, 28))
    assert seg(AGE, hired, date(2026, 3, 1), born=born) == ((30, 1, 31),)

def test_a_last_day_anniversary_switches_on_the_last_day_only():
    """The boundary at the end of the month: the old tier holds every day before it and the new one takes the last day."""
    hired = date(2026, 3, 31)
    assert seg(OFF, hired, date(2027, 3, 1)) == ((15, 1, 30), (21, 31, 31))
    assert seg(OFF, hired, date(2027, 4, 1)) == ((21, 1, 30),)
    assert day_tier(policy=OFF, hired=hired, born=None, insured=None, day=date(2027, 3, 30)) == 15
    assert day_tier(policy=OFF, hired=hired, born=None, insured=None, day=date(2027, 3, 31)) == 21


@pytest.mark.parametrize("month,expected", [
    (date(2027, 1, 1), ((15, 1, 31),)),
    (date(2027, 2, 1), ((15, 1, 27), (21, 28, 28))),
    (date(2027, 3, 1), ((21, 1, 31),)),
    (date(2027, 5, 1), ((21, 1, 31),)),
    (date(2028, 2, 1), ((21, 1, 29),)),
])
def test_the_months_split_matches_the_rule_on_every_single_day(month, expected):
    """Day by day: the run that covers a day gives the tier that day carries, the runs are adjacent, and equal
    neighbours are merged. The split is read from the same rule, so a month can never print a total its own days do
    not add up to (parent's call, 16 Dec 2026)."""
    from calendar import monthrange

    hired = date(2026, 2, 28)
    runs = seg(OFF, hired, month)
    # The expectation is written from the anniversary itself, not read back out of the function being tested.
    assert runs == expected, runs
    last_day = monthrange(month.year, month.month)[1]
    assert runs[0][1] == 1, runs
    assert runs[-1][2] == last_day, runs
    for position, (tier, first, last) in enumerate(runs):
        if position + 1 < len(runs):
            following = runs[position + 1]
            assert following[1] == last + 1, "the runs must be adjacent"
            assert following[0] != tier, "two equal tiers in a row must be one run"
        for n in range(first, last + 1):
            day = date(month.year, month.month, n)
            assert day_tier(policy=OFF, hired=hired, born=None, insured=None, day=day) == tier, (month, n)
