"""Item 8ج: the work-start receipt Word download from the employee screen.

Synthetic data only. In-memory SQLite with a real login, like test_forms_screens.
Pins: role guard (system_admin only), filled values from the employee record (never another
employee's), issue date = today (Cairo), start date = hire date, national-ID refusal, audit row,
no-store header, download filename, and the button's visibility rules.
"""
import re
import zipfile
from datetime import date as real_date
from decimal import Decimal
from io import BytesIO
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.forms_receipt import WorkStartReceiptData, receipt_filename
from app.main import app
from app.models import AdminAccount, AuditLog, Department, Employee
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Receipt-Test-Password-123!"
ROUTE = "/employees/{employee_id}/work-start-receipt.docx"


@pytest.fixture()
def receipt_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_employee_work_start_receipt.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        for name, role in (("receipt-admin", "system_admin"), ("receipt-finance", "finance"),
                           ("receipt-assistant", "assistant_manager")):
            db.add(AdminAccount(username=name, password_hash=hash_password(PASSWORD), active=True, role=role))
        department = Department(name="Receipt Test Department", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(code="MY-TEST-RCPT-1", full_name="Synthetic Receipt Employee", national_id="00000000000001",
                        department_id=department.id, position="Test Porter", hire_date=real_date(2024, 1, 2),
                        status="active", basic_salary=Decimal("5000.00"), daily_hours=Decimal("8")))
        db.add(Employee(code="MY-TEST-RCPT-2", full_name="Other Synthetic Employee", national_id="00000000000002",
                        department_id=department.id, position="Other Job", hire_date=real_date(2023, 6, 6),
                        status="active", basic_salary=Decimal("4000.00"), daily_hours=Decimal("8")))
        db.add(Employee(code="MY-TEST-RCPT-3", full_name="No Id Employee", national_id=None,
                        department_id=department.id, position="Test Job", hire_date=real_date(2025, 3, 3),
                        status="active", basic_salary=Decimal("3000.00"), daily_hours=Decimal("8")))
        db.commit()

    # Pin the issue date so a mutant that swaps date/start_date fails deterministically.
    monkeypatch.setattr("app.main.today_cairo", lambda: real_date(2026, 11, 30))

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as client:
            client.factory = factory
            yield client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def token(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def login(client, username="receipt-admin"):
    page = client.get("/login")
    response = client.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": token(page)},
                           follow_redirects=False)
    assert response.status_code == 303


def employee_id(client, code):
    with client.factory() as db:
        return db.scalar(select(Employee.id).where(Employee.code == code))


def document_xml(body: bytes) -> str:
    return zipfile.ZipFile(BytesIO(body)).read("word/document.xml").decode("utf-8")


def document_text(body: bytes) -> str:
    return "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", document_xml(body), re.S))


def document_paragraphs(body: bytes) -> list[str]:
    xml = document_xml(body)
    return ["".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S)) for p in re.findall(r"<w:p>.*?</w:p>", xml, re.S)]


def audit_rows(client):
    with client.factory() as db:
        return db.scalars(select(AuditLog).where(AuditLog.action == "work_start_receipt_downloaded")).all()


def test_download_is_the_filled_word_file_of_that_employee(receipt_client):
    client = receipt_client
    login(client)
    first = employee_id(client, "MY-TEST-RCPT-1")
    response = client.get(ROUTE.format(employee_id=first))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;") and "filename*=UTF-8''" in disposition
    assert quote("استلام عمل - ") in disposition and quote("Synthetic Receipt Employee") in disposition
    assert response.headers["cache-control"] == "no-store"
    text = document_text(response.content)
    assert "{{" not in text
    for value in ("Synthetic Receipt Employee", "Test Porter", "00000000000001", "02/01/2024", "30/11/2026"):
        assert value in text
    # kills the mutant that fills from the wrong employee
    assert "Other Synthetic Employee" not in text and "2023-06-06" not in text
    # kills the mutant that swaps the issue date and the start date: each date must sit in
    # its own context (its label line and the acknowledgment sentence), on both sheets
    paragraphs = document_paragraphs(response.content)
    assert "التاريخ: 30/11/2026" in paragraphs
    assert "日期: 30/11/2026" in paragraphs
    assert any("باشرت العمل في الفندق بتاريخ 02/01/2024" in p for p in paragraphs)
    assert any("已于 02/01/2024 在酒店" in p for p in paragraphs)
    assert "التاريخ: 2024-01-02" not in paragraphs
    assert not any("بتاريخ 2026-11-30" in p for p in paragraphs)
    # rendering is deterministic: a second download of the same record is byte-identical
    assert client.get(ROUTE.format(employee_id=first)).content == response.content


def test_download_writes_one_audit_row_without_personal_data(receipt_client):
    client = receipt_client
    login(client)
    first = employee_id(client, "MY-TEST-RCPT-1")
    assert client.get(ROUTE.format(employee_id=first)).status_code == 200
    rows = audit_rows(client)
    assert len(rows) == 1
    row = rows[0]
    assert row.actor == "receipt-admin" and row.entity_type == "employee" and row.entity_id == str(first)
    assert not row.new_value or "Synthetic" not in row.new_value


@pytest.mark.parametrize("username", ["receipt-assistant"])
def test_other_roles_are_refused(receipt_client, username):
    client = receipt_client
    login(client, username)
    first = employee_id(client, "MY-TEST-RCPT-1")
    assert client.get(ROUTE.format(employee_id=first)).status_code == 403
    assert audit_rows(client) == []


def test_finance_issues_the_receipt_like_hr(receipt_client):
    """Decision 25 (Mo, 3 Dec 2026 12:59 "1"): finance writes like HR, so the receipt route is open to finance."""
    client = receipt_client
    login(client, "receipt-finance")
    first = employee_id(client, "MY-TEST-RCPT-1")
    assert client.get(ROUTE.format(employee_id=first)).status_code == 200


def test_unauthenticated_is_refused(receipt_client):
    first = employee_id(receipt_client, "MY-TEST-RCPT-1")
    assert receipt_client.get(ROUTE.format(employee_id=first)).status_code == 401


def test_missing_national_id_is_a_clear_refusal_not_a_file(receipt_client):
    client = receipt_client
    login(client)
    third = employee_id(client, "MY-TEST-RCPT-3")
    expected = {"ar": "لا يمكن إصدار إيصال استلام العمل قبل تسجيل الرقم القومي للموظف.",
                "en": "The work-start receipt cannot be issued before the employee's national ID is recorded.",
                "zh": "无法在登记员工身份证号之前开具到岗确认表。"}
    for language, detail in expected.items():
        client.cookies.set("my_hr_language", language)
        response = client.get(ROUTE.format(employee_id=third))
        assert response.status_code == 400
        assert response.json()["detail"] == detail
        assert "content-disposition" not in response.headers
    assert audit_rows(client) == []


def test_unknown_employee_is_404(receipt_client):
    client = receipt_client
    login(client)
    assert client.get(ROUTE.format(employee_id=999999)).status_code == 404


def test_button_only_for_hr_and_finance_and_only_with_national_id(receipt_client):
    client = receipt_client
    first, third = employee_id(client, "MY-TEST-RCPT-1"), employee_id(client, "MY-TEST-RCPT-3")
    link = ROUTE.format(employee_id=first)
    login(client)
    page = client.get("/employees")
    assert page.status_code == 200
    assert link in page.text  # enabled for an employee with a national ID
    assert ROUTE.format(employee_id=third) not in page.text  # disabled span instead, no link
    assert "سجّل الرقم القومي أولًا لإصدار إيصال استلام العمل." in page.text
    client.cookies.clear()
    login(client, "receipt-finance")
    page = client.get("/employees")
    assert page.status_code == 200
    assert link in page.text  # decision 25 (Mo, 3 Dec 2026 12:59 "1"): finance writes like HR
    client.cookies.clear()
    login(client, "receipt-assistant")
    assert client.get(link).status_code == 403


def test_receipt_filename_is_sanitized():
    data = WorkStartReceiptData("2026-01-01", 'موظف/اختبار:اسم', "وظيفة", "0", "2026-01-02")
    name = receipt_filename(data)
    assert name.startswith("استلام عمل - ") and name.endswith(".docx")
    assert "/" not in name and ":" not in name
    assert receipt_filename(WorkStartReceiptData("2026-01-01", "  ", "وظيفة", "0", "2026-01-02")) == "استلام عمل - موظف.docx"
