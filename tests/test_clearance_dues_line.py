from decimal import Decimal
from fractions import Fraction

import pytest

from app.clearance_dues import (ADD, DEDUCT, INCOMPLETE, NO_DECISION, ClearanceDuesError, ClearanceLeaveLine,
    clearance_leave_line, consumption_payload, leave_line_fresh)

OP = 'a' * 64


VAL = 'owner decision 29 Nov: taken days x basic salary only / 30, bonuses excluded from all dues and deductions'
INFO = 'owner decision 29 Nov: decided days x basic salary only / 30, bonuses excluded from all dues and deductions'
OLD = 'writer default: taken days x (basic + performance bonus) / 30'
BASIS = dict(payroll_item_id=7, period_start='2026-02-01', period_end='2026-02-28')
EV = 'e1'


def decision(**kw):
    base = dict(operation_id=OP, evidence_sha256=EV, mode='days', days='6', under_six_months=False,
        information_amount='660.00', deduction_days=None, deduction_amount=None,
        basis=dict(BASIS), deduction_valuation=VAL, information_valuation=INFO)
    base.update(kw)
    if 'entitlement_cancelled' not in kw:
        base['entitlement_cancelled'] = base['under_six_months'] is True
    if base['under_six_months'] is True and 'days' not in kw:
        base['days'] = '0/1'
    return base


def test_six_months_or_more_adds_decided_days_value():
    line = clearance_leave_line(decision())
    assert (line.status, line.days, line.signed_amount) == (ADD, Fraction(6), Decimal('660.00'))


def test_none_decided_adds_zero_not_incomplete():
    line = clearance_leave_line(decision(mode='none', days='0', information_amount=None))
    assert (line.status, line.signed_amount) == (ADD, Decimal('0.00'))


def test_before_six_months_cancels_entitlement_and_deducts_taken_ignoring_decided_days():
    line = clearance_leave_line(decision(under_six_months=True, deduction_days='3', deduction_amount='330.00'))
    assert (line.status, line.days, line.signed_amount) == (DEDUCT, Fraction(0), Decimal('-330.00'))


def test_before_six_months_nothing_taken_is_zero():
    line = clearance_leave_line(decision(under_six_months=True, deduction_days='0', days='0'))
    assert (line.status, line.signed_amount) == (DEDUCT, Decimal('0.00'))


@pytest.mark.parametrize('kw,reason', [
    (dict(under_six_months=None), 'six_month_status_unknown'),
    (dict(information_amount=None), 'valuation_basis_missing'),
    (dict(under_six_months=True, deduction_days='2', deduction_amount=None), 'deduction_basis_missing'),
    (dict(under_six_months=True, deduction_days=None), 'deduction_days_unknown'),
    (dict(days=None), 'decided_days_unknown'),
])
def test_unknown_is_incomplete_never_zero(kw, reason):
    line = clearance_leave_line(decision(**kw))
    assert line.status == INCOMPLETE and line.signed_amount is None and line.reason == reason


def test_no_decision():
    assert clearance_leave_line(None).status == NO_DECISION


@pytest.mark.parametrize('kw', [dict(mode='x'), dict(under_six_months='yes'), dict(information_amount='-1'),
    dict(information_amount='NaN'), dict(days='-2'), dict(days='abc')])
def test_malformed_raises(kw):
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(decision(**kw))


def test_freshness_requires_same_operation_and_evidence():
    line = clearance_leave_line(decision())
    assert leave_line_fresh(line, decision(), EV)
    assert not leave_line_fresh(line, decision(evidence_sha256='e2'), EV)
    assert not leave_line_fresh(line, decision(operation_id='b' * 64), EV)
    assert not leave_line_fresh(line, None, EV)


def test_consumption_payload_is_idempotent_data_with_no_ledger_effect():
    line = clearance_leave_line(decision())
    body = consumption_payload('c' * 64, line, Decimal('5000.00'), EV)
    assert body['ledger_effect'] is False and body['posted'] is False
    assert body['signed_amount'] == '660.00' and body['decision_operation_id'] == OP
    assert consumption_payload('c' * 64, line, Decimal('5000.00'), EV) == body
    with pytest.raises(ClearanceDuesError):
        consumption_payload('c' * 64, clearance_leave_line(decision(information_amount=None)), None, EV)
    with pytest.raises(ClearanceDuesError):
        consumption_payload('short', line, None, EV)


def test_real_payload_shape_canonical_fractions():
    line = clearance_leave_line(decision(days='13/2', information_amount='715.00'))
    assert line.days == Fraction(13, 2) and line.signed_amount == Decimal('715.00')
    line = clearance_leave_line(decision(under_six_months=True, days='0/1', mode='none',
        deduction_days='7/2', deduction_amount='385.00', information_amount=None))
    assert line.signed_amount == Decimal('-385.00')


def test_short_service_ignores_information_amount():
    line = clearance_leave_line(decision(under_six_months=True, information_amount='999.00',
        deduction_days='1/1', deduction_amount='110.00'))
    assert line.days == 0 and line.signed_amount == Decimal('-110.00')


def test_zero_days_adds_zero_even_if_a_stale_amount_is_present():
    line = clearance_leave_line(decision(mode='none', days='0/1', information_amount='500.00'))
    assert line.signed_amount == Decimal('0.00') and line.days == 0


def test_line_is_immutable_and_valuation_label_is_recorded():
    line = clearance_leave_line(decision())
    assert line.valuation == 'basic_only_over_30'
    from dataclasses import FrozenInstanceError

    # A frozen record refuses the write itself; `pytest.raises(Exception)` would have accepted any failure here
    # (review, 10 Dec 2026).
    with pytest.raises(FrozenInstanceError, match='signed_amount'):
        line.signed_amount = Decimal('1')
    assert consumption_payload(OP, line, None, EV)['valuation'] == line.valuation


def short(**kw):
    return decision(under_six_months=True, deduction_days='3/1', deduction_amount='330.00', **kw)


def test_a_stale_or_missing_current_evidence_is_never_fresh():
    line = clearance_leave_line(decision())
    assert not leave_line_fresh(line, decision(), 'drifted')
    assert not leave_line_fresh(line, decision(), None)
    assert not leave_line_fresh(line, decision(), '')
    with pytest.raises(ClearanceDuesError):
        consumption_payload('c' * 64, line, None, 'drifted')
    with pytest.raises(ClearanceDuesError):
        consumption_payload('c' * 64, line, None, None)


def test_consumption_carries_basis_and_valuation():
    body = consumption_payload('c' * 64, clearance_leave_line(short()), None, EV)
    assert body['basis'] == BASIS and body['deduction_valuation'] == VAL
    assert body['signed_amount'] == '-330.00'


def test_unknown_valuation_or_missing_basis_is_refused():
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(deduction_valuation='basic only'))
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(deduction_valuation=None))
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(basis=None))
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(basis=dict(BASIS, period_end=None)))


def test_cancelled_flag_must_match_six_month_status():
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(decision(entitlement_cancelled=True))
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(entitlement_cancelled=False))
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(entitlement_cancelled=None))


def test_short_service_with_decided_days_is_refused():
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(short(days='5/1'))


def test_old_row_message_says_resave_the_decision():
    from app.clearance_dues import incomplete_message_ar
    line = clearance_leave_line(decision(under_six_months=None, entitlement_cancelled=None))
    assert line.reason == 'six_month_status_unknown'
    assert 'أعد حفظ' in incomplete_message_ar(line.reason)
    assert 'أعد حفظ' in incomplete_message_ar('anything_else')


def test_none_digest_on_both_sides_is_not_fresh():
    p = decision(evidence_sha256=None)
    line = clearance_leave_line(p)
    assert not leave_line_fresh(line, p, None)
    with pytest.raises(ClearanceDuesError):
        consumption_payload('c' * 64, line, None, None)


def test_old_rows_with_bonus_valuation_are_incomplete_not_trusted():
    old_short = clearance_leave_line(short(deduction_valuation=OLD))
    assert old_short.status == INCOMPLETE and old_short.reason == 'deduction_valuation_superseded'
    old_add = clearance_leave_line(decision(information_valuation=None))
    assert old_add.status == INCOMPLETE and old_add.reason == 'information_valuation_superseded'
    from app.clearance_dues import incomplete_message_ar
    assert 'أعد حفظ' in incomplete_message_ar('deduction_valuation_superseded')
    assert 'أعد حفظ' in incomplete_message_ar('information_valuation_superseded')


def test_unknown_information_valuation_raises():
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(decision(information_valuation='basic plus performance'))


def test_nothing_taken_still_validates_valuation_and_basis():
    z = dict(deduction_days='0/1', deduction_amount=None)
    assert clearance_leave_line(decision(under_six_months=True, **z)).signed_amount == Decimal('0.00')
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(decision(under_six_months=True, deduction_valuation='basic only', **z))
    with pytest.raises(ClearanceDuesError):
        clearance_leave_line(decision(under_six_months=True, basis=dict(BASIS, period_end=None), **z))
    assert clearance_leave_line(decision(under_six_months=True, deduction_valuation=OLD, **z)).status == INCOMPLETE


def test_consumption_refuses_a_hand_built_deduction_line_with_unknown_valuation():
    line = ClearanceLeaveLine(DEDUCT, Fraction(0), Decimal('-1.00'), 'x', operation_id=OP, evidence_sha256=EV,
        basis=(1, 'a', 'b'), deduction_valuation='basic only')
    with pytest.raises(ClearanceDuesError):
        consumption_payload('c' * 64, line, None, EV)


def test_settlement_sums_rounded_lines_where_payroll_rounds_the_net_once():
    """A half pound on a line moves the settlement and the payroll net in different directions.

    Base 1000.00 less a 100.50 leave line is 899.50. The settlement takes every line to whole pounds first (1000 and
    101) and states 899.00, so the sheet's own lines add up to the total it states (Mo, 5 Dec 2026). Payroll rounds
    its net once and pays 900.00. The two figures are expected to differ by a pound; neither is adjusted to match
    the other, so a change to either rounding shows here.
    """
    from app.clearance_net_dues import COMPLETE, SalaryDueLine, net_dues
    from app.clearance_prefill import printed_net_dues
    from app.print_amounts import printed_pounds

    salary = SalaryDueLine(COMPLETE, Decimal('1000.00'), 'payroll_item_net_of_absence_and_lateness')
    leave = ClearanceLeaveLine(DEDUCT, Fraction(0), Decimal('-100.50'), 'decided_days_deducted')
    assert net_dues(salary, leave, Decimal('0')).net == Decimal('899.50')            # the unrounded sum
    assert printed_net_dues(salary, leave, Decimal('0')).net == Decimal('899.00')    # the settlement
    assert printed_pounds(Decimal('899.50')) == Decimal('900.00')                    # payroll's single rounding
