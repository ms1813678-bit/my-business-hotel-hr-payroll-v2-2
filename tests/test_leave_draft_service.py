from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.db import Base
from app.models import Employee, Department, LeaveType, LeaveRecord, AuditLog, LeaveBalanceTransaction, CAIRO_TZ
from app.leave_workflow import LeaveDraftError, create_leave_draft
from app.open_month import today_cairo

@pytest.fixture
def draft_db():
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as db:
        department=Department(name='Synthetic');db.add(department);db.flush()
        employee=Employee(code='TEST',full_name='Synthetic',department_id=department.id,position='Testing',hire_date=date(2020,1,1),status='active',basic_salary=100,daily_hours=8)
        types=[LeaveType(code=code,name_ar=code,name_en=code,active=True) for code in ('annual','sick','casual')]
        db.add_all([employee,*types]);db.commit()
        yield db,employee,types
    engine.dispose()

def command(db,employee,typ,**kw):
    args=dict(employee_id=employee.id,leave_type_id=typ.id,start_date=date(2026,12,10),end_date=date(2026,12,11),charged_days=Decimal('2'),reason='  Synthetic reason  ',actor='test-admin')
    args.update(kw)
    return create_leave_draft(db,**args)

def test_record_creates_draft_audit_no_ledger(draft_db):
    db,e,types=draft_db;r=command(db,e,types[0])
    assert r.status=='draft' and r.reason=='Synthetic reason'
    db.flush()
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))==0
    audit=db.scalars(select(AuditLog)).one()
    assert (audit.actor,audit.action,audit.entity_id,audit.reason)==('test-admin','leave_record_created',str(r.id),'Synthetic reason')
    assert audit.new_value=='2026-12-10|2026-12-11|2'
    db.rollback()
    db.flush()
    assert db.scalar(select(func.count()).select_from(LeaveRecord))==0
    db.flush()
    assert db.scalar(select(func.count()).select_from(AuditLog))==0

# Rule 2 moved the old pre-hire/previous-year pin (date(2020,2,1)) to test_leave_draft_floor below: a draft may no
# longer start before the later of the hire date and the current leave year's 1 January.
@pytest.mark.parametrize('start',[date(2026,1,1),date(2026,12,10)])
def test_recording_has_no_request_notice_gate(draft_db,start):
    db,e,t=draft_db
    assert command(db,e,t[0],start_date=start,end_date=start,charged_days=Decimal('1')).status=='draft'

@pytest.mark.parametrize('start',[date(2025,12,31),date(2019,12,31)])
def test_leave_draft_floor_refuses_before_hire_or_current_leave_year(draft_db,start):
    db,e,t=draft_db
    with pytest.raises(LeaveDraftError) as err:command(db,e,t[0],start_date=start,end_date=start,charged_days=Decimal('1'))
    assert err.value.code=='dates'
    assert not db.new and not db.dirty


def test_a_leave_draft_in_a_later_year_is_refused(draft_db):
    """Mo, 5 Dec 2026: 2026 is the trial year and 2027 starts live operation, so no draft opens for a later year."""
    db,e,t=draft_db
    with pytest.raises(LeaveDraftError) as err:
        command(db,e,t[0],start_date=date(2027,1,5),end_date=date(2027,1,6),charged_days=Decimal('2'))
    assert err.value.code=='year'
    assert not db.new and not db.dirty


def test_a_leave_draft_may_end_in_the_next_year(draft_db):
    """9 Dec 2026: a hotel cannot refuse 29 December to 3 January, so the end may leave the draft year.

    This replaces the earlier pin that refused it: HR would have filed two invented requests for one real absence,
    and the ledger could not say which year the days came from.
    """
    db,e,t=draft_db
    record = command(db,e,t[0],start_date=date(2026,12,31),end_date=date(2027,1,1),charged_days=Decimal('2'))
    assert (record.start_date, record.end_date) == (date(2026,12,31), date(2027,1,1))
    assert record.status == 'draft'


def test_leave_draft_year_is_the_current_one():
    from app.leave_workflow import leave_draft_year
    assert leave_draft_year(today=date(2026,12,5))==2026


def test_leave_draft_floor_is_later_of_hire_date_and_current_leave_year():
    from app.leave_workflow import leave_draft_floor
    assert leave_draft_floor(date(2020,1,1),today=date(2026,12,5))==date(2026,1,1)
    assert leave_draft_floor(date(2026,6,1),today=date(2026,12,5))==date(2026,6,1)


@pytest.mark.parametrize('which',[1,2])
def test_sick_casual_existing_exceptions(draft_db,which):
    db,e,t=draft_db
    assert command(db,e,t[which]).status=='draft'

@pytest.mark.parametrize('kw,code',[
    ({'charged_days':Decimal('NaN')},'dates'),({'charged_days':Decimal('0')},'dates'),
    ({'charged_days':Decimal('3')},'days'),({'end_date':date(2026,12,9)},'dates'),
    ({'reason':'  '},'dates'),({'employee_id':999},'employee'),({'leave_type_id':999},'employee')])
def test_existing_rejection_codes(draft_db,kw,code):
    db,e,t=draft_db
    with pytest.raises(LeaveDraftError) as err:command(db,e,t[0],**kw)
    assert err.value.code==code
    assert not db.new and not db.dirty

def test_overlap_and_cancelled_exception(draft_db):
    db,e,t=draft_db;r=command(db,e,t[0]);db.flush()
    with pytest.raises(LeaveDraftError) as err:command(db,e,t[0])
    assert err.value.code=='overlap'
    r.status='cancelled';db.flush()
    assert command(db,e,t[0]).status=='draft'

def test_ai_and_route_share_historical_recording_rules_and_keep_audits(draft_db):
    from app.ai_agent import execute_plan
    db,e,t=draft_db
    for n,source in enumerate(('service','ai')):
        past=date(2026,2,1+n)
        if source=='service':record=command(db,e,t[0],start_date=past,end_date=past,charged_days=Decimal('1'))
        else:
            result=execute_plan(dict(action='create_leave',employee_id=e.id,leave_type_id=t[0].id,start_date=past.isoformat(),end_date=past.isoformat(),charged_days='1',reason='Synthetic historical entry'),actor='ai-admin',db=db)
            record=db.get(LeaveRecord,result.params['record_id'])
        # The entry is recorded, never refused: a date in a month past its cutoff moves into the open month and keeps
        # the month it was about, through the route and through the AI plan alike (16 Dec 2026).
        assert record.status=='draft' and record.retroactive_for_month==date(past.year, past.month, 1)
        assert (record.start_date.year, record.start_date.month) == (today_cairo().year, today_cairo().month)
    db.flush()
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))==0
    db.flush()
    assert set(db.scalars(select(AuditLog.action)))=={'leave_record_created','ai_leave_record_created'}

@pytest.mark.parametrize('which',['employee','type'])
def test_inactive_employee_or_type_refused(draft_db,which):
    db,e,t=draft_db
    if which=='employee':e.status='archived'
    else:t[0].active=False
    db.flush()
    with pytest.raises(LeaveDraftError) as err:command(db,e,t[0])
    assert err.value.code=='employee'
    db.flush()
    assert db.scalar(select(func.count()).select_from(LeaveRecord))==0


def test_request_only_notice_copy_is_absent():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    assert 'error == "notice"' not in (root/'app/templates/leave.html').read_text(encoding='utf-8')
    assert 'Planned leave is normally requested 72' not in (root/'docs/PROJECT_SPEC.md').read_text(encoding='utf-8')


def test_a_leave_draft_for_a_closed_month_moves_into_the_open_month_and_keeps_its_days(draft_db):
    """Mo's rule of 27 Nov 2026: an entry about a month past its cutoff is never refused or lost - it moves into the
    open month and carries the month it was really about, the way advances and staff actions already do. The dates
    move with it, because the payroll month is read from them (16 Dec 2026)."""
    from app.open_month import first_of_month, today_cairo

    db, employee, types = draft_db
    today = today_cairo()
    # A month in this draft year whose cutoff (the whole 5th of the next month) has passed: the draft-year rule is a
    # separate, documented floor and this test stays inside it.
    closed_month = date(today.year, 1, 1) if today.month > 2 else date(today.year - 1, 1, 1)
    tagged = command(db, employee, types[0], start_date=closed_month,
                     end_date=date(closed_month.year, closed_month.month, 2), charged_days=Decimal('2'))
    assert tagged.retroactive_for_month == closed_month
    open_month = first_of_month(today)
    assert (tagged.start_date, tagged.end_date) == (open_month, date(open_month.year, open_month.month, 2))
    assert tagged.calendar_days == 2
    db.rollback()

    open_month = date(today.year, today.month, 1)
    plain = command(db, employee, types[0], start_date=open_month, end_date=open_month, charged_days=Decimal('1'))
    assert plain.retroactive_for_month is None
    assert plain.start_date == open_month


def test_the_same_days_of_the_month_are_kept_and_a_missing_day_moves_back_without_shortening():
    """The 31st in a 30-day month, and a leave that would run past February's last day, keep their length."""
    from app.leave_workflow import same_days_in_month

    assert same_days_in_month(date(2026, 1, 10), date(2026, 1, 12), date(2026, 2, 1)) == (
        date(2026, 2, 10), date(2026, 2, 12))
    # 31 January for three days: February has no 31st, so the leave sits on its last three days instead.
    assert same_days_in_month(date(2026, 1, 31), date(2026, 2, 2), date(2026, 2, 1)) == (
        date(2026, 2, 26), date(2026, 2, 28))
    assert same_days_in_month(date(2026, 3, 31), date(2026, 3, 31), date(2026, 4, 1)) == (
        date(2026, 4, 30), date(2026, 4, 30))


def test_a_moved_leave_that_collides_stays_where_it_was_and_is_flagged_for_review(draft_db):
    """A collision after the move does not slide the record and does not refuse it: it stays, and HR is told."""
    from app.open_month import first_of_month, today_cairo

    db, employee, types = draft_db
    today = today_cairo()
    open_month = first_of_month(today)
    # Someone else's leave already covers the days the retroactive entry would move onto.
    command(db, employee, types[0], start_date=date(open_month.year, open_month.month, 10),
            end_date=date(open_month.year, open_month.month, 12), charged_days=Decimal('3'))
    closed_month = date(today.year, 1, 1) if today.month > 2 else date(today.year - 1, 1, 1)
    original = (date(closed_month.year, closed_month.month, 10), date(closed_month.year, closed_month.month, 12))
    tagged = command(db, employee, types[0], start_date=original[0], end_date=original[1],
                     charged_days=Decimal('3'))
    assert tagged.retroactive_for_month == closed_month
    assert (tagged.start_date, tagged.end_date) == original, "a colliding entry keeps its own dates"
    db.flush()
    conflict = db.scalars(select(AuditLog).where(AuditLog.action == "leave_retroactive_dates_conflict")).all()
    assert [row.entity_id for row in conflict] == [str(tagged.id)]


def test_the_leave_is_counted_in_the_month_it_moved_to_not_the_month_it_came_from(draft_db):
    """The payroll reader finds the leave in the open month's run and not in the closed month's run."""
    from calendar import monthrange

    from app.models import PayrollItem, PayrollRun
    from app.open_month import first_of_month, today_cairo
    from app.payroll_workflow import absence_leave_conflicts

    db, employee, types = draft_db
    types[0].is_paid = True
    today = today_cairo()
    closed_month = date(today.year, 1, 1) if today.month > 2 else date(today.year - 1, 1, 1)
    record = command(db, employee, types[0], start_date=date(closed_month.year, closed_month.month, 10),
                     end_date=date(closed_month.year, closed_month.month, 12), charged_days=Decimal('3'))
    record.status = "confirmed"
    db.flush()
    item = PayrollItem(employee_id=employee.id, absence_days=Decimal('1'))

    def run_for(month):
        return PayrollRun(period_start=month, period_end=date(month.year, month.month,
                                                              monthrange(month.year, month.month)[1]))

    open_month = first_of_month(today)
    assert absence_leave_conflicts(db, item, run_for(open_month)), "the moved leave belongs to the open month"
    assert not absence_leave_conflicts(db, item, run_for(closed_month)), "it is no longer read in the closed month"

def test_two_leaves_moved_into_the_same_month_are_caught_not_stacked(draft_db):
    """Two retroactive entries about different months land on the same days of the open month: the second is kept on
    its own dates and shown for review instead of sitting silently on top of the first (16 Dec 2026)."""
    from app.open_month import first_of_month, today_cairo

    db, employee, types = draft_db
    today = today_cairo()
    open_month = first_of_month(today)
    first_closed = date(today.year, 1, 1) if today.month > 2 else date(today.year - 1, 1, 1)
    second_closed = date(first_closed.year, 2, 1)
    moved = (date(open_month.year, open_month.month, 10), date(open_month.year, open_month.month, 12))
    first = command(db, employee, types[0], start_date=date(first_closed.year, first_closed.month, 10),
                    end_date=date(first_closed.year, first_closed.month, 12), charged_days=Decimal('3'))
    assert (first.start_date, first.end_date) == moved
    second_original = (date(second_closed.year, second_closed.month, 10),
                       date(second_closed.year, second_closed.month, 12))
    second = command(db, employee, types[0], start_date=second_original[0], end_date=second_original[1],
                     charged_days=Decimal('3'))
    assert (second.start_date, second.end_date) == second_original, "the colliding entry keeps its own dates"
    db.flush()
    conflicts = db.scalars(select(AuditLog).where(AuditLog.action == "leave_retroactive_dates_conflict")).all()
    assert [row.entity_id for row in conflicts] == [str(second.id)]


def test_a_leave_that_crossed_a_month_boundary_is_kept_as_one_block_and_marked_for_review(draft_db):
    """28/11 to 03/12 moved into the open month sits as one block of the same length, so the days it charges are not the
    days it was about. It is kept, and said out loud for review (parent's call, 16 Dec 2026; docs/OPEN_ITEMS.md)."""
    from app.open_month import first_of_month, today_cairo

    db, employee, types = draft_db
    today = today_cairo()
    open_month = first_of_month(today)
    closed = date(today.year, 1, 1) if today.month > 2 else date(today.year - 1, 1, 1)
    start = date(closed.year, closed.month, 28)
    end = date(closed.year + (closed.month == 12), closed.month % 12 + 1, 3)
    record = command(db, employee, types[0], start_date=start, end_date=end, charged_days=Decimal('6'))
    length = (end - start).days
    assert (record.end_date - record.start_date).days == length, "the block keeps its length"
    assert (record.start_date.year, record.start_date.month) == (open_month.year, open_month.month)
    db.flush()
    reviews = db.scalars(select(AuditLog).where(AuditLog.action == "leave_retroactive_cross_month_review")).all()
    assert [row.entity_id for row in reviews] == [str(record.id)]
    assert 'across a month boundary' in reviews[0].reason
