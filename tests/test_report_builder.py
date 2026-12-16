"""Tests for the custom report builder: selection, preview data, presets and exports."""
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.dependencies import get_current_admin
from app.main import app
from app.models import (
    AdminAccount,
    AdvanceRequest,
    AttendanceDailyRecord,
    Department,
    Employee,
    PayrollItem,
    PayrollItemAllowance,
    PayrollRun,
    ReportPreset,
    StaffAction,
)
from app.report_builder import (
    DEFAULT_FIELDS,
    ReportSelection,
    build_custom_pdf,
    build_custom_workbook,
    build_report,
    preset_config,
    resolve_period,
    save_preset,
    selection_from_params,
)


def _seed(db: Session):
    reception = Department(name="قسم الاستقبال", active=True)
    security = Department(name="قسم الأمن", active=True)
    db.add_all([reception, security])
    db.flush()
    ahmed = Employee(
        code="MY-0001", full_name="أحمد علي", department_id=reception.id, position="استقبال",
        hire_date=date(2025, 5, 1), status="active", basic_salary=Decimal("6000"),
        daily_hours=Decimal("8"), nationality="egyptian", national_id="29001010101134",
    )
    sara = Employee(
        code="MY-0002", full_name="Sara Smith", department_id=reception.id, position="استقبال",
        hire_date=date(2025, 6, 1), status="active", basic_salary=Decimal("7500"),
        daily_hours=Decimal("8"), nationality="foreign", passport_number="A12345678",
    )
    mona = Employee(
        code="MY-0003", full_name="منى سيد", department_id=security.id, position="أمن",
        hire_date=date(2026, 11, 5), status="active", basic_salary=Decimal("5000"),
        daily_hours=Decimal("8"), nationality="egyptian", national_id="29002020202277",
    )
    omar = Employee(
        code="MY-0004", full_name="عمر حسن", department_id=security.id, position="أمن",
        hire_date=date(2024, 1, 1), status="archived", basic_salary=Decimal("5500"),
        daily_hours=Decimal("8"), nationality="egyptian", national_id="29003030303390",
    )
    db.add_all([ahmed, sara, mona, omar])
    db.flush()

    oct_run = PayrollRun(
        period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
        pay_date=date(2026, 11, 5), status="closed", created_by="admin",
    )
    nov_run = PayrollRun(
        period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
        pay_date=date(2026, 12, 5), status="approved", created_by="admin",
    )
    db.add_all([oct_run, nov_run])
    db.flush()

    def item(run, employee, base, bonus, sanction, advance, late_minutes=0, absence_days=0, overtime_hours=0):
        earnings = base + bonus
        deductions = sanction + advance
        return PayrollItem(
            payroll_run_id=run.id, employee_id=employee.id,
            employee_code_snapshot=employee.code, employee_name_snapshot=employee.full_name,
            department_name_snapshot=employee.department.name, position_snapshot=employee.position,
            salary_basis=base, base_salary=base, daily_hours=Decimal("8"),
            attendance_bonus=bonus, absence_days=Decimal(absence_days),
            late_minutes=late_minutes, overtime_hours=Decimal(overtime_hours),
            staff_sanction_amount=sanction, advance_deduction=advance,
            net_pay=earnings - deductions,
        )

    # October: ahmed, sara, omar (omar leaves the November run -> leaver).
    db.add_all([
        item(oct_run, ahmed, Decimal("6000"), Decimal("1000"), Decimal("200"), Decimal("100")),
        item(oct_run, sara, Decimal("7500"), Decimal("1500"), Decimal("0"), Decimal("0")),
        item(oct_run, omar, Decimal("5500"), Decimal("500"), Decimal("100"), Decimal("0")),
    ])
    # November: ahmed, sara, mona (mona is the joiner).
    db.add_all([
        item(nov_run, ahmed, Decimal("6000"), Decimal("1200"), Decimal("350"), Decimal("150"),
             late_minutes=45, absence_days=1, overtime_hours=3),
        item(nov_run, sara, Decimal("7500"), Decimal("1500"), Decimal("0"), Decimal("0")),
        item(nov_run, mona, Decimal("5000"), Decimal("600"), Decimal("250"), Decimal("0")),
    ])
    db.add_all([
        AttendanceDailyRecord(schedule_source="schedule", employee_id=ahmed.id, work_date=date(2026, 11, 1), worked_minutes=480, status="approved"),
        AttendanceDailyRecord(schedule_source="schedule", employee_id=ahmed.id, work_date=date(2026, 11, 2), worked_minutes=470, status="approved"),
        AttendanceDailyRecord(schedule_source="schedule", employee_id=ahmed.id, work_date=date(2026, 11, 3), status="needs_review"),
        AttendanceDailyRecord(schedule_source="schedule", employee_id=sara.id, work_date=date(2026, 11, 1), worked_minutes=480, status="approved"),
    ])
    db.add(AdvanceRequest(
        employee_id=ahmed.id, advance_type="regular", amount=Decimal("500"),
        salary_basis=Decimal("6000"), request_date=date(2026, 11, 17),
        payroll_month=date(2026, 11, 1), status="approved", reason="ظرف طارئ", created_by="admin",
    ))
    db.commit()
    return {"reception": reception, "security": security, "ahmed": ahmed, "sara": sara, "mona": mona, "omar": omar}


def _db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine


def _november_selection(**overrides):
    selection = ReportSelection(period_choice="custom", start_date=date(2026, 11, 1), end_date=date(2026, 11, 30))
    for key, value in overrides.items():
        setattr(selection, key, value)
    return selection


def test_resolve_period_boundaries():
    # A non-payroll report keeps the month-to-date boundaries; payroll resolves whole months (see the test below).
    selection = ReportSelection(report_type="attendance", period_choice="last_month")
    assert resolve_period(selection, today=date(2026, 11, 15)) == (date(2026, 10, 1), date(2026, 10, 31))
    selection = ReportSelection(report_type="attendance", period_choice="this_month")
    assert resolve_period(selection, today=date(2026, 11, 15)) == (date(2026, 11, 1), date(2026, 11, 15))
    selection = ReportSelection(report_type="attendance", period_choice="last_3_months")
    assert resolve_period(selection, today=date(2026, 11, 15)) == (date(2026, 9, 1), date(2026, 11, 15))
    selection = ReportSelection(period_choice="custom", start_date=date(2026, 11, 10), end_date=date(2026, 11, 1))
    with pytest.raises(ValueError):
        resolve_period(selection, today=date(2026, 11, 15))


def test_payroll_result_groups_by_department_and_balances():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            result = build_report(db, _november_selection())
        assert result.title == "تقرير الرواتب"
        assert result.period_label == "نوفمبر 2026"
        assert [group["department"] for group in result.groups] == ["قسم الأمن", "قسم الاستقبال"]
        rows = [row for group in result.groups for row in group["rows"]]
        assert len(rows) == 3  # omar has no November payroll and is archived anyway
        ahmed = next(row for row in rows if row["emp_code"] == "MY-0001")
        # Each row balances: earnings - deductions (incl. advances) = net.
        assert ahmed["pay_basic"] + ahmed["pay_allowances"] - ahmed["pay_deductions"] - ahmed["pay_advances"] == ahmed["pay_net"]
        assert ahmed["pay_net"] == Decimal("6700")
        assert ahmed["emp_nationality"] == "مصري"
        assert ahmed["emp_id_proof"] == "29001010101134"
        sara = next(row for row in rows if row["emp_code"] == "MY-0002")
        assert sara["emp_nationality"] == "أجنبي"
        assert sara["emp_id_proof"] == "باسبور A12345678"
        assert ahmed["att_present"] == 2
        assert ahmed["att_late"] == Decimal("45")
        assert ahmed["att_absent"] == Decimal("1")
        assert ahmed["att_overtime"] == Decimal("3")
        assert result.totals["pay_net"] == Decimal("6700") + Decimal("9000") + Decimal("5350")
        # Breakdown explains the net from stored components.
        breakdown = dict((label, value) for label, value, _ in ahmed["breakdown"])
        assert breakdown["الأساسي بعد التناسب"] == Decimal("6000")
        assert breakdown["خصم السلفة"] == Decimal("150")
        assert breakdown["صافي الراتب"] == Decimal("6700")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_printed_payroll_summary_ties_out_after_rounding():
    """Mo, 6 Dec 2026 22:19 (item 7: "القيمه تخرج صحيحه 100%"): every printed line is whole
    pounds, and the printed summary still adds up - earnings minus deductions equals the printed net, and each
    row's printed columns reach its printed net. The stored net_pay is untouched; this is the page."""
    engine = _db()
    try:
        with Session(engine) as db:
            seed = _seed(db)
            # Amounts with piastres, the way a prorated month really looks: rounding each line on its own would
            # leave the summary a pound or two off the net if the net were printed from the stored figure.
            item = db.scalar(
                select(PayrollItem)
                .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
                .where(PayrollRun.period_start == date(2026, 11, 1),
                       PayrollItem.employee_id == seed["mona"].id)
            )
            item.salary_basis = Decimal("4321.55")
            item.base_salary = Decimal("4321.55")
            item.attendance_bonus = Decimal("123.45")
            item.staff_sanction_amount = Decimal("0")
            item.other_bonus = Decimal("66.66")
            item.other_deductions = Decimal("77.77")
            item.advance_deduction = Decimal("88.88")
            item.net_pay = Decimal("4345.01")
            db.commit()
            result = build_report(db, _november_selection())
        rows = [row for group in result.groups for row in group["rows"]]
        for row in rows:
            assert row["pay_carried_out"] == 0
            assert (row["pay_basic"] + row["pay_allowances"] - row["pay_deductions"]
                    - row["pay_advances"]) == row["pay_net"], row["emp_code"]
        summary = dict(result.summary)
        earnings = int(summary["إجمالي المستحقات"].split(" ")[0].replace(",", ""))
        deductions = int(summary["إجمالي الخصومات"].split(" ")[0].replace(",", ""))
        net = int(summary["صافي الرواتب"].split(" ")[0].replace(",", ""))
        assert earnings - deductions == net
        assert summary["عدد الموظفين"] == 3
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_payroll_summary_and_comparison_like_for_like():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            result = build_report(db, _november_selection())
        summary = dict(result.summary)
        assert summary["إجمالي المستحقات"] == "21,800 ج.م"
        # Mo, 6 Dec 2026 22:19 (item 6): one basis everywhere on the page - advances are inside
        # the deductions total, and the advances line right under it says how much of it they are. This
        # replaces the 5 Dec reading in which the summary left them out while the comparison counted them.
        assert summary["إجمالي الخصومات"] == "750 ج.م"
        assert summary["السلف المخصومة"] == "150 ج.م"
        assert summary["صافي الرواتب"] == "21,050 ج.م"
        assert summary["عدد الموظفين"] == 3
        # The printed summary ties out: earnings - deductions = net, and the comparison's current column
        # carries the same three figures.
        assert 21_800 - 750 == 21_050
        current = {label: values[0] for label, *values in result.comparison["items"]}
        assert current["المستحقات"] == Decimal("21800")
        assert current["الخصومات"] == Decimal("750")
        assert current["الصافي"] == Decimal("21050")
        comparison = result.comparison
        assert comparison is not None
        items = {label: (current, previous, pct) for label, current, previous, pct, _is_money in comparison["items"]}
        assert items["المستحقات"][1] == Decimal("22000")
        assert items["الموظفون"][0] == 3 and items["الموظفون"][1] == 3
        lfl = comparison["like_for_like"]
        assert lfl["enabled"] is True
        assert lfl["continuing_count"] == 2  # ahmed + sara
        assert lfl["continuing_current_net"] == Decimal("6700") + Decimal("9000")
        assert lfl["continuing_previous_net"] == Decimal("6700") + Decimal("9000")
        assert lfl["continuing_pct"] == "+0.0%"
        assert lfl["joiners_count"] == 1  # mona
        assert lfl["joiners_net"] == Decimal("5350")
        assert lfl["leavers_count"] == 1  # omar
        assert lfl["leavers_previous_net"] == Decimal("5900")
        assert lfl["still_active_leavers"] == 0  # omar is archived
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_like_for_like_can_be_turned_off():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            result = build_report(db, _november_selection(compare_like_for_like=False))
        assert result.comparison["like_for_like"]["enabled"] is False
        assert len(result.comparison["items"]) == 4
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_warnings_for_missing_payroll_and_unreviewed_attendance():
    engine = _db()
    try:
        with Session(engine) as db:
            seeded = _seed(db)
            # An active employee without any November payroll item.
            extra = Employee(
                code="MY-0009", full_name="خالد جديد", department_id=seeded["reception"].id,
                position="استقبال", hire_date=date(2026, 11, 1), status="active",
                basic_salary=Decimal("4000"), daily_hours=Decimal("8"),
            )
            db.add(extra)
            db.commit()
            result = build_report(db, _november_selection())
        assert any(w["kind"] == "no_payroll" and "MY-0009" in w["details"] for w in result.warnings)
        assert any(w["kind"] == "unreviewed_days" for w in result.warnings)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_field_selection_limits_columns():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            result = build_report(db, _november_selection(fields={"emp_name", "pay_net"}))
        assert [key for key, _, _ in result.columns] == ["emp_name", "pay_net"]
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_advances_report_rows_and_status_labels():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            selection = _november_selection(report_type="advances")
            result = build_report(db, selection)
        rows = [row for group in result.groups for row in group["rows"]]
        assert len(rows) == 1
        assert rows[0]["amount"] == Decimal("500")
        assert rows[0]["status"] == "معتمدة"
        assert rows[0]["advance_type"] == "شهرية"
        assert dict(result.summary)["إجمالي المبالغ"] == "500 ج.م"
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_advances_total_is_the_sum_of_the_printed_lines():
    """9 Dec 2026: the sheet's total was the unrounded sum while the summary rounded, so one page showed two figures.

    Two advances of 100.50 print as 101 each, so the printed total is 702 while the stored sum is 701.00.
    """
    engine = _db()
    try:
        with Session(engine) as db:
            seeded = _seed(db)
            for _ in range(2):
                db.add(AdvanceRequest(
                    employee_id=seeded["sara"].id, advance_type="regular", amount=Decimal("100.50"),
                    salary_basis=Decimal("7500"), request_date=date(2026, 11, 20),
                    payroll_month=date(2026, 11, 1), status="pending", reason="اختبار", created_by="admin",
                ))
            db.commit()
            result = build_report(db, _november_selection(report_type="advances"))
        printed = sum(
            int(row["amount"].to_integral_value(rounding="ROUND_HALF_UP"))
            for group in result.groups for row in group["rows"]
        )
        assert printed == 702
        assert result.totals["amount"] == Decimal("702")
        assert dict(result.summary)["إجمالي المبالغ"] == "702 ج.م"
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_staff_actions_total_is_the_sum_of_the_printed_lines():
    """9 Dec 2026: the total summed raw amounts while the summary printed rounded approved lines only."""
    engine = _db()
    try:
        with Session(engine) as db:
            seeded = _seed(db)
            for status in ("approved", "draft"):
                db.add(StaffAction(
                    employee_id=seeded["ahmed"].id, kind="reward", category="performance", title="مكافأة",
                    is_financial=True, amount=Decimal("100.50"), payroll_month=date(2026, 11, 1),
                    reason="اختبار", status=status, created_by="admin",
                    created_at=datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc),
                ))
            db.commit()
            result = build_report(db, _november_selection(report_type="staff_actions"))
        printed = sum(
            int(row["amount"].to_integral_value(rounding="ROUND_HALF_UP"))
            for group in result.groups for row in group["rows"]
        )
        assert printed == 202
        assert result.totals["amount"] == Decimal("202")
        # The summary keeps its own set - the approved rewards - and prints the same whole pounds it always did.
        assert dict(result.summary)["مكافآت مالية معتمدة"] == "101 ج.م"
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_custom_workbook_and_pdf_match_selection():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            selection = _november_selection()
            workbook_bytes = build_custom_workbook(db, selection)
            pdf_bytes = build_custom_pdf(db, selection)
        workbook = load_workbook(BytesIO(workbook_bytes), read_only=False, data_only=True)
        try:
            assert "التقرير" in workbook.sheetnames
            assert "الملخص" in workbook.sheetnames
            assert "المقارنة" in workbook.sheetnames
            assert "تفصيل الحساب" in workbook.sheetnames
            assert "بيانات الاستخراج" in workbook.sheetnames
        finally:
            workbook.close()
        assert pdf_bytes.startswith(b"%PDF-")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_preset_round_trip_and_update():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            config = _november_selection().to_config()
            preset = save_preset(db, "كشف صرف المرتبات الشهري", config, "admin")
            db.commit()
            loaded = db.get(ReportPreset, preset.id)
            restored = ReportSelection.from_config(preset_config(loaded))
            assert restored.report_type == "payroll"
            assert restored.fields == DEFAULT_FIELDS
            assert restored.compare_like_for_like is True
            # Same name updates instead of duplicating.
            updated = save_preset(db, "كشف صرف المرتبات الشهري", _november_selection(report_type="attendance").to_config(), "admin")
            db.commit()
            assert updated.id == preset.id
            assert db.query(ReportPreset).count() == 1
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _route_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        _seed(db)
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(
        username="report-builder-admin", active=True
    )
    monkeypatch.setattr("app.main.SessionLocal", factory)
    return engine


def test_reports_request_page_shows_new_controls(monkeypatch):
    engine = _route_client(monkeypatch)
    try:
        with TestClient(app) as client:
            response = client.get("/reports")
        assert response.status_code == 200
        assert 'name="report_type"' in response.text
        assert 'name="fields"' in response.text
        assert 'name="lfl"' in response.text
        assert "إعداد تقرير جديد" in response.text
        assert "فصل المنضمين والمغادرين" in response.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_report_view_renders_grouped_table_with_comparison(monkeypatch):
    engine = _route_client(monkeypatch)
    params = {
        "report_type": "payroll", "period": "custom",
        "start_date": "2026-11-01", "end_date": "2026-11-30",
        "fields": ["emp_name", "emp_code", "pay_basic", "pay_net"], "lfl": "1",
    }
    try:
        with TestClient(app) as client:
            response = client.get("/reports/view", params=params)
        assert response.status_code == 200
        assert "تقرير الرواتب" in response.text and "نوفمبر" in response.text and "2026" in response.text
        assert "قسم الاستقبال" in response.text
        assert "مقارنة بالفترة السابقة" in response.text
        assert "مثل بمثل" in response.text
        assert "كيف تم التجميع؟" in response.text
        assert "6,700" in response.text
        assert response.text.count('class="breakdown-table paper-breakdown"') == 3
        assert response.text.count('class="employee-main-row"') == 3
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_custom_excel_export_route_uses_selection(monkeypatch, tmp_path):
    engine = _route_client(monkeypatch)
    monkeypatch.setattr("app.main.REPORTS_DIR", tmp_path / "reports")
    params = {
        "report_type": "payroll", "period": "custom",
        "start_date": "2026-11-01", "end_date": "2026-11-30",
        "fields": ["emp_name", "pay_net"],
    }
    try:
        with TestClient(app) as client:
            excel = client.get("/reports/export.xlsx", params=params)
            pdf = client.get("/reports/export.pdf", params=params)
        assert excel.status_code == 200 and excel.content.startswith(b"PK")
        workbook = load_workbook(BytesIO(excel.content), read_only=False, data_only=True)
        try:
            assert "التقرير" in workbook.sheetnames
            sheet = workbook["التقرير"]
            # The header row is read from the sheet: a payroll report prints the draft warning above the table,
            # so the header is not always on the same row (7 Dec 2026).
            header_row = next(row for row in range(1, sheet.max_row + 1)
                              if sheet.cell(row=row, column=1).fill.fgColor.rgb == "0024415E")
            header = [cell.value for cell in sheet[header_row] if cell.value is not None]
            assert header == ["اسم الموظف", "صافي الراتب"]
        finally:
            workbook.close()
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_preset_save_and_apply_via_routes(monkeypatch):
    engine = _route_client(monkeypatch)
    try:
        with TestClient(app) as client:
            page = client.get("/reports")
            import re

            token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            saved = client.post(
                "/reports/presets",
                data={
                    "csrf_token": token,
                    "preset_name": "كشف شهري",
                    "report_type": "payroll",
                    "period": "this_month",
                    "employee_status": "active",
                    "lfl": "1",
                    "fields": ["emp_name", "pay_net"],
                },
                follow_redirects=False,
            )
            assert saved.status_code == 303
            assert "preset_id=" in saved.headers["location"]
            preset_id = saved.headers["location"].split("preset_id=")[1]
            applied = client.get(f"/reports?preset_id={preset_id}")
            assert applied.status_code == 200
            assert "كشف شهري" in applied.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_comprehensive_view_redirects_back_with_note(monkeypatch):
    engine = _route_client(monkeypatch)
    params = {"report_type": "comprehensive", "period": "this_month"}
    try:
        with TestClient(app) as client:
            response = client.get("/reports/view", params=params, follow_redirects=False)
        assert response.status_code == 303
        assert "error=comprehensive" in response.headers["location"]
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.mark.parametrize("enabled", [False, True])
def test_custom_exports_respect_optional_like_for_like(monkeypatch, enabled):
    """User option must control existing output, not just model.enabled."""
    from app import reports as pdf_helpers
    engine = _db()
    observed = []
    original = pdf_helpers._pdf_cell

    def record(value):
        observed.append(str(value))
        return original(value)

    monkeypatch.setattr(pdf_helpers, "_pdf_cell", record)
    try:
        with Session(engine) as db:
            _seed(db)
            selection = _november_selection(compare_like_for_like=enabled)
            result = build_report(db, selection)
            pdf = build_custom_pdf(db, selection)
            workbook = load_workbook(BytesIO(build_custom_workbook(db, selection)), read_only=True, data_only=True)
        try:
            comparison_cells = [str(v) for row in workbook["المقارنة"].values for v in row if v is not None]
        finally:
            workbook.close()
        assert pdf.startswith(b"%PDF-")
        assert any("مقارنة مثل بمثل مع الفترة السابقة" in text for text in observed) is enabled
        assert any("مقارنة مثل بمثل (المستمرون في الفترتين)" in text for text in comparison_cells) is enabled
        assert any("منضمون في الفترة الحالية" in text for text in observed) is enabled
        assert any("منضمون في الفترة الحالية" in text for text in comparison_cells) is enabled
        # Disabling optional membership separation preserves ordinary comparison
        # and current-period payroll values instead of dropping all comparison.
        assert len(result.comparison["items"]) == 4
        assert "الفترة الحالية" in comparison_cells
        assert dict(result.summary)["عدد الموظفين"] == 3
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_paper_content_scoped_components_and_signatures():
    from app.report_builder import report_paper_content, PAYROLL_BREAKDOWN_DEFS
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            result = build_report(db, _november_selection(compare_like_for_like=False))
            paper = report_paper_content(result)
            assert paper["signatures"] == ("إعداد", "مراجعة")
            assert paper["like_for_like"] is None
            assert len(paper["comparison_items"]) == 4
            assert len(paper["components_by_employee"]) == 3
            for components in paper["components_by_employee"].values():
                assert [label for label, _, _ in components] == [label for _, label, _ in PAYROLL_BREAKDOWN_DEFS]
                assert len(components) == len(PAYROLL_BREAKDOWN_DEFS)
            selected = next(iter(paper["components_by_employee"]))
            scoped = report_paper_content(build_report(db, _november_selection(employee_id=selected)))
            assert set(scoped["components_by_employee"]) == {selected}
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_pay_allowances_column_includes_catalog_allowance_rows():
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            before_rows = [row for group in build_report(db, _november_selection()).groups for row in group["rows"]]
            before = next(row for row in before_rows if row["emp_code"] == "MY-0001")
            assert before["pay_allowances"] == Decimal("1200")
            item = db.scalar(
                select(PayrollItem)
                .join(PayrollRun)
                .where(PayrollItem.employee_code_snapshot == "MY-0001", PayrollRun.period_start == date(2026, 11, 1))
            )
            item.allowances.append(
                PayrollItemAllowance(kind="housing", amount=Decimal("500"), note="", created_by="admin", updated_by="admin")
            )
            item.net_pay = item.net_pay + Decimal("500")
            db.commit()
        with Session(engine) as db:
            after_rows = [row for group in build_report(db, _november_selection()).groups for row in group["rows"]]
        after = next(row for row in after_rows if row["emp_code"] == "MY-0001")
        assert after["pay_allowances"] == before["pay_allowances"] + Decimal("500")
        assert after["pay_net"] == before["pay_net"] + Decimal("500")
        assert (
            after["pay_basic"] + after["pay_allowances"] - after["pay_deductions"] - after["pay_advances"]
            == after["pay_net"]
        )
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_breakdown_explains_the_net_with_allowances_leave_cash_and_carried_in():
    """C-F4: every component of the stored net appears, and the salary basis is not a summand."""
    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            item = db.scalar(
                select(PayrollItem)
                .join(PayrollRun)
                .where(PayrollItem.employee_code_snapshot == "MY-0001", PayrollRun.period_start == date(2026, 11, 1))
            )
            item.leave_cash_amount = Decimal("300")
            item.carried_in_deduction = Decimal("100")
            item.allowances.append(
                PayrollItemAllowance(kind="housing", amount=Decimal("200"), note="", created_by="admin", updated_by="admin")
            )
            # The cash is pay but not salary, and it is inside the earnings and the net (rules item 1, 26 Nov 2026,
            # Mo's «موافق» 4:32:30 م, wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUyNkZCRUMyODA0ODQ4RjkwMUM1QUY5MEI0NTI0MzcA),
            # so the net is priced the way the program prices it: recomputed, not adjusted by hand.
            # The run is closed, so the program refuses to re-price it (a printed month is not recomputed); the cash,
            # the catalog allowance and the carried-in deduction move the stored net here the way a fresh recompute
            # would: the cash is inside the net (rules item 1, 26 Nov 2026).
            item.net_pay = item.net_pay + Decimal("300") + Decimal("200") - Decimal("100")
            stored_net = Decimal(item.net_pay)
            db.commit()
            result = build_report(db, _november_selection())
            rows = [row for group in result.groups for row in group["rows"]]
            ahmed = next(row for row in rows if row["emp_code"] == "MY-0001")
            labels = [label for label, _, _ in ahmed["breakdown"]]
            assert "بدلات الكتالوج" in labels
            assert "خصم مرحّل من الشهر السابق" in labels
            # It is a component of the net and the breakdown prints it, so the printed components reach the printed net.
            assert "بدل رصيد الإجازات" in labels
            # The report's net is the stored net, not earnings minus deductions recomputed without the leave cash.
            assert ahmed["pay_net"] == stored_net
            assert ("بدل رصيد الإجازات", "300 ج.م") in [(label, value) for label, value in result.summary]
            assert "أساس الاحتساب" not in labels
            earned = sum(value for _, value, is_deduction in ahmed["breakdown"] if not is_deduction and _ != "صافي الراتب")
            spent = sum(value for _, value, is_deduction in ahmed["breakdown"] if is_deduction)
            assert earned - spent == ahmed["pay_net"]
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_partial_payroll_months_names_every_month_that_is_not_whole():
    from app.report_builder import partial_payroll_months
    payroll = ReportSelection(report_type="payroll")
    assert partial_payroll_months(payroll, date(2026, 11, 1), date(2026, 11, 30)) == ()
    assert partial_payroll_months(payroll, date(2026, 11, 5), date(2026, 11, 30)) == ("2026-11",)
    # A period ending early in the next month names that month too, in order.
    assert partial_payroll_months(payroll, date(2026, 10, 15), date(2026, 11, 10)) == ("2026-10", "2026-11")
    # Attendance is not affected: a partial period still cuts attendance to those days.
    attendance = ReportSelection(report_type="attendance")
    assert partial_payroll_months(attendance, date(2026, 11, 5), date(2026, 11, 20)) == ()


def test_payroll_report_refuses_a_partial_month_and_names_it(monkeypatch, tmp_path):
    """Mo, 6 Dec 2026 (option 3 of three): a partial month is refused for payroll, and the page names it."""
    engine = _route_client(monkeypatch)
    monkeypatch.setattr("app.main.REPORTS_DIR", tmp_path / "reports")
    params = {
        "report_type": "payroll", "period": "custom",
        "start_date": "2026-11-05", "end_date": "2026-11-30", "fields": ["emp_name", "pay_net"],
    }
    try:
        with TestClient(app) as client:
            view = client.get("/reports/view", params=params, follow_redirects=False)
            excel = client.get("/reports/export.xlsx", params=params)
            pdf = client.get("/reports/export.pdf", params=params)
            page = client.get("/reports", params={"error": "partial_month", "months": "2026-11"})
        assert view.status_code == 303
        assert view.headers["location"].startswith("/reports?error=partial_month&months=2026-11")
        assert excel.status_code == 400 and "2026-11" in excel.text
        assert pdf.status_code == 400 and "2026-11" in pdf.text
        assert "الشهر يجب أن يكون كاملًا" in page.text
        assert "الأشهر التي يجب أن تكون كاملة" in page.text and "2026-11" in page.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_whole_months_still_run_and_attendance_still_cuts_a_partial_period(monkeypatch):
    engine = _route_client(monkeypatch)
    try:
        with TestClient(app) as client:
            whole = client.get("/reports/view", params={
                "report_type": "payroll", "period": "custom",
                "start_date": "2026-11-01", "end_date": "2026-11-30", "fields": ["emp_name", "pay_net"],
            })
            attendance = client.get("/reports/view", params={
                "report_type": "attendance", "period": "custom",
                "start_date": "2026-11-05", "end_date": "2026-11-20", "fields": ["emp_name"],
            })
        assert whole.status_code == 200
        assert attendance.status_code == 200
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_payroll_default_period_is_the_last_complete_month_and_others_keep_month_to_date():
    """Mo, 6 Dec 2026: the payroll report opens on the last complete month; attendance and the rest do not change."""
    today = date(2026, 12, 6)
    payroll = ReportSelection(report_type="payroll")
    assert resolve_period(payroll, today) == (date(2026, 11, 1), date(2026, 11, 30))
    payroll.period_choice = "last_3_months"
    assert resolve_period(payroll, today) == (date(2026, 9, 1), date(2026, 11, 30))
    payroll.period_choice = "last_month"
    assert resolve_period(payroll, today) == (date(2026, 11, 1), date(2026, 11, 30))
    # A chosen custom range is left exactly as entered, and refused when it is not whole.
    payroll.period_choice = "custom"
    payroll.start_date, payroll.end_date = date(2026, 11, 5), date(2026, 11, 30)
    assert resolve_period(payroll, today) == (date(2026, 11, 5), date(2026, 11, 30))
    # Attendance month-to-date stays as it is.
    attendance = ReportSelection(report_type="attendance")
    assert resolve_period(attendance, today) == (date(2026, 12, 1), date(2026, 12, 6))
    attendance.period_choice = "last_3_months"
    assert resolve_period(attendance, today) == (date(2026, 10, 1), date(2026, 12, 6))


def test_reports_page_opens_payroll_on_the_last_complete_month(monkeypatch):
    engine = _route_client(monkeypatch)
    try:
        with TestClient(app) as client:
            page = client.get("/reports")
        assert page.status_code == 200
        # The form shows the period it will actually run: last month, not this month.
        assert 'name="period" value="last_month" checked' in page.text
        assert 'name="period" value="this_month" checked' not in page.text
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_partial_month_detail_is_written_in_the_page_language():
    """6 Dec 2026: the refusal was composed in Arabic before translation, so en and zh never translated it."""
    import re

    from app.main import _partial_month_detail

    arabic = re.compile("[\u0600-\u06ff]")
    assert _partial_month_detail(["2026-10", "2026-11"]) == (
        "تعذر إنشاء تقرير الرواتب: الشهر يجب أن يكون كاملًا. عدّل الفترة إلى شهور كاملة. "
        "الأشهر التي يجب أن تكون كاملة: 2026-10، 2026-11")
    english = _partial_month_detail(["2026-10", "2026-11"], "en")
    assert not arabic.search(english)
    assert english.endswith("2026-10, 2026-11")
    chinese = _partial_month_detail(["2026-10", "2026-11"], "zh")
    assert not arabic.search(chinese)
    assert chinese.endswith("2026-10、2026-11")


def test_the_advances_workbook_cells_sum_to_the_printed_total():
    """REP-1 in the workbook (reviewer, 9 Dec 2026): the cells held the exact piastre figures under a #,##0 display, so
    rows of 333.34 / 333.33 / 333.33 printed 333 each beside a total of 999 while Excel's own SUM returned 1,000. Every
    money cell holds the figure it prints now, so the column adds up to the total the sheet prints."""
    from io import BytesIO

    from openpyxl import load_workbook

    from app.report_builder import build_custom_workbook

    engine = _db()
    try:
        with Session(engine) as db:
            seeded = _seed(db)
            for amount in ("333.34", "333.33", "333.33"):
                db.add(AdvanceRequest(
                    employee_id=seeded["sara"].id, advance_type="regular", amount=Decimal(amount),
                    salary_basis=Decimal("7500"), request_date=date(2026, 11, 20),
                    payroll_month=date(2026, 11, 1), status="pending", reason="اختبار", created_by="admin",
                ))
            db.commit()
            selection = _november_selection(report_type="advances")
            result = build_report(db, selection)
            xlsx = build_custom_workbook(db, selection, language="en")
        printed_total = result.totals["amount"]
        workbook = load_workbook(BytesIO(xlsx))
        sheet = workbook.worksheets[0]
        rows = [list(row) for row in sheet.iter_rows()]
        header_row = next(index for index, row in enumerate(rows)
                          if any(str(cell.value or "").strip() == "Amount" for cell in row))
        column = next(index for index, cell in enumerate(rows[header_row])
                      if str(cell.value or "").strip() == "Amount")
        total_row = next(index for index in range(header_row + 1, len(rows))
                         if any(str(cell.value or "").strip() in ("Total", "الإجمالي") for cell in rows[index]))
        body = [row[column].value for row in rows[header_row + 1:total_row]]
        cells = [value for value in body if isinstance(value, (int, float)) and not isinstance(value, bool)]
        assert cells, body
        assert all(float(value) == int(value) for value in cells), cells
        assert Decimal(str(sum(cells))) == printed_total
        assert Decimal(str(rows[total_row][column].value)) == printed_total
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_comparison_rows_know_which_are_amounts_and_which_are_counts():
    """REP-2 (reviewer, 9 Dec 2026): the comparison rows printed every figure with thousands separators,
    so a count read as an amount - the PDF printed "1235" for attendance days while the page printed "1,235". Each row
    carries whether it is money, and the two formatters print accordingly."""
    from app.print_amounts import printed_pounds
    from app.report_builder import _fmt_count, _fmt_number

    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            payroll = build_report(db, _november_selection())
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    payroll_flags = {row[0]: row[4] for row in payroll.comparison["items"]}
    assert payroll_flags == {"المستحقات": True, "الخصومات": True, "الصافي": True, "الموظفون": False}
    # The two formatters the rows now choose between.
    assert _fmt_count(Decimal("1235")) == "1235"
    assert _fmt_number(printed_pounds(Decimal("12345.67"))) == "12,346"


def test_the_previous_period_column_is_a_printed_figure_too():
    """9 Dec 2026: the current column became the sum of the printed lines while the previous column stayed raw,
    so one comparison row showed two kinds of number. Both sides are printed pounds now."""
    from sqlalchemy import select

    from app.models import PayrollItem

    engine = _db()
    try:
        with Session(engine) as db:
            _seed(db)
            item = db.scalars(select(PayrollItem)).first()
            item.net_pay = Decimal("12000.45")
            db.commit()
            result = build_report(db, _november_selection())
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    money_rows = [row for row in result.comparison["items"] if row[4]]
    assert money_rows
    for row in money_rows:
        for value in (row[1], row[2]):
            assert Decimal(value) == Decimal(value).to_integral_value(), (row[0], value)
    like = result.comparison["like_for_like"]
    for key in ("continuing_current_net", "continuing_previous_net"):
        assert Decimal(like[key]) == Decimal(like[key]).to_integral_value(), (key, like[key])


def _actions_report_with(statuses):
    """A staff-actions report over a synthetic employee, one 100.50 reward per status given."""
    from app import report_builder as rb
    from app.models import CAIRO_TZ, Department, Employee, StaffAction

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine)
    dept = Department(name="Synthetic dept", active=True)
    db.add(dept); db.flush()
    employee = Employee(code="SYN-1", full_name="Synthetic employee", department_id=dept.id, position="Synthetic",
                        hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal(1),
                        daily_hours=Decimal(8))
    db.add(employee); db.flush()
    for status in statuses:
        db.add(StaffAction(employee_id=employee.id, kind="reward", category="financial_reward",
                           title=f"Synthetic {status} reward", is_financial=True, amount=Decimal("100.50"),
                           payroll_month=date(2026, 11, 1), reason="synthetic", status=status,
                           created_by="tester", acknowledgement_status="pending",
                           created_at=datetime(2026, 11, 5, 10, 0, tzinfo=CAIRO_TZ)))
    db.commit()
    selection = rb.ReportSelection(report_type=rb.REPORT_TYPE_STAFF_ACTIONS, period_choice="custom",
                                   start_date=date(2026, 11, 1), end_date=date(2026, 11, 30))
    return rb, db, selection


def test_the_actions_total_row_says_it_includes_drafts():
    """The total row adds up the rows on the sheet (drafts included) while the summary counts approved money only, so
    the page showed 202 and 101 side by side with nothing saying why (reviewer, 9 Dec 2026). The numbers
    stay; the label says what it holds."""
    rb, db, selection = _actions_report_with(("approved", "draft"))
    try:
        result = rb.build_report(db, selection)
        assert result.totals_label == "إجمالي الإجراءات المعروضة (يشمل المسودات)"
        assert result.totals["amount"] == 202
        book = load_workbook(BytesIO(rb.build_custom_workbook(db, selection)))
        values = [cell.value for row in book.active.iter_rows() for cell in row]
        assert "إجمالي الإجراءات المعروضة (يشمل المسودات)" in values
    finally:
        db.close()


def test_the_actions_total_row_keeps_the_plain_label_when_nothing_is_drafted():
    rb, db, selection = _actions_report_with(("approved",))
    try:
        result = rb.build_report(db, selection)
        assert result.totals_label is None
        assert result.totals["amount"] == 101
        book = load_workbook(BytesIO(rb.build_custom_workbook(db, selection)))
        values = [cell.value for row in book.active.iter_rows() for cell in row]
        assert "الإجمالي" in values and "إجمالي الإجراءات المعروضة (يشمل المسودات)" not in values
    finally:
        db.close()


def test_an_unrecorded_nationality_prints_as_not_recorded():
    """An empty nationality used to print "مصري" on the report, a claim the record does not make (review, 16 Dec 2026)."""
    from types import SimpleNamespace
    from app.report_builder import _nationality_label

    assert _nationality_label(SimpleNamespace(nationality=None)) == "غير مسجل"
    assert _nationality_label(SimpleNamespace(nationality="")) == "غير مسجل"
    assert _nationality_label(SimpleNamespace(nationality="egyptian")) == "مصري"
    assert _nationality_label(SimpleNamespace(nationality="foreign")) == "أجنبي"
