"""0012: auto-handling of a returned department file, by code, on the register mechanism."""
import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.department_file_auto import (
    AUDIT_REASON, annual_balance_basis, auto_handle_returned_file, resolve_review_day,
)
from app.leave_workflow import add_balance_entry
from app.models import (
    CAIRO_TZ,
    AdminAccount, AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, AuditLog, Base, Department,
    DepartmentWorkbookExport, DepartmentWorkbookPreparation, Employee, EmployeeServicePeriod, LeaveBalanceTransaction,
    LeaveHoliday, LeaveRecord, LeaveRegisterEntry, LeaveType,
)

D = date(2026, 11, 10)


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine)() as s:
        s.add(AdminAccount(username="a", password_hash="x", active=True))
        dept = Department(name="Kitchen", active=True)
        s.add(dept)
        s.add(LeaveType(code="annual", name_ar="س", name_en="Annual", tracks_balance=True))
        s.add(LeaveType(code="sick", name_ar="م", name_en="Sick", tracks_balance=False))
        s.flush()
        emp = Employee(code="K1", full_name="K1", department_id=dept.id, position="p", hire_date=date(2024, 1, 1),
                       status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        s.add(emp)
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2024, 1, 1)))
        s.flush()
        s.emp_id = emp.id
        yield s


def _balance(db, days):
    annual = db.scalar(select(LeaveType).where(LeaveType.code == "annual"))
    add_balance_entry(db, employee_id=db.emp_id, leave_type=annual, transaction_type="opening",
                      days_delta=Decimal(days), reason="open", actor="a")


_n = [0]


def _prep(db, days):
    """days: list of (date, code)."""
    _n[0] += 1
    rows = [dict(employee_id=db.emp_id, date=d.isoformat(), code=c, raw_value=c, sheet="Entry", cell="C5")
            for d, c in days]
    export = DepartmentWorkbookExport(id="e%d" % _n[0], actor_id=1, manifest_json="{}", manifest_sha256="0" * 64,
                                      source_digest="0" * 64, created_at=datetime.now(timezone.utc))
    db.add(export)
    db.flush()
    prep = DepartmentWorkbookPreparation(export_id=export.id, return_sha256="%064d" % _n[0], actor_id=1,
                                         evidence_json=json.dumps(rows), created_at=datetime.now(timezone.utc))
    db.add(prep)
    db.flush()
    return prep


def _record(db, day, *, first=None, last=None, sched=(8, 16), status="needs_review", notes=None, batch=False):
    at = lambda h: datetime(day.year, day.month, day.day, h)  # noqa: E731
    rec = AttendanceDailyRecord(schedule_source="schedule", employee_id=db.emp_id, work_date=day, status=status, review_notes=notes,
        scheduled_start_at=at(sched[0]) if sched else None, scheduled_end_at=at(sched[1]) if sched else None,
        first_clock_in=at(first[0]) + timedelta(minutes=first[1]) if first else None,
        last_clock_out=at(last[0]) + timedelta(minutes=last[1]) if last else None)
    if batch:
        b = AttendanceImportBatch(source_type="fingerprint", period_start=day, period_end=day, original_filename="f",
            file_sha256="%064d" % (day.toordinal() * 7), uploaded_by="a", status="parsed", row_count=0, issue_count=0)
        db.add(b)
        db.flush()
        rec.fingerprint_import_batch_id = b.id
    db.add(rec)
    db.flush()
    return rec


def _run(db, days):
    return auto_handle_returned_file(db, preparation=_prep(db, days), actor="hr")


def _results(res):
    return {o.work_date: (o.result, o.reason) for o in res.outcomes}


def test_p_clean_day_is_approved_with_fingerprint_times(db):
    rec = _record(db, D, first=(8, 2), last=(16, 5))
    res = _run(db, [(D, "P")])
    assert _results(res)[D][0] == "auto"
    assert rec.status == "approved" and rec.approved_clock_in == rec.first_clock_in
    assert AUDIT_REASON in rec.review_notes


def test_p_without_punch_or_unclean_or_short_goes_to_review(db):
    d2, d3 = D + timedelta(days=1), D + timedelta(days=2)
    _record(db, d2, first=(8, 0), last=None)
    _record(db, d3, first=(8, 0), last=(12, 0))          # 4 hours short of an 8-hour shift
    d4 = D + timedelta(days=3)
    r4 = _record(db, d4, first=(8, 0), last=(16, 0), notes="dst issue")
    res = _run(db, [(D, "P"), (d2, "P"), (d3, "P"), (d4, "P")])
    r = _results(res)
    assert [r[x][1] for x in (D, d2, d3, d4)] == [
        "presence_without_punch", "presence_without_punch", "short_presence_day", "presence_not_clean"]
    assert r4.status == "needs_review"


def test_five_hour_limit_is_exact_and_a_late_ordinary_day_auto_approves(db):
    d2, d3 = D + timedelta(days=1), D + timedelta(days=2)
    five = _record(db, D, first=(8, 0), last=(13, 0))           # exactly 5 hours: review
    over = _record(db, d2, first=(8, 0), last=(13, 1))          # 5 hours 1 minute: auto
    late_early = _record(db, d3, first=(9, 30), last=(15, 30))  # 6 hours, late and early: auto
    r = _results(_run(db, [(D, "P"), (d2, "P"), (d3, "P")]))
    assert r[D] == ("review", "short_presence_day")
    assert r[d2][0] == "auto" and r[d3][0] == "auto"
    assert five.status == "needs_review" and over.status == "approved" and late_early.status == "approved"


def test_a_with_balance_registers_without_leave_record_or_ledger_post(db):
    _balance(db, 5)
    ledger_before = db.scalar(select(func.count(LeaveBalanceTransaction.id)))
    res = _run(db, [(D, "A")])
    assert _results(res)[D][0] == "auto"
    entry = db.scalar(select(LeaveRegisterEntry))
    assert (entry.code, entry.source, entry.leave_record_id) == ("A", "department file", None)
    # Import never spends the balance: month earning is the single owner of the debit.
    assert db.scalar(select(func.count(LeaveBalanceTransaction.id))) == ledger_before
    assert db.scalar(select(func.count(LeaveRecord.id))) == 0
    basis = annual_balance_basis(db, db.emp_id)
    assert basis["ledger"] == 5 and basis["pending"] == 1
    assert db.scalar(select(AuditLog).where(AuditLog.action == "department_file_auto_handled")).reason == AUDIT_REASON


def test_not_enough_balance_is_listed_with_the_warning_and_not_registered(db):
    _balance(db, 1)
    d2 = D + timedelta(days=1)
    res = _run(db, [(D, "A"), (d2, "A")])
    r = _results(res)
    assert r[D][0] == "auto" and r[d2] == ("review", "balance_not_enough")
    row = db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.work_date == d2))
    notes = json.loads(row.review_notes)
    assert notes["kind"] == "balance_not_enough" and "with this day -1" in notes["detail"]
    assert row.status == "needs_review"
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 1


def test_hr_confirm_of_short_balance_writes_register_not_leave_record(db):
    _run(db, [(D, "A")])
    row = db.scalar(select(AttendanceDailyRecord))
    resolve_review_day(db, record_id=row.id, code="A", actor="hr", reason="HR confirms with negative balance")
    entry = db.scalar(select(LeaveRegisterEntry))
    assert entry.code == "A" and entry.leave_record_id is None
    assert db.scalar(select(func.count(LeaveRecord.id))) == 0
    assert row.status == "rejected"          # resolved: no longer blocks the month
    assert db.scalar(select(func.count(LeaveRegisterEntry.id)).where(LeaveRegisterEntry.code == "U")) == 0
    with pytest.raises(ValueError):          # cannot be resolved twice
        resolve_review_day(db, record_id=row.id, code="A", actor="hr", reason="again")


def test_unresolved_balance_day_is_never_turned_into_u(db):
    _run(db, [(D, "A")])
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 0


def test_sick_day_is_registered_and_counted_without_accrual_effect(db):
    from app.leave_sick_counter_view import sick_counter_by_employee
    _run(db, [(D, "S")])
    assert db.scalar(select(LeaveRegisterEntry.code)) == "S"
    counter = sick_counter_by_employee(db, [db.emp_id], D)[db.emp_id]
    assert 1 in counter.values()
    assert db.scalar(select(func.count(LeaveBalanceTransaction.id))) == 0


def test_u_with_punch_and_leave_with_fingerprint_absence_go_to_review(db):
    d2 = D + timedelta(days=1)
    _record(db, D, first=(8, 0), last=(16, 0))
    _record(db, d2, first=None, last=None, batch=True)
    r = _results(_run(db, [(D, "U"), (d2, "A")]))
    assert r[D] == ("review", "leave_with_punch") and r[d2] == ("review", "leave_with_fingerprint_absence")
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 0


def test_u_and_the_other_codes_vs_fingerprint_absence(db):
    d2, d3, d4 = D + timedelta(days=1), D + timedelta(days=2), D + timedelta(days=3)
    for day in (D, d2, d3, d4):
        _record(db, day, first=None, last=None, batch=True)
    db.add(LeaveHoliday(holiday_date=d4, name="h", created_by="a"))
    db.flush()
    _balance(db, 5)
    r = _results(_run(db, [(D, "U"), (d2, "S"), (d3, "A"), (d4, "H")]))
    assert r[D][0] == "auto"                                  # U with a fingerprint absence registers
    assert r[d2] == ("review", "leave_with_fingerprint_absence")
    assert r[d3] == ("review", "leave_with_fingerprint_absence")
    assert r[d4][0] == "auto"                                 # H follows its own rule (listed holiday)
    assert db.scalar(select(LeaveRegisterEntry.code).where(LeaveRegisterEntry.work_date == D)) == "U"


def test_holiday_must_be_listed_and_w_is_accepted_without_a_rest_check(db):
    db.add(LeaveHoliday(holiday_date=D, name="h", created_by="a"))
    db.flush()
    d2 = D + timedelta(days=1)
    days = [(D, "H"), (d2, "H")] + [(D + timedelta(days=n), "W") for n in (3, 4, 5, 6)]
    r = _results(_run(db, days))
    assert r[D][0] == "auto" and r[d2] == ("review", "holiday_not_listed")
    assert all(r[D + timedelta(days=n)][0] == "auto" for n in (3, 4, 5, 6))   # any W from the Excel registers


def test_reimport_is_idempotent_and_never_edits(db):
    _balance(db, 5)
    days = [(D, "A"), (D + timedelta(days=1), "S")]
    _run(db, days)
    audit_before = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "department_file_auto_handled"))
    r = _results(_run(db, days))
    assert {v[0] for v in r.values()} == {"unchanged"}
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 2
    assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "department_file_auto_handled")) == audit_before
    # A later file that differs does not edit the registered day; it lists the difference.
    r = _results(_run(db, [(D, "U")]))
    assert r[D] == ("review", "register_differs")
    assert db.scalar(select(LeaveRegisterEntry.code).where(LeaveRegisterEntry.work_date == D)) == "A"


def test_approved_attendance_month_is_refused_and_nothing_is_written(db):
    b = [AttendanceImportBatch(source_type=k, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
        original_filename=k, file_sha256=s * 64, uploaded_by="a", status="approved", row_count=0, issue_count=0)
        for k, s in (("program_report", "5"), ("fingerprint", "6"))]
    db.add_all(b)
    db.flush()
    db.add(AttendanceMonth(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
        program_import_batch_id=b[0].id, fingerprint_import_batch_id=b[1].id, status="approved", created_by="a"))
    db.flush()
    res = _run(db, [(D, "S")])
    assert _results(res)[D] == ("refused", "attendance_month_approved")
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 0


def test_import_marks_the_department_file_as_imported(db):
    from app.department_file_requirement import departments_with_file
    _run(db, [(D, "S")])
    prep = db.scalar(select(DepartmentWorkbookPreparation))
    export = db.get(DepartmentWorkbookExport, prep.export_id)
    export.manifest_json = json.dumps({"version": 1, "manifest": {"department": "Kitchen", "month_start": "2026-11-01"}})
    db.flush()
    assert departments_with_file(db, date(2026, 11, 1)) == {"Kitchen"}


def test_blank_cell_is_listed_not_guessed(db):
    r = _results(_run(db, [(D, None)]))
    assert r[D] == ("review", "unknown_department_day")


def _preview(**codes):
    from dataclasses import replace
    from app.leave_month_preview import preview_month_balances
    from tests.test_leave_month_preview import arguments
    args = arguments()
    merged = dict(args['evidence'].codes)
    merged.update(codes)
    args['evidence'] = replace(args['evidence'], codes=merged, present_days=31 - sum(merged.values()))
    args['sick_dates'] = {date(2026, 1, 2 + n) for n in range(merged['S'])}
    return preview_month_balances(**args)


def test_month_preview_spends_each_registered_a_day_once_and_s_adds_nothing_to_annual_accrual():
    base = _preview(A=1)
    more = _preview(A=2)
    assert more.annual_accrued == base.annual_accrued
    assert base.annual_balance - more.annual_balance == 1       # one more A day, one more day spent, once
    assert _preview(S=1).annual_accrued == _preview(S=2).annual_accrued
    assert _preview(S=1).annual_balance == _preview(S=2).annual_balance


from tests.test_payroll_routes import csrf, login, payroll_client  # noqa: E402,F401


def test_import_and_resolve_routes(payroll_client, monkeypatch):
    from hashlib import sha256
    c = payroll_client
    monkeypatch.setattr("app.department_workflow_routes.SessionLocal", c.test_session_factory)
    login(c)
    eid = c.test_employee_id
    rows = [dict(employee_id=eid, date="2026-11-10", code="A", raw_value="A", sheet="Entry", cell="C5"),
            dict(employee_id=eid, date="2026-11-11", code="S", raw_value="S", sheet="Entry", cell="D5")]
    body = json.dumps(rows)
    with c.test_session_factory.begin() as db:
        db.add(DepartmentWorkbookExport(id="r1", actor_id=1, manifest_json="{}", manifest_sha256="0" * 64,
                                        source_digest="0" * 64, created_at=datetime.now(timezone.utc)))
        db.flush()
        prep = DepartmentWorkbookPreparation(export_id="r1", return_sha256="a" * 64, actor_id=1, evidence_json=body,
            evidence_sha256=sha256(body.encode()).hexdigest(), created_at=datetime.now(timezone.utc))
        db.add(prep)
        db.flush()
        pid = prep.id
    tok = csrf(c.get("/leave/departments"))
    r = c.post(f"/leave/departments/receipts/{pid}/import", data={"csrf_token": tok}, follow_redirects=False)
    assert r.status_code == 303 and "auto=1" in r.headers["location"] and "review=1" in r.headers["location"]
    page = c.get(r.headers["location"])
    assert "balance_not_enough" not in page.text and "الرصيد غير كافٍ" in page.text
    assert "رصيد الإجازة السنوية" in page.text and "الرصيد بعد هذا اليوم" in page.text
    assert "Annual balance 0 day(s)" not in page.text and "#b00020" in page.text
    with c.test_session_factory() as db:
        row = db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.work_date == date(2026, 11, 10)))
        row_id = row.id
    r = c.post(f"/leave/departments/review/{row_id}/resolve",
               data={"csrf_token": tok, "code": "A", "reason": "HR confirms"}, follow_redirects=False)
    assert r.status_code == 303 and "resolved=" in r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalar(select(func.count(LeaveRegisterEntry.id)).where(LeaveRegisterEntry.code == "A")) == 1
        assert db.scalar(select(func.count(LeaveRecord.id))) == 0
        assert db.get(AttendanceDailyRecord, row_id).status == "rejected"


# Excel-only attendance setting (Mo, 2 Dec 2026 18:14 and 18:17)
def _flag(db):
    from app import attendance_excel_only as eo
    eo.set_flag(db, actor=AdminAccount(username="hr", password_hash="x", role="assistant_manager"),
                employee_id=db.emp_id, reason="r")


def test_excel_only_p_needs_no_punch_and_writes_no_record(db):
    _flag(db)
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, "P")]), actor="a")
    assert [(o.result, o.reason) for o in res.outcomes] == [("auto", "excel only")]
    assert db.scalar(select(func.count(AttendanceDailyRecord.id))) == 0
    entry = db.scalar(select(LeaveRegisterEntry))
    assert entry.code == "" and entry.work_date == D  # explicit present, covers the employed day
    again = auto_handle_returned_file(db, preparation=_prep(db, [(D, "P")]), actor="a")
    assert again.outcomes[0].result == "unchanged"
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 1


def test_excel_only_present_day_counts_in_register_evidence(db):
    from app.leave_read_model import register_evidence_summary
    _flag(db)
    auto_handle_returned_file(db, preparation=_prep(db, [(D, "P")]), actor="a")
    ev = register_evidence_summary(db, db.emp_id, D, D)
    assert (ev.present_days, ev.unknown_days) == (1, 0)


def test_not_flagged_p_without_punch_still_goes_to_review(db):
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, "P")]), actor="a")
    assert res.outcomes[0].result == "review"


def test_excel_only_empty_day_goes_to_review(db):
    _flag(db)
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, None)]), actor="a")
    assert (res.outcomes[0].result, res.outcomes[0].reason) == ("review", "unknown_department_day")


def test_excel_only_u_ignores_a_punch(db):
    _flag(db)
    _record(db, D, first=(8, 0), last=(16, 0))
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, "U")]), actor="a")
    assert res.outcomes[0].result == "auto"


@pytest.mark.parametrize("code", ["A", "S"])
def test_excel_only_a_and_s_ignore_a_punch_and_fingerprint_absence(db, code):
    _flag(db)
    _balance(db, 10)
    _record(db, D, first=(8, 0), last=(16, 0))
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, code)]), actor="a")
    assert res.outcomes[0].result == "auto"


@pytest.mark.parametrize("code", ["A", "S"])
def test_not_flagged_a_and_s_with_a_punch_still_go_to_review(db, code):
    _balance(db, 10)
    _record(db, D, first=(8, 0), last=(16, 0))
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, code)]), actor="a")
    assert res.outcomes[0].result == "review"


def test_clean_p_day_via_auto_path_reconciles_in_register_evidence(db):
    from app.leave_read_model import register_evidence_summary
    _record(db, D, first=(8, 0), last=(16, 30))
    res = auto_handle_returned_file(db, preparation=_prep(db, [(D, "P")]), actor="a")
    assert res.outcomes[0].result == "auto"
    ev = register_evidence_summary(db, db.emp_id, D, D)
    assert (ev.present_days, ev.unknown_days) == (1, 0)


def test_leaver_served_days_are_inside_service(db):
    """Finding 20: an archived employee's served days used to be refused as outside service."""
    from app.models import Employee
    emp = db.get(Employee, db.emp_id)
    emp.status = "archived"
    period = db.scalar(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == db.emp_id))
    period.end_date = D + timedelta(days=1)
    db.flush()
    db.add(LeaveHoliday(holiday_date=D + timedelta(days=5), name="h", created_by="a"))
    db.flush()
    _balance(db, 5)
    r = _results(_run(db, [(D, "A"), (D + timedelta(days=1), "A"), (D + timedelta(days=2), "A")]))
    assert r[D][0] == "auto" and r[D + timedelta(days=1)][0] == "auto"
    assert r[D + timedelta(days=2)] == ("review", "outside_service")   # after the service ended


def test_listed_day_with_an_existing_attendance_row_reaches_hr_and_resolves(db):
    """Finding 15: a day whose attendance row already existed was listed but never shown or resolvable."""
    from app.department_mismatch_review import listed_for_review, listed_review_days
    record = _record(db, D, first=None, last=None, batch=True)      # the fingerprint-absence row that already exists
    prep = _prep(db, [(D, "A")])
    result = auto_handle_returned_file(db, preparation=prep, actor="hr")
    outcome = {o.work_date: o for o in result.outcomes}[D]
    assert (outcome.result, outcome.reason) == ("review", "leave_with_fingerprint_absence")
    listed = listed_review_days(db, comparison_sha=prep.return_sha256)
    assert [item["id"] for item in listed] == [record.id]
    assert listed[0]["kind"] == "leave_with_fingerprint_absence" and listed[0]["code"] == "A"
    assert listed_for_review(db, record.id)
    resolve_review_day(db, record_id=record.id, code="A", actor="hr", reason="HR decided")
    assert db.get(AttendanceDailyRecord, record.id).status == "rejected"
    assert db.scalar(select(LeaveRegisterEntry.code).where(LeaveRegisterEntry.work_date == D)) == "A"


def _cairo_transition_days(year):
    """Days where Cairo's UTC offset changes, with the offset before and after."""
    found = {}
    previous = None
    day = date(year, 1, 1)
    while day.year == year:
        offset = datetime(day.year, day.month, day.day, 12).replace(tzinfo=CAIRO_TZ).utcoffset()
        if previous is not None and offset != previous:
            found[day] = (previous, offset)
        previous = offset
        day += timedelta(days=1)
    return found


def _punch_record(db, work_date, first, last, scheduled):
    record = AttendanceDailyRecord(schedule_source="schedule", employee_id=db.emp_id, work_date=work_date, status="needs_review",
                                   scheduled_start_at=scheduled[0], scheduled_end_at=scheduled[1],
                                   first_clock_in=first, last_clock_out=last)
    db.add(record)
    db.flush()
    return record


def test_shift_across_the_spring_forward_hour_is_judged_by_real_elapsed_time(db):
    """Wall-clock subtraction reads 310 minutes; the real elapsed time is 250, so the day is short."""
    transitions = _cairo_transition_days(2026)
    forward = [day for day, (before, after) in transitions.items() if after > before][0]
    start = datetime.combine(forward - timedelta(days=1), datetime.min.time()) + timedelta(hours=23)
    end = datetime.combine(forward, datetime.min.time()) + timedelta(hours=4, minutes=10)
    assert int((end - start).total_seconds() // 60) == 310          # what the old arithmetic saw
    record = _punch_record(db, forward, start, end, (start, end))
    result = _results(_run(db, [(forward, "P")]))
    assert result[forward] == ("review", "short_presence_day")
    assert db.get(AttendanceDailyRecord, record.id).status == "needs_review"


def _ambiguous_evening(year):
    """The night where Cairo's 23:30 wall time exists twice."""
    from app.time_semantics import local_elapsed_minutes_detail
    day = date(year, 1, 1)
    while day.year == year:
        stamp = datetime.combine(day, datetime.min.time()) + timedelta(hours=23, minutes=30)
        if local_elapsed_minutes_detail(stamp, stamp + timedelta(minutes=10))[1] == "wall_fallback":
            return day
        day += timedelta(days=1)
    raise AssertionError("no repeated Cairo hour in %d" % year)


def test_shift_touching_the_repeated_fall_back_hour_goes_to_hr_instead_of_auto_approving(db):
    """Both endpoints exist twice on the fall-back night, so the importer must not pick one."""
    back = _ambiguous_evening(2026)
    start = datetime.combine(back, datetime.min.time()) + timedelta(hours=18)
    end = datetime.combine(back, datetime.min.time()) + timedelta(hours=23, minutes=30)
    assert int((end - start).total_seconds() // 60) == 330          # over 5 hours, so the old code auto-approved
    record = _punch_record(db, back, start, end, (start, end))
    result = _results(_run(db, [(back, "P")]))
    assert result[back] == ("review", "presence_not_clean")
    db.refresh(record)
    assert record.status == "needs_review"      # never auto-approved


def test_a_listed_p_day_gets_a_decision_form_with_present_absence_and_leave(db):
    """HR must have a decision on a P day the fingerprint does not cover (9 Dec 2026).

    The screen used to draw the decision form only for file codes A, S, U, H and W, so a present day with no punch
    was listed with an empty decision column: the day could never be closed, the month never approved and payroll
    never produced. The form now exists on every listed day and carries a manual-present choice of its own.
    """
    import json as _json
    from types import SimpleNamespace

    from jinja2 import Environment, FileSystemLoader

    source = (Path(__file__).resolve().parents[1] / "app/templates/leave_departments.html").read_text(encoding="utf-8")
    start = source.index('<section class="notice" id="department-file-import">')
    end = source.index("</section>", source.index("receipt.listed")) + len("</section>")
    environment = Environment()
    template = environment.from_string(source[start:end])
    listed = [dict(id=7, employee_id=1, date="2026-10-11", kind="presence_without_punch", code="P",
                   detail="", balance=None)]
    html = template.render(receipt=SimpleNamespace(id=3, days=1, listed=listed),
                           request=SimpleNamespace(query_params={}), csrf_token="t")
    assert 'name="code" value="PRESENT"' in html
    assert 'name="code" value="U"' in html and 'name="code" value="A"' in html
    assert "مفيش بصمة مسجلة يوم" in html and "2026-10-11" in html


def test_hr_can_record_manual_presence_on_a_day_with_no_punch(db):
    from app.models import AuditLog

    _run(db, [(D, "P")])                      # no attendance record at all: listed as presence_without_punch
    row = db.scalar(select(AttendanceDailyRecord))
    assert _json_kind(row) == "presence_without_punch"
    resolve_review_day(db, record_id=row.id, code="PRESENT", actor="hr", reason="الموظف حضر والبصمة مش مقروءة",
                       clock_in=datetime(2026, 11, 10, 9, 0), clock_out=datetime(2026, 11, 10, 17, 0))
    entry = db.scalar(select(LeaveRegisterEntry))
    assert entry.code == ""                   # explicit present, never an absence
    assert entry.notes and entry.notes.startswith("HR manual present:")
    # Present with two times is an approved day, not a closed one: it carries the hours HR asserted (11 Dec 2026).
    assert row.status == "approved"
    assert (row.approved_clock_in, row.approved_clock_out) == (datetime(2026, 11, 10, 9, 0), datetime(2026, 11, 10, 17, 0))
    assert row.worked_minutes == 480
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "department_file_review_resolved"))
    assert audit is not None and audit.new_value == "PRESENT" and audit.actor == "hr"
    assert db.scalar(select(func.count(LeaveRegisterEntry.id)).where(LeaveRegisterEntry.code == "U")) == 0


def test_a_present_decision_without_the_two_times_is_refused(db):
    """A present day is a claim about hours, so it needs the hours; the codes that mean "did not work" do not."""
    _run(db, [(D, "P")])
    row = db.scalar(select(AttendanceDailyRecord))
    with pytest.raises(ValueError, match="clock in and a clock out"):
        resolve_review_day(db, record_id=row.id, code="PRESENT", actor="hr", reason="حضر")
    assert row.status == "needs_review" and db.scalar(select(func.count(LeaveRegisterEntry.id))) == 0


def test_a_day_no_department_file_listed_can_be_resolved(db):
    """The workday with no punch and no department file had no route at all, so the month could never be approved.

    Until 11 Dec 2026 resolve_review_day refused every day that was not on a department file's review list, and the
    attendance screen's own approval needed two times, so an absence had nowhere to go.
    """
    record = AttendanceDailyRecord(employee_id=db.emp_id, work_date=D, status="needs_review")
    db.add(record)
    db.flush()
    resolve_review_day(db, record_id=record.id, code="U", actor="hr", reason="تأكد إن الموظف ما جاش")
    assert record.status == "rejected"
    assert db.scalar(select(LeaveRegisterEntry.code)) == "U"
    assert db.scalar(select(func.count(AttendanceDailyRecord.id)).where(
        AttendanceDailyRecord.status.in_(("needs_review", "ready_for_review")))) == 0


def test_hr_can_choose_absence_explicitly_on_a_day_with_no_punch(db):
    _run(db, [(D, "P")])
    row = db.scalar(select(AttendanceDailyRecord))
    resolve_review_day(db, record_id=row.id, code="U", actor="hr", reason="تأكد إن الموظف ما جاش")
    assert db.scalar(select(LeaveRegisterEntry.code)) == "U"


def _json_kind(record):
    import json as _json
    return _json.loads(record.review_notes)["kind"]


def test_a_day_hr_closed_is_not_counted_as_missing_coverage(db):
    """The coverage number must follow the register and HR's decisions, not only this month's import batches.

    After HR closed eighteen listed days by hand the month screen still said 23 employee-days had no coverage,
    because only attendance rows carrying the month's batch ids were counted (9 Dec 2026).
    """
    from app.attendance_workflow import summarize_attendance_month_coverage
    from app.models import AttendanceMonth

    _run(db, [(D, "P")])                                   # listed: no attendance row for the day at all
    # One day only, so the number under test is this day's and nothing else. The month carries its own import
    # batches, as a real month does: a review-list record from another source is then not counted as that month's row.
    month = AttendanceMonth(period_start=D, period_end=D, status="under_review", created_by="hr",
                            program_import_batch_id=991, fingerprint_import_batch_id=992)
    db.add(month)
    db.flush()
    before = summarize_attendance_month_coverage(db, month)
    assert before["unrepresented_employee_days"] >= 1
    assert any(day["work_date"] == D for day in before["coverage_examples"])
    row = db.scalar(select(AttendanceDailyRecord))
    resolve_review_day(db, record_id=row.id, code="PRESENT", actor="hr", reason="الموظف حضر والبصمة مش مقروءة",
                       clock_in=datetime(2026, 11, 10, 9, 0), clock_out=datetime(2026, 11, 10, 17, 0))
    after = summarize_attendance_month_coverage(db, month)
    assert all(day["work_date"] != D for day in after["coverage_examples"])
    assert after["unrepresented_employee_days"] == before["unrepresented_employee_days"] - 1


def test_a_day_that_already_carries_a_rest_value_reaches_hr_and_takes_the_new_decision(db):
    """The register holds one row per employee-day, so a day that already carries a value must be replaced (11 Dec 2026).

    Insert-only refused every open day that had been written before: measured on df60bbe9, 279 of 279 open days were
    refused, so the month could never be approved. A file value that differs from the register still reaches HR
    instead of overwriting it silently, and HR's decision then replaces the row; the replaced value stays as
    provenance.
    """
    _balance(db, 5)
    db.add(LeaveRegisterEntry(employee_id=db.emp_id, work_date=D, code="W", source="department file",
                              recorded_by="hr", notes="rest day agreed with the department"))
    db.flush()
    result, reason = _results(_run(db, [(D, "A")]))[D]
    assert (result, reason) == ("review", "register_differs")
    row = db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.work_date == D))
    assert row is not None and row.status == "needs_review"
    resolve_review_day(db, record_id=row.id, code="A", actor="hr", reason="القسم رصد إجازة والراحة كانت مسجلة")
    rows = db.scalars(select(LeaveRegisterEntry).where(LeaveRegisterEntry.work_date == D)).all()
    assert len(rows) == 1
    assert (rows[0].code, rows[0].source, rows[0].recorded_by) == ("A", "department file", "hr")
    assert rows[0].notes.startswith("rest day agreed with the department")
    assert "W (department file)" in rows[0].notes
    assert rows[0].revision == 2


def test_a_day_that_already_carries_a_value_takes_hr_present_with_the_two_times(db):
    """The same for HR's own decision on the screen: a present day with two times replaces the value already there."""
    db.add(LeaveRegisterEntry(employee_id=db.emp_id, work_date=D, code="U", source="department file",
                              recorded_by="hr"))
    db.flush()
    _run(db, [(D, "P")])                      # no punch at all: listed as presence_without_punch
    row = db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.work_date == D))
    resolve_review_day(db, record_id=row.id, code="PRESENT", actor="hr", reason="الموظف حضر والبصمة مش مقروءة",
                       clock_in=datetime(2026, 11, 10, 9, 0), clock_out=datetime(2026, 11, 10, 17, 0))
    rows = db.scalars(select(LeaveRegisterEntry).where(LeaveRegisterEntry.work_date == D)).all()
    assert len(rows) == 1
    assert (rows[0].code, rows[0].source) == ("", "department file")
    assert "U (department file)" in (rows[0].notes or "")
    assert row.status == "approved"
    assert (row.approved_clock_in, row.approved_clock_out) == (datetime(2026, 11, 10, 9, 0), datetime(2026, 11, 10, 17, 0))


def test_a_full_month_of_open_days_is_imported_and_approved_with_no_refusal(db):
    """The rest-day defect, measured end to end: a month of open days, a returned file, then the month approval.

    On df60bbe9 every one of these days was refused at import (279 of 279 measured), so nothing was registered and the
    month could never be approved. Now the import closes every day and the month approves on the same handlers the
    routes call (11 Dec 2026).
    """
    from app.attendance_workflow import approve_attendance_month
    from app.models import AttendanceImportBatch, AttendanceMonth

    department = db.scalar(select(Department).where(Department.name == "Kitchen"))
    employees = [db.get(Employee, db.emp_id)]
    for i in range(2, 10):
        extra = Employee(code=f"K{i}", full_name=f"K{i}", department_id=department.id, position="p",
                         hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal(5000),
                         daily_hours=Decimal(8))
        db.add(extra)
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=extra.id, start_date=date(2024, 1, 1)))
        employees.append(extra)
    db.flush()

    start, end = date(2026, 11, 1), date(2026, 11, 30)
    program = AttendanceImportBatch(source_type="program_report", period_start=start, period_end=end,
                                    original_filename="p.xlsx", file_sha256="1" * 64, uploaded_by="hr",
                                    status="parsed", row_count=0, issue_count=0)
    fingerprint = AttendanceImportBatch(source_type="fingerprint", period_start=start, period_end=end,
                                        original_filename="f.xlsx", file_sha256="2" * 64, uploaded_by="hr",
                                        status="parsed", row_count=0, issue_count=0)
    db.add_all([program, fingerprint])
    db.flush()
    month = AttendanceMonth(period_start=start, period_end=end, program_import_batch_id=program.id,
                            fingerprint_import_batch_id=fingerprint.id, status="under_review", created_by="hr")
    db.add(month)
    db.flush()

    days, open_days = [], 0
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)

        def at(hour, day=day):
            return datetime(day.year, day.month, day.day, hour)

        for employee in employees:
            db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=employee.id, work_date=day,
                                         status="needs_review", scheduled_start_at=at(8), scheduled_end_at=at(16),
                                         first_clock_in=at(8), last_clock_out=at(16),
                                         program_import_batch_id=program.id,
                                         fingerprint_import_batch_id=fingerprint.id))
            days.append(day)
            open_days += 1
    db.flush()
    assert open_days == 270

    export = DepartmentWorkbookExport(id="e-month", actor_id=1,
                                      manifest_json=json.dumps({"manifest": {"month_start": start.isoformat(),
                                                                             "department": department.name}}),
                                      manifest_sha256="0" * 64, source_digest="0" * 64,
                                      created_at=datetime.now(UTC))
    db.add(export)
    db.flush()
    preparation = DepartmentWorkbookPreparation(export_id=export.id, return_sha256=f"{9:064d}", actor_id=1,
                                                evidence_json=json.dumps([
                                                    {"employee_id": e.id, "date": d.isoformat(), "code": "P",
                                                     "raw_value": "P", "sheet": "Entry", "cell": "C5"}
                                                    for d in days for e in employees]),
                                                created_at=datetime.now(UTC))
    db.add(preparation)
    db.flush()
    db.add(AuditLog(actor="hr", action="department_file_imported", entity_type="department_workbook_preparation",
                    entity_id=str(preparation.id), new_value="imported", reason="imported"))
    db.flush()

    result = auto_handle_returned_file(db, preparation=preparation, actor="hr")
    assert result.count("refused") == 0
    assert result.count("auto") == open_days
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == open_days
    assert db.scalar(select(func.count(AttendanceDailyRecord.id)).where(
        AttendanceDailyRecord.status == "needs_review")) == 0

    approved = approve_attendance_month(db, month_id=month.id, actor="hr",
                                        reason="كل أيام الشهر اتراجعت وملف القسم مطابق", coverage_confirmed=True)
    assert approved.status == "approved"


def test_work_on_a_rest_day_records_the_decision_and_computes_no_money(db):
    """A day the schedule called rest that carries punches needs a decision that closes it (Main, 11 Dec 2026).

    The item could sit in review forever, which blocked the month. Each of the three decisions is recorded in the audit
    line and in the notes, the row closes, and nothing is written to the register: the substitute for work on a rest
    day is a number for Mo, so the app must not invent one.
    """
    from app.department_file_auto import REST_DAY_DECISIONS

    for index, (code, meaning) in enumerate(sorted(REST_DAY_DECISIONS.items())):
        day = D + timedelta(days=index)
        # The row carries the payload this app writes: the schedule called the day a rest day and the fingerprint has
        # punches. Notes it cannot read are no longer accepted as a rest day (Main, 11 Dec 2026).
        record = _record(db, day, first=(8, 0), last=(16, 0), notes=json.dumps({
            'source': 'department_mismatch_review', 'code': 'W',
            'issues': [{'code': 'schedule_off_or_leave_but_punched',
                        'difference': {'schedule': 'W', 'fingerprint': '08:00-16:00'}}]}))
        record.schedule_source = "schedule_off_conflict"
        db.flush()
        resolve_review_day(db, record_id=record.id, code=code, actor="hr",
                           reason=f"الموظف بصم يوم راحته والقرار: {meaning}")
        assert record.status == "rejected"
        assert f"work on a rest day, {code}" in record.review_notes
        audit = db.scalar(select(AuditLog).where(AuditLog.entity_id == str(record.id),
                                                 AuditLog.action == "department_file_review_resolved"))
        assert audit is not None and audit.new_value == code and audit.actor == "hr"
    # No register entry and no leave record: the decision closes the day, it does not price it.
    assert db.scalar(select(func.count(LeaveRegisterEntry.id))) == 0
    assert db.scalar(select(func.count(LeaveRecord.id))) == 0


# The rest-day decisions belong to a rest day and never to a leave day (Main, 11 Dec 2026). The rule reads the two
# sources separately: the schedule says rest, the department file says which leave. Reading them as one list of values
# offered the three decisions on a day with a W on the schedule and an A in the department file.
REST_DAY_CASES = [
    # (payload, official_holiday, expected, why)
    ({'code': 'A', 'issues': [{'code': 'schedule_off_or_leave_but_punched',
                               'difference': {'schedule': 'W', 'fingerprint': '08:02-16:05'}}]}, False, False,
     'the schedule calls the day a rest day but the department file says A: a leave day, not a rest day'),
    ({'code': 'S', 'issues': [{'code': 'schedule_off_or_leave_but_punched',
                               'difference': {'schedule': 'OFF', 'fingerprint': '08:02-16:05'}}]}, False, False,
     'schedule OFF against department S is still a leave day'),
    ({'code': 'A'}, True, False, 'a recorded official holiday does not turn a department-file leave into a rest day'),
    ({'code': 'H', 'issues': []}, False, False, 'the department file alone names a leave'),
    ({'code': 'W'}, False, True, 'the department file W is the weekly rest itself'),
    ({'code': 'W', 'issues': [{'code': 'schedule_off_or_leave_but_punched',
                               'difference': {'schedule': 'W'}}]}, False, True, 'both sources call it a rest day'),
    ({'code': 'P', 'issues': [{'code': 'shift_start_outside_window',
                               'difference': {'schedule': '09:00', 'fingerprint': '11:59'}}]}, False, False,
     'the schedule has a shift and the department file says present: a work day'),
    ({'code': None, 'issues': [{'code': 'official_holiday_but_punched',
                                'difference': {'fingerprint': '08:02-16:05'}}]}, False, True,
     'a punch on a recorded official holiday is a rest-day item'),
    ({}, False, False, 'notes this app did not write cannot make the day a rest day: the row stays open and the screen '
                       'asks for the missing source'),
    ({'code': 'A'}, True, False, 'the holiday flag and the leave code together are still a leave day'),
]


@pytest.mark.parametrize("payload,official_holiday,expected,why", REST_DAY_CASES)
def test_the_rest_day_decisions_never_apply_to_a_leave_day(payload, official_holiday, expected, why):
    from app.department_mismatch_review import rest_day_decisions_apply

    assert rest_day_decisions_apply(payload=payload, official_holiday=official_holiday) is expected, why
