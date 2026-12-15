"""Month preview annual evidence through the same day-exact code the month earning uses.

The preview and the earning must agree, so both resolve the insurance evidence per month from the entry in force
(app.insurance_entries) and take the day runs from `month_segments`. A device that is not the main device holds no
entry history (entries are main-only), and a mirror it can see proves neither freshness nor the first unposted month,
so it returns an explicit "unavailable" result and never a number.
"""
from app.anniversary import completed_years
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from calendar import monthrange

from app.department_workbook_tiers import counted_insurance_years, month_segments
from app.insurance_entries import employee_as_of
from app.leave_policy_preview import LeavePolicy, insurance_years
from app.leave_tier_preview import annual_tier_preview

DEVICE_HISTORY_UNAVAILABLE = 'insurance_history_unavailable_on_device'


@dataclass(frozen=True)
class PreviewSegments:
    segments: tuple[tuple[int, int, int], ...] | None
    reason: str | None


def _date(value):
    return value if isinstance(value, date) or value is None else date.fromisoformat(value)


def effective_device_role(settings) -> str:
    """'secondary' only for an install that has sync enabled and is configured as a secondary device."""
    return 'secondary' if settings.sync_enabled and settings.sync_device_role == 'secondary' else 'main'


def preview_month_segments(*, employee: dict, entries, month: date, policy: LeavePolicy,
                           device_role: str = 'main', current_insurance: Decimal | None = None) -> PreviewSegments:
    """Day runs (tier, first_day, last_day) for `month`, or the reason they cannot be shown.

    employee carries id, hire_date, birth_date, prior_insurance_years, insurance_years_entered_on (ISO strings or
    dates); entries are the employee's history rows (effective_month ISO). `current_insurance` is the same per-month
    value the earning receives."""
    if month.day != 1:
        raise ValueError('Explicit first day of the selected month required.')
    if device_role == 'secondary':
        return PreviewSegments(None, DEVICE_HISTORY_UNAVAILABLE)
    row = employee_as_of(employee, entries, month)
    hired = _date(row['hire_date'])
    born = _date(row.get('birth_date'))
    prior = row.get('prior_insurance_years')
    prior = None if prior is None else Decimal(str(prior))
    entered_on = _date(row.get('insurance_years_entered_on'))
    last = date(month.year, month.month, monthrange(month.year, month.month)[1])
    hold = bool(row.get('_hold_before_entry'))
    counted = counted_insurance_years(prior=prior, entered_on=entered_on, day=last, hold_before=hold)
    insured = counted if counted is not None else insurance_years(prior, current_insurance)
    age = None if born is None else completed_years(born, last)
    # The tier steps on the day of completion, not at the start of the anniversary month (USER_GUIDE.md:386: the tier
    # changes on the completion day itself). The check therefore uses the year of service reached on the month's FIRST
    # day, so no day is priced at a tier the employee has not reached yet, and the split below is what moves the rest of
    # the month to the new tier. The month-only arithmetic moved the tier up to a month early - into the leave balance and
    # the payslip (review, 16 Dec 2026).
    service_year = max(1, completed_years(hired, month) + 1)
    check = annual_tier_preview(service_year=service_year, age_years=age, insured_years=insured, policy=policy,
        previous_service_years=int(row.get('previous_service_years') or 0),
        disability=bool(row.get('disability_category')))   # absent in a version 1 source, which reads as no flag
    if check.unresolved_evidence:
        return PreviewSegments(None, 'unresolved_evidence:' + ','.join(check.unresolved_evidence))
    # The split is built with the same insurance figure the check above resolved. It used to be rebuilt from
    # (prior, current_insurance), so one row could be checked at one tier and split at another (review, 10 Dec 2026).
    return PreviewSegments(month_segments(policy=policy, hired=hired, born=born,
        insured=insured, month=month, prior=prior, entered_on=entered_on, hold_before=hold,
        # The preview resolved 45 above and then threw it away by rebuilding the runs without the flag (reviewer, 9 Dec 2026).
        disability=bool(row.get('disability_category'))), None)
