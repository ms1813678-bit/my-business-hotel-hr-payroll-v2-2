"""Writer default (Mo may change): payroll and attendance reports group an employee under the department name
saved on that period's payroll item, so a transfer after the month does not move the old month.
Other reports and the department filter stay on the current department."""
from sqlalchemy.orm import Session

from app.models import Employee, PayrollItem, PayrollRun
from app.report_builder import build_report
from tests.test_report_builder import _db, _november_selection, _seed


def _department_names(result):
    return {group["department"]: [row["emp_code"] for row in group["rows"]] for group in result.groups}


def _rows(result):
    return {row["emp_code"]: row for group in result.groups for row in group["rows"]}


def _transfer_ahmed_to_security(db, data):
    ahmed = db.get(Employee, data["ahmed"].id)
    ahmed.department_id = data["security"].id
    db.commit()


def test_payroll_report_keeps_the_department_saved_on_the_payroll_item():
    with Session(_db()) as db:
        data = _seed(db)
        before = _department_names(build_report(db, _november_selection(report_type="payroll")))
        _transfer_ahmed_to_security(db, data)
        after = _department_names(build_report(db, _november_selection(report_type="payroll")))
    assert before == after
    assert "MY-0001" in after["قسم الاستقبال"]
    with Session(_db()) as db:
        data = _seed(db)
        _transfer_ahmed_to_security(db, data)
        rows = _rows(build_report(db, _november_selection(report_type="payroll")))
    assert rows["MY-0001"]["emp_department"] == "قسم الاستقبال"


def test_attendance_report_keeps_the_department_saved_on_the_payroll_item():
    with Session(_db()) as db:
        data = _seed(db)
        _transfer_ahmed_to_security(db, data)
        groups = _department_names(build_report(db, _november_selection(report_type="attendance")))
    assert "MY-0001" in groups["قسم الاستقبال"]
    assert "MY-0001" not in groups.get("قسم الأمن", [])
    with Session(_db()) as db:
        data = _seed(db)
        _transfer_ahmed_to_security(db, data)
        rows = _rows(build_report(db, _november_selection(report_type="attendance")))
    assert rows["MY-0001"]["emp_department"] == "قسم الاستقبال"


def test_employee_with_attendance_but_no_payroll_item_uses_the_current_department():
    from datetime import date
    from app.models import AttendanceDailyRecord
    with Session(_db()) as db:
        data = _seed(db)
        extra = Employee(
            code="MY-0009", full_name="No Payroll Yet", department_id=data["security"].id, position="x",
            hire_date=date(2026, 1, 1), status="active", basic_salary=data["ahmed"].basic_salary,
            daily_hours=data["ahmed"].daily_hours, nationality="egyptian", national_id="29004040404415",
        )
        db.add(extra)
        db.flush()
        db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=extra.id, work_date=date(2026, 11, 2), worked_minutes=480, status="approved"))
        db.commit()
        groups = _department_names(build_report(db, _november_selection(report_type="attendance")))
    assert "MY-0009" in groups["قسم الأمن"]


def test_department_filter_stays_on_the_current_department():
    with Session(_db()) as db:
        data = _seed(db)
        _transfer_ahmed_to_security(db, data)
        result = build_report(db, _november_selection(report_type="payroll", department_id=data["security"].id))
    codes = [code for rows in _department_names(result).values() for code in rows]
    assert "MY-0001" in codes
    assert _department_names(result)["قسم الاستقبال"] == ["MY-0001"]


def test_two_runs_in_the_period_use_the_latest_runs_department_name():
    from datetime import date
    with Session(_db()) as db:
        data = _seed(db)
        ahmed = data["ahmed"]
        for item in db.query(PayrollItem).filter(PayrollItem.employee_id == ahmed.id).all():
            run = db.get(PayrollRun, item.payroll_run_id)
            item.department_name_snapshot = "Oct dept" if run.period_end == date(2026, 10, 31) else "Nov dept"
        db.commit()
        selection = _november_selection(report_type="payroll", start_date=date(2026, 10, 1))
        result = build_report(db, selection)
        attendance = build_report(db, _november_selection(report_type="attendance", start_date=date(2026, 10, 1)))
    assert _rows(result)["MY-0001"]["emp_department"] == "Nov dept"
    assert "MY-0001" in _department_names(result)["Nov dept"] and "Oct dept" not in _department_names(result)
    assert _rows(attendance)["MY-0001"]["emp_department"] == "Nov dept"
