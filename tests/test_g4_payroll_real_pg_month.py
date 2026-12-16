"""Group 4 (4ت, wider subset): multi-employee month on real PG, hand-calculated.
Reuses the per-test migrated-DB fixture of test_g4_payroll_real_pg_flow (local-only
guard included). Characterization only; no policy claim.
Oct 2026 (31 days). E1: basic 6000, approved attendance day 09:00-17:00 actual
09:40-16:45 => late 40, early 15; late 40 is deducted in full, early 15 is deducted in full (2 Dec 2026 rules); 55 min; 6000/(8*30)=25/h
=> 55/60*25 = 22.92. E1 net = 6000 + 300 reward - 1000 advance - 200 sanction - 22.92 = 5077.08.
E2: basic 3000 hired 2026-10-15 => 17/31 days => 1645.16; edited: absence 1d =
3000/31 = 96.77, insurance 100, tax 50 => 1398.39. Month total 6475.47."""
from datetime import date, datetime
from decimal import Decimal as D

from sqlalchemy import select

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _seed_extra(c):
    from app.models import (AttendanceDailyRecord, Employee, EmployeeServicePeriod)
    with c.factory() as db:
        e1 = db.scalar(select(Employee))
        dep = e1.department_id
        e2 = Employee(code="MY-PG-0002", full_name="PG Employee Two", department_id=dep, position="p",
                      hire_date=date(2026, 10, 15), status="active", basic_salary=D("3000.00"),
                      daily_hours=D("8"))
        db.add(e2); db.flush()
        db.add(EmployeeServicePeriod(employee_id=e2.id, start_date=date(2026, 10, 15), end_date=None,
                                     start_reason="synthetic"))
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=e1.id, work_date=date(2026, 10, 5),
            scheduled_start_at=datetime(2026, 10, 5, 9, 0), scheduled_end_at=datetime(2026, 10, 5, 17, 0),
            approved_clock_in=datetime(2026, 10, 5, 9, 40), approved_clock_out=datetime(2026, 10, 5, 16, 45),
            manual_clock_in=datetime(2026, 10, 5, 9, 40), manual_clock_out=datetime(2026, 10, 5, 16, 45),
            manual_entry_reason="synthetic", manual_entered_by="pg-admin",
            manual_entered_at=datetime.utcnow(), status="approved", approved_by="pg-admin",
            approved_at=datetime.utcnow()))
        db.commit()
        return e1.id, e2.id


def test_pg_two_employee_month_hand_oracle_and_edit_flow(pgapp):
    from app.models import PayrollItem, PayrollRun
    c = pgapp; _login(c)
    e1, e2 = _seed_extra(c)
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    with c.factory() as db:
        items = {i.employee_id: i for i in db.scalars(select(PayrollItem))}
        a, b = items[e1], items[e2]
        assert (a.late_minutes, a.early_minutes, a.lateness_deduction) == (40, 15, D("22.92"))
        assert a.net_pay == D("5077.00")      # stored in whole pounds
        assert (b.base_salary, b.advance_deduction, b.staff_reward_amount) == (D("1645.16"), D("0.00"), D("0.00"))
        assert b.net_pay == D("1645.00")
        b_id = b.id
    r = c.post(f"/payroll/items/{b_id}/update", data={
        "csrf_token": tok, "absence_days": "1", "insurance_share": "100", "taxes": "50",
        "lateness_deduction": "0"}, follow_redirects=False)
    assert "error" not in r.headers["location"]
    for step in ("approve", "close"):
        assert c.post(f"/payroll/runs/{run_id}/{step}", data={"csrf_token": tok},
                      follow_redirects=False).status_code == 303
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "closed"
        items = {i.employee_id: i for i in db.scalars(select(PayrollItem))}
        assert items[e2].absence_deduction == D("96.77")
        assert items[e2].net_pay == D("1398.00")
        assert items[e1].net_pay == D("5077.00")
        assert sum((i.net_pay for i in items.values()), D("0")) == D("6475.00")


def test_pg_mid_month_salary_change_is_prorated_not_blocked(pgapp):
    """The SQLite proration test's own fixture and figures, on real PG: Oct 2026, 9000 until the 15th and 12000 from
    the 16th => (9000*15 + 12000*16)/31 = 10548.39, with the basis still the rate at the period start.

    This used to pin the opposite (run refused); the source prorates, so the old pin was wrong and contradicted
    tests/test_g4_payroll_midmonth_salary_proration.py (review item 4, 16 Dec 2026). It carried its own numbers, so the
    two tests could drift apart again without either one noticing; it now asserts the same figure as the SQLite test."""
    from app.models import Employee, EmployeeChange, PayrollItem, PayrollRun
    c = pgapp; _login(c)
    with c.factory() as db:
        e1 = db.scalar(select(Employee))
        e1.basic_salary = D("12000.00")
        db.add(EmployeeChange(employee_id=e1.id, field_name="basic_salary", old_value="9000.00",
                              new_value="12000.00", effective_date=date(2026, 10, 16), reason="synthetic"))
        db.commit()
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    assert "error" not in r.headers["location"]
    with c.factory() as db:
        assert db.scalar(select(PayrollRun)) is not None
        item = db.scalar(select(PayrollItem))
        assert item.base_salary == D("10548.39")
        assert item.salary_basis == D("9000.00")


def test_pg_inconsistent_salary_history_is_refused_with_a_named_code(pgapp):
    """A change row that disagrees with the stored salary leaves the opening rate unknown, so the month is refused. The
    refusal has to reach the screen as a code the payroll screen has a sentence for, not the unmapped '1' that reads as
    "call the technician" (review item 4, 16 Dec 2026)."""
    from app.models import Employee, EmployeeChange, PayrollRun
    from app.refusal_messages import sentence_for_code
    c = pgapp; _login(c)
    with c.factory() as db:
        e1 = db.scalar(select(Employee))
        db.add(EmployeeChange(employee_id=e1.id, field_name="basic_salary", old_value="6000.00",
                              new_value="7000.00", effective_date=date(2026, 10, 16), reason="synthetic"))
        db.commit()
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    with c.factory() as db:
        assert db.scalar(select(PayrollRun)) is None
    assert "error=salary_history_inconsistent" in r.headers["location"]
    assert sentence_for_code("salary_history_inconsistent").strip()
