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


def test_a_run_with_no_review_screen_record_refuses_the_approval_and_names_the_item(pgapp):
    """A run with no record of what the reviewer saw is refused, item by item (Main, 8 Dec 2026).

    The record is written when the run screen saves figures. A run whose items were written by something other than
    that screen has no record for them, and the approval used to skip the comparison for the whole run: one item with
    no record carried every other item past a comparison nobody made. It is now refused, and the message names the
    items that have no record, so HR knows which line to open and save.
    """
    from app.models import PayrollItem, PayrollReviewFigure, PayrollRun

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    with c.factory.begin() as db:
        for row in db.scalars(select(PayrollReviewFigure).where(PayrollReviewFigure.payroll_run_id == run_id)).all():
            db.delete(row)
        codes = [item.employee_code_snapshot for item in
                 db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)).all()]

    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert response.status_code == 409, response.status_code
    assert codes, "the fixture must have at least one item"
    for code in codes:
        assert code in response.text, code
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status != "approved"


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


def test_an_old_list_shaped_review_row_is_read_as_the_entries_it_recorded(pgapp):
    """Main, 10 Dec 2026 (Muse defect 1 on `payroll_workflow.py:1885`): the old list shape is not an empty record.

    ec9bcd3 stored the entries themselves ("sa:12", "ai:7"), and reading that list as no marks made every entry the
    reviewer had already seen look new. The scenario is the one the watermark exists for: the sanction was already on
    file when the screen was recorded but not yet approved, so the approval links it and the figures move. With the
    list read as the ids it names, that entry is not new and the month is approved; read as an empty record it is
    refused as a change the reviewer never saw.
    """
    from app.models import Employee, PayrollReviewFigure, PayrollRun, StaffAction

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    with c.factory.begin() as db:
        employee_id = db.scalar(select(Employee.id).order_by(Employee.id))
        action = StaffAction(employee_id=employee_id, kind="sanction", category="synthetic",
                             title="Synthetic sanction", is_financial=True, amount=D("100"),
                             payroll_month=date(2026, 11, 1), reason="synthetic", status="draft",
                             created_by="t")
        db.add(action)
        db.flush()
        action_id = action.id
    run_id, tok = _run(c, 2026, 11)          # the screen records the figures while the sanction is still a draft
    with c.factory.begin() as db:
        rows = db.scalars(select(PayrollReviewFigure).where(PayrollReviewFigure.payroll_run_id == run_id)).all()
        assert rows, "the run screen records the figures this test rewrites"
        for row in rows:
            row.seen_entries = f'["sa:{action_id}"]'      # the shape ec9bcd3 wrote
        db.get(StaffAction, action_id).status = "approved"  # approved after the screen, as HR does
    response = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert "error" not in response.headers["location"], response.headers["location"]
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"


def test_a_failed_review_record_is_a_page_and_the_run_does_not_change(pgapp, monkeypatch):
    """Main, 8 Dec 2026 (item 7): the 503 path had no test.

    The run screen records the figures it shows before approval. When that write fails, the screen says so on a
    proper error page and the run keeps every figure it had; nothing was approved and nothing changed.
    """
    import app.payroll_workflow as workflow
    from app.models import PayrollRun

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic review record failure")

    monkeypatch.setattr(workflow, "capture_reviewed_figures", fail)
    response = c.get(f"/payroll/runs/{run_id}")
    assert response.status_code == 503
    page = response.text
    assert "تعذّر تسجيل أرقام المراجعة" in page and "المسير مااتغيرش" in page, page[:400]
    assert "RuntimeError" not in page and "capture_reviewed_figures" not in page
    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        assert run.status == "draft" and run.approved_at is None


def test_the_run_screen_shows_leave_cash_as_its_own_line_inside_the_net(pgapp):
    """Rules item 1, 26 Nov 2026: Mo's «موافق» 4:32:30 م,
    wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUyNkZCRUMyODA0ODQ4RjkwMUM1QUY5MEI0NTI0MzcA.

    Main, 8 Dec 2026 (item 7): the report and the calculation had tests, the run screen had none. The cash is pay but
    not salary: it keeps its own named line, and it is inside the gross and the net so the screen's own figures add up
    (restored 10 Dec 2026). The earlier version of this test pinned the superseded rule of 8 Dec - it set the cash and
    then asserted the net had not moved, so it would have failed the moment the field priced itself.
    """
    from app.models import PayrollItem, PayrollRun
    from app.payroll_workflow import recompute_payroll_item

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)
    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        net_before = D(item.net_pay)
        item.leave_cash_amount = D("500.00")
        recompute_payroll_item(item, db.get(PayrollRun, run_id))
        priced_net = D(item.net_pay)
        db.commit()

    page = c.get(f"/payroll/runs/{run_id}").text
    assert "بدل رصيد الإجازات" in page
    assert "500" in page
    assert priced_net == net_before + D("500.00"), "the cash has to be inside the net, not beside it"


def test_a_transfer_inside_an_approved_payroll_month_is_refused(pgapp):
    """Main, 8 Dec 2026 (item 7): the transfer chain had no test.

    A transfer dated inside a month whose payroll is approved or closed would re-price days that were already paid.
    """
    from app.models import Department, Employee, PayrollItem, PayrollRun

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)
    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        employee_id = item.employee_id
        department_before = db.get(Employee, employee_id).department_id
        maintenance = Department(name="صيانة", name_en="Maintenance", active=True)
        db.add(maintenance)
        db.flush()
        new_department_id = maintenance.id
        run.status = "approved"
        db.commit()

    response = c.post(f"/employees/{employee_id}/transfer",
                      data={"department_id": new_department_id, "effective_date": "2026-11-15",
                            "reason": "synthetic transfer", "csrf_token": tok},
                      follow_redirects=False)
    assert response.status_code == 409
    assert "معتمد أو مغلق" in response.text
    with c.factory() as db:
        assert db.get(Employee, employee_id).department_id == department_before   # nothing moved


def test_a_transfer_reprices_the_open_month_with_the_new_department_divisor(pgapp):
    """A month that starts on or after the transfer date follows the new department, and its item is recomputed."""
    from app.models import Department, Employee, PayrollItem

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    run_id, tok = _run(c, 2026, 11)
    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        employee_id = item.employee_id
        item.overtime_divisor_hours = D("8")   # the divisor it was priced with before the transfer
        maintenance = Department(name="صيانة", name_en="Maintenance", active=True)
        db.add(maintenance)
        db.flush()
        new_department_id = maintenance.id
        db.commit()

    response = c.post(f"/employees/{employee_id}/transfer",
                      data={"department_id": new_department_id, "effective_date": "2026-11-15",
                            "reason": "synthetic transfer", "csrf_token": tok},
                      follow_redirects=False)
    assert response.status_code == 303, response.text[:300]
    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert D(str(item.overtime_divisor_hours)) == D("9")
        assert db.get(Employee, employee_id).department_id == new_department_id
