"""One overtime rate divisor for every case: 8 hours, and 9 for the departments HR names.

Mo's decision, 5 Dec 2026 through Main. The daily review screen and the month's arithmetic both read
`rate_divisor` here, so the number shown and the number used can never differ. The departments are HR's
own data and their names vary, so the choice is a saved setting on the policy screen. Until HR saves one,
the departments whose name holds "صيانة" or "Maintenance" count; a saved row wins, even an empty one.
"""
from sqlalchemy import select

from app.models import AuditLog, Department, Employee, OvertimeDivisorSetting

DIVISOR = 8
MAINTENANCE_DIVISOR = 9
MAINTENANCE_HINTS = ('صيانة', 'maintenance')


def _text(value):
    return (value or '').strip().lower()


def looks_like_maintenance(*names):
    return any(hint in _text(name) for name in names for hint in MAINTENANCE_HINTS)


def saved_department_ids(db):
    """The list HR saved, or None when HR has not saved one yet."""
    row = db.scalar(select(OvertimeDivisorSetting).order_by(OvertimeDivisorSetting.id.desc()).limit(1))
    if row is None:
        return None
    saved = []
    for part in (row.department_ids or '').split(','):
        part = part.strip()
        if not part:
            continue
        try:
            saved.append(int(part))
        except ValueError:
            # A stored list that cannot be read is not a list of departments: the caller falls back to the names, which
            # is what it does before HR saves anything. Crashing on it took the whole overtime page down with it
            # (reviewer3 M12, 9 Dec 2026).
            return None
    return saved


def nine_hour_department_ids(db):
    """The departments that divide by 9: HR's saved list, else the ones whose name says maintenance."""
    saved = saved_department_ids(db)
    if saved is not None:
        return saved
    rows = db.execute(select(Department.id, Department.name, Department.name_en)).all()
    return [row.id for row in rows if looks_like_maintenance(row.name, row.name_en)]


_CACHE = 'overtime_divisor_cache'


def _cache(db):
    """The per-session memo, or None when the caller has not primed one.

    Only the payroll close primes it (prime_cache), because that is the only place that asks for the
    divisor once per employee. Every other caller reads the setting fresh, so a change made in the
    same session is never answered from a stale copy.
    """
    info = getattr(db, 'info', None)
    if not isinstance(info, dict):
        return None
    return info.get(_CACHE)


def forget_cache(db):
    """Drop the memo, so the next read asks the database again."""
    info = getattr(db, 'info', None)
    if isinstance(info, dict):
        info.pop(_CACHE, None)


def prime_cache(db, department_by_employee):
    """Fill the per-session memo from rows the caller already loaded.

    The payroll close already holds every employee it is about to price, so it hands the department ids
    over here and the divisor costs two reads for the whole month instead of two per employee."""
    info = getattr(db, 'info', None)
    if not isinstance(info, dict):
        return
    cache = info.setdefault(_CACHE, {'nine': None, 'dept': {}})
    for employee_id, department_id in department_by_employee.items():
        if department_id is not None:
            cache['dept'][employee_id] = department_id
    if cache['nine'] is None:
        cache['nine'] = set(nine_hour_department_ids(db))


_MISSING = object()


def rate_divisor(db, employee_id):
    """The divisor the screen shows and the month uses for this employee."""
    cache = _cache(db)
    department_id = _MISSING
    if cache is not None:
        department_id = cache['dept'].get(employee_id, _MISSING)
    if department_id is _MISSING:
        department_id = db.scalar(select(Employee.department_id).where(Employee.id == employee_id))
        if cache is not None and department_id is not None:
            cache['dept'][employee_id] = department_id
    if department_id is None:
        raise ValueError('The employee of this payroll item is missing, so the overtime divisor is unknown.')
    nine = cache['nine'] if cache is not None else None
    if nine is None:
        nine = set(nine_hour_department_ids(db))
        if cache is not None:
            cache['nine'] = nine
    return MAINTENANCE_DIVISOR if department_id in nine else DIVISOR


def rate_divisor_for_item(db, item):
    """The divisor a saved payroll item is priced with.

    The item keeps the divisor it was created with, taken from the department on the 1st, so a transfer in the
    middle of the month cannot re-price the whole month by today's department while the payslip prints the
    department on the 1st. Items created before the column existed are null and fall back to the live
    department, which is what they were priced with."""
    stored = getattr(item, 'overtime_divisor_hours', None)
    if stored is not None:
        return int(stored)
    return rate_divisor(db, item.employee_id)


def save_departments(db, *, department_ids, reason, actor):
    ids = sorted({int(value) for value in department_ids})
    known = set(db.scalars(select(Department.id)).all())
    unknown = [value for value in ids if value not in known]
    if unknown:
        raise ValueError('Unknown department in the 9-hour list.')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise ValueError('A reason of at most 500 characters is required.')
    before = nine_hour_department_ids(db)
    row = OvertimeDivisorSetting(department_ids=','.join(str(value) for value in ids),
                                 saved_by=actor, reason=reason.strip())
    db.add(row)
    forget_cache(db)
    db.add(AuditLog(actor=actor, action='overtime_divisor_departments_saved',
                    entity_type='overtime_divisor_setting', entity_id='1',
                    old_value=','.join(str(value) for value in before),
                    new_value=row.department_ids,
                    reason='The departments whose overtime rate divides by 9 hours were set.'))
    db.flush()
    return row
