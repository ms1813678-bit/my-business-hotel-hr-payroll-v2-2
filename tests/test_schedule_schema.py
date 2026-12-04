"""U1: schedule_weeks and schedule_cells (migration 0122). Fresh database per run; synthetic data only."""
import os, subprocess, sys
from datetime import date, time
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Department, Employee, ScheduleCell, ScheduleWeek
from app.schedule_models import is_week_start, week_dates

ROOT = Path(__file__).resolve().parents[1]
SAT = date(2026, 11, 28)  # a Saturday; the week runs into December


def alembic(env, *a):
    return subprocess.run([sys.executable, '-m', 'alembic', *a], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def tables(eng):
    with eng.connect() as c:
        return {r[0] for r in c.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_name IN ('schedule_weeks','schedule_cells')"))}


@pytest.fixture()
def fresh():
    name = 'test_0122_' + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = engine.url.set(database=name)
    env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
    up = alembic(env, 'upgrade', 'head')
    assert up.returncode == 0, up.stdout + up.stderr
    eng = create_engine(url)
    try:
        yield eng, env
    finally:
        eng.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def seed(s):
    dept = Department(name='d-' + uuid4().hex[:6])
    s.add(dept); s.flush()
    emp = Employee(code='E' + uuid4().hex[:8], full_name='Test', department_id=dept.id, position='x',
                   hire_date=date(2026, 1, 1), basic_salary=1, daily_hours=8)
    s.add(emp); s.flush()
    week = ScheduleWeek(department_id=dept.id, week_start=SAT)
    s.add(week); s.flush()
    return dept, emp, week


def rejected(eng, build):
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            dept, emp, week = seed(s)
            s.add(build(dept, emp, week)); s.flush()


def test_migration_up_down_up(fresh):
    eng, env = fresh
    assert tables(eng) == {'schedule_weeks', 'schedule_cells'}
    d = alembic(env, 'downgrade', '0121_payroll_deduction_decisions'); assert d.returncode == 0, d.stdout + d.stderr
    assert tables(eng) == set()
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM pg_proc WHERE proname LIKE 'schedule_%'")).scalar_one() == 0
    u = alembic(env, 'upgrade', 'head'); assert u.returncode == 0, u.stdout + u.stderr
    assert tables(eng) == {'schedule_weeks', 'schedule_cells'}


def test_round_trip_across_two_months(fresh):
    eng, _ = fresh
    with Session(eng) as s:
        dept, emp, week = seed(s)
        assert week.status == 'draft' and week.created_at is not None
        for i, day in enumerate(week_dates(SAT)):
            if i == 0:
                s.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=day, kind='shift', shift_start=time(7, 0)))
            elif i == 1:
                s.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=day, kind='off'))
            else:
                s.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=day, kind='leave', leave_name='Annual'))
        s.commit()
        cells = s.query(ScheduleCell).order_by(ScheduleCell.work_date).all()
        assert [c.work_date for c in cells][0] == date(2026, 11, 28) and cells[-1].work_date == date(2026, 12, 4)
        assert cells[0].shift_start == time(7, 0) and cells[1].kind == 'off' and cells[2].leave_name == 'Annual'
        s.delete(week); s.commit()
        assert s.query(ScheduleCell).count() == 0  # cascade


def test_week_start_must_be_saturday(fresh):
    eng, _ = fresh
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            dept = Department(name='d-' + uuid4().hex[:6]); s.add(dept); s.flush()
            s.add(ScheduleWeek(department_id=dept.id, week_start=date(2026, 11, 29))); s.flush()


def test_week_status_values(fresh):
    eng, _ = fresh
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            dept = Department(name='d-' + uuid4().hex[:6]); s.add(dept); s.flush()
            s.add(ScheduleWeek(department_id=dept.id, week_start=SAT, status='open')); s.flush()
    with Session(eng) as s:
        dept = Department(name='d-' + uuid4().hex[:6]); s.add(dept); s.flush()
        for i, st in enumerate(('draft', 'returned', 'approved')):
            s.add(ScheduleWeek(department_id=dept.id, week_start=date(2026, 11, 7 + 7 * i), status=st))
        s.commit()


def test_week_unique_per_department(fresh):
    eng, _ = fresh
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            dept, emp, week = seed(s)
            s.add(ScheduleWeek(department_id=dept.id, week_start=SAT)); s.flush()


def test_cell_shift_needs_start(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='shift'))


def test_cell_shift_rejects_leave_name(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='shift',
                                                    shift_start=time(7), leave_name='x'))


def test_cell_leave_needs_name(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='leave'))


def test_cell_leave_rejects_shift_start(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='leave',
                                                    leave_name='x', shift_start=time(7)))


def test_cell_off_has_neither(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='off', shift_start=time(7)))
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='off', leave_name='x'))


def test_cell_kind_values(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=SAT, kind='other'))


def test_cell_date_inside_week(fresh):
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=date(2026, 11, 27), kind='off'))
    rejected(fresh[0], lambda d, e, w: ScheduleCell(week_id=w.id, employee_id=e.id, work_date=date(2026, 12, 5), kind='off'))


def test_cell_date_edge_days_accepted_and_update_checked(fresh):
    eng, _ = fresh
    with Session(eng) as s:
        dept, emp, week = seed(s)
        s.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=date(2026, 12, 4), kind='off')); s.commit()
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            s.execute(text("UPDATE schedule_cells SET work_date = date '2026-12-05'")); s.commit()


def test_week_start_move_that_strands_cells_is_refused(fresh):
    eng, _ = fresh
    with Session(eng) as s:
        dept, emp, week = seed(s)
        s.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=SAT, kind='off')); s.commit()
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            s.execute(text("UPDATE schedule_weeks SET week_start = date '2026-12-05'")); s.commit()


def test_cell_unique_per_employee_date(fresh):
    eng, _ = fresh
    with pytest.raises((IntegrityError, DBAPIError)):
        with Session(eng) as s:
            dept, emp, week = seed(s)
            for _ in range(2):
                s.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=SAT, kind='off')); s.flush()


def test_helpers():
    assert is_week_start(SAT) and not is_week_start(date(2026, 11, 29))
    assert week_dates(SAT)[0] == SAT and week_dates(SAT)[-1] == date(2026, 12, 4)
    with pytest.raises(ValueError):
        week_dates(date(2026, 11, 29))
