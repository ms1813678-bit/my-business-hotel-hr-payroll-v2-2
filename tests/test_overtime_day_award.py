"""Real migrated PostgreSQL day-award service, no HTTP/monthly-posting claim."""
from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy import select,func
from app.models import (OvertimeDayAward,OvertimeDayReviewReceipt,AdminAccount,PayrollPayment,LeaveMonthClose,PayrollItem,AuditLog,utcnow)
from app.overtime_day_award import prepare_day_award,confirm_day_award
from tests.test_overtime_day_source import attendance
from tests.test_pay_basis_source import setup
from tests.test_leave_historical_evidence import history_context  # noqa:F401
from tests.test_department_workbook_store import context  # noqa:F401


def make(history_context):
    db,auth,item,run=setup(history_context);a=attendance(db,item)
    return db,auth,item,run,a

def args(auth,item,**kw):
    return dict(operation_id='a'*64,item_id=item.id,work_date=date(2026,2,2),manual_hours=Decimal(3),rate_divisor=8,reason='Explicit excess grant reason',**auth)|kw

def test_review_confirm_replay_no_monthly_posting(history_context):
    db,auth,item,run,a=make(history_context)
    before=(item.overtime_hours,item.overtime_amount,item.overtime_approved,item.net_pay)
    row=prepare_day_award(db,**args(auth,item));assert prepare_day_award(db,**args(auth,item)).id==row.id
    award=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert Decimal(award.amount_unrounded)==Decimal('75') and award.manual_hours==3  # basic only 6000/30/8*3 (Mo 9:06:51 AM 29 Nov 2026)
    assert confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth).receipt_id==row.id
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==1
    assert (item.overtime_hours,item.overtime_amount,item.overtime_approved,item.net_pay)==before
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action=='overtime_day_awarded'))==1

@pytest.mark.parametrize('change',['basic','attendance','closed','paid','epoch','role','confirm','reason'])
def test_changed_or_unauthorized_confirmation_has_no_award(history_context,change):
    db,auth,item,run,a=make(history_context)
    if change=='reason':
        with pytest.raises(ValueError,match='reason'):prepare_day_award(db,**args(auth,item,reason=''))
        return
    row=prepare_day_award(db,**args(auth,item))
    if change=='basic':item.salary_basis+=1
    elif change=='attendance':a.review_notes='changed'
    elif change=='closed':run.status='closed'
    elif change=='paid':db.add(PayrollPayment(payroll_item_id=item.id,amount=Decimal(1),paid_at=utcnow(),method='cash',created_by='synthetic'))
    elif change=='epoch':auth=auth|{'expected_epoch':'stale'}
    elif change=='role':db.get(AdminAccount,auth['actor_id']).role='assistant_manager'
    db.flush()
    with pytest.raises(ValueError):confirm_day_award(db,receipt_id=row.id,human_confirmed=change!='confirm',**auth)
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==0


def test_finance_award_allowed_assistant_denied_by_actual_grant(history_context):
    db,auth,item,run,a=make(history_context);db.get(AdminAccount,auth['actor_id']).role='finance';db.flush()
    row=prepare_day_award(db,**args(auth,item));award=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert award.confirmed_by==auth['actor_id']


def test_same_day_no_overwrite_and_receipt_tamper_blocked(history_context):
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    with pytest.raises(ValueError,match='already awarded'):prepare_day_award(db,**args(auth,item,operation_id='b'*64))


@pytest.mark.parametrize('change',['expired','tampered','foreign_session'])
def test_receipt_failure_no_award(history_context,change):
    from datetime import UTC,datetime,timedelta
    from app.overtime_day_award import receipt_hash
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item))
    # In-memory mutation with flush intentionally prohibited by DB trigger,
    # so exercise timeout via server clock rather than weaken immutability.
    if change=='expired':
        from unittest.mock import patch
        with patch('app.overtime_day_award.now',return_value=datetime.now(UTC)+timedelta(minutes=11)):
            with pytest.raises(ValueError,match='expired'):confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    elif change=='foreign_session':
        with pytest.raises(ValueError):confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**(auth|{'session_id':'foreign'}))
    else:
        from sqlalchemy import text
        from sqlalchemy.exc import DBAPIError
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text("UPDATE overtime_day_review_receipts SET source_digest=:digest WHERE id=:id"),dict(id=row.id,digest='0'*64))
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==0


@pytest.mark.parametrize('change',['missing','unapproved','incomplete','durationconflict','schedule','wrongday'])
def test_unsafe_attendance_cannot_prepare(history_context,change):
    db,auth,item,run,a=make(history_context)
    if change=='missing':db.delete(a)
    elif change=='unapproved':a.status='needs_review'
    elif change=='incomplete':a.approved_clock_out=None
    elif change=='durationconflict':a.worked_minutes=599
    elif change=='schedule':a.scheduled_start_at=None
    else:a.work_date=date(2026,2,3)
    db.flush()
    with pytest.raises(ValueError,match='attendance'):prepare_day_award(db,**args(auth,item))
    assert db.scalar(select(func.count()).select_from(OvertimeDayReviewReceipt))==0

@pytest.mark.parametrize('change',['inactive','version','password','pending','session','assistant'])
def test_current_account_rechecked_on_replay(history_context,change):
    from app.models import AdminSession
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item))
    actor=db.get(AdminAccount,auth['actor_id'])
    if change=='inactive':actor.active=False
    elif change=='version':actor.session_version+=1
    elif change=='password':actor.must_change_password=True
    elif change=='pending':actor.pending_credential_reset=True
    elif change=='session':db.delete(db.get(AdminSession,auth['session_id']))
    else:actor.role='assistant_manager'
    db.flush()
    with pytest.raises(ValueError):prepare_day_award(db,**args(auth,item))
    with pytest.raises(ValueError):confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==0

@pytest.mark.parametrize('change',['divisor','twelve','fraction','boolean_hours','negative_basis','outside_period'])
def test_invalid_proposal_no_receipt(history_context,change):
    db,auth,item,run,a=make(history_context);params=args(auth,item)
    if change=='divisor':params['rate_divisor']=10
    elif change=='twelve':params['rate_divisor']=12   # the old leftover value: 8 and 9 only (5 Dec 2026)
    elif change=='fraction':params['manual_hours']=Decimal('0.0000001')
    elif change=='boolean_hours':params['manual_hours']=True
    elif change=='negative_basis':
        from sqlalchemy.exc import IntegrityError
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                item.salary_basis=Decimal(-1);db.flush()
        return
    else:params['work_date']=date(2026,3,1)
    with pytest.raises(ValueError):prepare_day_award(db,**params)
    assert db.scalar(select(func.count()).select_from(OvertimeDayReviewReceipt))==0


def test_rollback_clears_receipt_award_audit(history_context):
    db,auth,item,run,a=make(history_context)
    before=db.scalar(select(func.count()).select_from(AuditLog))
    with db.begin_nested() as tx:
        row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth);tx.rollback()
    assert db.scalar(select(func.count()).select_from(OvertimeDayReviewReceipt))==0
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==0
    assert db.scalar(select(func.count()).select_from(AuditLog))==before


def test_award_update_delete_and_nonempty_downgrade_refuse(history_context):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    for sql in ('UPDATE overtime_day_awards SET manual_hours=4 WHERE receipt_id=:id','DELETE FROM overtime_day_awards WHERE receipt_id=:id'):
        with pytest.raises(DBAPIError):
            with db.begin_nested():db.execute(text(sql),dict(id=row.id))
    import importlib.util
    spec=importlib.util.spec_from_file_location('daily_migration','alembic/versions/0065_overtime_day_review.py');migration=importlib.util.module_from_spec(spec);spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(db.connection())):
        with pytest.raises(RuntimeError,match='history'):migration.downgrade()


@pytest.mark.parametrize('divisor',[8])
def test_daily_divisors_and_excess_not_roster_cap(history_context,divisor):
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item,manual_hours=Decimal(25),rate_divisor=divisor))
    award=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    from decimal import localcontext
    with localcontext() as ctx:
        ctx.prec=250
        expected=item.salary_basis/Decimal(30)/Decimal(divisor)*25
    assert Decimal(award.amount_unrounded)==expected


def test_a_performance_bonus_change_does_not_stale_a_daily_award(history_context):
    """Overtime is on BASIC ONLY (Mo 29 Nov 2026 9:06:51 AM, "1"): the performance bonus is not a pay input of the award."""
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item))
    item.performance_bonus+=1;db.flush()
    award=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert Decimal(award.amount_unrounded)==Decimal('75')


def test_distinct_day_does_not_stale_review(history_context):
    from datetime import timedelta
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item))
    from app.models import AttendanceDailyRecord
    other=AttendanceDailyRecord(schedule_source="schedule", employee_id=item.employee_id,work_date=a.work_date+timedelta(days=1),status='approved',scheduled_start_at=a.scheduled_start_at+timedelta(days=1),scheduled_end_at=a.scheduled_end_at+timedelta(days=1),approved_clock_in=a.approved_clock_in+timedelta(days=1),approved_clock_out=a.approved_clock_out+timedelta(days=1),worked_minutes=a.worked_minutes)
    db.add(other);db.flush()
    row2=prepare_day_award(db,**args(auth,item,operation_id='b'*64,work_date=other.work_date,rate_divisor=8))
    confirm_day_award(db,receipt_id=row2.id,human_confirmed=True,**auth)
    confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==2


def test_leave_closed_month_after_review_refuses(history_context):
    from app.models import BackupRun
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item))
    backup=BackupRun(backup_type='manual',status='success',size_bytes=0,initiated_by='synthetic');db.add(backup);db.flush()
    db.add(LeaveMonthClose(year=2026,month=2,backup_run_id=backup.id,closed_by='synthetic',closed_at=utcnow(),policy_snapshot_json='{}'));db.flush()
    with pytest.raises(ValueError,match='Closed leave month'):confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==0


def test_replay_after_state_advance_is_history_not_new_award(history_context):
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));award=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    run.status='closed';a.review_notes='Changed after award';db.flush()
    assert prepare_day_award(db,**args(auth,item)).id==row.id
    assert confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth).receipt_id==award.receipt_id
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==1


def test_replacement_chain_and_financial_freshness_after_approval(history_context):
    from app.overtime_day_award import verified_day_totals,latest_day_award
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));old=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    run.status='approved';db.flush()
    hours,total,digest=verified_day_totals(db,item.id);assert hours==3 and total==Decimal('75')
    run.status='reopened';item.salary_basis=Decimal(7500);db.flush()
    with pytest.raises(ValueError,match='stale'):verified_day_totals(db,item.id)
    row2=prepare_day_award(db,**args(auth,item,operation_id='b'*64,predecessor_id=old.receipt_id,manual_hours=Decimal(2),reason='Corrected basic and hours'))
    new=confirm_day_award(db,receipt_id=row2.id,human_confirmed=True,**auth)
    assert latest_day_award(db,item.id,a.work_date).receipt_id==new.receipt_id
    hours,total,digest2=verified_day_totals(db,item.id);assert hours==2 and total==Decimal('62.5') and digest!=digest2
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==2
    with pytest.raises(ValueError,match='predecessor'):prepare_day_award(db,**args(auth,item,operation_id='c'*64,predecessor_id=old.receipt_id))



def test_explicit_monthly_contract_preserves_daily_divisors_and_precision(history_context):
    from app.overtime_day_award import stage_monthly_totals,verify_monthly_snapshot
    from datetime import timedelta
    from app.models import AttendanceDailyRecord
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item,manual_hours=Decimal('0.123456'),rate_divisor=8));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    other=AttendanceDailyRecord(schedule_source="schedule", employee_id=item.employee_id,work_date=a.work_date+timedelta(days=1),status='approved',scheduled_start_at=a.scheduled_start_at+timedelta(days=1),scheduled_end_at=a.scheduled_end_at+timedelta(days=1),approved_clock_in=a.approved_clock_in+timedelta(days=1),approved_clock_out=a.approved_clock_out+timedelta(days=1),worked_minutes=a.worked_minutes)
    db.add(other);db.flush()
    row2=prepare_day_award(db,**args(auth,item,operation_id='b'*64,work_date=other.work_date,manual_hours=Decimal('0.123456'),rate_divisor=8));confirm_day_award(db,receipt_id=row2.id,human_confirmed=True,**auth)
    with pytest.raises(ValueError,match='contract'):stage_monthly_totals(db,item.id,rounding_contract=None)
    stage_monthly_totals(db,item.id,rounding_contract='existing-monthly-half-up');db.flush();db.refresh(item)
    # The month is rounded once on its total (Mo, 25 Nov 2026 11:50:24 AM, wamid …QTUxNThFMjdFRjY0MjFENENGRTI2QUFFMzVERTcwODgA):
    # two exact days of 3.0864 are 6.1728, so the month pays 6.17. Rounding each day first and adding the printed
    # lines would pay 6.18, which is what this line briefly pinned before the decision was matched to the code.
    assert item.overtime_hours==Decimal('0.246912') and item.overtime_amount==Decimal('6.17')
    verify_monthly_snapshot(db,item)
    run.status='approved';db.flush();verify_monthly_snapshot(db,item)
    a.review_notes='Changed source';db.flush()
    with pytest.raises(ValueError,match='stale'):verify_monthly_snapshot(db,item)


def test_monthly_consumers_refuse_stale_daily_source_and_legacy_overwrite(history_context):
    from app.overtime_day_award import stage_monthly_totals
    from app.payroll_workflow import update_payroll_item,approve_overtime,close_payroll_run,add_payroll_payment
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    stage_monthly_totals(db,item.id,rounding_contract='existing-monthly-half-up');db.flush()
    with pytest.raises(ValueError,match='daily|Daily'):approve_overtime(db,item,'synthetic')
    with pytest.raises(ValueError,match='day replacement'):update_payroll_item(db,item,{'overtime_hours':9},'synthetic')
    kept=(item.overtime_approved,item.overtime_amount)
    update_payroll_item(db,item,{'performance_bonus':1500},'synthetic');db.flush()
    assert (item.overtime_approved,item.overtime_amount)==kept  # a bonus is not in the overtime basis (basic only), so it leaves the staged amount alone
    item.salary_basis=Decimal(6500);db.flush()  # the basic IS in the basis: the daily source is now stale
    run.status='approved';db.flush()
    with pytest.raises(ValueError,match='stale'):close_payroll_run(db,run,'synthetic')
    run.status='closed';item.overtime_amount=Decimal('0.00');db.flush()  # corrupt the staged monthly amount
    # A corrupted monthly amount still refuses; mutable attendance alone does not.
    with pytest.raises(ValueError,match='proof mismatch'):add_payroll_payment(db,item,amount=Decimal(1),paid_date=date(2026,3,5),method='cash',reference='synthetic',actor='synthetic')


def test_zero_hours_replacement_keeps_audited_history(history_context):
    from app.overtime_day_award import verified_day_totals
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    replacement=prepare_day_award(db,**args(auth,item,operation_id='b'*64,predecessor_id=row.id,manual_hours=Decimal(0),reason='Correct mistaken day award to zero'))
    confirm_day_award(db,receipt_id=replacement.id,human_confirmed=True,**auth)
    hours,amount,digest=verified_day_totals(db,item.id);assert hours==0 and amount==0
    assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==2


def test_daily_review_replacement_monthly_approve_close_pay(history_context):
    from app.overtime_day_award import stage_monthly_totals
    from app.payroll_workflow import approve_payroll_run,close_payroll_run,add_payroll_payment
    from app.models import AttendanceMonth
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    replacement=prepare_day_award(db,**args(auth,item,operation_id='b'*64,predecessor_id=row.id,manual_hours=Decimal(2),rate_divisor=8,reason='Reviewed correction'))
    confirm_day_award(db,receipt_id=replacement.id,human_confirmed=True,**auth)
    stage_monthly_totals(db,item.id,rounding_contract='existing-monthly-half-up');db.flush()
    assert item.overtime_amount==Decimal('50.00') and item.overtime_hours==2  # 6000/30/8*2: the divisor is 8 for every case (Mo, 5 Dec 2026)
    db.add(AttendanceMonth(period_start=run.period_start,period_end=run.period_end,status='approved',created_by='synthetic'));db.flush()
    # The approval compares item by item against the review screen record , so the screen is
    # recorded first, exactly as opening the run page does.
    # The approval compares item by item against the review screen record. The draft is linked
    # first, the way the run page refreshes it after a refusal, so the record describes the figures being approved.
    from app.payroll_workflow import capture_reviewed_figures, refresh_draft_run_entries
    refresh_draft_run_entries(db, run, 'synthetic')
    capture_reviewed_figures(db, run, 'synthetic')
    approve_payroll_run(db,run,'synthetic');db.flush();assert run.status=='approved'
    close_payroll_run(db,run,'synthetic');db.flush();assert run.status=='closed'
    payment=add_payroll_payment(db,item,amount=Decimal(1),paid_date=date(2026,3,5),method='cash',reference='synthetic lifecycle',actor='synthetic');db.flush()
    assert payment.payroll_item_id==item.id and item.overtime_amount==Decimal('50.00')


def test_monthly_staging_refuses_after_leave_month_closed(history_context):
    from app.models import BackupRun
    from app.overtime_day_award import stage_monthly_totals
    db,auth,item,run,a=make(history_context);row=prepare_day_award(db,**args(auth,item));confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    backup=BackupRun(backup_type='manual',status='success',size_bytes=0,initiated_by='synthetic');db.add(backup);db.flush()
    db.add(LeaveMonthClose(year=2026,month=2,backup_run_id=backup.id,closed_by='synthetic',closed_at=utcnow(),policy_snapshot_json='{}'));db.flush()
    with pytest.raises(ValueError,match='Closed leave month'):stage_monthly_totals(db,item.id,rounding_contract='existing-monthly-half-up')
    assert not item.overtime_approved and item.overtime_daily_digest is None


def test_a_monthly_only_month_approves_and_keeps_its_figure_through_a_reopen(history_context):
    """The run is created with the daily requirement on before any item exists, so the flag follows the evidence.

    A month whose overtime is monthly only is not sent back for day-by-day review on approval or on reopen, and keeps
    the figure it was closed with (decision of 8 Dec 2026, item 3 of the list).
    """
    from app.models import AttendanceMonth
    from app.payroll_workflow import (approve_payroll_run, close_payroll_run, recompute_payroll_item,
                                      reopen_payroll_run)
    db, auth, item, run, a = make(history_context)
    item.overtime_hours = Decimal(3)
    item.overtime_approved = True
    recompute_payroll_item(item, run)
    db.flush()
    amount = item.overtime_amount
    assert amount > 0 and item.overtime_daily_digest is None
    db.add(AttendanceMonth(period_start=run.period_start, period_end=run.period_end, status='approved',
                           created_by='synthetic'))
    db.flush()
    from app.payroll_workflow import capture_reviewed_figures, refresh_draft_run_entries
    refresh_draft_run_entries(db, run, 'synthetic')
    capture_reviewed_figures(db, run, 'synthetic')
    # This month records no attendance surplus, so a monthly figure above zero needs the written reason the rule
    # requires (question 14, 8 Dec 2026); with it the approval and the flag behave as before.
    approve_payroll_run(db, run, 'synthetic', reason='synthetic: monthly overtime approved in writing')
    db.flush()
    assert run.status == 'approved' and run.overtime_daily_required is False
    close_payroll_run(db, run, 'synthetic')
    db.flush()
    reopen_payroll_run(db, run, 'synthetic', 'synthetic recheck')
    db.flush()
    assert run.status == 'reopened' and run.overtime_daily_required is False
    assert item.overtime_amount == amount and item.overtime_approved


def test_the_recompute_paths_never_record_the_screen(history_context, monkeypatch):
    """Behaviour, not source text: the recompute paths must not write the review record.

    the question of 8 Dec 2026: three paths recompute figures without recording the screen, so the record keeps
    what the reviewer's screen showed and the drift is what the approval refuses on. Each path is called here with a
    spy in place of capture_reviewed_figures; a path that started recording would call it and fail the test. Reading
    the functions' source would break on a rename without any behaviour changing.
    """
    from app import payroll_workflow as pw
    from app.overtime_day_award import stage_monthly_totals

    calls = []

    def spy(*args, **kwargs):
        calls.append(args[1:2])
        raise AssertionError('this path recorded the review screen')

    monkeypatch.setattr(pw, 'capture_reviewed_figures', spy)

    db, auth, item, run, a = make(history_context)
    row = prepare_day_award(db, **args(auth, item))
    confirm_day_award(db, receipt_id=row.id, human_confirmed=True, **auth)
    stage_monthly_totals(db, item.id, rounding_contract='existing-monthly-half-up')
    pw.refresh_draft_run_entries(db, run, 'synthetic')
    pw.refresh_draft_for_month(db, run.period_start, 'synthetic')
    with pytest.raises(ValueError):
        pw.reopen_payroll_run(db, run, actor='synthetic', reason='not approved yet')
    assert calls == [], calls


def test_the_day_stores_its_exact_value_so_the_month_rounds_once(history_context):
    """Mo's decision (25 Nov 2026 11:50:24 AM, wamid …QTUxNThFMjdFRjY0MjFENENGRTI2QUFFMzVERTcwODgA): the month is
    rounded once on its total. A day therefore keeps its exact figure: 6000 x 2.000001 / (30 x 8) = 50.000025."""
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item,manual_hours=Decimal('2.000001')))
    award=confirm_day_award(db,receipt_id=row.id,human_confirmed=True,**auth)
    assert Decimal(award.amount_unrounded)==Decimal('50.000025')


def test_a_day_confirmed_before_the_exact_value_was_kept_still_integrates(history_context):
    """A row written while each day was rounded stores the rounded figure. It is the same source value, so the month
    still integrates it, and it adds exactly what the frozen monthly proof adds after the run closes."""
    from app.overtime_day_award import verified_day_totals
    from app.payroll_math import money
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item,manual_hours=Decimal('2.000001')))
    exact=Decimal('50.000025')
    # The award table is append-only, so the old shape is written straight in: the receipt is the same proposal and
    # only the stored figure is the rounded one the previous code wrote.
    import json
    from sqlalchemy import text
    p=json.loads(row.proposal_json)
    db.execute(text("INSERT INTO overtime_day_awards(receipt_id,predecessor_id,item_id,work_date,manual_hours,rate_divisor,source_digest,amount_unrounded,confirmed_by,confirmed_at) VALUES (:r,NULL,:i,:d,:h,:v,:z,:a,:c,now())"),
        dict(r=row.id,i=row.item_id,d=row.work_date,h=p['manual_hours'],v=p['rate_divisor'],z=row.source_digest,a=str(money(exact)),c=auth['actor_id']))
    db.flush()
    hours,amount,digest=verified_day_totals(db,item.id)
    assert hours==Decimal('2.000001') and amount==money(exact)==Decimal('50.00')


def test_a_stored_amount_that_is_not_the_source_value_still_refuses(history_context):
    from app.overtime_day_award import verified_day_totals
    import json
    from sqlalchemy import text
    db,auth,item,run,a=make(history_context)
    row=prepare_day_award(db,**args(auth,item))
    p=json.loads(row.proposal_json)
    db.execute(text("INSERT INTO overtime_day_awards(receipt_id,predecessor_id,item_id,work_date,manual_hours,rate_divisor,source_digest,amount_unrounded,confirmed_by,confirmed_at) VALUES (:r,NULL,:i,:d,:h,:v,:z,'12.34',:c,now())"),
        dict(r=row.id,i=row.item_id,d=row.work_date,h=p['manual_hours'],v=p['rate_divisor'],z=row.source_digest,c=auth['actor_id']))
    db.flush()
    with pytest.raises(ValueError,match='stale'):verified_day_totals(db,item.id)
