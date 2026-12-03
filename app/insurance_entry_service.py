"""Record an HR insurance-years entry (whole years, date entered, birth date) with an append-only history row.

Owner decision 30 Nov 2026: a correction applies from the first month with no earning receipt; typed years count from
day 1 of that month. Only the main laptop writes; system_admin and assistant_manager may write, finance reads."""
import json
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select, text

from app.dependencies import ROLE_ASSISTANT, ROLE_FINANCE, ROLE_SYSTEM_ADMIN
from app.leave_preview_segments import effective_device_role
from app.models import AuditLog, Employee, EmployeeInsuranceEntry, LeaveMonthEarning

WRITER_ROLES = (ROLE_SYSTEM_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)


class InsuranceEntryRefused(ValueError):
    """The entry was refused; the message is safe to show (Arabic)."""


def _today():
    from app.leave_month_earning import CAIRO_TZ
    return datetime.now(CAIRO_TZ).date()


def _add_month(m: date) -> date:
    return date(m.year + (m.month == 12), m.month % 12 + 1, 1)


def _opening_month(db, employee):
    """First month of the employee's current confirmed opening baseline (the month earning starts from), or None."""
    from app.leave_manual_opening_groups import _read_verified_manual_group
    from app.leave_opening_source import _current
    from app.restore_lock import read_restore_epoch
    epoch = read_restore_epoch(db)
    selection = _current(db, employee.id, epoch)
    if selection is None:
        return None
    try:
        reviews = _read_verified_manual_group(db, group_id=selection.group_id, expected_epoch=epoch)
        start = date.fromisoformat(reviews[0]['effective_start'])
    except (ValueError, KeyError, IndexError):
        return None
    return date(start.year, start.month, 1)


def effective_month_for(db, employee) -> date:
    """The first month with no earning receipt. Receipts must be contiguous from the first one (no hole). With no receipts:
    the later of the hire month and the current confirmed opening baseline month (where earning starts)."""
    months = sorted(db.scalars(select(LeaveMonthEarning.month_start).where(LeaveMonthEarning.employee_id == employee.id)).all())
    if not months:
        first = date(employee.hire_date.year, employee.hire_date.month, 1)
        start = _opening_month(db, employee)
        return max(first, start) if start else first
    for a, b in zip(months, months[1:]):
        if _add_month(a) != b:
            raise InsuranceEntryRefused('يوجد شهر ناقص في سجل الاستحقاق. سجّل الشهر الناقص أولا ثم أعد المحاولة.')
    return _add_month(months[-1])


def current_values(db, employee):
    return {'whole_years': employee.prior_insurance_years, 'entered_on': employee.insurance_years_entered_on,
            'birth_date': employee.birth_date}


def record_insurance_entry(db, *, employee_id: int, role: str, actor: str, actor_id: int | None, whole_years, entered_on,
                           birth_date, reason: str, settings, today: date | None = None):
    if role not in WRITER_ROLES:
        raise InsuranceEntryRefused('هذا الإجراء متاح لمدير الموارد البشرية ومساعد المدير فقط.')
    if effective_device_role(settings) == 'secondary':
        raise InsuranceEntryRefused('أدخل سنوات التأمينات على الجهاز الرئيسي فقط.')
    if db.get_bind().dialect.name != 'postgresql':
        raise InsuranceEntryRefused('يلزم قاعدة بيانات PostgreSQL.')
    reason = (reason or '').strip()
    if not reason:
        raise InsuranceEntryRefused('سبب التعديل مطلوب.')
    today = today or _today()
    if (whole_years is None) != (entered_on is None):
        raise InsuranceEntryRefused('أدخل عدد السنوات وتاريخ الإدخال معا أو اتركهما فارغين.')
    if whole_years is not None:
        whole_years = Decimal(str(whole_years))
        if whole_years != whole_years.to_integral_value() or whole_years < 0 or whole_years > 80:
            raise InsuranceEntryRefused('عدد السنوات يجب أن يكون رقما صحيحا من 0 إلى 80.')
        if type(entered_on) is not date or entered_on > today:
            raise InsuranceEntryRefused('تاريخ الإدخال لا يكون في المستقبل.')
    if birth_date is not None and (type(birth_date) is not date or birth_date > today):
        raise InsuranceEntryRefused('تاريخ الميلاد غير صحيح.')
    if entered_on is not None and birth_date is not None and entered_on < birth_date:
        raise InsuranceEntryRefused('تاريخ الإدخال لا يسبق تاريخ الميلاد.')
    # Same lock order as the monthly earning: receipts and entries first, then the employee row.
    db.execute(text('LOCK TABLE leave_month_earnings, employee_insurance_entries IN SHARE ROW EXCLUSIVE MODE'))
    employee = db.execute(select(Employee).where(Employee.id == employee_id).with_for_update()).scalar_one_or_none()
    if employee is None:
        raise InsuranceEntryRefused('الموظف غير موجود.')
    db.refresh(employee)
    old = current_values(db, employee)
    new = {'whole_years': whole_years, 'entered_on': entered_on, 'birth_date': birth_date}
    if all(old[k] == new[k] for k in new):
        raise InsuranceEntryRefused('لا يوجد تغيير في القيم.')
    month = effective_month_for(db, employee)
    had_history = db.scalar(select(EmployeeInsuranceEntry.id).where(EmployeeInsuranceEntry.employee_id == employee.id).limit(1))
    if had_history is None and any(v is not None for v in old.values()):  # lazy baseline from the mirror
        # a legacy employee row is kept as the first history row, never lost
        db.add(EmployeeInsuranceEntry(employee_id=employee.id, kind='baseline', whole_years=old['whole_years'],
                                      entered_on=old['entered_on'], birth_date=old['birth_date'], effective_month=None,
                                      reason='قيم سابقة منسوخة عند إنشاء سجل الإدخالات'))
        db.flush()
    db.add(EmployeeInsuranceEntry(employee_id=employee.id, kind='entry', whole_years=whole_years, entered_on=entered_on,
                                  birth_date=birth_date, effective_month=month, reason=reason, recorded_by=actor_id))
    db.flush()
    employee.prior_insurance_years = whole_years
    employee.insurance_years_entered_on = entered_on
    employee.birth_date = birth_date
    ser = lambda d: json.dumps({k: (None if v is None else str(v)) for k, v in d.items()}, ensure_ascii=False)
    db.add(AuditLog(actor=actor, action='insurance_entry_recorded', entity_type='employees', entity_id=str(employee.id),
                    old_value=ser(old), new_value=ser({**new, 'effective_month': month}), reason=reason))
    db.flush()
    return month


def load_entries(db, employee_id: int):
    """The employee's history as the pure resolver wants it (ISO strings), oldest first; [] when there is none."""
    rows = db.scalars(select(EmployeeInsuranceEntry).where(EmployeeInsuranceEntry.employee_id == employee_id)
                      .order_by(EmployeeInsuranceEntry.id)).all()
    if not any(r.kind == 'entry' for r in rows):
        return []  # a baseline alone is only a copy: the employee row is the source
    iso = lambda d: None if d is None else d.isoformat()
    return [{'id': r.id, 'kind': r.kind, 'whole_years': None if r.whole_years is None else str(r.whole_years),
             'entered_on': iso(r.entered_on), 'birth_date': iso(r.birth_date), 'effective_month': iso(r.effective_month)}
            for r in rows]
