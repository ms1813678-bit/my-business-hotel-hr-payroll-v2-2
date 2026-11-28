"""Unwired day-only termination evidence. No settlement/deduction or posting.

The six-month classification is computed, not chosen. Writer default: the
boundary is the original hire date plus six calendar months (the day clamped to
the target month's last day), and the recorded service end counts as under six
months only when it falls strictly before that boundary; equality is not under.
When the dates cannot support the comparison (no usable hire date, or a hire
date after the service end) the classification stays incomplete instead of
guessed. The annual-leave amount rule at end of service is still undecided.
"""
from dataclasses import dataclass
from datetime import date
from calendar import monthrange
from hashlib import sha256
import json

from sqlalchemy import select,text,func

from app.department_workbook_guard import bounded_workbook_operation
from app.leave_day_calculations import employed_dates
from app.leave_source_reconciliation import reconcile_selected_opening
from app.models import Employee,EmployeeServicePeriod,LeaveRegisterEntry,LeaveOpeningSelection


def six_month_boundary_date(hire_date, end_work_date):
    """First day no longer under six calendar months, or None when unknowable."""
    if type(hire_date) is not date or type(end_work_date) is not date or hire_date > end_work_date:
        return None
    month_index = hire_date.month - 1 + 6
    year = hire_date.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(hire_date.day, monthrange(year, month)[1]))


@dataclass(frozen=True)
class TerminationEvidence:
    employee_id: int
    end_work_date: date
    reconciliation: object
    negative_scenario_categories: tuple[str,...]
    annual_taken_since_hire: int | None
    unknown_service_days_since_hire: int
    six_month_boundary: date | None
    under_six_months: bool | None
    issues: tuple[str,...]
    evidence_sha256: str
    posting_allowed: bool = False
    automatic_deduction_allowed: bool = False
    settlement_allowed: bool = False


@bounded_workbook_operation
def read_termination_evidence(db,*,selection_id,department_id,end_work_date,
        current_insurance_years,age_evaluation_dates,release_evaluated_on,**identity):
    """Recorded service end must match the explicit date, no active-flag guess.

    The six-month classification is computed from the recorded hire date and
    this service end (writer default: hire date plus six calendar months,
    strict comparison). It is never supplied by the caller and never inferred
    when the dates cannot support it. Unknown employment/register history cannot
    become zero annual use. No rehire rule, no amount.
    """
    if type(end_work_date) is not date:
        raise ValueError('Explicit termination date required.')
    from app.department_workbook_store import _guard
    _guard(db,**identity)
    db.execute(text('LOCK TABLE employees, employee_service_periods, leave_register_entries IN SHARE MODE'))
    selected=db.get(LeaveOpeningSelection,selection_id,populate_existing=True)
    if selected is None:raise ValueError('Explicit confirmed selection required.')
    employee=db.get(Employee,selected.employee_id,populate_existing=True)
    if db.scalar(select(func.count()).select_from(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id==employee.id))>20000:
        raise ValueError('Bounded termination service history required.')
    if db.scalar(select(func.count()).select_from(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id==employee.id))>100000:
        raise ValueError('Bounded termination register history required.')
    if employee is None:raise ValueError('Recorded employee required.')
    hire=employee.hire_date if type(employee.hire_date) is date else None
    dates_complete=hire is not None and hire<=end_work_date
    if dates_complete and (end_work_date-hire).days>36600:
        raise ValueError('Bounded valid termination service history required.')
    periods=db.scalars(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id==employee.id)).all()
    if not periods or any(p.end_date is None or p.end_date>end_work_date or p.start_date>end_work_date for p in periods) or max(p.end_date for p in periods)!=end_work_date:
        raise ValueError('Termination requires matching final recorded service end and no later/open period.')
    result=reconcile_selected_opening(db,selection_ids=(selection_id,),department_id=department_id,
        month_start=end_work_date.replace(day=1),current_insurance_years=current_insurance_years,
        age_evaluation_dates=age_evaluation_dates,release_evaluated_on=release_evaluated_on,**identity)
    if dates_complete:
        service=employed_dates(hire,end_work_date,[(p.start_date,p.end_date) for p in periods])
        entries=db.execute(select(LeaveRegisterEntry.work_date,LeaveRegisterEntry.code).where(
            LeaveRegisterEntry.employee_id==employee.id,LeaveRegisterEntry.work_date>=hire,
            LeaveRegisterEntry.work_date<=end_work_date)).all()
        by_date={row.work_date:row.code for row in entries}
        unknown=sum(day not in by_date or by_date[day] not in ('','A','H','W','S','U') for day in service)
    else:
        service=[];entries=[];by_date={};unknown=0
    issues=['scenario_balances_not_spendable','no_automatic_deduction_or_settlement']
    taken_history_ambiguous=False
    if dates_complete and min(p.start_date for p in periods)!=hire:
        issues.append('original_hire_and_first_service_start_disagree')
        taken_history_ambiguous=True
    outside=db.execute(select(LeaveRegisterEntry.work_date,LeaveRegisterEntry.code).where(
        LeaveRegisterEntry.employee_id==employee.id,LeaveRegisterEntry.work_date>end_work_date)).all()
    if any(r.code not in (None,'—') for r in outside):
        issues.append('register_evidence_after_final_service_end_requires_review')
    if unknown:issues.append('annual_use_history_incomplete_not_zero')
    if any(c.issues for c in result.overlap_candidates):
        issues.append('linked_legacy_leave_evidence_unresolved_no_register_inference')
    boundary=six_month_boundary_date(hire,end_work_date)
    if boundary is None:
        short=None;issues.append('six_month_boundary_incomplete_dates')
    else:
        short=end_work_date<boundary
    if len(periods)!=1:issues.append('multiple_service_periods_rehire_scope_unresolved')
    taken=None if not dates_complete or unknown or taken_history_ambiguous else sum(by_date.get(day)=='A' for day in service)
    negative=tuple(r.code for r in result.rows if r.earned_scenario_balance<0 or r.released_scenario_balance<0)
    source=dict(reconciliation=result.reconciliation_digest,end_work_date=end_work_date.isoformat(),
        hire_date=hire.isoformat() if hire else None,post_end_register=[(r.work_date.isoformat(),r.code) for r in outside],
        register=[(r.work_date.isoformat(),r.code) for r in entries],
        six_month_boundary=boundary.isoformat() if boundary else None,annual_taken=taken,unknown=unknown,issues=issues)
    digest=sha256(json.dumps(source,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return TerminationEvidence(employee.id,end_work_date,result,negative,taken,unknown,boundary,short,tuple(issues),digest)


def service_days_since_hire(hire, end):
    """Whole days from hire to service end; None when either date is unusable.

    Never negative: a hire date after the end is incomplete data, not a count.
    """
    if type(hire) is not date or type(end) is not date or end < hire:
        return None
    return (end - hire).days
