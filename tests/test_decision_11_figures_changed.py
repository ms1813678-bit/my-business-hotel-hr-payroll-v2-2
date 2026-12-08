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
        # The figure the reviewer saw no longer matches the stored days. Pinned as HR's own, because the day weights
        # now own an unpinned figure (reviewer3 M5): this test is about the stale snapshot, not about the weights.
        item.absence_days = D("2")
        item.absence_days_manual = True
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


def test_a_reward_approved_after_the_review_refuses_the_approval(pgapp):
    """The reward approved after the draft was created used to slip into the approval unseen (reviewer3 M4, 438ce82).

    refresh_draft_run_entries runs before the figures are compared, and it recomputes the items it changes, so the
    snapshot taken inside refresh_payroll_figures already carried the new reward. Approval now snapshots first.
    """
    from datetime import datetime

    from app.models import Employee, PayrollItem, PayrollRun, StaffAction

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    with c.factory.begin() as db:
        employee_id = db.scalar(select(Employee.id).limit(1))
        db.add(StaffAction(employee_id=employee_id, kind="reward", category="financial_reward",
                           title="reward after the review", is_financial=True, amount=D("250.00"),
                           payroll_month=date(2026, 11, 1), reason="synthetic", status="approved",
                           created_by="pg-admin", approved_by="pg-admin", approved_at=datetime.utcnow(),
                           acknowledgement_status="pending"))

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error=figures_changed" in response.headers["location"]

    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert run.status == "draft" and run.approved_at is None
        assert D(item.staff_reward_amount) == D("250.00")     # the refreshed figures were saved for the reviewer

    # The saved figures carry the reward now, so the next attempt approves instead of refusing forever.
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert run.status == "approved"
        assert D(item.staff_reward_amount) == D("250.00") and D(item.net_pay) > 0


def test_a_run_with_no_review_screen_record_records_the_figures_and_approves(pgapp):
    """A run with no record of what the reviewer saw cannot be approved on an inferred snapshot.

    The record is written when the run screen saves figures. A run created before the record existed, or whose items
    were written by something other than that screen, has no record at all: approval refuses once with the approved
    sentence, the figures the screen shows now are recorded, and the next attempt compares against them (Main's
    question of 8 Dec 2026, answer (b): the record is written now and the approval is not refused, because a refusal
    here would close the service-level approval path that tests/test_overtime_day_award.py pins).
    """
    from app.models import PayrollReviewFigure, PayrollRun

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    with c.factory.begin() as db:
        for row in db.scalars(select(PayrollReviewFigure).where(PayrollReviewFigure.payroll_run_id == run_id)).all():
            db.delete(row)

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"
        rows = db.scalars(select(PayrollReviewFigure).where(PayrollReviewFigure.payroll_run_id == run_id)).all()
        assert rows                                    # the approval wrote the record it compared against


def test_a_reviewer_who_refreshed_after_a_late_entry_approves_without_a_refusal(pgapp):
    """The row follows the screen: a refresh that shows the late entry makes that entry part of what was reviewed.

    The late reward arrives after the run was created, the reviewer opens the run screen again and sees the reward in
    the figures, and the approval that follows is not refused, because the figures did not move after that screen
    (Main's second question of 8 Dec 2026).
    """
    from datetime import datetime

    from app.models import Employee, PayrollReviewFigure, PayrollRun, StaffAction

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    with c.factory.begin() as db:
        employee_id = db.scalar(select(Employee.id).limit(1))
        before = db.scalar(
            select(PayrollReviewFigure.figures).where(PayrollReviewFigure.payroll_run_id == run_id)
        )
        db.add(StaffAction(employee_id=employee_id, kind="reward", category="financial_reward",
                           title="reward seen on the refreshed screen", is_financial=True, amount=D("250.00"),
                           payroll_month=date(2026, 11, 1), reason="synthetic", status="approved",
                           created_by="pg-admin", approved_by="pg-admin", approved_at=datetime.utcnow(),
                           acknowledgement_status="pending"))

    page = c.get(f"/payroll/runs/{run_id}")
    assert page.status_code == 200
    with c.factory() as db:
        after = db.scalar(select(PayrollReviewFigure.figures).where(PayrollReviewFigure.payroll_run_id == run_id))
        assert after != before

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"
