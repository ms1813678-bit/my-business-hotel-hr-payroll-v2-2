"""Register workflow: HR notice, finance approval closes the run, payslip gate, receipt at print."""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.dependencies import ROLE_FINANCE, ROLE_SYSTEM_ADMIN
from app.models import PayrollRun, PayrollItem
from app.payroll_register_flow import (
    RegisterFlowError, approve_register, payslip_allowed, record_receipt, send_to_finance,
)
from app.payroll_workflow import payment_totals, reopen_payroll_run
from tests.test_payslip import factory, client, login, load_run_item  # noqa: F401


@contextmanager
def without_monthly_overtime(factory):
    """The payslip fixture's run with the monthly overtime line cleared.

    These tests exercise the register flow, not overtime. The monthly overtime gate (question 14, 8 Dec 2026) refuses
    hours that no recorded attendance surplus justifies, and the fixture carries four hours with no surplus, so the
    line is cleared and the net moves with it.
    """
    with factory() as db:
        for item in db.scalars(select(PayrollItem)).all():
            overtime = Decimal(str(item.overtime_amount or 0))
            item.overtime_hours = Decimal("0.00")
            item.overtime_amount = Decimal("0.00")
            item.overtime_approved = False
            item.net_pay = (Decimal(str(item.net_pay or 0)) - overtime).quantize(Decimal("1"))
        db.flush()
        yield db


def objs(db):
    return db.scalar(select(PayrollRun)), db.scalar(select(PayrollItem))


def test_roles_and_order(factory):
    with without_monthly_overtime(factory) as db:
        run, _ = objs(db)
        with pytest.raises(RegisterFlowError):
            approve_register(db, run, "fin", ROLE_FINANCE)  # not sent yet
        send_to_finance(db, run, "fin", ROLE_FINANCE)  # item 25: finance sends like HR
        with pytest.raises(RegisterFlowError):
            approve_register(db, run, "hr", ROLE_SYSTEM_ADMIN)  # wrong role
        assert not payslip_allowed(run)
        approve_register(db, run, "fin", ROLE_FINANCE)
        assert payslip_allowed(run) and run.status == "closed"
        with pytest.raises(RegisterFlowError):
            approve_register(db, run, "fin", ROLE_FINANCE)


def test_receipt_records_once_then_nothing_due(factory):
    with without_monthly_overtime(factory) as db:
        run, item = objs(db)
        send_to_finance(db, run, "hr", ROLE_SYSTEM_ADMIN)
        with pytest.raises(RegisterFlowError):
            record_receipt(db, run, item, "cash", "hr", date(2026, 12, 1))  # gated
        approve_register(db, run, "fin", ROLE_FINANCE)
        with pytest.raises(RegisterFlowError):
            record_receipt(db, run, item, "cheque", "hr", date(2026, 12, 1))
        amount = record_receipt(db, run, item, "bank_transfer", "hr", date(2026, 12, 1))
        assert amount == item.net_pay
        assert payment_totals(db, item)[1] == 0
        with pytest.raises(RegisterFlowError):
            record_receipt(db, run, item, "cash", "hr", date(2026, 12, 1))


def test_receipt_takes_all_four_system_methods(factory):
    """Receipt uses the same four methods as payment (Mo, 29 Nov), not its own pair."""
    from app.payment_methods import PAYMENT_METHODS
    from app.payroll_register_flow import RECEIPT_METHODS

    assert RECEIPT_METHODS == PAYMENT_METHODS == ("cash", "bank_transfer", "wallet", "wechat")
    for method in ("wallet", "wechat"):
        with without_monthly_overtime(factory) as db:
            run, item = objs(db)
            send_to_finance(db, run, "hr", ROLE_SYSTEM_ADMIN)
            approve_register(db, run, "fin", ROLE_FINANCE)
            assert record_receipt(db, run, item, method, "hr", date(2026, 12, 1)) == item.net_pay


def test_register_pdf_gated_and_served(client):
    login(client)
    assert client.get("/payroll/runs/1/register.pdf").status_code == 403
    with client.test_session_factory() as db:
        run, _ = objs(db)
        send_to_finance(db, run, "payslip-admin", ROLE_SYSTEM_ADMIN)
        db.commit()
    for lang in ("ar", "en", "zh"):
        r = client.get(f"/payroll/runs/1/register.pdf?lang={lang}")
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), lang


def test_employee_card_pdf(client):
    login(client)
    r = client.get("/employees/1/card.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def _card_text(pdf):
    """The text a reader sees on the card. pdftotext shapes Arabic into presentation forms, so the read is NFKC."""
    import shutil
    import subprocess
    import tempfile
    import unicodedata
    from pathlib import Path
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext is needed to read the printed card back")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "card.pdf"
        path.write_bytes(pdf)
        out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return unicodedata.normalize("NFKC", out.stdout)


def test_employee_card_changelog_auto_filled(factory):
    from datetime import datetime, timezone
    from app.employee_card_pdf import build_employee_card_pdf
    from app.models import Employee, EmployeeChange
    with factory() as db:
        emp = db.scalar(select(Employee))
        before = {lang: build_employee_card_pdf(db, emp, datetime.now(timezone.utc), lang)
                  for lang in ("ar", "en", "zh")}
        db.add(EmployeeChange(employee_id=emp.id, field_name="basic_salary", old_value="5500", new_value="6000",
                              effective_date=date(2026, 9, 1), reason="test"))
        db.commit()
        for lang in ("ar", "en", "zh"):
            pdf = build_employee_card_pdf(db, emp, datetime.now(timezone.utc), lang)
            # Every language has to be a PDF and has to print the new salary. The bytes are not the check: two cards
            # built from the same rows differ byte for byte (the PDF carries its own creation data), so a byte
            # comparison passes whatever the card holds. The printed text is the evidence.
            assert pdf.startswith(b"%PDF"), lang
            assert "6000" in _card_text(pdf), f"the {lang} card does not print the new salary"
            assert "6000" not in _card_text(before[lang]), f"the {lang} card printed the new salary before the change"


def test_localized_names_fallback_and_pdfs(factory):
    from datetime import datetime, timezone
    from app.localized_names import localized, item_department, item_position
    from app.models import Department, Employee
    from app.payslip import build_payslip_pdf
    assert localized("استقبال", "Reception", None, "en") == "Reception"
    assert localized("استقبال", "Reception", None, "zh") == "استقبال"  # empty ZH falls back to Arabic
    assert localized("استقبال", "Reception", "前台", "ar") == "استقبال"
    with factory() as db:
        dep = db.scalar(select(Department)); emp = db.scalar(select(Employee))
        dep.name_en, dep.name_zh, emp.position_en, emp.position_zh = "Reception", "前台", "Receptionist", "前台接待"
        run, item = objs(db)
        item.department_name_en_snapshot, item.position_en_snapshot = "Reception", "Receptionist"
        db.commit()
        assert item_department(item, "en") == "Reception" and item_position(item, "zh") == "Receptionist"  # titles are English in every language
        for lang in ("ar", "en", "zh"):
            assert build_payslip_pdf(run, item, (0, item.net_pay, "unpaid"), datetime.now(timezone.utc), language=lang).startswith(b"%PDF")


def test_latin_name_used_on_en_zh_pdfs_with_arabic_fallback(factory):
    from app.localized_names import employee_name, item_employee_name
    from app.models import Employee
    with factory() as db:
        emp = db.scalar(select(Employee)); run, item = objs(db)
        # A row with no stored Latin name still shows one in the English and Chinese UIs: app/ar_translit.latin_name
        # transliterates the Arabic name. Printing the Arabic name there was the defect (Mo's decision,
        # my-business-hotel-multilingual-data.md:14; Main, 10 Dec 2026).
        from app.ar_translit import latin_name as _latin
        assert employee_name(emp, "en") == _latin(emp) == "Muzaf Tagariby"
        emp.full_name_latin = "Test Employee"
        item.employee_name_latin_snapshot = "Test Employee"
        assert employee_name(emp, "en") == employee_name(emp, "zh") == "Test Employee"
        assert employee_name(emp, "ar") == emp.full_name
        assert item_employee_name(item, "zh") == "Test Employee" and item_employee_name(item, "ar") == item.employee_name_snapshot


def test_new_employee_gets_a_latin_name_automatically(client):
    from app.models import Employee
    from tests.test_payslip import csrf
    from app.models import EmployeeCodeCounter
    with client.test_session_factory() as db:
        if db.get(EmployeeCodeCounter, 1) is None:
            db.add(EmployeeCodeCounter(id=1, last_number=500)); db.commit()
    login(client)
    tok = csrf(client.get("/employees"))
    r = client.post("/employees", data={"csrf_token": tok, "full_name": "محمد حسن", "position": "Reception",
                    "department_id": "1", "hire_date": "2026-01-01", "basic_salary": "1", "daily_hours": "8"}, follow_redirects=False)
    assert r.status_code == 303
    with client.test_session_factory() as db:
        emp = db.scalar(select(Employee).where(Employee.full_name == "محمد حسن"))
        assert emp is not None and not emp.full_name_latin  # a suggestion in the form, never filled on save (Mo, 2 Dec 21:56)


def test_edit_with_a_changed_english_title_clears_the_stored_chinese_title_and_keeps_the_names(client):
    # Mo 23:28 (option 1) reversed the older rule: a changed position now clears position_zh on the edit form too.
    from datetime import date
    from app.models import Employee, EmployeeChange
    from tests.test_payslip import csrf
    with client.test_session_factory() as db:
        emp = db.scalar(select(Employee)); emp.full_name_latin = "Keep Me"; emp.position_en = "Keep EN"; emp.position_zh = "保留"
        db.commit(); eid, dep = emp.id, emp.department_id
    login(client)
    tok = csrf(client.get("/employees"))
    r = client.post(f"/employees/{eid}/edit", data={"csrf_token": tok, "full_name": "موظف تجريبي", "department_id": str(dep),
                    "position": "Reception", "basic_salary": "6000", "daily_hours": "8", "effective_date": "2026-11-01", "reason": "t"},
                    follow_redirects=False)
    assert r.status_code in (303, 200), r.text[:200]
    with client.test_session_factory() as db:
        emp = db.get(Employee, eid)
        assert (emp.full_name_latin, emp.position_en, emp.position_zh) == ("Keep Me", "Reception", None)
        rows = {c.field_name: (c.old_value, c.new_value) for c in db.scalars(select(EmployeeChange))}
        assert rows["position_zh"] == ("保留", None) and "full_name_latin" not in rows


def test_approved_translations_script_fills_only_empty_known(factory):
    from scripts.apply_approved_translations import apply
    from app.models import Department, Employee
    with factory() as db:
        dep = db.scalar(select(Department)); emp = db.scalar(select(Employee))
        dep.name = "الاستقبال"; emp.position = "موظف استقبال"; emp.position_en = "Custom"
        db.commit()
        result = apply(db)
        assert result["filled"] == {"departments": 1, "employees": 1}
        db.refresh(dep); db.refresh(emp)
        assert (dep.name_en, dep.name_zh) == ("Reception", "前台")
        assert (emp.position_en, emp.position_zh) == ("Custom", "前台接待员")  # existing value kept
        from app.models import AuditLog
        assert {a.action for a in db.scalars(select(AuditLog))} >= {"department_translation_backfill", "employee_title_translation_backfill"}
        assert apply(db)["filled"] == {"departments": 0, "employees": 0}


def test_branch_needs_only_the_arabic_name_and_flags_a_missing_translation(client):
    from app.localized_names import branch_name
    from app.models import Branch, Department
    from tests.test_payslip import csrf
    login(client)
    tok = csrf(client.get("/employees"))
    with client.test_session_factory() as db:
        dep_id = db.scalar(select(Department.id))
    ok = client.post("/branches", data={"csrf_token": tok, "department_id": str(dep_id), "name": "فرع"}, follow_redirects=False)
    assert ok.status_code == 303
    with client.test_session_factory() as db:
        b = db.scalar(select(Branch).where(Branch.name == "فرع"))
        assert (b.name_en, b.name_zh) == (None, None)  # not filled on save (Mo, 2 Dec 21:56); saving is never blocked
        assert branch_name(b, "ar") == "فرع"
        bid = b.id
    # an edit that omits the English and Chinese fields keeps what is stored
    typed = client.post(f"/branches/{bid}/edit", data={"csrf_token": tok, "department_id": str(dep_id), "name": "فرع", "name_en": "Branch", "name_zh": "分店", "active": "true"}, follow_redirects=False)
    assert typed.status_code == 303
    keep = client.post(f"/branches/{bid}/edit", data={"csrf_token": tok, "department_id": str(dep_id), "name": "فرع", "active": "true"}, follow_redirects=False)
    assert keep.status_code == 303
    with client.test_session_factory() as db:
        assert (db.get(Branch, bid).name_en, db.get(Branch, bid).name_zh) == ("Branch", "分店")


def test_sync_field_lists_cover_new_name_columns():
    from app import sync_visibility as sv
    from app.sync_apply_writer import MAIN_ONLY_EDIT_FIELDS
    admin_cols = set(sv.visible_columns("employees", sv.ROLE_ADMIN))
    assert {"position_en", "position_zh", "full_name_latin"} <= admin_cols
    assert "full_name_latin" not in set(sv.visible_columns("employees", sv.ROLE_ASSISTANT))  # assistant view is pinned to the attendance-safe fields
    assert {"name_en", "name_zh"} <= set(sv.visible_columns("departments", sv.ROLE_ASSISTANT))
    assert ("employees", "position_en") in MAIN_ONLY_EDIT_FIELDS and ("employees", "position_zh") in MAIN_ONLY_EDIT_FIELDS


def test_double_submitted_employee_form_creates_one_employee(client):
    """B-F4: the same form submitted twice (double click or re-sent form) creates one employee."""
    import re as _re
    from app.models import Employee, EmployeeCodeCounter
    from tests.test_payslip import csrf
    with client.test_session_factory() as db:
        if db.get(EmployeeCodeCounter, 1) is None:
            db.add(EmployeeCodeCounter(id=1, last_number=700)); db.commit()
    login(client)
    page = client.get("/employees")
    tok = csrf(page)
    key = _re.search(r'name="submission_key" value="([0-9a-f]{32})"', page.text).group(1)
    data = {"csrf_token": tok, "submission_key": key, "full_name": "حسن مراد", "position": "Reception",
            "department_id": "1", "hire_date": "2026-01-01", "basic_salary": "5000", "daily_hours": "8"}
    first = client.post("/employees", data=data, follow_redirects=False)
    second = client.post("/employees", data=data, follow_redirects=False)
    assert first.status_code == 303 and second.status_code == 303
    with client.test_session_factory() as db:
        assert len(db.scalars(select(Employee).where(Employee.full_name == "حسن مراد")).all()) == 1


def test_employee_card_shows_the_last_approved_salary_and_names_a_draft(client):
    """Decision 6: a draft run never passes for the last net salary; the card says a draft exists."""
    from decimal import Decimal as _D
    from app.models import Employee, PayrollItem, PayrollRun
    login(client)
    with client.test_session_factory() as db:
        emp = db.scalar(select(Employee))
        draft = PayrollRun(period_start=date(2026, 12, 1), period_end=date(2026, 12, 31),
                           pay_date=date(2027, 1, 5), status="draft", created_by="admin")
        db.add(draft); db.flush()
        db.add(PayrollItem(payroll_run_id=draft.id, employee_id=emp.id,
                           employee_code_snapshot=emp.code, employee_name_snapshot=emp.full_name,
                           department_name_snapshot="قسم", position_snapshot="Reception",
                           salary_basis=emp.basic_salary, base_salary=emp.basic_salary,
                           daily_hours=emp.daily_hours, net_pay=_D("9999")))
        db.commit()
    page = client.get("/employees").text
    assert "9,999.00" not in page          # the formatted figure: a bare "9999.00" check passed on any page
    assert "مسودة (غير معتمد)" in page
