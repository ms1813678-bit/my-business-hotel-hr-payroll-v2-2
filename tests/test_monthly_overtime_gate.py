"""True concurrent PostgreSQL transactions in an owned, migrated throwaway schema."""
from datetime import date,datetime
from decimal import Decimal
import threading
from uuid import uuid4
import pytest
from sqlalchemy import create_engine,select,text,func
from sqlalchemy.orm import sessionmaker
from alembic import command
from alembic.config import Config
from app.db import engine
from app.models import AdminAccount,AdminSession,Department,Employee,PayrollRun,PayrollItem,AttendanceDailyRecord,OvertimeDayAward
from app.overtime_day_award import prepare_day_award,confirm_day_award

@pytest.fixture
def committed_day():
    if engine.dialect.name!='postgresql':pytest.skip('Actual migrated PostgreSQL required')
    schema='synthetic_ot_'+uuid4().hex
    with engine.begin() as conn:conn.execute(text('CREATE SCHEMA '+schema))
    local=create_engine(engine.url,connect_args={'options':'-csearch_path='+schema},pool_size=4)
    try:
        with local.begin() as conn:
            cfg=Config('alembic.ini');cfg.attributes['connection']=conn;command.upgrade(cfg,'head')
        Session=sessionmaker(local,autoflush=False)
        with Session.begin() as db:
            admin=AdminAccount(username='synthetic-ot-race',password_hash='not-real',role='system_admin',active=True);db.add(admin);db.flush()
            login=AdminSession(id='synthetic-ot-race-session',admin_account_id=admin.id);db.add(login)
            dept=Department(name='Synthetic OT race',active=True);db.add(dept);db.flush()
            emp=Employee(code='SYN-OT-RACE',full_name='Synthetic OT',department_id=dept.id,position='Synthetic',hire_date=date(2025,1,1),status='active',basic_salary=Decimal(6000),daily_hours=Decimal(8));db.add(emp);db.flush()
            run=PayrollRun(period_start=date(2026,2,1),period_end=date(2026,2,28),pay_date=date(2026,3,5),created_by='synthetic',status='draft');db.add(run);db.flush()
            item=PayrollItem(payroll_run_id=run.id,employee_id=emp.id,employee_code_snapshot=emp.code,employee_name_snapshot=emp.full_name,department_name_snapshot=dept.name,position_snapshot=emp.position,salary_basis=Decimal(6000),base_salary=Decimal(6000),daily_hours=Decimal(8));db.add(item);db.flush()
            a=AttendanceDailyRecord(employee_id=emp.id,work_date=date(2026,2,2),status='approved',scheduled_start_at=datetime(2026,2,2,9),scheduled_end_at=datetime(2026,2,2,17),approved_clock_in=datetime(2026,2,2,9),approved_clock_out=datetime(2026,2,2,19),worked_minutes=600);db.add(a);db.flush()
            auth=dict(actor_id=admin.id,session_id=login.id,session_version=admin.session_version,expected_epoch=None)
            item_id=item.id;attendance_id=a.id
        yield Session,auth,item_id,attendance_id
    finally:
        local.dispose()
        with engine.begin() as conn:conn.execute(text('DROP SCHEMA '+schema+' CASCADE'))



# ---------------- monthly overtime gate (question 14, 8 Dec 2026) ----------------
# Mo's answer "اعمل الصح" at 9:02 to question 14 of the 8 Dec 2026 list: monthly overtime that was already
# approved does not need a day-by-day review when the month is reopened; a new or changed figure is compared
# with the recorded attendance surplus, and above it a written reason is mandatory.

from app.overtime_day_award import month_attendance_surplus_hours


def _closed_month(Session, item_id, hours, amount, net, pay=False):
    """A closed month that accepted this monthly figure, as a reopen finds it."""
    from app.models import AttendanceMonth, PayrollPayment
    with Session.begin() as db:
        item = db.get(PayrollItem, item_id); run = db.get(PayrollRun, item.payroll_run_id)
        run.status = 'closed'; run.overtime_daily_required = False
        item.overtime_hours = Decimal(hours); item.overtime_amount = Decimal(amount)
        item.overtime_approved = True; item.net_pay = Decimal(net)
        if pay:
            db.add(PayrollPayment(payroll_item_id=item.id, amount=1, paid_at=datetime(2026, 3, 5),
                                  method='cash', created_by='synthetic'))
        db.add(AttendanceMonth(period_start=run.period_start, period_end=run.period_end,
                               status='approved', created_by='synthetic'))
        db.flush()
        return run.id


def _reopen(Session, run_id):
    from app.payroll_workflow import reopen_payroll_run
    with Session.begin() as db:
        reopen_payroll_run(db, db.get(PayrollRun, run_id), actor='synthetic', reason='gate test reopen')


def _set_hours(Session, item_id, hours):
    from app.payroll_workflow import update_payroll_item, approve_overtime
    with Session.begin() as db:
        update_payroll_item(db, db.get(PayrollItem, item_id), {'overtime_hours': Decimal(hours)}, 'synthetic')
    with Session.begin() as db:
        approve_overtime(db, db.get(PayrollItem, item_id), 'synthetic')


def _approve(Session, run_id, reason=None):
    """Approve the way the run page does: the screen record is written first, then the approval compares against it."""
    from app.payroll_workflow import approve_payroll_run, capture_reviewed_figures
    with Session.begin() as db:
        run = db.get(PayrollRun, run_id)
        capture_reviewed_figures(db, run, 'synthetic')
    with Session.begin() as db:
        approve_payroll_run(db, db.get(PayrollRun, run_id), 'synthetic', reason=reason)


def _close(Session, run_id):
    from app.payroll_workflow import close_payroll_run
    with Session.begin() as db:
        close_payroll_run(db, db.get(PayrollRun, run_id), 'synthetic')


def _pay(Session, item_id):
    from app.payroll_workflow import add_payroll_payment
    with Session.begin() as db:
        item = db.get(PayrollItem, item_id)
        return add_payroll_payment(db, item, amount=Decimal(item.net_pay), paid_date=date(2026, 3, 5),
                                   method='cash', reference='gate test pay', actor='synthetic')


def _audit(Session, action):
    """The audit rows as plain values: the objects are detached once the session closes."""
    from app.models import AuditLog
    with Session.begin() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)).all()
        return [(row.id, row.reason, row.new_value) for row in rows]


def _surplus(Session, run_id, employee_id):
    from app.overtime_day_award import month_attendance_surplus_hours
    with Session.begin() as db:
        return month_attendance_surplus_hours(db, db.get(PayrollRun, run_id), employee_id)


def test_identical_monthly_overtime_passes_after_reopen(committed_day):
    """Unchanged since the last closure: no day-by-day review, and the comparison is recorded."""
    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, 2, 50, 6050)
    _reopen(Session, run_id)
    _approve(Session, run_id)
    _close(Session, run_id)
    _pay(Session, item_id)
    rows = _audit(Session, 'payroll_monthly_overtime_unchanged')
    assert rows, 'the unchanged comparison against the recorded surplus was not recorded'
    assert '"monthly_hours":"2' in rows[-1][2] and '"attendance_surplus_hours":"2"' in rows[-1][2]


def test_changed_inside_the_surplus_passes_and_records_the_comparison(committed_day):
    """Two hours down to one: inside the recorded surplus, so it passes and the comparison is audited."""
    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, 2, 50, 6050)
    _reopen(Session, run_id)
    _set_hours(Session, item_id, 1)
    _approve(Session, run_id)
    _close(Session, run_id)
    _pay(Session, item_id)
    rows = _audit(Session, 'payroll_monthly_overtime_within_attendance')
    assert rows, 'the comparison was not recorded'
    assert '"monthly_hours":"1' in rows[-1][2]


def test_changed_above_the_surplus_is_refused(committed_day):
    """Eight hours against a two-hour surplus with no written reason: the approval is refused."""
    from app.overtime_day_award import MonthlyOvertimeReasonRequired
    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, 2, 50, 6050)
    _reopen(Session, run_id)
    _set_hours(Session, item_id, 8)
    with pytest.raises(MonthlyOvertimeReasonRequired) as refused:
        _approve(Session, run_id)
    message = str(refused.value)
    assert 'يوم بيوم' in message and 'سببًا مكتوبًا' in message, message
    with Session.begin() as db:
        assert db.get(PayrollRun, run_id).status != 'approved', 'a refused approval must not approve the run'


def test_above_the_surplus_with_a_written_reason_is_accepted_and_audited(committed_day):
    """The same figure with a written reason: approved, closed, paid, and the reason is in the audit."""
    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, 2, 50, 6050)
    _reopen(Session, run_id)
    _set_hours(Session, item_id, 8)
    _approve(Session, run_id, reason='gate test: 8 hours approved by the manager in writing')
    _close(Session, run_id)
    _pay(Session, item_id)
    rows = _audit(Session, 'payroll_monthly_overtime_reason_recorded')
    assert rows, 'the written reason was not recorded'
    body = rows[-1][2]
    assert 'gate test: 8 hours approved by the manager in writing' in body
    assert '"monthly_hours":"8' in body and '"attendance_surplus_hours":"2"' in body


def test_payment_above_the_surplus_is_refused(committed_day):
    """Closing and paying never pass a monthly figure above the recorded surplus on their own."""
    from app.overtime_day_award import MonthlyOvertimeReasonRequired
    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, 8, 200, 6200)
    with pytest.raises(MonthlyOvertimeReasonRequired) as refused:
        _pay(Session, item_id)
    # At payment there is no reason box and no day review screen, so the message names what exists there
    # (Main, 8 Dec 2026).
    message = str(refused.value)
    assert 'افتح الشهر تاني' in message and 'وبعدين ادفع' in message, message
    assert 'يوم بيوم' not in message, message


def test_incomplete_day_is_neither_surplus_nor_zero(committed_day):
    """A day whose evidence is incomplete adds no surplus: the comparison can never be raised by it."""
    from app.overtime_day_source import attendance_duration_diagnostic
    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, 2, 50, 6050)
    with Session.begin() as db:
        run = db.get(PayrollRun, run_id)
        employee_id = db.get(PayrollItem, item_id).employee_id
        surplus = month_attendance_surplus_hours(db, run, employee_id)
    assert surplus == Decimal(2), surplus
    with Session.begin() as db:
        row = db.get(AttendanceDailyRecord, attendance_id)
        # An approved day whose approved clock-out is missing: the day's own evidence cannot be read, so the
        # diagnostic returns issues and no surplus. The stored status stays inside its check constraint.
        row.approved_clock_out = None
        db.flush()
        _scheduled, broken_surplus, issues = attendance_duration_diagnostic(row, date(2026, 2, 2))
        assert issues and broken_surplus is None, (issues, broken_surplus)
        surplus_after = month_attendance_surplus_hours(db, db.get(PayrollRun, run_id), employee_id)
    assert surplus_after == Decimal(0), surplus_after


def test_a_sanction_approved_after_a_partial_payment_comes_off_the_unpaid_remainder(committed_day):
    """reviewer3 through Main, 8 Dec 2026: an item paid in part, closed, reopened, then a sanction approved.

    The refresh used to skip every item that carried a payment, so the sanction stayed at zero, undeducted,
    uncarried and unmentioned. It now comes off the unpaid remainder and the audit names the payment and the
    remainder it was taken from.
    """
    from app.models import AuditLog, PayrollPayment, StaffAction
    from app.payroll_workflow import payment_totals, refresh_draft_run_entries

    Session, auth, item_id, attendance_id = committed_day
    with Session.begin() as db:
        item = db.get(PayrollItem, item_id); run = db.get(PayrollRun, item.payroll_run_id)
        run.status = 'closed'; run.overtime_daily_required = False
        item.overtime_hours = Decimal(0); item.overtime_amount = Decimal(0); item.overtime_approved = True
        item.net_pay = Decimal(7000)
        db.add(PayrollPayment(payroll_item_id=item.id, amount=Decimal(3000), paid_at=datetime(2026, 3, 5),
                              method='cash', created_by='synthetic'))
        db.flush()
        run_id = run.id
    _reopen(Session, run_id)
    with Session.begin() as db:
        item = db.get(PayrollItem, item_id)
        if not item.net_pay:
            item.net_pay = Decimal(7000)   # the stored net a closed month carries
        before = Decimal(item.net_pay)
        db.add(StaffAction(employee_id=item.employee_id, kind='sanction', category='synthetic',
                           title='Synthetic sanction', is_financial=True, amount=Decimal(250),
                           payroll_month=date(2026, 2, 1), reason='synthetic', status='approved',
                           created_by='synthetic', payroll_run_id=item.payroll_run_id))
        db.flush()
        changed = refresh_draft_run_entries(db, db.get(PayrollRun, run_id), 'synthetic')
        assert changed == 1
        assert Decimal(item.staff_sanction_amount) == Decimal(250)
        # The refresh recomputes the item as it does for every item, so the sanction shows up as 250 off the
        # salary basis rather than off the stored figure it found.
        assert Decimal(item.net_pay) == Decimal(item.salary_basis) - Decimal(250) < before
        paid, due, status = payment_totals(db, item)
        assert (paid, status) == (Decimal(3000), 'partially_paid')
        assert due == Decimal(item.net_pay) - Decimal(3000)
        db.flush()   # the session does not autoflush, and the audit row is still pending
        audit = db.scalars(select(AuditLog).where(AuditLog.action == 'payroll_paid_item_deduction_applied')).all()
        assert len(audit) == 1 and '3000' in audit[0].reason


def test_the_paid_item_audit_names_the_net_the_item_actually_stores(committed_day):
    """The audit row used to be built from the rounded net before the item was recomputed and floored.

    Base 4999.60 stores a net of 5000 on a closed month. A payment of 4800 freezes it, then a 100.50 sanction is
    approved: the item ends at 4899 (4999.60 - 100.50 = 4899.10, printed to whole pounds), while the audit named
    4899.50 - a figure that existed nowhere in the item (Main, 10 Dec 2026, 03:41). The two now agree.
    """
    from app.models import AuditLog, PayrollPayment, StaffAction
    from app.payroll_workflow import refresh_draft_run_entries

    Session, auth, item_id, attendance_id = committed_day
    with Session.begin() as db:
        item = db.get(PayrollItem, item_id); run = db.get(PayrollRun, item.payroll_run_id)
        run.status = 'closed'; run.overtime_daily_required = False
        item.base_salary = Decimal('4999.60'); item.salary_basis = Decimal('4999.60')
        item.overtime_hours = Decimal(0); item.overtime_amount = Decimal(0); item.overtime_approved = True
        item.net_pay = Decimal(5000)
        db.add(PayrollPayment(payroll_item_id=item.id, amount=Decimal(4800), paid_at=datetime(2026, 3, 5),
                              method='cash', created_by='synthetic'))
        db.flush()
        run_id = run.id
    _reopen(Session, run_id)
    with Session.begin() as db:
        item = db.get(PayrollItem, item_id)
        db.add(StaffAction(employee_id=item.employee_id, kind='sanction', category='synthetic',
                           title='Synthetic sanction', is_financial=True, amount=Decimal('100.50'),
                           payroll_month=date(2026, 2, 1), reason='synthetic', status='approved',
                           created_by='synthetic', payroll_run_id=item.payroll_run_id))
        db.flush()
        refresh_draft_run_entries(db, db.get(PayrollRun, run_id), 'synthetic')
        assert Decimal(item.net_pay) == Decimal(4899)
        db.flush()
        audit = db.scalars(select(AuditLog).where(AuditLog.action == 'payroll_paid_item_deduction_applied')).all()
        assert len(audit) == 1
        assert audit[0].new_value == '4899.00', audit[0].new_value


def test_a_month_closed_before_the_snapshot_existed_reopens_without_demanding_a_reason(committed_day):
    """Main, 8 Dec 2026: a month approved or closed before this batch carries no monthly snapshot.

    Without a baseline the reopen compared the figure with the attendance surplus as if it were new and demanded a
    written reason for a figure the month had already accepted. The figure it holds is the baseline, recorded as
    recovered, so the unchanged month passes.
    """
    from app.models import AuditLog
    from app.payroll_workflow import approve_payroll_run, capture_reviewed_figures

    Session, auth, item_id, attendance_id = committed_day
    run_id = _closed_month(Session, item_id, hours=3, amount=150, net=6150)
    with Session.begin() as db:
        assert not [row for row in db.scalars(select(AuditLog)).all()
                    if row.action == 'payroll_monthly_overtime_snapshot']
    _reopen(Session, run_id)
    with Session.begin() as db:
        recovered = [row for row in db.scalars(select(AuditLog)).all()
                     if row.action == 'payroll_monthly_overtime_baseline_recovered']
        assert len(recovered) == 1
    with Session.begin() as db:
        run = db.get(PayrollRun, run_id)
        capture_reviewed_figures(db, run, 'synthetic')
        approve_payroll_run(db, run, actor='synthetic')   # no reason: the figure is unchanged since the baseline
        assert run.status == 'approved'
