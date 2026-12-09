"""Printed money: whole pounds, rounded line by line before anything is added up.

Mo, 5 Dec 2026 through Main: printed amounts carry no piastres ("احبها كده
0123456789"). Each line is rounded to the nearest pound first and the printed
total is the sum of those printed lines, so a sheet can never show a total that
disagrees with the rows above it. The arithmetic behind the figures keeps its
decimals; only what is printed changes.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

POUND = Decimal('1')


def printed_pounds(value) -> Decimal:
    """The amount as it is printed: the nearest whole pound, halves up.

    A NaN or an infinity has no printed form. It used to reach quantize and come back as an InvalidOperation from deep
    inside decimal, which is not a rejection any page can report (reviewer3 M10, 9 Dec 2026), so it is refused here by
    name instead.
    """
    if isinstance(value, Decimal):
        number = value
    else:
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError("printed_pounds needs a number.") from exc
    if not number.is_finite():
        raise ValueError("printed_pounds cannot print a non-finite number.")
    return number.quantize(POUND, rounding=ROUND_HALF_UP)


def printed_total(values) -> Decimal:
    """A total that equals the sum of the printed lines exactly."""
    return sum((printed_pounds(value) for value in values), Decimal(0))


def fmt_pounds(value) -> str:
    """The printed text: thousands separated, no decimals, no currency."""
    if value is None:
        return '—'
    return f"{int(printed_pounds(value)):,}"


def display_amount_text(text) -> str:
    """A typed amount as it is printed: whole pounds when it parses, the text unchanged when it does not.

    The clearance sheet is filled by hand, so a figure typed as 1234.56 prints 1,235 while the stored value behind it
    keeps its piastres (Mo, 6 Dec 2026 through Main: display rounds, the stored amount does not).
    """
    raw = (text or "").strip()
    if not raw:
        return raw
    try:
        return fmt_pounds(Decimal(raw))
    except (InvalidOperation, ValueError):
        return raw
