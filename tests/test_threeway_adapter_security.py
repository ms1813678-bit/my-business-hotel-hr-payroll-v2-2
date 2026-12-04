from datetime import date, time
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import (AuditLog, Department, Employee, EmployeeServicePeriod, SecurityShiftAssignment, ShiftPattern)
from app.threeway_adapter_security import security_facts_for_month


@pytest.fixture
def world():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        sec = Department(name="Security", active=True)
        hk = Department(name="Housekeeping", active=True)
        db.add_all([sec, hk])
        db.flush()
        emps = {}
        for key, dept in (("a", sec), ("b", sec), ("c", sec), ("h", hk)):
            e = Employee(code=key, full_name=key, department_id=dept.id, position="x", hire_date=date(2024, 1, 1),
                         basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active")
            db.add(e)
            db.flush()
            db.add(EmployeeServicePeriod(employee_id=e.id, start_date=date(2024, 1, 1)))
            emps[key] = e
        pats = {}
        for code, s, t in (("DAY", time(8), time(16)), ("LONG_NIGHT", time(20), time(8))):
            p = ShiftPattern(department_id=sec.id, code=code, name=code, start_time=s, end_time=t, active=True,
                             match_before_minutes=60, match_after_minutes=60)
            db.add(p)
            db.flush()
            pats[code] = p
        db.commit()
        yield db, emps, pats
    engine.dispose()


def _assign(db, emp, pat, day):
    db.add(SecurityShiftAssignment(employee_id=emp.id, work_date=day, shift_pattern_id=pat.id))


def _approve(db, day):
    db.add(AuditLog(actor="admin", action="security_roster_day_approved", entity_type="security_roster",
                    entity_id=day.isoformat()))


def test_working_day_has_pattern_times(world):
    db, e, p = world
    _assign(db, e["a"], p["DAY"], date(2026, 11, 3)); _approve(db, date(2026, 11, 3)); db.commit()
    f = security_facts_for_month(db, date(2026, 11, 1), date(2026, 11, 30))[(e["a"].id, date(2026, 11, 3))]
    assert (f.source, f.shift_start, f.shift_end, f.is_off) == ("schedule", time(8), time(16), False)


def test_off_day_on_approved_roster(world):
    db, e, p = world
    _assign(db, e["a"], p["DAY"], date(2026, 11, 3)); _approve(db, date(2026, 11, 3)); db.commit()
    facts = security_facts_for_month(db, date(2026, 11, 1), date(2026, 11, 30))
    assert facts[(e["b"].id, date(2026, 11, 3))].is_off is True
    assert facts[(e["b"].id, date(2026, 11, 3))].shift_start is None
    assert (e["b"].id, date(2026, 11, 4)) not in facts  # day not approved: no claim


def test_overnight_shift_keeps_start_date(world):
    db, e, p = world
    _assign(db, e["a"], p["LONG_NIGHT"], date(2026, 11, 3)); _approve(db, date(2026, 11, 3)); db.commit()
    facts = security_facts_for_month(db, date(2026, 11, 1), date(2026, 11, 30))
    f = facts[(e["a"].id, date(2026, 11, 3))]
    assert (f.shift_start, f.shift_end) == (time(20), time(8))
    assert (e["a"].id, date(2026, 11, 4)) not in facts


def test_month_boundaries(world):
    db, e, p = world
    for d in (date(2026, 10, 31), date(2026, 11, 1), date(2026, 11, 30), date(2026, 12, 1)):
        _assign(db, e["a"], p["DAY"], d); _approve(db, d)
    db.commit()
    keys = {k[1] for k in security_facts_for_month(db, date(2026, 11, 1), date(2026, 11, 30)) if k[0] == e["a"].id}
    assert keys == {date(2026, 11, 1), date(2026, 11, 30)}


def test_employees_outside_security_absent(world):
    db, e, p = world
    _assign(db, e["a"], p["DAY"], date(2026, 11, 3)); _approve(db, date(2026, 11, 3)); db.commit()
    assert not [k for k in security_facts_for_month(db, date(2026, 11, 1), date(2026, 11, 30)) if k[0] == e["h"].id]
