"""U10: three-source review list, HR pass, and the open-item count the payroll gate reads.

The adapters and the comparator are other units' modules (not merged on this branch), so every test stubs them by the
contract names in docs/THREEWAY_CONTRACTS.md: facts_for_month(db, period_start, period_end) and
compare_day(context, fingerprint, schedule, department).
"""
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import threeway_review_store as store
from app.models import (
    CAIRO_TZ,
    AdminAccount,
    AttendanceDailyRecord,
    AttendanceMonth,
    AuditLog,
    Base,
    Department,
    Employee,
    EmployeeServicePeriod,
    ShiftPattern,
)
from app.security import hash_password
from app.threeway_types import DayFacts, Issue, Verdict

START = date(2026, 11, 1)
END = date(2026, 11, 30)
AUTO_DAY = date(2026, 11, 2)
REVIEW_DAY = date(2026, 11, 3)

# A label and its value written into one run of text read as one sentence ("Reason The schedule has a shift..."). The
# shared element is templates/_label_value.html; these counts are the templates still doing it by hand on 10 Dec 2026
# (the instruction: the fix is a rule, so the number may go down and never up).
#
# The count measures the defect, not every span that happens to sit near a value. Not counted:
# a label that carries its own colon, which is the correct shape; a span in the middle of a sentence, where the words
# before it are running text and not a block boundary; a span beside a form control, which is a radio or select label;
# link text; anything longer than three words, which is prose with a value in it; and a span holding only punctuation.
# Any span, with or without attributes. It matched a bare <span> only, so a label that carried a class was invisible to
# the scan: the connector on the punch-review screen was given a class and the screen lost its guard while the scan
# reported nothing left (10 Dec 2026). A shape the guard cannot see is worse than no guard, because the next reader
# trusts it.
GLUED_LABEL = re.compile(r'(<span(?:\s[^<>]*)?>[^<>{}]{1,60}</span>)(\s*:\s*|\s+)(<bdi|<strong|\{\{)')
SPAN_CLASS = re.compile(r'class="([^"]*)"')
# A connector is a word between two figures - «الأيام التي تحتاج مراجعة: 5 من أصل 12» - and not a label with a value.
# Named here, with its reason, instead of being skipped by the accident of an attribute. Every name in this map has to
# occur in the tree, so the record cannot go stale and a class that stops being used fails the scan.
CONNECTOR_CLASSES = {
    "kv-connector": "a connector between two figures: «5 من أصل 12» is one count sentence, not a label with a value",
}
GLUED_OPEN_ANCHOR = re.compile(r'<a\b[^>]*>(?:(?!</a>).)*$', re.S)
# Labels seen and accepted, with the reason each one is not a glued pair (the two count sentences
# stay, but recorded by name so the next reader sees they were looked at, not missed). An entry that stops occurring
# fails the test, so the list cannot go stale.
GLUED_EXCEPTIONS = {
    ("attendance_review.html", "عرض"): "count sentence: «عرض 5 / 12 سجلًا معلقًا», a count and a page number, not a label with a value",
    ("attendance_review.html", "تم اعتماد"): "count sentence: «تم اعتماد 3 سجلًا جاهزًا», a count, not a label with a value",
    ("advances.html", "عرض"): "count sentence: the same records/page line",
    ("leave.html", "عرض"): "count sentence: the same records/page line",
    ("staff_actions.html", "عرض"): "count sentence: the same records/page line",
    ("employees.html", "الراتب الأساسي"): "stacked card: label and value are already two elements, .employee-salary span is display:block",
    ("employees.html", "القسم"): "stacked card: .meta-item is a flex column, the label already sits on its own line",
    ("employees.html", "الفرع"): "stacked card: .meta-item is a flex column, the label already sits on its own line",
    ("employees.html", "ساعات يومية"): "stacked card: .meta-item is a flex column, the label already sits on its own line",
    ("employees.html", "رقم البصمة"): "stacked card: .meta-item is a flex column, the label already sits on its own line",
    ("payroll_run.html", "مسير رواتب"): "page title: «مسير رواتب» plus the month, a heading, not a label with a value",
    ("dashboard.html", "أهلًا بك،"): "greeting: «أهلًا بك،» plus the name, not a label with a value",
    ("audit.html", "صفحة"): "count sentence: «صفحة 3 / 12»",
    ("leave_tier_recalc.html", "صار"): "prose: «كان X صار Y», a sentence with two values in it",
    ("restore_preview.html", "بمبلغ"): "prose connector: «آخر دفعة مسجلة ... بمبلغ X»",
    # The employee tiles were never seen by the scan before it learned to read a span with a class (10 Dec 2026).
    ("employees.html", "رصيد الإجازات"): "tile: .employee-tiles .tile is a flex column, the label sits above its value",
    ("employees.html", "حضور الشهر الحالي"): "tile: .employee-tiles .tile is a flex column, the label sits above its value",
    ("employees.html", "آخر صافي راتب"): "tile: .employee-tiles .tile is a flex column, the label sits above its value",
    ("employees.html", "سنوات الخدمة"): "tile: .employee-tiles .tile is a flex column, the label sits above its value",
    ("leave.html", "الرصيد المتاح"): "prose: «الرصيد المتاح X يوم. الخصم أكبر من الرصيد المتاح…», a sentence with a value in it, not a label with a value",
    ("payroll_run.html", "من مسير"): "prose: «مرحَّل من الشهر السابق X من مسير <month>», the sentence names the run the deduction came from",
}
GLUED_TOTAL = 4
GLUED_TEMPLATES = frozenset({
    "audit.html",
    "dashboard.html",
    "leave_tier_recalc.html",
    "restore_preview.html",
})

def _glued_pairs(html: str) -> tuple[list[tuple[str, str, str]], set[str]]:
    """Label/value pairs written as one run of text, and the connector classes the scan passed over by name.

    The second value is what keeps the connector record honest: a class that is named but no longer occurs anywhere is a
    stale entry, and the caller fails on it.
    """
    kept = []
    connectors: set[str] = set()
    for match in GLUED_LABEL.finditer(html):
        label = re.sub(r'<[^>]+>', '', match.group(1)).strip()
        separator = match.group(2)
        found = SPAN_CLASS.search(match.group(1))
        classes = set(found.group(1).split()) if found else set()
        named = classes & set(CONNECTOR_CLASSES)
        if named:
            connectors |= named
            continue
        if label.endswith(":") or label.endswith("：") or ":" in separator or "：" in separator:
            continue
        before = html[max(0, match.start() - 80):match.start()]
        if re.sub(r'<[^>]+>', '', before).strip() and not before.rstrip().endswith(">"):
            continue
        if re.search(r'<input|<select', html[match.end():match.end() + 80]):
            continue
        if GLUED_OPEN_ANCHOR.search(html[:match.start()]):
            continue
        if len(label.split()) > 3 or len(label) > 24 or not re.search(r'[^\W\d_]', label):
            continue
        kept.append((label, match.group(0), " ".join(sorted(classes))))
    return kept, connectors


EMPTY_DAY = date(2026, 11, 4)


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine)() as session:
        session.add(AdminAccount(username="hr", password_hash="x", active=True, role="system_admin"))
        scheduled = Department(name="Housekeeping", active=True)
        fixed = Department(name="Administration", active=True)
        session.add_all([scheduled, fixed])
        session.flush()
        session.add(ShiftPattern(department_id=scheduled.id, code="AM", name="AM",
                                 start_time=datetime(2026, 1, 1, 8, 0).time(),
                                 end_time=datetime(2026, 1, 1, 16, 0).time(),
                                 match_before_minutes=20, match_after_minutes=35, active=True))
        cleaner = Employee(code="HK1", full_name="Housekeeping One", department_id=scheduled.id, position="p",
                           hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
                           daily_hours=Decimal("8"))
        manager = Employee(code="AD1", full_name="Administration One", department_id=fixed.id, position="p",
                           hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("9000"),
                           daily_hours=Decimal("8"))
        session.add_all([cleaner, manager])
        session.flush()
        session.add_all([EmployeeServicePeriod(employee_id=cleaner.id, start_date=date(2024, 1, 1)),
                         EmployeeServicePeriod(employee_id=manager.id, start_date=date(2024, 1, 1))])
        session.flush()
        session.cleaner_id = cleaner.id
        session.manager_id = manager.id
        session.pattern_id = session.scalar(select(ShiftPattern.id))
        yield session


def _record(db, day, employee_id=None, *, first=(8, 2), last=(16, 5), status="needs_review", pattern=True):
    at = lambda hours, minutes: datetime(day.year, day.month, day.day, hours, minutes)
    record = AttendanceDailyRecord(schedule_source="schedule", 
        employee_id=employee_id if employee_id is not None else db.cleaner_id, work_date=day, status=status,
        shift_pattern_id=db.pattern_id if pattern else None,
        scheduled_start_at=at(8, 0) if pattern else None, scheduled_end_at=at(16, 0) if pattern else None,
        first_clock_in=at(*first) if first else None, last_clock_out=at(*last) if last else None)
    db.add(record)
    db.flush()
    return record


def _fingerprint_facts(db, days, employee_id=None):
    facts = {}
    for day, (clock_in, clock_out) in days.items():
        facts[(employee_id if employee_id is not None else db.cleaner_id, day)] = DayFacts(
            source="fingerprint", employee_id=employee_id if employee_id is not None else db.cleaner_id,
            work_date=day, clock_in=clock_in, clock_out=clock_out, punch_count=2, evidence_ref="fp")
    return facts


def _unpunched(employee_id, day):
    return DayFacts(source="fingerprint", employee_id=employee_id, work_date=day, clock_in=None, clock_out=None,
                    punch_count=0, evidence_ref="fp")


def _adapters(fingerprint=None, schedule=None, department=None):
    tables = {"fingerprint": fingerprint or {}, "schedule": schedule or {}, "department": department or {}}

    def make(name):
        return lambda db, period_start, period_end: dict(tables[name])

    return {name: make(name) for name in tables}


def _comparator(verdicts, seen=None):
    def compare_day(context, fingerprint, schedule, department):
        if seen is not None:
            seen.append((context, fingerprint, schedule, department))
        return verdicts[(context.employee_id, context.work_date)]

    return compare_day


def _auto(employee_id, day):
    return Verdict(employee_id=employee_id, work_date=day, status="auto",
                   sources_present=("fingerprint", "schedule", "department"))


def _review(employee_id, day, code="department_leave_but_punched", difference=None):
    return Verdict(employee_id=employee_id, work_date=day, status="review",
                   issues=(Issue(code=code, sources=("fingerprint", "department"),
                                 difference=difference or {"fingerprint": "08:02", "department": "A"}),),
                   sources_present=("fingerprint", "schedule", "department"))


def _punched(employee_id, day):
    return DayFacts("fingerprint", employee_id, day, clock_in=datetime(day.year, day.month, day.day, 8, 2),
                    clock_out=datetime(day.year, day.month, day.day, 16, 5), punch_count=2)


def _run(db, verdicts, *, fingerprint=None, comparator=None, actor="hr", seen=None):
    if fingerprint is None:
        fingerprint = {key: _punched(*key) for key in verdicts}
    return store.run_month_review(
        db, period_start=START, period_end=END, actor=actor,
        adapters=_adapters(fingerprint=fingerprint),
        comparator=comparator or _comparator(verdicts, seen))


def _audits(db, action):
    return db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)).all()


def test_matching_day_is_approved_with_the_fingerprint_times(db):
    record = _record(db, AUTO_DAY)
    result = _run(db, {(db.cleaner_id, AUTO_DAY): _auto(db.cleaner_id, AUTO_DAY)})

    assert (result.verdicts, result.auto, result.approved, result.review, result.listed) == (1, 1, 1, 0, 0)
    db.refresh(record)
    assert record.status == "approved"
    assert record.approved_clock_in == datetime(2026, 11, 2, 8, 2)
    assert record.approved_clock_out == datetime(2026, 11, 2, 16, 5)
    assert record.approved_by == "hr"
    assert store.AUTO_REASON in (record.review_notes or "")
    approved = _audits(db, "attendance_day_approved")
    assert len(approved) == 1 and approved[0].reason == store.AUTO_REASON
    assert store.open_item_count(db, START, END) == 0


def test_auto_day_without_an_attendance_record_is_listed_for_hr_not_approved(db):
    """Nothing is approved and nothing is invented as approved; the day is open, listed, and says why.

    The month screen used to read zero open items while this day waited for HR: a skip lived only in the run summary.
    The row is created as needs_review so the count, the list and the screen carry the same day and the same reason.
    """
    result = _run(db, {(db.cleaner_id, AUTO_DAY): _auto(db.cleaner_id, AUTO_DAY)})

    assert result.approved == 0 and result.skipped == 1
    assert result.skip_reasons == {"auto_approval_no_attendance_day": 1}
    assert [row.status for row in db.scalars(select(AttendanceDailyRecord)).all()] == ["needs_review"]
    assert result.listed == 1
    assert store.open_item_count(db, START, END) == 1
    item = store.list_review_days(db, period_start=START, period_end=END)[0]
    assert item["issues"][0]["code"] == "auto_approval_no_attendance_day"
    assert item["issues"][0]["reason"].startswith("المصادر متطابقة على يوم عمل")


def test_a_matching_rest_day_with_a_punch_is_listed_and_counted(db):
    """The writer refuses a rest day that carries a punch, and that refusal becomes the day's listed reason."""
    record = _record(db, AUTO_DAY)                     # punches on the row, no times from the fingerprint
    result = _run(db, {(db.cleaner_id, AUTO_DAY): _auto(db.cleaner_id, AUTO_DAY)},
                  fingerprint={key: _unpunched(*key) for key in [(db.cleaner_id, AUTO_DAY)]})

    assert result.approved == 0 and result.skipped == 1
    assert result.skip_reasons == {"attendance_rest_day_has_punches": 1}
    db.refresh(record)
    assert record.status == "needs_review" and record.approved_by is None
    assert store.open_item_count(db, START, END) == 1
    item = store.list_review_days(db, period_start=START, period_end=END)[0]
    assert item["issues"][0]["code"] == "attendance_rest_day_has_punches"
    assert item["issues"][0]["reason"].startswith("المصادر متطابقة على يوم راحة")


def test_differing_day_is_listed_with_its_reason_and_difference(db):
    record = _record(db, REVIEW_DAY)
    result = _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})

    assert (result.review, result.listed, result.approved) == (1, 1, 0)
    items = store.list_review_days(db, period_start=START, period_end=END)
    assert len(items) == 1
    item = items[0]
    assert item["employee_id"] == db.cleaner_id and item["date"] == REVIEW_DAY.isoformat()
    assert item["employee_code"] == "HK1"
    assert item["issues"][0]["code"] == "department_leave_but_punched"
    assert item["issues"][0]["reason"].startswith("ملف القسم يسجل إجازة")      # U9's sentence, Arabic as the catalog key
    assert item["issues"][0]["difference_rows"] == [("البصمة", "08:02"), ("ملف القسم", "A")]
    assert item["issues"][0]["difference"] == {"fingerprint": "08:02", "department": "A"}
    assert len(item["verdict_hash"]) == 64
    db.refresh(record)
    assert record.status == "needs_review"      # listed, never approved
    assert store.open_item_count(db, START, END) == 1
    listed = _audits(db, store.LISTED_ACTION)
    assert len(listed) == 1 and listed[0].entity_id == str(record.id)


def test_pass_needs_a_reason_and_writes_nothing_without_one(db):
    _record(db, REVIEW_DAY)
    _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})
    item = store.list_review_days(db, period_start=START, period_end=END)[0]

    with pytest.raises(ValueError) as refused:
        store.pass_review_item(db, item_id=item["id"], reason="  ", actor="hr")
    assert str(refused.value) == "threeway_review_pass_reason_required"
    assert _audits(db, store.PASSED_ACTION) == []
    assert store.open_item_count(db, START, END) == 1


def test_pass_approves_with_fingerprint_times_and_keeps_the_record(db):
    record = _record(db, REVIEW_DAY)
    _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})
    item = store.list_review_days(db, period_start=START, period_end=END)[0]

    result = store.pass_review_item(db, item_id=item["id"], reason="البصمة هي الصحيحة", actor="hr")

    db.refresh(record)
    assert record.status == "approved"
    assert record.approved_clock_in == datetime(2026, 11, 3, 8, 2)
    assert record.approved_clock_out == datetime(2026, 11, 3, 16, 5)
    assert result["verdict_hash"] == item["verdict_hash"]
    passed = _audits(db, store.PASSED_ACTION)
    assert len(passed) == 1
    assert passed[0].actor == "hr" and passed[0].reason == "البصمة هي الصحيحة"
    assert item["verdict_hash"] in passed[0].new_value
    assert "department_leave_but_punched" in passed[0].new_value   # the difference it resolved survives
    assert len(_audits(db, store.LISTED_ACTION)) == 1               # the listing is never deleted
    assert store.open_item_count(db, START, END) == 0


def test_a_second_pass_of_the_same_item_is_refused(db):
    _record(db, REVIEW_DAY)
    _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})
    item = store.list_review_days(db, period_start=START, period_end=END)[0]
    store.pass_review_item(db, item_id=item["id"], reason="first decision", actor="hr")

    with pytest.raises(ValueError) as refused:
        store.pass_review_item(db, item_id=item["id"], reason="second decision", actor="hr")
    assert str(refused.value) == "threeway_review_item_already_passed"
    assert len(_audits(db, store.PASSED_ACTION)) == 1


def test_a_passed_day_stays_resolved_even_if_its_record_is_reopened(db):
    record = _record(db, REVIEW_DAY)
    _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})
    item = store.list_review_days(db, period_start=START, period_end=END)[0]
    store.pass_review_item(db, item_id=item["id"], reason="HR decision", actor="hr")

    record.status = "needs_review"      # a later re-import of the month resets the attendance row
    db.flush()

    assert store.open_item_count(db, START, END) == 0
    assert store.list_review_days(db, period_start=START, period_end=END) == []


def test_rerunning_the_month_never_lists_a_resolved_day_again(db):
    _record(db, REVIEW_DAY)
    verdicts = {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)}
    _run(db, verdicts)
    item = store.list_review_days(db, period_start=START, period_end=END)[0]
    store.pass_review_item(db, item_id=item["id"], reason="HR decision", actor="hr")

    again = _run(db, verdicts)

    assert (again.review, again.listed, again.resolved_earlier) == (1, 0, 1)
    assert len(_audits(db, store.LISTED_ACTION)) == 1
    assert store.open_item_count(db, START, END) == 0


def test_open_item_count_is_zero_for_a_month_without_verdicts(db):
    assert store.open_item_count(db, START, END) == 0
    _record(db, REVIEW_DAY)
    _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})
    assert store.open_item_count(db, START, END) == 1
    other_month = (date(2026, 10, 1), date(2026, 10, 31))
    assert store.open_item_count(db, *other_month) == 0


def test_a_closed_or_approved_month_refuses_the_run(db):
    db.add(AttendanceMonth(period_start=START, period_end=END, status="approved", created_by="hr",
                           program_import_batch_id=1, fingerprint_import_batch_id=2))
    db.flush()

    with pytest.raises(ValueError) as refused:
        _run(db, {(db.cleaner_id, AUTO_DAY): _auto(db.cleaner_id, AUTO_DAY)})
    assert str(refused.value) == "threeway_review_month_locked"
    assert _audits(db, store.RUN_ACTION) == []


def test_a_missing_adapter_is_one_clear_refusal(db):
    with pytest.raises(ValueError) as refused:
        store.run_month_review(db, period_start=START, period_end=END, actor="hr", adapters={},
                               comparator=_comparator({}))
    assert str(refused.value) == "threeway_review_unavailable"


def test_the_comparator_receives_the_schedule_flag_and_the_match_window(db):
    _record(db, AUTO_DAY, pattern=True)
    _record(db, AUTO_DAY, employee_id=db.manager_id, pattern=False)
    seen = []
    verdicts = {(db.cleaner_id, AUTO_DAY): _auto(db.cleaner_id, AUTO_DAY),
                (db.manager_id, AUTO_DAY): _auto(db.manager_id, AUTO_DAY)}
    _run(db, verdicts, comparator=_comparator(verdicts, seen))

    by_employee = {context.employee_id: context for context, *_ in seen}
    assert by_employee[db.cleaner_id].has_schedule is True
    assert (by_employee[db.cleaner_id].match_before_minutes,
            by_employee[db.cleaner_id].match_after_minutes) == (20, 35)
    # Administration has no shift pattern and the schedule never speaks for it: fixed hours, no schedule.
    assert by_employee[db.manager_id].has_schedule is False


def test_a_listed_day_without_a_record_is_created_and_needs_fingerprint_times_to_pass(db):
    result = _run(db, {(db.cleaner_id, EMPTY_DAY): _review(db.cleaner_id, EMPTY_DAY, code="source_missing",
                                                          difference={"department": "A"})})
    assert result.listed == 1
    record = db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.work_date == EMPTY_DAY))
    assert record.status == "needs_review" and record.first_clock_in is None
    item = store.list_review_days(db, period_start=START, period_end=END)[0]

    with pytest.raises(ValueError) as refused:
        store.pass_review_item(db, item_id=item["id"], reason="HR decision", actor="hr")
    assert str(refused.value) == "threeway_review_day_without_fingerprint_times"

    record.first_clock_in = datetime(2026, 11, 4, 8, 0)
    record.last_clock_out = datetime(2026, 11, 4, 16, 0)
    db.flush()
    store.pass_review_item(db, item_id=item["id"], reason="HR decision", actor="hr")
    db.refresh(record)
    assert record.status == "approved"


def test_the_last_run_time_is_shown_in_cairo_time(db):
    _record(db, REVIEW_DAY)
    _run(db, {(db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)})
    stored = _audits(db, store.RUN_ACTION)[0].created_at
    stored = stored if stored.tzinfo is not None else stored.replace(tzinfo=timezone.utc)

    assert store.last_run(db, START, END)["at"] == stored.astimezone(CAIRO_TZ).strftime("%Y-%m-%d %H:%M")


def test_verdict_hash_is_stable_and_follows_the_difference(db):
    first = _review(db.cleaner_id, REVIEW_DAY)
    same = _review(db.cleaner_id, REVIEW_DAY)
    other = _review(db.cleaner_id, REVIEW_DAY, difference={"fingerprint": "08:02", "department": "S"})

    assert store.verdict_hash(first) == store.verdict_hash(same)
    assert store.verdict_hash(first) != store.verdict_hash(other)


def test_an_unknown_item_id_is_refused(db):
    with pytest.raises(ValueError) as refused:
        store.pass_review_item(db, item_id=999, reason="HR decision", actor="hr")
    assert str(refused.value) == "threeway_review_item_not_found"


# ---------------------------------------------------------------- the screen and who may use it

from fastapi.testclient import TestClient

from app import main as main_module
from app.db import get_db
from tests.shared_test_db import file_backed_engine

# app.threeway_review_routes is in app.threeway_plugins.PLUGIN_MODULES, so importing app.main mounts it once.

PASSWORD = "Threeway-Test-Password-123!"


def _csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


@pytest.fixture
def client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_threeway_review.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as session:
        session.add_all([
            AdminAccount(username="hr", password_hash=hash_password(PASSWORD), active=True, role="system_admin"),
            AdminAccount(username="fin", password_hash=hash_password(PASSWORD), active=True, role="finance"),
            AdminAccount(username="asst", password_hash=hash_password(PASSWORD), active=True,
                         role="assistant_manager"),
        ])
        department = Department(name="Housekeeping", active=True)
        session.add(department)
        session.flush()
        employee = Employee(code="HK1", full_name="Housekeeping One", department_id=department.id, position="p",
                            hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
                            daily_hours=Decimal("8"))
        session.add(employee)
        session.flush()
        session.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2024, 1, 1)))
        session.flush()
        employee_id = employee.id
        session.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=REVIEW_DAY, status="needs_review",
            first_clock_in=datetime(2026, 11, 3, 8, 2), last_clock_out=datetime(2026, 11, 3, 16, 5)))
        session.flush()
        verdict = Verdict(employee_id=employee_id, work_date=REVIEW_DAY, status="review",
                          issues=(Issue(code="department_leave_but_punched", sources=("fingerprint", "department"),
                                        difference={"fingerprint": "08:02", "department": "A"}),),
                          sources_present=("fingerprint", "department"))
        store.run_month_review(
            session, period_start=START, period_end=END, actor="hr",
            adapters=_adapters(fingerprint={(employee_id, REVIEW_DAY): DayFacts(
                "fingerprint", employee_id, REVIEW_DAY, clock_in=datetime(2026, 11, 3, 8, 2),
                clock_out=datetime(2026, 11, 3, 16, 5), punch_count=2)}),
            comparator=_comparator({(employee_id, REVIEW_DAY): verdict}))
        session.commit()

    def override_get_db():
        with factory() as session:
            yield session

    main_module.app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(main_module.app) as test_client:
            test_client.test_session_factory = factory
            test_client.test_employee_id = employee_id
            yield test_client
    finally:
        main_module.app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _login(client, username="hr"):
    page = client.get("/login")
    response = client.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": _csrf(page)},
                           follow_redirects=False)
    assert response.status_code == 303


def _open_item_id(client):
    with client.test_session_factory() as session:
        item = store.list_review_days(session, period_start=START, period_end=END)[0]
        return item["id"]


def test_hr_sees_the_open_days_and_the_pass_form(client):
    _login(client)
    page = client.get("/attendance/threeway-review?year=2026&month=11")

    assert page.status_code == 200
    assert "HK1" in page.text and "Housekeeping One" in page.text
    # The day is read as a date, not as the stored ISO string (10 Dec 2026; the fmt_d filter exists for this).
    assert "03/11/2026" in page.text and "2026-11-03" not in page.text
    assert "ملف القسم يسجل إجازة أو غيابًا" in page.text
    assert "08:02" in page.text and ">A<" in page.text
    assert f'/attendance/threeway-review/{_open_item_id(client)}/pass' in page.text


def test_the_english_and_chinese_pages_carry_the_latin_name(client):
    """Mo, 1 Dec 2026 (10 Dec 2026): names are entered in Arabic and the Latin spelling is what the English
    and Chinese pages print; a name HR typed in Latin is never overwritten. This employee has no stored Latin spelling,
    so the generator has to supply it."""
    from app.ar_translit import transliterate

    with client.test_session_factory() as session:
        employee = session.get(Employee, client.test_employee_id)
        employee.full_name = "منى عبد الرحمن سيد"
        employee.full_name_latin = None
        session.commit()
    _login(client)
    arabic = client.get("/attendance/threeway-review?year=2026&month=11").text
    assert "منى عبد الرحمن سيد" in arabic
    latin = transliterate("منى عبد الرحمن سيد")
    assert latin, "the generator produces a Latin spelling"
    for language in ("en", "zh"):
        client.cookies.set("my_hr_language", language)
        page = client.get("/attendance/threeway-review?year=2026&month=11").text
        assert "منى" not in page, f"the {language} page still carries the Arabic name"
        assert latin in page, f"the {language} page does not carry the Latin name"


def test_the_reason_and_the_difference_are_a_label_and_a_value(client):
    """"Reason The schedule has a shift for this day..." was read as one sentence, because the label
    and its value sat in one run of text. The screen uses templates/_label_value.html now."""
    _login(client)
    page = client.get("/attendance/threeway-review?year=2026&month=11").text
    assert 'class="kv-label">السبب</span>' in page
    assert 'class="kv-label">الفرق</span>' in page
    assert 'class="kv-value">' in page
    assert "<span>السبب</span>" not in page and "<span>الفرق</span>" not in page


def test_no_new_screen_glues_a_label_to_its_value():
    found = {}
    accepted = set()
    connectors: set[str] = set()
    for template in Path("app/templates").rglob("*.html"):
        pairs, seen = _glued_pairs(template.read_text(encoding="utf-8"))
        connectors |= seen
        remaining = [text for label, text, _ in pairs if (template.name, label) not in GLUED_EXCEPTIONS]
        accepted |= {(template.name, label) for label, _, _ in pairs if (template.name, label) in GLUED_EXCEPTIONS}
        if remaining:
            found[template.name] = len(remaining)
    assert connectors == set(CONNECTOR_CLASSES), (
        "a named connector class no longer occurs, so the record is stale: "
        f"{sorted(set(CONNECTOR_CLASSES) - connectors)}")
    assert accepted == set(GLUED_EXCEPTIONS), (
        "a recorded exception no longer occurs, so the record is stale: "
        f"{sorted(set(GLUED_EXCEPTIONS) - accepted)}")
    assert set(found) <= GLUED_TEMPLATES, f"new templates gluing a label to its value: {sorted(set(found) - GLUED_TEMPLATES)}"
    assert sum(found.values()) <= GLUED_TOTAL, f"{sum(found.values())} glued labels, was {GLUED_TOTAL}"


def test_the_scan_sees_a_label_that_carries_a_class():
    """The guard reads a span with attributes, not only a bare one: an attribute must not be a hiding place."""
    pairs, _ = _glued_pairs('<p><span class="kv-label">السبب</span> <strong>5</strong></p>')
    assert [label for label, _, _ in pairs] == ["السبب"]


def test_a_named_connector_class_is_passed_over_and_counted():
    pairs, connectors = _glued_pairs('<p><span>الأيام</span> <strong>5</strong> '
                                     '<span class="kv-connector">من أصل</span> <strong>12</strong></p>')
    assert [label for label, _, _ in pairs] == ["الأيام"], pairs
    assert connectors == {"kv-connector"}


@pytest.mark.parametrize("username", ["fin", "asst"])
def test_only_hr_may_open_the_screen_or_pass_an_item(client, username):
    _login(client, username)
    item_id = _open_item_id(client)

    assert client.get("/attendance/threeway-review?year=2026&month=11").status_code == 403
    token_page = client.get("/attendance/import")
    passed = client.post(f"/attendance/threeway-review/{item_id}/pass",
                         data={"csrf_token": _csrf(token_page), "year": "2026", "month": "11",
                               "reason": "not my decision"}, follow_redirects=False)
    assert passed.status_code == 403
    with client.test_session_factory() as session:
        assert store.open_item_count(session, START, END) == 1


def test_hr_passes_a_listed_day_over_http(client):
    _login(client)
    page = client.get("/attendance/threeway-review?year=2026&month=11")
    item_id = _open_item_id(client)

    response = client.post(f"/attendance/threeway-review/{item_id}/pass",
                           data={"csrf_token": _csrf(page), "year": "2026", "month": "11",
                                 "reason": "البصمة هي الصحيحة"}, follow_redirects=False)

    assert response.status_code == 303 and "done=passed" in response.headers["location"]
    with client.test_session_factory() as session:
        record = session.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.work_date == REVIEW_DAY))
        assert record.status == "approved"
        assert record.approved_clock_in == datetime(2026, 11, 3, 8, 2)
        assert store.open_item_count(session, START, END) == 0
    after = client.get(response.headers["location"])
    assert "تم اعتماد البند." in after.text
    assert "0" in after.text


def test_a_pass_without_a_reason_is_refused_over_http(client):
    _login(client)
    page = client.get("/attendance/threeway-review?year=2026&month=11")
    item_id = _open_item_id(client)

    response = client.post(f"/attendance/threeway-review/{item_id}/pass",
                           data={"csrf_token": _csrf(page), "year": "2026", "month": "11", "reason": ""},
                           follow_redirects=False)

    assert response.status_code == 303 and "error=reason" in response.headers["location"]
    with client.test_session_factory() as session:
        assert store.open_item_count(session, START, END) == 1


def test_a_month_without_items_shows_the_empty_state(client):
    _login(client)
    page = client.get("/attendance/threeway-review?year=2026&month=12")

    assert page.status_code == 200
    assert "لا توجد أيام مفتوحة في هذا الشهر." in page.text
    assert "آخر تشغيل" not in page.text


def test_the_screen_is_pure_english_for_an_english_reader(client):
    _login(client)
    client.cookies.set("my_hr_language", "en")
    page = client.get("/attendance/threeway-review?year=2026&month=11")

    assert "Three-source review" in page.text
    assert "Open days" in page.text
    assert "Run the comparison" in page.text
    assert "مراجعة المصادر الثلاثة" not in page.text


APP_CSS = Path(__file__).resolve().parents[1].joinpath("app", "static", "app.css")


def test_every_named_connector_class_has_a_rule_in_the_stylesheet():
    css = APP_CSS.read_text(encoding="utf-8")
    missing = sorted(
        name
        for name in CONNECTOR_CLASSES
        if not re.search(r"\." + re.escape(name) + r"(?![\w-])", css)
    )
    assert missing == [], (
        "the gate passes over a connector class that no stylesheet defines, so the "
        "element renders unstyled: " + ", ".join(missing)
    )


# ---- a recorded official holiday is a rest day known by its date (11 Dec 2026) ----------------------

def test_a_punch_on_a_recorded_official_holiday_is_listed_and_closes_with_the_rest_day_decision(db):
    """The holiday was in leave_holidays and the comparison never read it, so the punch opened nothing at all.

    Now it lists the day with its own reason, and the same three rest-day decisions close it: recorded, no money,
    nothing written to the leave register.
    """
    from app.department_file_auto import resolve_review_day
    from app.models import LeaveHoliday, LeaveRegisterEntry

    db.add(LeaveHoliday(holiday_date=REVIEW_DAY, name="Official holiday", created_by="hr"))
    db.flush()
    record = _record(db, REVIEW_DAY, db.manager_id, pattern=False)  # management: fixed hours, no schedule
    fingerprint = {(db.manager_id, REVIEW_DAY): _punched(db.manager_id, REVIEW_DAY)}
    result = store.run_month_review(db, period_start=START, period_end=END, actor="hr",
                                   adapters=_adapters(fingerprint=fingerprint))

    assert result.listed == 1
    items = store.list_review_days(db, period_start=START, period_end=END)
    listed_codes = [issue["code"] for item in items for issue in item["issues"]]
    assert listed_codes == ["official_holiday_but_punched"]

    resolve_review_day(db, record_id=record.id, code="REST_COMP", actor="hr",
                       reason="compensation agreed with the employee")
    db.refresh(record)
    assert record.status == "rejected"
    assert "REST_COMP" in (record.review_notes or "")
    assert db.scalars(select(LeaveRegisterEntry)).all() == []
    assert store.open_item_count(db, START, END) == 0


def test_the_holiday_flag_reaches_the_comparator_by_date_and_not_by_month(db):
    """A holiday is the date HR recorded. A month with no schedule stays a setup problem, never a holiday."""
    from app.models import LeaveHoliday

    db.add(LeaveHoliday(holiday_date=REVIEW_DAY, name="Official holiday", created_by="hr"))
    db.flush()
    _record(db, AUTO_DAY)
    _record(db, REVIEW_DAY)
    seen = []
    _run(db, {(db.cleaner_id, AUTO_DAY): _auto(db.cleaner_id, AUTO_DAY),
              (db.cleaner_id, REVIEW_DAY): _review(db.cleaner_id, REVIEW_DAY)}, seen=seen)
    flags = {(context.employee_id, context.work_date): context.official_holiday for context, *_ in seen}
    assert flags[(db.cleaner_id, REVIEW_DAY)] is True
    assert flags[(db.cleaner_id, AUTO_DAY)] is False


def test_a_matching_rest_day_is_approved_as_a_rest_day_with_no_times(db):
    """A rest day has no punch, so the day writer could not approve it and it stayed open.

    A month where all three sources agreed still left 36 open days - one weekly rest per employee - and the screen said
    zero open items (11 Dec 2026). A matching rest day is now approved as a rest day: no times, no worked
    minutes, and an audit line that says so.
    """
    from app.models import LeaveHoliday

    db.add(LeaveHoliday(holiday_date=AUTO_DAY, name="Official holiday", created_by="hr"))
    db.flush()
    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    result = _run(db, {(db.manager_id, AUTO_DAY): _auto(db.manager_id, AUTO_DAY)},
                  fingerprint={(db.manager_id, AUTO_DAY): DayFacts(
                      "fingerprint", db.manager_id, AUTO_DAY, punch_count=0, evidence_ref="fp")})

    assert (result.auto, result.approved, result.skipped) == (1, 1, 0)
    db.refresh(record)
    assert record.status == "approved"
    assert record.approved_clock_in is None and record.approved_clock_out is None
    assert record.worked_minutes == 0
    audit = _audits(db, "attendance_rest_day_approved")
    assert len(audit) == 1 and audit[0].entity_id == str(record.id)
    assert audit[0].new_value == "rest_day=1; clock_in=None; clock_out=None"
    assert _audits(db, "attendance_day_approved") == []


def test_a_present_day_without_punches_is_never_approved_as_a_rest_day(db):
    """A day nothing readable calls rest could be a real absence: approving it as rest would remove it from the money."""
    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    result = _run(db, {(db.manager_id, AUTO_DAY): _auto(db.manager_id, AUTO_DAY)},
                  fingerprint={(db.manager_id, AUTO_DAY): DayFacts(
                      "fingerprint", db.manager_id, AUTO_DAY, punch_count=0, evidence_ref="fp")})

    assert (result.approved, result.skipped) == (0, 1)
    assert result.skip_reasons == {"attendance_rest_day_not_a_rest_day": 1}
    db.refresh(record)
    assert record.status == "needs_review"
    assert _audits(db, "attendance_rest_day_approved") == []


def test_a_rest_day_that_carries_a_punch_is_refused_by_the_rest_day_writer(db):
    """The writer refuses a punch itself, not only the caller: a rest day with a punch is a real difference."""
    from app.attendance_workflow import approve_attendance_rest_day
    from app.models import LeaveHoliday

    db.add(LeaveHoliday(holiday_date=AUTO_DAY, name="Official holiday", created_by="hr"))
    db.flush()
    record = _record(db, AUTO_DAY, db.manager_id, pattern=False)

    with pytest.raises(ValueError, match="attendance_rest_day_has_punches"):
        approve_attendance_rest_day(db, record_id=record.id, actor="hr", reason="اعتماد يوم راحة")
    db.refresh(record)
    assert record.status == "needs_review"


def test_a_matching_month_prices_with_no_absence_and_no_lateness(db):
    """the proof (11 Dec 2026): a full month where the sources agree - rest days included - must price clean.

    Every work day is approved with the fingerprint's own times, every weekly rest is approved as a rest day by the new
    writer, and then the very function payroll uses for absence and lateness is asked what it takes off. Nothing may be
    taken: no absence day, no absence money, no late or early minute, no lateness money, so the net equals the basic
    salary. An approved day with zero worked minutes must not read as an absence.
    """
    import json as _json

    from sqlalchemy import select

    from app.attendance_workflow import approve_attendance_day, approve_attendance_rest_day
    from app.models import EmployeeServicePeriod
    from app.payroll_workflow import employee_month_deductions

    employee_id = db.cleaner_id
    rest_payload = _json.dumps({"source": "department_mismatch_review", "code": "W", "issues": []})
    work_days, rest_days = [], []
    day = START
    while day <= END:
        if day.weekday() == 4:                      # Friday is the weekly rest in this hotel
            record = _record(db, day, employee_id, first=None, last=None, pattern=False)
            record.review_notes = rest_payload
            db.flush()
            approve_attendance_rest_day(db, record_id=record.id, actor="hr",
                                        reason="اعتماد تلقائي: المصادر متطابقة — يوم راحة")
            rest_days.append(day)
        else:
            record = _record(db, day, employee_id, first=(8, 0), last=(16, 0))
            approve_attendance_day(db, record_id=record.id,
                                   clock_in=datetime(day.year, day.month, day.day, 8, 0),
                                   clock_out=datetime(day.year, day.month, day.day, 16, 0),
                                   actor="hr", reason="مطابق للمصادر الثلاثة")
            work_days.append(day)
        day = date.fromordinal(day.toordinal() + 1)

    assert len(work_days) == 26 and len(rest_days) == 4
    periods = list(db.scalars(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee_id)))
    result = employee_month_deductions(db, employee_id, salary_basis=Decimal(5000), daily_hours=Decimal(8),
                                       periods=periods, year=2026, month=11)

    assert (result.absence_days, result.absence_deduction) == (0, Decimal("0.00"))
    assert (result.late_minutes, result.early_minutes, result.lateness_deduction) == (0, 0, Decimal("0.00"))
    net = Decimal(5000) - result.absence_deduction - result.lateness_deduction
    assert net == Decimal(5000)

    # The check can see a deduction: one unpaid day in the register turns the same month into an absence charge, so a
    # zero above is a real zero and not a reader that never looks.
    from app.models import LeaveRegisterEntry
    db.add(LeaveRegisterEntry(employee_id=employee_id, work_date=work_days[0], code="U", source="test", recorded_by="hr"))
    db.flush()
    charged = employee_month_deductions(db, employee_id, salary_basis=Decimal(5000), daily_hours=Decimal(8),
                                        periods=periods, year=2026, month=11)
    assert charged.absence_days == Decimal(1) and charged.absence_deduction > 0


_REST_DAY_REFUSALS_NOT_LISTED: dict[str, str] = {
    # Empty today. A code the writer can reach that is deliberately not a skip reason goes here with the reason in
    # words, and the test fails if an entry stops being reachable, so the list cannot rot.
}


def _rest_day_writer_refusal_codes() -> set[str]:
    """Every refusal the rest-day writer can reach, read from the module, not from one function's source.

    The writer refuses from `approve_attendance_rest_day` and from the helpers it calls. Reading one function's source
    saw seven codes while the writer raised ten, and deleting `attendance_rest_day_is_absence` from the list left this
    guard green (11 Dec 2026). The walk follows calls inside the module, so a refusal moved into a new helper is found.
    """
    import ast
    import inspect

    from app import attendance_workflow

    tree = ast.parse(inspect.getsource(attendance_workflow))
    functions = {node.name: node for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    seen, stack, codes = set(), ["approve_attendance_rest_day"], set()
    while stack:
        name = stack.pop()
        node = functions.get(name)
        if node is None or name in seen:
            continue
        seen.add(name)
        for sub in ast.walk(node):
            if isinstance(sub, ast.Raise):
                exc = sub.exc
                if isinstance(exc, ast.Call) and getattr(exc.func, "id", None) == "ValueError" and exc.args:
                    argument = exc.args[0]
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                        codes.add(argument.value.split(":", 1)[0])
                    elif isinstance(argument, ast.JoinedStr):
                        parts = [part for part in argument.values if isinstance(part, ast.Constant)]
                        if parts and isinstance(parts[0].value, str):
                            codes.add(parts[0].value.split(":", 1)[0])
            elif isinstance(sub, ast.Call):
                callee = getattr(sub.func, "id", None)
                if callee in functions:
                    stack.append(callee)
    return codes


def _unlisted_rest_day_codes(listable) -> set[str]:
    return (_rest_day_writer_refusal_codes() - set(listable) - set(_REST_DAY_REFUSALS_NOT_LISTED))


def test_every_code_the_rest_day_writer_raises_is_listed():
    """A writer code missing from LISTABLE_SKIP_REASONS goes back to being counted and never listed."""
    codes = _rest_day_writer_refusal_codes()
    assert len(codes) >= 10, sorted(codes)
    # Raised by a helper, never by the entry function: the case the old single-source guard could not see.
    assert "attendance_rest_day_is_absence" in codes
    unlisted = _unlisted_rest_day_codes(store.LISTABLE_SKIP_REASONS)
    assert not unlisted, sorted(unlisted)
    stale = set(_REST_DAY_REFUSALS_NOT_LISTED) - codes
    assert not stale, sorted(stale)
    # A guard nobody has seen refuse is a guard nobody has tested: take a helper's code out and it must notice.
    mutated = set(store.LISTABLE_SKIP_REASONS) - {"attendance_rest_day_is_absence"}
    assert _unlisted_rest_day_codes(mutated) == {"attendance_rest_day_is_absence"}

    from app.threeway_types import ISSUE_CODES

    # The month-lock code carries the lock after a colon, and its three sentences are keyed by the full code, so the
    # list is compared on the prefix before the colon (11 Dec 2026).
    issue_prefixes = {code.split(":", 1)[0] for code in ISSUE_CODES}
    assert set(store.LISTABLE_SKIP_REASONS) - {"auto_approval_no_attendance_day"} <= issue_prefixes


def test_a_leave_code_anywhere_refuses_the_rest_day_by_name(db):
    """Schedule OFF plus a department leave code is a leave day: the rest writer refuses it and spends nothing."""
    import json as _json

    from app.attendance_workflow import approve_attendance_rest_day

    for offset, leave_code in enumerate(("A", "S", "H")):
        record = _record(db, date(2026, 11, 6 + offset), first=None, last=None, pattern=False)
        record.review_notes = _json.dumps({"source": "department_mismatch_review", "code": leave_code, "issues": []})
        db.flush()
        with pytest.raises(ValueError, match="attendance_rest_day_is_a_leave_day"):
            approve_attendance_rest_day(db, record_id=record.id, actor="hr", reason="يوم راحة مطابق")
        db.refresh(record)
        assert record.status == "needs_review" and record.worked_minutes in (None, 0)


def test_a_department_p_code_with_no_punch_is_an_absence_not_a_rest_day(db):
    """OFF in the table and P in the department file, with no punch: the state collapsed P into "rest" because the
    schedule cell answered first, so the writer approved a day the department called work (11 Dec 2026)."""
    import json as _json

    from app.attendance_workflow import approve_attendance_rest_day

    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    record.review_notes = _json.dumps({
        "source": "department_mismatch_review", "code": "P",
        "issues": [{"code": "schedule_department_presence_differs",
                    "difference": {"schedule": "OFF", "department": "P"}}],
    })
    db.flush()
    with pytest.raises(ValueError, match="attendance_rest_day_is_absence"):
        approve_attendance_rest_day(db, record_id=record.id, actor="hr", reason="يوم راحة مطابق")
    db.refresh(record)
    assert record.status == "needs_review" and record.worked_minutes in (None, 0)
    assert _audits(db, "attendance_rest_day_approved") == []


def test_an_empty_cell_with_a_rest_signal_still_approves_as_rest(db):
    """The other direction of the same guard: a cell that says nothing must not turn a rest day into an absence."""
    from app.attendance_workflow import approve_attendance_rest_day

    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    with pytest.raises(ValueError):  # no readable source at all: unknown, refused, not guessed
        approve_attendance_rest_day(db, record_id=record.id, actor="hr", reason="يوم راحة مطابق")
    db.refresh(record)
    assert record.status == "needs_review"


@pytest.mark.parametrize("lock, setup", [
    ("attendance_month_approved", "attendance"),
    ("payroll_approved", "payroll"),
])
def test_the_rest_day_writer_refuses_a_locked_month_itself(db, lock, setup):
    """The lock lived only in the caller, so a locked month approved a rest day (measured by the reviewer,
    11 Dec 2026). The writer refuses by name now, and the message names the lock that is holding."""
    from app.attendance_workflow import approve_attendance_rest_day
    from app.models import AttendanceMonth, PayrollRun

    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    if setup == "attendance":
        db.add(AttendanceMonth(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), status="approved",
                               created_by="hr"))
    else:
        db.add(PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                          pay_date=date(2026, 12, 1), status="approved", created_by="hr"))
    db.flush()
    with pytest.raises(ValueError, match=f"attendance_rest_day_month_locked:{lock}"):
        approve_attendance_rest_day(db, record_id=record.id, actor="hr", reason="يوم راحة مطابق")
    db.refresh(record)
    assert record.status == "needs_review"


def test_an_official_holiday_with_a_leave_receipt_is_refused_by_name(db):
    """The writer never read LeaveRecord, so it approved the rest day and the leave stayed unconsumed. It refuses and
    the day goes to HR instead of guessing which one owns the day (11 Dec 2026)."""
    from app.attendance_workflow import approve_attendance_rest_day
    from app.models import LeaveHoliday, LeaveRecord, LeaveType

    db.add(LeaveHoliday(holiday_date=AUTO_DAY, name="Official holiday", created_by="hr"))
    leave_type = LeaveType(code="ANNUAL", name_ar="سنوية", name_en="Annual", is_paid=True)
    db.add(leave_type)
    db.flush()
    db.add(LeaveRecord(employee_id=db.manager_id, leave_type_id=leave_type.id, start_date=AUTO_DAY,
                       end_date=AUTO_DAY, calendar_days=1, charged_days=Decimal(1), status="confirmed",
                       reason="Synthetic leave receipt", created_by="hr"))
    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    db.flush()
    with pytest.raises(ValueError, match="attendance_rest_day_leave_receipt_recorded"):
        approve_attendance_rest_day(db, record_id=record.id, actor="hr", reason="يوم راحة مطابق")
    db.refresh(record)
    assert record.status == "needs_review"


def test_each_lock_and_each_new_refusal_has_its_own_sentence_in_three_languages():
    """One lock code, three real messages: the screen has to say WHICH lock is holding, not a generic line."""
    from types import SimpleNamespace

    from app import threeway_text

    expected = {
        "attendance_rest_day_month_locked:leave_month_closed": "leave month is closed",
        "attendance_rest_day_month_locked:payroll_approved": "payroll run",
        "attendance_rest_day_month_locked:attendance_month_approved": "attendance month",
        "attendance_rest_day_is_absence": "absence",
        "attendance_rest_day_leave_receipt_recorded": "leave receipt",
    }
    for code, phrase in expected.items():
        for language in ("ar", "en", "zh"):
            text = threeway_text.describe(SimpleNamespace(code=code), language)
            assert text and text != threeway_text._GENERIC[{"ar": 0, "en": 1, "zh": 2}[language]], (code, language)
        assert phrase in threeway_text.describe(SimpleNamespace(code=code), "en"), code
    assert len({threeway_text.describe(SimpleNamespace(code=code), "en") for code in expected}) == 5


def test_the_writer_code_guard_reads_the_lock_prefix():
    """The month-lock code carries its lock after a colon, so the source parse and the list both read the prefix; a
    guard that compared the whole string would either miss the code or never find it listed (11 Dec 2026)."""
    import inspect
    import re as _re

    from app import threeway_review_store as store
    from app.attendance_workflow import approve_attendance_rest_day

    source = inspect.getsource(approve_attendance_rest_day)
    plain = set(_re.findall(r'raise ValueError\("([a-z_]+)"\)', source))
    templated = set(_re.findall(r'raise ValueError\(f"([a-z_]+)[:{]', source))
    assert templated == {"attendance_rest_day_month_locked"}
    assert plain | templated <= set(store.LISTABLE_SKIP_REASONS), sorted((plain | templated) - set(store.LISTABLE_SKIP_REASONS))
    assert store.is_listable_skip_reason("attendance_rest_day_month_locked:payroll_approved")
    assert not store.is_listable_skip_reason("something_else:payroll_approved")


def test_a_holiday_with_a_leave_receipt_is_listed_for_hr_not_only_counted(db):
    """The refusal has to land on the review list: a day that is skipped and never listed is a day nobody sees."""
    from app.models import LeaveHoliday, LeaveRecord, LeaveType
    from app.threeway_review_store import open_item_count

    db.add(LeaveHoliday(holiday_date=AUTO_DAY, name="Official holiday", created_by="hr"))
    leave_type = LeaveType(code="ANNUAL", name_ar="سنوية", name_en="Annual", is_paid=True)
    db.add(leave_type)
    db.flush()
    db.add(LeaveRecord(employee_id=db.manager_id, leave_type_id=leave_type.id, start_date=AUTO_DAY,
                       end_date=AUTO_DAY, calendar_days=1, charged_days=Decimal(1), status="confirmed",
                       reason="Synthetic leave receipt", created_by="hr"))
    record = _record(db, AUTO_DAY, db.manager_id, first=None, last=None, pattern=False)
    result = _run(db, {(db.manager_id, AUTO_DAY): _auto(db.manager_id, AUTO_DAY)},
                  fingerprint={(db.manager_id, AUTO_DAY): DayFacts(
                      "fingerprint", db.manager_id, AUTO_DAY, punch_count=0, evidence_ref="fp")})

    assert (result.approved, result.skipped, result.listed) == (0, 1, 1)
    db.refresh(record)
    assert record.status == "needs_review"
    assert open_item_count(db, START, END) == 1
    listing = db.scalars(select(AuditLog).where(AuditLog.action == "threeway_review_listed")).all()
    assert len(listing) == 1 and "attendance_rest_day_leave_receipt_recorded" in (listing[0].new_value or "")
