"""A typed money figure is parsed once: no silent rounding, no silent truncation, no amount the columns cannot hold."""
from decimal import Decimal

import pytest

from app.money_input import MAX_INPUT_AMOUNT, exact_amount


def test_fewer_decimals_are_completed_not_refused():
    assert exact_amount("100.5") == Decimal("100.50")
    assert exact_amount(1250) == Decimal("1250.00")
    assert exact_amount(" 7 ") == Decimal("7.00")


@pytest.mark.parametrize("value", ["1250.005", "0.001", "3.999"])
def test_more_than_two_decimals_is_refused_rather_than_rounded(value):
    with pytest.raises(ValueError) as refusal:
        exact_amount(value)
    assert "two decimals" in str(refusal.value)


@pytest.mark.parametrize("value", ["0", "0.00", "-5", "-0.01"])
def test_zero_and_negative_are_refused(value):
    with pytest.raises(ValueError):
        exact_amount(value)


@pytest.mark.parametrize("value", ["10000000000", "1e10", "1e30", "99999999999999999999"])
def test_above_the_ceiling_is_refused_with_a_sentence(value):
    with pytest.raises(ValueError) as refusal:
        exact_amount(value)
    assert "largest amount" in str(refusal.value)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "abc", ""])
def test_nothing_that_is_not_a_finite_number_passes(value):
    with pytest.raises(ValueError):
        exact_amount(value)


def test_the_ceiling_itself_passes():
    assert exact_amount(MAX_INPUT_AMOUNT) == MAX_INPUT_AMOUNT
