"""Refuse a stored date that reaches a page as an object instead of as text.

A template gate can only see what a template says; a date can also arrive through an attribute, a macro or a
value the route built. This runs at render time, where the value is what it is, so a screen cannot print a raw
date because of the name it happened to carry (Main, 10 Dec 2026).
"""
from datetime import date, datetime, time


class RawDateOnScreen(ValueError):
    """A stored date or timestamp reached the page without being formatted."""


def strict_finalize(value):
    """Jinja `finalize`: raise for a date, a datetime or a time; every other value passes untouched.

    A date reaches a form field or a link as ISO text through the `iso_input` filter, which returns a string, so
    this never fires on a legitimate ISO input value.
    """
    if isinstance(value, (datetime, date, time)):
        raise RawDateOnScreen(
            f"a stored {type(value).__name__} reached the page unformatted: {value!r}. "
            "Print it through fmt_d, fmt_dt, fmt_m or fmt_time, or through iso_input for a form field."
        )
    return value
