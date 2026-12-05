"""Advance limits, append-only changes and immutable request snapshots."""
import re
from decimal import Decimal

from sqlalchemy import select, text

from app.config import settings
from app.department_workbook_guard import bounded_workbook_operation
from app.leave_preview_segments import effective_device_role
from app.models import AdvancePolicyChange, AuditLog
from app.overtime_day_award import authority

DEFAULT_ORDINARY = Decimal('25.00')
# Mo, 5 Dec 2026 through Main: the exception ceiling is 100% of basic, so the default policy follows it.
DEFAULT_EXCEPTIONAL = Decimal('100.00')
POLICY_LOCK = 72727272901149


def lock_policy(db, *, write=False):
    if db.get_bind().dialect.name == 'postgresql':
        name = 'pg_advisory_xact_lock' if write else 'pg_advisory_xact_lock_shared'
        db.execute(text('SELECT ' + name + '(:key)'), {'key': POLICY_LOCK})


def current_policy(db):
    row = db.scalar(select(AdvancePolicyChange).order_by(AdvancePolicyChange.id.desc()).limit(1))
    if row is None:
        return DEFAULT_ORDINARY, DEFAULT_EXCEPTIONAL, None
    return Decimal(row.ordinary_percent), Decimal(row.exceptional_percent), row.id


def request_rates(request):
    # New unsaved objects in legacy callers retain the historical default.
    ordinary = getattr(request, 'ordinary_percent_snapshot', None)
    exceptional = getattr(request, 'exceptional_percent_snapshot', None)
    return (Decimal(ordinary if ordinary is not None else DEFAULT_ORDINARY) / 100,
            Decimal(exceptional if exceptional is not None else DEFAULT_EXCEPTIONAL) / 100)


def parse_percent(value):
    if not isinstance(value, str) or re.fullmatch(r'[0-9]{1,3}(\.[0-9]{1,2})?', value) is None:
        raise ValueError('أدخل نسبة صحيحة بمنزلتين عشريتين كحد أقصى.')
    number = Decimal(value).quantize(Decimal('.01'))
    if not 0 < number <= 100:
        raise ValueError('النسبة يجب أن تكون أكبر من صفر ولا تزيد عن 100.')
    return number


@bounded_workbook_operation
def change_policy(db, *, ordinary, exceptional, reason, expected_id, identity):
    ordinary, exceptional = parse_percent(ordinary), parse_percent(exceptional)
    if ordinary > exceptional:
        raise ValueError('الحد الاستثنائي لا يمكن أن يقل عن النسبة العادية.')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500 or any(ord(c) < 32 for c in reason):
        raise ValueError('اكتب سبب التغيير، بحد أقصى 500 حرف.')
    if effective_device_role(settings) == 'secondary':
        raise ValueError('غيّر نسب السلف على الجهاز الرئيسي فقط.')
    actor = authority(db, identity)
    lock_policy(db, write=True)
    old_ordinary, old_exceptional, old_id = current_policy(db)
    if old_id != expected_id:
        raise ValueError('تغيرت الإعدادات. افتح الصفحة من جديد قبل الحفظ.')
    if (ordinary, exceptional) == (old_ordinary, old_exceptional):
        return old_id
    row = AdvancePolicyChange(ordinary_percent=ordinary, exceptional_percent=exceptional,
        previous_ordinary=old_ordinary, previous_exceptional=old_exceptional,
        changed_by=actor.username, reason=reason.strip())
    db.add(row); db.flush()
    db.add(AuditLog(actor=actor.username, action='advance_policy_changed', entity_type='advance_policy',
        entity_id=str(row.id), old_value=f'{old_ordinary}/{old_exceptional}',
        new_value=f'{ordinary}/{exceptional}', reason=reason.strip()))
    return row.id
