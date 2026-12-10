"""A session without payroll rights is refused by the three write routes, and nothing changes.

The golden route guards pin the name of the dependency a route declares; they cannot show that a real session is
refused, or that a refused call leaves the run, the item and the ledger exactly as they were (Main, 10 Dec 2026).
This drives the real routes over HTTP with the real guard: the assistant may read the leave screens and may not write
payroll. Synthetic data only.
"""
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import AuditLog, LeaveCashOut, PayrollItem, PayrollRun
from tests.cash_out_http_acceptance import csrf, login, seed

# A well-formed receipt id that cannot exist: the guard has to answer before anything is looked up.
MISSING_RECEIPT = "0" * 64


def _snapshot(item_id: int, run_id: int) -> dict:
    with SessionLocal() as db:
        item = db.get(PayrollItem, item_id)
        run = db.get(PayrollRun, run_id)
        return {
            "run_status": run.status,
            "carried_in": Decimal(str(item.carried_in_deduction or 0)),
            "net": Decimal(str(item.net_pay or 0)),
            "cash_rows": db.scalar(select(func.count()).select_from(LeaveCashOut)),
            "audit_rows": db.scalar(select(func.count()).select_from(AuditLog)),
        }


def test_the_assistant_is_refused_by_all_three_and_nothing_changes(monkeypatch):
    monkeypatch.setattr(main, "send_login_alert", lambda *a, **k: None)
    monkeypatch.setattr(main, "send_telegram_login_event", lambda *a, **k: None)
    employee_id, _type_id, item_id = seed()
    with SessionLocal() as db:
        run_id = db.get(PayrollItem, item_id).payroll_run_id
    before = _snapshot(item_id, run_id)
    assert not main.app.dependency_overrides
    with TestClient(main.app) as client:
        login(client, "synthetic-cashout-assistant_manager")
        # The assistant reads the leave screens (that is the role split, Mo 25 Nov), and every payroll screen is
        # closed to them - so the token comes from the leave page and the boundary is asserted beside it.
        assert client.get("/payroll").status_code == 403
        page = client.get("/leave")
        assert page.status_code == 200, "the assistant reads the leave screen; only the writes are refused"
        token = csrf(page)
        calls = {
            "carry-in release": (f"/payroll/items/{item_id}/carry-in/release", {"reason": "synthetic refusal"}),
            "run cancel": (f"/payroll/runs/{run_id}/cancel", {"reason": "synthetic refusal"}),
            "cash-out cancel": (f"/leave/cash-out/{employee_id}/receipts/{MISSING_RECEIPT}/cancel",
                                {"reason": "synthetic refusal"}),
        }
        for label, (url, data) in calls.items():
            response = client.post(url, data={"csrf_token": token, **data}, follow_redirects=False)
            assert response.status_code == 403, f"{label} let the assistant through ({response.status_code})"
    after = _snapshot(item_id, run_id)
    assert after == before, "a refused write changed the run, the item or the ledger"
