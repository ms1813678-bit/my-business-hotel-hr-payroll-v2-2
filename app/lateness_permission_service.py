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

from app.lateness_rules import EARLY, LATE, P15, P120
from app.models import AttendanceDailyRecord, AuditLog, Employee, LatenessPermission, PayrollRun

ROLE_OK = ("system_admin", "assistant_manager")
LOCKED = ("approved", "closed")
IGNORE_LIMIT = {LATE: 2, EARLY: 3}


class PermissionRefused(ValueError):
    pass


def month_bounds(day: date) -> tuple[date, date]:
    return day.replace(day=1), day.replace(day=monthrange(day.year, day.month)[1])


def load_lateness_permissions(db: Session, employee_id: int, start: date, end: date) -> dict:
    rows = db.scalars(select(LatenessPermission).where(
        LatenessPermission.employee_id == employee_id,
        LatenessPermission.work_date >= start, LatenessPermission.work_date <= end)).all()
    return {(r.work_date, r.kind): r.code for r in rows}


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
        raise PermissionRefused("هذا الإجراء لمدير الموارد البشرية ومدير المساعد فقط.")
    if kind not in (LATE, EARLY) or code not in (P15, P120) or (code == P15 and kind != LATE):
        raise PermissionRefused("إذن ربع الساعة للتأخير في الحضور فقط. إذن الساعتين للحضور أو الانصراف.")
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
        raise PermissionRefused("هذا الإجراء لمدير الموارد البشرية ومدير المساعد فقط.")
    row = db.get(LatenessPermission, permission_id)
    if row is None:
        raise PermissionRefused("الإذن غير موجود.")
    if _locked(db, row.work_date):
        raise PermissionRefused("شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير الأذونات.")
    db.add(AuditLog(actor=actor.username, action="lateness_permission_removed", entity_type="lateness_permission",
                    entity_id=f"{row.employee_id}:{row.work_date}:{row.kind}", old_value=row.code))
    db.delete(row)
    db.commit()
