"""Printed money: whole pounds, rounded line by line before anything is added up.

Mo, WhatsApp 6 Dec 2026 22:17–22:19 (through Main): printed amounts carry no piastres ("احبها كده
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


def rounding_gap(net, earnings, deductions, carried) -> Decimal:
    """The pounds whole-pound printing moves, so a row reads across: earnings - deductions + carried + gap = net.

    One equation for every document that prints the gap (the register's own line and the payroll report's column): the
    carry is part of the row's arithmetic, not rounding, so it is subtracted here - on a shortfall row the net is held
    at zero and the excess sits in the carried column, and adding the carry instead printed 2,000 of "rounding" on a
    payroll with no rounding in it at all (reviewer through Main, 9 Dec 2026).
    """
    return (printed_pounds(net) - printed_pounds(earnings) + printed_pounds(deductions) - printed_pounds(carried))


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


def period_range(start, end):
    """A pay period as ONE isolated left-to-right run: `01/12/2026 – 31/12/2026`.

    Two dates with an Arabic word between them are two LTR islands inside an RTL paragraph: the resolver reordered them
    on the paper and, in the register, left the text layer reading end-then-start while the drawing flipped it back, so
    copying or searching the PDF gave the wrong order (reviewer finding through Main, 10 Dec 2026). One isolated run
    keeps the visual order, the text layer and every reader's copy the same, and no word inside it can swallow the text
    that follows.
    """
    return f"\u202a{start.strftime('%d/%m/%Y')} – {end.strftime('%d/%m/%Y')}\u202c"
