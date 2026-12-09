"""Returned-file mismatch days feed the attendance review list (G2).

Blank/unknown returned days, presence without a readable punch and leave with
same-day punches no longer block return registration: the clean days register
and the mismatch days land as needs_review attendance rows carrying the
department-comparison evidence. Register facts are never inferred from them.
"""
from datetime import date, datetime
from decimal import Decimal
import json

import pytest
from sqlalchemy import func, select

from app.attendance_workflow import approve_attendance_month
from app.department_mismatch_review import MISMATCH_NOTE_SOURCE
from app.leave_return_register import preview_return_register, consume_return_register
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, Employee,
    LeaveBalanceTransaction, LeaveRegisterConsumption, LeaveRegisterEntry)
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_return_register import invocation, unsupported_boundary
from tests.test_return_register_cycle import setup_return_chain


def _review_rows(db, employee_id):
    return db.scalars(select(AttendanceDailyRecord)
        .where(AttendanceDailyRecord.employee_id == employee_id)
        .order_by(AttendanceDailyRecord.work_date)).all()


def test_unknown_returned_day_lists_review_row_without_register_entry(history_context):
    ctx = setup_return_chain(history_context, returned_code=None, punches=False, consume_attendance=False)
    if unsupported_boundary(ctx): return
    db = ctx['db']; e = ctx['employee']
    before = db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    proposals, digest = preview_return_register(db, comparison_id=ctx['compared'].id, employee_id=e.id, **ctx['auth'])
    assert len(proposals) == 1
    assert proposals[0]['disposition'] == 'review' and proposals[0]['kind'] == 'unknown_department_day'
    assert proposals[0]['code'] is None and proposals[0]['punches'] == []
    receipt = consume_return_register(db, **invocation(ctx, digest))
    stored = json.loads(receipt.result_json)
    assert stored['version'] == 2 and stored['ids'] == {}
    assert list(stored['attendance']) == ['2026-05-31']
    assert stored['attendance']['2026-05-31']['disposition'] == 'created'
    assert db.scalar(select(func.count()).select_from(LeaveRegisterEntry)) == 0
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before
    rows = _review_rows(db, e.id)
    assert len(rows) == 1
    row = rows[0]
    assert row.status == 'needs_review' and row.work_date == date(2026, 5, 31)
    assert row.program_import_batch_id is None and row.fingerprint_import_batch_id is None
    assert row.first_clock_in is None and row.last_clock_out is None
    assert row.approved_clock_in is None and row.approved_clock_out is None
    assert row.manual_clock_in is None and row.manual_clock_out is None
    assert row.worked_minutes is None
    notes = json.loads(row.review_notes)
    assert notes['source'] == MISMATCH_NOTE_SOURCE and notes['kind'] == 'unknown_department_day'
    assert notes['comparison_id'] == ctx['compared'].id and notes['code'] is None
    # Exact replay returns the stored receipt and never duplicates the review row.
    assert consume_return_register(db, **invocation(ctx, digest)).id == receipt.id
    assert len(_review_rows(db, e.id)) == 1
    with pytest.raises(ValueError, match='already consumed'):
        consume_return_register(db, **{**invocation(ctx, digest), 'operation_id': 'b' * 64})


def test_presence_without_punch_is_automatic_absence_and_stays_listed(history_context):
    """Owner's rule (relayed by Main 9 Dec 2026): a due working day with no punch is absence automatically, and it
    stays on the review list so HR sees the deduction instead of meeting it in a payslip."""
    ctx = setup_return_chain(history_context, returned_code='P', punches=False, consume_attendance=False)
    if unsupported_boundary(ctx): return
    db = ctx['db']; e = ctx['employee']
    proposals, digest = preview_return_register(db, comparison_id=ctx['compared'].id, employee_id=e.id, **ctx['auth'])
    auto = [p for p in proposals if p.get('kind') == 'automatic_absence_no_punch']
    assert len(auto) == 1 and auto[0]['code'] == 'U' and auto[0]['disposition'] == 'register'
    consume_return_register(db, **invocation(ctx, digest))
    entry = db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id == e.id))
    assert entry is not None and entry.code == 'U'
    row = _review_rows(db, e.id)[0]
    notes = json.loads(row.review_notes)
    assert notes['source'] == MISMATCH_NOTE_SOURCE and notes['kind'] == 'automatic_absence_no_punch'
    assert notes['code'] == 'U'


def test_leave_with_punch_lists_review_row_with_punch_evidence(history_context):
    ctx = setup_return_chain(history_context, returned_code='A', punches=True, consume_attendance=False)
    if unsupported_boundary(ctx): return
    db = ctx['db']; e = ctx['employee']
    proposals, digest = preview_return_register(db, comparison_id=ctx['compared'].id, employee_id=e.id, **ctx['auth'])
    assert [p['disposition'] for p in proposals] == ['review']
    assert proposals[0]['kind'] == 'leave_with_punch'
    assert proposals[0]['punches'] == ['2026-05-31T08:00:00', '2026-05-31T08:00:00', '2026-05-31T16:00:00']
    consume_return_register(db, **invocation(ctx, digest))
    assert db.scalar(select(func.count()).select_from(LeaveRegisterEntry)) == 0
    notes = json.loads(_review_rows(db, e.id)[0].review_notes)
    assert notes['kind'] == 'leave_with_punch' and notes['code'] == 'A'
    assert notes['punches'] == ['2026-05-31T08:00:00', '2026-05-31T08:00:00', '2026-05-31T16:00:00']


def test_matched_presence_without_review_still_refuses(history_context):
    """P with calendar punches still requires the consumed same-source receipt (awaits G1)."""
    ctx = setup_return_chain(history_context, returned_code='P', punches=True, consume_attendance=False)
    if unsupported_boundary(ctx): return
    with pytest.raises(ValueError, match='attendance receipt'):
        preview_return_register(ctx['db'], comparison_id=ctx['compared'].id,
            employee_id=ctx['employee'].id, **ctx['auth'])
    assert ctx['db'].scalar(select(func.count()).select_from(LeaveRegisterConsumption)) == 0


def test_mixed_month_registers_clean_days_and_lists_mismatches(history_context):
    ctx = setup_return_chain(history_context, multi=True, returned_code='P', second_code=None)
    if unsupported_boundary(ctx): return
    db = ctx['db']; e = ctx['employee']
    proposals, digest = preview_return_register(db, comparison_id=ctx['compared'].id, employee_id=e.id, **ctx['auth'])
    assert [(p['date'], p['disposition']) for p in proposals] == [
        ('2026-05-30', 'register'), ('2026-05-31', 'review')]
    receipt = consume_return_register(db, **invocation(ctx, digest))
    stored = json.loads(receipt.result_json)
    assert list(stored['ids']) == ['2026-05-30'] and list(stored['attendance']) == ['2026-05-31']
    entry = db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id == e.id))
    assert entry.work_date == date(2026, 5, 30) and entry.code == ''
    # Day 5-30's matched evidence-review row plus the new 5-31 mismatch row.
    rows = _review_rows(db, e.id)
    assert [r.work_date for r in rows] == [date(2026, 5, 30), date(2026, 5, 31)]
    mismatch = rows[1]
    assert json.loads(mismatch.review_notes)['kind'] == 'unknown_department_day'
    assert consume_return_register(db, **invocation(ctx, digest)).id == receipt.id
    assert db.scalar(select(func.count()).select_from(LeaveRegisterEntry)) == 1
    assert len(_review_rows(db, e.id)) == 2


def test_existing_attendance_row_is_referenced_never_modified(history_context):
    ctx = setup_return_chain(history_context, returned_code=None, punches=False, consume_attendance=False)
    if unsupported_boundary(ctx): return
    db = ctx['db']; e = ctx['employee']
    existing = AttendanceDailyRecord(employee_id=e.id, work_date=date(2026, 5, 31),
        status='needs_review', manual_entered_by='hr-admin',
        manual_entered_at=datetime(2026, 5, 31, 9), manual_entry_reason='earlier evidence')
    db.add(existing); db.flush()
    _, digest = preview_return_register(db, comparison_id=ctx['compared'].id, employee_id=e.id, **ctx['auth'])
    receipt = consume_return_register(db, **invocation(ctx, digest))
    stored = json.loads(receipt.result_json)
    assert stored['attendance']['2026-05-31']['disposition'] == 'existing'
    assert stored['attendance']['2026-05-31']['id'] == existing.id
    db.expire_all()
    row = db.get(AttendanceDailyRecord, existing.id)
    assert row.manual_entry_reason == 'earlier evidence' and row.review_notes is None
    assert len(_review_rows(db, e.id)) == 1


def _department_id(db, fact):
    return db.get(Employee, fact.employee_id).department_id


def _month_with_mismatch_row(db, actor, department_id):
    work_date = date(2026, 5, 1)
    employees = []
    for index in range(2):
        employee = Employee(code=f'MISM-{index}', full_name=f'Mismatch {index}',
            department_id=department_id, position='Test',
            hire_date=date(2024, 1, 1), status='active',
            basic_salary=Decimal('5000'), daily_hours=Decimal('8'))
        db.add(employee); employees.append(employee)
    program = AttendanceImportBatch(source_type='program_report', period_start=work_date, period_end=work_date,
        original_filename='p.xlsx', file_sha256='3' * 64, uploaded_by=actor, status='parsed')
    fingerprint = AttendanceImportBatch(source_type='fingerprint', period_start=work_date, period_end=work_date,
        original_filename='f.xlsx', file_sha256='4' * 64, uploaded_by=actor, status='parsed')
    db.add_all([program, fingerprint]); db.flush()
    month = AttendanceMonth(period_start=work_date, period_end=work_date,
        program_import_batch_id=program.id, fingerprint_import_batch_id=fingerprint.id,
        status='under_review', created_by=actor)
    db.add(month)
    db.add(AttendanceDailyRecord(employee_id=employees[0].id, work_date=work_date, status='approved',
        program_import_batch_id=program.id, fingerprint_import_batch_id=fingerprint.id,
        approved_by=actor, approved_at=datetime(2026, 5, 2)))
    pending = AttendanceDailyRecord(employee_id=employees[1].id, work_date=work_date, status='needs_review',
        review_notes=json.dumps({'source': MISMATCH_NOTE_SOURCE, 'kind': 'leave_with_punch',
            'comparison_id': 'c' * 64, 'code': 'A', 'sheet': 's', 'cell': 'A1', 'punches': []}))
    db.add(pending); db.flush()
    return month, pending


def test_month_approval_refuses_pending_department_mismatch_row(history_context):
    db, actor, auth, fact = history_context
    month, pending = _month_with_mismatch_row(db, actor.username, _department_id(db, fact))
    with pytest.raises(ValueError, match='attendance_month_has_unapproved_daily_records'):
        approve_attendance_month(db, month_id=month.id, actor=actor.username,
            reason='Reviewed the month', coverage_confirmed=True)
    assert month.status == 'under_review'
    pending.status = 'approved'
    pending.approved_by = actor.username; pending.approved_at = datetime(2026, 5, 2)
    db.flush()
    approved = approve_attendance_month(db, month_id=month.id, actor=actor.username,
        reason='Reviewed the month', coverage_confirmed=True)
    assert approved.status == 'approved'


def test_month_approval_passes_with_rejected_mismatch_row(history_context):
    """A manager-rejected mismatch row is resolved and never blocks the month (decision e)."""
    db, actor, auth, fact = history_context
    month, pending = _month_with_mismatch_row(db, actor.username, _department_id(db, fact))
    pending.status = 'rejected'
    db.flush()
    approved = approve_attendance_month(db, month_id=month.id, actor=actor.username,
        reason='Reviewed the month', coverage_confirmed=True)
    assert approved.status == 'approved'


def test_month_approval_ignores_other_pending_kinds_already_covered_elsewhere(history_context):
    """A pending row without the mismatch marker is not this guard's business."""
    db, actor, auth, fact = history_context
    month, pending = _month_with_mismatch_row(db, actor.username, _department_id(db, fact))
    pending.review_notes = json.dumps({'source': 'other_flow', 'note': 'unrelated'})
    db.flush()
    approved = approve_attendance_month(db, month_id=month.id, actor=actor.username,
        reason='Reviewed the month', coverage_confirmed=True)
    assert approved.status == 'approved'
