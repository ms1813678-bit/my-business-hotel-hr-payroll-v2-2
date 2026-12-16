"""Items 47/48/50: upload picker labels, review-status and department display
localization, and visible day/month/year date examples."""
import re
from pathlib import Path

from app.audit_display import STATUS_LABELS_AR
from app.i18n import translate_html, translate_text


def test_ready_for_review_and_under_review_have_arabic_labels():
    assert STATUS_LABELS_AR["ready_for_review"] == "جاهزة للاعتماد"
    assert STATUS_LABELS_AR["under_review"] == "قيد المراجعة"


def test_review_status_labels_localize_to_en_and_zh():
    assert translate_text("جاهزة للاعتماد", "en") == "Ready for Approval"
    assert translate_text("جاهزة للاعتماد", "zh") == "待批准"
    assert translate_text("قيد المراجعة", "en") == "Under Review"
    assert translate_text("قيد المراجعة", "zh") == "审核中"


def test_upload_picker_labels_localize():
    rendered = translate_html(
        '<html lang="ar"><body><label class="file-picker-btn">اختر الملف</label>'
        '<span class="file-picker-name">لم يُختر ملف بعد</span></body></html>',
        "en",
    )
    assert "Choose File" in rendered
    assert "No file chosen yet" in rendered


def test_known_department_names_localize_display_only():
    assert translate_text("الاستقبال", "en") == "Reception"
    assert translate_text("الأمن", "en") == "Security"
    assert translate_text("التدبير المنزلي", "en") == "Housekeeping"
    assert translate_text("الاستقبال", "zh") == "前台"
    # Unknown custom names fall back to the stored name, never mutated.
    assert translate_text("قسم مخصص جديد", "en") == "قسم مخصص جديد"


def test_file_picker_widget_present_on_upload_pages():
    base = Path("app/templates/base.html").read_text(encoding="utf-8")
    assert "/static/file-picker.js" in base
    for page in ("attendance_import.html", "security_roster.html", "employees.html"):
        text = Path("app/templates", page).read_text(encoding="utf-8")
        assert "file-picker-input" in text and "اختر الملف" in text


def test_date_picker_shows_day_month_year_example_placeholder():
    js = Path("app/static/date-picker.js").read_text(encoding="utf-8")
    assert "25/10/2026" in js
    assert "DD/MM/YYYY" in js
    assert "PLACEHOLDER_TEXT" in js


# A stored timestamp printed raw is developer text: the departments page showed
# `2026-12-10T05:02:28+02:00` next to "open the review" until this gate, and the experience certificate printed
# `2023-03-01` inside a sentence while every other date on the program reads `01/03/2023`.
# A value inside a tag attribute (a date input's value/min, a link's query string) is machine-facing and stays raw:
# that is the shape the browser and the server both need, and formatting it there breaks the form.
# A name that carries one of these is a measure, not a date, whatever period word it also carries.
_COUNT_PARTS = {"count", "counts", "days", "hours", "minutes", "number", "total", "rate", "percent"}
_HELPER_KEY = re.compile(r"^field_hint\(")
_URL_VALUE = re.compile(r"\|\s*urlencode\b")
# Recorded exclusions, by kind, each with the reason it is not a date on a screen. The second test fails when a
# recorded exclusion stops occurring, so a dead exception cannot keep guarding itself.
# A pattern-shaped excuse let `{{ x.paid_on if x.paid_on else '-' }}`, `{{ row.get('paid_on') }}` and a
# strftime with any format walk past the gate. Each place that is not a date is named
# here by file and line, and the gate fails if one of them stops being flagged.
_UNFORMATTED_BY_LINE = {
    ("ai.html", 138): "a label choice over field keys, prints words",
    ("ai.html", 141): "a label choice over field keys, prints words",
    ("leave.html", 77): "a leave year number, prints four digits",
    ("leave_carry_grant.html", 4): "a source year number, prints four digits",
    ("leave_carry_grant.html", 7): "a source and target year number, prints four digits",
    ("leave_carry_grant.html", 8): "a target year number, prints four digits",
    ("leave_departments.html", 9): "a dict lookup turning a day kind into its label, prints words",
    ("leave_month_earning.html", 8): "a policy year number, prints four digits",
    ("leave_month_review.html", 11): "a dict lookup turning a day kind into its label, prints words",
    ("leave_policies.html", 11): "a policy year number, prints four digits",
    ("leave_zero_decision.html", 11): "a leave type label and a source year number, prints words and four digits",
}
_RECORDED_EXCLUSIONS = {
    "helper key": "field_hint('screen','field') returns a hint key, not a date",
    "url value": "a urlencode()d filter value is a query parameter, not text on a screen",
}


def _inside_tag_attribute(text, start):
    return text.rfind("<", 0, start) > text.rfind(">", 0, start)


def _raw_timestamp_prints():
    """Every `{{ ... }}` that prints a stored date or timestamp without a formatting filter, outside attributes."""
    found, used = [], set()
    templates = Path(__file__).resolve().parents[1] / "app" / "templates"
    for path in sorted(templates.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\{\{(.+?)\}\}", text, re.S):
            expression = " ".join(match.group(1).split())
            if _URL_VALUE.search(expression):
                used.add("url value")
                continue
            if _HELPER_KEY.search(expression):
                used.add("helper key")
                continue
            if _inside_tag_attribute(text, match.start()):
                continue
            # A date is recognised by the filter it goes through, not only by the name it carries: `_on`, `_start`,
            # `_end`, `_time`, `_from`, `_to`, `_day`, `_month` and `_year` were slipping past the name rule
            # (Muse review, 10 Dec 2026).
            # `month_label` and `fmt_month` are formatters too: one writes «ديسمبر 2026» and the other 12/2026,
            # so an expression that goes through either is not a raw date.
            formatted = re.search(r"\|\s*(fmt_dt|fmt_d|fmt_month|fmt_time|month_label)\b", expression)
            program_strftime = re.search(r"strftime\(\s*['\"](%H:%M|%d/%m/%Y %H:%M|%d/%m/%Y)['\"]\s*\)", expression)
            date_name = re.search(r"\b(\w+_(at|date|dates|on|start|end|time|from|to|day|month|year))\b", expression)
            # A count inside a period is not a date: `days_in_month` matched on `_month` and was read as a stored
            # month (10 Dec 2026: fix the matching, never add an allowlist entry). A name that carries a count
            # word says what the figure IS - a number of days, a total - so the date rule does not reach it.
            if date_name and set(date_name.group(1).lower().split("_")) & _COUNT_PARTS:
                date_name = None
            if "isoformat()" in expression or (date_name and not (formatted or program_strftime)):
                line = text.count("\n", 0, match.start()) + 1
                if (path.name, line) in _UNFORMATTED_BY_LINE:
                    used.add((path.name, line))
                    continue
                found.append((path.name, f"line {line}: {expression}"))
    return found, used


def test_no_template_prints_a_stored_date_or_timestamp_raw():
    found, used = _raw_timestamp_prints()
    unexpected = [f"{name}: {expression}" for name, expression in found]
    assert unexpected == [], "raw date or timestamp on a screen: " + "; ".join(unexpected)
    # An allowlist entry that stops being flagged is a place the gate no longer reaches, so it fails here.
    gone = sorted(f"{name}:{line}" for name, line in set(_UNFORMATTED_BY_LINE) - used)
    assert gone == [], "allowlisted places that are no longer flagged: " + ", ".join(gone)


def test_every_recorded_exclusion_still_occurs():
    used = _raw_timestamp_prints()[1]
    missing = sorted(set(_RECORDED_EXCLUSIONS) - used)
    assert missing == [], f"recorded exclusions that no longer occur: {missing}"


_DISPLAY_KEYWORDS = {"reason", "message", "detail", "note", "label", "summary", "text"}


def test_no_isoformat_builds_display_text():
    """`.isoformat()` may build a machine value, never a sentence a person reads.

    A sentence assembled in Python with isoformat() reaches the screen through a template that has no
    date in its expression, so the template gate cannot see it. This walks the
    program instead: an f-string that calls isoformat() and lands in a display keyword fails here.
    """
    import ast

    root = Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for node in ast.walk(tree):
            if not isinstance(node, ast.JoinedStr):
                continue
            calls_isoformat = any(
                isinstance(part, ast.FormattedValue)
                and isinstance(part.value, ast.Call)
                and getattr(part.value.func, "attr", "") == "isoformat"
                for part in node.values
            )
            if not calls_isoformat:
                continue
            key = parents.get(node)
            name = getattr(key, "arg", None) or getattr(key, "id", None)
            if name in _DISPLAY_KEYWORDS:
                offenders.append(f"{path.name}:{node.lineno} -> {name}")
    assert offenders == [], "isoformat() building display text: " + "; ".join(offenders)


_SCREENS_UNDER_THE_RENDER_GUARD = (
    "/",
    "/settings/audit",
    "/leave/insurance-years",
    "/leave/tier-recalc",
    "/leave/balance-explanation",
    "/leave/late-year",
    "/payroll",
    "/attendance/review",
)


def test_no_screen_lets_a_stored_date_reach_the_page():
    """Render the screens with a guard that refuses a date object, not a gate that reads names.

    A template gate sees only what a template says; this sees the value. A screen that prints a date through a
    path the gate cannot read fails here.
    """
    from fastapi.testclient import TestClient

    import app.main as main_module
    from app.render_guard import strict_finalize

    # The environment is shared with every later test in the process, and a template compiled while the guard is
    # installed keeps its compiled code in the cache. Restoring the attribute alone left the next test rendering
    # through a stale compiled template: 62 failures across the suite, 9 of them from two files run in order
    # (11 Dec 2026). The cache is cleared with the restore so nothing compiled under the guard survives it.
    templates_object = main_module.templates
    original = templates_object.env.finalize
    templates_object.env.finalize = strict_finalize
    try:
        with TestClient(main_module.app) as client:
            page = client.get("/login")
            token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            client.post("/login", data=dict(csrf_token=token, username="admin", password="admin123"),
                        follow_redirects=False)
            reached = []
            for path in _SCREENS_UNDER_THE_RENDER_GUARD:
                try:
                    client.get(path)
                except Exception as exc:  # the guard raises through the render
                    reached.append(f"{path}: {exc}")
            assert reached == [], "a stored date reached a page: " + "; ".join(reached)
    finally:
        templates_object.env.finalize = original
        templates_object.env.cache.clear()

def test_the_employee_edit_form_does_not_block_a_legacy_arabic_job_title(monkeypatch, tmp_path):
    """The edit form's position field carried a Latin-only pattern, so a legacy record whose stored title is Arabic
    made the browser refuse to submit the whole form and that employee could not be edited at all (review I7, 16 Dec
    2026). This renders the page and reads the field, rather than the template's text. The server still refuses a
    changed title that is not English, and leaves an unchanged legacy value alone."""
    import re

    from datetime import date
    from decimal import Decimal

    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app.db import Base, get_db
    from app.main import app as application
    from app.models import AdminAccount, Department, Employee
    from app.security import hash_password
    from tests.shared_test_db import file_backed_engine

    engine = file_backed_engine(tmp_path, "legacy_position.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    password = "Legacy-Position-Pass-123!"
    with factory() as db:
        department = Department(name="Legacy Position Department", active=True)
        db.add(department)
        db.flush()
        db.add(AdminAccount(username="legacy-admin", password_hash=hash_password(password),
                            role="system_admin", active=True))
        employee = Employee(code="LEG-1", full_name="Synthetic Legacy", department_id=department.id,
                            position="محاسب", hire_date=date(2020, 1, 1), status="active",
                            basic_salary=Decimal("5000.00"), daily_hours=Decimal("8"))
        db.add(employee)
        db.commit()
        employee_id, department_id = employee.id, department.id

    def override_get_db():
        with factory() as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(application) as client:
            token = re.search(r'name="csrf_token" value="([^"]+)"',
                              client.get("/login").text).group(1)
            assert client.post("/login", data={"username": "legacy-admin", "password": password,
                                               "csrf_token": token},
                               follow_redirects=False).status_code == 303
            page = client.get("/employees")
            assert page.status_code == 200
            field = re.search(r'<input[^>]+name="position"[^>]*>', page.text)
            assert field is not None, "the edit form has no position field"
            assert 'value="محاسب"' in field.group(), field.group()
            assert "pattern=" not in field.group(), (
                "the edit form refuses a stored value it did not create: " + field.group())
            token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            saved = client.post(f"/employees/{employee_id}/edit", follow_redirects=False, data={
                "csrf_token": token, "full_name": "Synthetic Legacy", "full_name_latin": "Synthetic Legacy",
                "nationality": "egyptian", "department_id": department_id, "position": "محاسب",
                "basic_salary": "5000", "daily_hours": "8", "effective_date": date.today().isoformat(),
                "reason": "synthetic unchanged legacy title"})
            assert saved.status_code == 303, saved.text[:300]
            with factory() as db:
                assert db.get(Employee, employee_id).position == "محاسب"
            # The other half of the rule: a title that IS changed must be English, and the refusal leaves the stored
            # legacy title exactly as it was (16 Dec 2026).
            refused = client.post(f"/employees/{employee_id}/edit", follow_redirects=False, data={
                "csrf_token": token, "full_name": "Synthetic Legacy", "full_name_latin": "Synthetic Legacy",
                "nationality": "egyptian", "department_id": department_id, "position": "محاسب جديد",
                "basic_salary": "5000", "daily_hours": "8", "effective_date": date.today().isoformat(),
                "reason": "synthetic changed title"})
            assert refused.status_code == 400, refused.text[:300]
            with factory() as db:
                assert db.get(Employee, employee_id).position == "محاسب"
    finally:
        application.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
