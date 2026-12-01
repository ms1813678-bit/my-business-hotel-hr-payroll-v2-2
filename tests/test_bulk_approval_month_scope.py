"""Bulk "approve all matching" is scoped to ONE month under review (two months: only the chosen one). Synthetic data."""
from datetime import date, datetime

import pytest

from app.attendance_workflow import (BulkScopeMismatch, approve_all_matching_attendance, bulk_approval_scope,
    persist_daily_attendance_proposal)
from app.models import AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth
from tests.test_attendance_workflow import db_session  # noqa: F401


def _month(db, start, end, tag):
    batches = []
    for kind, n in (("program_report", "a"), ("fingerprint", "b")):
        batch = AttendanceImportBatch(source_type=kind, period_start=start, period_end=end,
            original_filename=f"{tag}-{kind}.xlsx", file_sha256=(tag + n) * 32, uploaded_by="hr-admin",
            status="parsed", row_count=0, issue_count=0)
        db.add(batch)
        batches.append(batch)
    db.flush()
    month = AttendanceMonth(period_start=start, period_end=end, program_import_batch_id=batches[0].id,
        fingerprint_import_batch_id=batches[1].id, status="under_review", created_by="hr-admin")
    db.add(month)
    db.flush()
    return month, batches


def _ready(db, month, batches, day):
    record = persist_daily_attendance_proposal(db, employee_id=1, proposal={
        "work_date": day, "program_clock_in": datetime(day.year, day.month, day.day, 8, 0),
        "program_clock_out": datetime(day.year, day.month, day.day, 16, 0),
        "status": "ready_for_review", "issues": []}, actor="hr-admin")
    record.program_import_batch_id, record.fingerprint_import_batch_id = batches[0].id, batches[1].id
    db.flush()
    return record


@pytest.fixture()
def two_months(db_session):
    db = db_session
    m1, b1 = _month(db, date(2026, 10, 1), date(2026, 10, 31), "1")
    m2, b2 = _month(db, date(2026, 11, 1), date(2026, 11, 30), "2")
    r1 = _ready(db, m1, b1, date(2026, 10, 5))
    r2 = _ready(db, m2, b2, date(2026, 11, 5))
    db.commit()
    return db, m1, m2, r1, r2


def test_one_click_approves_only_the_selected_month(two_months):
    db, m1, m2, r1, r2 = two_months
    pairs, token = bulk_approval_scope(db, m2.id)
    assert [r.id for r, _, _ in pairs] == [r2.id]
    result = approve_all_matching_attendance(db, actor="hr-admin", reason="synthetic month two", scope_token=token,
        month_id=m2.id)
    db.commit()
    assert result["approved"] == 1
    db.refresh(r1); db.refresh(r2)
    assert r2.status == "approved" and r1.status == "ready_for_review"


def test_two_months_without_a_choice_are_refused_and_nothing_is_approved(two_months):
    db, m1, m2, r1, r2 = two_months
    with pytest.raises(ValueError, match="attendance_bulk_month_required"):
        bulk_approval_scope(db)
    with pytest.raises(ValueError, match="attendance_bulk_month_required"):
        approve_all_matching_attendance(db, actor="hr-admin", reason="synthetic")
    db.refresh(r1); db.refresh(r2)
    assert r1.status == r2.status == "ready_for_review"


def test_token_of_one_month_does_not_work_for_another(two_months):
    db, m1, m2, r1, r2 = two_months
    _, token_one = bulk_approval_scope(db, m1.id)
    with pytest.raises(BulkScopeMismatch):
        approve_all_matching_attendance(db, actor="hr-admin", reason="synthetic", scope_token=token_one, month_id=m2.id)
    db.refresh(r1); db.refresh(r2)
    assert r1.status == r2.status == "ready_for_review"


def test_a_month_not_under_review_cannot_be_chosen(two_months):
    db, m1, m2, r1, r2 = two_months
    m1.status = "approved"
    db.flush()
    with pytest.raises(ValueError, match="attendance_bulk_month_not_under_review"):
        bulk_approval_scope(db, m1.id)
    # one month left under review: it is the default, the other month's record stays untouched
    pairs, _ = bulk_approval_scope(db)
    assert [r.id for r, _, _ in pairs] == [r2.id]
