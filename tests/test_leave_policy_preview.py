from dataclasses import replace
from decimal import Decimal

import pytest

from app.leave_policy_preview import LeavePolicy, annual_deductible_count, insurance_years


def explicit_policy():
    return LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))


def test_confirmed_default_shape_is_explicit_not_inferred():
    policy = explicit_policy()
    # Mo 4 Dec 2026 21:05 (through Main): unpaid absence never reduces annual, whatever the stored flag says.
    assert annual_deductible_count(7, 7, policy) == 0
    # Mo 4 Dec 2026 22:04 (through Main): sickness does not reduce annual either, whatever the stored flag says.
    assert annual_deductible_count(7, 7, replace(policy, annual_deduct_sick=True)) == 0
    assert annual_deductible_count(7, 7, replace(policy, annual_deduct_unpaid_absence=False)) == 0
    with pytest.raises(TypeError):
        LeavePolicy()


@pytest.mark.parametrize('changes', [{'tier30_by_age_50': 'yes'}, {'annual_year_basis': 'guess'},
    {'cash_basis': 'money'}, {'sick_alert_thresholds': (90, 90)}, {'sick_alert_thresholds': ()}])
def test_bad_policy_does_not_become_defaults(changes):
    with pytest.raises((TypeError, ValueError)):
        replace(explicit_policy(), **changes)


def test_unknown_insurance_does_not_become_zero_or_tenure():
    assert insurance_years(None, Decimal(2)) is None
    assert insurance_years(Decimal(8), None) is None
    assert insurance_years(Decimal('8.25'), Decimal('1.75')) == Decimal('10.00')
    with pytest.raises(ValueError):
        insurance_years(Decimal(-1), Decimal(2))


def test_insurance_sum_near_tier_threshold_is_not_rounded_by_ambient_context():
    from decimal import localcontext

    from app.leave_tier_preview import annual_tier_preview
    with localcontext() as context:
        context.prec = 6
        total = insurance_years(Decimal('9.999999999999999999999999999'),
                                Decimal('0.0000000000000000000000000001'))
        assert total == Decimal('9.9999999999999999999999999991')
        assert annual_tier_preview(service_year=2, age_years=28,
            insured_years=total, policy=explicit_policy()).tier == 21


def test_previous_service_does_not_count_towards_the_ten_years():
    """Mo, 30 Nov 2026: the ten completed years that open the 30-day category are ten years in the hotel.

    Service with another employer reaches the tier through the insurance-years counter, which is its own route. The
    first version of this test asserted the opposite reading of article 124; Main corrected it on 9 Dec 2026.
    """
    from app.leave_tier_preview import annual_tier_preview

    policy = explicit_policy()
    # service_year counts the year in progress, so 4 means three completed years in the hotel
    assert annual_tier_preview(service_year=4, age_years=30, insured_years=Decimal(2), policy=policy).tier == 21
    # Mo, 30 Nov 2026: the ten years are ten years in the hotel, so years recorded elsewhere do not open the 30-day
    # category here. That service reaches the tier through the insurance-years counter, which has its own route
    # (Main, 9 Dec 2026, correcting the earlier reading).
    assert annual_tier_preview(service_year=4, age_years=30, insured_years=Decimal(2), policy=policy,
                               previous_service_years=7).tier == 21
    assert annual_tier_preview(service_year=7, age_years=30, insured_years=None, policy=policy,
                               previous_service_years=4).tier == 21
    assert annual_tier_preview(service_year=4, age_years=30, insured_years=Decimal(2), policy=policy,
                               previous_service_years=6).tier == 21
    # ten completed years in the hotel open the 30-day tier on their own
    assert annual_tier_preview(service_year=11, age_years=30, insured_years=None, policy=policy).tier == 30
    # nine completed years alone stay short of ten, and the eleventh service year opens it
    assert annual_tier_preview(service_year=10, age_years=30, insured_years=Decimal(0), policy=policy).tier == 21
    assert annual_tier_preview(service_year=11, age_years=30, insured_years=Decimal(0), policy=policy).tier == 30
    # nine here plus nine elsewhere stay at 21: the years elsewhere reach the tier through the insurance counter
    assert annual_tier_preview(service_year=10, age_years=30, insured_years=Decimal(0), policy=policy,
                               previous_service_years=9).tier == 21


def test_previous_service_is_a_third_route_not_a_replacement():
    """The age and insurance routes still work alone, and previous service never becomes a required condition."""
    from app.leave_tier_preview import annual_tier_preview

    policy = explicit_policy()
    assert annual_tier_preview(service_year=1, age_years=50, insured_years=None, policy=policy,
                               previous_service_years=0).tier == 30
    assert annual_tier_preview(service_year=1, age_years=29, insured_years=Decimal(10), policy=policy,
                               previous_service_years=0).tier == 30
    with pytest.raises(ValueError):
        annual_tier_preview(service_year=2, age_years=29, insured_years=Decimal(0), policy=policy,
                            previous_service_years=-1)


def test_the_year_carries_the_tier_alone():
    """Law 14/2025, article 124: the categories are 15, 21, 30 and 45 days, and the 45 is a category of its own.

    It is not 21 or 30 plus 45, and it does not wait for a year of service. The seven days for hazardous or remote work
    are not automatic (decree 49/2026 lists the sectors and hotels are not among them), so the flag grants nothing here
    (Main, 9 Dec 2026).
    """
    from app.leave_tier_preview import annual_entitlement_days, annual_tier_preview

    assert annual_entitlement_days(tier=15) == 15
    assert annual_entitlement_days(tier=21) == 21
    assert annual_entitlement_days(tier=30) == 30
    assert annual_entitlement_days(tier=45) == 45
    with pytest.raises(ValueError):
        annual_entitlement_days(tier=52)          # 45 + 7 is not a category
    # the hazardous flag grants nothing by itself
    with pytest.raises(TypeError):
        annual_entitlement_days(tier=21, hazardous_work=True)
    # the disability flag is a category of its own, from the first year, and it wins over the 30
    policy = explicit_policy()
    assert annual_tier_preview(service_year=1, age_years=24, insured_years=None, policy=policy,
                               disability=True).tier == 45
    assert annual_tier_preview(service_year=12, age_years=40, insured_years=Decimal(12), policy=policy,
                               disability=True).tier == 45
    # and it changes nothing for an employee without the flag
    assert annual_tier_preview(service_year=1, age_years=24, insured_years=None, policy=policy).tier == 15


def test_the_month_accrues_the_tier_and_nothing_else():
    """The year accrues tier / 12 / days_in_month per employed day, and the overriding number of days is gone
    (Main, 9 Dec 2026), so no caller can hand the accrual a 28 or a 45 again."""
    from app.leave_day_calculations import annual_month_accrued

    # the accrual carries more precision than the ambient context, so both sides are compared at six places
    sixth = Decimal('0.000001')
    for tier in (15, 21, 30):
        accrued = annual_month_accrued(tier, 30, 30, 0)
        assert accrued.quantize(sixth) == (Decimal(tier) / Decimal(12)).quantize(sixth)
    with pytest.raises(TypeError):
        annual_month_accrued(21, 30, 30, 0, annual_days=28)
