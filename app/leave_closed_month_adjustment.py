"""A correction of a CLOSED leave month is posted as an adjustment in the current open period (Mo, 4 Dec 2026 21:26,
answer "1", through Main).

The closed month's receipt and its ledger rows are never touched: the difference between the corrected amount and what
the closed month actually credited is posted as one adjustment ledger row per leave category in the current open leave
month, with its own immutable receipt and one audit row. A downward difference is allowed and can take the balance
negative (Mo 4 Dec 2026 21:23, answer "1"), because the balance is the running ledger sum and the shortfall carries
against future accruals.

The design choices below are technical settlements under Main's delegation: the adjustment month is the month of the
evaluation date (today in Cairo), it must be later than the closed month and open, and the receipt keeps the closed month
it corrects inside its plan. Review and apply are separate; apply needs the reviewed digest, human confirmation and a
written reason.
"""
import json
import re
from calendar import monthrange
from datetime import date, datetime
from fractions import Fraction

from sqlalchemy import select

from app.department_workbook_guard import bounded_workbook_operation
from app.leave_exact_amount import canonical_amount, ledger_amount, storage_amount
from app.leave_grant_active import has_active_for_year
from app.leave_month_correction import _effective, _kinds
from app.leave_month_earning import CATEGORIES, _locks, _verify_receipt, canonical, digest
from app.models import (CAIRO_TZ, AuditLog, LeaveAnnualSettlement, LeaveBalanceTransaction, LeaveMonthClose,
                        LeaveMonthCorrection, LeaveMonthEarning, LeaveYearTransition, PayrollRun)

HEX64 = re.compile('[0-9a-f]{64}')
IDENTITY = ('actor_id', 'session_id', 'session_version', 'expected_epoch')
KIND = 'closed_month_adjustment'


def _month_end(month_start):
    return date(month_start.year, month_start.month, monthrange(month_start.year, month_start.month)[1])


def _closed(db, month_start):
    return db.scalar(select(LeaveMonthClose.id).where(LeaveMonthClose.year == month_start.year,
                                                    LeaveMonthClose.month == month_start.month)) is not None


def _adjustment_gates(db, employee_id, adjustment_month):
    """The month that receives the adjustment must be open: not closed, its year not closed, no approved payroll on it."""
    if _closed(db, adjustment_month):
        raise ValueError('The adjustment month is closed; there is no open period to post into.')
    if (db.scalar(select(LeaveYearTransition.id).where(LeaveYearTransition.employee_id == employee_id,
                                                      LeaveYearTransition.source_year == adjustment_month.year))
            or db.scalar(select(LeaveAnnualSettlement.id).where(LeaveAnnualSettlement.employee_id == employee_id,
                                                               LeaveAnnualSettlement.source_year == adjustment_month.year))
            or has_active_for_year(db, employee_id, adjustment_month.year)):
        raise ValueError('The adjustment year is closed for this employee; no open period to post into.')
    end = _month_end(adjustment_month)
    if db.scalar(select(PayrollRun.id).where(PayrollRun.period_start <= end, PayrollRun.period_end >= adjustment_month,
                                             PayrollRun.status.in_(('approved', 'closed')))):
        raise ValueError('Approved/closed payroll on the adjustment month refuses the adjustment.')


def _plan(db, *, employee_id, closed_month, corrected_earned, evaluated_on, reason, identity):
    if type(employee_id) is not int or type(closed_month) is not date or closed_month.day != 1:
        raise ValueError('Explicit employee and closed calendar month required.')
    if type(evaluated_on) is not date or evaluated_on > datetime.now(CAIRO_TZ).date():
        raise ValueError('Evaluation date cannot be in the future.')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError('Written reason required.')
    if not isinstance(corrected_earned, dict) or not corrected_earned:
        raise ValueError('Corrected earned amounts required.')
    _locks(db, identity)
    if not _closed(db, closed_month):
        raise ValueError('The month is not closed; correct it in place instead.')
    adjustment_month = date(evaluated_on.year, evaluated_on.month, 1)
    if adjustment_month <= closed_month:
        raise ValueError('The adjustment must post in a later open month than the closed month.')
    _adjustment_gates(db, employee_id, adjustment_month)
    receipt = db.scalar(select(LeaveMonthEarning).where(LeaveMonthEarning.employee_id == employee_id,
                        LeaveMonthEarning.month_start == closed_month).execution_options(populate_existing=True))
    if receipt is None:
        raise ValueError('Posted month receipt required; nothing to correct.')
    _verify_receipt(db, receipt)
    kinds = _kinds(db)
    month = closed_month.isoformat()
    lines = []
    for code in sorted(corrected_earned):
        if code not in CATEGORIES:
            raise ValueError('Unknown leave category; usage lines are not correctable here.')
        new = corrected_earned[code]
        if not isinstance(new, Fraction) or new < 0:
            raise ValueError('Corrected amount must be an exact nonnegative Fraction.')
        old = _effective(db, employee_id, month, code, kinds)
        if old is None:
            raise ValueError('Held annual line was never credited; release it before any correction.')
        if new == old:
            continue
        lines.append({'code': code, 'leave_type_id': kinds[code], 'old': canonical_amount(old),
                      'new': canonical_amount(new), 'delta': canonical_amount(new - old)})
    if not lines:
        raise ValueError('Corrected amounts equal the current amounts; nothing to correct.')
    sequence = 1 + len(db.scalars(select(LeaveMonthCorrection.id).where(
        LeaveMonthCorrection.original_receipt_id == receipt.id)).all())
    return {'kind': KIND, 'employee_id': employee_id, 'closed_month': month,
            'adjustment_month': adjustment_month.isoformat(), 'original_receipt_id': receipt.id,
            'original_result_digest': receipt.result_digest, 'sequence': sequence, 'lines': lines,
            'evaluated_on': evaluated_on.isoformat(), 'reason': reason.strip(), 'usage_unchanged': True}


@bounded_workbook_operation
def review_closed_month_adjustment(db, *, employee_id, closed_month, corrected_earned, evaluated_on, reason, **identity):
    if db.new or db.dirty or db.deleted:
        raise ValueError('Clean transaction required.')
    if set(identity) != set(IDENTITY):
        raise ValueError('Full current identity required.')
    plan = _plan(db, employee_id=employee_id, closed_month=closed_month, corrected_earned=corrected_earned,
                 evaluated_on=evaluated_on, reason=reason, identity=identity)
    return {'plan': plan, 'reviewed_digest': digest(plan), 'posted': False, 'posting_allowed': False}


def verify_adjustment_receipt(db, row):
    plan = json.loads(row.plan_json)
    result = json.loads(row.result_json)
    if digest(plan) != row.source_digest or digest(result) != row.result_digest or plan.get('kind') != KIND:
        raise ValueError('Closed-month adjustment receipt integrity mismatch.')
    if db.get(LeaveMonthEarning, row.original_receipt_id, populate_existing=True) is None:
        raise ValueError('Closed-month adjustment lost the closed month receipt.')
    adjustment_month = date.fromisoformat(plan['adjustment_month'])
    if row.month_start != adjustment_month:
        raise ValueError('Closed-month adjustment is filed under the wrong month.')
    for item in result['ledger']:
        ledger = db.get(LeaveBalanceTransaction, item['id'], populate_existing=True)
        if (ledger is None or ledger.source_operation_key != item['key'] or ledger.source_digest != row.source_digest
                or ledger.employee_id != row.employee_id or ledger.leave_type_id != item['leave_type_id']
                or ledger.transaction_type != 'adjustment' or ledger.earning_year != adjustment_month.year
                or canonical_amount(ledger_amount(ledger)) != item['signed']):
            raise ValueError('Closed-month adjustment ledger changed.')
    audit = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_closed_month_adjusted',
                       AuditLog.entity_type == 'leave_month_correction', AuditLog.entity_id == row.id)).all()
    if len(audit) != 1 or audit[0].new_value != row.result_json or audit[0].old_value != row.source_digest:
        raise ValueError('Closed-month adjustment audit proof changed.')
    return result


@bounded_workbook_operation
def apply_closed_month_adjustment(db, *, operation_id, reviewed_digest, human_confirmed, reason, employee_id,
                                  closed_month, corrected_earned, evaluated_on, **identity):
    if db.new or db.dirty or db.deleted:
        raise ValueError('Clean transaction required.')
    if (not isinstance(operation_id, str) or HEX64.fullmatch(operation_id) is None
            or not isinstance(reviewed_digest, str) or HEX64.fullmatch(reviewed_digest) is None
            or human_confirmed is not True or not isinstance(reason, str) or not reason.strip() or len(reason) > 1000):
        raise ValueError('Explicit reviewed operation, confirmation and written reason required.')
    if set(identity) != set(IDENTITY):
        raise ValueError('Full current identity required.')
    actor = _locks(db, identity)
    request = {'employee_id': employee_id,
               'closed_month': closed_month.isoformat() if type(closed_month) is date else None,
               'corrected': sorted((c, canonical_amount(v)) for c, v in corrected_earned.items()) if isinstance(corrected_earned, dict) else None,
               'evaluated_on': evaluated_on.isoformat() if type(evaluated_on) is date else None, 'reason': reason.strip(),
               'reviewed_digest': reviewed_digest,
               'authority': {'actor_id': actor.id, 'session_id': identity['session_id'],
                             'session_version': identity['session_version'], 'restore_epoch': identity['expected_epoch']}}
    request_digest = digest(request)
    existing = db.get(LeaveMonthCorrection, operation_id, populate_existing=True)
    if existing is not None:
        if (existing.request_digest != request_digest or existing.actor_id != actor.id
                or existing.session_id != identity['session_id'] or existing.session_version != identity['session_version']
                or existing.restore_epoch != identity['expected_epoch']):
            raise ValueError('Closed-month adjustment operation identity changed.')
        return verify_adjustment_receipt(db, existing)
    plan = _plan(db, employee_id=employee_id, closed_month=closed_month, corrected_earned=corrected_earned,
                 evaluated_on=evaluated_on, reason=reason, identity=identity)
    if digest(plan) != reviewed_digest:
        raise ValueError('Adjustment evidence changed; review again.')
    adjustment_month = date.fromisoformat(plan['adjustment_month'])
    result = {'employee_id': employee_id, 'closed_month': plan['closed_month'],
              'adjustment_month': plan['adjustment_month'], 'sequence': plan['sequence'], 'ledger': []}
    with db.begin_nested():
        for line in plan['lines']:
            signed = Fraction(line['delta'])
            if not signed:
                continue
            key = f"month_adjustment:{operation_id}:{line['code']}"
            row = LeaveBalanceTransaction(employee_id=employee_id, leave_type_id=line['leave_type_id'],
                transaction_type='adjustment', **storage_amount(signed), reason=reason.strip(),
                created_by=actor.username, source_operation_key=key, source_digest=reviewed_digest,
                earning_year=adjustment_month.year, released_on=evaluated_on)
            db.add(row); db.flush()
            result['ledger'].append({'id': row.id, 'key': key, 'category': line['code'], 'role': 'adjustment',
                'leave_type_id': line['leave_type_id'], 'signed': canonical_amount(signed),
                'amount': canonical_amount(abs(signed))})
        db.add(LeaveMonthCorrection(id=operation_id, employee_id=employee_id, month_start=adjustment_month,
            original_receipt_id=plan['original_receipt_id'], sequence=plan['sequence'], actor_id=actor.id,
            session_id=identity['session_id'], session_version=identity['session_version'], restore_epoch=identity['expected_epoch'],
            source_digest=reviewed_digest, request_digest=request_digest, plan_json=canonical(plan),
            result_json=canonical(result), result_digest=digest(result)))
        db.add(AuditLog(actor=actor.username, action='leave_closed_month_adjusted', entity_type='leave_month_correction',
            entity_id=operation_id, old_value=reviewed_digest, new_value=canonical(result), reason=reason.strip()))
        db.flush()
    return result
