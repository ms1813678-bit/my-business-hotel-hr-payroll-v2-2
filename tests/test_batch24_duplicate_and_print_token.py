"""The two fixes in 9fe6c681 that shipped without a test, now pinned.

1. The duplicate read for a financial staff action carried `.limit(50)`. Once fifty rows matched the narrow query, a
   true duplicate could sit outside the window and the same deduction came off the employee's pay twice. The cap is
   gone; this test puts the duplicate beyond the old window and expects the refusal.
2. The print confirmation checked ownership with the admin and then called send(), which reloads the job WITHOUT the
   admin. A posted token belonging to another account printed and was recorded under whoever posted it. This test
   posts another account's token and expects nothing to be sent.

Synthetic data only.
"""
import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import direct_print as dp
from app.direct_print_routes import direct_print_router
from app.db import Base
from app.models import Department, Employee, EmployeeServicePeriod, StaffAction
from app.staff_actions_workflow import create_staff_action

MONTH = date(2026, 11, 1)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with Session(engine, autoflush=False) as session:
        session.add(Department(name="Reception", active=True))
        session.flush()
        session.add(Employee(code="E1", full_name="Synthetic", department_id=1, position="p",
                             hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("6000"),
                             daily_hours=Decimal("8")))
        session.flush()
        session.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=None))
        session.flush()
        yield session


def _action(db, day, amount="150.00"):
    """One approved attendance refund for one day. Same employee, kind, category, title, amount, month and reason."""
    item = create_staff_action(db, employee_id=1, kind="reward", category="attendance_adjustment",
                               title="استرداد يوم خصم", is_financial=True, amount=Decimal(amount),
                               payroll_month=MONTH, reason="يوم خصم بالغلط", actor="hr",
                               retroactive_for_override=MONTH, refund_days=[day])
    item.status = "approved"
    db.flush()
    return item


def test_a_duplicate_beyond_the_old_fifty_row_window_is_still_refused(db):
    """The duplicate is the 51st matching row: with `.limit(50)` it was never read, so the same day refunded twice
    came off the pay twice."""
    from datetime import timedelta
    for offset in range(50):
        _action(db, date(2025, 1, 1) + timedelta(days=offset))   # 50 different days, one approved entry each
    duplicate = _action(db, date(2026, 11, 20))
    assert db.query(StaffAction).count() == 51
    with pytest.raises(ValueError, match="identical active financial action"):
        _action(db, date(2026, 11, 20))
    assert duplicate.status == "approved"


class _Response:
    def __init__(self):
        self.headers = {}


class _Templates:
    def __init__(self):
        self.last = None

    def TemplateResponse(self, *, request=None, name=None, context=None):
        self.last = (name, context)
        return _Response()


class _Form(dict):
    async def form(self):
        return self


class _Request:
    def __init__(self, data=None):
        self._data = _Form(data or {})
        self.session = {}
        self.cookies = {}
        self.state = type("S", (), {"restore_epoch": None})()

    async def form(self):
        return self._data


class _Admin:
    def __init__(self, admin_id):
        self.id = admin_id
        self.username = f"admin{admin_id}"
        self.display_name = f"admin{admin_id}"


class _Db:
    def __init__(self):
        self.added, self.committed = [], False

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.committed = True


class _Runner:
    def __call__(self, args, *, env=None, timeout=60):
        import subprocess
        out = '[{"Name":"HP Office","Default":true}]' if "Win32_Printer" in args[-1] else ""
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


def _confirm_endpoint():
    router = direct_print_router(_Templates())
    for route in router.routes:
        if getattr(route, "path", None) == "/print/confirm/{token}" and "POST" in route.methods:
            return route.endpoint
    raise AssertionError("the confirm POST route is missing")


@pytest.fixture()
def print_spool(tmp_path, monkeypatch):
    """Point the module's spool at a temporary folder without changing the bound defaults."""
    sent = []
    real_load, real_send = dp.load, dp.send
    monkeypatch.setattr(dp, "load", lambda token, **kw: real_load(token, **{**kw, "spool": tmp_path}))

    def recording_send(token, printer, **kw):
        sent.append((token, printer))
        return real_send(token, printer, **{**kw, "spool": tmp_path}, runner=_Runner(), sumatra=None, windows=True)
    monkeypatch.setattr(dp, "send", recording_send)
    return tmp_path, sent


def test_another_accounts_print_token_is_never_sent(print_spool):
    """Staged by account 7, posted by account 8: the confirm page refuses instead of printing and recording it."""
    spool, sent = print_spool
    token = dp.stage(b"%PDF-1.4 test", "register.pdf", spool=spool, admin_id=7)
    endpoint = _confirm_endpoint()
    page = asyncio.run(endpoint(_Request({"printer": "HP Office"}), token, db=_Db(), admin=_Admin(8)))
    assert sent == [], "another account's token reached send()"
    assert page.headers.get("Cache-Control") == "no-store"


def test_the_owner_of_the_token_still_prints(print_spool):
    """The control: without this the test above would pass on a page that never prints anything."""
    spool, sent = print_spool
    token = dp.stage(b"%PDF-1.4 test", "register.pdf", spool=spool, admin_id=7)
    endpoint = _confirm_endpoint()
    db = _Db()
    asyncio.run(endpoint(_Request({"printer": "HP Office"}), token, db=db, admin=_Admin(7)))
    assert sent == [(token, "HP Office")]
    assert db.committed and [r.action for r in db.added] == ["direct_print"]
