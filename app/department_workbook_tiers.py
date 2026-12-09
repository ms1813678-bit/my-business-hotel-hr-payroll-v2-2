"""Resolve month tier evidence, never infer insurance from service or identity.

Per-month age evaluation dates and current insured years are explicit inputs,
not selected by this module. Birth/prior insurance come from locked sourcefacts.
Returns unresolved evidence rather than silently accepting provisional15/21.

Day-exact tier switch (Mo 30 Nov 2026 00:41, option 1: "the switch happens on the anniversary day, pro rata by days"):
`segments` splits each month into (tier, from_day, to_day) runs. The service-year step happens ON the anniversary day and
the age-50 step ON the birthday. A 29 February anniversary counts on 28 February in a non-leap year (Mo 30 Nov 2026
5:08 AM, "28 فبراير", answering the hire-anniversary question; the same rule is applied to the birthday and the insurance
entry date as a writer default, not asked separately). Insurance years: HR enters whole years plus the entry date and the counter grows one per completed year, so the
30-day tier starts on the exact day the 10th insured year completes (Mo, counter answers 00:43 and 00:45). `tiers` keeps the
whole-month tier that earlier receipts recorded, so receipts posted before this rule still verify.
"""
import json
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.department_workbook_source import WorkbookSourceFacts
from app.insurance_entries import employee_as_of
from app.leave_policy_preview import LeavePolicy, insurance_years
from app.leave_tier_preview import annual_tier_preview


class UnresolvedTierEvidence(ValueError):
    """Tier evidence is missing for named employees and months; carries them so a screen can say who and what.

    Stays a ValueError so every existing refusal path keeps refusing exactly as before; the detail is extra.
    """

    def __init__(self, unresolved):
        self.unresolved = tuple(unresolved)
        super().__init__('Explicit tier evidence unresolved; no default or guessed entitlement.')


def receipt_tier_rule_matches(old: dict, tiers: "WorkbookTierEvidence", key: tuple[int, date]) -> bool:
    """A receipt without the version marker was earned under the whole-month rule and stays valid as posted.
    A receipt with the marker must carry exactly the day segments the same evidence resolves to now."""
    if 'tier_rule' not in old:
        return True
    live = tiers.segments.get(key, ())
    return old['tier_rule'] == 'day_exact_v1' and bool(live) and old.get('tier_segments') == [list(x) for x in live]


@dataclass(frozen=True)
class WorkbookTierEvidence:
    tiers: dict[tuple[int, date], int]
    unresolved: tuple[tuple[int, date, str], ...]
    segments: dict[tuple[int, date], tuple[tuple[int, int, int], ...]] = field(default_factory=dict)


from app.anniversary import completed_years  # noqa: E402,F401  (one shared 29 February rule)


def counted_insurance_years(*, prior: Decimal | None, entered_on: date | None, day: date,
                            hold_before: bool = False) -> Decimal | None:
    """Insurance counter (Mo 30 Nov 2026 12:45:45 AM): entered whole years plus one per completed year since the entry date.
    None when there is no counter on that day (no entry date, or a day before it), so the per-month value is used."""
    if prior is None or entered_on is None:
        return None
    if day < entered_on:
        # Mo 30 Nov 2026 11:09 (Q1, option 1): a typed HR entry applies from the first day of its still-open month, so
        # days before its typed date count the typed whole years without growth. Rows without entries keep None.
        return prior if hold_before else None
    return prior + completed_years(entered_on, day)


def day_tier(*, policy: LeavePolicy, hired: date, born: date | None, insured: Decimal | None, day: date,
             disability: bool = False) -> int:
    """The tier one calendar day carries. Unresolved evidence is handled by the caller before this is used."""
    # Article 124 of law 14/2025 gives persons with disabilities and dwarfs 45 days as a category of its own, so the
    # recorded flag wins over every other category on every day of the month, not from the second year. Without this
    # the segments a month is earned from carried 15/21/30 while the resolved tier said 45, and the workbook printed 45
    # while the accrual paid 21 (reviewer, 9 Dec 2026).
    if disability:
        return 45
    # Known limit: service years count from hire_date only; separate EmployeeServicePeriod rows (rehire after a break) are not read.
    completed = completed_years(hired, day)
    service_year = max(1, completed + 1)
    # Mo 30 Nov 2026 00:43: the 30-day tier also applies at 10 years of service in the hotel, on the 10th anniversary day.
    # Mo 30 Nov 2026 (relayed 1:25 AM): independent of the insurance-years switch, 10 completed service years give 30 on their own.
    if completed >= 10:
        return 30
    if policy.tier30_by_age_50 and born is not None:
        if completed_years(born, day) >= 50:
            return 30
    if policy.tier30_by_insurance_years and insured is not None and insured >= 10:
        return 30
    return 15 if service_year == 1 else 21


def month_segments(*, policy: LeavePolicy, hired: date, born: date | None, insured: Decimal | None,
                   month: date, prior: Decimal | None = None,
                   entered_on: date | None = None, hold_before: bool = False,
                   disability: bool = False) -> tuple[tuple[int, int, int], ...]:
    """(tier, from_day, to_day) runs covering day 1..last day of the month, adjacent equal tiers merged."""
    last = monthrange(month.year, month.month)[1]
    runs: list[list[int]] = []
    for n in range(1, last + 1):
        day = date(month.year, month.month, n)
        counted = counted_insurance_years(prior=prior, entered_on=entered_on, day=day, hold_before=hold_before)
        tier = day_tier(policy=policy, hired=hired, born=born, insured=insured if counted is None else counted, day=day,
                        disability=disability)
        if runs and runs[-1][0] == tier:
            runs[-1][2] = n
        else:
            runs.append([tier, n, n])
    return tuple((t, a, b) for t, a, b in runs)


def resolve_workbook_tiers(*, facts: WorkbookSourceFacts, policy: LeavePolicy,
                           age_evaluation_dates: dict[date, date],
                           current_insurance_years: dict[tuple[int, date], Decimal | None]) -> WorkbookTierEvidence:
    source = json.loads(facts.canonical_json)
    target = date.fromisoformat(source['month_start'])
    months = tuple(date(target.year, m, 1) for m in range(1, target.month + 1))
    if set(age_evaluation_dates) != set(months):
        raise ValueError('Explicit complete age evaluation schedule required.')
    ids = {row['id'] for row in source['employees']}
    if set(current_insurance_years) != {(i, m) for i in ids for m in months}:
        raise ValueError('Explicit current insurance evidence coverage required.')
    tiers = {}; unresolved = []; segments = {}
    entries = source.get('insurance_entries', {})
    for base in source['employees']:
        i = base['id']
        hired = date.fromisoformat(base['hire_date'])
        for month in months:
            employee = employee_as_of(base, entries.get(str(i)), month)
            born = date.fromisoformat(employee['birth_date']) if employee['birth_date'] else None
            prior = Decimal(employee['prior_insurance_years']) if employee['prior_insurance_years'] is not None else None
            evaluated = age_evaluation_dates[month]
            if type(evaluated) is not date or (evaluated.year, evaluated.month) != (month.year, month.month):
                raise ValueError('Age evaluation date must be explicit and within its month.')
            if born is not None and born > evaluated:
                raise ValueError('Birth date is after age evaluation date.')
            entered_on = date.fromisoformat(employee['insurance_years_entered_on']) if employee.get('insurance_years_entered_on') else None
            hold = bool(employee.get('_hold_before_entry'))
            counted = counted_insurance_years(prior=prior, entered_on=entered_on, day=evaluated, hold_before=hold)
            age = None if born is None else completed_years(born, evaluated)
            # Tier change is in anniversary MONTH, not anniversary day.
            service_year = max(1, month.year - hired.year + 1 - (month.month < hired.month))
            result = annual_tier_preview(service_year=service_year, age_years=age,
                insured_years=counted if counted is not None else insurance_years(prior, current_insurance_years[i, month]),
                policy=policy, previous_service_years=int(employee.get('previous_service_years') or 0),
                # Version 1 sources carry no flag, so an old source reads as "no flag" and its tier is unchanged.
                disability=bool(employee.get('disability_category')))
            if result.unresolved_evidence:
                unresolved.extend((i, month, key) for key in result.unresolved_evidence)
            else:
                tiers[i, month] = result.tier
                segments[i, month] = month_segments(policy=policy, hired=hired, born=born,
                    insured=insurance_years(prior, current_insurance_years[i, month]), month=month,
                    prior=prior, entered_on=entered_on, hold_before=hold,
                    # Version 1 sources carry no flag, so an old source reads as "no flag" and its segments are unchanged.
                    disability=bool(employee.get('disability_category')))
    return WorkbookTierEvidence(tiers, tuple(unresolved), segments)
