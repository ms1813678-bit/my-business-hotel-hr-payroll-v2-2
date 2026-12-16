"""2026 leave tier recalculation review (Mo's answer 2 to question 9, 30 Nov 2026).

Three separate steps, none of which edits an existing record:
1. preview: read-only. For every recorded month of the year posted under the earlier whole-month tier rule, the month is
   recomputed through the same day-exact earning engine (app.leave_month_earning) with the exact inputs stored in its
   receipt. Only months that contain a tier change day are reported, with the recorded value, the recomputed value and the
   difference of the annual earned days. Weekly and holiday days do not depend on the tier and never change.
2. review batch: an immutable copy of that preview (id = digest of its content). It changes no balance.
3. decision: the HR manager (internal role system_admin) accepts or rejects one employee at a time. An accepted item is
   re-checked against the current evidence and then applied only through the existing reversal + replacement month
   correction (app.leave_month_correction), which keeps the original receipt and ledger rows. Closed months, months with
   approved payroll, held annual lines and changed evidence are never applied: they are recorded as stale or stay blocked.
A month is never reopened. Money is not touched. Salaries do not appear here."""
import json
from datetime import date, datetime
from fractions import Fraction

from sqlalchemy import select, text

from app.leave_exact_amount import canonical_amount
from app.leave_month_correction import _effective, _gates, _kinds, apply_month_correction, review_month_correction
from app.leave_month_earning import _locks, digest, review_month_earning
from app.models import (CAIRO_TZ, AuditLog, LeaveMonthEarning, LeaveRecalcBatch, LeaveRecalcDecision,
                        LeaveRecalcItem)
from decimal import Decimal

IDENTITY = ('actor_id', 'session_id', 'session_version', 'expected_epoch')
MARKER = 'day_exact_v1'
# Item 25: finance decides tier recalcs like HR.
HR_ROLES = ('system_admin', 'finance')


class RecalcRefused(ValueError):
    """A refusal with a stable code the screen can translate; never carries a value."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _actor(db, identity):
    if set(identity) != set(IDENTITY):
        raise RecalcRefused('identity')
    actor = _locks(db, identity)
    db.execute(text('LOCK TABLE leave_recalc_batches, leave_recalc_items, leave_recalc_decisions IN SHARE ROW EXCLUSIVE MODE'))
    if actor.role not in HR_ROLES:
        raise RecalcRefused('role')
    return actor


def _inputs(source):
    insurance = {(i, date.fromisoformat(m)): None if v is None else Decimal(v) for i, m, v in source['current_insurance_years']}
    age = {date.fromisoformat(m): date.fromisoformat(d) for m, d in source['age_evaluation_dates']}
    return insurance, age


def _recompute(db, receipt, kinds, identity):
    """One recorded month. state: skip (already day-exact), unaffected (no tier change day), nodiff, actionable or blocked."""
    source = json.loads(receipt.source_json)
    base = dict(employee_id=receipt.employee_id, month_start=receipt.month_start, state='skip', old=None, new=None, delta=None,
                switch_day=None, tier_from=None, tier_to=None, reason=None, evidence=None, receipt_digest=receipt.result_digest)
    if source.get('tier_rule') == MARKER:
        return base
    try:
        _gates(db, receipt.employee_id, receipt.month_start)
    except ValueError as exc:
        return {**base, 'state': 'blocked', 'reason': 'closed_month' if 'Closed' in str(exc) else 'payroll_locked'}
    insurance, age = _inputs(source)
    try:
        review = review_month_earning(db, selection_id=receipt.selection_id, month_start=receipt.month_start,
            evaluated_on=date.fromisoformat(source['evaluated_on']), current_insurance_years=insurance,
            age_evaluation_dates=age, **identity)
    except ValueError:
        return {**base, 'state': 'blocked', 'reason': 'cannot_recompute'}
    plan = review['plan']
    if plan.get('tier_rule') != MARKER:
        return {**base, 'state': 'unaffected'}
    segments = plan['tier_segments']
    if not segments:
        # A day-exact receipt with no runs cannot be recomputed: reading segments[0] raised IndexError and the page
        # answered 500 instead of saying the receipt cannot be recomputed (review I12, 16 Dec 2026).
        return {**base, 'state': 'blocked', 'reason': 'cannot_recompute'}
    found = dict(base, switch_day=switch_day(segments), tier_from=segments[0][0], tier_to=segments[-1][0],
                 evidence=review['reviewed_digest'])
    old = _effective(db, receipt.employee_id, receipt.month_start.isoformat(), 'A', kinds)
    if old is None:
        return {**found, 'state': 'blocked', 'reason': 'annual_held'}
    new = Fraction(plan['earned']['A'])
    if new == old:
        return {**found, 'state': 'nodiff', 'old': canonical_amount(old), 'new': canonical_amount(new), 'delta': '0/1'}
    return {**found, 'state': 'actionable', 'old': canonical_amount(old), 'new': canonical_amount(new),
            'delta': canonical_amount(new - old)}


def switch_day(segments):
    """The day the tier changes inside a day-exact receipt, or None when it carries a single run.

    A receipt written before the tier preview applied the ten-year service rule can carry one segment with the
    day-exact marker; there is no switch day in it, and reading segments[1] used to raise IndexError (H1/H2).
    """
    return segments[1][1] if len(segments) > 1 else None


def _item_digest(row):
    return digest({'employee': row['employee_id'], 'month': row['month_start'].isoformat(), 'state': row['state'],
                   'old': row['old'], 'new': row['new'], 'evidence': row['evidence'], 'receipt': row['receipt_digest'],
                   'reason': row['reason']})


def compute_impact(db, *, year, **identity):
    """Read-only. Returns every recorded month of `year` with its classification, in employee and month order."""
    if db.new or db.dirty or db.deleted:
        raise RecalcRefused('transaction')
    if type(year) is not int or not 2000 <= year <= 2100:
        raise RecalcRefused('year')
    if set(identity) != set(IDENTITY):
        raise RecalcRefused('identity')
    actor = _locks(db, identity)
    if actor.role not in HR_ROLES:
        raise RecalcRefused('role')
    kinds = _kinds(db)
    receipts = db.scalars(select(LeaveMonthEarning).where(LeaveMonthEarning.month_start >= date(year, 1, 1),
        LeaveMonthEarning.month_start < date(year + 1, 1, 1)).order_by(LeaveMonthEarning.employee_id,
        LeaveMonthEarning.month_start).execution_options(populate_existing=True)).all()
    rows = [_recompute(db, receipt, kinds, identity) for receipt in receipts]
    for row in rows:
        row['item_digest'] = _item_digest(row)
    return rows


def reported(rows):
    """The rows that belong on the screen and in a batch: a tier change day with a difference, or a month that cannot be
    recomputed or applied. Skipped, unaffected and no-difference months are only counted."""
    return [r for r in rows if r['state'] in ('actionable', 'blocked')]


def create_batch(db, *, year, **identity):
    rows = compute_impact(db, year=year, **identity)
    items = reported(rows)
    if not any(r['state'] == 'actionable' for r in items):
        raise RecalcRefused('nothing_to_review')
    actor = _actor(db, identity)
    batch_id = digest({'kind': 'leave_tier_recalc', 'year': year, 'items': sorted(r['item_digest'] for r in items)})
    existing = db.get(LeaveRecalcBatch, batch_id, populate_existing=True)
    if existing is not None:
        return existing
    db.add(LeaveRecalcBatch(id=batch_id, year=year, source_digest=digest([r['receipt_digest'] for r in rows]), created_by=actor.id))
    db.flush()
    for r in items:
        db.add(LeaveRecalcItem(batch_id=batch_id, employee_id=r['employee_id'], month_start=r['month_start'], state=r['state'],
            old_amount=r['old'], new_amount=r['new'], delta=r['delta'], switch_day=r['switch_day'], tier_from=r['tier_from'],
            tier_to=r['tier_to'], blocked_reason=r['reason'], item_digest=r['item_digest']))
    db.add(AuditLog(actor=actor.username, action='leave_tier_recalc_batch_created', entity_type='leave_recalc_batch',
        entity_id=batch_id, new_value=json.dumps({'items': len(items), 'year': year}), reason='review batch'))
    db.flush()
    return db.get(LeaveRecalcBatch, batch_id, populate_existing=True)


def _batch_items(db, batch_id):
    batch = db.get(LeaveRecalcBatch, batch_id, populate_existing=True)
    if batch is None:
        raise RecalcRefused('batch')
    items = db.scalars(select(LeaveRecalcItem).where(LeaveRecalcItem.batch_id == batch_id)
        .order_by(LeaveRecalcItem.employee_id, LeaveRecalcItem.month_start).execution_options(populate_existing=True)).all()
    return batch, items


def read_batch(db, batch_id):
    """The batch with its items and decisions, after an integrity check of the stored items against the batch id."""
    batch, items = _batch_items(db, batch_id)
    if digest({'kind': 'leave_tier_recalc', 'year': batch.year, 'items': sorted(i.item_digest for i in items)}) != batch.id:
        raise RecalcRefused('batch_integrity')
    decisions = {d.item_id: d for d in db.scalars(select(LeaveRecalcDecision).where(
        LeaveRecalcDecision.item_id.in_([i.id for i in items] or [0])).execution_options(populate_existing=True))}
    return batch, items, decisions


def _refusal_code(message):
    if message.startswith('code:'):
        return message[5:45]
    for needle, code in (('Closed', 'closed_month'), ('payroll', 'payroll_locked'), ('below', 'balance_consumed'),
                         ('Held', 'annual_held'), ('changed', 'evidence_changed'), ('equal', 'evidence_changed')):
        if needle in message:
            return code
    return 'refused'


def decide_employee(db, *, batch_id, employee_id, decision, reason, **identity):
    """Accept or reject every undecided actionable item of one employee in the batch."""
    if db.new or db.dirty or db.deleted:
        raise RecalcRefused('transaction')
    if decision not in ('accepted', 'rejected') or not isinstance(reason, str) or not reason.strip() or len(reason) > 800:
        raise RecalcRefused('input')
    actor = _actor(db, identity)
    batch, items, decisions = read_batch(db, batch_id)
    pending = [i for i in items if i.employee_id == employee_id and i.state == 'actionable' and i.id not in decisions]
    if not pending:
        raise RecalcRefused('nothing_pending')
    reason = reason.strip()
    results = []
    kinds = _kinds(db)
    today = datetime.now(CAIRO_TZ).date()
    current_state = {}
    if decision == 'accepted':
        # Recompute every pending month first: a correction adds ledger rows, so evidence is read before any is applied.
        for item in pending:
            receipt = db.scalar(select(LeaveMonthEarning).where(LeaveMonthEarning.employee_id == item.employee_id,
                LeaveMonthEarning.month_start == item.month_start).execution_options(populate_existing=True))
            if receipt is None:
                current_state[item.id] = ('stale', 'evidence_changed')
                continue
            current = _recompute(db, receipt, kinds, identity)
            current['item_digest'] = _item_digest(current)
            if current['state'] == 'blocked':
                current_state[item.id] = ('stale', 'evidence_changed' if current['reason'] == 'cannot_recompute' else current['reason'])
            elif current['state'] != 'actionable' or current['item_digest'] != item.item_digest:
                current_state[item.id] = ('stale', 'evidence_changed')
            else:
                current_state[item.id] = ('ok', None)
    for item in pending:
        if decision == 'rejected':
            results.append((item, 'rejected', 'none', None, None, None))
            continue
        if current_state[item.id][0] == 'stale':
            results.append((item, 'accepted', 'stale', None, None, current_state[item.id][1]))
            continue
        operation_id = digest(['leave_tier_recalc', batch.id, item.id])
        try:
            with db.begin_nested():
                note = f'Tier recalculation batch {batch.id[:12]}: {reason}'
                target = {'A': Fraction(item.new_amount)}
                review = review_month_correction(db, employee_id=item.employee_id, month_start=item.month_start,
                    corrected_earned=target, evaluated_on=today, reason=note, **identity)
                lines = [(x['code'], x['old'], x['new']) for x in review['plan']['lines']]
                if lines != [('A', item.old_amount, item.new_amount)]:
                    raise ValueError('changed')
                outcome = apply_month_correction(db, operation_id=operation_id, reviewed_digest=review['reviewed_digest'],
                    human_confirmed=True, reason=note, employee_id=item.employee_id, month_start=item.month_start,
                    corrected_earned=target, evaluated_on=today, **identity)
            results.append((item, 'accepted', 'applied', operation_id, digest(outcome), None))
        except ValueError as exc:
            results.append((item, 'accepted', 'stale', None, None, _refusal_code(str(exc))))
    for item, kind, outcome, operation_id, result_digest, code in results:
        db.add(LeaveRecalcDecision(item_id=item.id, decision=kind, outcome=outcome, decided_by=actor.id, reason=reason,
            operation_id=operation_id, result_digest=result_digest, error_code=code))
        db.add(AuditLog(actor=actor.username, action='leave_tier_recalc_' + (outcome if kind == 'accepted' else 'rejected'),
            entity_type='leave_recalc_item', entity_id=str(item.id), old_value=item.item_digest,
            new_value=json.dumps({'batch': batch.id, 'employee_id': item.employee_id, 'month': item.month_start.isoformat(),
                                  'outcome': outcome, 'error': code}), reason=reason))
    db.flush()
    return [(r[0].id, r[2], r[5]) for r in results]
