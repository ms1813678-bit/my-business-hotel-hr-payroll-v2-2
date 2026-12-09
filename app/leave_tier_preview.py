"""Pure annual tier preview, no date/insurance inference or balance posting."""
from dataclasses import dataclass
from decimal import Decimal

from app.leave_policy_preview import LeavePolicy


@dataclass(frozen=True)
class AnnualTierPreview:
    tier: int
    unresolved_evidence: tuple[str, ...]


def annual_entitlement_days(*, tier: int) -> int:
    """The year's annual entitlement in days: the tier alone.

    Egyptian labour law 14/2025, article 124, in force from 1 September 2025, lists four categories of annual leave:
    15 days in the first year, 21 from the second, 30 after ten completed years with one employer or more (or past
    fifty), and 45 for persons with disabilities and dwarfs. The 45 is a category of its own, not an addition to the
    30. The seven days for hazardous, harmful or remote work are not automatic: decree 49/2026 lists the sectors and
    hotels are not among them (Main, 9 Dec 2026), so the flag on the record changes nothing here.
    """
    if isinstance(tier, bool) or not isinstance(tier, int) or tier not in (15, 21, 30, 45):
        raise ValueError('Annual tier must be 15, 21, 30 or 45 days.')
    return tier


def annual_tier_preview(*, service_year: int, age_years: int | None,
                        insured_years: Decimal | None,
                        policy: LeavePolicy, previous_service_years: int = 0,
                        disability: bool = False) -> AnnualTierPreview:
    """Caller supplies anniversary-month service-year classification explicitly.

    Unknown enabled evidence is visible, not silently assumed below threshold.
    A30-day qualifying fact is enough even when the alternative is unknown.
    Returned provisional tier must not be posted while unresolved evidence
    remains. No birth date/insurance value is derived from national ID/tenure.
    previous_service_years is the finished number HR enters; the date it was recorded (previous_service_as_of)
    documents the entry. Article 124 of law 14/2025 counts the ten completed years "with one employer or more", so
    service finished outside the hotel adds to the hotel's own completed years for the 30-day category (Main,
    9 Dec 2026, on the legal review). The insurance years stay a separate qualifying route of their own.

    disability is the employee's recorded leave-law flag: article 124 gives persons with disabilities and dwarfs 45
    days as a category of its own, so it wins over every other category rather than adding to it.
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
    # service_year counts the year in progress, so the hotel's own completed years is service_year - 1, and a blank
    # previous-service field adds nothing. The ten years that open the 30-day tier are the hotel's own completed years
    # PLUS the finished years HR records as previous service: article 124 counts them "with one employer or more", so
    # service finished elsewhere is not a separate route - it adds to the same count (Main, 9 Dec 2026, on the legal
    # review). This comment used to say the opposite of the code below it, which is a trap for the next reader.
    if disability:
        return AnnualTierPreview(45, ())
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
