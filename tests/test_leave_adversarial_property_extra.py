"""Adversarial and property-style tests: year-end settlement split, carry grant
windows, expiry input validation, restore-rebind lineage, cash-out math.

NEW tests only; no application code changes. Pure-math properties use a seeded
RNG (deterministic, no new dependencies) and independent integer/Fraction
oracles. DB-backed tests use the real migrated schema and existing fixture
chains; they never commit, so the fixture rollback leaves no state.
"""
import json
import random
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from types import SimpleNamespace

import pytest

from app.leave_annual_settlement import annual_settlement_split
from app.leave_carry_grant import CarryGrant, grant_window_contains
from app.leave_cash_math import calculate_leave_cash, cash_fits_numeric12_2
from app.leave_exact_amount import (
    as_fraction,
    canonical_amount,
    display_days,
    exact_sum,
    ledger_amount,
    storage_amount,
)

RNG = random.Random(20261128)
CATEGORIES = ('A', 'W', 'H')


def _rand_fraction(rng, max_den=97, max_num=10 ** 6):
    return Fraction(rng.randint(-max_num, max_num), rng.randint(1, max_den))


def _valid_body(old, new):
    return {'old_selection_id': old, 'old_epoch': 'E1', 'new_epoch': 'E2',
            'employee_id': 1, 'amounts': {'A': '1/2', 'W': '1/1', 'H': '0/1'},
            'effective_start': '2026-01-01', 'old_apply_sha256': 'a' * 64,
            'old_source_sha256': 'b' * 64, 'new_source_sha256': 'c' * 64,
            'policy_sha256': 'd' * 64}


# ---------------------------------------------------------------- split ----
def test_split_conservation_and_cap_property():
    """For random valid inputs: cash+carried+cleared == remaining, cash is
    min(positive remaining, entitlement/2), carry and zero are exclusive."""
    for _ in range(300):
        entitlement = RNG.choice((15, 21, 30))
        amount = _rand_fraction(RNG)
        action = RNG.choice(('carry', 'zero'))
        hire = date(RNG.randint(2000, 2023), RNG.randint(1, 12), RNG.randint(1, 28))
        if amount <= 0 and action != 'carry':
            with pytest.raises(ValueError):
                annual_settlement_split(full_annual_entitlement=entitlement,
                    remaining=amount, hire_date=hire, source_year=2025,
                    other_half_action=action, annual_release_proven=True)
            continue
        split = annual_settlement_split(full_annual_entitlement=entitlement,
            remaining=amount, hire_date=hire, source_year=2025,
            other_half_action=action, annual_release_proven=True)
        assert split.cash_days + split.carried_days + split.cleared_days == amount
        assert not (split.carried_days and split.cleared_days)
        if amount > 0:
            assert min(split.cash_days, split.carried_days, split.cleared_days) >= 0
            assert split.cash_days == min(amount, Fraction(entitlement, 2))
            excess = amount - split.cash_days
            assert split.carried_days == (excess if action == 'carry' else 0)
            assert split.cleared_days == (excess if action == 'zero' else 0)
        else:
            # debt or zero remainder: everything carries (negative carry is allowed)
            assert (split.cash_days, split.carried_days) == (Fraction(), amount)


def test_split_exactly_half_boundary():
    for entitlement in (15, 21, 30):
        half = Fraction(entitlement, 2)
        base = dict(full_annual_entitlement=entitlement, hire_date=date(2020, 6, 1),
                    source_year=2025, other_half_action='carry', annual_release_proven=True)
        split = annual_settlement_split(remaining=half, **base)
        assert (split.cash_days, split.carried_days) == (half, Fraction())
        below = annual_settlement_split(remaining=half - Fraction(1, 10 ** 9), **base)
        assert below.cash_days == half - Fraction(1, 10 ** 9) and below.carried_days == 0
        above = annual_settlement_split(remaining=half + Fraction(1, 10 ** 9), **base)
        assert above.cash_days == half and above.carried_days == Fraction(1, 10 ** 9)


def test_split_negative_and_zero_remainders_always_carry():
    base = dict(full_annual_entitlement=15, hire_date=date(2020, 1, 1),
                source_year=2025, annual_release_proven=True)
    for amount in (Decimal('-0.5'), Fraction(-7, 3), Decimal(0), Decimal('0.00'), Fraction(0)):
        split = annual_settlement_split(remaining=amount, other_half_action='carry', **base)
        assert (split.cash_days, split.carried_days, split.cleared_days) == (Fraction(), as_fraction(amount), Fraction())
        with pytest.raises(ValueError):
            annual_settlement_split(remaining=amount, other_half_action='zero', **base)


@pytest.mark.parametrize('change', [
    dict(full_annual_entitlement=14), dict(full_annual_entitlement=16),
    dict(full_annual_entitlement=0), dict(full_annual_entitlement=-15),
    dict(full_annual_entitlement=15.0), dict(full_annual_entitlement='15'),
    dict(source_year=True), dict(source_year='2025'), dict(source_year=9999),
    dict(source_year=-1), dict(hire_date=datetime(2020, 1, 1)),
    dict(hire_date=date(2026, 1, 1)), dict(annual_release_proven=1),
    dict(annual_release_proven=None), dict(other_half_action='CARRY'),
    dict(other_half_action=''), dict(other_half_action=None),
    dict(remaining=1), dict(remaining=0.5), dict(remaining='7.5'), dict(remaining=None),
])
def test_split_invalid_inputs_refuse(change):
    base = dict(full_annual_entitlement=15, remaining=Fraction(10), hire_date=date(2020, 1, 1),
                source_year=2025, other_half_action='carry', annual_release_proven=True)
    with pytest.raises(ValueError):
        annual_settlement_split(**(base | change))


def test_split_late_hire_boundary_days():
    base = dict(full_annual_entitlement=15, remaining=Fraction(10), source_year=2025,
                other_half_action='carry', annual_release_proven=True)
    assert annual_settlement_split(hire_date=date(2025, 10, 31), **base).late_year_preservation is False
    for day in (date(2025, 11, 1), date(2025, 12, 31)):
        split = annual_settlement_split(hire_date=day, **base)
        assert split.late_year_preservation is True and split.cash_days == 0
        assert split.carried_days == 10 and split.held_days == 0
        with pytest.raises(ValueError):
            annual_settlement_split(**(base | {'hire_date': day, 'other_half_action': 'zero'}))
    held = annual_settlement_split(**(base | {'hire_date': date(2025, 11, 15), 'annual_release_proven': False}))
    assert held.held_days == 10 and held.cash_days == 0


# ------------------------------------------------------------- cash math ----
def test_cash_rounding_error_and_integrality_property():
    """cash_egp*100 is integral and within half a cent of exact cash; ties go up."""
    for _ in range(300):
        days = Fraction(RNG.randint(1, 10 ** 4), RNG.choice((1, 2, 3, 7, 9, 30, 97)))
        basic = Decimal(RNG.randint(0, 10 ** 8)) / 100
        perf = Decimal(RNG.randint(0, 10 ** 6)) / 100
        calc = calculate_leave_cash(days=days, basic_salary=basic, performance_bonus=perf)
        cents = calc.cash_egp * 100
        assert cents == cents.to_integral_value()
        difference = as_fraction(calc.cash_egp) - calc.cash_exact
        assert abs(difference) <= Fraction(1, 200)
        assert difference >= Fraction(-1, 200)  # half-up never rounds a tie down
        assert calc.cash_exact == days * (as_fraction(basic) + as_fraction(perf)) / 30
        assert calc.daily_rate_exact * 30 == as_fraction(basic) + as_fraction(perf)


def test_cash_decimal_oracle_on_terminating_cases():
    """Independent Decimal oracle (ROUND_HALF_UP) for terminating cash*100."""
    for _ in range(150):
        days = Fraction(RNG.randint(1, 10 ** 4), RNG.choice((1, 2, 4, 5, 8, 10, 25)))
        basic = Decimal(RNG.randint(0, 10 ** 8)) / 100
        perf = Decimal(RNG.randint(0, 10 ** 6)) / 100
        calc = calculate_leave_cash(days=days, basic_salary=basic, performance_bonus=perf)
        with localcontext() as ctx:
            ctx.prec = 80
            exact = Decimal(days.numerator) / Decimal(days.denominator) * (basic + perf) / 30
            expected = exact.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        assert calc.cash_egp == expected


def test_cash_monotonicity_property():
    basic, perf = Decimal('4321.55'), Decimal('77.01')
    previous = Decimal('-0.01')
    for n in range(1, 200):
        current = calculate_leave_cash(days=Fraction(n, 7), basic_salary=basic,
                                       performance_bonus=perf).cash_egp
        assert current >= previous
        previous = current
    low = calculate_leave_cash(days=Fraction(3, 7), basic_salary=Decimal(1000), performance_bonus=Decimal(0)).cash_egp
    high = calculate_leave_cash(days=Fraction(3, 7), basic_salary=Decimal(1000), performance_bonus=Decimal('0.01')).cash_egp
    assert high >= low


def test_cash_envelope_boundaries_and_spillover_rounding():
    limit = Decimal('9999999999.99')
    fits = calculate_leave_cash(days=Decimal(1), basic_salary=limit * 30, performance_bonus=Decimal(0))
    assert fits.cash_egp == limit and cash_fits_numeric12_2(fits) == limit
    over = calculate_leave_cash(days=Decimal(1), basic_salary=(limit + Decimal('0.01')) * 30, performance_bonus=Decimal(0))
    with pytest.raises(ValueError):
        cash_fits_numeric12_2(over)
    # exact cash one millicent BELOW the limit rounds UP onto the limit and still fits
    rate = limit - Decimal('0.005')
    spill = calculate_leave_cash(days=Decimal(1), basic_salary=rate * 30, performance_bonus=Decimal(0))
    assert spill.cash_egp == limit and cash_fits_numeric12_2(spill) == limit


@pytest.mark.parametrize('change', [
    dict(days=Decimal('Infinity')), dict(days=Decimal('-Infinity')), dict(days=Decimal('NaN')),
    dict(days=Decimal('sNaN')), dict(days=Decimal('-0.5')), dict(days=Fraction(0, 1)),
    dict(basic_salary=Decimal('sNaN')), dict(performance_bonus=Decimal('Infinity')),
    dict(basic_salary=-0.0),
])
def test_cash_special_values_refuse(change):
    base = dict(days=Decimal(1), basic_salary=Decimal(3000), performance_bonus=Decimal(300))
    with pytest.raises(ValueError):
        calculate_leave_cash(**(base | change))


# ----------------------------------------------------------- exact amount ----
def test_storage_ledger_roundtrip_property():
    for _ in range(300):
        value = Fraction(RNG.randint(-(10 ** 30), 10 ** 30), RNG.randint(1, 10 ** 30))
        if value == 0:
            continue
        stored = storage_amount(value)
        row = SimpleNamespace(days_delta=stored['days_delta'],
                              exact_numerator=stored['exact_numerator'],
                              exact_denominator=stored['exact_denominator'])
        assert ledger_amount(row) == value
        assert canonical_amount(value) == f'{value.numerator}/{value.denominator}'


def test_storage_equivalent_spellings_share_canonical_identity():
    for value in (Decimal('0.5'), Decimal('0.50'), Fraction(1, 2), Decimal('0.500')):
        assert canonical_amount(value) == '1/2'
        assert storage_amount(value) == storage_amount(Decimal('0.5'))
    for a, b in ((Decimal('2.500'), Decimal('2.5')), (Fraction(7, 3), Decimal('2.333333333333333333333333333333333333'))):
        assert (canonical_amount(a) == canonical_amount(b)) == (as_fraction(a) == as_fraction(b))


def test_exact_sum_matches_fraction_oracle_property():
    for _ in range(200):
        values = [RNG.choice((_rand_fraction(RNG), Decimal(RNG.randint(-10 ** 6, 10 ** 6)) / 100,
                              Decimal(RNG.randint(0, 10 ** 9)).scaleb(-RNG.randint(0, 20))))
                  for _ in range(RNG.randint(1, 12))]
        total = exact_sum(values)
        assert as_fraction(total) == sum((as_fraction(v) for v in values), Fraction())
        if all(isinstance(v, Decimal) for v in values):
            assert isinstance(total, Decimal)


def test_exact_sum_order_independent_and_empty():
    values = [Decimal('0.10'), Decimal('0.20'), Fraction(1, 3), Decimal('-0.05')]
    forwards = as_fraction(exact_sum(values))
    assert as_fraction(exact_sum(list(reversed(values)))) == forwards
    assert as_fraction(exact_sum(())) == 0


def test_display_days_half_even_oracle_property():
    for _ in range(300):
        value = Fraction(RNG.randint(-10 ** 6, 10 ** 6), RNG.choice((1, 2, 4, 5, 8, 10, 20, 25, 40, 50, 100, 200)))
        with localcontext() as ctx:
            ctx.prec = 80
            oracle = (Decimal(value.numerator) / value.denominator).quantize(
                Decimal('0.01'), rounding=ROUND_HALF_EVEN)
        assert display_days(value) == format(oracle, 'f')


def test_display_days_tie_cases_and_sign():
    assert display_days(Fraction(5, 200)) == '0.02'      # 0.025 tie to even cent
    assert display_days(Fraction(15, 200)) == '0.08'     # 0.075 -> 0.08 (8 even)
    assert display_days(Fraction(-1, 400)) == '0.00'     # tiny negative: no negative-zero display
    assert display_days(Fraction(-105, 100)) == '-1.05'


@pytest.mark.parametrize('bad', [1, 0, 1.5, '1/2', None, True, False, b'1',
                                 Decimal('NaN'), Decimal('sNaN'), Decimal('Infinity'),
                                 Decimal('-Infinity'), Decimal('1E+5000'),
                                 Fraction(10 ** 5000, 3), Fraction(1, 10 ** 5000)])
def test_as_fraction_adversarial_inputs_refuse(bad):
    with pytest.raises(ValueError):
        as_fraction(bad)


@pytest.mark.parametrize('row', [
    dict(days_delta=Decimal(1), exact_numerator=Decimal(1), exact_denominator=Decimal(2)),
    dict(days_delta=None, exact_numerator=Decimal(1), exact_denominator=None),
    dict(days_delta=None, exact_numerator=Decimal(2), exact_denominator=Decimal(4)),  # unreduced
    dict(days_delta=None, exact_numerator=Decimal(0), exact_denominator=Decimal(3)),
    dict(days_delta=None, exact_numerator=Decimal(1), exact_denominator=Decimal(-3)),
    dict(days_delta=None, exact_numerator=Decimal('0.5'), exact_denominator=Decimal(3)),
    dict(days_delta=None, exact_numerator=Decimal('NaN'), exact_denominator=Decimal(3)),
])
def test_ledger_amount_conflicting_representations_refuse(row):
    with pytest.raises(ValueError):
        ledger_amount(SimpleNamespace(**row))


# ------------------------------------------------------------ carry grant ----
def test_grant_window_boundaries_inclusive():
    grant = CarryGrant(employee_id=1, code='A', days=Decimal(1), granted_on=date(2026, 1, 1),
                       available_from=date(2026, 2, 1), available_through=date(2026, 2, 28), reason='r')
    assert grant_window_contains(grant, date(2026, 2, 1))
    assert grant_window_contains(grant, date(2026, 2, 28))
    assert not grant_window_contains(grant, date(2026, 1, 31))
    assert not grant_window_contains(grant, date(2026, 3, 1))
    single = CarryGrant(employee_id=1, code='W', days=Fraction(1, 2), granted_on=date(2026, 2, 5),
                        available_from=date(2026, 2, 5), available_through=date(2026, 2, 5), reason='r')
    assert grant_window_contains(single, date(2026, 2, 5))


def test_grant_window_matches_oracle_property():
    for _ in range(200):
        start = date(2026, 1, 1) + timedelta(days=RNG.randint(0, 364))
        end = start + timedelta(days=RNG.randint(0, 400))
        granted = date(2025, 12, 31) + timedelta(days=RNG.randint(0, 365))
        granted = min(granted, start)
        grant = CarryGrant(employee_id=1, code=RNG.choice(CATEGORIES),
                           days=Fraction(RNG.randint(1, 100), RNG.randint(1, 9)),
                           granted_on=granted, available_from=start,
                           available_through=end, reason='r')
        probe = date(2025, 12, 1) + timedelta(days=RNG.randint(0, 800))
        assert grant_window_contains(grant, probe) == (start <= probe <= end)


@pytest.mark.parametrize('change', [
    dict(employee_id=True), dict(employee_id=0), dict(employee_id=-1), dict(employee_id='1'),
    dict(code='a'), dict(code=''), dict(code='annual'), dict(code=1),
    dict(days=0.5), dict(days=1), dict(days='1/2'), dict(days=Decimal(0)),
    dict(days=Decimal('-0.5')), dict(days=Fraction(-1, 2)), dict(days=Decimal('NaN')),
    dict(granted_on=datetime(2026, 1, 1)), dict(available_from='2026-01-01'),
    dict(available_through=None),
    dict(granted_on=date(2026, 1, 2)),   # granted after available_from
    dict(available_through=date(2025, 12, 31)),  # before available_from
    dict(reason=''), dict(reason='   '), dict(reason=None), dict(reason=5),
])
def test_grant_invalid_construction_refuses(change):
    base = dict(employee_id=1, code='A', days=Decimal(1), granted_on=date(2026, 1, 1),
                available_from=date(2026, 1, 1), available_through=date(2026, 4, 30), reason='r')
    with pytest.raises(ValueError):
        CarryGrant(**(base | change))


@pytest.mark.parametrize('args', [
    ('not-a-grant', date(2026, 1, 1)),
])
def test_grant_window_invalid_arguments_refuse(args):
    with pytest.raises(ValueError):
        grant_window_contains(*args)
    grant = CarryGrant(employee_id=1, code='A', days=Decimal(1), granted_on=date(2026, 1, 1),
                       available_from=date(2026, 1, 1), available_through=date(2026, 4, 30), reason='r')
    with pytest.raises(ValueError):
        grant_window_contains(grant, datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        grant_window_contains(grant, '2026-01-01')


# --------------------------------------------------- DB: rebind lineage ----
@pytest.fixture
def db():
    from app.db import SessionLocal
    with SessionLocal() as session:
        try:
            yield session
        finally:
            session.rollback()


def _receipt(db, new_id, old_id, body):
    from app.models import AuditLog
    row = AuditLog(actor='synthetic-lineage', action='leave_opening_rebound',
                   entity_type='leave_opening_selection', entity_id=new_id,
                   old_value=old_id, new_value=json.dumps(body, sort_keys=True, separators=(',', ':')),
                   reason='synthetic')
    db.add(row)
    db.flush()
    return row


def _chain_with_apply_root(db, links):
    """ids[0] <- ids[1] <- ... <- ids[links]; ids[links] carries the apply receipt."""
    from itertools import pairwise

    from app.leave_opening_apply import RECEIPT_ACTION
    from app.leave_opening_rebind import ENTITY, MAX_DEPTH
    from app.models import AuditLog
    tag = f'{links:02x}'
    ids = [f'{tag}{i:062x}' for i in range(1, links + 2)]
    for new, old in pairwise(ids):
        _receipt(db, new, old, _valid_body(old, new))
    db.add(AuditLog(actor='synthetic-lineage', action=RECEIPT_ACTION, entity_type=ENTITY,
                    entity_id=ids[-1], old_value='', new_value='{}', reason='synthetic'))
    db.flush()
    return ids, MAX_DEPTH


def test_lineage_depth_cap_is_the_only_refusal_for_long_chain(db):
    """Root carries an apply receipt, so only MAX_DEPTH can refuse: a chain of
    exactly MAX_DEPTH selections resolves, one link more refuses."""
    from app.leave_opening_rebind import lineage
    ids, max_depth = _chain_with_apply_root(db, links=14)  # 15 selections: resolves
    chain, bodies = lineage(db, ids[0])
    assert chain == ids and len(bodies) == 14
    ids, _ = _chain_with_apply_root(db, links=15)  # 16 selections == MAX_DEPTH: resolves
    chain, bodies = lineage(db, ids[0])
    assert chain == ids and len(bodies) == 15
    ids, _ = _chain_with_apply_root(db, links=16)  # 17 selections: depth cap refuses
    with pytest.raises(ValueError, match='no apply receipt or verified rebind lineage'):
        lineage(db, ids[0])


def test_lineage_two_cycle_refuses(db):
    from app.leave_opening_rebind import lineage
    a, b = 'a' * 64, 'b' * 64
    _receipt(db, a, b, _valid_body(b, a))
    _receipt(db, b, a, _valid_body(a, b))
    with pytest.raises(ValueError, match='Cyclic'):
        lineage(db, a)


def test_lineage_duplicate_receipts_for_one_selection_refuse(db):
    from app.leave_opening_rebind import lineage
    a, b, c = 'a' * 64, 'b' * 64, 'c' * 64
    _receipt(db, a, b, _valid_body(b, a))
    _receipt(db, a, c, _valid_body(c, a))
    with pytest.raises(ValueError):
        lineage(db, a)


@pytest.mark.parametrize('mutate', [
    lambda b: b.update(extra='x'),
    lambda b: b.pop('policy_sha256'),
    lambda b: b.update(old_epoch=b['new_epoch']),
    lambda b: b.update(amounts={'A': '1/2', 'W': '1/1'}),
    lambda b: b.update(amounts={'A': '1/2', 'W': '1/1', 'H': '0/1', 'X': '1/1'}),
    lambda b: b.update(employee_id=True),
    lambda b: b.update(employee_id='1'),
    lambda b: b.update(old_apply_sha256='A' * 64),   # uppercase hex
    lambda b: b.update(new_source_sha256='zz' * 32),
    lambda b: b.update(effective_start=20260101),
    lambda b: b.update(old_epoch=5),
])
def test_lineage_malformed_receipt_body_refuses(db, mutate):
    from app.leave_opening_rebind import lineage
    a, b = 'a' * 64, 'b' * 64
    body = _valid_body(b, a)
    mutate(body)
    _receipt(db, a, b, body)
    with pytest.raises(ValueError, match='[Mm]alformed|lineage'):
        lineage(db, a)


def test_lineage_old_value_mismatch_with_body_refuses(db):
    from app.leave_opening_rebind import lineage
    a, b, c = 'a' * 64, 'b' * 64, 'c' * 64
    _receipt(db, a, c, _valid_body(b, a))  # row.old_value != body['old_selection_id']
    with pytest.raises(ValueError):
        lineage(db, a)


def test_rebind_row_invalid_json_refuses(db):
    from app.leave_opening_rebind import lineage
    from app.models import AuditLog
    db.add(AuditLog(actor='s', action='leave_opening_rebound', entity_type='leave_opening_selection',
                    entity_id='e' * 64, old_value='f' * 64, new_value='{not json', reason='s'))
    db.flush()
    with pytest.raises(ValueError, match='Malformed'):
        lineage(db, 'e' * 64)


def test_selection_without_any_receipt_refuses(db):
    from app.leave_opening_rebind import lineage
    with pytest.raises(ValueError, match='no apply receipt'):
        lineage(db, '0' * 64)


# ------------------------------------------------- DB: expiry validation ----
def test_expiry_review_input_validation(history_context):  # noqa: F811
    from datetime import datetime as dt

    from app.leave_carry_expiry import review_carry_expiry
    from app.models import CAIRO_TZ
    db, _account, auth, fact = history_context
    today = dt.now(CAIRO_TZ).date()
    base = dict(grant_kind='carry', grant_id='a' * 64, employee_id=fact.employee_id,
                leave_type_id=1, evaluated_on=today, reason='Synthetic validation', **auth)
    bad_calls = [
        dict(grant_kind='ANNUAL'), dict(grant_kind=''),
        dict(grant_id='A' * 64), dict(grant_id='a' * 63), dict(grant_id='g' * 64),
        dict(employee_id=0), dict(employee_id=True), dict(employee_id='1'),
        dict(leave_type_id=0), dict(leave_type_id=-3),
        dict(evaluated_on=today + timedelta(days=1)),
        dict(evaluated_on=datetime(2026, 1, 1)),
        dict(reason=''), dict(reason=' ' * 50), dict(reason='x' * 1001), dict(reason=None),
    ]
    for change in bad_calls:
        with pytest.raises(ValueError):
            review_carry_expiry(db, **{**base, **change})
    # length-1000 reason passes validation and proceeds to the missing-grant refusal
    with pytest.raises(ValueError) as exc:
        review_carry_expiry(db, **{**base, 'reason': 'x' * 1000})
    assert 'bounded reason' not in str(exc.value)


# --------------------------------- DB: settlement conservation property ----
USED_CASES = [0, 1, 6, 7, 8, 9, 14, 15, 16]


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': u}
                                        for u in USED_CASES], indirect=True)
def test_settlement_conserves_remaining_across_used_spectrum(prior_year):  # noqa: F811
    """For a Jan-1 hire with entitlement 15: remaining is 15 - used; the reviewed
    plan conserves it exactly and cash is min(positive remaining, 7.5)."""
    from app.leave_annual_settlement_source import review_annual_settlement
    db, _employee, kinds, args = prior_year
    reviewed = review_annual_settlement(db, source_selection={**args, 'leave_type_id': kinds['A']},
                                        full_annual_entitlement=15, other_half_action='carry')
    plan = reviewed['plan']
    total = Fraction(plan['remaining'])
    assert Fraction(plan['cash_days']) + Fraction(plan['carried_days']) + Fraction(plan['cleared_days']) == total
    expected_cash = min(max(total, Fraction()), Fraction(15, 2))
    assert Fraction(plan['cash_days']) == expected_cash
    assert Fraction(plan['carried_days']) == total - expected_cash
    assert not reviewed['posting_allowed'] and plan['ledger_delta'] == '0/1'
    assert not (db.new or db.dirty or db.deleted)


# imports placed last so pure tests never require fixture modules
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
