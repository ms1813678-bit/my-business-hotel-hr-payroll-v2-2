from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.db import Base
from app.models import Employee, Department, LeaveType, LeaveRecord, AuditLog, LeaveBalanceTransaction, CAIRO_TZ
from app.leave_workflow import LeaveDraftError, create_leave_draft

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
        assert record.status=='draft' and record.start_date==past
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


def test_a_leave_draft_for_a_closed_month_is_tagged_with_the_month_it_was_about(draft_db):
    """Mo's rule of 27 Nov 2026: an entry about a month past its cutoff is never refused or lost - it moves to the open
    month and carries the month it was really about, the way advances and staff actions already do (16 Dec 2026)."""
    from app.open_month import today_cairo

    db, employee, types = draft_db
    today = today_cairo()
    # A month in this draft year whose cutoff (the whole 5th of the next month) has passed: the draft-year rule is a
    # separate, documented floor and this test stays inside it.
    closed_month = date(today.year, 1, 1) if today.month > 2 else date(today.year - 1, 1, 1)
    tagged = command(db, employee, types[0], start_date=closed_month,
                     end_date=date(closed_month.year, closed_month.month, 2), charged_days=Decimal('2'))
    assert tagged.retroactive_for_month == closed_month
    # The dates do not move: the leave happened when it happened.
    assert tagged.start_date == closed_month
    db.rollback()

    open_month = date(today.year, today.month, 1)
    plain = command(db, employee, types[0], start_date=open_month, end_date=open_month, charged_days=Decimal('1'))
    assert plain.retroactive_for_month is None
