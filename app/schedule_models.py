"""Schedule week constants and pure helpers (U1). The table classes live in app/models.py; this module imports nothing from it.

Mo, 4 Dec 2026: the shift schedule is the second source. Weekly Saturday to Friday for housekeeping and reception.
Cells are keyed by DATE, so a week across two months needs no special case.
"""
from datetime import date, timedelta

WEEK_STATUSES: tuple[str, ...] = ("draft", "returned", "approved")
CELL_KINDS: tuple[str, ...] = ("shift", "off", "leave")
SATURDAY = 5  # date.weekday(): Monday 0 ... Saturday 5

# The two departments with a weekly schedule, matched on the Arabic name or the English one, case-insensitively (SCH-5,
# 9 Dec 2026). The screen matched Department.name literally while the workbook matched name or name_en, so a department
# carrying an Arabic name with "Housekeeping" as its English name exported from one path and was missing from the other.
WEEKLY_DEPARTMENT_NAMES: tuple[str, ...] = ("housekeeping", "reception")


def weekly_department_key(department) -> str | None:
    """Which weekly department this row is, by either name, case-insensitively; None when it is neither."""
    names = {(getattr(department, "name", "") or "").strip().casefold(),
             (getattr(department, "name_en", "") or "").strip().casefold()}
    for key in WEEKLY_DEPARTMENT_NAMES:
        if key in names:
            return key
    return None


def is_week_start(day: date) -> bool:
    return day.weekday() == SATURDAY


def week_dates(week_start: date) -> list[date]:
    """The seven dates of a week, Saturday to Friday."""
    if not is_week_start(week_start):
        raise ValueError("week_start must be a Saturday")
    return [week_start + timedelta(days=i) for i in range(7)]
