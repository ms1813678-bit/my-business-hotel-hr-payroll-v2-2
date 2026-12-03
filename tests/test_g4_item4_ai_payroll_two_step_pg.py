"""Item 4أ (synthetic data only, real PostgreSQL, real routes): payroll approval through the assistant needs the
separate review step. Approve without the review receipt, with a receipt for another token, or after the
payroll changed since the preview must not approve the run; with the right receipt it approves once."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def _prepare(c, run_id):
    import app.ai_gateway as gateway
    from app.models import AICommandApproval
    plan = {"action": "approve_payroll_run", "payroll_run_id": run_id, "summary": "synthetic"}
    with c.factory() as db:
        plan["_confirmation_snapshot"] = gateway.build_confirmation_preview(plan, session=db)["snapshot"]
    token = "tok-" + str(len(plan)) + "-" + datetime.now(UTC).strftime("%H%M%S%f")
    with c.factory.begin() as db:
        db.add(AICommandApproval(token_hash=gateway._token_hash(token), actor="pg-admin", question="q",
                                 plan_json=gateway._canonical_json(plan), plan_hash=gateway.plan_hash(plan),
                                 status="pending", created_at=datetime.now(UTC),
                                 expires_at=datetime.now(UTC) + timedelta(minutes=10)))
    return token, gateway.review_receipt(token, "pg-admin", gateway.plan_hash(plan))


def _status(c, run_id):
    from app.models import PayrollRun
    with c.factory() as db:
        return db.get(PayrollRun, run_id).status


def test_assistant_payroll_approval_needs_review_receipt_and_fresh_snapshot(pgapp, monkeypatch):
    import app.ai_agent as agent
    import app.ai_gateway as gateway
    from app.models import AICommandApproval, PayrollItem
    monkeypatch.setattr(gateway, "SessionLocal", pgapp.factory)
    monkeypatch.setattr(agent, "SessionLocal", pgapp.factory)
    c = pgapp; _login(c)
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    token, receipt = _prepare(c, run_id)
    other_token, other_receipt = _prepare(c, run_id)
    post = lambda **d: c.post("/ai/approve", data={"csrf_token": tok, **d}, follow_redirects=False)
    post(token=token)                                           # no receipt
    assert _status(c, run_id) == "draft"
    post(token=token, review_receipt=other_receipt)             # receipt of another token
    assert _status(c, run_id) == "draft"
    post(token=token, review_receipt="0" * 64)                  # forged receipt
    assert _status(c, run_id) == "draft"
    # payroll changed after the preview: the exact snapshot no longer matches, nothing is approved
    with c.factory.begin() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        item.other_bonus = D("10.00")
    post(token=token, review_receipt=receipt)
    assert _status(c, run_id) == "draft"
    with c.factory() as db:
        states = {a.status for a in db.scalars(select(AICommandApproval))}
        assert "invalidated" in states
    # fresh preview and its own receipt: approves, and the same token cannot be used twice
    with c.factory.begin() as db:      # decision 11: the figures are reviewed (refreshed) before approval
        from app.models import PayrollRun
        from app.payroll_workflow import refresh_payroll_figures
        refresh_payroll_figures(db, db.get(PayrollRun, run_id))
    fresh, fresh_receipt = _prepare(c, run_id)
    post(token=fresh, review_receipt=fresh_receipt)
    assert _status(c, run_id) == "approved"
    with c.factory() as db:
        assert db.scalar(select(AICommandApproval.status).where(
            AICommandApproval.token_hash == gateway._token_hash(fresh))) == "consumed"
