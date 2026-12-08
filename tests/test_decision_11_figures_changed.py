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


def test_a_late_entry_refuses_once_and_the_refusal_itself_puts_the_figures_on_the_screen(pgapp):
    """The run screen shows the stored figures, so a late entry refuses the first approval and the refusal updates it.

    Reading the page does not recompute anything: a page view that did would overwrite figures HR typed by hand
    (CI run 47962370448 on 1159463, defect 3). The reviewer sees the refreshed figures on the refusal page and the
    next attempt compares against them, so the run is never stuck.
    """
    from datetime import datetime

    from app.models import Employee, PayrollRun, StaffAction

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    with c.factory.begin() as db:
        employee_id = db.scalar(select(Employee.id).limit(1))
        db.add(StaffAction(employee_id=employee_id, kind="reward", category="financial_reward",
                           title="reward that arrived after the review", is_financial=True, amount=D("250.00"),
                           payroll_month=date(2026, 11, 1), reason="synthetic", status="approved",
                           created_by="pg-admin", approved_by="pg-admin", approved_at=datetime.utcnow(),
                           acknowledgement_status="pending"))

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error=figures_changed" in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "draft"

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"


def test_the_recompute_paths_never_record_the_screen():
    """Main's question of 8 Dec 2026: three paths recompute figures without recording the screen (proof, not inference).

    Read on the source of each named function, so a later change that starts recording inside one of them fails here.
    overtime_day_routes calls stage_monthly_totals; payroll_workflow's reopen recomputes its items; and
    refresh_draft_for_month, called from advance_workflow when an advance is paid and from staff_actions_workflow when
    a financial action is approved, only reaches refresh_draft_run_entries. None of them writes the review record, so
    the record keeps what the reviewer's screen showed and the drift is what the approval refuses on.
    """
    import inspect

    from app import payroll_workflow as pw
    from app.overtime_day_award import stage_monthly_totals

    for function in (stage_monthly_totals, pw.reopen_payroll_run, pw.refresh_draft_for_month,
                     pw.refresh_draft_run_entries):
        assert "capture_reviewed_figures" not in inspect.getsource(function), function.__name__


def test_a_staff_action_approved_after_the_screen_refuses_the_approval(pgapp):
    """staff_actions_workflow refreshes the draft when a financial action is approved, and that refresh recomputes.

    The reviewer's screen was recorded before the action was approved, so the reward the refresh brought in is a
    change they never saw and the approval refuses on it instead of approving silently.
    """
    from app.models import Employee, PayrollItem, PayrollRun, StaffAction
    from app.staff_actions_workflow import approve_staff_action

    c = pgapp
    _login(c)
    # The month has to be one the entry screen still accepts, or the action is placed in the next open month and the
    # refresh never reaches this run. December is the open month on the day this runs; the approval clock is pinned by
    # after_month_end, so the approval below is still allowed.
    _seed_month(c, date(2026, 12, 1), date(2026, 12, 31))
    run_id, tok = _run(c, 2026, 12)
    assert c.get(f"/payroll/runs/{run_id}").status_code == 200      # the reviewer's screen, recorded

    with c.factory.begin() as db:
        employee_id = db.scalar(select(Employee.id).limit(1))
        action = StaffAction(employee_id=employee_id, kind="reward", category="financial_reward",
                             title="reward approved after the screen", is_financial=True, amount=D("250.00"),
                             payroll_month=date(2026, 12, 1), reason="synthetic", status="draft",
                             created_by="pg-admin", acknowledgement_status="pending")
        db.add(action)
        db.flush()
        approve_staff_action(db, action, "pg-admin")

    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert D(item.staff_reward_amount) == D("250.00")     # the workflow's refresh recomputed the item

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error=figures_changed" in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "draft"


def test_a_reopened_run_refuses_the_approval_until_the_screen_shows_the_recomputed_figures(pgapp):
    """Reopening recomputes every item without recording the screen; the drift is what the approval refuses on.

    The record still holds the figures the approval approved. A change the recompute only picks up later moves the
    stored figures away from it, and the approval refuses until the reopened screen shows them.
    """
    from app.models import PayrollItem, PayrollRun
    from app.payroll_workflow import close_payroll_run, reopen_payroll_run

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)
    assert c.get(f"/payroll/runs/{run_id}").status_code == 200
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]

    with c.factory.begin() as db:
        run = db.get(PayrollRun, run_id)
        close_payroll_run(db, run, "pg-admin")
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        # An input the recompute reads, changed after the record was written; the stored figures have not moved yet.
        item.performance_bonus = D(item.performance_bonus or 0) + D("300.00")
    with c.factory.begin() as db:
        reopen_payroll_run(db, db.get(PayrollRun, run_id), "pg-admin", "synthetic recheck")

    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "reopened"
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error=figures_changed" in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "reopened"

    assert c.get(f"/payroll/runs/{run_id}").status_code == 200      # the reviewer looks at the recomputed figures
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"
