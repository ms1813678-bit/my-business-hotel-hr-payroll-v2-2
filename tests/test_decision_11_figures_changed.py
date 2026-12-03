"""Decision 11: approval is refused when recomputing would change figures the reviewer already saw.

Real PG, py3.11, synthetic data. The recompute is unchanged; what changed is that its effect is no longer silent:
the refusal saves the refreshed figures and the run stays unapproved.
"""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run, _seed_month
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def test_decision_11_approval_refused_and_refreshed_figures_shown(pgapp):
    from app.models import PayrollItem, PayrollRun

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        stale_net = item.net_pay
        item.absence_days = D("2")      # the figure the reviewer saw no longer matches the stored days
        db.commit()

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error=figures_changed" in response.headers["location"]

    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert run.status == "draft"                     # nothing was approved
        assert run.approved_at is None
        assert item.absence_deduction > 0                # the refreshed figures were saved
        assert item.net_pay != stale_net

    page = c.get(f"/payroll/runs/{run_id}?error=figures_changed").text
    assert "تغيّرت الأرقام منذ المراجعة. لم يتم الاعتماد، وهذه الأرقام المحدَّثة. راجعها ثم اعتمد." in page

    # Nothing changed between the refresh and this attempt, so approval goes through.
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"


def test_decision_11_unchanged_figures_approve_first_time(pgapp):
    from app.models import PayrollRun

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"
