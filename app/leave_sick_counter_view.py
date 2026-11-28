"""Sick-days counter for the leave page (display only).

Mo asked for a cumulative sick-days counter with alert thresholds (WhatsApp 2026-11-23 4:49:56 PM, Rule 5), counted
over the calendar year (2026-11-26 10:36:04 EET), and approved a column in the existing balances table with a
one-line certificate warning (option 2, 2026-11-28 19:56:42 EET). This module only reads register entries coded S.
It posts nothing, rejects no day, sends no alert and never touches balances or payroll. Writer default, Mo may
change: thresholds come from the owner default policy because the leave page has no selected policy version.
"""
from collections.abc import Iterable
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.leave_policy_store import OWNER_DEFAULT_POLICY
from app.leave_sick_rolling_window import calendar_sick_alert_state, sick_year_window
from app.models import LeaveRegisterEntry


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
    result = {}
    for employee_id in ids:
        state, _ = calendar_sick_alert_state(
            sick[employee_id], year_days, as_of,
            thresholds=OWNER_DEFAULT_POLICY.sick_alert_thresholds, certificate_flags=flags[employee_id])
        result[employee_id] = {
            'days': state.days,
            'reached': state.reached_thresholds,
            'missing_certificate': state.missing_certificate_days,
        }
    return result
