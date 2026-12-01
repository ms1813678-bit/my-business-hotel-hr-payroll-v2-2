"""Audited reversal of a posted carry or zero election (H9 follow-up).

Flow chosen by the owner: reverse, correct the month, re-carry. The original receipt stays in
history. A zero reversal posts one offsetting credit equal to the original exclusion debit; a
carry posted no ledger row, so its reversal posts none. Refused when anything was already built on
the grant (consumption, expiry exclusion, year transition or annual settlement) or on a second
reversal. Cash-out reversal is out of scope. Caller owns commit.
"""
import json
import re
from fractions import Fraction

from sqlalchemy import select, text

from app.department_workbook_guard import bounded_workbook_operation
from app.leave_exact_amount import canonical_amount, ledger_amount, storage_amount
from app.leave_grant_active import MODELS, is_reversed
from app.leave_month_earning import _locks, canonical, digest
from app.models import (AuditLog, LeaveAnnualSettlement, LeaveBalanceTransaction, LeaveCarryConsumption,
                        LeaveCarryExpiry, LeaveConsumptionReversal, LeaveYearTransition)

HEX64 = re.compile('[0-9a-f]{64}')
IDENTITY_KEYS = ('actor_id', 'session_id', 'session_version', 'expected_epoch')


def _refuse_if_built_on(db, kind, row):
    employee_id, type_id, year = row.employee_id, row.leave_type_id, row.source_year
    if db.scalar(select(LeaveCarryConsumption.id).where(LeaveCarryConsumption.grant_kind == ('carry' if kind == 'carry' else 'zero'),
            LeaveCarryConsumption.grant_id == row.id)):
        raise ValueError('Leave was already taken from this carry; it cannot be reversed.')
    if db.scalar(select(LeaveCarryExpiry.id).where(LeaveCarryExpiry.grant_id == row.id)):
        raise ValueError('An expiry exclusion was recorded on this election; it cannot be reversed.')
    if db.scalar(select(LeaveYearTransition.id).where(LeaveYearTransition.employee_id == employee_id,
            LeaveYearTransition.source_year == year)):
        raise ValueError('The year was already closed for this employee; the election cannot be reversed.')
    if db.scalar(select(LeaveAnnualSettlement.id).where(LeaveAnnualSettlement.employee_id == employee_id,
            LeaveAnnualSettlement.leave_type_id == type_id, LeaveAnnualSettlement.source_year == year)):
        raise ValueError('An annual settlement exists for this year; the election cannot be reversed.')


def _check_args(kind, receipt_id, operation_id, reason, human_confirmed):
    if kind not in MODELS:
        raise ValueError('Reversal applies to a carry or zero election only.')
    if (not isinstance(receipt_id, str) or HEX64.fullmatch(receipt_id) is None
            or not isinstance(operation_id, str) or HEX64.fullmatch(operation_id) is None
            or human_confirmed is not True):
        raise ValueError('Explicit confirmed reversal operation required.')
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
        raise ValueError('Explicit bounded reversal reason required.')


def _amount(kind, row):
    result = json.loads(row.result_json)
    return Fraction(result['carried_amount'] if kind == 'carry' else result['zeroed_amount'])


@bounded_workbook_operation
def reverse_grant(db, *, kind, receipt_id, operation_id, reason, human_confirmed, **identity):
    if db.new or db.dirty or db.deleted:
        raise ValueError('Clean reversal transaction required.')
    _check_args(kind, receipt_id, operation_id, reason, human_confirmed)
    if set(identity) != set(IDENTITY_KEYS):
        raise ValueError('Authenticated administrator session required.')
    actor = _locks(db, identity)
    db.execute(text('LOCK TABLE leave_carry_allocations,leave_zero_decisions,leave_consumption_reversals,'
                    'leave_carry_consumptions,leave_carry_expiries IN SHARE ROW EXCLUSIVE MODE'))
    reason = reason.strip()
    previous = db.get(LeaveConsumptionReversal, operation_id, populate_existing=True)
    if previous is not None:
        request = json.loads(previous.request_json)
        if (previous.kind != kind or previous.receipt_id != receipt_id or previous.reason != reason
                or request['actor_id'] != actor.id or request['session_id'] != identity['session_id']):
            raise ValueError('Reversal operation identity changed.')
        return _verify(db, previous)
    row = db.get(MODELS[kind], receipt_id, populate_existing=True)
    if row is None:
        raise ValueError('Election receipt does not exist.')
    if is_reversed(db, kind, receipt_id):
        raise ValueError('This election was already reversed.')
    _refuse_if_built_on(db, kind, row)
    amount = _amount(kind, row)
    ledger_id = None
    with db.begin_nested():
        if kind == 'zero':
            original = db.get(LeaveBalanceTransaction, row.ledger_id, populate_existing=True)
            if original is None or Fraction(ledger_amount(original)) != -amount:
                raise ValueError('Zero exclusion debit changed; reversal refused.')
            credit = LeaveBalanceTransaction(employee_id=row.employee_id, leave_type_id=row.leave_type_id,
                transaction_type='adjustment', **storage_amount(amount), reason=reason, created_by=actor.username,
                source_operation_key=f'leave_zero_reversal:{operation_id}', source_digest=row.source_digest,
                earning_year=row.source_year, released_on=original.released_on)
            db.add(credit)
            db.flush()
            ledger_id = credit.id
        request = dict(kind=kind, receipt_id=receipt_id, reason=reason, actor_id=actor.id,
            actor_username=actor.username, session_id=identity['session_id'],
            session_version=identity['session_version'], restore_epoch=identity['expected_epoch'])
        result = dict(action='reverse', kind=kind, receipt_id=receipt_id, employee_id=row.employee_id,
            leave_type_id=row.leave_type_id, source_year=row.source_year, sequence=row.sequence,
            amount=canonical_amount(amount), ledger_delta=canonical_amount(amount) if kind == 'zero' else '0/1',
            source_digest=row.source_digest, reason=reason)
        receipt = LeaveConsumptionReversal(id=operation_id, kind=kind, receipt_id=receipt_id,
            employee_id=row.employee_id, leave_type_id=row.leave_type_id, source_year=row.source_year,
            amount_canonical=canonical_amount(amount), reversal_ledger_id=ledger_id, reason=reason,
            request_json=canonical(request), request_digest=digest(request),
            result_json=canonical(result), result_digest=digest(result), actor=actor.username)
        db.add(receipt)
        db.add(AuditLog(actor=actor.username, action='leave_grant_reversed', entity_type='leave_consumption_reversal',
            entity_id=operation_id, old_value=row.source_digest, new_value=receipt.result_json, reason=reason))
        db.flush()
    return _verify(db, receipt)


def _verify(db, row):
    """Reversal row, offsetting credit and audit must agree with the original receipt."""
    request, result = json.loads(row.request_json), json.loads(row.result_json)
    original = db.get(MODELS[row.kind], row.receipt_id, populate_existing=True)
    if (original is None or row.request_json != canonical(request) or row.request_digest != digest(request)
            or row.result_json != canonical(result) or row.result_digest != digest(result)
            or result['receipt_id'] != row.receipt_id or result['kind'] != row.kind
            or result['employee_id'] != row.employee_id or result['leave_type_id'] != row.leave_type_id
            or result['source_year'] != row.source_year or result['source_digest'] != original.source_digest
            or result['amount'] != row.amount_canonical or request['reason'] != row.reason
            or original.employee_id != row.employee_id or original.leave_type_id != row.leave_type_id
            or original.source_year != row.source_year or _amount(row.kind, original) != Fraction(row.amount_canonical)):
        raise ValueError('Reversal identity or evidence changed.')
    if row.kind == 'zero':
        ledger = db.get(LeaveBalanceTransaction, row.reversal_ledger_id, populate_existing=True) if row.reversal_ledger_id else None
        debit = db.get(LeaveBalanceTransaction, original.ledger_id, populate_existing=True)
        if (ledger is None or ledger.source_operation_key != f'leave_zero_reversal:{row.id}'
                or ledger.employee_id != row.employee_id or ledger.leave_type_id != row.leave_type_id
                or ledger.earning_year != row.source_year or ledger.reason != row.reason
                or ledger.created_by != row.actor or debit is None
                or Fraction(ledger_amount(ledger)) != -Fraction(ledger_amount(debit))
                or canonical_amount(ledger_amount(ledger)) != result['ledger_delta']):
            raise ValueError('Reversal offsetting credit changed.')
    elif row.reversal_ledger_id is not None:
        raise ValueError('A carry reversal posts no ledger row.')
    audits = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_grant_reversed',
        AuditLog.entity_type == 'leave_consumption_reversal', AuditLog.entity_id == row.id)).all()
    if (len(audits) != 1 or audits[0].actor != row.actor or audits[0].old_value != original.source_digest
            or audits[0].new_value != row.result_json or audits[0].reason != row.reason):
        raise ValueError('Reversal audit evidence changed.')
    return result


def verified_reversal_ledger_ids(db, employee_id):
    """Ledger ids of this employee's fully verified zero-reversal credits."""
    ids = set()
    for row in db.scalars(select(LeaveConsumptionReversal).where(LeaveConsumptionReversal.employee_id == employee_id,
            LeaveConsumptionReversal.kind == 'zero')).all():
        _verify(db, row)
        ids.add(row.reversal_ledger_id)
    return ids


def verify_reversal_ledger_for_year(db, ledger_row, *, employee_id, leave_type_id, source_year):
    key = ledger_row.source_operation_key or ''
    receipt = db.get(LeaveConsumptionReversal, key.split(':', 1)[1], populate_existing=True) if key.startswith('leave_zero_reversal:') else None
    if (receipt is None or receipt.reversal_ledger_id != ledger_row.id or receipt.employee_id != employee_id
            or receipt.leave_type_id != leave_type_id or receipt.source_year != source_year):
        raise ValueError('Zero reversal credit lacks its reviewed reversal receipt.')
    _verify(db, receipt)
    return True
