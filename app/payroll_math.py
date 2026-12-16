from calendar import monthrange
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


CENT = Decimal("0.01")


class AbsenceDaysOutOfMonth(ValueError):
    """Absence days that cannot exist in the month they are charged in.

    Its own type because a caller has to tell this refusal apart from every other one. The payroll simulation used
    to match the message text, so the day the figure was refused one step earlier the screen told HR the payroll
    engine rejected the row instead of saying the days do not fit the month (10 Dec 2026).
    """


def absence_days_in_month(absence_days: Decimal, year: int, month: int) -> int:
    """The month's real day count, refusing a figure that cannot exist in it.

    One place decides what "fits the month" means, so a caller that has to answer before pricing a day can ask the
    same question the deduction asks, and get the same refusal.
    """
    days_in_month = monthrange(year, month)[1]
    if absence_days < 0 or absence_days > days_in_month:
        raise AbsenceDaysOutOfMonth("Invalid salary or absence days.")
    return days_in_month


def money(value) -> Decimal:
    """The figure rounded the way the ledger rounds it, and a refusal in words when it is not a number.

    `money("1200")` raised AttributeError because a string has no quantize, and the page answered with a server error
    instead of saying what was wrong (review, 16 Dec 2026).
    """
    if not isinstance(value, Decimal):
        try:
            value = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as error:
            raise ValueError('money_value_is_not_a_number') from error
    if not value.is_finite():
        # `Decimal('NaN').quantize(...)` answers NaN, so a NaN figure travelled into the ledger as money, while
        # `Decimal('Infinity')` raised a raw InvalidOperation that became a server error. Neither is a figure the
        # owner can have meant: both are refused in words (16 Dec 2026).
        raise ValueError('money_value_is_not_a_number')
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def money_text(value) -> str:
    """A money figure the owner reads: thousands separators, two decimals, rounded the way the ledger rounds.

    One function for screens and for the written answers, so a figure reads the same in both (DISP-1). A missing
    figure is an em dash, and a value that is not a number is passed through unchanged rather than crashing a page.
    """
    if value is None:
        return "\u2014"
    from decimal import InvalidOperation, localcontext
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    if not number.is_finite():
        # A NaN or infinite figure has no printed form the owner can read; the screen shows the missing-figure dash.
        return "\u2014"
    with localcontext() as ctx:
        ctx.prec = 500
        return f"{money(number):,.2f}"


def hourly_rate(basic_salary: Decimal, daily_hours: Decimal) -> Decimal:
    # `NaN < 0` and `NaN <= 0` are both False, so a NaN satisfied the two checks below, was divided, and came back as a
    # NaN rate that travelled on as money (review, 16 Dec 2026). Converted first, then checked.
    try:
        basic_salary = Decimal(str(basic_salary).strip())
        daily_hours = Decimal(str(daily_hours).strip())
    except (InvalidOperation, ValueError, TypeError, AttributeError) as error:
        raise ValueError("Salary and daily hours must be numbers.") from error
    if not basic_salary.is_finite() or not daily_hours.is_finite():
        raise ValueError("Salary and daily hours must be finite figures.")
    if basic_salary < 0 or daily_hours <= 0:
        raise ValueError("Salary must be non-negative and daily hours must be positive.")
    return basic_salary / (daily_hours * Decimal(30))


def overtime_hourly_rate(basic_salary: Decimal, daily_hours: Decimal) -> Decimal:
    """Overtime hourly rate on BASIC ONLY (Mo, 29 Nov 2026 9:06:51 AM, "1" as a native reply to the 9:05:58 question
    "1 = الأساسي بس زي باقي الحاجات"). No bonus of any kind is in the base. The divisor (30 days x daily hours) is unchanged.

    Does not approve hours or replace same-day attendance review. The explicit
    existing rate divisor is not a shift schedule or an inferred daily award.
    """
    values = (basic_salary, daily_hours)
    if any(not isinstance(v, Decimal) or not v.is_finite() for v in values):
        raise ValueError("Finite Decimal overtime rate values required.")
    if basic_salary < 0 or daily_hours <= 0:
        raise ValueError("Nonnegative overtime basis and positive divisor required.")
    return basic_salary / (Decimal(30) * daily_hours)


def overtime_amount_exact(basic_salary: Decimal, hours: Decimal, divisor: Decimal) -> Decimal:
    """Overtime pay for a number of hours before any rounding, at a precision far beyond the piastre.

    The approved rule rounds the month's overtime once on its total, never day by day. A confirmed day therefore keeps
    its exact value and only the month's sum is rounded. overtime_amount is this figure rounded once, which is what a
    month entered as a single total pays.
    """
    values = (basic_salary, hours, divisor)
    if any(not isinstance(v, Decimal) or not v.is_finite() for v in values):
        raise ValueError("Finite Decimal overtime values required.")
    if basic_salary < 0 or hours < 0 or divisor <= 0:
        raise ValueError("Nonnegative overtime basis and hours, positive divisor required.")
    with localcontext() as ctx:
        # 60 digits: exact for every terminating quotient, and far enough from a half-piastre that a repeating
        # quotient's cut tail can never decide the month's rounding.
        ctx.prec = 60
        return basic_salary * hours / (Decimal(30) * divisor)


def overtime_amount(basic_salary: Decimal, hours: Decimal, divisor: Decimal) -> Decimal:
    """Overtime pay for a number of hours, multiplied first and rounded once (ORDER-1).

    Multiplying the rounded rate by the hours lost a piastre: 3002 basic over an 8 divisor for 3 hours is exactly
    37.525 and the printed figure was 37.52, because the hourly rate was cut to 28 digits before the multiply.
    """
    return money(overtime_amount_exact(basic_salary, hours, divisor))


def absence_deduction_for_days(rate_by_day: dict, days_in_month: int) -> Decimal:
    """Absence charged at the rate in force on each absent day, divided by the month's actual days.

    A basic salary that changes inside the month has no single daily price: charging every absent day at one
    of the two rates is wrong whichever one is chosen. Each absent day is priced at the rate in force on that
    day, the weighted rates are summed exactly, and the sum is rounded once.
    """
    if days_in_month <= 0:
        raise ValueError("days_in_month must be positive.")
    total = Decimal("0")
    for day, weighted_rate in rate_by_day.items():
        if not isinstance(weighted_rate, Decimal) or not weighted_rate.is_finite():
            raise ValueError("Finite Decimal rates required.")
        if weighted_rate < 0:
            raise ValueError("Absence rates cannot be negative.")
        total += weighted_rate
    return money(total / Decimal(days_in_month))


def lateness_deduction_for_days(rate_minutes: dict, daily_hours: Decimal) -> Decimal:
    """Lateness and early departure priced at the rate in force on each charged day.

    rate_minutes maps (day, kind) to the minutes charged that day; the rate in force on that day multiplies them
    before the single division, so a salary that changes inside the month does not re-price days on the other side
    of the change. Multiply first, divide last, round once (ORDER-1).
    """
    if daily_hours is None or daily_hours <= 0:
        raise ValueError("Daily hours must be positive.")
    total = Decimal("0")
    for _key, (rate, minutes) in rate_minutes.items():
        if not isinstance(rate, Decimal) or not rate.is_finite() or rate < 0:
            raise ValueError("Finite non-negative day rates required.")
        total += rate * Decimal(minutes)
    return money(total / (daily_hours * Decimal(30) * Decimal(60)))


def absence_deduction(
    basic_salary: Decimal, year: int, month: int, absence_days: Decimal
) -> Decimal:
    """Absence is charged by the month's actual days, not by 30; the hourly rate keeps the 30-day divisor.

    Both are recorded decisions, so this maths is not to be changed (reviewer3 PAYROLL-3, withdrawn 7 Dec 2026 through
    Instinct). The month's real day count is what the deduction divides by; the 30 divisor belongs to
    overtime_hourly_rate above and stays there.
    """
    if basic_salary < 0:
        raise ValueError("Invalid salary or absence days.")
    days_in_month = absence_days_in_month(Decimal(absence_days), year, month)
    # Multiply first, divide last, round once (ORDER-1): dividing first cut the quotient at 28 digits, so an exact
    # half-piastre landed at x.xx4999... and rounded down. source: none - the exact value is the rule money() states.
    return money(basic_salary * Decimal(absence_days) / Decimal(days_in_month))


# NOT WIRED: nothing in app/ calls prorated_new_hire_salary (git grep, 9 Dec 2026). Fixed to the multiply-first rule
# anyway: dividing first cut the quotient at 28 digits, so an exact half-piastre landed at x.xx4999... and rounded down
# in 3 of 3000 measured cases - the same trap ORDER-1 removed from absence_deduction (10 Dec 2026).
def prorated_new_hire_salary(basic_salary: Decimal, hire_date: date) -> Decimal:
    days_in_month = monthrange(hire_date.year, hire_date.month)[1]
    payable_days = days_in_month - hire_date.day + 1
    if basic_salary < 0:
        raise ValueError("Salary cannot be negative.")
    return money(basic_salary * Decimal(payable_days) / Decimal(days_in_month))
