"""H9 follow-up (Mo decided 1): reverse a posted carry/zero election, then correct, then re-carry.

TESTS ONLY, written first. They fail until app/leave_grant_reversal.py and migration 0112 exist.
Agreed interface (to implement):
  reverse_grant(db, *, kind, receipt_id, operation_id, reason, human_confirmed) -> dict
  kind in ('carry','zero'); reversal is a NEW row in leave_consumption_reversals, UNIQUE(kind, receipt_id);
  zero reversal posts an offsetting ledger credit (new leave_balance_transactions row);
  carry reversal posts no ledger row (the carry made none).
  Receipts get a `sequence` column (default 1); unique (employee, type, source_year, sequence);
  code allows one ACTIVE (unreversed) receipt per employee/type/year.
"""
from datetime import date
import pytest
from sqlalchemy import select, func, text
from sqlalchemy.exc import DBAPIError
from app.leave_carry_allocation_store import review_carry_allocation, record_carry_allocation
from app.models import LeaveCarryAllocation, AuditLog
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_leave_carry_allocation_store import call
from tests.test_leave_zero_decision import zero, IDENT
from app.leave_zero_decision import record_zero_decision
from app.models import LeaveBalanceTransaction, LeaveZeroDecision


def _carry(db, args, op):
    sel = call(args); rev = review_carry_allocation(db, **sel)
    return record_carry_allocation(db, operation_id=op, reviewed_digest=rev['reviewed_digest'], human_confirmed=True, **sel)


def _ident(args):
    return {k: args[k] for k in IDENT}


def _reverse(db, args, op, receipt, reason='Wrong carry, correcting the month', kind='carry'):
    from app.leave_grant_reversal import reverse_grant
    return reverse_grant(db, kind=kind, receipt_id=receipt, operation_id=op, reason=reason, human_confirmed=True, **_ident(args))


def _zero(db, args, op='c'):
    _r, c = zero(db, args, op=op)
    record_zero_decision(db, **c)
    return op * 64


def test_reverse_carry_keeps_original_and_audits(prior_year):
    db, employee, kinds, args = prior_year
    before = db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    _carry(db, args, 'e' * 64)
    out = _reverse(db, args, 'a' * 64, 'e' * 64)
    assert out['ledger_delta'] == '0/1' and out['amount'] == '37/7'
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before  # a carry posted no ledger row
    assert db.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 1  # original stays readable
    assert db.scalar(text("select count(*) from leave_consumption_reversals where kind='carry' and receipt_id=:r"), {'r': 'e' * 64}) == 1
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == 'leave_grant_reversed')) == 1


def test_double_reversal_refused(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64); _reverse(db, args, 'a' * 64, 'e' * 64)
    with pytest.raises(ValueError, match='already reversed'):
        _reverse(db, args, 'b' * 64, 'e' * 64)


def test_replay_of_same_operation_returns_same_result(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    first = _reverse(db, args, 'a' * 64, 'e' * 64)
    assert _reverse(db, args, 'a' * 64, 'e' * 64) == first
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == 'leave_grant_reversed')) == 1


@pytest.mark.parametrize('reason', [' ', '', 'x' * 1001, None])
def test_reason_required_and_bounded(prior_year, reason):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    with pytest.raises(ValueError):
        _reverse(db, args, 'a' * 64, 'e' * 64, reason=reason)
    assert db.scalar(text('select count(*) from leave_consumption_reversals')) == 0


def test_unconfirmed_unauthenticated_unknown_receipt_refused(prior_year):
    from app.leave_grant_reversal import reverse_grant
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    base = dict(kind='carry', receipt_id='e' * 64, operation_id='a' * 64, reason='r')
    with pytest.raises(ValueError):
        reverse_grant(db, human_confirmed=False, **base, **_ident(args))
    with pytest.raises(ValueError):
        reverse_grant(db, human_confirmed=True, **base)                      # no administrator session
    with pytest.raises(ValueError):
        reverse_grant(db, human_confirmed=True, **{**base, 'receipt_id': '9' * 64}, **_ident(args))
    with pytest.raises(ValueError):
        reverse_grant(db, human_confirmed=True, **{**base, 'kind': 'cash'}, **_ident(args))
    assert db.scalar(text('select count(*) from leave_consumption_reversals')) == 0


def test_recarry_refused_while_live_and_allowed_after_reversal(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    with pytest.raises(ValueError, match='already allocated'):
        _carry(db, args, 'f' * 64)
    _reverse(db, args, 'a' * 64, 'e' * 64)
    second = _carry(db, args, 'f' * 64)  # new receipt, sequence 2
    assert second['carried_amount'] == '37/7'
    assert db.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 2
    assert sorted(db.scalars(select(LeaveCarryAllocation.sequence)).all()) == [1, 2]
    with pytest.raises(ValueError, match='already allocated'):
        _carry(db, args, '1' * 64)                       # the re-carry is the one active receipt now


def test_reversal_row_is_append_only(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64); _reverse(db, args, 'a' * 64, 'e' * 64)
    for sql in ('UPDATE leave_consumption_reversals SET reason=reason', 'DELETE FROM leave_consumption_reversals',
                'TRUNCATE leave_consumption_reversals'):
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(sql))


def test_reversed_carry_cannot_be_used_downstream(prior_year):
    from app.leave_carry_availability import read_carry_availability
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    read_carry_availability(db, allocation_id='e' * 64, employee_id=employee.id, leave_type_id=args['leave_type_id'],
                            work_date=date(2026, 2, 1), **_ident(args))
    _reverse(db, args, 'a' * 64, 'e' * 64)
    with pytest.raises(ValueError, match='reversed'):
        read_carry_availability(db, allocation_id='e' * 64, employee_id=employee.id, leave_type_id=args['leave_type_id'],
                                work_date=date(2026, 2, 1), **_ident(args))


def test_reverse_zero_posts_one_offsetting_credit_and_balance_returns(prior_year):
    from app.leave_cash_out import verified_released_balance
    db, employee, kinds, args = prior_year
    type_id = args['leave_type_id']
    start = verified_released_balance(db, employee_id=employee.id, leave_type_id=type_id, identity=_ident(args))['balance']
    zid = _zero(db, args)
    assert verified_released_balance(db, employee_id=employee.id, leave_type_id=type_id, identity=_ident(args))['balance'] == 0
    rows = db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    out = _reverse(db, args, 'a' * 64, zid, kind='zero', reason='Zero was wrong')
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == rows + 1
    assert out['ledger_delta'] == out['amount']
    assert verified_released_balance(db, employee_id=employee.id, leave_type_id=type_id, identity=_ident(args))['balance'] == start
    assert db.scalar(select(func.count()).select_from(LeaveZeroDecision)) == 1          # original stays
    credit = db.scalar(select(LeaveBalanceTransaction).where(LeaveBalanceTransaction.source_operation_key == 'leave_zero_reversal:' + 'a' * 64))
    debit = db.scalar(select(LeaveBalanceTransaction).where(LeaveBalanceTransaction.source_operation_key == 'leave_zero:' + zid))
    from app.leave_exact_amount import ledger_amount
    assert ledger_amount(credit) == -ledger_amount(debit) and credit.earning_year == debit.earning_year
    with pytest.raises(ValueError, match='already reversed'):
        _reverse(db, args, 'b' * 64, zid, kind='zero')
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == rows + 1


def test_after_zero_reversal_carry_and_rezero_are_possible_but_only_one_active(prior_year):
    db, employee, kinds, args = prior_year
    zid = _zero(db, args)
    with pytest.raises(ValueError, match='zeroed'):
        _carry(db, args, 'e' * 64)                          # exclusive while the zero is active
    _reverse(db, args, 'a' * 64, zid, kind='zero')
    assert _carry(db, args, 'e' * 64)['carried_amount'] == '37/7'   # source review reads the debit AND its credit
    from app.leave_carry_availability import read_carry_availability
    assert read_carry_availability(db, allocation_id='e' * 64, employee_id=employee.id, leave_type_id=args['leave_type_id'],
                                   work_date=date(2026, 2, 1), **_ident(args))['eligible']
    with pytest.raises(ValueError, match='carried'):
        _zero(db, args, op='d')
    _reverse(db, args, 'b' * 64, 'e' * 64)
    _zero(db, args, op='d')
    assert sorted(db.scalars(select(LeaveZeroDecision.sequence)).all()) == [1, 2]


def test_verified_zero_ledger_ids_include_the_reversal_credit(prior_year):
    from app.leave_zero_decision import verified_zero_ledger_ids
    db, employee, kinds, args = prior_year
    zid = _zero(db, args)
    _reverse(db, args, 'a' * 64, zid, kind='zero')
    ids = verified_zero_ledger_ids(db, employee.id)
    assert len(ids) == 2


def _consume_row(db, args, grant_id, kind='carry'):
    from app.models import LeaveCarryConsumption
    usage = LeaveBalanceTransaction(employee_id=args['employee_id'], leave_type_id=args['leave_type_id'],
        transaction_type='adjustment', days_delta=-1, reason='synthetic usage', created_by='synthetic',
        source_operation_key='synthetic:usage', source_digest='0' * 64, earning_year=2026, released_on=date(2026, 2, 1))
    db.add(usage); db.flush()
    db.add(LeaveCarryConsumption(id='9' * 64, employee_id=args['employee_id'], leave_type_id=args['leave_type_id'],
        grant_kind=kind, grant_id=grant_id, usage_ledger_id=usage.id, work_date=date(2026, 2, 1),
        quantity_canonical='1/1', source_digest='0' * 64, request_json='{}', request_digest='0' * 64, result_json='{}', result_digest='0' * 64))
    db.flush()


def test_reversal_refused_after_the_carry_was_consumed(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    _consume_row(db, args, 'e' * 64)
    with pytest.raises(ValueError, match='taken'):
        _reverse(db, args, 'a' * 64, 'e' * 64)
    assert db.scalar(text('select count(*) from leave_consumption_reversals')) == 0


def test_reversal_refused_after_year_transition_exists(prior_year):
    from app.models import LeaveYearTransition
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    db.add(LeaveYearTransition(id='8' * 64, employee_id=employee.id, source_year=args['source_year'],
        target_year=args['source_year'] + 1, source_digest='0' * 64, request_json='{}', request_digest='0' * 64,
        result_json='{}', result_digest='0' * 64))
    db.flush()
    with pytest.raises(ValueError, match='closed'):
        _reverse(db, args, 'a' * 64, 'e' * 64)


def test_month_correction_refused_without_reversal_and_accepted_after(prior_year):
    from fractions import Fraction
    from app.leave_month_correction import apply_month_correction, review_month_correction
    db, employee, kinds, args = prior_year
    zid = _zero(db, args)                                         # balance of the zeroed type is now 0
    code = {v: k for k, v in kinds.items()}[args['leave_type_id']]
    call_ = dict(employee_id=employee.id, month_start=date(2025, 12, 1), corrected_earned={code: Fraction(0)},
                 evaluated_on=date(2026, 1, 2), **_ident(args))
    with pytest.raises(ValueError, match='Closed leave year'):
        review_month_correction(db, reason='fix', **call_)       # H9 guard (6e28458) refuses while the receipt is active
    _reverse(db, args, 'a' * 64, zid, kind='zero')
    rv = review_month_correction(db, reason='fix', **call_)       # accepted after the reversal
    apply_month_correction(db, operation_id='b' * 64, reviewed_digest=rv['reviewed_digest'], human_confirmed=True,
                           reason='fix', **call_)


@pytest.mark.parametrize('kind', ['carry', 'zero'])
def test_gates_pass_after_reversal_and_refuse_again_after_recarry(prior_year, kind):
    from app.leave_month_correction import _gates
    db, employee, kinds, args = prior_year
    month = date(args['source_year'], 12, 1)
    _gates(db, employee.id, month)                                # nothing posted: passes
    receipt = _carry(db, args, 'e' * 64).get('receipt_id', 'e' * 64) if kind == 'carry' else _zero(db, args)
    with pytest.raises(ValueError, match='Closed leave year'):
        _gates(db, employee.id, month)                            # active receipt: refuses
    _reverse(db, args, 'a' * 64, receipt, kind=kind)
    _gates(db, employee.id, month)                                # reversed: passes
    _carry(db, args, 'f' * 64)                                    # re-carry
    with pytest.raises(ValueError, match='Closed leave year'):
        _gates(db, employee.id, month)


NEW_WORDING = ['عكس القرار', 'العكس يُبقي الإيصال القديم في السجل. بعده صحّح الشهر ثم أعد الترحيل.',
    'العكس يُبقي الإيصال القديم في السجل ويضيف قيدًا واحدًا يعيد الأيام المصفرة. بعده صحّح الشهر ثم أعد القرار.',
    'سبب العكس', 'أؤكد عكس هذا القرار', 'تم عكس القرار', 'الإيصال القديم محفوظ في السجل.',
    'تعذر عكس القرار. راجع أن الرصيد لم يُستخدم وأن السنة لم تُغلق؛ لم يُسجل شيء.',
    'تعذر عكس القرار. راجع أن السنة لم تُغلق وأن الرصيد لم يُستخدم؛ لم يُسجل شيء.']


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_new_reversal_wording_is_fully_translated_and_pure(language):
    import re
    from app.i18n import translate_text
    for arabic in NEW_WORDING:
        out = translate_text(arabic, language)
        assert out != arabic and re.search('[\u0600-\u06ff]', out) is None
        if language == 'en':
            assert re.search('[\u4e00-\u9fff]', out) is None
        else:
            assert re.search('[A-Za-z]{4,}', out) is None
