import re
from datetime import date, datetime
from types import SimpleNamespace
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import (
    AttendanceDailyRecord,
    Department,
    Employee,
    LeaveBalanceTransaction,
    LeaveType,
    AdvanceRequest,
    AdvanceInstallment,
    StaffAction,
)
import app.ai_hr_queries as queries


def _session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return engine, factory


def test_request_detectors():
    assert queries.is_attendance_analysis_request("حلّل حضور يوم 2026-11-02")
    assert queries.is_leave_balance_request("رصيد إجازة الموظف MY-0001")
    assert queries.is_advance_query_request("سلف وأقساط المتبقية لـ MY-0001")
    assert queries.is_staff_action_query_request("جزاءات شهر 2026-11")
    assert not queries.is_attendance_analysis_request("قارن جدول الأمن مع البصمة")


def test_attendance_analysis_flags_late_and_missing(monkeypatch):
    engine, factory = _session()
    try:
        with factory() as db:
            dept = Department(name="Reception", active=True)
            db.add(dept)
            db.flush()
            emp = Employee(
                code="MY-0001", full_name="موظف تجريبي", department_id=dept.id,
                position="Reception", hire_date=date(2026, 1, 1), status="active",
                basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            )
            db.add(emp)
            db.flush()
            db.add(AttendanceDailyRecord(schedule_source="schedule", 
                employee_id=emp.id,
                work_date=date(2026, 11, 2),
                scheduled_start_at=datetime(2026, 11, 2, 9, 0),
                scheduled_end_at=datetime(2026, 11, 2, 17, 0),
                first_clock_in=datetime(2026, 11, 2, 9, 20),
                last_clock_out=None,
                status="needs_review",
            ))
            db.commit()

        monkeypatch.setattr(queries, "SessionLocal", factory)
        report = queries.build_attendance_analysis(work_date=date(2026, 11, 2), month_start=None)
        assert report["flagged_rows"] == 1
        text = queries.format_attendance_analysis_ar(report)
        assert "تأخير" in text or "انصراف" in text or "ملاحظات" in text
    finally:
        engine.dispose()


def test_leave_balance_report(monkeypatch):
    engine, factory = _session()
    try:
        with factory() as db:
            dept = Department(name="Reception", active=True)
            db.add(dept)
            db.flush()
            emp = Employee(
                code="MY-0002", full_name="موظف إجازة", department_id=dept.id,
                position="Reception", hire_date=date(2026, 1, 1), status="active",
                basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            )
            leave_type = LeaveType(
                code="annual", name_ar="سنوية", name_en="Annual",
                is_paid=True, tracks_balance=True, active=True,
            )
            db.add_all([emp, leave_type])
            db.flush()
            db.add(LeaveBalanceTransaction(
                employee_id=emp.id, leave_type_id=leave_type.id,
                transaction_type="opening", days_delta=Decimal("15"),
                reason="رصيد افتتاحي", created_by="test",
            ))
            db.commit()

        monkeypatch.setattr(queries, "SessionLocal", factory)
        report = queries.build_leave_balance_report("رصيد إجازة MY-0002")
        assert report["employees"]
        assert Decimal(report["employees"][0]["balances"][0]["days"]) == Decimal("15")
        text = queries.format_leave_balance_ar(report)
        assert "سنوية" in text
    finally:
        engine.dispose()


def test_advance_and_staff_action_reports(monkeypatch):
    engine, factory = _session()
    try:
        with factory() as db:
            dept = Department(name="Reception", active=True)
            db.add(dept)
            db.flush()
            emp = Employee(
                code="MY-0003", full_name="موظف سلفة", department_id=dept.id,
                position="Reception", hire_date=date(2026, 1, 1), status="active",
                basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
            )
            db.add(emp)
            db.flush()
            req = AdvanceRequest(
                employee_id=emp.id, request_date=date(2026, 11, 16),
                payroll_month=date(2026, 11, 1), amount=Decimal("1200"),
                advance_type="installment", salary_basis=Decimal("6000"),
                reason="سلفة تجريبية", status="approved", created_by="test",
            )
            db.add(req)
            db.flush()
            now = datetime.utcnow()
            db.add(AdvanceInstallment(
                advance_request_id=req.id, installment_number=1,
                amount=Decimal("600"), payroll_month=date(2026, 12, 1),
                scheduled_payment_date=date(2026, 12, 5), status="scheduled",
                created_at=now,
            ))
            db.add(AdvanceInstallment(
                advance_request_id=req.id, installment_number=2,
                amount=Decimal("600"), payroll_month=date(2027, 1, 1),
                scheduled_payment_date=date(2027, 1, 5), status="scheduled",
                created_at=now,
            ))
            db.add(StaffAction(
                employee_id=emp.id, kind="sanction", category="lateness",
                title="تأخير", is_financial=True, amount=Decimal("50"),
                payroll_month=date(2026, 11, 1), reason="تأخير", status="approved",
                created_by="test",
            ))
            db.commit()

        monkeypatch.setattr(queries, "SessionLocal", factory)
        adv = queries.build_advance_report("سلف MY-0003")
        assert adv["items"]
        assert adv["items"][0]["remaining_installments"] == 2
        # A specific but unknown employee must not fall back to everyone else's data.
        assert queries.build_advance_report("سلف MY-9999")["items"] == []
        assert queries.build_advance_report("سلف الموظفين")["items"]
        staff = queries.build_staff_actions_report("جزاءات 2026-11")
        assert staff["items"]
        assert staff["items"][0]["kind"] == "sanction"
        assert queries.build_staff_actions_report("جزاءات MY-9999 2026-11")["items"] == []
    finally:
        engine.dispose()


        # The answer is what the owner reads: a stored code never reaches it.
        for language in ("ar", "zh"):
            advance_answer = queries.format_advance_report(adv, language)
            staff_answer = queries.format_staff_actions(staff, language)
            for code in ("installment", "approved", "sanction"):
                assert code not in advance_answer, (language, code, advance_answer)
                assert code not in staff_answer, (language, code, staff_answer)
        assert "أقساط" in queries.format_advance_report(adv, "ar")
        assert "جزاء" in queries.format_staff_actions(staff, "ar")


def test_router_answers_without_model(monkeypatch):
    engine, factory = _session()
    try:
        monkeypatch.setattr(queries, "SessionLocal", factory)
        text = queries.answer_structured_hr_query("رصيد إجازة بدون موظف")
        assert "حدد الموظف" in text or "أرصدة" in text or "لا توجد"
    finally:
        engine.dispose()


def test_employee_profile_query_reads_registered_employee(monkeypatch):
    engine, factory = _session()
    try:
        with factory() as db:
            dept = Department(name="Reception", active=True)
            db.add(dept)
            db.flush()
            emp = Employee(
                code="MY-0042", full_name="موظف ملف تجريبي", department_id=dept.id,
                position="Reception", hire_date=date(2026, 1, 1), status="active",
                basic_salary=Decimal("5200"), daily_hours=Decimal("8"),
            )
            db.add(emp)
            db.commit()
        monkeypatch.setattr(queries, "SessionLocal", factory)
        report = queries.build_employee_report("بيانات الموظف MY-0042")
        assert len(report["items"]) == 1
        assert report["items"][0]["code"] == "MY-0042"
        assert report["items"][0]["basic_salary"] == "5200.00"
        assert "MY-0042" in queries.format_employee_report_ar(report)
    finally:
        engine.dispose()


def test_payroll_query_detector_and_missing_month(monkeypatch):
    assert queries.is_payroll_query_request("راتب الموظف MY-0001 لشهر 2026-11")
    engine, factory = _session()
    try:
        monkeypatch.setattr(queries, "SessionLocal", factory)
        report = queries.build_payroll_report("مسير الرواتب 2026-11")
        assert report["status"] == "not_created"
    finally:
        engine.dispose()


def test_employee_filter_detector_distinguishes_singular_from_plural():
    assert queries._employee_filter_requested("راتب الموظف MY-9999")
    assert queries._employee_filter_requested("سلف الموظف أحمد")
    assert not queries._employee_filter_requested("سلف الموظفين")
    assert not queries._employee_filter_requested("جزاءات الموظفين لشهر 2026-11")


def _record(**kwargs):
    defaults = {column.name: None for column in AttendanceDailyRecord.__table__.columns}
    # The rows these tests describe carry a shift a schedule assigned; a window the punch suggested charges nothing.
    defaults["schedule_source"] = "schedule"
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_dst_spring_forward_shift_not_false_flagged():
    # Cairo 2026 spring forward: 2026-04-24 00:00-01:00 is skipped, so the
    # 23:00-07:00 wall-clock shift is 7 elapsed hours, not 8.
    record = _record(
        status="approved",
        work_date=date(2026, 4, 23),
        scheduled_start_at=datetime(2026, 4, 23, 23, 0),
        scheduled_end_at=datetime(2026, 4, 24, 7, 0),
        first_clock_in=datetime(2026, 4, 23, 23, 0),
        last_clock_out=datetime(2026, 4, 24, 7, 0),
        worked_minutes=420,
    )
    keys = [key for key, _ in queries._classify_attendance_row(record)]
    assert "unexpected_duration" not in keys
    assert "late_in" not in keys and "early_out" not in keys


def test_genuinely_short_shift_still_flagged_on_dst_night():
    record = _record(
        status="approved",
        work_date=date(2026, 4, 23),
        scheduled_start_at=datetime(2026, 4, 23, 23, 0),
        scheduled_end_at=datetime(2026, 4, 24, 7, 0),
        first_clock_in=datetime(2026, 4, 23, 23, 0),
        last_clock_out=datetime(2026, 4, 24, 5, 30),
        worked_minutes=330,
    )
    flags = dict(queries._classify_attendance_row(record))
    assert "unexpected_duration" in flags
    assert flags["early_out"] == 90


def test_dst_fall_back_shift_not_false_flagged():
    # Fall back 2026-10-29: 23:00-24:00 repeats, so 21:00-06:00 wall is
    # 10 elapsed hours when endpoints are unambiguous.
    record = _record(
        status="approved",
        work_date=date(2026, 10, 29),
        scheduled_start_at=datetime(2026, 10, 29, 21, 0),
        scheduled_end_at=datetime(2026, 10, 30, 6, 0),
        first_clock_in=datetime(2026, 10, 29, 21, 0),
        last_clock_out=datetime(2026, 10, 30, 6, 0),
        worked_minutes=600,
    )
    keys = [key for key, _ in queries._classify_attendance_row(record)]
    assert "unexpected_duration" not in keys


def test_late_early_follow_payroll_endpoint_precedence():
    # Payroll precedence: approved correction, then fingerprint, then program.
    # Scheduled 20:00, raw punch 21:00, HR-approved correction 20:00 -> not late.
    record = _record(
        status="approved",
        scheduled_start_at=datetime(2026, 11, 2, 20, 0),
        scheduled_end_at=datetime(2026, 11, 3, 4, 0),
        first_clock_in=datetime(2026, 11, 2, 21, 0),
        last_clock_out=datetime(2026, 11, 3, 4, 0),
        approved_clock_in=datetime(2026, 11, 2, 20, 0),
        approved_clock_out=datetime(2026, 11, 3, 4, 0),
    )
    keys = [key for key, _ in queries._classify_attendance_row(record)]
    assert "late_in" not in keys and "early_out" not in keys


def test_program_only_fallback_used_when_no_fingerprint_or_approval():
    record = _record(
        status="approved",
        scheduled_start_at=datetime(2026, 11, 2, 9, 0),
        scheduled_end_at=datetime(2026, 11, 2, 17, 0),
        program_clock_in=datetime(2026, 11, 2, 9, 45),
        program_clock_out=datetime(2026, 11, 2, 17, 0),
    )
    flags = dict(queries._classify_attendance_row(record))
    assert flags["late_in"] == 45
    assert "early_out" not in flags


def test_missing_endpoints_produce_no_late_early_flags():
    record = _record(
        status="needs_review",
        scheduled_start_at=datetime(2026, 11, 2, 9, 0),
        scheduled_end_at=datetime(2026, 11, 2, 17, 0),
    )
    keys = [key for key, _ in queries._classify_attendance_row(record)]
    assert "late_in" not in keys and "early_out" not in keys
    assert "no_clock_in" in keys and "no_clock_out" in keys


def _seed_full(db):
    dept = Department(name="Reception", active=True)
    db.add(dept)
    db.flush()
    emp = Employee(
        code="MY-0007", full_name="موظف شامل", department_id=dept.id,
        position="Reception", hire_date=date(2026, 1, 1), status="active",
        basic_salary=Decimal("7000"), daily_hours=Decimal("8"),
    )
    leave_type = LeaveType(code="annual", name_ar="سنوية", name_en="Annual",
                           is_paid=True, tracks_balance=True, active=True)
    db.add_all([emp, leave_type])
    db.flush()
    db.add(LeaveBalanceTransaction(
        employee_id=emp.id, leave_type_id=leave_type.id,
        transaction_type="opening", days_delta=Decimal("21"),
        reason="رصيد افتتاحي", created_by="test"))
    db.add(AttendanceDailyRecord(schedule_source="schedule", 
        employee_id=emp.id, work_date=date(2026, 11, 2), status="approved",
        scheduled_start_at=datetime(2026, 11, 2, 9, 0),
        scheduled_end_at=datetime(2026, 11, 2, 17, 0),
        first_clock_in=datetime(2026, 11, 2, 9, 15),
        last_clock_out=datetime(2026, 11, 2, 17, 0), worked_minutes=465))
    db.flush()
    adv = AdvanceRequest(
        employee_id=emp.id, request_date=date(2026, 11, 16),
        payroll_month=date(2026, 11, 1), amount=Decimal("1200"),
        advance_type="installment", salary_basis=Decimal("7000"),
        reason="سلفة تجريبية", status="approved", created_by="test")
    db.add(adv)
    db.flush()
    now = datetime.utcnow()
    db.add(AdvanceInstallment(
        advance_request_id=adv.id, installment_number=1,
        amount=Decimal("600"), payroll_month=date(2026, 12, 1),
        scheduled_payment_date=date(2026, 12, 5), status="scheduled",
        created_at=now))
    db.add(StaffAction(
        employee_id=emp.id, kind="sanction", category="lateness",
        title="تأخير", is_financial=True, amount=Decimal("50"),
        payroll_month=date(2026, 11, 1), reason="تأخير", status="approved",
        created_by="test"))
    db.commit()
    return emp


PARITY_QUESTIONS = {
    "employee": {
        "ar": "بيانات الموظف MY-0007", "en": "employee details MY-0007", "zh": "员工详情 MY-0007",
        "markers": {"ar": "نتيجة البحث", "en": "Employee register search result", "zh": "员工登记查询结果"},
        "shared": ["MY-0007", "7,000.00"],
    },
    "leave": {
        "ar": "رصيد إجازة MY-0007", "en": "leave balance MY-0007", "zh": "请假余额 MY-0007",
        "markers": {"ar": None, "en": None, "zh": None},
        "shared": ["MY-0007", "21.00"],
    },
    "advance": {
        "ar": "سلف MY-0007", "en": "advance MY-0007", "zh": "预支 MY-0007",
        "markers": {"ar": None, "en": None, "zh": None},
        "shared": ["MY-0007"],
    },
    "staff": {
        "ar": "جزاءات MY-0007 2026-11", "en": "sanctions MY-0007 2026-11", "zh": "奖惩 MY-0007 2026-11",
        "markers": {"ar": None, "en": None, "zh": None},
        "shared": ["MY-0007"],
    },
    "attendance": {
        "ar": "تحليل حضور يوم 2026-11-02", "en": "attendance analysis 2026-11-02", "zh": "考勤分析 2026-11-02",
        "markers": {"ar": None, "en": None, "zh": None},
        "shared": ["2026-11-02"],
    },
    "payroll": {
        "ar": "راتب الموظف MY-0007", "en": "payroll MY-0007", "zh": "工资明细 MY-0007",
        # No payroll run seeded: all three languages must say so (insufficient
        # data stated, never a silent empty answer).
        "markers": {"ar": "لا يوجد مسير رواتب منشأ", "en": "No payroll run created", "zh": "尚未创建工资批次"},
        "shared": [],
    },
}


def test_trilingual_parity_all_answer_types(monkeypatch):
    engine, factory = _session()
    try:
        with factory() as db:
            _seed_full(db)
        monkeypatch.setattr(queries, "SessionLocal", factory)
        for kind, spec in PARITY_QUESTIONS.items():
            answers = {}
            for lang in ("ar", "en", "zh"):
                assert queries.is_structured_hr_query(spec[lang]), f"{kind} {lang} not detected"
                answers[lang] = queries.answer_structured_hr_query(spec[lang], language=lang)
                assert answers[lang].strip(), f"{kind} {lang} empty"
            for lang, marker in spec["markers"].items():
                if marker:
                    assert marker in answers[lang], f"{kind} {lang} missing marker"
            for token in spec["shared"]:
                for lang in ("ar", "en", "zh"):
                    assert token in answers[lang], f"{kind} {lang} missing {token}"
            # No Arabic boilerplate leaks into EN/ZH answers (user data may be Arabic).
            for lang in ("en", "zh"):
                for marker in ("نتيجة البحث", "المصدر"):
                    assert marker not in answers[lang], f"{kind} {lang} leaks Arabic: {marker}"
    finally:
        engine.dispose()


# Every stored code the answers can carry. The static audit reads the code the backend writes; it cannot see a value
# that arrives from the database inside a sentence, which is how _REASONS and then the report answers slipped through
#This reads the answer instead.
STORED_CODES = (
    "approved", "applied", "pending", "installment", "sanction", "reward", "active", "archived", "draft",
    "rejected", "cancelled", "paid", "unpaid", "partially_paid", "scheduled", "open", "closed", "regular",
    "needs_review", "ready_for_review", "under_review", "imported",
)


def _answers_with_a_code_in_them():
    """One report per answer type, with a stored code in every field that can hold one."""
    employee = {"items": [{"code": "MY-0001", "name": "منى عبد الرحمن سيد", "status": "active",
                           "department": "المالية", "branch": "الفندق", "position": "محاسب",
                           "hire_date": "2026-01-01", "basic_salary": "6000", "daily_hours": "8"}]}
    payroll = {"month": "2026-11", "status": "approved", "pay_date": "2026-12-01", "selection": {"truncated": False},
               "items": [{"code": "MY-0001", "name": "منى عبد الرحمن سيد", "base_salary": "6000", "bonuses": "0",
                          "deductions": "0", "net_pay": "6000", "paid": "6000"}]}
    advance = {"items": [{"id": 7, "code": "MY-0001", "name": "منى عبد الرحمن سيد", "amount": "1200",
                          "type": "installment", "status": "approved", "remaining_installments": 2,
                          "remaining_amount": "600"}]}
    staff = {"month": "2026-11", "items": [{"id": 9, "code": "MY-0001", "name": "منى عبد الرحمن سيد",
                                            "kind": "sanction", "title": "تأخير", "status": "applied",
                                            "amount": "50"}]}
    return {"employee": employee, "payroll": payroll, "advance": advance, "staff": staff}


def test_no_stored_code_reaches_an_answer_in_any_language():
    reports = _answers_with_a_code_in_them()
    formatters = {
        "employee": queries.format_employee_report,
        "payroll": queries.format_payroll_report,
        "advance": queries.format_advance_report,
        "staff": queries.format_staff_actions,
    }
    for name, formatter in formatters.items():
        for language in ("ar", "en", "zh"):
            answer = formatter(reports[name], language)
            for code in STORED_CODES:
                # A code reaches the answer as a value after a label: "الحالة: approved", "status: approved".
                assert not re.search(rf"[:：=]\s*{code}\b", answer), \
                    f"{name}/{language} carries the stored code {code!r} as a value: {answer}"
                if language != "en":
                    # Arabic and Chinese answers carry no English word from this list at all.
                    assert not re.search(rf"\b{code}\b", answer), \
                        f"{name}/{language} carries the stored code {code!r}: {answer}"
    # And the words are really there, so the checks above are not passing on an empty answer.
    assert "نشط" in formatters["employee"](reports["employee"], "ar")
    assert "أقساط" in formatters["advance"](reports["advance"], "ar")
    assert "جزاء" in formatters["staff"](reports["staff"], "ar")
    assert "معتمد" in formatters["payroll"](reports["payroll"], "ar")


def test_an_english_or_chinese_reply_spells_the_name_the_way_the_sheet_does():
    """the English reply said "MY-0001 — أحمد محمد علي" while that person's English payslip read
    "Ahmed Mohamed Ali". The replies are text, not a page, so they held the stored Arabic string."""
    employee = {
        "items": [{"code": "MY-0001", "name": "أحمد محمد علي", "status": "active", "department": "Maintenance",
                   "branch": "—", "position": "Maintenance Technician", "hire_date": "2025-01-01",
                   "basic_salary": "8000", "daily_hours": "8"}],
        "note": "note_readonly_employee",
    }
    payroll = {
        "month": "2026-02", "status": "approved", "pay_date": "01/03/2026",
        "items": [{"code": "MY-0001", "name": "أحمد محمد علي", "base_salary": "8000", "bonuses": "300",
                   "deductions": "0", "net_pay": "8300", "paid": "0"}],
    }
    leave = {"employees": [{"code": "MY-0001", "name": "أحمد محمد علي", "balances": []}],
             "note": "note_readonly_leave"}
    advance = {"items": [{"id": 1, "code": "MY-0001", "name": "أحمد محمد علي", "amount": "500", "type": "loan",
                          "status": "approved", "remaining_installments": 2, "remaining_amount": "300"}],
               "note": "note_readonly_advances"}
    staff = {"month": "2026-02", "items": [{"id": 1, "code": "MY-0001", "name": "أحمد محمد علي", "kind": "sanction",
                                            "title": "تأخير", "status": "approved", "amount": "60"}],
             "note": "note_readonly_staff"}

    replies = {
        "employee": queries.format_employee_report(employee, "en"),
        "payroll": queries.format_payroll_report(payroll, "en"),
        "leave": queries.format_leave_balance(leave, "en"),
        "advance": queries.format_advance_report(advance, "en"),
        "staff": queries.format_staff_actions(staff, "en"),
        "employee-zh": queries.format_employee_report(employee, "zh"),
        "leave-zh": queries.format_leave_balance(leave, "zh"),
    }
    for where, text in replies.items():
        assert "Ahmed Mohamed Ali" in text, (where, text)
        assert "أحمد" not in text, (where, text)
    # The Arabic reply keeps the name as it is stored.
    assert "أحمد محمد علي" in queries.format_employee_report(employee, "ar")
