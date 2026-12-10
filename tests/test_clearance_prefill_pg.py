"""Clearance prefill on a real PostgreSQL database (fresh migrated database per test, dropped after).
Covers what the SQLite unit tests cannot: the leave-decision audit read, payroll-item selection and the debt tables."""
import json, os, subprocess, sys, uuid
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

ADMIN_URL = (make_url(os.environ["G4_PG_ADMIN_URL"]) if os.environ.get("G4_PG_ADMIN_URL")
             else make_url(os.environ["DATABASE_URL"]).set(database="postgres"))
if ADMIN_URL.host not in ("127.0.0.1", "localhost", "::1"):
    pytest.skip("needs a local PostgreSQL", allow_module_level=True)

from app.employee_debts import record_debt_payment
from app.leave_termination_decision import ACTION, ENTITY, entity_key
from app.models import (AdvanceInstallment, AdvanceRequest, AuditLog, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, PayrollItem, PayrollRun)
from app.clearance_prefill import prefill

END = date(2026, 3, 15)


@pytest.fixture()
def db():
    name = "cp_" + uuid.uuid4().hex[:12]
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" ENCODING UTF8 TEMPLATE template0'))
    engine = None
    try:
        url = ADMIN_URL.set(database=name).render_as_string(hide_password=False)
        subprocess.run([sys.executable, "-m", "scripts.initialize_database"], env=dict(os.environ, DATABASE_URL=url),
                       check=True, capture_output=True)
        engine = create_engine(url)
        with sessionmaker(bind=engine, autoflush=False)() as s:
            dep = Department(name="Reception"); s.add(dep); s.flush()
            s.add(Employee(code="E1", full_name="Dummy E1", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                           basic_salary=D("3000"), daily_hours=D("8"), sync_uid="11111111-1111-4111-8111-111111111111"))
            s.flush()
            s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=END, start_reason="s"))
            s.commit()
            yield s
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


PAYLOAD = dict(operation_id="a" * 64, evidence_sha256="b" * 64, mode="days", days="2", under_six_months=False,
               entitlement_cancelled=False, information_amount="200.00",
               information_valuation="owner decision 29 Nov: decided days x basic salary only / 30, bonuses excluded from all dues and deductions",
               basis=None, deduction_valuation=None)


def decision(db, **over):
    db.add(AuditLog(actor="hr", action=ACTION, entity_type=ENTITY, entity_id=entity_key(1, END),
                    new_value=json.dumps(dict(PAYLOAD, **over)), reason="r"))
    db.flush()


def advance(db, month):
    adv = AdvanceRequest(employee_id=1, request_date=date(2026, 1, 18), payroll_month=date(2026, 1, 1), amount=D("1300"),
                         salary_basis=D("3000"), reason="r", status="paid", created_by="t")
    db.add(adv); db.flush()
    db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=D("1300"), payroll_month=month,
                              scheduled_payment_date=date(2026, 3, 5), status="scheduled", created_at=datetime.utcnow()))
    db.flush()


def test_pg_leave_decision_read_and_freshness_gate(db):
    decision(db)
    assert prefill(db, 1).reason == "leave_freshness_unchecked" and prefill(db, 1).net is None
    assert prefill(db, 1, leave_fresh=False).reason == "leave_decision_stale"
    r = prefill(db, 1, leave_fresh=True)
    assert (r.status, r.net.net, r.leave.signed_amount) == ("complete", D("1652"), D("200"))   # exact 1451.61 + 200, stored whole
    assert (r.paid_amount, r.received_declared, r.payment_source) == (None, False, "payroll_run")


def test_pg_latest_decision_wins(db):
    decision(db)
    decision(db, operation_id="c" * 64, days="0", information_amount=None)
    assert prefill(db, 1, leave_fresh=True).net.net == D("1452")        # exact 1451.61


def test_pg_advance_in_full_and_debt_stays_visible(db):
    decision(db, days="0", information_amount=None)
    advance(db, date(2026, 3, 1))                       # 1300 of 1451.61: positive net
    r = prefill(db, 1, leave_fresh=True)
    assert (r.net.net, r.net.settlement_open) == (D("152"), False)        # exact 151.61
    advance(db, date(2026, 4, 1))                       # later month: payroll's leaver rule takes it too, 2600 total
    r = prefill(db, 1, leave_fresh=True)
    assert (r.advance_in_month, r.advance_after_month) == (D("1300.00"), D("1300.00"))
    assert (r.net.net, r.net.debt_owed_by_employee, r.net.settlement_open) == (D("-1148"), D("1148"), True)


def test_pg_payroll_item_status_only_and_recorded_debt_read(db):
    decision(db, days="0", information_amount=None)
    run = PayrollRun(period_start=date(2026, 3, 1), period_end=date(2026, 3, 31), pay_date=date(2026, 4, 5), status="closed",
                     created_by="hr")
    db.add(run); db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="E1", employee_name_snapshot="Dummy E1",
                       department_name_snapshot="Reception", position_snapshot="p", salary_basis=D("3000"),
                       base_salary=D("1451.61"), daily_hours=D("8"), carried_out_amount=D("300"))
    db.add(item); db.flush()
    debt = EmployeeDebt(employee_id=1, payroll_item_id=item.id, amount=D("300"), created_by="hr")
    db.add(debt); db.flush()
    r = prefill(db, 1, leave_fresh=True)
    assert (r.payroll_item_status, r.payroll_item_id) == ("closed", item.id)
    assert (r.paid_amount, r.received_declared) == (None, False)            # closed run is not proof of payment
    assert (r.recorded_open_debt, r.settlement_finalizable) == (D("300.00"), False)
    record_debt_payment(db, debt.id, D("100"), "cash", "hr")
    r = prefill(db, 1, leave_fresh=True)
    assert (r.recorded_open_debt, r.settlement_finalizable) == (D("200.00"), False)
    record_debt_payment(db, debt.id, D("200"), "cash", "hr")
    db.flush()   # this fixture session has autoflush off; the app session flushes on query
    r = prefill(db, 1, leave_fresh=True)
    assert (r.recorded_open_debt, r.settlement_finalizable) == (D("0.00"), True)


def test_pg_two_payroll_runs_for_one_period_cannot_exist(db):
    """The status lookup cannot be ambiguous: payroll_runs.period_start is unique on PostgreSQL."""
    from sqlalchemy.exc import IntegrityError
    for status in ("draft", "approved"):
        db.add(PayrollRun(period_start=date(2026, 3, 1), period_end=date(2026, 3, 31), pay_date=date(2026, 4, 5),
                          status=status, created_by="hr"))
        if status == "draft":
            db.flush()
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
