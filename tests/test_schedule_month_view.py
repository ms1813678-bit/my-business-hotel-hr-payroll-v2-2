from datetime import date, timedelta

import pytest

from app import schedule_month_view as mv

# Week Sat 28 Nov 2026 to Fri 4 Dec 2026 straddles November and December.
WEEK = [date(2026, 11, 28) + timedelta(days=n) for n in range(7)]
KINDS = {1: mv.WEEKLY, 2: mv.NONE, 3: mv.MONTHLY}


def _kind(_db, dept):
    return KINDS[dept]


def _cells(_db, dept, start, end):
    # the loader may return the whole week, even dates outside the asked month
    return {10: set(WEEK), 11: {date(2026, 11, 28), date(2026, 11, 29)}}


def _employees(_db, dept, start, end):
    return [10, 11]


def test_week_dates_are_sat_to_fri():
    assert WEEK[0].strftime("%A") == "Saturday" and WEEK[-1].strftime("%A") == "Friday"


def test_only_the_months_own_days_count():
    nov = mv.schedule_days_for_month(None, 1, date(2026, 11, 1), date(2026, 11, 30), cell_loader=_cells, kind_resolver=_kind)
    dec = mv.schedule_days_for_month(None, 1, date(2026, 12, 1), date(2026, 12, 31), cell_loader=_cells, kind_resolver=_kind)
    assert nov[10] == set(WEEK[:3])          # 28, 29, 30 Nov
    assert dec[10] == set(WEEK[3:])          # 1 to 4 Dec
    assert nov[11] == {date(2026, 11, 28), date(2026, 11, 29)} and dec[11] == set()


def test_missing_days_listed_for_the_month_only():
    # December needs cells only for December days: employee 10 lacks 5..31 Dec, not the November days
    dec = mv.missing_schedule_days(None, 1, date(2026, 12, 1), date(2026, 12, 7), cell_loader=_cells, kind_resolver=_kind,
                                   employee_loader=_employees)
    assert dec[10] == [date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 7)]
    assert dec[11] == [date(2026, 12, d) for d in range(1, 8)]
    # November end: employee 10 is complete for 28 to 30 Nov, employee 11 lacks 30 Nov
    nov = mv.missing_schedule_days(None, 1, date(2026, 11, 28), date(2026, 11, 30), cell_loader=_cells, kind_resolver=_kind,
                                   employee_loader=_employees)
    assert nov == {11: [date(2026, 11, 30)]}


def test_management_and_security_are_not_asked_for_weekly_cells():
    for dept in (2, 3):
        assert mv.schedule_days_for_month(None, dept, date(2026, 12, 1), date(2026, 12, 31), cell_loader=_cells,
                                          kind_resolver=_kind) == {}
        assert mv.missing_schedule_days(None, dept, date(2026, 12, 1), date(2026, 12, 31), cell_loader=_cells,
                                        kind_resolver=_kind, employee_loader=_employees) == {}


def test_bad_range_and_unbound_seams():
    with pytest.raises(ValueError):
        mv.month_days(date(2026, 12, 2), date(2026, 12, 1))
    assert mv.KIND_RESOLVER is mv.db_kind_resolver


def test_default_loaders_are_the_u1_bindings():
    assert mv.CELL_LOADER is mv.db_cell_loader and mv.EMPLOYEE_LOADER is mv.db_employee_loader


def test_kind_map_is_mos_decision():
    class FakeDepartment:
        def __init__(self, name, name_en=None):
            self.name = name
            self.name_en = name_en

    class FakeDB:
        def __init__(self, departments):
            self.departments = departments

        def get(self, _model, pk):
            return self.departments.get(pk)

    db = FakeDB({1: FakeDepartment("Housekeeping"), 2: FakeDepartment("Reception"),
                 3: FakeDepartment("Security"), 4: FakeDepartment("Administration"),
                 5: FakeDepartment("Maintenance"), 6: FakeDepartment("النظافة", "Housekeeping")})
    assert mv.KIND_RESOLVER(db, 1) == mv.WEEKLY
    assert mv.KIND_RESOLVER(db, 2) == mv.WEEKLY
    assert mv.KIND_RESOLVER(db, 6) == mv.WEEKLY
    assert mv.KIND_RESOLVER(db, 3) == mv.MONTHLY
    assert mv.KIND_RESOLVER(db, 4) == mv.NONE
    assert mv.KIND_RESOLVER(db, 5) == mv.NONE
    assert mv.KIND_RESOLVER(db, 99) == mv.NONE


def test_db_loaders_read_u1_tables_and_ignore_drafts():
    from datetime import time
    from decimal import Decimal

    from app.db import SessionLocal
    from app.models import Department, Employee, ScheduleCell, ScheduleWeek

    with SessionLocal() as db:
        dept = Department(name="قسم اختبار الشهر", name_en="MonthViewTest")
        db.add(dept)
        db.flush()
        emp = Employee(code="MV14", full_name="Month View", department_id=dept.id, position="x", hire_date=date(2020, 1, 1),
                       status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(emp)
        db.flush()
        try:
            returned = ScheduleWeek(department_id=dept.id, week_start=date(2026, 11, 28), status="returned")
            draft = ScheduleWeek(department_id=dept.id, week_start=date(2026, 12, 5), status="draft")
            db.add_all([returned, draft])
            db.flush()
            for week, start in ((returned, date(2026, 11, 28)), (draft, date(2026, 12, 5))):
                for n in range(7):
                    db.add(ScheduleCell(week_id=week.id, employee_id=emp.id, work_date=start + timedelta(days=n), kind="shift",
                                        shift_start=time(8, 0)))
            db.flush()
            got = mv.db_cell_loader(db, dept.id, date(2026, 12, 1), date(2026, 12, 31))
            assert got[emp.id] == {date(2026, 12, d) for d in range(1, 5)}   # the draft week adds nothing
            assert mv.db_employee_loader(db, dept.id, date(2026, 12, 1), date(2026, 12, 31)) == [emp.id]
            miss = mv.missing_schedule_days(db, dept.id, date(2026, 12, 1), date(2026, 12, 31), kind_resolver=lambda *_: mv.WEEKLY)
            assert miss[emp.id][0] == date(2026, 12, 5) and len(miss[emp.id]) == 27
        finally:
            db.rollback()
