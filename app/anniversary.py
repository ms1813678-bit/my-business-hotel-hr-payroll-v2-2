"""One rule for yearly dates: a 29 February birth or insurance date counts as 28 February
in a year without a 29 February."""
from calendar import monthrange
from datetime import date


def anniversary_in_year(start: date, year: int) -> date:
    return date(year, start.month, min(start.day, monthrange(year, start.month)[1]))


def completed_years(start: date, day: date) -> int:
    """Whole years from start to day."""
    return day.year - start.year - (day < anniversary_in_year(start, day.year))
