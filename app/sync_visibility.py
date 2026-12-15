"""Per-role readable columns for the four sync_uid entities. Isolated: no route, device, network or write is wired.

Fail-closed: an unknown entity, role or column yields nothing. The numeric `id` is never listed
(devices use `sync_uid`). Every real column must be classified, readable by some role or listed in
DENIED_ALL with its reason, which tests/test_sync_visibility.py enforces against the real models.

Grounding (read from source at 778196c, route access, NOT a confirmed sync-disclosure policy):
- employees: app/dependencies.py require_employee_read = system_admin + finance. The assistant has no
  employee directory access; it only sees the attendance-safe report fields (app/main.py
  _ATTENDANCE_SAFE_FIELDS: name, code, department, nationality, hire date). National id, passport,
  salary, phone, address and birth date are not in that set.
- departments, leave_types, leave_records: require_leave_read / require_attendance_read = all three roles.
Model of project notebook clause C5 (characterization, not authority): data a role may not see never goes to its device. The finance and assistant answers are recorded below the column sets (source: Mo's voice note).
"""
from __future__ import annotations

ROLE_ADMIN = "system_admin"
ROLE_FINANCE = "finance"
ROLE_ASSISTANT = "assistant_manager"
ROLES = (ROLE_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)

_EMPLOYEE_ALL = frozenset({
    "code", "full_name", "national_id", "nationality", "passport_number", "phone", "address",
    "fingerprint_id", "department_id", "position", "position_en", "position_zh", "full_name_latin", "hire_date", "birth_date", "prior_insurance_years", "insurance_years_entered_on",
    "probation_start_date", "probation_end_date", "status", "basic_salary", "daily_hours", "created_at",
})
# Q3 (Mo, 29 Nov 2026): national_id and fingerprint_id sync to ALL devices, the assistant included.
_EMPLOYEE_ASSISTANT = frozenset({"code", "full_name", "department_id", "nationality", "hire_date", "status", "branch_name",
                                 "national_id", "fingerprint_id",
                                 "phone", "address"})   # Q5a (Mo, 30 Nov 2026): the assistant device also sees and edits phone and address
_DEPARTMENT = frozenset({"name", "name_en", "name_zh", "active"})
_LEAVE_TYPE = frozenset({"code", "name_ar", "name_en", "name_zh", "is_paid", "tracks_balance", "active"})
_LEAVE_RECORD = frozenset({
    "employee_id", "leave_type_id", "start_date", "end_date", "calendar_days", "charged_days", "reason",
    "certificate_attached", "status", "created_by", "created_at", "confirmed_by", "confirmed_at",
    "cancelled_by", "cancelled_at", "cancellation_reason",
    # A leave entry moved to the open month carries the month it was really about, and the devices have to see it or
    # they would show an entry with no explanation (16 Dec 2026).
    "retroactive_for_month",
})

# Salary change notices (Mo, 30 Nov 2026, option 1): the HR manager and the finance manager see them,
# the assistant never does (salary is hidden from that device in every case).
_SALARY_NOTICE = frozenset({"employee_id", "old_salary", "new_salary", "effective_date", "reason", "actor_role",
                            "actor_label", "status", "created_at"})

READABLE = {
    "employees": {ROLE_ADMIN: _EMPLOYEE_ALL, ROLE_FINANCE: _EMPLOYEE_ALL, ROLE_ASSISTANT: _EMPLOYEE_ASSISTANT},
    "departments": {role: _DEPARTMENT for role in ROLES},
    "leave_types": {role: _LEAVE_TYPE for role in ROLES},
    "leave_records": {role: _LEAVE_RECORD for role in ROLES},
    "salary_change_notices": {ROLE_ADMIN: _SALARY_NOTICE, ROLE_FINANCE: _SALARY_NOTICE, ROLE_ASSISTANT: frozenset()},
}

# Columns that never leave the master for any role, with the source reason.
DENIED_ALL = {
    **{("salary_change_notices", c): "read marks are local to each database and never sync"
       for c in ("hr_seen_at", "hr_seen_by", "finance_seen_at", "finance_seen_by")},
    ("employees", "branch_id"): "no stable UID for branches in the foundation (sync_uid.OUT_OF_SCOPE_REFS)",
    ("employees", "photo_path"): "local filesystem path; the photo file is not a synced object here",
    ("employees", "disability_category"): "leave-law classification of the employee; not an attendance field",
    ("employees", "hazardous_work"): "leave-law classification of the employee; not an attendance field",
    ("employees", "previous_service_as_of"): "prior service history behind leave accrual; not an attendance field",
    ("employees", "previous_service_years"): "prior service history behind leave accrual; not an attendance field",
}

# Source: Mo's voice note, 2026-11-26 19:12:40 EET (WhatsApp wamid ...QTVBNjVDRERBMTRGRUJEOERBMkI1NzBGNjVGOTk3MEUA).
# Mo said: the finance device may see national id, passport, phone, address and birth date (already in _EMPLOYEE_ALL);
# the assistant device may see employee status (added above, "status") and the branch; the assistant device may see
# leave reason, cancellation reason and the actor names (already in _LEAVE_RECORD).
# Branch: decided by the parent on 2026-11-26 (technical design under Mo's answer): the assistant device receives
# the branch NAME only, as the derived read-only column "branch_name" (branches.name via employees.branch_id).
# The numeric branch_id stays denied (no stable UID for branches) and no Branch sync entity is added.
DERIVED_COLUMNS = {
    ("employees", "branch_name"): "branches.name looked up through employees.branch_id; the id itself is never sent",
}


def derive_branch_name(branch):
    """Branch name for the derived column: the name of a Branch row, or None when the employee has no branch."""
    name = getattr(branch, "name", None)
    return name if isinstance(name, str) and name else None


def visible_columns(entity, role):
    """Columns a role's device may receive, empty for anything unknown."""
    if not isinstance(entity, str) or not isinstance(role, str):
        return frozenset()
    return READABLE.get(entity, {}).get(role, frozenset())


def project(entity, role, values):
    """Keep only readable keys. Unknown keys, `id` and anything unclassified are dropped."""
    allowed = visible_columns(entity, role)
    if not isinstance(values, dict):
        return {}
    return {key: value for key, value in values.items() if key in allowed}


def scope_version(role):
    """A short, stable fingerprint of everything this role may receive.

    source: none - inherited from 699a22a4: a device can only learn that its permission definition changed if the answer says which
    definition it was built from. A device that pulls under one definition and later pulls under another has silently
    missed the rows that were filtered out in between, so the two sides compare this value and the device shows the
    manager a banner asking for a full refresh. It is a hash of the columns and the marker entities, nothing else, so it
    changes exactly when what a role may receive changes.

    Not a secret and not a permission: it is sent to the device that already receives those columns.
    """
    import hashlib

    from app.sync_device_export import marker_entities
    parts = []
    for entity in sorted(READABLE):
        parts.append(entity + ":" + ",".join(sorted(visible_columns(entity, role))))
    parts.append("markers:" + ",".join(sorted(marker_entities(role))))
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]
