"""One parse for a money figure typed into a form.

A form field typed as Decimal accepts 1e10, 100.005 and 3.999 alike. The database column is Numeric(12, 2), so an amount
with more decimals used to be rounded by the database and a huge one overflowed into a generic failure page. Nothing
typed is rounded or cut here: a figure with more than two decimals is refused, a figure with fewer is completed to two,
and the ceiling is the widest amount the money words and the columns carry.
"""
from decimal import Decimal, InvalidOperation

# Ten digits of pounds and two of piastres: the widest amount the words carry (forms_advance.amount_words_en refuses
# anything above it) and the width of every money column.
MAX_INPUT_AMOUNT = Decimal("9999999999.99")
CENT = Decimal("0.01")


class AmountInputError(ValueError):
    """A refused typed amount, with the reason the screen needs to name.

    One blanket sentence told the clerk nothing: "enter a positive amount with at most two decimals" was shown for a
    word, a value of infinity and a third decimal alike. The reason travels with the refusal so each one gets its own
    sentence (AMT-1, 14 Dec 2026).
    """

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def exact_amount(value) -> Decimal:
    """Return the amount as money, or raise ValueError saying what is wrong with it.

    Fewer than two decimals are completed (100.5 -> 100.50). More than two are refused rather than rounded, because
    rounding a typed figure without telling the owner changes the money he asked for.
    """
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ArithmeticError, ValueError):
        raise AmountInputError("not_a_number", "Enter the amount in numbers.") from None
    if not amount.is_finite():
        raise AmountInputError("not_finite", "Enter a finite amount.")
    # Sign and ceiling are checked before quantize: quantizing 1e30 raises InvalidOperation, which is an
    # ArithmeticError and not a ValueError, so it escaped the route's handler as a 500.
    if amount <= 0:
        raise AmountInputError("not_positive", "Enter a positive amount.")
    if amount > MAX_INPUT_AMOUNT:
        raise AmountInputError("too_large", "The amount is above the largest amount the program accepts.")
    if amount != amount.quantize(CENT):
        raise AmountInputError("too_many_decimals", "Enter the amount with at most two decimals.")
    return amount.quantize(CENT)
