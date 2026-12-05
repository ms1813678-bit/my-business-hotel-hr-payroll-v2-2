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
    return [int(part) for part in (row.department_ids or '').split(',') if part.strip()]


def nine_hour_department_ids(db):
    """The departments that divide by 9: HR's saved list, else the ones whose name says maintenance."""
    saved = saved_department_ids(db)
    if saved is not None:
        return saved
    rows = db.execute(select(Department.id, Department.name, Department.name_en)).all()
    return [row.id for row in rows if looks_like_maintenance(row.name, row.name_en)]


def rate_divisor(db, employee_id):
    """The divisor the screen shows and the month uses for this employee."""
    department_id = db.scalar(select(Employee.department_id).where(Employee.id == employee_id))
    if department_id is None:
        raise ValueError('The employee of this payroll item is missing, so the overtime divisor is unknown.')
    return MAINTENANCE_DIVISOR if department_id in nine_hour_department_ids(db) else DIVISOR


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
    db.add(AuditLog(actor=actor, action='overtime_divisor_departments_saved',
                    entity_type='overtime_divisor_setting', entity_id='1',
                    old_value=','.join(str(value) for value in before),
                    new_value=row.department_ids,
                    reason='The departments whose overtime rate divides by 9 hours were set.'))
    db.flush()
    return row
