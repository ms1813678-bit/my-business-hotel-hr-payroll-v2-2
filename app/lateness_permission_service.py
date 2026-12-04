"""Assign and remove lateness permissions P15 and P120 (2 Dec 2026 rules).

P15: once per calendar month, a late arrival of up to 15 minutes. P120: once per calendar month, a late arrival
or an early leave of up to 120 minutes. Never both on one day. The event must exist on an approved attendance day
and be above its ignore limit. It covers minutes up to its limit; the excess is deducted. Changes are refused once a payroll run covering that day is approved or closed.
"""
from calendar import monthrange
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.lateness_rules import EARLY, IGNORE_EARLY_MAX, IGNORE_LATE_MAX, LATE, P15, P120, PERMISSION_LIMIT
from app.models import AttendanceDailyRecord, AuditLog, Employee, LatenessPermission, LatenessWaiver, PayrollRun

ROLE_OK = ("system_admin", "finance", "assistant_manager")
LOCKED = ("approved", "closed")
# The minute bands live in one place (app/lateness_rules.py, Mo's 4 Dec 2026 01:00 message): late 1-3 and early
# 1-6 are ignored. Imported, never restated - a restated copy drifted to late 2 / early 3 and burned the month's
# P15 on a 3-minute late (review item 26, 4 Dec 2026).
IGNORE_LIMIT = {LATE: IGNORE_LATE_MAX, EARLY: IGNORE_EARLY_MAX}


class PermissionRefused(ValueError):
    pass


def month_bounds(day: date) -> tuple[date, date]:
    return day.replace(day=1), day.replace(day=monthrange(day.year, day.month)[1])


def load_lateness_permissions_bulk(db: Session, employee_ids, start: date, end: date) -> dict:
    """The same month permissions for many employees, in one query (payroll close prefetch)."""
    ids = list(employee_ids)
    if not ids:
        return {}
    rows = db.scalars(select(LatenessPermission).where(
        LatenessPermission.employee_id.in_(ids),
        LatenessPermission.work_date >= start, LatenessPermission.work_date <= end)).all()
    by_employee: dict[int, dict] = {}
    for row in rows:
        by_employee.setdefault(row.employee_id, {})[(row.work_date, row.kind)] = row.code
    return by_employee


def load_lateness_permissions(db: Session, employee_id: int, start: date, end: date) -> dict:
    return load_lateness_permissions_bulk(db, [employee_id], start, end).get(employee_id, {})


def _locked(db: Session, day: date) -> bool:
    return db.scalar(select(PayrollRun.id).where(
        PayrollRun.period_start <= day, PayrollRun.period_end >= day,
        PayrollRun.status.in_(LOCKED)).limit(1)) is not None


def _event_minutes(db: Session, employee_id: int, day: date, kind: str) -> int:
    from app.payroll_workflow import record_late_early_minutes
    record = db.scalar(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.employee_id == employee_id, AttendanceDailyRecord.work_date == day,
        AttendanceDailyRecord.status == "approved"))
    if record is None:
        raise PermissionRefused("لا يوجد يوم حضور معتمد لهذا الموظف في هذا التاريخ.")
    late, early = record_late_early_minutes(record)
    return late if kind == LATE else early


def assign(db: Session, *, actor, employee_id: int, work_date: date, kind: str, code: str, reason: str | None):
    if actor.role not in ROLE_OK:
        raise PermissionRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    if kind not in (LATE, EARLY) or code not in (P15, P120):
        raise PermissionRefused("نوع الإذن غير صحيح.")
    if code == P15 and kind != LATE:  # Mo, 2 Dec 2026 19:12: P15 is for a late arrival only
        raise PermissionRefused("إذن ربع الساعة للتأخير في الحضور فقط. استخدم إذن الساعتين للانصراف المبكر.")
    if db.get(Employee, employee_id) is None:
        raise PermissionRefused("الموظف غير موجود.")
    if _locked(db, work_date):
        raise PermissionRefused("شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير الأذونات.")
    minutes = _event_minutes(db, employee_id, work_date, kind)
    if minutes <= IGNORE_LIMIT[kind]:
        raise PermissionRefused("لا يوجد تأخير أو انصراف محتسب في هذا اليوم يحتاج إذنًا.")
    start, end = month_bounds(work_date)
    month = db.scalars(select(LatenessPermission).where(
        LatenessPermission.employee_id == employee_id,
        LatenessPermission.work_date >= start, LatenessPermission.work_date <= end)).all()
    if any(r.code == code for r in month):
        raise PermissionRefused("هذا الإذن مستخدم بالفعل في هذا الشهر.")
    if any(r.work_date == work_date for r in month):
        raise PermissionRefused("لا يجمع إذن الساعتين وإذن ربع الساعة في يوم واحد.")
    row = LatenessPermission(employee_id=employee_id, work_date=work_date, month_start=start, kind=kind, code=code,
                             assigned_by=actor.username, reason=(reason or "").strip() or None)
    db.add(row)
    db.add(AuditLog(actor=actor.username, action="lateness_permission_assigned", entity_type="lateness_permission",
                    entity_id=f"{employee_id}:{work_date}:{kind}", new_value=f"{code} {minutes}min",
                    reason=row.reason))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # a concurrent assignment won: the database enforces once per month and one per day
        raise PermissionRefused("هذا الإذن مستخدم بالفعل في هذا الشهر أو لهذا اليوم إذن آخر.") from None
    return row


def remove(db: Session, *, actor, permission_id: int):
    if actor.role not in ROLE_OK:
        raise PermissionRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    row = db.get(LatenessPermission, permission_id)
    if row is None:
        raise PermissionRefused("الإذن غير موجود.")
    if _locked(db, row.work_date):
        raise PermissionRefused("شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير الأذونات.")
    db.add(AuditLog(actor=actor.username, action="lateness_permission_removed", entity_type="lateness_permission",
                    entity_id=f"{row.employee_id}:{row.work_date}:{row.kind}", old_value=row.code))
    db.delete(row)
    db.commit()


# ---- Waivers (Mo, 2 Dec 2026 18:39): cancel one day's deduction or the whole month's ----

def load_lateness_waivers_bulk(db: Session, employee_ids, start: date, end: date) -> dict:
    """The same waivers for many employees, in one query (payroll close prefetch)."""
    ids = list(employee_ids)
    if not ids:
        return {}
    rows = db.scalars(select(LatenessWaiver).where(
        LatenessWaiver.employee_id.in_(ids), LatenessWaiver.month_start <= end,
        LatenessWaiver.month_start >= start.replace(day=1))).all()
    grouped: dict[int, list] = {}
    for row in rows:
        grouped.setdefault(row.employee_id, []).append(row)
    result: dict[int, tuple[set, bool]] = {}
    for employee_id, employee_rows in grouped.items():
        days = {r.work_date for r in employee_rows if r.scope == "day" and start <= r.work_date <= end}
        whole = any(r.scope == "month" for r in employee_rows)
        result[employee_id] = (days, whole)
    return result


def load_lateness_waivers(db: Session, employee_id: int, start: date, end: date) -> tuple[set, bool]:
    """Waived days in [start, end], and whether a whole-month waiver overlaps the period."""
    return load_lateness_waivers_bulk(db, [employee_id], start, end).get(employee_id, (set(), False))


def _month_locked(db: Session, first: date) -> bool:
    start, end = month_bounds(first)
    return db.scalar(select(PayrollRun.id).where(
        PayrollRun.period_start <= end, PayrollRun.period_end >= start,
        PayrollRun.status.in_(LOCKED)).limit(1)) is not None


def _check_waiver(db, actor, employee_id, reason):
    if actor.role not in ROLE_OK:
        raise PermissionRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    if db.get(Employee, employee_id) is None:
        raise PermissionRefused("الموظف غير موجود.")
    reason = (reason or "").strip()
    if not reason:
        raise PermissionRefused("سبب إلغاء الخصم مطلوب.")
    return reason


def waive_day(db: Session, *, actor, employee_id: int, work_date: date, reason: str | None):
    reason = _check_waiver(db, actor, employee_id, reason)
    if _locked(db, work_date):
        raise PermissionRefused("شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن إلغاء الخصم.")
    record = db.scalar(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.employee_id == employee_id, AttendanceDailyRecord.work_date == work_date,
        AttendanceDailyRecord.status == "approved"))
    if record is None:
        raise PermissionRefused("لا يوجد يوم حضور معتمد لهذا الموظف في هذا التاريخ.")
    from app.payroll_workflow import record_late_early_minutes
    late, early = record_late_early_minutes(record)
    if late <= IGNORE_LIMIT[LATE] and early <= IGNORE_LIMIT[EARLY]:
        raise PermissionRefused("لا يوجد تأخير أو انصراف محتسب في هذا اليوم.")
    # Decision 20: a permission already covering the whole event leaves nothing to waive. Refuse only when every
    # event above its ignore limit is covered: a P15-covered 10-minute late must not block waiving an uncovered
    # 40-minute early leave, because those 40 minutes are still being deducted (review item 27, 4 Dec 2026).
    needs = {LATE: late > IGNORE_LIMIT[LATE], EARLY: early > IGNORE_LIMIT[EARLY]}
    covered = {LATE: False, EARLY: False}
    for (_day, kind), code in load_lateness_permissions(db, employee_id, work_date, work_date).items():
        limit = PERMISSION_LIMIT.get(code)
        if kind in covered and limit is not None:
            covered[kind] = (late if kind == LATE else early) <= limit
    if all(covered[kind] or not needs[kind] for kind in (LATE, EARLY)):
        raise PermissionRefused("لا يوجد خصم لهذا اليوم حتى يُعفى منه.")
    row = LatenessWaiver(employee_id=employee_id, scope="day", work_date=work_date,
                         month_start=month_bounds(work_date)[0], reason=reason, waived_by=actor.username)
    db.add(row)
    db.add(AuditLog(actor=actor.username, action="lateness_waiver_day", entity_type="lateness_waiver",
                    entity_id=f"{employee_id}:{work_date}", new_value=f"late {late}min, early {early}min",
                    reason=reason))
    return _commit(db, row)


def waive_month(db: Session, *, actor, employee_id: int, month_start: date, reason: str | None):
    reason = _check_waiver(db, actor, employee_id, reason)
    first = month_start.replace(day=1)
    if _month_locked(db, first):
        raise PermissionRefused("شهر الرواتب معتمد أو مغلق. لا يمكن إلغاء الخصم.")
    row = LatenessWaiver(employee_id=employee_id, scope="month", work_date=None, month_start=first,
                         reason=reason, waived_by=actor.username)
    db.add(row)
    db.add(AuditLog(actor=actor.username, action="lateness_waiver_month", entity_type="lateness_waiver",
                    entity_id=f"{employee_id}:{first:%Y-%m}", new_value="whole month", reason=reason))
    return _commit(db, row)


def _commit(db, row):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise PermissionRefused("تم إلغاء الخصم لهذا اليوم أو الشهر من قبل.") from None
    return row


def remove_waiver(db: Session, *, actor, waiver_id: int, reason: str | None = None):
    if actor.role not in ROLE_OK:
        raise PermissionRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    row = db.get(LatenessWaiver, waiver_id)
    if row is None:
        raise PermissionRefused("إلغاء الخصم غير موجود.")
    if _month_locked(db, row.month_start):
        raise PermissionRefused("شهر الرواتب معتمد أو مغلق. لا يمكن التراجع عن إلغاء الخصم.")
    db.add(AuditLog(actor=actor.username, action="lateness_waiver_removed", entity_type="lateness_waiver",
                    entity_id=f"{row.employee_id}:{row.work_date or row.month_start:%Y-%m-%d}",
                    old_value=row.scope, reason=(reason or "").strip() or None))
    db.delete(row)
    db.commit()
