"""Pure annual tier preview, no date/insurance inference or balance posting."""
from dataclasses import dataclass
from decimal import Decimal

from app.leave_policy_preview import LeavePolicy


@dataclass(frozen=True)
class AnnualTierPreview:
    tier: int
    unresolved_evidence: tuple[str, ...]


def annual_entitlement_days(*, tier: int, disability_category: bool = False, hazardous_work: bool = False) -> int:
    """The year's annual entitlement in days, from the tier and the two recorded facts (Main, 8 Dec 2026).

    The disability category carries 45 days whatever the tier is; hazardous or remote work adds seven days to the
    tier. Both are annual entitlements accrued by the same daily rule as 15/21/30, and neither touches the balance
    rules or the cash settlement: the year's balance stays entitlement minus what was used.
    """
    if isinstance(tier, bool) or not isinstance(tier, int) or tier not in (15, 21, 30):
        raise ValueError('Annual tier must be 15, 21 or 30 days.')
    if not isinstance(disability_category, bool) or not isinstance(hazardous_work, bool):
        raise TypeError('The disability and hazardous-work facts must be explicit booleans.')
    if disability_category:
        return 45
    return tier + (7 if hazardous_work else 0)


def annual_tier_preview(*, service_year: int, age_years: int | None,
                        insured_years: Decimal | None,
                        policy: LeavePolicy, previous_service_years: int = 0) -> AnnualTierPreview:
    """Caller supplies anniversary-month service-year classification explicitly.

    Unknown enabled evidence is visible, not silently assumed below threshold.
    A30-day qualifying fact is enough even when the alternative is unknown.
    Returned provisional tier must not be posted while unresolved evidence
    remains. No birth date/insurance value is derived from national ID/tenure.
    previous_service_years is the finished number HR enters and is added to the hotel's own completed years; the
    date it was recorded (previous_service_as_of) documents the entry and is never part of this sum (Main, 8 Dec 2026).
    """
    if isinstance(service_year, bool) or not isinstance(service_year, int) or service_year < 1:
        raise ValueError('Explicit positive service year required.')
    if (isinstance(previous_service_years, bool) or not isinstance(previous_service_years, int)
            or previous_service_years < 0):
        raise ValueError('Previous service years must be an explicit nonnegative integer.')
    if age_years is not None and (isinstance(age_years, bool) or not isinstance(age_years, int) or age_years < 0):
        raise ValueError('Age must be explicit nonnegative integer or unknown.')
    if insured_years is not None and (not isinstance(insured_years, Decimal)
            or not insured_years.is_finite() or insured_years < 0):
        raise ValueError('Insurance years must be explicit nonnegative Decimal or unknown.')
    # Mo, 30 Nov 2026: ten completed service years in the hotel give the 30-day tier on their own, independent of
    # the age and insurance switches and even when that evidence is unknown. Same rule as day_tier; the service
    # year here is the anniversary-month classification, so ten completed years is service year 11 and up (H1/H2).
    # Main's queue item 1 (8 Dec 2026): the ten years that qualify are the hotel's own completed years plus the
    # service completed elsewhere that HR recorded. service_year counts the year in progress, so completed hotel
    # years is service_year - 1, and a blank field adds nothing.
    if service_year - 1 + previous_service_years >= 10:
        return AnnualTierPreview(30, ())
    if ((policy.tier30_by_age_50 and age_years is not None and age_years >= 50)
            or (policy.tier30_by_insurance_years and insured_years is not None and insured_years >= 10)):
        return AnnualTierPreview(30, ())
    unresolved = []
    if policy.tier30_by_age_50 and age_years is None:
        unresolved.append('age_years')
    if policy.tier30_by_insurance_years and insured_years is None:
        unresolved.append('insured_years')
    return AnnualTierPreview(15 if service_year == 1 else 21, tuple(unresolved))
