"""Manual daily OT review/confirmation. Unrouted until monthly integration reviewed.

Preserves HR+finance payroll powers, never finance leave-ledger writes. Caller
commits atomically. No autoaward, source guessing or monthly aggregate change.
"""
import json,re
from datetime import UTC,date,datetime,timedelta
from decimal import Decimal,localcontext
from hashlib import sha256
from sqlalchemy import select,text,inspect
from app.department_workbook_guard import bounded_workbook_operation
from app.models import (AdminAccount,AdminSession,PayrollItem,PayrollRun,PayrollPayment,
    AttendanceDailyRecord,AttendanceImportBatch,LeaveMonthClose,OvertimeDayReviewReceipt,OvertimeDayAward,AuditLog)
from app.restore_lock import take_exclusive_credential_gate,read_restore_epoch
from app.overtime_day_source import attendance_duration_diagnostic
from app.payroll_math import overtime_amount_exact


def scalar(v):
    if isinstance(v,datetime):
        return v.astimezone(UTC).isoformat() if v.tzinfo is not None else v.isoformat()
    if isinstance(v,(date,Decimal)):return str(v)
    raise TypeError('Unsupported source scalar.')
def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True,default=scalar,allow_nan=False)
def now():return datetime.now(UTC)
def hash_value(v):return sha256(canonical(v).encode()).hexdigest()
def clean(db):
    if db.new or db.dirty or db.deleted:raise ValueError('Clean explicit transaction required.')

@bounded_workbook_operation
def authority(db,auth,*,read_only=False):
    if set(auth)!={'actor_id','session_id','session_version','expected_epoch'}:raise ValueError('Exact identity required.')
    if (type(auth['actor_id']) is not int or auth['actor_id']<1 or type(auth['session_version']) is not int or auth['session_version']<0
        or not isinstance(auth['session_id'],str) or not 1<=len(auth['session_id'])<=64
        or (auth['expected_epoch'] is not None and not isinstance(auth['expected_epoch'],str))):raise ValueError('Exact typed identity required.')
    if read_only:
        from app.restore_lock import acquire_authenticated_read_lock
        acquire_authenticated_read_lock(db)
    else:take_exclusive_credential_gate(db,expected_epoch=auth['expected_epoch'])
    actor=db.get(AdminAccount,auth['actor_id'],populate_existing=True);login=db.get(AdminSession,auth['session_id'],populate_existing=True)
    if (actor is None or login is None or login.admin_account_id!=actor.id or actor.role not in {'system_admin','finance'}
        or not actor.active or actor.must_change_password or actor.pending_credential_reset or actor.session_version!=auth['session_version']
        or read_restore_epoch(db)!=auth['expected_epoch']):raise ValueError('Current payroll operator session required.')
    return actor

def lock_scope(db):
    if db.get_bind().dialect.name!='postgresql':raise ValueError('Migrated PostgreSQL required.')
    db.execute(text('LOCK TABLE payroll_items,payroll_runs,payroll_payments,leave_month_close,attendance_daily_records,attendance_import_batches,overtime_day_review_receipts,overtime_day_awards IN SHARE ROW EXCLUSIVE MODE'))

def key(value):
    if not isinstance(value,str) or re.fullmatch('[0-9a-f]{64}',value) is None:raise ValueError('Exact operation identity required.')
    return value

def proposal(item_id,work_date,manual_hours,rate_divisor,reason,predecessor_id=None):
    if type(item_id) is not int or item_id<1 or type(work_date) is not date:raise ValueError('Exact item/day required.')
    if not isinstance(manual_hours,Decimal) or not manual_hours.is_finite() or not Decimal(0)<=manual_hours<=Decimal('999999.999999'):raise ValueError('Positive storage-bounded manual hours required; no amount rounded.')
    if manual_hours==0 and predecessor_id is None:raise ValueError('Zero hours only corrects a prior award, never a new award.')
    if manual_hours.as_tuple().exponent < -6:raise ValueError('At most six fractional hour digits; no rounding.')
    if type(rate_divisor) is not int or rate_divisor not in (8,9):raise ValueError('Explicit rate divisor required.')
    if not isinstance(reason,str) or len(reason)>2000:raise ValueError('Bounded reason required.')
    if predecessor_id is not None:
        key(predecessor_id)
        if not reason.strip():raise ValueError('Replacement requires explicit correction reason.')
    return dict(item_id=item_id,work_date=work_date.isoformat(),manual_hours=format(manual_hours,'f'),rate_divisor=rate_divisor,reason=reason.strip(),predecessor_id=predecessor_id)

def derive(db,p,*,editable=True):
    item=db.get(PayrollItem,p['item_id'],populate_existing=True)
    if item is None:raise ValueError('Payroll item missing.')
    run=db.get(PayrollRun,item.payroll_run_id,populate_existing=True);day=date.fromisoformat(p['work_date'])
    if run is None or not run.period_start<=day<=run.period_end:raise ValueError('Matching payroll period required.')
    if editable and run.status not in {'draft','reopened'}:raise ValueError('Editable matching payroll period required.')
    if editable and db.scalar(select(PayrollPayment.payroll_item_id).where(PayrollPayment.payroll_item_id==item.id).limit(1)) is not None:raise ValueError('Paid item refuses daily award.')
    if editable and db.scalar(select(LeaveMonthClose.id).where(LeaveMonthClose.year==day.year,LeaveMonthClose.month==day.month)) is not None:raise ValueError('Closed leave month refuses daily award.')
    row=db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.employee_id==item.employee_id,AttendanceDailyRecord.work_date==day).execution_options(populate_existing=True))
    scheduled,extra,issues=attendance_duration_diagnostic(row,day)
    if issues or extra is None:raise ValueError('Approved consistent same-day attendance required.')
    hours=Decimal(p['manual_hours'])
    if hours>extra and not p['reason']:raise ValueError('Excess hours require explicit reason.')
    if not isinstance(item.salary_basis,Decimal) or not item.salary_basis.is_finite() or item.salary_basis<0:raise ValueError('Nonnegative stored pay basis required.')
    # Multiply first, keep the exact figure (ORDER-2). The approved rule rounds the month's overtime once on its total,
    # never day by day: rounding each day and adding the rounded figures paid a piastre or two more than the same month
    # entered as one total. overtime_amount_exact owns the divisor check and returns the unrounded value; the month
    # rounds it.
    amount=overtime_amount_exact(item.salary_basis,hours,Decimal(p['rate_divisor']))
    batches=[]
    for source_type,batch_id in (('program_report',row.program_import_batch_id),('fingerprint',row.fingerprint_import_batch_id)):
        if batch_id is None:continue
        batch=db.get(AttendanceImportBatch,batch_id,populate_existing=True)
        if batch is None or batch.source_type!=source_type or batch.status=='rejected' or not batch.period_start<=day<=batch.period_end:raise ValueError('Attendance batch no longer valid.')
        # Batch parsed->approved does not change evidence; rejection fails above.
        batches.append(dict(id=batch.id,sha256=batch.file_sha256,source_type=batch.source_type,start=batch.period_start,end=batch.period_end))
    # Exclude monthly OT aggregate/approval fields, so another distinct-day award
    # cannot stale a review. Bind ALL actual attendance fields and pay inputs.
    snapshot=dict(version='financial-source-v1',proposal=p,batches=batches,payroll=dict(item_id=item.id,run_id=run.id,employee_id=item.employee_id,basic=str(item.salary_basis),start=run.period_start,end=run.period_end),attendance={c.key:getattr(row,c.key) for c in inspect(AttendanceDailyRecord).columns})
    return item,run,extra,amount,hash_value(snapshot)

def receipt_hash(row):
    return hash_value({k:getattr(row,k) for k in ('id','item_id','work_date','actor_id','session_id','session_version','restore_epoch','predecessor_id','proposal_json','source_digest','created_at','expires_at')})

def latest_day_award(db,item_id,work_date):
    from sqlalchemy.orm import aliased
    successor=aliased(OvertimeDayAward)
    return db.scalar(select(OvertimeDayAward).where(OvertimeDayAward.item_id==item_id,OvertimeDayAward.work_date==work_date,
        ~select(successor.receipt_id).where(successor.predecessor_id==OvertimeDayAward.receipt_id).exists()).execution_options(populate_existing=True))

def own_receipt(db,receipt_id,actor,auth):
    row=db.get(OvertimeDayReviewReceipt,key(receipt_id),populate_existing=True)
    if row is None or (row.actor_id,row.session_id,row.session_version,row.restore_epoch)!=(actor.id,auth['session_id'],auth['session_version'],auth['expected_epoch']) or receipt_hash(row)!=row.integrity_digest:raise ValueError('Current intact own receipt required.')
    p=json.loads(row.proposal_json)
    validated=proposal(p['item_id'],date.fromisoformat(p['work_date']),Decimal(p['manual_hours']),p['rate_divisor'],p['reason'],p['predecessor_id'])
    if validated!=p or (p['item_id'],p['work_date'],p['predecessor_id'])!=(row.item_id,row.work_date.isoformat(),row.predecessor_id):raise ValueError('Receipt scope mismatch.')
    return row,p

def checked_award(db,row,p):
    old=db.get(OvertimeDayAward,row.id,populate_existing=True)
    if old and (old.item_id,old.work_date,old.predecessor_id,old.manual_hours,old.rate_divisor,old.source_digest,old.confirmed_by)!=(row.item_id,row.work_date,row.predecessor_id,Decimal(p['manual_hours']),p['rate_divisor'],row.source_digest,row.actor_id):raise ValueError('Award integrity mismatch.')
    if old:
        try:amount=Decimal(old.amount_unrounded)
        except Exception as exc:raise ValueError('Award amount malformed.') from exc
        if not amount.is_finite() or amount<0:raise ValueError('Award amount malformed.')
    return old

@bounded_workbook_operation
def prepare_day_award(db,*,operation_id,item_id,work_date,manual_hours,rate_divisor,reason,predecessor_id=None,**auth):
    clean(db);actor=authority(db,auth);lock_scope(db);key(operation_id)
    p=proposal(item_id,work_date,manual_hours,rate_divisor,reason,predecessor_id)
    from app.overtime_divisor import rate_divisor_for_item
    target=db.get(PayrollItem,item_id,populate_existing=True)
    if target is None:raise ValueError('Payroll item missing.')
    old=db.get(OvertimeDayReviewReceipt,operation_id,populate_existing=True)
    # Only a new award follows the item's own divisor: the department on the 1st, stored on the item when it was
    # created, so an award in a month priced at 9 hours is never refused because HR moved the employee since. An
    # item created before that column existed falls back to the live department. A recorded award keeps the divisor
    # it was made with, so a replay or an archive restore never fails because the departments list changed later.
    if old is None and p['rate_divisor']!=rate_divisor_for_item(db,target):raise ValueError('The overtime divisor follows the departments set on the policy screen.')
    if old:
        old,stored=own_receipt(db,operation_id,actor,auth)
        if stored!=p:raise ValueError('Operation identity changed.')
        if checked_award(db,old,p):return old # historical replay, no new award or current-state authorization
    item,run,extra,amount,source=derive(db,p)
    latest=latest_day_award(db,item_id,work_date)
    if (latest.receipt_id if latest else None)!=predecessor_id:raise ValueError('Day already awarded or correction predecessor stale; review latest.')
    if old:
        if old.source_digest!=source or old.expires_at<=now():raise ValueError('Operation identity stale or expired.')
        return old
    created=now()
    row=OvertimeDayReviewReceipt(id=operation_id,item_id=item_id,work_date=work_date,actor_id=actor.id,session_id=auth['session_id'],session_version=auth['session_version'],restore_epoch=auth['expected_epoch'],predecessor_id=predecessor_id,proposal_json=canonical(p),source_digest=source,created_at=created,expires_at=created+timedelta(minutes=10))
    row.integrity_digest=receipt_hash(row);db.add(row);db.flush();return row

@bounded_workbook_operation
def confirm_day_award(db,*,receipt_id,human_confirmed,**auth):
    clean(db);actor=authority(db,auth);lock_scope(db)
    if human_confirmed is not True:raise ValueError('Explicit human confirmation required.')
    row,p=own_receipt(db,receipt_id,actor,auth)
    old=checked_award(db,row,p)
    if old:return old # Historical idempotent result, never repost/recalculate after close/payment.
    item,run,extra,amount,source=derive(db,p)
    if source!=row.source_digest:raise ValueError('Source changed; review again.')
    if row.expires_at<=now():raise ValueError('Review expired.')
    latest=latest_day_award(db,row.item_id,row.work_date)
    if (latest.receipt_id if latest else None)!=row.predecessor_id:raise ValueError('Day already awarded or correction predecessor stale; no overwrite.')
    award=OvertimeDayAward(receipt_id=row.id,predecessor_id=row.predecessor_id,item_id=row.item_id,work_date=row.work_date,manual_hours=Decimal(p['manual_hours']),rate_divisor=p['rate_divisor'],source_digest=source,amount_unrounded=str(amount),confirmed_by=actor.id,confirmed_at=now())
    db.add(award);db.add(AuditLog(actor=actor.username,action='overtime_day_awarded',entity_type='overtime_day_award',entity_id=row.id,new_value=canonical(dict(proposal=p,source_digest=source,amount_unrounded=str(amount),monthly_posted=False)),reason=p['reason'] or 'Explicit same-day manual overtime review'))
    db.flush();return award


def current_awards(db,item_id):
    from sqlalchemy.orm import aliased
    successor=aliased(OvertimeDayAward)
    return db.scalars(select(OvertimeDayAward).where(OvertimeDayAward.item_id==item_id,
        ~select(successor.receipt_id).where(successor.predecessor_id==OvertimeDayAward.receipt_id).exists()).order_by(OvertimeDayAward.work_date)).all()

def _verified_awards(db,item_id):
    """Each current award with the exact value its own inputs give, after the source and integrity checks.

    Caller must hold payroll/source locks. The source digest is what proves the inputs are the ones the day was
    confirmed on, so a value recomputed here is the day's own value, not a second guess at it.
    """
    from app.payroll_math import money
    checked=[]
    for award in current_awards(db,item_id):
        row=db.get(OvertimeDayReviewReceipt,award.receipt_id,populate_existing=True)
        if row is None or receipt_hash(row)!=row.integrity_digest:raise ValueError('Stored daily review integrity mismatch.')
        p=json.loads(row.proposal_json)
        checked_award(db,row,p)
        item,run,extra,current,source=derive(db,p,editable=False)
        stored=Decimal(award.amount_unrounded)
        # A day confirmed before the exact value was kept stored the rounded figure instead. It is the same source
        # value, so it stays valid, and the month adds the value the day's inputs give rather than that rounded figure.
        if source!=award.source_digest or (current!=stored and money(current)!=stored):raise ValueError('Daily overtime source stale; review replacement required.')
        checked.append((award,current,source))
    return checked


def verified_day_totals(db,item_id):
    """No money rounding/policy choice here. Caller must hold payroll/source locks.

    Separates frozen financial-source verification from state transitions.
    Does not authorize postings, edits or payments.
    """
    hours=Decimal(0);amount=Decimal(0);parts=[]
    with localcontext() as ctx:
        ctx.prec=250
        for award,current,source in _verified_awards(db,item_id):
            hours+=award.manual_hours;amount+=current
            parts.append(dict(id=award.receipt_id,source=source,amount=award.amount_unrounded,hours=str(award.manual_hours)))
    return hours,amount,hash_value(dict(version='daily-aggregate-v1',awards=parts))


def verified_day_values(db,item_id):
    """The exact value of every current day, for the record a closed month is checked against later.

    Read once when the month is posted, so the frozen proof never has to read a live salary or attendance row again.
    """
    with localcontext() as ctx:
        ctx.prec=250
        return [dict(receipt=award.receipt_id,hours=str(award.manual_hours),amount=str(current))
                for award,current,source in _verified_awards(db,item_id)]


def stage_monthly_totals(db,item_id,*,rounding_contract):
    """Monthly integration helper. Explicit contract required.

    Caller holds current authority + lock_scope in one clean transaction. No
    default selects financial rounding policy. Actor-confirmed day awards are
    the only source; no monthly hand-entered hours or same-day double counting.
    """
    from app.payroll_math import money
    from app.payroll_workflow import recompute_payroll_item
    if rounding_contract!='existing-monthly-half-up':raise ValueError('Confirmed monthly rounding contract required.')
    item=db.get(PayrollItem,item_id,populate_existing=True)
    run=db.get(PayrollRun,item.payroll_run_id,populate_existing=True) if item else None
    if run is None or run.status not in {'draft','reopened'}:raise ValueError('Editable payroll required.')
    if db.scalar(select(PayrollPayment.id).where(PayrollPayment.payroll_item_id==item_id).limit(1)) is not None:raise ValueError('Paid payroll snapshot immutable.')
    for award in current_awards(db,item_id):
        if db.scalar(select(LeaveMonthClose.id).where(LeaveMonthClose.year==award.work_date.year,LeaveMonthClose.month==award.work_date.month)) is not None:raise ValueError('Closed leave month refuses daily award.')
    hours,amount,digest=verified_day_totals(db,item_id)
    # Numeric legacy summary is widened by migration, never round manual hours.
    if hours>Decimal('999999.999999'):raise ValueError('Monthly hours exceed exact storage capacity.')
    rounded=money(amount)
    if rounded>Decimal('9999999999.99'):raise ValueError('Monthly money exceeds storage capacity.')
    item.overtime_daily_digest=digest;item.overtime_daily_hours=str(hours)
    item.overtime_hours=hours;item.overtime_amount=rounded
    awards=current_awards(db,item_id)
    item.overtime_approved=bool(awards)
    if awards:
        last=max(awards,key=lambda a:a.confirmed_at)
        actor=db.get(AdminAccount,last.confirmed_by)
        item.overtime_approved_by=actor.username if actor else None
        item.overtime_approved_at=last.confirmed_at
    else:item.overtime_approved_by=None;item.overtime_approved_at=None
    recompute_payroll_item(item,run)
    # Re-running the figures must not leave a recorded decision naming an amount the line no longer holds.
    from app.payroll_workflow import _record_decision_amounts
    _record_decision_amounts(db, item, item.overtime_approved_by or "system")
    return item


def verify_monthly_snapshot(db,item):
    """Requires caller-held source/payroll locks; never mutates closed/pay data."""
    if item.overtime_daily_digest is None:
        if current_awards(db,item.id):raise ValueError('Daily awards not yet reviewed into monthly payroll.')
        if item.overtime_hours or item.overtime_amount or item.overtime_approved:raise ValueError('Monthly-only overtime requires daily review.')
        return
    hours,amount,digest=verified_day_totals(db,item.id)
    if digest!=item.overtime_daily_digest or hours!=Decimal(item.overtime_daily_hours):raise ValueError('Monthly daily overtime snapshot stale.')
    from app.payroll_math import money
    if item.overtime_hours!=hours or item.overtime_amount!=money(amount):raise ValueError('Monthly daily overtime amount mismatch.')


@bounded_workbook_operation
def monthly_lock_scope(db):
    """Global order before payroll row locks, shared with day confirmation.

    Existing endpoints enforce live role/session. This is serialization only,
    not a substitute for caller authorization or restore epoch validation.
    """
    if db.get_bind().dialect.name=='postgresql':
        from app.restore_lock import acquire_authenticated_read_lock
        acquire_authenticated_read_lock(db)
        lock_scope(db)


def item_has_payment(db,item_id):
    return db.scalar(select(PayrollPayment.id).where(PayrollPayment.payroll_item_id==item_id).limit(1)) is not None


def verify_frozen_monthly_snapshot(db,item):
    """Closed monthly proof, no mutable attendance/pay-source re-evaluation.

    Existing immutable day receipts + current append-only award heads must
    exactly reproduce the frozen aggregate. Never changes payable amounts.
    """
    if item.overtime_daily_digest is None:
        run=db.get(PayrollRun,item.payroll_run_id)
        if run.overtime_daily_required and not item_has_payment(db,item.id):verify_monthly_snapshot(db,item)
        return # Only historical frozen monthly snapshots may lack daily proof.
    parts=[];hours=Decimal(0);amount=Decimal(0)
    with localcontext() as ctx:
        ctx.prec=250
        for award in current_awards(db,item.id):
            row=db.get(OvertimeDayReviewReceipt,award.receipt_id,populate_existing=True)
            if row is None or receipt_hash(row)!=row.integrity_digest:raise ValueError('Frozen review integrity mismatch.')
            p=json.loads(row.proposal_json);checked_award(db,row,p)
            hours+=award.manual_hours;amount+=Decimal(award.amount_unrounded)
            parts.append(dict(id=award.receipt_id,source=award.source_digest,amount=award.amount_unrounded,hours=str(award.manual_hours)))
    digest=hash_value(dict(version='daily-aggregate-v1',awards=parts))
    from app.payroll_math import money
    if digest!=item.overtime_daily_digest or hours!=Decimal(item.overtime_daily_hours) or hours!=item.overtime_hours:raise ValueError('Frozen monthly overtime proof mismatch.')
    # A month that carries a day confirmed before the exact value was kept holds a rounded figure on that row, while the
    # month's figure was rounded once from the day values. The posting that carries the day values is marked with
    # DAILY_VALUES_PROOF, so the shape of the record decides which reading applies and nothing has to be inferred from
    # the figures agreeing with each other.
    from app.models import AuditLog
    postings=db.scalars(select(AuditLog).where(AuditLog.action=='overtime_daily_monthly_reviewed',
        AuditLog.entity_type=='payroll_item',AuditLog.entity_id==str(item.id)).order_by(AuditLog.id)).all()
    marked=[]
    for posting in postings:
        try:body=json.loads(posting.new_value)
        except (TypeError,ValueError):continue
        if isinstance(body,dict) and body.get('proof')==DAILY_VALUES_PROOF:marked.append((posting,body))
    if marked:
        # A month posted with the day values is proved from that record only. A later record that does not carry them is
        # an incomplete record of a modern month, never a reason to read the month the older way.
        posting,body=marked[-1]
        if postings[-1].id!=posting.id:raise ValueError('Frozen monthly overtime proof mismatch.')
        if (body.get('digest')!=item.overtime_daily_digest or body.get('amount')!=str(item.overtime_amount)
            or not isinstance(body.get('days'),list)
            or [d.get('receipt') for d in body['days']]!=[a.receipt_id for a in current_awards(db,item.id)]):
            raise ValueError('Frozen monthly overtime proof mismatch.')
        try:exact=sum((Decimal(d['amount']) for d in body['days']),Decimal(0))
        except (KeyError,TypeError,ArithmeticError) as exc:raise ValueError('Frozen monthly overtime proof mismatch.') from exc
        if money(exact)!=item.overtime_amount:raise ValueError('Frozen monthly overtime proof mismatch.')
        return
    if postings:
        # No posting carries the day values: the shape a month closed before they were recorded has. Then its own
        # posting states the sum of what its rows stored, and it has to agree with the rows and with the item.
        try:body=json.loads(postings[-1].new_value)
        except (TypeError,ValueError) as exc:raise ValueError('Frozen monthly overtime proof mismatch.') from exc
        if (not isinstance(body,dict) or body.get('amount')!=str(item.overtime_amount)
            or body.get('digest')!=item.overtime_daily_digest or money(amount)!=item.overtime_amount):
            raise ValueError('Frozen monthly overtime proof mismatch.')
        return
    # No posting at all: the month predates the recorded day values, and its figure is the sum of what its rows stored.
    if money(amount)==item.overtime_amount:return
    raise ValueError('Frozen monthly overtime proof mismatch.')


MONTHLY_OVERTIME_SNAPSHOT = 'payroll_monthly_overtime_snapshot'
# The posting that records the exact day values carries this marker, so a closed month can be told apart from one that
# was posted before those values were recorded without relying on the figure looking consistent.
DAILY_VALUES_PROOF = 'daily-values-v1'


class MonthlyOvertimeReasonRequired(ValueError):
    """Monthly overtime above the recorded attendance surplus, with no written reason."""


def _write_monthly_overtime_audit(db, *, actor, action, run, item, hours, surplus, reason=None):
    from app.models import AuditLog
    body = dict(version='monthly-overtime-comparison-v1', payroll_run_id=run.id, item_id=item.id,
                employee_id=item.employee_id, monthly_hours=str(hours), attendance_surplus_hours=str(surplus),
                period_start=run.period_start.isoformat(), period_end=run.period_end.isoformat())
    if reason is not None:
        body['reason'] = reason
    db.add(AuditLog(actor=actor, action=action, entity_type='payroll_item', entity_id=str(item.id),
                    new_value=json.dumps(body, sort_keys=True, separators=(',', ':')), reason=reason))


def month_attendance_surplus_hours(db, run, employee_id):
    """Recorded attendance surplus for one employee inside the run period, in hours.

    Summed day by day with the same listing the day review screen shows, so the monthly comparison, the overtime
    page and the day screen cannot disagree. A day whose evidence is incomplete contributes nothing: an unknown
    surplus must never be counted as zero, and it must never be counted as surplus either.
    """
    from app.overtime_day_source import month_surplus_days
    total = Decimal(0)
    for day in month_surplus_days(db, employee_id=employee_id,
                                  period_start=run.period_start, period_end=run.period_end):
        if day.evidence_issues or day.surplus_hours is None:
            continue
        total += day.surplus_hours
    return total


def previous_monthly_overtime_hours(db, run):
    """Monthly overtime hours as last recorded at an approval or closure of this run, by item id."""
    from app.models import AuditLog
    row = db.scalars(select(AuditLog).where(
        AuditLog.action == MONTHLY_OVERTIME_SNAPSHOT,
        AuditLog.entity_type == 'payroll_run',
        AuditLog.entity_id == str(run.id)).order_by(AuditLog.id.desc()).limit(1)).first()
    if row is None or not row.new_value:
        return {}
    try:
        body = json.loads(row.new_value)
    except ValueError:
        return {}
    items = body.get('items') if isinstance(body, dict) else None
    return items if isinstance(items, dict) else {}


def record_monthly_overtime_snapshot(db, run, items, actor):
    """Store the monthly overtime figures this approval or closure accepts, so a reopen can tell unchanged from new."""
    from app.models import AuditLog
    figures = {str(it.id): str(it.overtime_hours or 0) for it in items
               if it.overtime_daily_digest is None and not current_awards(db, it.id)}
    db.add(AuditLog(actor=actor, action=MONTHLY_OVERTIME_SNAPSHOT, entity_type='payroll_run',
                    entity_id=str(run.id), new_value=json.dumps(dict(version='monthly-overtime-snapshot-v1',
                    items=figures), sort_keys=True, separators=(',', ':')),
                    reason='Monthly overtime figures accepted with this approval or closure.'))


def check_monthly_overtime(db, run, items, *, actor, reason=None, context='approve'):
    """The monthly overtime rule of question 14 (8 Dec 2026 list, answered 'اعمل الصح' at 9:02).

    Unchanged since the last approval or closure: no day-by-day review. New or changed: compared with the recorded
    attendance surplus for the month. Inside it, the comparison is recorded and the line passes. Above it, a written
    reason is mandatory; without one the approval is refused and HR is told the two options.
    """
    previous = previous_monthly_overtime_hours(db, run)
    for item in items:
        if item.overtime_daily_digest is not None or current_awards(db, item.id):
            continue
        hours = Decimal(item.overtime_hours or 0)
        if not item.overtime_approved and hours == 0:
            continue
        was = previous.get(str(item.id))
        if was is not None and Decimal(str(was)) == hours:
            surplus = month_attendance_surplus_hours(db, run, item.employee_id)
            _write_monthly_overtime_audit(db, actor=actor, action='payroll_monthly_overtime_unchanged',
                                          run=run, item=item, hours=hours, surplus=surplus)
            continue
        surplus = month_attendance_surplus_hours(db, run, item.employee_id)
        if hours <= surplus:
            _write_monthly_overtime_audit(db, actor=actor, action='payroll_monthly_overtime_within_attendance',
                                          run=run, item=item, hours=hours, surplus=surplus)
            continue
        written = (reason or '').strip()
        if not written:
            if context == 'pay':
                # At payment there is no reason box and no day review screen in front of HR, so the message names
                # the two things that do exist.
                raise MonthlyOvertimeReasonRequired(
                    'افتح الشهر تاني وعدّل الساعات الشهرية أو سجّل سبب مكتوب، وبعدين ادفع.')
            raise MonthlyOvertimeReasonRequired(
                'ساعات الأوفرتايم الشهري أكبر من زيادة الحضور المسجلة للشهر. '
                'سجّل الساعات يوم بيوم من شاشة مراجعة الأيام، أو اكتب سببًا مكتوبًا للموافقة على الشهر.')
        _write_monthly_overtime_audit(db, actor=actor, action='payroll_monthly_overtime_reason_recorded',
                                      run=run, item=item, hours=hours, surplus=surplus, reason=written)
