import pathlib
import json
from datetime import date, datetime
from fractions import Fraction
import pytest
from sqlalchemy import select, text
from app.leave_annual_settlement_store import review_annual_settlement_apply, apply_annual_settlement
from app.leave_carry_source import review_carry_source
from app.leave_cash_out import apply_cash_out, review_cash_out, verified_released_balance, digest, canonical
from app.models import CAIRO_TZ, LeaveAnnualSettlement, LeaveCashOut
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_leave_cash_out import payroll

FULL = date(2025, 1, 1)


def settle(prior_year, carry_days=True, carry_end=date(2026,4,30)):
    db, employee, kinds, args = prior_year
    run, item = payroll(db, employee, start=date(2025, 12, 1), end=date(2025, 12, 31), status='draft')
    sel = dict(source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=None, payroll_item_id=item.id,
               available_from=date(2026, 1, 1) if carry_days else None,
               available_through=carry_end if carry_days else None, reason='Synthetic annual close')
    reviewed = review_annual_settlement_apply(db, **sel)
    apply_annual_settlement(db, operation_id='f' * 64, reviewed_digest=reviewed['reviewed_digest'], human_confirmed=True, **sel)
    auth = {k: args[k] for k in ('actor_id', 'session_id', 'session_version', 'expected_epoch')}
    return db, employee, kinds, item, auth


def carry(db, employee, kinds, auth):
    return review_carry_source(db, employee_id=employee.id, leave_type_id=kinds['A'], source_year=2025,
                               reviewed_on=date(2026, 1, 1), **auth)


@pytest.mark.parametrize('prior_year,remaining,carried', [
    ({'hire_date': FULL, 'used_annual': 0}, '15', '15/2'),
    ({'hire_date': FULL, 'used_annual': 6}, '9', '3/2'),
    ({'hire_date': FULL, 'used_annual': 9}, '6', '0'),
], indirect=['prior_year'])
def test_source_year_after_settlement_equals_carry_remainder_and_debit_is_in_year_2025(prior_year, remaining, carried):
    db, employee, kinds, item, auth = settle(prior_year, carry_days=carried != '0')
    out = carry(db, employee, kinds, auth)
    assert Fraction(str(out['amount'])) == Fraction(carried)
    zero = review_carry_source(db, employee_id=employee.id, leave_type_id=kinds['A'], source_year=2026,
                               reviewed_on=datetime.now(CAIRO_TZ).date(), **auth)
    assert Fraction(str(zero['amount'])) == 0   # 2026 is not mis-attributed the 2025 debit


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 0}], indirect=True)
@pytest.mark.parametrize('mode', ['settlement_deleted', 'settlement_year', 'audit_actor', 'audit_reason', 'audit_deleted',
                                  'result_plan_cash', 'cash_source_year', 'cash_receipt_days', 'carry_rule'])
def test_forged_annual_or_cash_evidence_makes_carry_source_refuse(prior_year, mode):
    db, employee, kinds, item, auth = settle(prior_year)
    carry(db, employee, kinds, auth)
    result = json.loads(db.scalar(select(LeaveAnnualSettlement.result_json)))
    tables = ['leave_annual_settlements', 'leave_cash_outs', 'audit_logs', 'leave_balance_transactions']
    for t in tables: db.execute(text(f'ALTER TABLE {t} DISABLE TRIGGER USER'))
    if mode == 'settlement_deleted':
        db.execute(text('DELETE FROM leave_annual_settlements'))
    elif mode == 'settlement_year':
        db.execute(text('UPDATE leave_annual_settlements SET source_year=2024'))
    elif mode == 'audit_actor':
        db.execute(text("UPDATE audit_logs SET actor='someone' WHERE action='leave_annual_settled'"))
    elif mode == 'audit_reason':
        db.execute(text("UPDATE audit_logs SET reason='Other' WHERE action='leave_annual_settled'"))
    elif mode == 'audit_deleted':
        db.execute(text("DELETE FROM audit_logs WHERE action='leave_annual_settled'"))
    elif mode == 'result_plan_cash':
        forged = json.loads(json.dumps(result)); forged['plan']['annual']['cash_days'] = '1/1'
        db.execute(text('UPDATE leave_annual_settlements SET result_json=:r, result_digest=:d'), dict(r=canonical(forged), d=digest(forged)))
    elif mode == 'cash_source_year':
        src = json.loads(db.scalar(select(LeaveCashOut.source_json))); src['source_year'] = 2024
        db.execute(text('UPDATE leave_cash_outs SET source_json=:s'), dict(s=canonical(src)))
    elif mode == 'cash_receipt_days':
        db.execute(text("UPDATE leave_cash_outs SET days_canonical='1/1'"))
    else:
        forged = json.loads(json.dumps(result)); a = forged['plan']['annual']
        a['carried_days'], a['cash_days'] = '14/1', '1/1'
        db.execute(text('UPDATE leave_annual_settlements SET result_json=:r, result_digest=:d'), dict(r=canonical(forged), d=digest(forged)))
    for t in tables: db.execute(text(f'ALTER TABLE {t} ENABLE TRIGGER USER'))
    db.expire_all()
    with pytest.raises(ValueError):
        carry(db, employee, kinds, auth)


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 0}], indirect=True)
def test_manual_cash_out_cannot_be_passed_off_as_annual_source_year_and_blocks_annual(prior_year):
    db, employee, kinds, args = prior_year
    run, item = payroll(db, employee, start=date(2025, 12, 1), end=date(2025, 12, 31), status='draft')
    auth = {k: args[k] for k in ('actor_id', 'session_id', 'session_version', 'expected_epoch')}
    manual = dict(employee_id=employee.id, leave_type_id=kinds['A'], days=Fraction(15, 2), payroll_item_id=item.id,
                  evaluated_on=date(2026, 1, 5), source_year=2025, **auth)   # caller asserts a source year with no annual receipt
    review = review_cash_out(db, **manual)
    apply_cash_out(db, operation_id='a' * 64, reviewed_digest=review['reviewed_digest'], human_confirmed=True, reason='Synthetic', **manual)
    with pytest.raises(ValueError):
        carry(db, employee, kinds, auth)       # tagged 2025 but no annual settlement: refuses
    sel = dict(source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=None, payroll_item_id=item.id,
               available_from=date(2026, 1, 1), available_through=date(2026, 4, 30), reason='Synthetic')
    with pytest.raises(ValueError):
        review_annual_settlement_apply(db, **sel)   # and never pays the entitlement twice
@pytest.mark.parametrize('prior_year',[{'hire_date':FULL,'used_annual':6}],indirect=True)
def test_a_second_year_month_records_without_the_old_year_checkpoint_and_old_year_money_still_refuses(prior_year):
    """Mo 4 Dec 2026 21:25, answer "1" (through Main): January is recorded normally. The old year's close is required only
    before a cash-out or a carry out of that year's balance, which is where the refusal now lives."""
    from app.leave_year_transition import require_transition_before_money, verify_transition_for_month
    db,employee,kinds,args=prior_year
    auth={k:args[k] for k in ('actor_id','session_id','session_version','expected_epoch')}
    month=date(2026,1,1)
    # the month-recording mode admits January with no checkpoint to bind
    assert verify_transition_for_month(db,employee_id=employee.id,selection_id=args['selection_id'],
        month_start=month,identity=auth,require=False)==[]
    # the same call in its money mode still refuses, and so does the money helper
    with pytest.raises(ValueError,match='Reviewed year-transition checkpoint required before next-year earning'):
        verify_transition_for_month(db,employee_id=employee.id,selection_id=args['selection_id'],
            month_start=month,identity=auth)
    with pytest.raises(ValueError,match='Reviewed year-transition checkpoint required before next-year earning'):
        require_transition_before_money(db,employee_id=employee.id,month_start=month,identity=auth)
    # Known gap reported to Main: the carry source read does not consult the checkpoint yet, so it still returns 9 days.
    assert Fraction(str(carry(db,employee,kinds,auth)['amount'])) == 9



@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_a_manual_cash_out_comes_out_of_the_same_ledger_the_settlement_reads(prior_year):
    """Mo 4 Dec 2026 20:52 (through Main): a manual cash-out is allowed at any time and never blocks the settlement for
    its year. It cannot be paid twice either, because it is a ledger debit and the settlement and carry read that ledger."""
    db, employee, kinds, item, auth = settle(prior_year)
    balance = dict(employee_id=employee.id, leave_type_id=kinds['A'], identity=auth)
    before = verified_released_balance(db, **balance)['balance']
    manual = dict(employee_id=employee.id, leave_type_id=kinds['A'], days=Fraction(1, 2), payroll_item_id=item.id,
                  evaluated_on=date(2026, 1, 5), **auth)
    reviewed_cash = review_cash_out(db, **manual)
    apply_cash_out(db, operation_id='e' * 64, reviewed_digest=reviewed_cash['reviewed_digest'], human_confirmed=True,
                   reason='Synthetic manual cash', **manual)
    after = verified_released_balance(db, **balance)['balance']
    assert before - after == Fraction(1, 2)      # the settlement cap reads this same released balance


def test_the_prior_cash_block_and_the_expired_carry_refusal_are_gone_not_bypassed():
    """The old rule is superseded: no predicate, no refusal message, and no call left behind."""
    root = pathlib.Path(__file__).resolve().parents[1] / 'app'
    store = (root / 'leave_annual_settlement_store.py').read_text(encoding='utf-8')
    cash = (root / 'leave_cash_out.py').read_text(encoding='utf-8')
    assert '_blocking_prior_cash' not in store
    assert 'Prior cash-out for this employee and leave type requires separate reviewed reconciliation.' not in store
    assert 'refuse_unresolved_expired_carry_cash' not in cash


def test_a_manual_cash_out_is_not_refused_by_an_unresolved_expired_carry_window():
    """Mo 4 Dec 2026 20:52 (through Main): allowed at any time. The old refusal is gone, not merely bypassed."""
    source = (pathlib.Path(__file__).resolve().parents[1] / 'app' / 'leave_cash_out.py').read_text(encoding='utf-8')
    assert 'refuse_unresolved_expired_carry_cash' not in source


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 0}], indirect=True)
def test_a_cancelled_annual_cash_out_nets_into_its_own_allocation_and_the_year_split_succeeds(prior_year):
    """Reviewer on 4c2caace, 10 Dec 2026: a real 2025 close, then cancel_cash_out, wrote a `leave_cashout_reversal:`
    credit tagged 2025. review_carry_source(2025) accepted it, but split_allocations refused the whole year with
    "Unknown selected row kind refuses the year split". The credit belongs to the cash allocation it returns, so it
    must net against it and the split must succeed."""
    from app.leave_cash_out import cancel_cash_out
    from app.leave_year2_recorded_source_v2 import split_allocations
    db, employee, kinds, item, auth = settle(prior_year)
    receipt = db.scalars(select(LeaveCashOut)).all()
    assert len(receipt) == 1
    before = carry(db, employee, kinds, auth)
    before_rows = {r[0]: r for r in before['source']['rows']}
    assert any((before_rows[i][3] or '').startswith('leave_cashout:') for i in before['source']['selected_ids'])
    cancel_cash_out(db, operation_id=receipt[0].id, reason='Synthetic reversal', **auth)
    db.expire_all()
    after = carry(db, employee, kinds, auth)
    rows = {r[0]: r for r in after['source']['rows']}
    reversal = [i for i in after['source']['selected_ids'] if (rows[i][3] or '').startswith('leave_cashout_reversal:')]
    assert len(reversal) == 1                      # the reversal really is in this year's selected source
    own = {'source': after['source']}              # the exact shape build_year2_recorded_source_v2 hands to the split
    pre, allocations = split_allocations(own)      # was: ValueError('Unknown selected row kind refuses the year split.')
    assert [a['kind'] for a in allocations].count('cash') == 1
    assert [a['kind'] for a in allocations].count('cash_reversal') == 1
    cash = next(Fraction(a['amount']) for a in allocations if a['kind'] == 'cash')
    back = next(Fraction(a['amount']) for a in allocations if a['kind'] == 'cash_reversal')
    assert cash + back == 0                        # the reversal returns exactly the days the close took, once
    assert sum((Fraction(a['amount']) for a in allocations), Fraction()) == 0
    assert Fraction(pre['source']['amount']) == Fraction(after['amount']) == 15   # the year is whole again, once
