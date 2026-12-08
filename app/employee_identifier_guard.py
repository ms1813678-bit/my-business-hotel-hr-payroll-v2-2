"""One employee's fingerprint number must never equal another employee's fingerprint number or code.

Attendance uploads map a punch to an employee through the normalized fingerprint number and code (app/attendance_aliases.py).
Two employees whose values normalize to the same text (Arabic-Indian digits against Western digits, a different letter case,
extra spaces, or a fingerprint number that equals another employee's code) make every later upload fail. The save is refused
here instead, so the clash is found when it is typed and not when the month is uploaded.
"""
from sqlalchemy import select

from app.attendance_import import canonical_key
from app.models import Employee


def fingerprint_clash(db, value, *, exclude_employee_id=None):
    """Return the other employee whose normalized fingerprint number or code equals value, or None."""
    if not value or not canonical_key(value):
        return None
    key = canonical_key(value)
    # An incomplete record holds the same fingerprint column, so it clashes like any other. Leaving it out let the
    # guard accept a number that the create form itself refuses and that fails every attendance upload once the record
    # is completed (reviewer 3 through Main, 8 Dec 2026).
    rows = db.execute(select(Employee.id, Employee.code, Employee.fingerprint_id, Employee.full_name)).all()
    for employee_id, code, fingerprint_id, full_name in rows:
        if employee_id == exclude_employee_id:
            continue
        if key in {canonical_key(code), canonical_key(fingerprint_id)}:
            return {"id": employee_id, "code": code, "full_name": full_name}
    return None
