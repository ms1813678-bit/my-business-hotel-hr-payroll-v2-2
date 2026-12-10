"""A stored month written the way a page's own language writes a month."""
from datetime import date


def month_label(value, language: str) -> str:
    """«ديسمبر 2026» / «December 2026» / «2026年12月», or "" when there is no month at all.

    The salary certificate's `source['month']` is the ISO date the payroll row carries, so the page printed
    «2026-12-01» in every language until this turned it into a month. It lives here rather than in the route so the
    template can format the value where it is drawn, through the `month_label` filter.

    A value that is not a month is refused, not printed blank: `month_label('not a month')` and `month_label(Decimal)`
    used to return "" and leave an empty cell on a page the guard had already been taught to trust (Main, 10 Dec 2026 -
    protection at render time is not a substitute for protection in the guard, and a blank is not a refusal). A stored
    year-month, `2026-12`, is a month and prints like one; `None` and `""` are the absence of a month, which a page
    draws as nothing.
    """
    if value is None or value == "":
        return ""
    if isinstance(value, date):
        day = value
    else:
        text = str(value).strip()
        try:
            if len(text) == 7 and text[4] == "-":
                day = date.fromisoformat(f"{text}-01")
            else:
                day = date.fromisoformat(text[:10])
        except (TypeError, ValueError):
            raise ValueError(
                f"month_label prints a stored month and got {type(value).__name__}: {value!r}. "
                "A figure that is not a month does not belong in it."
            ) from None
    from app.report_builder import _AR_MONTHS, _L_single

    if language == "zh":
        return f"{day.year}年{day.month}月"
    return f"{_L_single(_AR_MONTHS[day.month - 1], language)} {day.year}"
