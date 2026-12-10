"""The clearance screen answers 200 in all three languages on a real PostgreSQL server, gate held.

GET /forms/clearance and POST /forms/clearance/print answered 500 for any employee with a saved leave decision and a
carried month, in every language: read_termination_evidence took the EXCLUSIVE restore gate inside a request that
already held the SHARED one on the same key from the middleware connection, so the request waited on itself until the
3-second lock_timeout raised LockNotAvailable (log and pg_stat_activity, 10 Dec 2026).

Only a real server can prove this: the deadlock is between two connections, and on SQLite both gates are no-ops. This
module creates one isolated, freshly migrated database, points BOTH the app session and the middleware gate at it,
seeds the leaver with a saved decision and a carried month, and asks for the screen and the printed sheet. With the
old unconditional exclusive gate both requests answer 500; with the shared read gate both answer 200.

Synthetic data only.
"""
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

ADMIN_URL = (make_url(os.environ["G4_PG_ADMIN_URL"]) if os.environ.get("G4_PG_ADMIN_URL")
             else make_url(os.environ["DATABASE_URL"]).set(database="postgres"))
if ADMIN_URL.host not in ("127.0.0.1", "localhost", "::1"):
    pytest.skip("needs a local PostgreSQL", allow_module_level=True)

from test_forms_screens import GOOD

END = date(2026, 3, 15)
PASSWORD = "Payroll-Test-Password-123!"


def _csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, "no csrf token on the page"
    return match.group(1)


@pytest.fixture()
def pgclient(monkeypatch):
    """One isolated migrated database, the app and the restore gate both pointed at it."""
    name = "clr_" + uuid.uuid4().hex[:12]
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" ENCODING UTF8 TEMPLATE template0'))
    engine = None
    try:
        url = ADMIN_URL.set(database=name).render_as_string(hide_password=False)
        subprocess.run([sys.executable, "-m", "scripts.initialize_database"],
                       env=dict(os.environ, DATABASE_URL=url), check=True, capture_output=True)
        engine = create_engine(url)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

        from app.db import get_db
        from app.main import app
        from app.models import (AdminAccount, AuditLog, Department, Employee, EmployeeServicePeriod,
                                LeaveHistoricalEvidencePreparation, LeaveManualOpeningGroup, LeaveMonthEarning,
                                LeaveOpeningSelection, LeavePolicyVersion)
        from app.security import hash_password
        from app.leave_termination_decision import ACTION, ENTITY, entity_key

        now = datetime.utcnow()
        with factory() as db:
            account = AdminAccount(username="clr-admin", password_hash=hash_password(PASSWORD), active=True)
            db.add(account); db.flush()
            dep = Department(name="Reception", active=True); db.add(dep); db.flush()
            emp = Employee(code="MY-CLR-0001", full_name="Synthetic Leaver", department_id=dep.id, position="p",
                           hire_date=date(2025, 1, 1), status="active", basic_salary=D("3000"), daily_hours=D("8"),
                           sync_uid="11111111-1111-4111-8111-111111111111")
            db.add(emp); db.flush()
            db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2025, 1, 1), end_date=END,
                                         start_reason="synthetic"))
            # The opening chain the saved decision points at: three prepared sources, one confirmed selection.
            preps = [LeaveHistoricalEvidencePreparation(id=ch * 64, actor_id=account.id, source_sha256=ch * 64,
                                                        proposal_json="{}", proposal_sha256=ch * 64, created_at=now)
                     for ch in ("a", "b", "c")]
            db.add_all(preps); db.flush()
            group = LeaveManualOpeningGroup(id="d" * 64, actor_id=account.id, annual_id=preps[0].id,
                                            weekly_id=preps[1].id, holiday_id=preps[2].id,
                                            selection_sha256="e" * 64, created_at=now)
            policy = LeavePolicyVersion(id="f" * 64, actor_id=account.id, policy_json="{}", policy_sha256="1" * 64,
                                        reason="synthetic", created_at=now)
            db.add_all([group, policy]); db.flush()
            selection = LeaveOpeningSelection(id="2" * 64, employee_id=emp.id, group_id=group.id, policy_id=policy.id,
                                              revision=1, actor_id=account.id, source_sha256="3" * 64,
                                              reason="synthetic", created_at=now)
            db.add(selection); db.flush()
            # The carried month: the saved monthly earning the through-date balance is read from.
            db.add(LeaveMonthEarning(id="4" * 64, employee_id=emp.id, selection_id=selection.id,
                                     month_start=date(2026, 3, 1), actor_id=account.id, session_id="synthetic",
                                     session_version=1, source_digest="5" * 64, request_digest="6" * 64,
                                     source_json=json.dumps({"current_insurance_years": [], "age_evaluation_dates": []}),
                                     result_json="{}", result_digest="7" * 64, created_at=now))
            # The saved leave decision the freshness check re-reads (latest wins, one row is enough).
            db.add(AuditLog(actor="clr-admin", action=ACTION, entity_type=ENTITY,
                            entity_id=entity_key(emp.id, END), reason="synthetic",
                            new_value=json.dumps({"operation_id": "8" * 64, "selection_id": selection.id,
                                                  "evidence_sha256": "9" * 64, "mode": "days", "days": "2",
                                                  "under_six_months": False, "entitlement_cancelled": False,
                                                  "information_amount": "200.00",
                                                  "information_valuation": "owner decision 29 Nov: decided days x basic salary only / 30, bonuses excluded from all dues and deductions",
                                                  "basis": None, "deduction_valuation": None})))
            db.commit()

        def override():
            with factory() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr("app.main.SessionLocal", factory)
        # The gate opens its own connection from settings.database_url: without this the shared gate and the
        # request's own lock sit on two different databases and the suite is blind to the deadlock.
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


def _login(client):
    page = client.get("/login")
    response = client.post("/login", data={"username": "clr-admin", "password": PASSWORD,
                                           "csrf_token": _csrf(page)}, follow_redirects=False)
    assert response.status_code == 303


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_clearance_screen_opens_for_a_leaver_with_a_decision_and_a_carried_month(pgclient, language):
    _login(pgclient)
    pgclient.cookies.set("my_hr_language", language)
    response = pgclient.get("/forms/clearance?employee_id=1")
    assert response.status_code == 200, response.text[:400]


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_clearance_sheet_prints_for_a_leaver_with_a_decision_and_a_carried_month(pgclient, language):
    _login(pgclient)
    pgclient.cookies.set("my_hr_language", language)
    csrf = _csrf(pgclient.get("/forms"))
    response = pgclient.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert response.status_code == 200, response.text[:400]


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_clearance_docx_route_answers_the_page_instead_of_failing_on_the_gate(pgclient, language):
    """The .docx route walks the same prefill chain as the screen and the printed sheet, so it failed with them.

    WHAT THIS DOES NOT COVER: the .docx itself. This synthetic seed's saved decision cannot be fresh (its evidence digest
    is not the one the chain recomputes), so the route answers its own named refusal as an HTML page with 200. The point
    here is only that the route never answers the 500 the exclusive gate raised from inside the read (Instinct, 10 Dec 2026).
    A real .docx coming out is covered in tests/test_forms_screens.py, where the saved decision is fresh.
    """
    _login(pgclient)
    pgclient.cookies.set("my_hr_language", language)
    csrf = _csrf(pgclient.get("/forms"))
    response = pgclient.post("/forms/clearance/docx", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert response.status_code == 200, response.text[:400]
    assert response.headers["content-type"].startswith("text/html")


def test_a_clearance_read_never_reaches_for_the_exclusive_gate(pgclient, monkeypatch):
    """The exact 500 the reviewer measured, at HTTP level, with the one seam the seed cannot supply.

    A saved decision makes the screen re-check freshness, and that re-check walks the termination chain down into the
    department projection. The synthetic seed's opening sources cannot be read, so the chain used to stop there and the
    screen looked healthy; here `read_confirmed_opening_source` answers so the chain runs on to the projection, which is
    where the exclusive gate was taken inside a read and answered 500 in every language (Instinct, 10 Dec 2026). With the
    gate following the caller the same walk ends in the projection's own ValueError, which the freshness check treats as
    "not fresh", and the screen renders.
    """
    from app import leave_opening_source

    monkeypatch.setattr(leave_opening_source, "read_confirmed_opening_source",
                        lambda db, selection_id, **identity: ([], object(), "d" * 64))
    _login(pgclient)
    response = pgclient.get("/forms/clearance?employee_id=1")
    assert response.status_code == 200, response.text[:400]


def _watch_the_workbook_gate(monkeypatch):
    """Let the freshness walk reach read_workbook_source, then watch the gate it takes there.

    The two seams are above the layer under test: the confirmed opening source and the HR opening group are rows this
    seed cannot make verifiable, and both are replaced with values of the real shape (a real OWNER_DEFAULT_POLICY and
    three review rows). read_workbook_source itself, its gate and the SQL under it run for real.
    """
    from app import department_preparation_workflow, leave_opening_source
    from app.leave_policy_store import OWNER_DEFAULT_POLICY
    reviews = tuple({'employee_id': 1, 'code': code, 'effective_start': '2025-01-01',
                     'proposal_id': ch * 64, 'proposal_sha256': ch * 64, 'reason': 'synthetic'}
                    for code, ch in (('A', 'a'), ('W', 'b'), ('H', 'c')))
    monkeypatch.setattr(leave_opening_source, 'read_confirmed_opening_source',
                        lambda db, selection_id, **identity: (reviews, OWNER_DEFAULT_POLICY, 'd' * 64))
    monkeypatch.setattr(department_preparation_workflow, 'read_manual_opening_group',
                        lambda db, group_id, **identity: reviews)
    from app import department_workbook_source
    real_read = department_workbook_source.read_workbook_source
    entered, exclusive = [], []

    def watched_read(*args, **kwargs):
        entered.append(kwargs.get('writing'))
        return real_read(*args, **kwargs)

    # The caller imported the name, so the watch goes on the caller's binding; the gate is taken inside the source
    # module itself, so that watch goes there.
    monkeypatch.setattr(department_preparation_workflow, 'read_workbook_source', watched_read)
    monkeypatch.setattr(department_workbook_source, 'take_exclusive_credential_gate',
                        lambda db, **kwargs: exclusive.append(kwargs))
    return entered, exclusive


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_source_read_inside_a_clearance_screen_never_reaches_for_the_exclusive_gate(pgclient, monkeypatch, language):
    """The fourth layer of the chain, measured at HTTP level: read_workbook_source took the exclusive gate in a read.

    The reviewer measured 8 x 500 on 75c9b67c (the clearance screen and its printed sheet, ar/en/zh). The projections
    above this layer already followed the caller; read_workbook_source called take_exclusive_credential_gate
    unconditionally, so the request waited on the shared gate it already held and answered 500. This test enters the
    real function and the real gate - only the two unseedable rows above it are replaced - and fails if that read takes
    the exclusive gate again (Instinct, 10 Dec 2026).
    """
    entered, exclusive = _watch_the_workbook_gate(monkeypatch)
    _login(pgclient)
    pgclient.cookies.set("my_hr_language", language)
    response = pgclient.get("/forms/clearance?employee_id=1")
    assert entered and set(entered) == {False}, f"the source read did not run as a read: {entered!r}"
    assert exclusive == [], f"the clearance screen took the exclusive gate: {exclusive!r}"
    assert response.status_code == 200, response.text[:400]


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_source_read_inside_a_clearance_print_never_reaches_for_the_exclusive_gate(pgclient, monkeypatch, language):
    """The printed sheet walks the same prefill chain, so it answered the same 500.

    The sheet itself is refused as stale here, because this seed cannot supply the tier evidence the walk needs after
    the source read; that refusal is the route's own named answer, not a 500. What this test measures is the gate the
    read takes on the way.
    """
    entered, exclusive = _watch_the_workbook_gate(monkeypatch)
    _login(pgclient)
    pgclient.cookies.set("my_hr_language", language)
    csrf = _csrf(pgclient.get("/forms"))
    response = pgclient.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert entered and set(entered) == {False}, f"the source read did not run as a read: {entered!r}"
    assert exclusive == [], f"the clearance print took the exclusive gate: {exclusive!r}"
    assert response.status_code == 200, response.text[:400]
