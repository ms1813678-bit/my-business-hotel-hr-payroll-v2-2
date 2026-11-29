"""Leave cash is basic salary / 30 only. No bonus of any type counts (Mo, WhatsApp 29 Nov 00:39:02 and 00:43:29)."""
import inspect
from decimal import Decimal
from fractions import Fraction

import pytest

from app.leave_cash_math import calculate_leave_cash


def test_signature_has_no_bonus_parameter():
    assert list(inspect.signature(calculate_leave_cash).parameters) == ['days', 'basic_salary']


@pytest.mark.parametrize('name', ['performance_bonus', 'other_bonus', 'bonus', 'allowance'])
def test_any_bonus_argument_is_refused(name):
    with pytest.raises(TypeError):
        calculate_leave_cash(days=Decimal(2), basic_salary=Decimal(3000), **{name: Decimal(500)})


def test_two_days_on_3000_basic_is_200():
    result = calculate_leave_cash(days=Decimal(2), basic_salary=Decimal(3000))
    assert result.cash_egp == Decimal('200.00') and result.daily_rate_exact == 100
    assert not hasattr(result, 'performance_bonus')


def test_rate_is_exactly_basic_over_thirty_for_many_days():
    for n in range(1, 40):
        got = calculate_leave_cash(days=Fraction(n, 4), basic_salary=Decimal('4321.55'))
        assert got.cash_exact == Fraction(n, 4) * Fraction(Decimal('4321.55')) / 30
