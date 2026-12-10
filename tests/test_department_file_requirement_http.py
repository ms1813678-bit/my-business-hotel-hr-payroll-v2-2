"""0011 through the real routes: the block redirects/refuses and names the department."""
import json
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from app.models import (
    AttendanceDailyRecord, AttendanceImportBatch, AuditLog, AttendanceMonth, DepartmentWorkbookExport,
    DepartmentWorkbookPreparation, PayrollRun,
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
    r = c.post(f"/attendance/months/{month_id}/approve", data=data, follow_redirects=False)
    assert r.status_code == 400 and DEPT in r.text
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
