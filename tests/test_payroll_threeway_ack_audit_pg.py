"""Main, 5 Dec 2026: acknowledging the three-source review items on /payroll is a decision that carries the month, so
the audit trail records who gave it, when, and which month it covered. Real PG; reuses the Group 4 migrated DB fixture."""
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def test_the_acknowledgement_is_audited_with_actor_month_and_time(pgapp, monkeypatch):
    from app import payroll_workflow
    from app.models import AuditLog, PayrollRun

    monkeypatch.setattr(payroll_workflow, "_open_threeway_review_items", lambda db, start, end: 2)
    c = pgapp
    _login(c)
    tok = _csrf(c.get("/payroll"))

    refused = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    assert "error=create_threeway" in refused.headers["location"]
    with c.factory() as db:
        assert db.scalars(select(PayrollRun)).all() == []
        assert db.scalars(select(AuditLog).where(AuditLog.action == "payroll_threeway_acknowledged")).all() == []

    created = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10", "threeway_ack": "1"},
                     follow_redirects=False)
    assert "error" not in created.headers["location"], created.headers["location"]
    run_id = int(created.headers["location"].rsplit("/", 1)[1])

    with c.factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_threeway_acknowledged")).all()
        assert len(rows) == 1
        row = rows[0]
        assert row.actor == "pg-admin"
        assert row.entity_type == "payroll_run"
        assert row.entity_id == str(run_id)
        assert row.new_value == "2026-10-01|2026-10-31|open_review_items=2"
        assert row.created_at is not None
        assert row.reason == (
            "HR administrator acknowledged the open three-source review items for this month before creating the run."
        )
