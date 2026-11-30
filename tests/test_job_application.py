"""Job application (Personal History Form), ledger item 11. Fake data only. No database, no network."""
import ast
import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace as S

import pytest

from app import job_application as ja
from app import form_engine

ROOT = Path(__file__).resolve().parent.parent
AR = re.compile(r"[\u0600-\u06ff]")


def base(**extra):
    return {"first_name": "متقدم", "father_name": "تجريبي", "mobile": "0000000000", **extra}


class FakeForm(dict):
    def getlist(self, key):
        v = dict.get(self, key, [])
        return v if isinstance(v, list) else [v]

    def get(self, key, default=None):
        v = dict.get(self, key, default)
        return v[0] if isinstance(v, list) and v else (default if isinstance(v, list) else v)


# ---- validation -----------------------------------------------------------------------------
def test_minimum_valid_application():
    d = ja.validate(base())
    assert d.full_name == "متقدم تجريبي" and d.education == () and d.skills == ()


@pytest.mark.parametrize("missing", ["first_name", "father_name", "mobile"])
def test_required_fields(missing):
    raw = base(); raw[missing] = "  "
    with pytest.raises(ja.ApplicationDataError):
        ja.validate(raw)


@pytest.mark.parametrize("raw", [
    base(mobile="abc123"), base(mobile="1"), base(work_phone="x@y"), base(email="not-an-email"),
    base(marital_status="engaged"), base(first_name="a" * 201), base(permanent_address="a" * 401),
    base(first_name="a\x00b"), base(unknown_field="x"), base(skills=["a", "b", "c", "d"]),
    base(skills="abc"), base(education="x"), base(education=[{"qualification": "x", "extra": "y"}]),
    base(education=[{"institution": "only the institution"}]),
    base(languages=[{"language": "x", "speak": "excellent"}]),
    base(contacts=[{"name": "x", "phone": "letters"}]),
])
def test_invalid_data_is_refused(raw):
    with pytest.raises(ja.ApplicationDataError):
        ja.validate(raw)


def test_row_limits_are_exact():
    for name, (fields, key, limit) in ja.SECTIONS.items():
        row = {key: "x"}
        ja.validate(base(**{name: [row] * limit}))
        with pytest.raises(ja.ApplicationDataError):
            ja.validate(base(**{name: [row] * (limit + 1)}))


def test_blank_rows_are_dropped_not_stored():
    d = ja.validate(base(education=[{"qualification": "", "institution": "", "year": ""},
                                    {"qualification": "q"}], skills=["", "s", " "]))
    assert d.education == (("q", "", ""),) and d.skills == ("s",)


def test_non_string_values_refused():
    with pytest.raises(ja.ApplicationDataError):
        ja.validate(base(religion=5))


# ---- storage and form parsing ---------------------------------------------------------------
def test_storage_round_trip_is_identity_and_json_safe():
    d = ja.dummy_data()
    stored = ja.to_storage(d)
    assert json.loads(json.dumps(stored, ensure_ascii=False)) == stored
    assert ja.from_storage(stored) == d


def test_from_form_reads_repeated_columns_and_drops_blank_rows():
    form = FakeForm(first_name="متقدم", father_name="تجريبي", mobile="0000000000", marital_status="",
                    skills=["a", "", ""],
                    education_qualification=["q1", "", ""], education_institution=["i1", "", ""],
                    education_year=["2000", "", ""],
                    languages_language=["لغة", ""], languages_speak=["good", ""],
                    languages_write=["", ""], languages_read=["weak", ""])
    d = ja.from_form(form)
    assert d.education == (("q1", "i1", "2000"),) and d.skills == ("a",)
    assert d.languages == (("لغة", "good", "", "weak"),)


def test_from_form_refuses_a_flood_of_rows():
    form = FakeForm(first_name="a", father_name="b", mobile="00000",
                    contacts_name=["x"] * 20, contacts_relation=["x"] * 20, contacts_phone=["12345"] * 20)
    with pytest.raises(ja.ApplicationDataError):
        ja.from_form(form)


# ---- Word form ------------------------------------------------------------------------------
def test_template_placeholders_match_the_data_exactly():
    template = ja.TEMPLATE_PATH.read_bytes()
    assert form_engine.list_placeholders(template) == ja.expected_placeholders()


def test_template_file_is_what_the_build_script_produces(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_tpl", ROOT / "scripts" / "build_job_application_template.py")
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    monkeypatch.setattr(module, "OUT", tmp_path / "t.docx")
    module.build()
    assert zipfile.ZipFile(tmp_path / "t.docx").read("word/document.xml") == \
        zipfile.ZipFile(ja.TEMPLATE_PATH).read("word/document.xml")


def docx_text(blob):
    xml = zipfile.ZipFile(io.BytesIO(blob)).read("word/document.xml").decode()
    return re.sub(r"<[^>]+>", "|", xml)


def test_render_fills_every_value_and_leaves_no_placeholder():
    blob = ja.render_docx(ja.dummy_data())
    text = docx_text(blob)
    assert "{{" not in text and "}}" not in text
    for needle in ("متقدم تجريبي", "مؤهل تجريبي", "شركة تجريبية", "لغة تجريبية", "شخص تجريبي", "مهارة 3",
                   "أعزب / Single", "جيد / Good", "ضعيف / Weak", "test@example.invalid"):
        assert needle in text, needle


def test_render_xml_escapes_values():
    text = docx_text(ja.render_docx(ja.validate(base(religion="a<b>&c"))))
    assert "a&lt;b&gt;&amp;c" in text and "<b>&c" not in text


def test_render_is_a_valid_docx_zip():
    blob = ja.render_docx(ja.dummy_data())
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert z.testzip() is None and "word/document.xml" in z.namelist()


def test_render_blank_docx_keeps_structure_and_empties_every_value():
    blob = ja.render_blank_docx()
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert z.testzip() is None and "word/document.xml" in z.namelist()
    text = docx_text(blob)
    assert "{{" not in text and "}}" not in text
    for needle in ("نموذج السيرة الذاتية / Personal History Form", "المؤهلات العلمية / Education",
                   "الدورات التدريبية / Training courses", "الخبرة العملية / Work experience"):
        assert needle in text, needle
    dummy = docx_text(ja.render_docx(ja.dummy_data()))
    for needle in ("متقدم تجريبي", "مؤهل تجريبي", "شركة تجريبية"):
        assert needle not in text and needle in dummy


def _load_template_builder():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_tpl", ROOT / "scripts" / "build_job_application_template.py")
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def test_blank_form_height_budget_fits_one_a4_page():
    """Mo (30 Nov 2026): the blank form prints on one sheet. Deterministic guard that runs in CI."""
    module = _load_template_builder()
    assert module.estimated_height_twips() <= module.CONTENT_H


def test_blank_form_renders_to_exactly_one_a4_page(tmp_path):
    """The real check: convert the blank form to PDF with LibreOffice and count the pages."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        pytest.skip("LibreOffice not installed here; the height-budget test above still guards the fit")
    docx = tmp_path / "blank.docx"
    docx.write_bytes(ja.render_blank_docx())
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(docx)],
                   check=True, capture_output=True, timeout=120)
    pdf = (tmp_path / "blank.pdf").read_bytes()
    assert len(re.findall(rb"/Type\s*/Page(?!s)", pdf)) == 1


def test_rows_grow_for_long_text_instead_of_clipping():
    """Reviewer 3 (30 Nov 2026): table rows are hRule=atLeast, so long entered text is never cut."""
    xml = zipfile.ZipFile(ja.TEMPLATE_PATH).read("word/document.xml").decode()
    rules = re.findall(r'w:trHeight w:val="\d+" w:hRule="(\w+)"', xml)
    assert rules and set(rules) == {"atLeast"}


def test_name_line_keeps_exact_one_line_pitch():
    """The name paragraph keeps an exact 220-twip line pitch; a very long name wraps, never grows the pitch."""
    xml = zipfile.ZipFile(ja.TEMPLATE_PATH).read("word/document.xml").decode()
    chunk = next(p for p in xml.split("<w:p>") if "{{full_name}}" in p)
    assert 'w:line="220" w:lineRule="exact"' in chunk


def test_realistic_filled_form_renders_to_one_a4_page(tmp_path):
    """A normally filled form still prints on one sheet (LibreOffice page count)."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        pytest.skip("LibreOffice not installed here")
    docx = tmp_path / "filled.docx"
    docx.write_bytes(ja.render_docx(ja.dummy_data()))
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(docx)],
                   check=True, capture_output=True, timeout=120)
    pdf = (tmp_path / "filled.pdf").read_bytes()
    assert len(re.findall(rb"/Type\s*/Page(?!s)", pdf)) == 1


def test_long_entries_are_never_dropped_from_the_file():
    """Worst case (200 Arabic chars per field): every character survives in the rendered file."""
    long_text = ("خبرة عملية طويلة " * 11).strip()  # 186 chars, under the 200-char field cap
    raw = base(first_name=long_text, father_name=long_text, religion=long_text,
               permanent_address=long_text, position_applied=long_text, start_date=long_text)
    for name, (fields, _key, limit) in ja.SECTIONS.items():
        if name == "languages":  # level cells only accept weak/average/good
            raw[name] = [{"language": long_text, "speak": "good", "write": "average", "read": "weak"}
                         for _ in range(limit)]
        elif name == "contacts":  # the phone cell only accepts a phone number
            raw[name] = [{"name": long_text, "relation": long_text, "phone": "01000000000"}
                         for _ in range(limit)]
        else:
            raw[name] = [{f: long_text for f in fields} for _ in range(limit)]
    raw["skills"] = [long_text] * ja.MAX_SKILLS
    text = docx_text(ja.render_docx(ja.validate(raw)))
    table_cells = 3 * 4 + 3 * 4 + 5 * 5 + 1 * 4 + 2 * 3  # education + courses + experience + languages + contacts
    expected = 6 + 2 + ja.MAX_SKILLS + table_cells
    assert text.count(long_text) == expected  # 6 own cells + 2 on the name line + skills + every table cell


def test_form_page_has_position_and_start_date_inputs():
    """Reviewer 3's surviving mutant: the two optional fields must be real inputs on the form page."""
    html = (ROOT / "app" / "templates" / "job_application_form.html").read_text(encoding="utf-8")
    assert 'name="position_applied"' in html and 'name="start_date"' in html


def test_filename_is_safe():
    d = ja.validate(base(first_name='a/b\\c:"d"', father_name="x\ny"))
    name = ja.filename(d)
    assert not re.search(r'[/\\:*?"<>|\r\n]', name) and name.endswith(".docx")


def test_position_and_start_date_validate_render_and_round_trip():
    d = ja.validate(base(position_applied="موظف استقبال", start_date="2026-12-01"))
    assert d.position_applied == "موظف استقبال" and d.start_date == "2026-12-01"
    assert ja.from_storage(ja.to_storage(d)) == d
    text = docx_text(ja.render_docx(d))
    assert "موظف استقبال" in text and "2026-12-01" in text
    blank = docx_text(ja.render_blank_docx())
    assert "موظف استقبال" not in blank and "2026-12-01" not in blank


# ---- screens in ar / en / zh ----------------------------------------------------------------
def render_page(template, language, **ctx):
    from starlette.requests import Request
    from app import main
    from app.i18n import translate_html
    request = Request({"type": "http", "method": "GET", "path": "/applications", "headers": [], "scheme": "http",
                       "server": ("l", 80), "root_path": "", "query_string": b""})
    request.state.language = language
    request.state.admin_role = "system_admin"
    html = main.templates.get_template(template).render(request=request, admin="Synthetic", csrf_token="t", **ctx)
    translated = translate_html(html, language)
    return re.sub(r"<[^>]*>", "\n", re.sub(r"<(script|style)\b.*?</\1>", "", translated, flags=re.S))


def form_context(application=None):
    from app.job_application_routes import job_application_router  # noqa: F401  (import check)
    stored = ja.to_storage(ja.dummy_data())
    rows = {}
    for name, (fields, _k, limit) in ja.SECTIONS.items():
        existing = stored[name]
        rows[name] = [dict(zip(fields, existing[i])) if i < len(existing) else {f: "" for f in fields}
                      for i in range(limit)]
    return dict(application=application, values={n: stored[n] for n in ja.TEXT_FIELDS}, rows=rows,
                skills=stored["skills"], error=None, marital=ja.MARITAL, levels=ja.LEVELS, statuses=ja.STATUSES)


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_form_and_list_pages_render_without_foreign_text(language):
    for status in ja.STATUSES:
        page = render_page("job_application_form.html", language, **form_context(S(id=1, status=status)))
        assert "{{" not in page and "{%" not in page
        if language != "ar":
            assert not AR.search(page.replace("متقدم", "").replace("تجريبي", "")), \
                sorted({l for l in page.split("\n") if AR.search(l) and "تجريبي" not in l and "متقدم" not in l})[:5]
        words = set(re.findall(r"[A-Za-z]+", page))
        assert ("Single" in words) == (language == "en")      # option labels follow the language
        raw_codes = {"single", "married", "divorced", "widowed", "weak", "average", "good", "new", "reviewing",
                     "rejected"}
        assert not (raw_codes & words), (language, raw_codes & words)   # never a raw lowercase code


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_empty_list_page(language):
    page = render_page("job_applications.html", language, applications=[])
    if language != "ar":
        assert not AR.search(page)
    assert "{{" not in page


# ---- static guards on the routes and on personal data --------------------------------------
ROUTES = (ROOT / "app" / "job_application_routes.py").read_text(encoding="utf-8")


def test_every_route_is_system_admin_and_posts_have_csrf():
    tree = ast.parse(ROUTES)
    seen = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for deco in node.decorator_list:
                if isinstance(deco, ast.Call) and getattr(deco.func, "attr", "") in ("get", "post"):
                    seen += 1
                    src = ast.unparse(node)
                    assert "require_system_admin" in src, node.name
                    if deco.func.attr == "post":
                        assert "csrf_protect" in ast.unparse(deco), node.name
    assert seen == 8


def test_audit_rows_never_carry_applicant_data():
    tree = ast.parse(ROUTES)
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "audit"):
        assert len(call.args) in (4, 5)
        for arg in call.args[4:]:
            assert "data" not in ast.unparse(arg) and "form" not in ast.unparse(arg)


def test_no_ai_or_network_module_touches_applications():
    for path in (ROOT / "app").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name.startswith("ai_") or path.name in ("telegram.py", "alerts.py"):
            assert "job_application" not in text and "JobApplication" not in text, path.name
    for name in ("job_application.py", "job_application_routes.py"):
        text = (ROOT / "app" / name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|from)\s+(requests|httpx|urllib\.request|socket|smtplib|openai|anthropic)", text, re.M)
        assert not re.search(r"from app\.ai_|import app\.ai_", text)


def test_no_employee_link_by_owner_decision():  # Mo 2026-11-30 00:15: printed/exported only, linked to nothing
    from app.models import JobApplication
    assert not any("employee" in c.name for c in JobApplication.__table__.c)
    assert "Employee" not in ROUTES


def test_model_and_migration_agree():
    from app.models import JobApplication
    mig = (ROOT / "alembic" / "versions" / "0095_job_applications.py").read_text(encoding="utf-8")
    assert "down_revision = '0094_leave_policy_effective_year'" in mig
    for column in JobApplication.__table__.c:
        assert f"'{column.name}'" in mig, column.name
    for check in ("ck_job_applications_status", "ck_job_applications_required"):
        assert check in mig


def test_from_form_refuses_a_flood_of_blank_rows_too():
    form = FakeForm(first_name="a", father_name="b", mobile="00000",
                    contacts_name=[""] * 20, contacts_relation=[""] * 20, contacts_phone=[""] * 20)
    with pytest.raises(ja.ApplicationDataError):
        ja.from_form(form)
