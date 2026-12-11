from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy import select
from app.leave_termination_evidence import read_termination_evidence
from app.models import EmployeeServicePeriod,LeaveRegisterEntry
from tests.test_leave_source_reconciliation import setup_source
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa


def setup(history_context):
    db,e,args=setup_source(history_context,hire=date(2026,2,25),end=date(2026,3,15))
    p=db.scalar(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id==e.id));p.end_date=date(2026,3,15)
    for n in (1,2,3):db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id==e.id,LeaveRegisterEntry.work_date==date(2026,3,n))).code='A'
    db.flush()
    return db,e,dict(selection_id=args['selection_ids'][0],department_id=args['department_id'],end_work_date=date(2026,3,15),
        current_insurance_years=args['current_insurance_years'],age_evaluation_dates=args['age_evaluation_dates'],
        release_evaluated_on=date(2026,3,31),**{k:args[k] for k in ('actor_id','session_id','session_version','expected_epoch')})


def test_end_work_clips_accrual_and_reports_annual_days_no_deduction(history_context):
    db,e,args=setup(history_context)
    r=read_termination_evidence(db,**args)
    assert r.annual_taken_since_hire==4 and r.unknown_service_days_since_hire==0
    assert r.under_six_months is True and r.six_month_boundary == date(2026, 8, 25)
    assert 'six_month_boundary_incomplete_dates' not in r.issues
    annual=next(x for x in r.reconciliation.rows if x.code=='A')
    assert annual.earned_since_opening<Decimal('1.25')
    # Mo 4 Dec 2026 20:55: a 25 Feb hire releases on 1 Mar, so by this evaluation date the days are released.
    assert annual.released_earned_since_opening==annual.earned_since_opening
    assert not r.posting_allowed and not r.automatic_deduction_allowed and not r.settlement_allowed


def test_open_or_wrong_final_period_refuses_termination(history_context):
    db,e,args=setup(history_context)
    with pytest.raises(ValueError,match='final recorded'):read_termination_evidence(db,**{**args,'end_work_date':date(2026,3,16)})
    p=db.scalar(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id==e.id));p.end_date=None;db.flush()
    with pytest.raises(ValueError,match='final recorded'):read_termination_evidence(db,**args)


def test_missing_prior_history_never_becomes_zero_annual_taken(history_context):
    db,e,args=setup(history_context)
    # Current reconciled basisFeb25 needs this day too, so strict reconciliation refuses.
    from sqlalchemy import delete
    db.execute(delete(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id==e.id,LeaveRegisterEntry.work_date==date(2026,3,5)));db.flush()
    with pytest.raises(ValueError,match='Unknown'):read_termination_evidence(db,**args)



def test_missing_day_before_opening_basis_returns_unknown_not_zero(history_context):
    from app.models import Employee
    db,e,args=setup(history_context)
    # OpeningFeb25, actualhireFeb20. No attendance source forFeb20-24.
    e.hire_date=date(2026,2,20)
    p=db.scalar(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id==e.id));p.start_date=date(2026,2,20)
    db.flush()
    r=read_termination_evidence(db,**args)
    assert r.unknown_service_days_since_hire==5 and r.annual_taken_since_hire is None
    assert 'annual_use_history_incomplete_not_zero' in r.issues


def test_hire_service_mismatch_visible_and_post_end_conflict_visible(history_context):
    db,e,args=setup(history_context)
    e.hire_date=date(2026,2,20);db.flush()
    before=read_termination_evidence(db,**args)
    assert 'original_hire_and_first_service_start_disagree' in before.issues
    assert before.annual_taken_since_hire is None
    # Outside targetmonth, projection does not itself inspectthislaterrow.
    db.add(LeaveRegisterEntry(employee_id=e.id,work_date=date(2026,4,1),code='A',source='synthetic',recorded_by='synthetic'));db.flush()
    after=read_termination_evidence(db,**args)
    assert 'register_evidence_after_final_service_end_requires_review' in after.issues
    assert before.evidence_sha256!=after.evidence_sha256


def test_unusable_dates_leave_the_six_month_classification_incomplete(history_context):
    db,e,args=setup(history_context)
    # Recorded hire date after the recorded service end: no comparison is possible,
    # so the classification is incomplete and never guessed.
    e.hire_date=date(2026,4,1);db.flush()
    r=read_termination_evidence(db,**args)
    assert r.under_six_months is None and r.six_month_boundary is None
    assert 'six_month_boundary_incomplete_dates' in r.issues
    assert r.annual_taken_since_hire is None


def test_the_screen_says_when_the_evidence_is_unavailable_not_a_date_mismatch():
    """Decision 17: only a real date disagreement may be shown as a mismatch."""
    from pathlib import Path
    template = (Path('app') / 'templates' / 'leave_termination.html').read_text(encoding='utf-8')
    routes = (Path('app') / 'leave_termination_routes.py').read_text(encoding='utf-8')
    assert 'بيانات الإثبات غير متاحة، وليس السبب اختلاف التاريخ.' in template
    assert "matching final recorded service end" in routes
    assert 'unavailable=True' in routes


def test_rehire_reset_computes_the_current_period_like_a_new_employee(history_context):
    """Mo 4 Dec 2026 21:12 : when the hire date was reset on rehire, the current service period stands on
    its own. No rehire-scope question, no original-hire mismatch, and the earlier period's days and cash-outs do not
    count. The cap stays bounded by the current period."""
    db,e,args=setup(history_context)
    db.add(EmployeeServicePeriod(employee_id=e.id,start_date=date(2024,1,1),end_date=date(2024,12,31)))
    db.add(LeaveRegisterEntry(employee_id=e.id,work_date=date(2024,6,3),code='A',source='synthetic',recorded_by='synthetic'))
    db.flush()
    r=read_termination_evidence(db,**args)
    assert 'multiple_service_periods_rehire_scope_unresolved' not in r.issues
    assert 'original_hire_and_first_service_start_disagree' not in r.issues
    assert r.annual_taken_since_hire==4          # the earlier period's annual day is not this employment
    assert r.six_month_boundary==date(2026,8,25)
    # Without the reset (hire date not the current period start) both questions stay open.
    e.hire_date=date(2026,2,20);db.flush()
    again=read_termination_evidence(db,**args)
    assert 'multiple_service_periods_rehire_scope_unresolved' in again.issues
    assert 'original_hire_and_first_service_start_disagree' in again.issues


def test_the_alerts_heading_does_not_promise_a_block_it_does_not_apply():
    """The section said «تنبيهات تمنع الاعتماد التلقائي» - alerts that block automatic approval - while
    `register_evidence_after_final_service_end_requires_review` is not in BLOCKING_ISSUES, so it blocked nothing.

    The rule the screen follows: a warning that needs a review before approval says so, and a warning that blocks
    nothing never claims to block. The heading says what actually happens and the alert stays visible under it."""
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[1]
              / "app/templates/leave_termination.html").read_text(encoding="utf-8")
    assert "تنبيهات تحتاج مراجعة قبل الاعتماد" in source
    assert "تنبيهات تمنع الاعتماد التلقائي" not in source
    # The alert itself still reaches the page: the heading changed, the list did not.
    assert "{% for a in alerts %}" in source
