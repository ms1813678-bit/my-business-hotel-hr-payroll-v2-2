"""Stage 4b: the business-write side of a device push. Pure service code, no route, off unless the push route is on.

What it provides to app/sync_executor.apply_session:
- may_edit(role, entity, field): the edit policy, from Mo's 30 Nov 2026 decisions and his 3 Dec 2026 parity rule. admin device:
  all synced fields except salary; assistant device: leave records, plus the employee fields Mo listed for it (name,
  nationality, national id, fingerprint number, phone, address - never salary); finance device: the same writes as the
  admin device (parity: whoever can open a screen can save on it, so the finance manager writes like the HR manager - the
  editor, preview and confirm screens all sit on require_staff_write and the save reaches leave_write_guard, both of which
  accept system_admin and finance), PLUS a salary change as the ONE notice record main applies at once (no approval step,
  HR gets the notice). The device-level field blocks below still apply to every role, finance included: salary, the
  insurance fields, and position/department/daily hours stay main-device-only (Mo, 29 Nov 2026, Q4).
- precheck(role, rows): refusals that need the row value or op, before anything is planned.
- apply_op(db, op, as_decided=False): one business write, validated, in the caller's transaction (never commits).
- build_context(...): main_values / main_deleted / main_touched for plan_session.

Narrow on purpose (4b). Refused as "not yet" (named, nothing applied): delete markers, employee create (4c: next
sequential code assigned by main, pending record, alert to the administrator), salary (needs effective date and reason in
the log), and any leave status other than draft. Leave records can only be written while draft on main, so a device
can never touch a confirmed or cancelled leave (ledger and payroll are not reachable from here).

A record created on a device arrives as a create marker followed by one set row per field. The row is inserted as soon as
every required column is known (apply_op keeps the values in db.info until then). If a session ends with a record still
incomplete, pending_incomplete() is not empty and the caller must roll back.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import re

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.national_id import ERROR_MESSAGE as NATIONAL_ID_ERROR, is_valid_egyptian_national_id
from app.sync_change_log import MARKER_FIELD, SyncLogError, field_is_syncable, value_of
from app.sync_device_export import marker_entities
from app.sync_apply_ops import PLAN_BASES_KEY, BaseMoved, CreateInsertFailed
from app.sync_uid import ENTITIES, UnknownParent, uids_to_refs
from app.sync_uid_mixin import canonical_uid
from app.snapshot_codec import encode_snapshot
from app.sync_snapshot import read_uid_snapshot
from app.models import (AuditLog, Department, Employee, EmployeeChange, EmployeeCodeCounter, LeaveRecord, LeaveType,
                        SyncChangeLog, SyncDeviceState, SyncIncompleteEmployee)
from app.open_month import today_cairo
from app.salary_notices import salary_change_problem

ASSISTANT, FINANCE, ADMIN = "assistant_manager", "finance", "system_admin"
PENDING_KEY = "sync_apply_pending"
FAILED_INSERTS_KEY = "sync_apply_failed_inserts"   # (entity, uid) whose insert became a unique_collision conflict this session
INCOMPLETE = "incomplete"   # 4c: status of an employee created on a device and not yet completed on main
CREATED_KEY = "sync_apply_created_employees"   # employees this session inserted: later rows of the same session may finish them
CORRECTIONS_KEY = "sync_apply_corrections"   # (entity, uid, field, device value, main value): main answers with its own row
LEAVE_AUTHORSHIP_FIELDS = {"confirmed_by", "confirmed_at", "cancelled_by", "cancelled_at", "cancellation_reason"}
NOTICES = "salary_change_notices"
# Mo, 30 Nov 2026 (option 1): a finance device sends a salary edit as ONE notice record (employee, new salary, effective date,
# reason). Instinct validates it like the screen, applies the salary with history and audit, and stamps who, which device, the
# old salary and the status; the device's own values for those are replaced (main answers with its own rows).
NOTICE_DEVICE_FIELDS = {"employee_uid", "new_salary", "effective_date", "reason", "actor_role", "actor_label", "status", "created_at"}
NOTICE_STAMPED = {"actor_role", "actor_label", "status", "created_at"}
STAMPED_FIELDS = {("leave_records", "created_by"), ("leave_records", "created_at"),
                  *{(NOTICES, f) for f in NOTICE_STAMPED}}  # main writes these, never the device

SALARY_FIELDS = {("employees", "basic_salary")}
# Q4 (Mo, 29 Nov 2026): position, department and daily-hours edits are blocked
# on devices like salary; they stay main-device-only. The assistant branch in may_edit still allows
# department_uid as a CREATE field of an incomplete employee (rule 8); the session precheck already
# refuses assistant sets on existing employees (employee_edit_not_allowed), so the block below
# reaches every device role for edits of existing records.
MAIN_ONLY_EDIT_FIELDS = {("employees", "position"), ("employees", "position_en"), ("employees", "position_zh"), ("employees", "department_uid"),
                         ("employees", "daily_hours")}
# Shown to the device's operator when a session is returned for one of those fields (wired into the
# returned response in sync_push_routes); the English and Chinese renderings live in app/i18n.py
# under this Arabic key.
MAIN_ONLY_EDIT_MESSAGE = "الوظيفة والقسم وساعات العمل اليومية تعدل من الجهاز الرئيسي فقط"
# WRITER DEFAULT (not an owner decision): insurance years, the date entered and the birth date are typed only on the main
# laptop (app/insurance_entry_service.py), so a device push of them is refused for every role, system_admin included.
# Pulls to a device are unchanged and the main's own mirror write is not a push.
INSURANCE_MAIN_ONLY_FIELDS = {("employees", "prior_insurance_years"), ("employees", "insurance_years_entered_on"),
                              ("employees", "birth_date")}
INSURANCE_MAIN_ONLY_MESSAGE = "سنوات التأمينات وتاريخ الإدخال وتاريخ الميلاد تُدخل من الجهاز الرئيسي فقط"
CREATABLE = {ADMIN: {"departments", "leave_types", "leave_records"}, ASSISTANT: {"leave_records", "employees"},
             FINANCE: {"departments", "leave_types", "leave_records", NOTICES}}
# 4c (WRITER DEFAULT): all an assistant device may say about a NEW employee. It never sees position or salary.
ASSISTANT_EMPLOYEE_FIELDS = {"code", "full_name", "department_uid", "nationality", "hire_date", "status"}
# Q5a (Mo, 30 Nov 2026, option 2): what an assistant device may change on an EXISTING employee. Phone and address are now
# readable on that device too (app/sync_visibility.py). Salary stays hidden for good; position, department, daily hours,
# hire date, status and code stay main-only.
ASSISTANT_EDIT_EXISTING = {"full_name", "nationality", "national_id", "fingerprint_id", "phone", "address"}
EMPLOYEE_REQUIRED_FROM_DEVICE = {"code", "full_name", "department_id", "hire_date"}
PLACEHOLDER_POSITION, PLACEHOLDER_SALARY, PLACEHOLDER_HOURS = "-", Decimal("0"), Decimal("8")   # never shown as real: status keeps the record out of payroll
CODE_JUMP_LIMIT = 1000   # writer default: a device cannot push the code counter more than this ahead
_MY_CODE = re.compile(r"^MY-([0-9]{4,9})$")
ASSISTANT_LEAVE_FIELDS = {"employee_uid", "leave_type_uid", "start_date", "end_date", "calendar_days", "charged_days",
                          "reason", "certificate_attached", "status", "created_by", "created_at"}


class OpRefused(SyncLogError):
    """Refusal of the whole session with a name and a counter, never a value."""

    def __init__(self, reason, counter=None):
        super().__init__(reason)
        self.reason, self.counter = reason, counter


def may_edit(role, entity, field):
    if entity not in ENTITIES:
        return False
    if entity == NOTICES:   # only a finance device writes one, as a NEW record; nobody edits a notice afterwards
        return role == FINANCE and (field == MARKER_FIELD or field in NOTICE_DEVICE_FIELDS)
    if field == MARKER_FIELD:
        # A create marker: only the entities this role may create. A delete marker: any entity the role may see at all,
        # because what it may delete is what it may hold; precheck enforces the same rule.
        return entity in CREATABLE.get(role, set())
    if (entity, field) in SALARY_FIELDS or (entity, field) in INSURANCE_MAIN_ONLY_FIELDS:
        return False
    if (entity, field) in MAIN_ONLY_EDIT_FIELDS and role != ASSISTANT:
        return False
    if role in (ADMIN, FINANCE):
        # Parity (Mo, 3 Dec 2026 22:58:13): a finance device writes what a finance account writes on the
        # main machine, which is every one of these screens. Kept as one branch so the two roles cannot drift apart.
        return True
    if role == ASSISTANT:
        return (entity == "leave_records" and field in ASSISTANT_LEAVE_FIELDS) or \
               (entity == "employees" and field in (ASSISTANT_EMPLOYEE_FIELDS | ASSISTANT_EDIT_EXISTING))
    return False


def precheck(role, rows):
    """None, or {"reason", "origin_counter"} naming the first row this version cannot take. No values."""
    new_employees = {r["uid"] for r in rows if r["op"] == "create" and r["entity"] == "employees"}
    new_notices = {r["uid"] for r in rows if r["op"] == "create" and r["entity"] == NOTICES}
    for r in sorted(rows, key=lambda r: r["origin_counter"]):
        op, entity, field = r["op"], r["entity"], r["field"]
        if op == "set" and (entity, field) in INSURANCE_MAIN_ONLY_FIELDS:
            return {"reason": "insurance_fields_main_only", "detail": INSURANCE_MAIN_ONLY_MESSAGE,
                    "origin_counter": r["origin_counter"]}
        if (entity == "employees" and role == ASSISTANT and op == "set" and r["uid"] not in new_employees
                and field not in ASSISTANT_EDIT_EXISTING):
            return {"reason": "employee_edit_not_allowed", "origin_counter": r["origin_counter"]}
        if entity == NOTICES and op == "set" and r["uid"] not in new_notices:
            return {"reason": "salary_notice_not_editable", "origin_counter": r["origin_counter"]}
        if op == "delete" and entity not in marker_entities(role):
            # A device deletes only what its role may see at all. The same rule decides which
            # markers travel to it, so a role cannot delete a record it would never have received.
            return {"reason": "delete_not_allowed", "origin_counter": r["origin_counter"]}
        if op == "set" and not field_is_syncable(entity, field):
            return {"reason": "field_not_synced", "origin_counter": r["origin_counter"]}
        if op == "set" and entity == "leave_records" and field in LEAVE_AUTHORSHIP_FIELDS:
            return {"reason": "leave_authorship_not_allowed", "origin_counter": r["origin_counter"]}
        if op == "set" and (entity, field) == ("employees", "national_id"):
            # Validated on push exactly like the screens (app/main.py employee forms): a non-empty
            # value must be a structurally valid Egyptian national id, or the whole session is
            # refused with the screens' own message (already trilingual in app/i18n.py) and nothing
            # is stored. An empty value clears the field, as on the screens. fingerprint_id has no
            # screen-side format check, so there is nothing to mirror for it.
            try:
                nid = value_of(r["new_value"], entity, r["uid"], field)
            except SyncLogError:
                return {"reason": "value_not_decodable", "origin_counter": r["origin_counter"]}
            # screens strip before validating (app/main.py employee forms): do the same, so a
            # padded valid id is accepted and a whitespace-only value clears, exactly as on screen
            nid = nid.strip() or None if isinstance(nid, str) else nid
            if nid and not is_valid_egyptian_national_id(nid):
                return {"reason": "national_id_not_valid", "detail": NATIONAL_ID_ERROR,
                        "origin_counter": r["origin_counter"]}
        if op == "set" and (entity, field) == ("employees", "status"):
            ok = role == ASSISTANT and r["uid"] in new_employees
            try:
                ok = ok and value_of(r["new_value"], entity, r["uid"], field) == INCOMPLETE
            except SyncLogError:
                ok = False
            if not ok:   # only the creating assistant device, only on its own new record, only "incomplete"
                return {"reason": "employee_status_not_editable_from_device", "origin_counter": r["origin_counter"]}
        if op == "create" and entity == "employees" and role != ASSISTANT:
            return {"reason": "employee_create_not_supported_yet", "origin_counter": r["origin_counter"]}
        if op == "set" and (entity, field) in SALARY_FIELDS:
            return {"reason": "salary_needs_effective_date_and_reason", "origin_counter": r["origin_counter"]}
        if op == "set" and entity == "leave_records" and field == "status":
            try:
                new = value_of(r["new_value"], entity, r["uid"], field)
            except SyncLogError:
                return {"reason": "value_not_decodable", "origin_counter": r["origin_counter"]}
            if new != "draft":
                return {"reason": "leave_status_not_draft", "origin_counter": r["origin_counter"]}
    return None


# ---- applying one op ----------------------------------------------------------------------------------------

def _model(entity):
    return ENTITIES[entity]


def _find(db, entity, uid):
    return db.scalars(select(_model(entity)).where(_model(entity).sync_uid == uid)).one_or_none()


def _column_name(field):
    return field[:-4] + "_id" if field.endswith("_uid") else field


def _check_type(model, column, value, counter):
    col = model.__table__.c[column]
    if value is None:
        if not col.nullable:
            raise OpRefused("null_in_required_field", counter)
        return
    py = col.type.python_type
    if py is datetime:
        ok = type(value) is datetime and value.tzinfo is not None
    elif py is date:
        ok = type(value) is date
    elif py is Decimal:
        ok = type(value) is Decimal and value.is_finite()
    else:
        ok = type(value) is py
    if not ok:
        raise OpRefused("wrong_value_type", counter)
    length = getattr(col.type, "length", None)
    if py is str and length and len(value) > length:
        raise OpRefused("value_too_long", counter)


def _required_columns(model):
    return {c.name for c in model.__table__.c
            if not c.nullable and not c.primary_key and c.default is None and c.server_default is None
            and c.name != "sync_uid"}


def _typed(op, entity):
    try:
        return value_of(op.new_value, entity, op.uid, op.field)
    except SyncLogError:
        raise OpRefused("value_not_decodable", op.origin_counter) from None


def _device_role(db, device_id):
    state = db.get(SyncDeviceState, device_id)
    return None if state is None else state.role


def _advance_code_counter(db, number):
    """Make sure the next code allocated is above `number` (sequence and its mirror), in this transaction."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT setval('employee_code_number_seq', GREATEST((SELECT last_value FROM employee_code_number_seq), :n))"),
                   {"n": number})
        done = db.execute(text("UPDATE employee_code_counters SET last_number = GREATEST(last_number, :n) WHERE id = 1"),
                          {"n": number}).rowcount
    else:   # isolated unit tests only
        done = db.execute(text("UPDATE employee_code_counters SET last_number = MAX(last_number, :n) WHERE id = 1"),
                          {"n": number}).rowcount
    if not done:
        raise OpRefused("employee_code_counter_missing")


def _insert_incomplete_employee(db, op, uid, values):
    """4c: rule 7 (main gives the next sequential code on a duplicate) and rule 8 (the record stays incomplete and the
    administrator is alerted). WRITER DEFAULTS: placeholders for position, salary and hours; a code more than
    CODE_JUMP_LIMIT ahead is refused."""
    from app.sync_rules import resolve_duplicate_code
    wanted = values.pop("code")
    m = _MY_CODE.match(wanted) if isinstance(wanted, str) else None
    if m is None:
        raise OpRefused("employee_code_invalid", op.origin_counter)
    in_use = [c for c in db.scalars(select(Employee.code)).all() if _MY_CODE.match(c)]
    counter = db.scalar(select(EmployeeCodeCounter.last_number).where(EmployeeCodeCounter.id == 1))
    if counter is None:
        raise OpRefused("employee_code_counter_missing", op.origin_counter)
    top = max([counter] + [int(_MY_CODE.match(c).group(1)) for c in in_use])
    if int(m.group(1)) > top + CODE_JUMP_LIMIT:
        raise OpRefused("employee_code_too_far_ahead", op.origin_counter)
    result = resolve_duplicate_code(wanted, in_use, counter)
    _advance_code_counter(db, result.counter_after)
    if values.get("status", INCOMPLETE) != INCOMPLETE:
        raise OpRefused("employee_status_not_editable_from_device", op.origin_counter)
    values.update(code=result.code, status=INCOMPLETE, position=PLACEHOLDER_POSITION,
                  basic_salary=PLACEHOLDER_SALARY, daily_hours=PLACEHOLDER_HOURS)
    obj = Employee(sync_uid=uid, **values)
    db.add(obj)
    db.flush()
    db.info.setdefault(CREATED_KEY, set()).add(uid)
    db.add(SyncIncompleteEmployee(employee_uid=uid, device_id=op.origin_device_id))
    db.add(AuditLog(actor="sync:" + op.origin_device_id, action="employee_created_from_device", entity_type="employee",
                    entity_id=str(obj.id), new_value=f"code={obj.code}; full_name={obj.full_name}; status={INCOMPLETE}",
                    reason="Created on a sync device, waiting for the administrator to complete it"))
    db.flush()
    if result.code != wanted:   # main answers with its own row so the creating device's row is corrected
        db.info.setdefault(CORRECTIONS_KEY, []).append(("employees", uid, "code", wanted, result.code))


def _place_leave_record_from_device(db, values: dict, counter: int) -> tuple[dict, list[tuple[str, str]]]:
    """Place a device's leave record the way the leave screen places one (Mo's rule of 27 Nov 2026).

    The apply path used to write the device's own dates as they came, so a record for a month past its cutoff was stored
    inside the closed month, never carried the month it was really about, and was never counted by any payroll run
    (review, 16 Dec 2026). It now does what the screen does: check the overlap, ask place_month which month the entry
    belongs to, move the dates to the same day of that month, tag retroactive_for_month with the month it was about,
    and mark a collision or a cross-month move for review instead of sliding or refusing it. An approved or closed run
    moves the entry the same way; it is never a refusal. The dates are then checked by the session's own validation,
    which keeps the overlap rule it already had.
    """
    from app.leave_workflow import same_days_in_month
    from app.open_month import place_month

    start, end = values.get("start_date"), values.get("end_date")
    employee_id = values.get("employee_id")
    if not isinstance(start, date) or not isinstance(end, date) or employee_id is None:
        return values, []   # the same pair every other path returns: a single dict here is an unpack fault
    target_month, retroactive_for_month = place_month(db, start)
    if retroactive_for_month is None:
        return values, []
    crossed_month = (start.month, start.year) != (end.month, end.year)
    original_start, original_end = start, end
    moved_start, moved_end = same_days_in_month(start, end, target_month)
    clash = None
    if (moved_start, moved_end) != (start, end):
        clash = db.scalar(select(LeaveRecord.id).where(
            LeaveRecord.employee_id == employee_id,
            LeaveRecord.status != "cancelled",
            LeaveRecord.start_date <= moved_end,
            LeaveRecord.end_date >= moved_start,
        ).limit(1))
        if clash is None:
            values["start_date"], values["end_date"] = moved_start, moved_end
    values["retroactive_for_month"] = retroactive_for_month
    # The two notes the screen writes are written here too, on the same rule: a moved record the reader cannot see is
    # the same defect as a lost one.
    notes: list[tuple[str, str]] = []
    if clash is not None:
        notes.append(("leave_retroactive_dates_conflict",
                              f"The entry for {retroactive_for_month.strftime('%m/%Y')} would move to "
                              f"{moved_start.strftime('%d/%m/%Y')} - {moved_end.strftime('%d/%m/%Y')} and overlaps "
                              f"leave record {clash}; it stays on its own dates and needs review."))
    elif crossed_month:
        notes.append(("leave_retroactive_cross_month_review",
                              f"The leave ran from {original_start.strftime('%d/%m/%Y')} to "
                              f"{original_end.strftime('%d/%m/%Y')} across a month boundary and now sits on "
                              f"{values['start_date'].strftime('%d/%m/%Y')} - "
                              f"{values['end_date'].strftime('%d/%m/%Y')} with the same length; the days it charges "
                              f"changed and need review."))
    # The notes travel back with the values instead of through db.info: session state outlives the record that wrote it,
    # so a record whose flush failed left its note behind and the next record in the same session took it as its own
    # (review, 16 Dec 2026).
    return values, notes


def _apply_salary_notice(db, op, uid, values):
    """A finance device's salary edit. Same rules as the HR manager's edit screen: reason required, date not in the future,
    not before the hire date, not in a closed payroll month, a real change. Applies the salary with the same history and audit
    rows, fills the notice's old salary, actor and status (main's own values), and queues main's answering rows."""
    n = op.origin_counter
    emp = db.get(Employee, values["employee_id"])
    if emp is None:
        raise OpRefused("salary_notice_employee_not_found", n)
    new, reason, when = values["new_salary"], values["reason"], values["effective_date"]
    problem = salary_change_problem(db, emp, new, reason, when)
    if problem:
        raise OpRefused("salary_notice_" + problem, n)
    old = emp.basic_salary
    device = op.origin_device_id
    emp.basic_salary = new
    db.add(EmployeeChange(employee_id=emp.id, field_name="basic_salary", old_value=str(old), new_value=str(new),
                          effective_date=when, reason=reason))
    db.add(AuditLog(actor="sync:" + device, action="employee_updated", entity_type="employee", entity_id=str(emp.id),
                    old_value=f"basic_salary={old}", new_value=f"basic_salary={new}", reason=reason))
    values.pop("created_at", None)
    values.update(old_salary=old, actor_role=FINANCE, actor_label=device, status="applied")
    corr = db.info.setdefault(CORRECTIONS_KEY, [])
    corr.append(("employees", emp.sync_uid, "basic_salary", old, new))
    corr.append((NOTICES, uid, "old_salary", None, old))


def apply_op(db, op, as_decided=False):
    """One business write. Raises OpRefused (names only) or a database error; the caller rolls back."""
    entity, uid = op.entity, op.uid
    canonical_uid(uid)
    model = _model(entity)
    pending = db.info.setdefault(PENDING_KEY, {})
    key = (entity, uid)
    if op.kind == "delete":
        # A delete made on another device is a real delete here: the row goes, and the caller records the marker in the
        # change log so every other device removes the record and keeps it removed. A record that is
        # already gone never reaches this point - plan_session counts it as already deleted, not as a conflict.
        obj = _find(db, entity, uid)
        if obj is None:
            raise OpRefused("record_not_found", op.origin_counter)
        db.delete(obj)
        db.flush()
        return
    if key in db.info.get(FAILED_INSERTS_KEY, ()):
        # forgiving (reviewer 2, 29 Nov 2026): the record's insert already became
        # a unique_collision conflict this session; consume follow-up rows for it the same way so
        # the device chain continues - the operator re-enters the record as a NEW row
        raise CreateInsertFailed(op)
    if op.kind == "create":
        if entity == "employees" and _device_role(db, op.origin_device_id) != ASSISTANT:
            raise OpRefused("employee_create_not_supported_yet", op.origin_counter)
        if _find(db, entity, uid) is not None or key in pending:
            raise OpRefused("record_already_exists", op.origin_counter)
        pending[key] = {}
        return
    if (entity, op.field) in SALARY_FIELDS:
        raise OpRefused("salary_needs_effective_date_and_reason", op.origin_counter)
    value = _typed(op, entity)
    column = _column_name(op.field)
    if key in pending:
        values = pending[key]
        if op.field.endswith("_uid"):
            values.update(uids_to_refs(db, entity, {op.field: value}))
        else:
            _check_type(model, column, value, op.origin_counter)
            values[column] = value
        need = EMPLOYEE_REQUIRED_FROM_DEVICE if entity == "employees" else _required_columns(model)
        if entity == "employees" and need <= set(values):
            try:
                _insert_incomplete_employee(db, op, uid, values)
            except IntegrityError:
                pending.pop(key, None)   # the op becomes a conflict upstream; drop the half-built record
                db.info.setdefault(FAILED_INSERTS_KEY, set()).add(key)   # later rows for it are consumed too
                raise
            del pending[key]
        elif _required_columns(model) <= set(values):
            stamp = None
            if entity == "leave_records":   # authorship is main's: the device's created_by/created_at are replaced
                stamp = (values.get("created_by"), values.pop("created_at", None))
                values["created_by"] = "sync:" + op.origin_device_id
                values, placement_notes = _place_leave_record_from_device(db, values, op.origin_counter)
            if entity == NOTICES:
                _apply_salary_notice(db, op, uid, values)
            obj = model(sync_uid=uid, **values)
            db.add(obj)
            try:
                db.flush()
            except IntegrityError:
                pending.pop(key, None)   # the op becomes a conflict upstream; drop the half-built record
                db.info.setdefault(FAILED_INSERTS_KEY, set()).add(key)   # later rows for it are consumed too
                raise
            del pending[key]
            if entity == "leave_records":
                for action, reason in placement_notes:
                    db.add(AuditLog(actor="sync:" + op.origin_device_id, action=action,
                                    entity_type="leave_record", entity_id=str(obj.id), reason=reason))
            if stamp is not None:
                corr = db.info.setdefault(CORRECTIONS_KEY, [])
                if stamp[0] != obj.created_by:
                    corr.append((entity, uid, "created_by", stamp[0], obj.created_by))
                if stamp[1] is not None:
                    corr.append((entity, uid, "created_at", stamp[1], obj.created_at))
        return
    obj = _find(db, entity, uid)
    if obj is None:
        raise OpRefused("record_not_found", op.origin_counter)
    fresh = uid in db.info.get(CREATED_KEY, ())
    if (entity == "employees" and not fresh and op.field not in ASSISTANT_EDIT_EXISTING
            and _device_role(db, op.origin_device_id) == ASSISTANT):
        raise OpRefused("employee_edit_not_allowed", op.origin_counter)
    if entity == "leave_records" and obj.status != "draft":
        raise OpRefused("leave_not_draft_on_main", op.origin_counter)
    if (entity, op.field) in STAMPED_FIELDS:   # authorship stays as main wrote it; main answers with its own row
        db.info.setdefault(CORRECTIONS_KEY, []).append((entity, uid, op.field, value, getattr(obj, column)))
        return
    if op.field.endswith("_uid"):
        new = uids_to_refs(db, entity, {op.field: value})[column]
    else:
        _check_type(model, column, value, op.origin_counter)
        if entity == "employees" and column == "status":
            # The column has no CHECK, so the allowed values are enforced where a device's write arrives: a value no
            # screen reads would leave the row in a state nothing understands.
            from app.employee_status import check_employee_status
            value = check_employee_status(value)
        new = value
    old = getattr(obj, column)
    bases = db.info.get(PLAN_BASES_KEY)
    if bases is not None and not fresh:
        # A5: re-verify the plan-time base inside the UPDATE (compare-and-set). If a concurrent
        # writer - an accepted conflict decision - moved the row after build_context read it, the
        # WHERE matches nothing and the op becomes a "base_moved" conflict instead of overwriting
        # the decision. The successful UPDATE holds the row lock to our commit, so nothing can
        # move the row between this check and the flush below.
        base_key = (entity, uid, op.field)
        planned_text = bases.get(base_key)
        planned = None if planned_text is None else value_of(planned_text, entity, uid, op.field)
        if op.field.endswith("_uid") and planned is not None:
            planned = uids_to_refs(db, entity, {op.field: planned})[column]
        col = model.__table__.c[column]
        condition = col.is_(None) if planned is None else col == planned
        moved = db.execute(model.__table__.update().where(
            model.__table__.c.sync_uid == uid, condition).values(**{column: new})).rowcount != 1
        if moved:
            raise BaseMoved(op, _main_text(db, entity, uid, op.field)[0])
        bases[base_key] = op.new_value   # a later op on the same field builds on this write
        old = planned   # the verified base is the history's old value, not a stale identity-map read
    setattr(obj, column, new)
    if entity == "employees" and old != new and not fresh:
        # Same history as the screen (WRITER DEFAULT): effective date is the day main applied it, the reason names the device.
        why = "Applied from sync device " + op.origin_device_id
        db.add(EmployeeChange(employee_id=obj.id, field_name=column, old_value=None if old is None else str(old),
                              new_value=None if new is None else str(new), effective_date=today_cairo(), reason=why))
        db.add(AuditLog(actor="sync:" + op.origin_device_id, action="employee_updated", entity_type="employee",
                        entity_id=str(obj.id), old_value=f"{column}={old}", new_value=f"{column}={new}", reason=why))
    db.flush()


# ---- business validation of what a session wrote ---------------------------------------------------------------
# Same rights as the screens means the same rules as the screens. Runs after the session is applied and before the
# commit, over every record the session touched, so a rule that spans several fields sees the final values.
# Names only in a refusal. Writer default (not a Mo decision): where a screen only strips text, a device must already
# send it stripped.

FORMULA_OPENERS = ("=", "+", "-", "@", "\t", "\r", "\n")


def _text_ok(value, empty_ok=False):
    return isinstance(value, str) and value == value.strip() and (empty_ok or value != "")


def _bad(reason):
    raise OpRefused(reason)


def validate_touched(db, rows, *, device_id):
    created = {(r["entity"], r["uid"]) for r in rows if r["op"] == "create"}
    touched = sorted({(r["entity"], r["uid"]) for r in rows})
    fields = {}
    for r in rows:
        fields.setdefault((r["entity"], r["uid"]), set()).add(r.get("field"))

    def entry_rule(entity, uid, field, value, reason):
        """Text a device writes into a name or title never opens with a formula character (= + - @, tab, CR, LF).

        The screens' entry rules (name_rules, Mo 1 Dec 2026) already refuse these openers because they allow only
        letters; this is that same refusal, limited to the opening character, so a device cannot reach an export
        with a live formula. An untouched legacy value is not re-checked, as on the screens.
        """
        if ((entity, uid) in created or field in fields.get((entity, uid), ())) and isinstance(value, str) \
                and value[:1] in FORMULA_OPENERS:
            _bad(reason)

    for entity, uid in touched:
        obj = _find(db, entity, uid)
        if obj is None:
            continue   # a pending record is refused by the caller, a deleted one cannot happen (deletes are refused)
        if entity == "departments":
            if not _text_ok(obj.name):
                _bad("department_name_invalid")
            entry_rule(entity, uid, "name", obj.name, "department_name_invalid")
        elif entity == "leave_types":
            if not (_text_ok(obj.code) and _text_ok(obj.name_ar) and _text_ok(obj.name_en)):
                _bad("leave_type_text_invalid")
            if obj.name_zh is not None and not _text_ok(obj.name_zh):
                _bad("leave_type_text_invalid")
            # The screen now requires Arabic, English and Chinese on a NEW leave type; a device may not create less.
            if (entity, uid) in created and not _text_ok(obj.name_zh or ""):
                _bad("leave_type_text_invalid")
        elif entity == "employees":
            if not (_text_ok(obj.full_name) and _text_ok(obj.position)):
                _bad("employee_text_invalid")
            entry_rule(entity, uid, "full_name", obj.full_name, "employee_text_invalid")
            if obj.position != PLACEHOLDER_POSITION:   # main's own placeholder for a device-created employee
                entry_rule(entity, uid, "position", obj.position, "employee_text_invalid")
            if obj.full_name_latin:
                entry_rule(entity, uid, "full_name_latin", obj.full_name_latin, "employee_text_invalid")
            if obj.status not in ("active", "archived", INCOMPLETE):
                _bad("employee_status_invalid")
            if obj.nationality not in ("egyptian", "foreign"):
                _bad("employee_nationality_invalid")
            if obj.nationality == "foreign" and not obj.passport_number:
                _bad("employee_passport_required")
            if not (Decimal(0) < obj.daily_hours <= Decimal(24)) or obj.daily_hours.quantize(Decimal('0.01')) <= 0 or obj.basic_salary < 0:
                _bad("employee_hours_or_salary_invalid")
            if obj.probation_start_date and obj.probation_end_date and obj.probation_end_date < obj.probation_start_date:
                _bad("employee_probation_dates_invalid")
            if not (date(1950, 1, 1) <= obj.hire_date <= date(2100, 1, 1)):
                _bad("employee_hire_date_invalid")
            dept = db.get(Department, obj.department_id)
            if dept is None or not dept.active:
                _bad("employee_department_unavailable")
        elif entity == "leave_records":
            if obj.status != "draft":
                _bad("leave_status_not_draft")
            if obj.confirmed_by or obj.confirmed_at or obj.cancelled_by or obj.cancelled_at or obj.cancellation_reason:
                _bad("leave_authorship_not_allowed")
            if not _text_ok(obj.reason) or obj.end_date < obj.start_date or obj.charged_days <= 0 \
                    or not obj.charged_days.is_finite():
                _bad("leave_dates_or_reason_invalid")
            if obj.calendar_days != (obj.end_date - obj.start_date).days + 1:
                _bad("leave_calendar_days_wrong")
            if obj.charged_days > Decimal(obj.calendar_days):
                _bad("leave_charged_days_too_many")
            emp, lt = db.get(Employee, obj.employee_id), db.get(LeaveType, obj.leave_type_id)
            if emp is None or emp.status != "active" or lt is None or not lt.active:
                _bad("leave_employee_or_type_unavailable")
            if db.scalar(select(LeaveRecord.id).where(
                    LeaveRecord.employee_id == obj.employee_id, LeaveRecord.id != obj.id,
                    LeaveRecord.status != "cancelled", LeaveRecord.start_date <= obj.end_date,
                    LeaveRecord.end_date >= obj.start_date).limit(1)):
                _bad("leave_overlaps_another")
            if (entity, uid) in created:   # same audit row as the screen's draft
                db.add(AuditLog(actor="sync:" + device_id, action="leave_record_created", entity_type="leave_record",
                                entity_id=str(obj.id),
                                new_value=f"{obj.start_date.isoformat()}|{obj.end_date.isoformat()}|{obj.charged_days}",
                                reason=obj.reason))
    db.flush()


def take_corrections(db):
    """Instinct-side corrections queued by apply_op, for the caller to write as main's own change rows after the import."""
    return db.info.pop(CORRECTIONS_KEY, [])


def pending_incomplete(db):
    """Records a session created but never completed. Must be empty before commit."""
    return sorted(db.info.get(PENDING_KEY, {}))


# ---- the plan_session inputs ---------------------------------------------------------------------------------

def _main_text(db, entity, uid, field):
    column = _column_name(field)
    try:
        snap = read_uid_snapshot(db, entity, uid, [column])
    except UnknownParent:
        return None, False
    value = snap.values[field if field.endswith("_uid") else column]
    return (None if value is None else encode_snapshot(entity, uid, {field: value}).decode("utf-8")), True


def _record_exists(db, entity, uid):
    model = _model(entity)
    return db.scalar(select(model.id).where(model.sync_uid == uid)) is not None


def build_context(db, rows, *, device_id, base_main_seq):
    """(main_values, main_deleted, main_touched) for plan_session. Reads only; the session must have no pending writes.

    main_deleted: records the session edits that are missing on main and not created by this session. A delete for a
      record main does not have lands here too: it is a no-op, not a conflict. Nothing is lost by
      not propagating it, because a record main never had was never exported to another device either.
    main_touched: records some OTHER writer changed after base_main_seq, or changed on main and not yet numbered.
    """
    created = {(r["entity"], r["uid"]) for r in rows if r["op"] == "create"}
    recs = {(r["entity"], r["uid"]) for r in rows}
    main_values, main_deleted = {}, set()
    for r in rows:
        if r["op"] == "delete":
            if (r["entity"], r["uid"]) not in created and not _record_exists(db, r["entity"], r["uid"]):
                main_deleted.add((r["entity"], r["uid"]))
            continue
        if r["op"] != "set":
            continue
        e, u, f = r["entity"], r["uid"], r["field"]
        text, exists = _main_text(db, e, u, f)
        if not exists and (e, u) not in created:
            main_deleted.add((e, u))
        elif exists:
            main_values[(e, u, f)] = text
    main_touched = set()
    if recs:
        found = db.execute(select(SyncChangeLog.entity, SyncChangeLog.uid, SyncChangeLog.field).where(
            SyncChangeLog.origin_device_id != device_id,
            (SyncChangeLog.main_seq.is_(None)) | (SyncChangeLog.main_seq > base_main_seq),
            SyncChangeLog.uid.in_({u for _, u in recs}))).all()
        # A field main stamps itself is not an edit a person made: the device may not write it at all, so it can never
        # be the edit a delete disagrees with. Counting it turned every delete of a record the device had just created
        # into delete_against_edit, because main's own authorship row sits above the device's base.
        main_touched = {(e, u) for e, u, f in found if (e, u) in recs and (e, f) not in STAMPED_FIELDS}
    return main_values, main_deleted, main_touched
