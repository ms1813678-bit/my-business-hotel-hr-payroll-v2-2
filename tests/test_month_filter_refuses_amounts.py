"""The month filter prints a month, and refuses anything that is not one.

`fmt_month` sits one character from `fmt_money`, and the gate that reads templates could not tell a truncated amount
filter from the month filter: it allowed the old `fmt_m` at four line numbers and the list had already drifted a line
off `payroll_run.html` (full run of 10 Dec 2026). The filter is the second line of defence, so a money figure handed
to it raises instead of printing as a bare number with no thousands separator and no rounding rule.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.main import _fmt_month


@pytest.mark.parametrize("value, expected", [
    (date(2026, 12, 1), "12/2026"),
    (datetime(2026, 1, 31, 8, 0), "01/2026"),
    ("2026-12-01", "12/2026"),
    ("2026-12-01T00:00:00", "12/2026"),
    ("2026-12", "12/2026"),
])
def test_a_stored_month_prints_as_month_and_year(value, expected):
    assert _fmt_month(value) == expected


@pytest.mark.parametrize("value", [Decimal("5000.00"), 5000, 5000.5, "5000.00", "خمسة آلاف"])
def test_an_amount_never_prints_through_the_month_filter(value):
    with pytest.raises(ValueError):
        _fmt_month(value)


def test_a_missing_month_prints_a_dash():
    assert _fmt_month(None) == "—"
    assert _fmt_month("") == "—"


def test_the_certificate_month_reads_as_a_month_in_every_language():
    from app.month_labels import month_label

    assert month_label("2026-12-01", "ar") == "ديسمبر 2026"
    assert month_label("2026-12-01", "en") == "December 2026"
    assert month_label("2026-12-01", "zh") == "2026年12月"
    assert month_label("", "ar") == ""


def test_the_certificate_month_refuses_what_is_not_a_month():
    """A figure that is not a month is refused, not printed blank.

    `month_label` used to answer "" for a Decimal, an int and any string it could not parse, so a page could print an
    empty cell where a month belongs and the guard that was taught to trust this filter said nothing (Main, 10 Dec 2026).
    """
    import pytest

    from app.month_labels import month_label

    for value in (Decimal("4400"), 4400, "not a month", "2026-13-01"):
        with pytest.raises(ValueError):
            month_label(value, "ar")


def test_a_stored_year_month_is_a_month():
    """`2026-12` is how half the tables store a month; it printed as a month through fmt_month and as nothing here."""
    from app.month_labels import month_label

    assert month_label("2026-12", "ar") == "ديسمبر 2026"
    assert month_label("2026-12", "en") == "December 2026"
    assert month_label("2026-12", "zh") == "2026年12月"


def test_no_month_at_all_still_prints_nothing():
    """The absence of a month is not a bad value: a certificate with no source month draws nothing, as before."""
    from app.month_labels import month_label

    assert month_label(None, "ar") == ""
    assert month_label("", "en") == ""
