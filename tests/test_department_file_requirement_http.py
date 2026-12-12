"""0011 through the real routes: the block redirects/refuses and names the department."""
import json
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from app.models import (
    AttendanceDailyRecord, AttendanceImportBatch, AuditLog, AttendanceMonth, DepartmentWorkbookExport,
    DepartmentWorkbookPreparation, LeaveRegisterEntry, PayrollRun,
)
from tests.test_payroll_routes import (  # noqa: F401  (fixture re-export)
    create_test_payroll_run, csrf, login, payroll_client)

pytestmark = pytest.mark.department_file_rule
DEPT = "Payroll Test Department"


def _file(client, month):
    with client.test_session_factory.begin() as db:
        manifest = {"version": 1, "manifest": {"department": DEPT, "month_start": month.isoformat()}}
        db.add(DepartmentWorkbookExport(id="http-x1", actor_id=1, manifest_json=json.dumps(manifest),
            manifest_sha256="0" * 64, source_digest="0" * 64, created_at=datetime.now(timezone.utc)))
        db.flush()
        prep = DepartmentWorkbookPreparation(export_id="http-x1", return_sha256="1" * 64, actor_id=1,
            evidence_json="{}", created_at=datetime.now(timezone.utc))
        db.add(prep)
        db.flush()
        db.add(AuditLog(actor="a", action="department_file_imported", entity_type="department_workbook_preparation",
                        entity_id=str(prep.id), reason="x"))


def test_payroll_approval_route_blocks_and_names_department(payroll_client):
    c = payroll_client
    login(c)
    run_id = create_test_payroll_run(c)
    tok = csrf(c.get(f"/payroll/runs/{run_id}"))
    r = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("?error=missing_dept_files")
    page = c.get(r.headers["location"])
    assert DEPT in page.text
    with c.test_session_factory() as db:
        assert db.get(PayrollRun, run_id).status == "draft"
    _file(c, date(2026, 10, 1))
    r = c.post(f"/payroll/runs/{run_id}/approve", data={"csrf_token": tok}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]


def test_attendance_month_approval_route_blocks_and_names_department(payroll_client):
    c = payroll_client
    login(c)
    with c.test_session_factory.begin() as db:
        month = db.scalar(select(AttendanceMonth))
        month.status = "under_review"
        month_id = month.id
        db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=1, work_date=date(2026, 10, 1),
            program_import_batch_id=month.program_import_batch_id,
            fingerprint_import_batch_id=month.fingerprint_import_batch_id, status="approved"))
        for batch in db.scalars(select(AttendanceImportBatch)):
            batch.status = "parsed"
    tok = csrf(c.get("/attendance/months"))
    data = {"csrf_token": tok, "reason": "approved", "coverage_confirmed": "true"}
    # A browser asks for the page, and the page is where the link lives; the JSON detail carries the sentence only.
    r = c.post(f"/attendance/months/{month_id}/approve", data=data, follow_redirects=False,
               headers={"accept": "text/html"})
    assert r.status_code == 400 and DEPT in r.text
    # HR is sent to the screen that imports the department file, exactly as the unapproved-days refusal sends it to
    # the review screen: a refusal that names the problem and offers nowhere to go is a dead end (12 Dec 2026).
    assert 'href="/leave/departments"' in r.text and "فتح ملفات الأقسام" in r.text
    with c.test_session_factory() as db:
        assert db.get(AttendanceMonth, month_id).status == "under_review"
    _file(c, date(2026, 10, 1))
    r = c.post(f"/attendance/months/{month_id}/approve", data=data, follow_redirects=False)
    assert r.status_code == 303


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_ai_approval_surface_shows_the_message(lang):
    from app.department_file_requirement import MissingDepartmentFilesError
    from app.main import _ai_failure
    text = _ai_failure(MissingDepartmentFilesError([DEPT]), "approve", lang)
    assert DEPT in text


def test_a_day_with_no_punch_is_resolved_from_the_attendance_screen(payroll_client, monkeypatch):
    """The month's blocker: a workday with no punch and no department file listing had no route at all.

    The attendance screen's own approval needs two times, and the department review refused any day a file did not
    list, so an absence could not be decided anywhere (11 Dec 2026). The decision form on /attendance/review posts to
    the same route the department review uses.
    """
    c = payroll_client
    login(c)
    # The department router holds its own SessionLocal, so it needs the fixture's database too.
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    with c.test_session_factory.begin() as db:
        record = AttendanceDailyRecord(employee_id=c.test_employee_id, work_date=date(2026, 11, 10),
                                       status="needs_review")
        db.add(record)
        db.flush()
        record_id = record.id
    page = c.get("/attendance/review")
    assert f'action="/leave/departments/review/{record_id}/resolve"' in page.text
    assert "حفظ قرار اليوم" in page.text
    response = c.post(f"/leave/departments/review/{record_id}/resolve",
                      data={"csrf_token": csrf(page), "code": "U", "reason": "تأكد إن الموظف ما جاش",
                            "back": "attendance"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/attendance/review?resolved={record_id}"
    with c.test_session_factory() as db:
        assert db.get(AttendanceDailyRecord, record_id).status == "rejected"
        assert db.scalar(select(LeaveRegisterEntry.code)) == "U"
    # Gone from the pending list, so it no longer blocks the month.
    assert "2026-11-10" not in c.get("/attendance/review").text


def test_the_same_form_approves_a_present_day_only_with_two_times(payroll_client, monkeypatch):
    c = payroll_client
    login(c)
    # The department router holds its own SessionLocal, so it needs the fixture's database too.
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    with c.test_session_factory.begin() as db:
        record = AttendanceDailyRecord(employee_id=c.test_employee_id, work_date=date(2026, 11, 10),
                                       status="needs_review")
        db.add(record)
        db.flush()
        record_id = record.id
    token = csrf(c.get("/attendance/review"))
    refused = c.post(f"/leave/departments/review/{record_id}/resolve",
                     data={"csrf_token": token, "code": "PRESENT", "reason": "الموظف حضر",
                           "back": "attendance"}, follow_redirects=False)
    assert refused.status_code == 303 and refused.headers["location"] == "/attendance/review?error=resolve_times"
    with c.test_session_factory() as db:
        assert db.get(AttendanceDailyRecord, record_id).status == "needs_review"
    accepted = c.post(f"/leave/departments/review/{record_id}/resolve",
                      data={"csrf_token": token, "code": "PRESENT", "reason": "الموظف حضر",
                            "back": "attendance", "clock_in": "2026-11-10T09:00", "clock_out": "2026-11-10T17:00"},
                      follow_redirects=False)
    assert accepted.status_code == 303 and accepted.headers["location"] == f"/attendance/review?resolved={record_id}"
    with c.test_session_factory() as db:
        row = db.get(AttendanceDailyRecord, record_id)
        assert row.status == "approved" and row.worked_minutes == 480
        assert row.approved_clock_in == datetime(2026, 11, 10, 9, 0)


def test_a_refused_department_return_keeps_its_reason(payroll_client, monkeypatch, caplog):  # noqa: F811
    """The reason used to be dropped: every refusal read the same sentence and nothing was logged (11 Dec 2026)."""
    import logging

    c = payroll_client
    login(c)
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    page = c.get("/leave/departments")
    with caplog.at_level(logging.WARNING, logger="app.department_workflow_routes"):
        response = c.post("/leave/departments/return",
                          data={"csrf_token": csrf(page), "export_id": "not-a-sha"},
                          files={"workbook": ("x.xlsx", b"not a workbook", "application/octet-stream")},
                          follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/leave/departments?error=return")
    assert "department return refused: Exact export reference required." in caplog.text
    # The reason now reaches the screen in its own words: the message becomes its code, the code travels in the URL,
    # and the page prints its sentence. Before this the manager read one generic line and the cause stayed in the log.
    from app.refusal_messages import RECEIPT_SENTENCES

    assert "reason=reference" in response.headers["location"]
    assert RECEIPT_SENTENCES["reference"] in c.get(response.headers["location"]).text


# ---- the rest-day decisions are reachable from the screen, and only on a rest day (11 Dec 2026) --------

def _listed_day(client, day, *, schedule_value, status="needs_review"):
    """A day listed for review with the comparator's own payload, so the screen reads the same notes it writes."""
    payload = {"source": "threeway_review", "run_id": 1, "period_start": "2026-11-01", "period_end": "2026-11-30",
               "employee_id": client.test_employee_id, "work_date": day.isoformat(),
               "sources_present": ["fingerprint", "schedule"],
               "issues": [{"code": "schedule_off_or_leave_but_punched", "sources": ["fingerprint", "schedule"],
                           "difference": {"schedule": schedule_value, "fingerprint": "08:02-16:05"}}]}
    with client.test_session_factory.begin() as db:
        record = AttendanceDailyRecord(employee_id=client.test_employee_id, work_date=day, status=status,
                                       review_notes=json.dumps(payload, sort_keys=True))
        db.add(record)
        db.flush()
        return record.id


@pytest.mark.parametrize("code", ["REST_COMP", "REST_SUBSTITUTE", "REST_IGNORE"])
def test_each_rest_day_decision_posts_from_the_attendance_screen(payroll_client,  # noqa: F811
             monkeypatch, code):
    """The code accepted three decisions no screen sent, so HR was told to choose one it could not choose."""
    c = payroll_client
    login(c)
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    record_id = _listed_day(c, date(2026, 11, 10), schedule_value="OFF")
    page = c.get("/attendance/review")
    assert f'<option value="{code}">' in page.text
    response = c.post(f"/leave/departments/review/{record_id}/resolve",
                      data={"csrf_token": csrf(page), "code": code, "reason": "اتفقنا على بدل يوم الراحة",
                            "back": "attendance"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/attendance/review?resolved={record_id}"
    with c.test_session_factory() as db:
        record = db.get(AttendanceDailyRecord, record_id)
        assert record.status == "rejected"
        assert code in (record.review_notes or "")
        # Recorded, and nothing else moves: no register write, no approved times, no money.
        assert db.scalars(select(LeaveRegisterEntry)).all() == []
        assert record.approved_clock_in is None and record.approved_clock_out is None
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "department_file_review_resolved",
                                                  AuditLog.entity_id == str(record_id))).all()
        assert [row.new_value for row in audit] == [code]


def test_a_leave_day_does_not_offer_the_rest_day_decisions_and_refuses_them(payroll_client,  # noqa: F811
             monkeypatch):
    """A leave day with a punch is a question for Mo: REST_IGNORE there would close it with the leave unspent."""
    c = payroll_client
    login(c)
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    record_id = _listed_day(c, date(2026, 11, 11), schedule_value="A")
    page = c.get("/attendance/review")
    assert 'value="REST_COMP"' not in page.text
    refused = c.post(f"/leave/departments/review/{record_id}/resolve",
                     data={"csrf_token": csrf(page), "code": "REST_IGNORE", "reason": "مش عايزين نعمل حاجة",
                           "back": "attendance"}, follow_redirects=False)
    assert refused.status_code == 303 and refused.headers["location"] == "/attendance/review?error=resolve_rest"
    with c.test_session_factory() as db:
        assert db.get(AttendanceDailyRecord, record_id).status == "needs_review"
        assert db.scalars(select(LeaveRegisterEntry)).all() == []


def test_an_official_holiday_offers_the_rest_day_decisions(payroll_client,  # noqa: F811
             monkeypatch):
    """The holiday is the date HR recorded, so it takes the same three decisions as the schedule's own rest day."""
    from app.models import LeaveHoliday

    c = payroll_client
    login(c)
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    with c.test_session_factory.begin() as db:
        db.add(LeaveHoliday(holiday_date=date(2026, 11, 12), name="Official holiday", created_by="hr"))
    record_id = _listed_day(c, date(2026, 11, 12), schedule_value="08:00")
    page = c.get("/attendance/review")
    assert 'value="REST_COMP"' in page.text
    response = c.post(f"/leave/departments/review/{record_id}/resolve",
                      data={"csrf_token": csrf(page), "code": "REST_SUBSTITUTE", "reason": "راحة بديلة يوم تاني",
                            "back": "attendance"}, follow_redirects=False)
    assert response.headers["location"] == f"/attendance/review?resolved={record_id}"
    with c.test_session_factory() as db:
        assert db.get(AttendanceDailyRecord, record_id).status == "rejected"
        assert db.scalars(select(LeaveRegisterEntry)).all() == []


def test_a_day_the_notes_cannot_describe_says_so_and_points_at_the_sources(payroll_client,  # noqa: F811
             monkeypatch):
    """The guard used to answer "rest day" for notes it could not read, so a row with no readable source could take a
    rest-day decision and close with the leave unspent and the day unpaid (11 Dec 2026).

    It now answers "I cannot tell", refuses the decision, and the screen says which source would settle the day instead
    of staying silent.
    """
    c = payroll_client
    login(c)
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    with c.test_session_factory.begin() as db:
        record = AttendanceDailyRecord(employee_id=c.test_employee_id, work_date=date(2026, 11, 13),
                                       status="needs_review",
                                       review_notes="schedule_off_or_leave_but_punched")
        db.add(record)
        db.flush()
        record_id = record.id
    page = c.get("/attendance/review")
    assert "data-rest-day-unknown" in page.text
    assert "ناقص الجدول أو ملف القسم" in page.text
    assert 'href="/schedules"' in page.text and 'href="/leave/departments"' in page.text
    assert 'value="REST_COMP"' not in page.text
    refused = c.post(f"/leave/departments/review/{record_id}/resolve",
                     data={"csrf_token": csrf(page), "code": "REST_IGNORE", "reason": "مش عارفين اليوم ده إيه",
                           "back": "attendance"}, follow_redirects=False)
    assert refused.status_code == 303
    assert refused.headers["location"] == "/attendance/review?error=resolve_rest"
    with c.test_session_factory() as db:
        assert db.get(AttendanceDailyRecord, record_id).status == "needs_review"
        assert db.scalars(select(LeaveRegisterEntry)).all() == []


@pytest.mark.usefixtures("payroll_client")
def test_a_month_refused_for_unapproved_days_links_to_the_review_screen(request):
    """The refusal that says "there are days that are not approved" must offer the screen where they are approved.

    HR read the sentence on a bare error page with no way to reach the days except by remembering the screen
    (Main, 11 Dec 2026)."""
    c = request.getfixturevalue("payroll_client")
    login(c)
    with c.test_session_factory.begin() as db:
        month = db.scalar(select(AttendanceMonth))
        month.status = "under_review"
        month_id = month.id
        db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=1, work_date=date(2026, 10, 1),
            program_import_batch_id=month.program_import_batch_id,
            fingerprint_import_batch_id=month.fingerprint_import_batch_id, status="needs_review"))
        for batch in db.scalars(select(AttendanceImportBatch)):
            batch.status = "parsed"
    tok = csrf(c.get("/attendance/months"))
    data = {"csrf_token": tok, "reason": "approved", "coverage_confirmed": "true"}

    # The browser sends Accept: text/html, and that is what makes the refusal a page rather than JSON.
    html = {"accept": "text/html"}
    # The case that must not carry the link first: a refusal about the reason typed, not about the days.
    short = c.post(f"/attendance/months/{month_id}/approve",
                   data={**data, "reason": "ab"}, headers=html, follow_redirects=False)
    assert short.status_code == 400
    assert 'href="/attendance/review"' not in short.text

    refused = c.post(f"/attendance/months/{month_id}/approve", data=data, headers=html, follow_redirects=False)
    assert refused.status_code == 400
    assert 'href="/attendance/review"' in refused.text
    assert "مراجعة الأيام غير المعتمدة" in refused.text
    with c.test_session_factory() as db:
        assert db.get(AttendanceMonth, month_id).status == "under_review"


def test_the_month_refusal_link_is_in_the_page_language():
    from app.month_approval_refusal import month_approval_action

    path, label = month_approval_action(ValueError("attendance_month_has_unapproved_daily_records"))
    assert path == "/attendance/review"
    from app.i18n import translate_text
    for language, expected in (("en", "Review the days that are not approved"),
                               ("zh", "复核未批准的日期")):
        assert translate_text(label, language) == expected
    # A refusal with no screen behind it carries no link rather than a guessed one.
    assert month_approval_action(ValueError("attendance_month_already_approved")) is None


def test_the_department_file_refusal_carries_its_link_by_exception_type_not_by_wording():
    from app.department_file_requirement import MissingDepartmentFilesError
    from app.month_approval_refusal import month_approval_action
    assert month_approval_action(MissingDepartmentFilesError(["Reception", "Security"])) == (
        "/leave/departments", "فتح ملفات الأقسام")
    # A plain ValueError with the same sentence still links: the code travels before the colon.
    assert month_approval_action(ValueError("Department files missing for the month: Reception")) == (
        "/leave/departments", "فتح ملفات الأقسام")
    # A refusal with no screen to fix it stays without a link rather than pointing somewhere wrong.
    assert month_approval_action(ValueError("attendance_month_already_approved")) is None
