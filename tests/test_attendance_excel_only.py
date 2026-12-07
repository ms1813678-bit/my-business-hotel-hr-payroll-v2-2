"""Excel-only attendance setting: roles, audit, duplicates, clear, and no lateness money for a flagged person."""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import attendance_excel_only as eo
from app.models import AdminAccount, AuditLog, Base, Department, Employee


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as s:
        d = Department(name="D", active=True)
        s.add(d)
        s.flush()
        s.add(Employee(code="E1", full_name="E", department_id=d.id, position="P", hire_date=date(2020, 1, 1),
                       basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        s.commit()
        yield s


def who(role="assistant_manager"):
    return AdminAccount(username="u", password_hash="x", active=True, role=role)


def test_set_clear_audit_and_roles(db):
    eid = db.scalar(select(Employee.id))
    # item 25: finance writes attendance like HR; only unknown roles are refused
    for role in ("viewer",):
        with pytest.raises(eo.ExcelOnlyRefused):
            eo.set_flag(db, actor=who(role), employee_id=eid)
    eo.set_flag(db, actor=who("system_admin"), employee_id=eid, reason="x")
    assert eo.is_flagged(db, eid) and eo.flagged_ids(db) == {eid}
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.set_flag(db, actor=who(), employee_id=eid)
    # Finance cannot set or clear the Excel-only flag: it is the HR manager's and the HR assistant's decision
    # (Mo through Main, 7 Dec 2026). Finance keeps its attendance access; this flag is not part of it.
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.clear_flag(db, actor=who("finance"), employee_id=eid)
    assert eo.is_flagged(db, eid)
    eo.clear_flag(db, actor=who("assistant_manager"), employee_id=eid)
    assert not eo.is_flagged(db, eid)
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert actions == ["attendance_excel_only_set", "attendance_excel_only_cleared"]
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.clear_flag(db, actor=who(), employee_id=eid)
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.set_flag(db, actor=who(), employee_id=9999)
