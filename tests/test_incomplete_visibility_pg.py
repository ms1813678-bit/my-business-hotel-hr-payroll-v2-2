"""4c v4: a device-created incomplete employee (no service period yet) must not block leave month-close preparation,
must not take part in alias matching, and must not reach the assistant planner context."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.attendance_punch_review_routes import _aliases
from app.db import SessionLocal
from app.leave_close_day_preview import read_close_day_preview
from app.leave_month_close_readiness import prepare_month_close_readiness
from app.models import Department, Employee
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_month_close_readiness import setup


def _pending(db, e, name="Synthetic pending", code="SYN-INC-1", status="incomplete"):
    x = Employee(code=code, full_name=name, department_id=e.department_id, position="-", hire_date=date(2026, 1, 1),
                 status=status, basic_salary=Decimal(0), daily_hours=Decimal(8))
    db.add(x)
    db.flush()
    return x


def test_readiness_skips_incomplete_but_not_other_unresolved(history_context):
    db, e, args = setup(history_context)
    base = prepare_month_close_readiness(db, **args)
    x = _pending(db, e)
    r = prepare_month_close_readiness(db, **args)
    assert x.id not in {row["employee_id"] for row in r["rows"]}
    assert r["source_coverage_prepared"] == base["source_coverage_prepared"]
    x.status = "inactive"          # same record, any other status: still unresolved and still reported
    db.flush()
    r2 = prepare_month_close_readiness(db, **args)
    assert x.id in {row["employee_id"] for row in r2["rows"]}


def test_close_day_preview_skips_incomplete(history_context):
    db, e, args = setup(history_context)
    identity = {k: args[k] for k in ("actor_id", "session_id", "session_version", "expected_epoch")}
    x = _pending(db, e, code="SYN-INC-2")
    r = read_close_day_preview(db, month=date(2026, 2, 1), **identity)
    assert x.id not in {row["employee_id"] for row in r["rows"]}
    x.status = "inactive"
    db.flush()
    r2 = read_close_day_preview(db, month=date(2026, 2, 1), **identity)
    assert x.id in {row["employee_id"] for row in r2["rows"]}


def _sqlite():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_alias_matching_ignores_incomplete_so_a_device_cannot_force_ambiguity():
    with _sqlite()() as db:
        dept = Department(name="alias", active=True)
        db.add(dept)
        db.flush()
        mk = lambda code, name, st: Employee(code=code, full_name=name, department_id=dept.id, position="p",
                                            hire_date=date(2026, 1, 1), status=st, basic_salary=Decimal(1), daily_hours=Decimal(8))
        db.add(mk("AL-1", "Alias Owner", "active"))
        db.add(mk("PD-1", "Alias Owner", "incomplete"))     # same name as the active one
        db.flush()
        aliases, clashes = _aliases(db)                     # incomplete employee takes no part: no clash, name kept
        assert aliases == {"AL-1": 1, "Alias Owner": 1}
        assert clashes == []
        db.get(Employee, 2).status = "active"               # any other status takes part: name left out, code kept
        db.flush()
        aliases, clashes = _aliases(db)                     # Mo Q16 (29 Nov 9:13:53): a shared name does not refuse
        assert aliases == {"AL-1": 1, "PD-1": 2}
        assert clashes == ["Alias Owner"]
        db.get(Employee, 2).fingerprint_id = "AL-1"        # a number equal to another code still refuses
        db.flush()
        with pytest.raises(ValueError, match="ambiguous_employees"):
            _aliases(db)


def test_planner_context_omits_incomplete():
    from app.ai_agent import _plan_context
    tag = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        dept = Department(name="plan-" + tag, active=True)
        db.add(dept)
        db.flush()
        db.add(Employee(code="PL-" + tag, full_name="Zq" + tag + "Pending", department_id=dept.id, position="-",
                        hire_date=date(2026, 1, 1), status="incomplete", basic_salary=Decimal(0), daily_hours=Decimal(8)))
        db.flush()
        assert "Zq" + tag not in str(_plan_context(db))
        db.rollback()
