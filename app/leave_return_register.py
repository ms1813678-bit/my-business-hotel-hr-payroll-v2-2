"""Reviewed returned-day factual registration, never leave approval.

P means explicitly returned presence plus an already consumed same-comparison
attendance receipt. Leave without punches is valid. Days the department file
cannot register factually (blank/unknown code, presence without a readable
punch, leave with a same-day punch) no longer block registration: they are
listed as needs_review attendance rows with their comparison evidence (G2).
No LeaveRecord, balance debit or payroll effects are inferred.
"""
from datetime import date
from hashlib import sha256
import json
import re
from sqlalchemy import select,text,inspect
from app.department_workbook_guard import bounded_workbook_operation
from app.write_guards import leave_write_guard
from app.shift_day_store import read_saved_shift_days
from app.fingerprint_bounded_parse import parse_operational_fingerprint
from app.leave_transition_draft import canonical
from app.leave_register_review import RegisterEdit,prepare_register_edit
from app.department_mismatch_review import create_mismatch_review_record
from app.models import (LeaveRegisterConsumption,LeaveRegisterEntry,EmployeeServicePeriod,
    AttendanceEvidenceReviewReceipt,AttendanceEvidenceConsumption,AttendanceDailyRecord,
    AuditLog,LeaveMonthClose,LeaveMonthEarning)


def _hash(v):return sha256(canonical(v).encode()).hexdigest()



def _result_digest(db, ids):
    """Verify the recorded result, not mutable later source/period facts."""
    rows=db.scalars(select(LeaveRegisterEntry).where(LeaveRegisterEntry.id.in_(ids.values()))
        .order_by(LeaveRegisterEntry.id).execution_options(populate_existing=True)).all()
    if len(rows)!=len(ids) or {r.work_date.isoformat():r.id for r in rows}!=ids:
        raise ValueError('Recorded register result is missing or has changed dates.')
    return _hash([{c.key:(getattr(r,c.key).isoformat() if hasattr(getattr(r,c.key),'isoformat') else getattr(r,c.key)) for c in inspect(LeaveRegisterEntry).columns} for r in rows])


from app.fingerprint_unresolved import UnresolvedFingerprintEvidence


def _derive(db,comparison_id,employee_id,identity):
    if db.get_bind().dialect.name != 'postgresql':
        raise ValueError('Reviewed return registration requires migrated PostgreSQL.')
    if (not isinstance(comparison_id,str) or re.fullmatch('[0-9a-f]{64}',comparison_id) is None
            or type(employee_id) is not int or not 1<=employee_id<=2147483647):
        raise ValueError('Exact comparison and employee required.')
    leave_write_guard(db,**identity)
    # Match strongest attendance consume locks before its source readers.
    db.execute(text('LOCK TABLE attendance_daily_records,attendance_months,leave_month_close,payroll_runs,attendance_evidence_occurrence_claims,employee_service_periods,leave_register_entries,leave_register_consumptions IN SHARE ROW EXCLUSIVE MODE'))
    source=read_saved_shift_days(db,comparison_id=comparison_id,employee_id=employee_id,**identity)
    from app.attendance_evidence_review import _record_digest, consume_evidence_review
    from app.leave_register_auto import AUTO_REGISTER_NOTE, auto_approved_record
    from app.models import DepartmentFingerprintPreparation
    from app.models import PayrollRun
    saved_comparison=db.get(DepartmentFingerprintPreparation,comparison_id,populate_existing=True)
    aliases={a:i for a,_normalized,i in json.loads(saved_comparison.review_json)['alias_bindings']}
    raw=parse_operational_fingerprint(source.fingerprint_bytes,filename=source.filename_hint,verified_aliases=aliases)
    unbound={v.get('raw_employee_code') for v in raw.occurrences if v['employee_id'] is None}
    unreadable={i.get('reason') for i in raw.issues if i.get('reason')!='duplicate_punch'}
    if unbound or unreadable:
        # The month stays blocked; the refusal now names the numbers and says which reason applies (11 Dec 2026).
        raise UnresolvedFingerprintEvidence(unbound, unreadable)
    days={date.fromisoformat(r['date']):r for r in source.days}
    first=min(days).replace(day=1)
    from calendar import monthrange
    last=date(first.year,first.month,monthrange(first.year,first.month)[1])
    if db.scalar(select(PayrollRun.id).where(PayrollRun.period_start<=last,PayrollRun.period_end>=first,PayrollRun.status.in_(('approved','closed')))):
        raise ValueError('Approved/closed payroll blocks registration.')
    if db.scalar(select(LeaveMonthClose.id).where(LeaveMonthClose.year==first.year,LeaveMonthClose.month==first.month)):
        raise ValueError('Closed leave month cannot be changed by return registration.')
    # A posted month already turned this register into a receipt; adding days afterwards would leave the receipt
    # describing a register that no longer matches it, so the month must go through reviewed correction (M19).
    if db.scalar(select(LeaveMonthEarning.id).where(LeaveMonthEarning.employee_id==employee_id,
            LeaveMonthEarning.month_start==first)):
        raise ValueError('Monthly source already posted; reviewed correction required.')
    periods=db.scalars(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id==employee_id).execution_options(populate_existing=True)).all()
    employed=[]
    from datetime import timedelta
    for n in range(last.day):
        d=first+timedelta(days=n)
        coverage=sum(p.start_date<=d and (p.end_date is None or p.end_date>=d) for p in periods)
        if coverage>1:raise ValueError('Overlapping service requires review.')
        if coverage:employed.append(d)
    if not employed:raise ValueError('Recorded service required.')
    proposals=[];attendance=[]
    for d in employed:
        saved=days.get(d)
        code=saved['code'] if saved else None
        sheet=saved['sheet'] if saved else ''
        cell=saved['cell'] if saved else ''
        day_punches=sorted(v['punch_at'].isoformat() for v in raw.occurrences
            if v['employee_id']==employee_id and v['punch_at'].date()==d)
        if code not in {'P','A','H','W','S','U'}:
            # Blank/unknown department day: list for attendance review, never guess.
            proposals.append(dict(employee_id=employee_id,date=d.isoformat(),code=None,sheet=sheet,cell=cell,
                disposition='review',kind='unknown_department_day',punches=day_punches))
            continue
        if code=='P':
            approved=auto_approved_record(db,employee_id=employee_id,work_date=d,period_start=first,period_end=last)
            if approved is not None:
                # The month review already approved this day by matching the three sources: the register attaches that
                # approval and needs no receipt, and its line says where the approval came from (11 Dec 2026).
                # A day with no verdict, or a verdict of review or manual, falls through to the receipt requirement
                # exactly as it was.
                attendance.append((d.isoformat(),None,approved.id,_record_digest(approved)))
                proposals.append({'employee_id':employee_id,'date':d.isoformat(),'code':'','sheet':sheet,'cell':cell,
                    'disposition':'register','auto_matched':True,'note':AUTO_REGISTER_NOTE})
                continue
            if not day_punches:
                proposals.append(dict(employee_id=employee_id,date=d.isoformat(),code='P',sheet=sheet,cell=cell,
                    disposition='review',kind='presence_without_punch',punches=[]))
                continue
            receipts=db.scalars(select(AttendanceEvidenceReviewReceipt).join(AttendanceEvidenceConsumption,AttendanceEvidenceConsumption.receipt_id==AttendanceEvidenceReviewReceipt.id).where(
                AttendanceEvidenceReviewReceipt.comparison_id==comparison_id,AttendanceEvidenceReviewReceipt.employee_id==employee_id,
                AttendanceEvidenceReviewReceipt.work_date==d)).all()
            if len(receipts)!=1:raise ValueError('P requires one already consumed same-source attendance receipt.')
            record=consume_evidence_review(db,receipt_id=receipts[0].id,confirmed_request_digest=receipts[0].request_digest,**identity)
            attendance.append((d.isoformat(),receipts[0].id,record.id,_record_digest(record)))
            code=''
        elif day_punches:
            # Leave/absence with calendar punches: list for review, never infer.
            proposals.append(dict(employee_id=employee_id,date=d.isoformat(),code=code,sheet=sheet,cell=cell,
                disposition='review',kind='leave_with_punch',punches=day_punches))
            continue
        edit=RegisterEdit(employee_id,d,code,None,None,'reviewed-return',first,last)
        review=prepare_register_edit(db,edit)
        if review.issues:raise ValueError('Register source blocked: '+','.join(review.issues))
        existing=db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id==employee_id,LeaveRegisterEntry.work_date==d).execution_options(populate_existing=True))
        if existing is not None:raise ValueError('Existing register day is not overwritten or adopted.')
        proposals.append(dict(employee_id=employee_id,date=d.isoformat(),code=code,sheet=sheet,cell=cell,disposition='register'))
    from app.models import DepartmentWorkbookPreparation,DepartmentWorkbookExport,DepartmentPreparationContract
    from app.department_contract import decode_selection
    from app.department_preparation_workflow import _confirmed_department_projection
    returned=db.get(DepartmentWorkbookPreparation,saved_comparison.return_id,populate_existing=True)
    exported=db.get(DepartmentWorkbookExport,returned.export_id,populate_existing=True)
    db.execute(text('LOCK TABLE department_preparation_contracts,leave_opening_selections,leave_manual_opening_groups,leave_historical_evidence_preparations,leave_policy_versions IN SHARE MODE'))
    contract=db.get(DepartmentPreparationContract,exported.id,populate_existing=True)
    if contract is None or sha256(contract.selection_json.encode()).hexdigest()!=contract.selection_sha256:
        raise ValueError('Current confirmed source contract required.')
    projection,_department=_confirmed_department_projection(db,**decode_selection(contract.selection_json),**identity)
    if projection.source_digest!=exported.source_digest:
        raise ValueError('Current export source changed before registration.')
    # Source preview is fresh; exact replay uses the separately verified result receipt.
    digest=_hash(dict(current_projection=projection.source_digest,source=source.source_digest,days=proposals,attendance=attendance,
        service=sorted((p.id,p.start_date.isoformat(),p.end_date.isoformat() if p.end_date else None) for p in periods)))
    return proposals,digest


@bounded_workbook_operation
def preview_return_register(db,*,comparison_id,employee_id,**identity):
    if db.new or db.dirty or db.deleted:raise ValueError('Clean transaction required.')
    return _derive(db,comparison_id,employee_id,identity)


@bounded_workbook_operation
def consume_return_register(db,*,operation_id,comparison_id,employee_id,reviewed_digest,human_confirmed,reason,**identity):
    if db.get_bind().dialect.name != 'postgresql':
        raise ValueError('Reviewed return registration requires migrated PostgreSQL.')
    if db.new or db.dirty or db.deleted:raise ValueError('Clean transaction required.')
    if (not isinstance(comparison_id,str) or re.fullmatch('[0-9a-f]{64}',comparison_id) is None
            or type(employee_id) is not int or not 1<=employee_id<=2147483647):
        raise ValueError('Exact comparison and employee required.')
    if (not isinstance(operation_id,str) or re.fullmatch('[0-9a-f]{64}',operation_id) is None
            or human_confirmed is not True or not isinstance(reason,str) or not reason.strip() or len(reason)>1000):
        raise ValueError('Explicit operation, human confirmation and reason required.')
    if not isinstance(reviewed_digest,str) or re.fullmatch('[0-9a-f]{64}',reviewed_digest) is None:
        raise ValueError('Exact reviewed source digest required.')
    actor=leave_write_guard(db,**identity)
    db.execute(text('LOCK TABLE attendance_daily_records,attendance_months,leave_month_close,payroll_runs,attendance_evidence_occurrence_claims,employee_service_periods,leave_register_entries,leave_register_consumptions IN SHARE ROW EXCLUSIVE MODE'))
    old=db.get(LeaveRegisterConsumption,operation_id,populate_existing=True)
    if old:
        if (old.comparison_id,old.employee_id,old.actor_id,old.session_id,old.session_version,old.restore_epoch)!=(comparison_id,employee_id,actor.id,identity['session_id'],identity['session_version'],identity['expected_epoch']):
            raise ValueError('Stored operation scope/authority changed.')
        def unique_pairs(pairs):
            result={}
            for key,value in pairs:
                if key in result:raise ValueError('Duplicate receipt key.')
                result[key]=value
            return result
        if not isinstance(old.result_json,str) or len(old.result_json.encode())>20000:
            raise ValueError('Bounded receipt required.')
        stored=json.loads(old.result_json,object_pairs_hook=unique_pairs)
        if type(stored) is not dict or type(stored.get('version')) is not int or stored['version'] not in (1,2):
            raise ValueError('Malformed registration receipt.')
        def valid_ids(ids,minimum):
            return (type(ids) is dict and minimum<=len(ids)<=31
                and all(isinstance(d,str) and re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}',d) is not None
                    and type(i) is int and i>=1 for d,i in ids.items())
                and len(set(ids.values()))==len(ids))
        if stored['version']==1:
            if (set(stored)!={'reason','ids','post_digest','days','version'}
                    or type(stored['days']) is not list or not 1<=len(stored['days'])<=31
                    or not isinstance(stored['reason'],str)
                    or not valid_ids(stored['ids'],1)
                    or not isinstance(stored['post_digest'],str)
                    or re.fullmatch('[0-9a-f]{64}',stored['post_digest']) is None):
                raise ValueError('Malformed registration receipt.')
            expected_audit=canonical(dict(days=stored['days'],ids=stored['ids'],source_digest=old.source_digest))
        else:
            def valid_attendance(attendance):
                return (type(attendance) is dict and len(attendance)<=31
                    and all(isinstance(d,str) and re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}',d) is not None
                        and type(v) is dict and set(v)=={'id','disposition','digest'}
                        and type(v['id']) is int and v['id']>=1
                        and v['disposition'] in ('created','existing')
                        and isinstance(v['digest'],str) and re.fullmatch('[0-9a-f]{64}',v['digest']) is not None
                        for d,v in attendance.items()))
            if (set(stored)!={'reason','ids','post_digest','days','version','attendance','attendance_digest'}
                    or type(stored['days']) is not list or not 1<=len(stored['days'])<=31
                    or not isinstance(stored['reason'],str)
                    or not valid_ids(stored['ids'],0)
                    or not valid_attendance(stored['attendance'])
                    or (not stored['ids'] and not stored['attendance'])
                    or not isinstance(stored['post_digest'],str)
                    or re.fullmatch('[0-9a-f]{64}',stored['post_digest']) is None
                    or not isinstance(stored['attendance_digest'],str)
                    or re.fullmatch('[0-9a-f]{64}',stored['attendance_digest']) is None):
                raise ValueError('Malformed registration receipt.')
            from app.attendance_evidence_review import _record_digest
            for d,v in stored['attendance'].items():
                record=db.get(AttendanceDailyRecord,v['id'],populate_existing=True)
                if (record is None or record.employee_id!=employee_id
                        or record.work_date.isoformat()!=d or _record_digest(record)!=v['digest']):
                    raise ValueError('Reviewed receipt/result changed.')
            if _hash([stored['attendance'][d] for d in sorted(stored['attendance'])])!=stored['attendance_digest']:
                raise ValueError('Reviewed receipt/result changed.')
            expected_audit=canonical(dict(days=stored['days'],ids=stored['ids'],
                attendance={d:v['id'] for d,v in stored['attendance'].items()},source_digest=old.source_digest))
        if stored['reason']!=reason.strip():raise ValueError('Stored operation reason changed.')
        if reviewed_digest!=old.source_digest or _result_digest(db,stored['ids'])!=stored['post_digest']:
            raise ValueError('Reviewed receipt/result changed.')
        audits=db.scalars(select(AuditLog).where(AuditLog.action=='reviewed_return_registered',
            AuditLog.entity_type=='leave_register_consumption',AuditLog.entity_id==old.id)).all()
        if (len(audits)!=1 or audits[0].actor!=actor.username or audits[0].reason!=stored['reason']
                or audits[0].new_value!=expected_audit):
            raise ValueError('Registration receipt audit is unverified.')
        return old
    elif db.scalar(select(LeaveRegisterConsumption.id).where(LeaveRegisterConsumption.comparison_id==comparison_id,LeaveRegisterConsumption.employee_id==employee_id)):
        raise ValueError('Comparison employee already consumed.')
    proposals,digest=_derive(db,comparison_id,employee_id,identity)
    if digest!=reviewed_digest:raise ValueError('Reviewed source/result changed.')
    from app.attendance_evidence_review import _record_digest
    with db.begin_nested():
        ids={}
        for p in proposals:
            if p['disposition']!='register':continue
            row=LeaveRegisterEntry(employee_id=employee_id,work_date=date.fromisoformat(p['date']),code=p['code'],
                certificate_attached=None,notes=p.get('note'),source='reviewed-return',recorded_by=actor.username,revision=1)
            db.add(row);db.flush();ids[p['date']]=row.id
        # Mismatch days land on the attendance review list; existing rows are
        # referenced, never modified.
        listed={}
        for p in proposals:
            if p['disposition']!='review':continue
            record,created=create_mismatch_review_record(db,employee_id=employee_id,
                work_date=date.fromisoformat(p['date']),comparison_id=comparison_id,kind=p['kind'],
                code=p['code'],sheet=p['sheet'],cell=p['cell'],punches=p['punches'],
                actor=actor.username,reason=reason.strip())
            listed[p['date']]=dict(id=record.id,disposition='created' if created else 'existing',
                digest=_record_digest(record))
        # Bind actual stored results after all register writes.
        post_digest=_result_digest(db,ids)
        row=LeaveRegisterConsumption(id=operation_id,comparison_id=comparison_id,employee_id=employee_id,
            actor_id=actor.id,session_id=identity['session_id'],session_version=identity['session_version'],restore_epoch=identity['expected_epoch'],
            source_digest=digest,result_json=canonical(dict(version=2,days=proposals,ids=ids,attendance=listed,
                post_digest=post_digest,attendance_digest=_hash([listed[d] for d in sorted(listed)]),reason=reason.strip())))
        db.add(row)
        db.add(AuditLog(actor=actor.username,action='reviewed_return_registered',entity_type='leave_register_consumption',
            entity_id=row.id,new_value=canonical(dict(days=proposals,ids=ids,
                attendance={d:v['id'] for d,v in listed.items()},source_digest=digest)),reason=reason.strip()))
        db.flush()
    return row
