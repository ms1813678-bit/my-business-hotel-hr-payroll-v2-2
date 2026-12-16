"""Employees page: list-first layout with the add form in a modal (round-2 UI).

The rendered add form must keep every field and actually submit when driven
by its own parsed action/inputs; the modal toggle is system-admin-only; the
same payload without CSRF is rejected.
"""
import re
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from datetime import date

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, Branch, Department, Employee, EmployeeCodeCounter, LeaveType
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

ADMIN_PW = "Emp-Modal-Admin-Pass-123!"
FINANCE_PW = "Emp-Modal-Finance-Pass-123!"

ADD_FIELDS = {
    "full_name", "nationality", "national_id", "passport_number", "phone",
    "address", "department_id", "branch_id", "position", "hire_date",
    "probation_start_date", "probation_end_date", "previous_service_years",
    "previous_service_as_of", "basic_salary", "daily_hours", "fingerprint_id", "photo",
}


class _FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self._current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self._current = {"action": attrs.get("action", ""), "method": attrs.get("method", "get").lower(), "inputs": {}}
        elif tag in ("input", "select", "textarea") and self._current is not None:
            name = attrs.get("name")
            if name:
                self._current["inputs"][name] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form" and self._current is not None:
            self.forms.append(self._current)
            self._current = None


@pytest.fixture()
def emp_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_employees_form_flow.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        dept = Department(name="قسم الموظفين", active=True)
        db.add(dept)
        db.flush()
        db.add_all([
            AdminAccount(username="emp-admin", password_hash=hash_password(ADMIN_PW),
                         display_name="مدير الموظفين", role="system_admin", active=True),
            AdminAccount(username="emp-finance", password_hash=hash_password(FINANCE_PW),
                         display_name="مالي", role="finance", active=True),
            Branch(name="فرع أساسي", active=True, department_id=dept.id),
            EmployeeCodeCounter(id=1, last_number=0),
            LeaveType(code="ANNUAL", name_ar="سنوية", name_en="Annual", is_paid=True),
        ])
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as client:
            client.test_session_factory = factory
            yield client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def _login(client, username, password):
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": _csrf(page)},
        follow_redirects=False,
    )
    assert response.status_code == 303


def _add_form(response):
    parser = _FormParser()
    parser.feed(response.text)
    for form in parser.forms:
        if form["action"] == "/employees" and form["method"] == "post":
            return form
    raise AssertionError(f"no rendered POST form for /employees: {[(f['method'], f['action']) for f in parser.forms]}")


def test_add_form_lives_in_modal_with_all_fields(emp_client):
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    page = client.get("/employees")
    assert page.status_code == 200
    assert 'id="add-employee-toggle"' in page.text, "checkbox toggle renders"
    assert 'for="add-employee-toggle"' in page.text, "open button renders"
    assert "إضافة موظف" in page.text
    assert "employee-modal" in page.text, "modal container renders"
    form = _add_form(page)
    missing = ADD_FIELDS - set(form["inputs"])
    assert not missing, f"rendered add form lost fields: {missing}"
    assert form["inputs"].get("csrf_token"), "csrf hidden input renders"


def test_rendered_add_form_submits(emp_client):
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    page = client.get("/employees")
    form = _add_form(page)
    payload = {k: v for k, v in form["inputs"].items()}
    payload.update({
        "full_name": "موظف عبر النموذج",
        "full_name_latin": "Form Employee",   # optional: filled from the Arabic name when left empty
        "nationality": "egyptian",
        "department_id": "1",
        "branch_id": "1",
        "position": "Reception",   # job titles are English only
        "hire_date": "2026-01-15",
        "basic_salary": "5500",
        "daily_hours": "8",
    })
    response = client.post(form["action"], data=payload, follow_redirects=False)
    assert response.status_code == 303, response.text[:300]
    with client.test_session_factory() as db:
        created = db.scalar(select(Employee).where(Employee.full_name == "موظف عبر النموذج"))
        assert created is not None
        assert created.position == "Reception"


def test_modal_shown_to_finance_and_post_needs_csrf(emp_client):
    """Decision 25 (finance writes like HR; wording choice 3 at 15:44 on 3 Dec): the add-employee modal renders for finance; a forged CSRF post is still refused."""
    client = emp_client
    _login(client, "emp-finance", FINANCE_PW)
    page = client.get("/employees")
    assert page.status_code == 200
    assert "add-employee-toggle" in page.text, "modal toggle renders for finance"
    response = client.post(
        "/employees",
        data={"csrf_token": "forged", "full_name": "محاولة", "department_id": "1",
              "position": "x", "hire_date": "2026-01-01", "basic_salary": "1",
              "daily_hours": "8"},
        follow_redirects=False,
    )
    assert response.status_code in (400, 403)


def test_add_form_without_csrf_rejected(emp_client):
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    page = client.get("/employees")
    form = _add_form(page)
    payload = {k: v for k, v in form["inputs"].items() if k != "csrf_token"}
    payload.update({
        "full_name": "بدون رمز",
        "department_id": "1",
        "position": "استقبال",
        "hire_date": "2026-01-15",
        "basic_salary": "5500",
        "daily_hours": "8",
    })
    response = client.post(form["action"], data=payload, follow_redirects=False)
    assert response.status_code in (400, 403)
    with client.test_session_factory() as db:
        assert db.scalar(select(Employee).where(Employee.full_name == "بدون رمز")) is None


def _salary_payload(form, name, salary):
    payload = {k: v for k, v in form["inputs"].items()}
    payload.update({"full_name": name, "nationality": "egyptian", "department_id": "1", "branch_id": "1",
                    "position": "Reception", "hire_date": "2026-01-15", "basic_salary": salary, "daily_hours": "8"})
    return payload


def test_basic_salary_is_limited_to_one_million_on_create(emp_client):
    """Mo approved the maximum basic salary on 6 Dec 2026 : 1,000,000 EGP; zero stays refused."""
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    form = _add_form(client.get("/employees"))
    for index, salary in enumerate(("1000000.01", "5000000", "0"), start=1):
        name = f"موظف الحد {index}"
        response = client.post(form["action"], data=_salary_payload(form, name, salary), follow_redirects=False)
        assert response.status_code == 400, (salary, response.status_code)
        with client.test_session_factory() as db:
            assert db.scalar(select(Employee).where(Employee.full_name == name)) is None
    ok = client.post(form["action"], data=_salary_payload(form, "موظف عند الحد", "1000000"), follow_redirects=False)
    assert ok.status_code == 303, ok.text[:200]


def test_basic_salary_limit_helper():
    from decimal import Decimal
    from app.employee_limits import MAX_BASIC_SALARY, basic_salary_out_of_range
    assert MAX_BASIC_SALARY == Decimal("1000000")
    assert not basic_salary_out_of_range(Decimal("1000000"))
    assert not basic_salary_out_of_range(Decimal("0.01"))
    for bad in ("0", "-1", "1000000.01"):
        assert basic_salary_out_of_range(Decimal(bad))


def _add_employee(client, form, **overrides):
    payload = dict(form["inputs"])
    payload.update({
        "full_name": "موظف خدمة سابقة", "nationality": "egyptian", "department_id": "1", "branch_id": "1",
        "position": "Reception", "hire_date": "2026-01-15", "basic_salary": "5500", "daily_hours": "8",
        # the rendered form carries one submission key; a second employee needs its own, or the key dedupes the post
        "submission_key": "",
    })
    payload.update(overrides)
    return client.post(form["action"], data=payload, follow_redirects=False)


def test_previous_service_is_optional_and_stored_with_its_date(emp_client):
    """the queue item 1 (8 Dec 2026): the previous service is optional and carries the date it was recorded."""
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    form = _add_form(client.get("/employees"))
    assert _add_employee(client, form, previous_service_years="7", previous_service_as_of="2019-03-01").status_code == 303
    assert _add_employee(client, form, full_name="موظف بلا خدمة سابقة").status_code == 303
    with client.test_session_factory() as db:
        stored = db.scalar(select(Employee).where(Employee.full_name == "موظف خدمة سابقة"))
        assert (stored.previous_service_years, stored.previous_service_as_of) == (7, date(2019, 3, 1))
        blank = db.scalar(select(Employee).where(Employee.full_name == "موظف بلا خدمة سابقة"))
        assert (blank.previous_service_years, blank.previous_service_as_of) == (None, None)


def test_previous_service_refuses_a_bad_year_or_a_year_without_its_date(emp_client):
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    form = _add_form(client.get("/employees"))
    assert _add_employee(client, form, previous_service_years="abc", previous_service_as_of="2019-03-01").status_code == 400
    assert _add_employee(client, form, previous_service_years="-2", previous_service_as_of="2019-03-01").status_code == 400
    assert _add_employee(client, form, previous_service_years="7").status_code == 400
    assert _add_employee(client, form, previous_service_years="7", previous_service_as_of="not-a-date").status_code == 400


def test_the_two_entitlement_flags_are_gone_from_the_form(emp_client):
    """9 Dec 2026: the disability category and hazardous work are removed from this version, so the form no
    longer asks for them and a posted value is ignored instead of stored."""
    client = emp_client
    _login(client, "emp-admin", ADMIN_PW)
    form = _add_form(client.get("/employees"))
    assert not ({"disability_category", "hazardous_work"} & set(form["inputs"]))
    assert _add_employee(client, form, full_name="موظف بعلمين", disability_category="on",
                         hazardous_work="on").status_code == 303
    with client.test_session_factory() as db:
        stored = db.scalar(select(Employee).where(Employee.full_name == "موظف بعلمين"))
        assert (stored.disability_category, stored.hazardous_work) == (False, False)


def test_an_existing_legacy_arabic_job_title_saves_unchanged(emp_client):
    """A title stored in Arabic before the English-only rule must not be re-validated until someone changes it.

    The edit form shows the stored title, so a manager saving the employee without touching it posts that same Arabic
    text back. Refusing it would make every employee hired before the rule unsaveable (review I7, 16 Dec 2026), and the
    other half of the rule still holds: a title that IS changed must be English.
    """
    from decimal import Decimal

    _login(emp_client, "emp-admin", ADMIN_PW)
    with emp_client.test_session_factory() as db:
        dep = db.scalar(select(Department))
        emp = Employee(code="LEG-0001", full_name="سامي قديم", department_id=dep.id, position="موظف استقبال",
                       hire_date=date(2025, 1, 1), status="active",
                       basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(emp)
        db.commit()
        eid, dep_id = emp.id, dep.id
    token = _csrf(emp_client.get("/employees"))
    saved = emp_client.post(f"/employees/{eid}/edit", follow_redirects=False, data={
        "csrf_token": token, "full_name": "سامي قديم", "department_id": str(dep_id),
        "position": "موظف استقبال", "basic_salary": "5000", "daily_hours": "8",
        "effective_date": "2026-11-01", "reason": "saving the record as it stands"})
    assert saved.status_code in (303, 200), saved.text[:300]
    with emp_client.test_session_factory() as db:
        assert db.get(Employee, eid).position == "موظف استقبال"

    changed = emp_client.post(f"/employees/{eid}/edit", follow_redirects=False, data={
        "csrf_token": token, "full_name": "سامي قديم", "department_id": str(dep_id),
        "position": "موظف استقبال جديد", "basic_salary": "5000", "daily_hours": "8",
        "effective_date": "2026-11-01", "reason": "changing the title"})
    assert changed.status_code == 400
    with emp_client.test_session_factory() as db:
        assert db.get(Employee, eid).position == "موظف استقبال"
