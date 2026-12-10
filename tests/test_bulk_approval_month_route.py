"""Review page and POST: with two months under review the bulk button needs a chosen month and approves only it."""
import re
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select

from tests.test_routes_security import client, csrf_from, login  # noqa: F401


def _seed(client):
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, Employee
    ids = {}
    with SessionLocal.begin() as db:
        employee = Employee(code="BULK-M-1", full_name="Bulk Month Employee", department_id=client.test_department_id,
            position="Test", hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
            daily_hours=Decimal("8"))
        db.add(employee)
        db.flush()
        for tag, start, end, day in (("1", date(2026, 10, 1), date(2026, 10, 31), date(2026, 10, 6)),
                                     ("2", date(2026, 11, 1), date(2026, 11, 30), date(2026, 11, 6))):
            batches = [AttendanceImportBatch(source_type=kind, period_start=start, period_end=end,
                original_filename=f"{tag}{kind}.xlsx", file_sha256=(tag + n) * 32, uploaded_by="integration-admin",
                status="parsed", row_count=0, issue_count=0) for kind, n in (("program_report", "a"), ("fingerprint", "b"))]
            db.add_all(batches)
            db.flush()
            month = AttendanceMonth(period_start=start, period_end=end, program_import_batch_id=batches[0].id,
                fingerprint_import_batch_id=batches[1].id, status="under_review", created_by="integration-admin")
            db.add(month)
            db.flush()
            record = AttendanceDailyRecord(schedule_source="schedule", employee_id=employee.id, work_date=day,
                program_clock_in=datetime(day.year, day.month, day.day, 8, 0),
                program_clock_out=datetime(day.year, day.month, day.day, 16, 0), status="ready_for_review",
                program_import_batch_id=batches[0].id, fingerprint_import_batch_id=batches[1].id)
            db.add(record)
            db.flush()
            ids[tag] = (month.id, record.id)
    return ids


def test_two_months_need_a_choice_and_one_click_approves_only_that_month(client):
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord
    ids = _seed(client)
    assert login(client).status_code == 303
    page = client.get("/attendance/review")
    assert page.status_code == 200
    assert 'action="/attendance/approve-all-matching"' not in page.text      # no bulk form until a month is chosen
    for tag in ("1", "2"):
        assert f"/attendance/review?month_id={ids[tag][0]}" in page.text
    chosen = client.get(f"/attendance/review?month_id={ids['2'][0]}")
    assert f'name="month_id" value="{ids["2"][0]}"' in chosen.text
    scope = re.search(r'name="scope_token" value="([0-9a-f]+)"', chosen.text).group(1)
    response = client.post("/attendance/approve-all-matching", follow_redirects=False,
        data={"csrf_token": csrf_from(chosen), "reason": "synthetic", "scope_token": scope, "month_id": str(ids["2"][0])})
    assert response.status_code == 303 and "bulk_approved=1" in response.headers["location"]
    with SessionLocal() as db:
        statuses = {r.id: r.status for r in db.scalars(select(AttendanceDailyRecord)).all()}
    assert statuses[ids["2"][1]] == "approved" and statuses[ids["1"][1]] == "ready_for_review"
    # without a month the POST is refused
    again = client.post("/attendance/approve-all-matching", follow_redirects=False,
        data={"csrf_token": csrf_from(chosen), "reason": "synthetic", "scope_token": scope})
    assert "bulk_stale=1" in again.headers["location"]


def test_decision_13_month_link_filters_the_review_table(client):
    """Decision 13: the month links filter the table to that month, not only the bulk scope."""
    ids = _seed(client)
    assert login(client).status_code == 303
    whole = client.get("/attendance/review").text
    assert "2 / 2" in whole
    filtered = client.get(f"/attendance/review?month_id={ids['2'][0]}").text
    assert "1 / 1" in filtered
    assert "06/11/2026" in filtered and "06/10/2026" not in filtered
    other = client.get(f"/attendance/review?month_id={ids['1'][0]}").text
    assert "1 / 1" in other and "06/10/2026" in other and "06/11/2026" not in other
