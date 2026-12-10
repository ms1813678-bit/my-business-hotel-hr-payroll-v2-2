"""Group 4 real-PostgreSQL flow: one isolated, freshly migrated database per test
(CREATE DATABASE ... alembic head via scripts.initialize_database, dropped in
finally). Real app routes + real services + real PG locks/triggers.
Oracle (salary 6000, approved financial reward 300, paid advance 1000, approved
sanction 200): net 5100.00. Characterization only; no policy claim.
Uses the configured local DATABASE_URL server (postgres admin database), or an
explicit G4_PG_ADMIN_URL. No personal port default."""
import os, re, subprocess, sys, uuid
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.orm import sessionmaker

from sqlalchemy.engine import make_url as _make_url
ADMIN_URL = (_make_url(os.environ["G4_PG_ADMIN_URL"]) if os.environ.get("G4_PG_ADMIN_URL")
             else _make_url(os.environ["DATABASE_URL"]).set(database="postgres"))

# Local-only guard: this module CREATEs and DROPs databases, so it refuses any
# admin URL that is not on this computer (CI or a typo cannot touch an external DB).
_host = _make_url(ADMIN_URL).host
if _host not in ("127.0.0.1", "localhost", "::1"):
    pytest.skip("G4_PG_ADMIN_URL must point at a local PostgreSQL (127.0.0.1/localhost/::1)",
                allow_module_level=True)


@pytest.fixture()
def pgapp(monkeypatch):
    name = "g4_" + uuid.uuid4().hex[:12]
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" ENCODING UTF8 TEMPLATE template0'))
    engine = None
    try:
        url = ADMIN_URL.set(database=name).render_as_string(hide_password=False)
        env = dict(os.environ, DATABASE_URL=url)
        subprocess.run([sys.executable, "-m", "scripts.initialize_database"], env=env, check=True,
                       capture_output=True)
        engine = create_engine(url)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        from app.db import get_db
        from app.main import app
        from app.models import (AdminAccount, AdvanceInstallment, AdvanceRequest, AttendanceImportBatch,
                                AttendanceMonth, Department, Employee,
                                EmployeeServicePeriod, StaffAction)
        from app.security import hash_password
        ps, pe = date(2026, 10, 1), date(2026, 10, 31)
        now = datetime.utcnow()
        with factory() as db:
            db.add_all([AdminAccount(username="pg-admin", password_hash=hash_password("Payroll-Test-Password-123!"),
                                     active=True)])
            dep = Department(name="PG Dept", active=True); db.add(dep); db.flush()
            emp = Employee(code="MY-PG-0001", full_name="PG Employee", department_id=dep.id,
                           position="p", hire_date=ps, status="active", basic_salary=D("6000.00"),
                           daily_hours=D("8"))
            db.add(emp); db.flush()
            db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=ps, end_date=None,
                                         start_reason="synthetic"))
            b = [AttendanceImportBatch(source_type=t, period_start=ps, period_end=pe,
                                       original_filename=f"{t}.xlsx", file_sha256=ch * 64,
                                       uploaded_by="pg-admin", status="approved", row_count=1,
                                       issue_count=0) for t, ch in (("program_report", "a"), ("fingerprint", "b"))]
            db.add_all(b); db.flush()
            db.add(AttendanceMonth(period_start=ps, period_end=pe, program_import_batch_id=b[0].id,
                                   fingerprint_import_batch_id=b[1].id, status="approved",
                                   created_by="pg-admin", approved_by="pg-admin", approved_at=now,
                                   approval_reason="synthetic"))
            adv = AdvanceRequest(employee_id=emp.id, request_date=date(2026, 9, 16), payroll_month=ps,
                                 amount=D("1000.00"), salary_basis=D("6000.00"), reason="r", status="paid",
                                 created_by="pg-admin", paid_by="pg-admin", paid_at=now)
            db.add(adv); db.flush()
            db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=D("1000.00"),
                                      payroll_month=ps, scheduled_payment_date=date(2026, 11, 5),
                                      status="scheduled", created_at=now))
            for kind, cat, amt in (("reward", "financial_reward", "300.00"), ("sanction", "salary_deduction", "200.00")):
                db.add(StaffAction(employee_id=emp.id, kind=kind, category=cat, title=cat, is_financial=True,
                                   amount=D(amt), payroll_month=ps, reason="r", status="approved",
                                   created_by="pg-admin", approved_by="pg-admin", approved_at=now,
                                   acknowledgement_status="pending"))
            db.commit()

        def override():
            with factory() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr("app.main.SessionLocal", factory)
        # The restore-read-gate middleware does not use SessionLocal: it opens its own psycopg connection from
        # settings.database_url. Pointing only SessionLocal at this database left the gate and the exclusive lock on two
        # different databases, so the shared lock and the upgrade could never meet and the suite was blind to the P1
        # self-deadlock (Main, 10 Dec 2026).
        from app import restore_lock
        monkeypatch.setattr(restore_lock, "settings",
                            restore_lock.settings.model_copy(update={"database_url": url}))
        try:
            with TestClient(app) as client:
                client.factory = factory
                yield client
        finally:
            app.dependency_overrides.clear()
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _csrf(r):
    m = re.search(r'name="csrf_token" value="([^"]+)"', r.text); assert m; return m.group(1)


def _login(c):
    r = c.post("/login", data={"username": "pg-admin", "password": "Payroll-Test-Password-123!",
                               "csrf_token": _csrf(c.get("/login"))}, follow_redirects=False)
    assert r.status_code == 303



def _reopen_directly(c, run_id, reason):
    """The route and button are gone (Mo, 28 Nov 2026 17:32, "شيله"). This calls the kept internal helper
    only to pin what it does to existing data."""
    from app.models import PayrollRun
    from app.payroll_workflow import reopen_payroll_run
    with c.factory.begin() as db:
        reopen_payroll_run(db, db.get(PayrollRun, run_id), "synthetic", reason)


def test_pg_full_flow_oracle_5100_close_reversal_and_payment_correction(pgapp):
    from app.models import (AdvanceInstallment, AdvanceRequest, AuditLog, PayrollItem,
                            PayrollPayment, PayrollRun)
    c = pgapp; _login(c)
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    with c.factory() as db:
        it = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        item_id = it.id
        assert (it.advance_deduction, it.staff_reward_amount, it.staff_sanction_amount) == (
            D("1000.00"), D("300.00"), D("200.00"))
        assert it.net_pay == D("5100.00")
    for step in ("approve", "close"):
        assert c.post(f"/payroll/runs/{run_id}/{step}", data={"csrf_token": tok},
                      follow_redirects=False).status_code == 303
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "closed"
        assert db.scalar(select(AdvanceRequest.status)) == "deducted"
        assert db.scalar(select(AdvanceInstallment.applied_payroll_run_id)) == run_id
    r = c.post(f"/payroll/items/{item_id}/payments", data={"csrf_token": tok, "amount": "5100.00",
              "paid_date": "2026-11-05", "method": "cash", "reference": "r"}, follow_redirects=False)
    assert "error" not in r.headers["location"]
    with c.factory() as db:
        pid = db.scalar(select(PayrollPayment.id))
    r = c.post(f"/payroll/payments/{pid}/correct", data={"csrf_token": tok, "corrected_amount": "5000.00",
              "reason": "typo"}, follow_redirects=False)
    assert "error" not in r.headers["location"]
    _reopen_directly(c, run_id, "late fix")
    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        # record what the current source does when a run with payments is reopened
        assert run.status == "reopened"  # current source allows reopening a run that has payments
        actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
        assert "payroll_payment_corrected" in actions
        pays = db.scalars(select(PayrollPayment).order_by(PayrollPayment.id)).all()
        assert [p.amount for p in pays] == [D("5100.00"), D("5000.00")]
        assert pays[0].superseded_by_payment_id == pays[1].id


def test_pg_close_applies_a_late_reduced_installment_and_names_the_difference(pgapp):
    """A scheduled installment lowered after approval is still consumed, and the amount the item holds above it is
    named in the audit instead of refusing the lock (Mo, 8 Dec 2026, through Main: the lock never refuses for an
    installment that is not applied)."""
    from app.models import AdvanceInstallment, AdvanceRequest, AuditLog, PayrollRun
    c = pgapp; _login(c)
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok})
    with c.factory() as db:                         # late change to the scheduled installment
        db.execute(update(AdvanceInstallment).values(amount=D("900.00"))); db.commit()
    r = c.post(f"/payroll/runs/{run_id}/close", data={"csrf_token": tok}, follow_redirects=False)
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "closed"
        assert db.scalar(select(AdvanceRequest.status)) == "deducted"
        assert db.scalar(select(AdvanceInstallment.applied_payroll_run_id)) == run_id
        assert "payroll_run_closed" in [a.action for a in db.scalars(select(AuditLog))]
        # The 100 the pay took above the schedule goes back onto the advance's own balance (Mo, 8 Dec 2026,
        # through Main), so the installment records what was taken and no reward is approved automatically.
        from app.models import StaffAction
        from app.payroll_workflow import CARRIED_ADVANCE_TITLE, EXCESS_ADVANCE_TITLE
        carried = db.scalars(select(StaffAction).where(
            StaffAction.title.in_((CARRIED_ADVANCE_TITLE, EXCESS_ADVANCE_TITLE)))).all()
        assert carried == []          # the seeded reward and sanction stay the only entries
        assert D(db.scalar(select(AdvanceInstallment.amount))) == D("1000.00")
        credited = db.scalar(select(AuditLog).where(AuditLog.action == "advance_difference_credited_to_balance"))
        assert credited is not None and "100" in credited.reason


def test_pg_close_reduces_the_coming_installments_when_the_month_took_less(pgapp):
    """Main, 9 Dec 2026, measured on PostgreSQL: a 1,000 advance on 400 / 375 / 375 closed October at 400 and left
    November at 375, so 1,150 was collected on a 1,000 advance. The difference goes back onto the balance and the
    coming installments are reduced to fit it, so the rows add up to the advance again (Mo, 8 Dec 2026)."""
    from app.models import (AdvanceInstallment, AdvanceRequest, AuditLog, Department, Employee,
                            EmployeeServicePeriod, PayrollItem, PayrollRun)
    c = pgapp; _login(c)
    tok = _csrf(c.get("/payroll"))
    now = datetime.utcnow()
    october, november, december = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)
    with c.factory() as db:
        dep = db.scalar(select(Department.id))
        emp = Employee(code="MY-PG-0002", full_name="PG Employee 2", department_id=dep, position="p",
                       hire_date=october, status="active", basic_salary=D("6000.00"), daily_hours=D("8"))
        db.add(emp); db.flush()
        db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=october, end_date=None,
                                     start_reason="synthetic"))
        adv = AdvanceRequest(employee_id=emp.id, request_date=date(2026, 9, 16), payroll_month=october,
                             amount=D("1000.00"), salary_basis=D("6000.00"), reason="r", status="paid",
                             created_by="pg-admin", paid_by="pg-admin", paid_at=now)
        db.add(adv); db.flush()
        for number, (month, amount) in enumerate(zip((october, november, december),
                                                     ("400.00", "375.00", "375.00")), 1):
            db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=number, amount=D(amount),
                                      payroll_month=month, scheduled_payment_date=date(2026, 11, 5),
                                      status="scheduled", created_at=now))
        db.commit()
        adv_id, emp_id = adv.id, emp.id
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    with c.factory() as db:
        held = db.scalar(select(PayrollItem.advance_deduction).where(
            PayrollItem.payroll_run_id == run_id, PayrollItem.employee_id == emp_id))
        assert held == D("400.00")
    assert c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok},
                  follow_redirects=False).status_code == 303
    with c.factory() as db:                         # the schedule was revised after the approval
        db.execute(update(AdvanceInstallment).where(
            AdvanceInstallment.advance_request_id == adv_id,
            AdvanceInstallment.payroll_month == october).values(amount=D("250.00")))
        db.commit()
    r = c.post(f"/payroll/runs/{run_id}/close", data={"csrf_token": tok}, follow_redirects=False)
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "closed"
        rows = db.scalars(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == adv_id)
                          .order_by(AdvanceInstallment.installment_number)).all()
        assert [D(row.amount) for row in rows] == [D("400.00"), D("225.00"), D("375.00")]
        assert [row.status for row in rows] == ["applied", "scheduled", "scheduled"]
        assert sum(D(row.amount) for row in rows) == D("1000.00")   # the advance is collected once, not 1,150
        credited = db.scalar(select(AuditLog).where(AuditLog.action == "advance_difference_credited_to_balance"))
        assert credited is not None
        assert "coming installments reduced" in credited.reason and "225.00" in credited.reason


def test_pg_financial_reward_http_create_approve_enters_payroll(pgapp, monkeypatch):
    from datetime import date as _date
    from app import open_month
    # Pin "today" inside October so the October entry stays in its open month
    # (a later date would place it in the current month with a retroactive label).
    monkeypatch.setattr(open_month, "today_cairo", lambda: _date(2026, 10, 20))
    from app.models import PayrollItem, StaffAction
    c = pgapp; _login(c)
    tok = _csrf(c.get("/staff-actions"))
    emp = 1
    with c.factory() as db:
        from app.models import Employee
        emp = db.scalar(select(Employee.id))
    form = {"csrf_token": tok, "employee_id": str(emp), "kind": "reward", "category": "financial_reward",
            "title": "extra", "is_financial": "yes", "amount": "50.00", "payroll_month": "2026-10-01",
            "reason": "r"}
    r = c.post("/staff-actions", data=form, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]
    # missing amount for a financial reward is refused
    bad = c.post("/staff-actions", data={**form, "title": "x2", "amount": ""}, follow_redirects=False)
    assert "error" in bad.headers["location"] or bad.status_code == 422
    with c.factory() as db:
        a = db.scalar(select(StaffAction).where(StaffAction.title == "extra"))
        assert (a.status, a.is_financial, a.amount) == ("draft", True, D("50.00"))
        aid = a.id
    assert c.post(f"/staff-actions/{aid}/approve", data={"csrf_token": tok},
                  follow_redirects=False).status_code == 303
    r = c.post("/payroll", data={"csrf_token": _csrf(c.get("/payroll")), "year": "2026", "month": "10"},
               follow_redirects=False)
    with c.factory() as db:
        it = db.scalar(select(PayrollItem))
        assert it.staff_reward_amount == D("350.00")         # seeded 300 + HTTP-created 50
        assert it.net_pay == D("5150.00")                     # 6000 + 350 - 1000 - 200
        assert db.get(StaffAction, aid).payroll_run_id is not None


def test_pg_reopen_without_payment_reverses_advance_installment(pgapp):
    from app.models import AdvanceInstallment, AdvanceRequest, PayrollRun
    c = pgapp; _login(c)
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    for step in ("approve", "close"):
        c.post(f"/payroll/runs/{run_id}/{step}", data={"csrf_token": tok})
    with c.factory() as db:
        assert db.scalar(select(AdvanceRequest.status)) == "deducted"
    _reopen_directly(c, run_id, "recheck")
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "reopened"
        adv = db.scalar(select(AdvanceRequest))
        inst = db.scalar(select(AdvanceInstallment))
        assert (adv.status, adv.deducted_at, adv.payroll_run_id) == ("paid", None, None)
        assert inst.status == "scheduled" and inst.applied_payroll_run_id is None
        assert inst.reversal_reference and f"payroll-run:{run_id}" in inst.reversal_reference
    # re-approve and re-close consumes the installment exactly once again
    for step in ("approve", "close"):
        c.post(f"/payroll/runs/{run_id}/{step}", data={"csrf_token": tok})
    with c.factory() as db:
        assert db.scalar(select(AdvanceRequest.status)) == "deducted"
        assert db.scalar(select(AdvanceInstallment.applied_payroll_run_id)) == run_id
