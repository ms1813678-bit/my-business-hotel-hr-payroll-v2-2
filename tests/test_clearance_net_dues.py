from decimal import Decimal
from fractions import Fraction

import pytest

from app.clearance_dues import ADD, DEDUCT, ClearanceDuesError, ClearanceLeaveLine, INCOMPLETE as LINE_INC
from app.clearance_net_dues import RECEIVED_SOURCE, debt_remaining, net_dues, salary_due_line

D = Decimal


def sal(basic=D('3000'), dim=31, worked=15):
    return salary_due_line(basic_salary=basic, days_in_month=dim, days_worked=worked)


def leave(amount, status=ADD):
    return ClearanceLeaveLine(status, Fraction(0), None if amount is None else D(amount), 'x')


def test_basic_only_over_actual_days_of_month():
    assert sal().amount == D('1451.61')            # 3000 / 31 x 15, no bonus anywhere
    assert sal(dim=30).amount == D('1500.00')      # actual month days, not a fixed 30 for 31-day months
    assert sal(dim=31).amount != sal(dim=30).amount


def test_there_is_no_bonus_input():
    with pytest.raises(TypeError):
        salary_due_line(basic_salary=D('3000'), days_in_month=31, days_worked=15, bonuses=[])


def test_rounding_and_edges():
    assert sal(basic=D('31.00'), worked=Fraction(1, 2)).amount == D('0.50')
    assert sal(worked=0).amount == D('0.00')
    assert sal(basic=D('1'), worked=31).amount == D('1.00')
    assert sal(basic=D('1.55'), dim=30, worked=15).amount == D('0.78')   # 0.775 half-up
    assert sal(basic=D('3000'), dim=28, worked=28).amount == D('3000.00')


@pytest.mark.parametrize('kw', [dict(dim=32), dict(dim=27), dict(worked=32), dict(worked=-1), dict(dim=30.0),
    dict(basic=D('-1')), dict(basic=D('NaN')), dict(basic=3000)])
def test_bad_inputs_raise(kw):
    with pytest.raises(ClearanceDuesError):
        sal(**kw)


def test_net_adds_leave_subtracts_advance():
    assert net_dues(sal(), leave('500.00'), D('1000')).net == D('951.61')
    assert net_dues(sal(), leave('-300.00', DEDUCT), D('1000')).net == D('151.61')
    assert net_dues(sal(), leave('0.00'), D('0')).net == D('1451.61')


def test_any_unknown_part_makes_net_incomplete():
    assert net_dues(sal(), leave(None, LINE_INC), D('0')).reason == 'leave_line_incomplete'
    assert net_dues(sal(), leave('0'), None).reason == 'advance_balance_unknown'
    assert net_dues(sal(), leave('0'), None).net is None
    assert net_dues(sal(), leave(None, LINE_INC), D('0')).net is None


def test_incomplete_salary_line_makes_net_incomplete():
    from app.clearance_net_dues import SalaryDueLine
    assert net_dues(SalaryDueLine('incomplete', None, 'x'), leave('0'), D('0')).reason == 'salary_incomplete'


def test_received_label():
    assert net_dues(sal(), leave('0'), D('0')).received_source == RECEIVED_SOURCE == 'system_computed_hr_review'


def test_advance_input_validated():
    for bad in (D('-1'), 100):
        with pytest.raises(ClearanceDuesError):
            net_dues(sal(), leave('0'), bad)


def test_advance_above_dues_leaves_negative_net_and_open_debt():
    n = net_dues(sal(), leave('0.00'), D('5000'))
    assert n.net == D('-3548.39') and n.debt_owed_by_employee == D('3548.39')
    assert n.payable_to_employee == D('0.00') and n.settlement_open is True


def test_dues_above_advance_is_payable_and_closed():
    n = net_dues(sal(), leave('500.00'), D('1000'))
    assert n.payable_to_employee == D('951.61') and n.debt_owed_by_employee == D('0.00')
    assert n.settlement_open is False


def test_exact_zero_net_is_closed():
    n = net_dues(sal(basic=D('31'), worked=31), leave('0.00'), D('31'))
    assert n.net == D('0.00') and n.settlement_open is False and n.debt_owed_by_employee == 0


def test_small_negative_net_is_debt_not_payable():
    n = net_dues(sal(basic=D('31'), worked=31), leave('0.00'), D('31.50'))
    assert n.net == D('-0.50') and n.payable_to_employee == D('0.00')
    assert n.debt_owed_by_employee == D('0.50') and n.settlement_open is True


def test_unknown_advance_keeps_settlement_open():
    assert net_dues(sal(), leave('0'), None).settlement_open is True


def test_debt_remaining_partial_then_closed():
    assert debt_remaining(D('100.00'), []) == (D('100.00'), True)
    assert debt_remaining(D('100.00'), [D('40')]) == (D('60.00'), True)
    assert debt_remaining(D('100.00'), [D('40'), D('60')]) == (D('0.00'), False)


def test_debt_payment_validation():
    for bad in ([D('101')], [D('0')], [D('-1')], [D('60'), D('50')], [60]):
        with pytest.raises(ClearanceDuesError):
            debt_remaining(D('100.00'), bad)


# Hand examples, basic only. salary = basic / actual days of month x days worked, half-up to cents.
HAND = [
    # basic, dim, worked, leave line, advance, net, payable, debt, open
    ('3000', 31, 15, '0.00', '5000', '-3548.39', '0.00', '3548.39', True),     # 1451.61 - 5000
    ('3000', 31, 15, '500.00', '1000', '951.61', '951.61', '0.00', False),      # 1451.61 + 500 - 1000
    ('3000', 31, 15, '-300.00', '1000', '151.61', '151.61', '0.00', False),     # before six months
    ('3000', 30, 30, '0.00', '3000', '0.00', '0.00', '0.00', False),            # exact zero closes
    ('3000', 30, 30, '0.00', '3000.01', '-0.01', '0.00', '0.01', True),         # one cent owed stays open
    ('3000', 28, 14, '0.00', '1500.00', '0.00', '0.00', '0.00', False),         # February, half month
    ('3000', 31, 0, '0.00', '100', '-100.00', '0.00', '100.00', True),          # left before working any day
    ('3000', 31, 15, '-1451.61', '0', '0.00', '0.00', '0.00', False),
    ('3000', 31, 15, '-1500.00', '0', '-48.39', '0.00', '48.39', True),         # deduction bigger than salary
]


@pytest.mark.parametrize('basic,dim,worked,leave_amt,advance,net,payable,debt,is_open', HAND)
def test_hand_examples_net_payable_debt_and_open(basic, dim, worked, leave_amt, advance, net, payable, debt, is_open):
    status = DEDUCT if D(leave_amt) < 0 else ADD
    n = net_dues(sal(basic=D(basic), dim=dim, worked=worked), leave(leave_amt, status), D(advance))
    assert (n.net, n.payable_to_employee, n.debt_owed_by_employee, n.settlement_open) == (
        D(net), D(payable), D(debt), is_open)
    assert n.payable_to_employee * n.debt_owed_by_employee == 0          # never both
    assert n.net == n.payable_to_employee - n.debt_owed_by_employee


def test_payments_close_the_hand_example_exactly():
    n = net_dues(sal(), leave('0.00'), D('5000'))
    remaining, still_open = debt_remaining(n.debt_owed_by_employee, [D('1000'), D('2548.39')])
    assert (remaining, still_open) == (D('0.00'), False)
    assert debt_remaining(n.debt_owed_by_employee, [D('1000')]) == (D('2548.39'), True)
