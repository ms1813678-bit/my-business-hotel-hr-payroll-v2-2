"""Sick-days counter for the leave page (display only).

Mo asked for a cumulative sick-days counter with alert thresholds (WhatsApp 2026-11-23 4:49:56 PM, Rule 5), counted
over the calendar year (2026-11-26 10:36:04 EET), and approved a column in the existing balances table with a
one-line certificate warning (option 2, 2026-11-28 19:56:42 EET). This module only reads register entries coded S.
It posts nothing, rejects no day, sends no alert and never touches balances or payroll. Writer default, Mo may
change: thresholds come from the owner default policy because the leave page has no selected policy version.

D8 (Mo chose option 1): the counter sums the attendance-Excel register S days AND the days of sick LeaveRecords
entered through the program (status confirmed), deduped by date, so a day in both sources counts once. Days that come
only from the program, with no S in the register for that date, are returned as program_only_days: the page flags them
as entered in the program but not yet recorded in the attendance Excel. Writer defaults (not Mo's): the warning is per
day, with a count per employee; draft and cancelled records are not counted; a day in both sources takes the
register certificate flag, and the record's flag only when the register flag is unknown.

Decision 21 (Mo, 3 Dec 2026): a sick day whose certificate status was never recorded is reported as unknown in its own
column, separately from a day explicitly recorded without a certificate. Neither rejects a day.
"""
from collections.abc import Iterable
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.leave_policy_store import OWNER_DEFAULT_POLICY
from app.leave_sick_rolling_window import calendar_sick_alert_state, sick_year_window
from app.models import LeaveRecord, LeaveRegisterEntry, LeaveType


def sick_counter_by_employee(db: Session, employee_ids: Iterable[int], as_of: date) -> dict[int, dict]:
    ids = list(employee_ids)
    start, end = sick_year_window(as_of)
    year_days = frozenset(start + timedelta(days=n) for n in range((end - start).days + 1))
    sick: dict[int, set[date]] = {i: set() for i in ids}
    flags: dict[int, dict[date, bool | None]] = {i: {} for i in ids}
    if ids:
        rows = db.execute(
            select(LeaveRegisterEntry.employee_id, LeaveRegisterEntry.work_date, LeaveRegisterEntry.certificate_attached)
            .where(LeaveRegisterEntry.employee_id.in_(ids), LeaveRegisterEntry.code == 'S',
                   LeaveRegisterEntry.work_date >= start, LeaveRegisterEntry.work_date <= end)
        ).all()
        for employee_id, work_date, certificate in rows:
            sick[employee_id].add(work_date)
            flags[employee_id][work_date] = certificate
    program_only: dict[int, set[date]] = {i: set() for i in ids}
    if ids:
        records = db.execute(
            select(LeaveRecord.employee_id, LeaveRecord.start_date, LeaveRecord.end_date, LeaveRecord.certificate_attached)
            .join(LeaveType, LeaveType.id == LeaveRecord.leave_type_id)
            .where(LeaveRecord.employee_id.in_(ids), LeaveType.code == 'sick', LeaveRecord.status == 'confirmed',
                   LeaveRecord.start_date <= end, LeaveRecord.end_date >= start)
        ).all()
        in_register = {i: set(sick[i]) for i in ids}
        for employee_id, first, last, certificate in records:
            day = max(first, start)
            while day <= min(last, end):
                if day not in in_register[employee_id]:
                    program_only[employee_id].add(day)
                sick[employee_id].add(day)
                if flags[employee_id].get(day) is None:
                    flags[employee_id][day] = certificate
                day += timedelta(days=1)
    result = {}
    for employee_id in ids:
        state, _ = calendar_sick_alert_state(
            sick[employee_id], year_days, as_of,
            thresholds=OWNER_DEFAULT_POLICY.sick_alert_thresholds, certificate_flags=flags[employee_id])
        result[employee_id] = {
            'days': state.days,
            'reached': state.reached_thresholds,
            'missing_certificate': state.missing_certificate_days,
            'unknown_certificate': state.unknown_certificate_days,
            'program_only_days': tuple(d.isoformat() for d in sorted(program_only[employee_id])),
        }
    return result
