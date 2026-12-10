"""A carried-in deduction names the month it came from, and a released carry never applies again.

The later month used to keep deducting an excess from a month that no longer existed: the figure was a bare number with
no origin, so nothing could release it. Each carry is now a record with a source, a target and a state, and cancelling
the source run releases it automatically (Main, 10 Dec 2026). Synthetic data only.
"""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.models import AuditLog, Department, Employee, PayrollCarryIn, PayrollItem, PayrollRun
from app.payroll_carry_in import APPLIED, RELEASED, record_carry_in, release_carry_in, source_of

NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng, autoflush=False) as s:
        dep = Department(name="Reception")
        s.add(dep)
        s.flush()
        s.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                       basic_salary=D("6000"), daily_hours=D("8"),
                       sync_uid="11111111-1111-4111-8111-111111111111"))
        s.flush()
        yield s


def run_with_item(db, start, *, carried_out="0", carried_in="0"):
    end = date(start.year + (start.month == 12), (start.month % 12) + 1, 1)
    run = PayrollRun(period_start=start, period_end=end - (end - start) * 0 - _one_day(), pay_date=start,
                     status="draft", created_by="hr")
    db.add(run)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="E1",
                       employee_name_snapshot="A", department_name_snapshot="Reception", position_snapshot="p",
                       salary_basis=D("6000"), base_salary=D("6000"), daily_hours=D("8"), net_pay=D("6000"),
                       carried_out_amount=D(carried_out), carried_in_deduction=D(carried_in))
    db.add(item)
    db.flush()
    return run, item


def _one_day():
    from datetime import timedelta
    return timedelta(days=1)


def test_a_carry_names_its_source_and_release_stops_it_applying(db):
    nov_run, nov = run_with_item(db, NOV, carried_out="150.00")
    dec_run, dec = run_with_item(db, DEC, carried_in=str(pw._carry_in_for(db, 1, DEC)))
    assert dec.carried_in_deduction == D("150.00")
    carry = record_carry_in(db, dec, created_by="hr")
    assert (carry.source_item_id, carry.target_item_id, carry.state) == (nov.id, dec.id, APPLIED)
    assert source_of(db, 1, DEC) == (nov.id, D("150.00"))

    released = release_carry_in(db, source_item_id=nov.id, reason="الشهر اتلغي", actor="hr")

    assert [row.state for row in released] == [RELEASED]
    assert dec.carried_in_deduction == D("0.00"), "the later draft month no longer deducts it"
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_carry_in_released")).all()
    assert len(audit) == 1 and audit[0].reason == "الشهر اتلغي"
    # The guard: a released source never carries again, so a rebuilt later month cannot pick it up.
    assert source_of(db, 1, DEC) == (None, D("0.00"))
    assert pw._carry_in_for(db, 1, DEC) == D("0.00")


def test_cancelling_the_source_run_releases_what_it_carried(db):
    nov_run, nov = run_with_item(db, NOV, carried_out="150.00")
    dec_run, dec = run_with_item(db, DEC, carried_in="150.00", carried_out="200.00")
    nov_to_dec = record_carry_in(db, dec, created_by="hr")
    jan_run, jan = run_with_item(db, JAN, carried_in="200.00")
    dec_to_jan = record_carry_in(db, jan, created_by="hr")
    assert (nov_to_dec.source_item_id, dec_to_jan.source_item_id) == (nov.id, dec.id)

    pw.cancel_payroll_run(db, dec_run, "hr", reason="الشهر اتلغي بالغلط")

    assert db.get(PayrollCarryIn, dec_to_jan.id).state == RELEASED, "the cancelled month releases its carry"
    assert db.get(PayrollCarryIn, nov_to_dec.id).state == APPLIED, "another month's carry is untouched"
    assert jan.carried_in_deduction == D("0.00"), "the later draft month stops deducting a cancelled month's excess"
    assert source_of(db, 1, JAN) == (None, D("0.00"))


def test_one_target_item_takes_at_most_one_carry(db):
    """The database refuses two carry rows on the same target item: one month takes one carried amount, once."""
    _nov_run, nov = run_with_item(db, NOV, carried_out="150.00")
    _dec_run, dec = run_with_item(db, DEC, carried_in="150.00")
    db.add(PayrollCarryIn(employee_id=1, source_item_id=nov.id, target_item_id=dec.id, amount=D("150.00"),
                          state=APPLIED, created_by="hr"))
    db.flush()
    db.add(PayrollCarryIn(employee_id=1, source_item_id=nov.id, target_item_id=dec.id, amount=D("20.00"),
                          state=APPLIED, created_by="hr"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_the_release_screen_route_needs_a_written_reason_and_then_releases(db, monkeypatch):
    """The screen is the only way HR can act on this record, so the route is tested, not just the service."""
    from types import SimpleNamespace
    from sqlalchemy.orm import sessionmaker
    import app.main as main
    _nov_run, nov = run_with_item(db, NOV, carried_out="150.00")
    dec_run, dec = run_with_item(db, DEC, carried_in="150.00")
    carry = record_carry_in(db, dec, created_by="hr")
    db.commit()
    monkeypatch.setattr(main, "SessionLocal",
                        sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False))
    admin = SimpleNamespace(username="hr")

    refused = main.release_carry_in_route(item_id=dec.id, reason="   ", admin=admin)

    assert refused.status_code == 303 and refused.headers["location"].endswith("?error=carry_release_reason")
    db.expire_all()
    assert db.get(PayrollCarryIn, carry.id).state == APPLIED, "a blank reason releases nothing"

    done = main.release_carry_in_route(item_id=dec.id, reason="الشهر اللي جاي منه اتلغي", admin=admin)

    assert done.headers["location"] == f"/payroll/runs/{dec_run.id}"
    db.expire_all()
    assert db.get(PayrollCarryIn, carry.id).state == RELEASED
    assert db.get(PayrollItem, dec.id).carried_in_deduction == D("0.00")
