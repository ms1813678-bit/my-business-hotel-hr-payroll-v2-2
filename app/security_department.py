"""Which department is Security: the stored department id first, the name only as a fallback.

Mo's decision (9 Dec 2026, D-O1): match the security department by its stable id, with the name kept as a
fallback. The roster, the monthly coverage check, the two three-way adapters and the alias loader each looked the
literal name "Security" up, so renaming the department silently took all of them out - the roster refused with
security_department_not_configured while the guards were still standing there.

The id is remembered the first time the department resolves, so the stable match exists without anyone configuring it,
and a database that never resolves it keeps working exactly as before on the name.
"""
from sqlalchemy import func, select

from app.models import Department, SystemSetting

SETTING_KEY = "security_department_id"
# The name the app writes, and the name a database in Arabic already holds. A department named "الأمن" was refused
# as unconfigured, so the roster, the coverage check and the adapters all stopped (11 Dec 2026).
SECURITY_NAMES = ("security", "الأمن")


def is_security_name(name) -> bool:
    """Whether a department name means Security, ignoring case and stray spaces."""
    return " ".join(str(name or "").casefold().split()) in SECURITY_NAMES


def configured_id(db) -> int | None:
    """The remembered department id, or None when nothing is stored or the stored value is not a number."""
    row = db.get(SystemSetting, SETTING_KEY)
    raw = str(getattr(row, "value", "") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def remember_security_department(db, department) -> None:
    """Record the department's id so a later rename cannot take it out of the security paths."""
    if department is None:
        return
    if configured_id(db) == department.id:
        return
    row = db.get(SystemSetting, SETTING_KEY)
    if row is None:
        db.add(SystemSetting(key=SETTING_KEY, value=str(department.id),
                             updated_by="security-department-resolver"))
    else:
        row.value = str(department.id)
        row.updated_by = "security-department-resolver"
    db.flush()


def resolve_security_department(db, *, lock: bool = False):
    """The active Security department, by the remembered id first and the name as the fallback."""
    department_id = configured_id(db)
    if department_id is not None:
        query = select(Department).where(Department.id == department_id, Department.active.is_(True))
        department = db.scalar(query.with_for_update() if lock else query)
        if department is not None:
            return department
    query = (select(Department)
             .where(func.lower(func.trim(Department.name)).in_(SECURITY_NAMES), Department.active.is_(True))
             .order_by(Department.id))
    department = db.scalar(query.with_for_update() if lock else query)
    if department is not None:
        remember_security_department(db, department)
    return department
