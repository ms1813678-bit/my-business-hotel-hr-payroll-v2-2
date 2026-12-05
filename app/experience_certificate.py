"""Experience certificate: the mechanics only. The certificate's paragraph is Mo's text and has not
arrived, so the document stays in a pending state and this module prints nothing.

Decided by Mo (2 Dec 2026 16:34-16:35, "تمام على كله", recorded in
my-business-hotel-forms-and-scope-additions):
- issued on request after six months of service;
- for a re-hired employee all service periods are added together;
- a leaver's certificate is dated to his last working day;
- signed by the HR manager with a stamp box;
- Arabic + Chinese on one sheet in every UI language, hotel name in English (Mo, 5 Dec 2026).

This module carries no wording: no Arabic, English or Chinese string lives here. The state names are
internal keys, and the screen prints approved strings from app/i18n.py.
"""
from datetime import date
from decimal import Decimal

MIN_SERVICE_MONTHS = Decimal("6")
# 30-day months are the payroll convention in this system (basic salary is divided by 30).
DAYS_PER_MONTH = Decimal("30")


def service_days(periods, as_of: date) -> int:
    """Days of service across every period, added together, clipped to the day the certificate is asked for."""
    total = 0
    for period in periods:
        start = period.start_date
        end = period.end_date or as_of
        if end > as_of:
            end = as_of
        if start > end:
            continue
        total += (end - start).days + 1
    return total


def service_months(periods, as_of: date) -> Decimal:
    return (Decimal(service_days(periods, as_of)) / DAYS_PER_MONTH).quantize(Decimal("0.01"))


def last_working_day(employee, periods) -> date | None:
    """A leaver's certificate is dated to his last working day; an active employee has none."""
    if getattr(employee, "status", "active") == "active":
        return None
    ends = [period.end_date for period in periods if period.end_date is not None]
    return max(ends) if ends else None


def certificate_date(employee, periods, as_of: date) -> date:
    return last_working_day(employee, periods) or as_of


def state(employee, periods, as_of: date) -> dict:
    """What the certificate screen is allowed to do right now.

    ``document`` is always ``pending`` until Mo's paragraph arrives: the mechanics are ready, the text is
    not, and nothing here invents a line of it.
    """
    months = service_months(periods, as_of)
    eligible = months >= MIN_SERVICE_MONTHS
    return {
        "eligible": eligible,
        "months": months,
        "days": service_days(periods, as_of),
        "state": "pending" if eligible else "below_minimum",
        "document": "pending",
        "date": certificate_date(employee, periods, as_of),
        "last_working_day": last_working_day(employee, periods),
        "signatures": ("hr_manager", "stamp"),
    }
