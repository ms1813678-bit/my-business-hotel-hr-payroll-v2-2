"""Pure rule: a leave tier change applies from its effective year (2026 or later since Mo 30 Nov 12:08:51 AM "2026 كمان"; was 2027).

Owner rule: Mo, WhatsApp 28 Nov 2026 18:32:42, "2- تسري من العام 2027 و 2026 كما هي".
Writer defaults (not Mo decisions): 1 January start, earliest year 2026 (Mo 30 Nov), later-saved wins for the same year."""
from dataclasses import replace

import pytest

from app.leave_policy_effective import (EARLIEST_EFFECTIVE_YEAR, ScheduledPolicy, policy_for_year, required_effective_year, tier_flags,
                                        tiers_changed, validate_effective_year)
from app.leave_policy_store import OWNER_DEFAULT_POLICY

BASE = OWNER_DEFAULT_POLICY
NO_AGE = replace(BASE, tier30_by_age_50=False)
NO_BOTH = replace(BASE, tier30_by_age_50=False, tier30_by_insurance_years=False)


def test_no_schedule_means_the_baseline_for_every_year():
    for year in (2024, 2026, 2027, 2035):
        assert policy_for_year(year, (), BASE) is BASE


def test_a_2027_change_leaves_2026_and_earlier_untouched_and_applies_from_january_2027():
    schedule = (ScheduledPolicy(2027, NO_AGE),)
    assert policy_for_year(2026, schedule, BASE) is BASE
    assert policy_for_year(2025, schedule, BASE) is BASE
    assert policy_for_year(2027, schedule, BASE) is NO_AGE
    assert policy_for_year(2030, schedule, BASE) is NO_AGE


def test_later_scheduled_year_replaces_the_earlier_one_only_from_its_own_year():
    schedule = (ScheduledPolicy(2029, NO_BOTH), ScheduledPolicy(2027, NO_AGE))     # order does not matter
    assert [policy_for_year(y, schedule, BASE) for y in (2026, 2027, 2028, 2029, 2040)] == [BASE, NO_AGE, NO_AGE, NO_BOTH, NO_BOTH]


@pytest.mark.parametrize('bad', [2025, 2000, 0, -1, 2101, True, False, 2027.0, '2027', b'2027'])
def test_effective_year_refusals(bad):
    with pytest.raises(ValueError):
        validate_effective_year(bad)


def test_effective_year_accepts_none_and_the_allowed_range():
    assert validate_effective_year(None) is None and validate_effective_year(2027) == 2027 and validate_effective_year(2100) == 2100


@pytest.mark.parametrize('year', [2025, True, None, '2027'])
def test_scheduled_policy_refuses_bad_years(year):
    with pytest.raises(ValueError):
        ScheduledPolicy(year, NO_AGE)


def test_duplicate_years_and_foreign_objects_are_refused():
    with pytest.raises(ValueError):
        policy_for_year(2028, (ScheduledPolicy(2027, NO_AGE), ScheduledPolicy(2027, NO_BOTH)), BASE)
    with pytest.raises(ValueError):
        policy_for_year(2028, ((2027, NO_AGE),), BASE)
    with pytest.raises(TypeError):
        policy_for_year(2028, (), 'baseline')
    for year in (True, 2027.0, '2027', 1800, 4000):
        with pytest.raises(ValueError):
            policy_for_year(year, (), BASE)


def test_tier_change_needs_a_year_defaulting_to_2026_and_other_edits_must_not_carry_one():
    assert tiers_changed(BASE, NO_AGE) and not tiers_changed(BASE, replace(BASE, annual_deduct_sick=True))
    assert tier_flags(BASE) == (True, True)
    assert required_effective_year(BASE, NO_AGE, None) == 2026          # writer default: Mo 30 Nov 12:08:51 AM "2026 كمان" allows 2026
    assert required_effective_year(BASE, NO_AGE, 2029) == 2029
    with pytest.raises(ValueError):
        required_effective_year(BASE, NO_AGE, 2025)
    assert required_effective_year(BASE, replace(BASE, annual_deduct_sick=True), None) is None
    with pytest.raises(ValueError):
        required_effective_year(BASE, replace(BASE, annual_deduct_sick=True), 2027)


def test_boundary_dec_31_2026_vs_jan_1_2027_is_decided_by_leave_year_only():
    schedule = (ScheduledPolicy(2027, NO_AGE),)
    assert policy_for_year(2026, schedule, BASE) is BASE and policy_for_year(2027, schedule, BASE) is NO_AGE


def test_a_2026_change_applies_to_2026_whole_year_and_not_to_2025():
    """Mo 30 Nov 2026 12:08:51 AM "2026 كمان" (reply to the 12:08:31 question): the earliest effective year is 2026."""
    schedule = (ScheduledPolicy(2026, NO_AGE),)
    assert policy_for_year(2025, schedule, BASE) is BASE
    assert policy_for_year(2026, schedule, BASE) is NO_AGE and policy_for_year(2027, schedule, BASE) is NO_AGE
    assert validate_effective_year(2026) == 2026 and EARLIEST_EFFECTIVE_YEAR == 2026
