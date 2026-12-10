"""A stored month written the way a page's own language writes a month."""
from datetime import date


def month_label(value, language: str) -> str:
    """«ديسمبر 2026» / «December 2026» / «2026年12月», or "" when the value is not a stored month.

    The salary certificate's `source['month']` is the ISO date the payroll row carries, so the page printed
    «2026-12-01» in every language until this turned it into a month. It lives here rather than in the route so the
    template can format the value where it is drawn, through the `month_label` filter.
    """
    from app.report_builder import _AR_MONTHS, _L_single

    try:
        day = date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return ""
    if language == "zh":
        return f"{day.year}年{day.month}月"
    return f"{_L_single(_AR_MONTHS[day.month - 1], language)} {day.year}"
