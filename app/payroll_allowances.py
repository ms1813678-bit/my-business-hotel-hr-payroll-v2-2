"""Monthly allowance writes. Caller commits the transaction, never this module."""
import json
import re
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select, text

from app.allowance_catalog import KINDS
from app.models import AuditLog, PayrollItem, PayrollItemAllowance, PayrollRun
from app.overtime_day_award import authority, item_has_payment
from app.leave_preview_segments import effective_device_role
from app.config import settings
from app.department_workbook_guard import bounded_workbook_operation


class AllowanceError(ValueError):
    """A refusal that carries the code the page reports, so each failure shows its own sentence.

    One generic code for every failure told HR nothing about which field to fix (Main, 8 Dec 2026).
    """

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def parse_amount(value):
    if not isinstance(value, str) or re.fullmatch(r'[0-9]{1,10}(\.[0-9]{1,2})?', value) is None:
        raise AllowanceError('allowance_amount', 'أدخل مبلغ بدل صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.')
    return Decimal(value).quantize(Decimal('.01'))


@bounded_workbook_operation
def save_allowances(db, *, item_id, amounts, other_note, identity):
    if set(amounts) != set(KINDS):
        raise AllowanceError('allowance_list', 'قائمة البدلات غير مكتملة.')
    parsed = {kind: parse_amount(value) for kind, value in amounts.items()}
    if not isinstance(other_note, str) or len(other_note) > 200 or any(ord(c) < 32 for c in other_note):
        raise AllowanceError('allowance_note', 'اسم وسبب البدل الآخر غير صحيح.')
    note = other_note.strip()
    if parsed['other'] and not note:
        raise AllowanceError('allowance_other_name', 'اكتب اسم وسبب البدل الآخر.')
    if effective_device_role(settings) == 'secondary':
        raise AllowanceError('allowance_device', 'سجّل البدلات على الجهاز الرئيسي فقط.')
    actor = authority(db, identity)
    if actor.role not in ('system_admin', 'finance'):
        raise AllowanceError('allowance_role', 'تعديل البدلات متاح لمدير الموارد البشرية أو المدير المالي فقط.')
    # Existing approval/payment paths may not take row locks. A shared table
    # write lock serializes against their UPDATE/INSERT as well as this writer.
    # Only PostgreSQL has LOCK TABLE; SQLite writes are serialized already.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text('LOCK TABLE payroll_runs, payroll_items, payroll_payments, payroll_item_allowances IN SHARE ROW EXCLUSIVE MODE'))
    item = db.get(PayrollItem, item_id, populate_existing=True)
    if item is None:
        raise AllowanceError('allowance_missing', 'بند الراتب غير موجود.')
    run = db.get(PayrollRun, item.payroll_run_id, populate_existing=True)
    if run is None or run.status not in {'draft', 'reopened'} or item_has_payment(db, item.id):
        raise AllowanceError('allowance_locked', 'لا يمكن تعديل بدلات مسير معتمد أو مقفول أو له دفعة مسجلة.')
    # An allowance edit changes this month's net, and with it the amount this month carries into a later month. A
    # later month that already exists depends on that figure, so the edit is refused here instead of surfacing at
    # approval (Main, 8 Dec 2026).
    if Decimal(item.carried_out_amount or 0) > 0:
        later_month = db.execute(
            select(PayrollItem.id, PayrollRun.status, PayrollRun.period_start)
            .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
            .where(PayrollItem.employee_id == item.employee_id, PayrollRun.period_start > run.period_start)
            .order_by(PayrollRun.period_start)
            .limit(1)
        ).first()
        if later_month is not None:
            # The refusal used to say "edit the carry first", and no screen edits the carry: it is computed from this
            # month's net. Name the step that exists instead (Main, 10 Dec 2026). A draft later month can be cancelled,
            # which frees the edit; a committed one cannot, and then the truth is that the figure is already carried.
            later_status = later_month.status
            month_label = later_month.period_start.strftime('%Y-%m')
            if later_status in {'draft', 'reopened'}:
                raise AllowanceError(
                    'allowance_carry_draft',
                    'الشهر ده بيرحّل مبلغاً إلى شهر %s، وهو لسه مسودة. الغِ مسير الشهر اللاحق من صفحته '
                    '(سبب مكتوب، ومفيش دفعات)، وبعدها عدّل البدلات، وبعدها اعمل مسير الشهر اللاحق تاني.'
                    % month_label)
            raise AllowanceError(
                'allowance_carry_committed',
                'الشهر ده بيرحّل مبلغاً إلى شهر %s، والمسير اللاحق ده معتمد أو مقفول، فالمبلغ اترحّل خلاص '
                'ومش بيتعدّل من هنا. اعتمد الشهر زي ما هو.' % month_label)
    rows = {r.kind: r for r in db.scalars(select(PayrollItemAllowance).where(PayrollItemAllowance.payroll_item_id == item.id))}
    before = {k: {'amount': str(v.amount), 'note': v.note} for k, v in rows.items()}
    for kind in KINDS:
        row = rows.get(kind)
        if not parsed[kind]:
            if row is not None:
                db.delete(row)
            continue
        if row is None:
            row = PayrollItemAllowance(payroll_item_id=item.id, kind=kind, created_by=actor.username)
            db.add(row)
        row.amount = parsed[kind]
        row.note = note if kind == 'other' else ''
        row.updated_by = actor.username
    db.flush()
    db.expire(item, ['allowances'])
    from app.payroll_workflow import _record_decision_amounts, capture_reviewed_figures, recompute_payroll_item
    recompute_payroll_item(item, run)
    _record_decision_amounts(db, item, actor.username)
    after = {r.kind: {'amount': str(r.amount), 'note': r.note} for r in item.allowances}
    if before != after:
        db.add(AuditLog(actor=actor.username, action='payroll_allowances_updated', entity_type='payroll_item',
                        entity_id=str(item.id), old_value=json.dumps(before, sort_keys=True),
                        new_value=json.dumps(after, sort_keys=True), reason='Monthly allowance review.'))
    # The screen the clerk returns to shows these figures, so the approval compares against them (CI run 47962370448
    # on 1159463: the allowance path recorded nothing and every approval after an allowance edit was refused).
    capture_reviewed_figures(db, run)
    return item.payroll_run_id


def employees_without_this_month_allowances(db, run, items):
    """Names of employees who had allowances last month and none this month.

    Allowances are not carried automatically, so a month where they were simply not recorded looks exactly like a
    month where they are zero. The sheet and the run screen name those employees as a warning, not a refusal
    (Main, 8 Dec 2026).
    """
    from app.allowance_catalog import total as allowance_total
    previous_start = (run.period_start.replace(day=1) - timedelta(days=1)).replace(day=1)
    names = []
    for item in items:
        if allowance_total(item):
            continue
        previous = db.scalar(
            select(PayrollItem)
            .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
            .where(PayrollItem.employee_id == item.employee_id, PayrollRun.period_start == previous_start)
            .limit(1)
        )
        if previous is not None and allowance_total(previous):
            names.append(item.employee_name_snapshot or item.employee_code_snapshot)
    return names
