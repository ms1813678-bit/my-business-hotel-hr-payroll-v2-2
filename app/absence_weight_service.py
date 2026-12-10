"""Absence day weights (2 Dec 2026): a recorded absence day deducts 1 day by default, or 2 when HR raises it.

The HR manager and the assistant manager set the weight, only on a day already recorded as absence (code U in the
day register, which comes from fingerprint and attendance files). Refused once a payroll run covering the day is
approved or closed. Deduction per day = basic salary / actual days in the month x weight (app/payroll_math.py).
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (AbsenceDayWeight, AuditLog, EmployeeServicePeriod, LeaveMonthClose, LeaveMonthEarning,
                        LeaveRegisterEntry, PayrollRun)

ROLE_OK = ("system_admin", "finance", "assistant_manager")
LOCKED = ("approved", "closed")


class WeightRefused(ValueError):
    pass


def _check(db, actor, employee_id, work_date):
    if actor.role not in ROLE_OK:
        raise WeightRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    entry = db.scalar(select(LeaveRegisterEntry).where(
        LeaveRegisterEntry.employee_id == employee_id, LeaveRegisterEntry.work_date == work_date))
    if entry is None or entry.code != "U":
        raise WeightRefused("هذا اليوم ليس يوم غياب مسجلًا من الحضور.")
    month_start = work_date.replace(day=1)
    if db.scalar(select(LeaveMonthEarning.id).where(
            LeaveMonthEarning.employee_id == employee_id, LeaveMonthEarning.month_start == month_start)) is not None:
        raise WeightRefused("تم احتساب رصيد الإجازات لهذا الشهر. لا يمكن تغيير وزن الغياب.")
    if db.scalar(select(LeaveMonthClose.id).where(
            LeaveMonthClose.year == work_date.year, LeaveMonthClose.month == work_date.month)) is not None:
        raise WeightRefused("شهر الإجازات مغلق. لا يمكن تغيير وزن الغياب.")
    locked = db.scalar(select(PayrollRun.id).where(
        PayrollRun.period_start <= work_date, PayrollRun.period_end >= work_date,
        PayrollRun.status.in_(LOCKED)).limit(1))
    if locked is not None:
        raise WeightRefused("شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير وزن الغياب.")


def set_weight(db: Session, *, actor, employee_id: int, work_date: date, weight: int, reason: str | None = None):
    if weight not in (1, 2):
        raise WeightRefused("وزن الغياب يوم واحد أو يومان فقط.")
    _check(db, actor, employee_id, work_date)
    row = db.scalar(select(AbsenceDayWeight).where(
        AbsenceDayWeight.employee_id == employee_id, AbsenceDayWeight.work_date == work_date))
    old = 2 if row is not None else 1
    if weight == old:
        return row
    if weight == 2:
        row = AbsenceDayWeight(employee_id=employee_id, work_date=work_date, weight=2, set_by=actor.username,
                               reason=(reason or "").strip() or None)
        db.add(row)
    else:
        db.delete(row)
        row = None
    db.add(AuditLog(actor=actor.username, action="absence_day_weight_set", entity_type="absence_day",
                    entity_id=f"{employee_id}:{work_date}", old_value=str(old), new_value=str(weight),
                    reason=(reason or "").strip() or None))
    # No commit here: the caller owns the transaction, as the other services in this codebase do. A commit inside the
    # service ended the caller's transaction under it and wrote half of a larger change (reviewer3 L19, 438ce82).
    db.flush()
    return row


def _active_service_days(db: Session, employee_id: int, start: date, end: date) -> set:
    periods = db.scalars(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee_id,
        EmployeeServicePeriod.start_date <= end,
        or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date >= start))).all()
    days = set()
    for period in periods:
        first = max(start, period.start_date)
        last = min(end, period.end_date or end)
        for offset in range((last - first).days + 1 if last >= first else 0):
            days.add(date.fromordinal(first.toordinal() + offset))
    return days


def absence_day_weights(db: Session, employee_id: int, start: date, end: date) -> dict:
    """The absent days inside the employee's active service days, each with the weight it is charged at.

    A day weighs 2 when it is recorded as a heavy absence day and 1 otherwise. The weights are returned with
    their dates because a salary that changes inside the month has a different price on each side of the
    change, so payroll needs the days, not only their total.
    """
    active = _active_service_days(db, employee_id, start, end)
    days = [d for d in db.scalars(select(LeaveRegisterEntry.work_date).where(
        LeaveRegisterEntry.employee_id == employee_id, LeaveRegisterEntry.code == "U",
        LeaveRegisterEntry.work_date >= start, LeaveRegisterEntry.work_date <= end)).all() if d in active]
    if not days:
        return {}
    heavy = set(db.scalars(select(AbsenceDayWeight.work_date).where(
        AbsenceDayWeight.employee_id == employee_id,
        AbsenceDayWeight.work_date >= start, AbsenceDayWeight.work_date <= end)).all())
    weights = {d: (2 if d in heavy else 1) for d in sorted(days)}
    # The cap keeps the deduction inside the month's active days, the same cap absence_days_for_period applies.
    remaining = len(active)
    capped = {}
    for day in sorted(weights):
        weight = min(weights[day], remaining)
        if weight:
            capped[day] = weight
            remaining -= weight
    return capped


def absence_days_for_period(db: Session, employee_id: int, start: date, end: date) -> Decimal:
    """Sum of weights of U days inside the employee's active service days of the period.
    U days before hire or after exit are not counted, because the prorated base already leaves them out.
    Capped at the active days so the deduction stays valid."""
    return Decimal(sum(absence_day_weights(db, employee_id, start, end).values()))


def absence_day_weights_bulk(db: Session, employee_ids: list, start: date, end: date) -> dict:
    """The same weights as absence_day_weights for several employees, in a fixed number of queries.

    A payroll close prices every employee at once, so reading the day register, the weights and the service periods
    one employee at a time made the close grow with the roster. The arithmetic is the one above: the same active
    days, the same cap, the same weights.
    """
    ids = [int(employee_id) for employee_id in employee_ids]
    if not ids:
        return {}
    periods: dict = {}
    for period in db.scalars(select(EmployeeServicePeriod).where(
            EmployeeServicePeriod.employee_id.in_(ids),
            EmployeeServicePeriod.start_date <= end,
            or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date >= start))):
        periods.setdefault(period.employee_id, []).append(period)
    active: dict = {}
    for employee_id in ids:
        days = set()
        for period in periods.get(employee_id, []):
            first = max(start, period.start_date)
            last = min(end, period.end_date or end)
            for offset in range((last - first).days + 1 if last >= first else 0):
                days.add(date.fromordinal(first.toordinal() + offset))
        active[employee_id] = days
    u_days: dict = {}
    for employee_id, work_date in db.execute(select(LeaveRegisterEntry.employee_id, LeaveRegisterEntry.work_date).where(
            LeaveRegisterEntry.employee_id.in_(ids), LeaveRegisterEntry.code == "U",
            LeaveRegisterEntry.work_date >= start, LeaveRegisterEntry.work_date <= end)):
        if work_date in active.get(employee_id, set()):
            u_days.setdefault(employee_id, []).append(work_date)
    heavy: dict = {}
    for employee_id, work_date in db.execute(select(AbsenceDayWeight.employee_id, AbsenceDayWeight.work_date).where(
            AbsenceDayWeight.employee_id.in_(ids),
            AbsenceDayWeight.work_date >= start, AbsenceDayWeight.work_date <= end)):
        heavy.setdefault(employee_id, set()).add(work_date)
    weights_by_employee = {}
    for employee_id in ids:
        days = sorted(u_days.get(employee_id, []))
        if not days:
            weights_by_employee[employee_id] = {}
            continue
        remaining = len(active[employee_id])
        capped = {}
        for day in days:
            weight = min(2 if day in heavy.get(employee_id, set()) else 1, remaining)
            if weight:
                capped[day] = weight
                remaining -= weight
        weights_by_employee[employee_id] = capped
    return weights_by_employee
