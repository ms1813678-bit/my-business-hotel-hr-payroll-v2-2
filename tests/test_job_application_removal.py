"""Regression: the applicant data-entry feature is gone; only the print-only blank form stays (item 11).

Mostly static (text and ast), so it needs no database. The route test builds a tiny app around the one
router and runs where FastAPI is installed.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic" / "versions" / "0104_drop_job_applications.py"
REMOVED = [
    "app/job_application.py", "app/job_application_routes.py",
    "app/templates/job_application_form.html", "app/templates/job_applications.html",
    "app/templates/forms/job_application.docx", "scripts/build_job_application_template.py",
    "tests/test_job_application.py", "tests/test_job_application_blank_http.py",
    "tests/test_job_application_status_http.py",
]
_BAN = re.compile(r"app\.job_application\b|app\.job_application_routes|class JobApplication|JobApplication\b|job_application_router")


def _py_sources():
    for folder in ("app", "scripts", "tests"):
        for path in (ROOT / folder).rglob("*.py"):
            if path.name != Path(__file__).name:
                yield path


def test_removed_files_are_gone():
    assert [p for p in REMOVED if (ROOT / p).exists()] == []


def test_no_python_file_imports_or_defines_the_old_feature():
    hits = [str(p.relative_to(ROOT)) for p in _py_sources() if _BAN.search(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_model_has_no_job_application_table():
    text = (ROOT / "app" / "models.py").read_text(encoding="utf-8")
    assert "job_applications" not in text and "JobApplication" not in text


def test_migration_drops_with_row_guard_and_downgrade_recreates():
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    values = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
              for t in n.targets if isinstance(t, ast.Name)}
    assert values["revision"] == "0104_drop_job_applications"
    assert values["down_revision"] == "0103_salary_change_notices"
    funcs = {n.name: ast.get_source_segment(MIGRATION.read_text(encoding="utf-8"), n) for n in tree.body if isinstance(n, ast.FunctionDef)}
    up, down = funcs["upgrade"], funcs["downgrade"]
    assert "SELECT count(*) FROM job_applications" in up and "raise RuntimeError" in up
    assert up.index("raise RuntimeError") < up.index("op.drop_table")
    assert "op.drop_index('ix_job_applications_status'" in up and "op.drop_table('job_applications')" in up
    assert "op.create_table(" in down and "'job_applications'" in down and "ck_job_applications_status" in down
    # the old creating migration stays, because 0096 chains to it
    assert (ROOT / "alembic" / "versions" / "0095_job_applications.py").exists()


def test_golden_guards_keep_only_the_blank_route():
    guards = json.loads((ROOT / "tests" / "golden_route_guards.json").read_text(encoding="utf-8"))
    mine = {k: v for k, v in guards.items() if "/applications" in k}
    assert mine == {"GET /applications/blank.docx": ["get_current_admin"]}


def test_main_wires_only_the_blank_router():
    main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.job_application_blank_routes import blank_form_router" in main
    assert "app.include_router(blank_form_router())" in main


def test_nav_and_forms_page_have_no_data_entry_link():
    base = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
    assert 'href="/applications"' not in base and "active_nav == 'applications'" not in base
    forms = (ROOT / "app" / "templates" / "forms_index.html").read_text(encoding="utf-8")
    for lang in ("ar", "en", "zh"):
        assert f'href="/applications/blank.docx?lang={lang}"' in forms
    assert 'href="/applications"' not in forms and "/applications/new" not in forms


def test_i18n_has_no_old_application_strings():
    text = (ROOT / "app" / "i18n.py").read_text(encoding="utf-8")
    assert "_JOB_APPLICATION_" not in text and "طلبات التوظيف" not in text


def test_user_guide_section_16_is_print_only():
    guide = (ROOT / "USER_GUIDE.md").read_text(encoding="utf-8")
    start = guide.index("## 16. ")
    section = guide[start:guide.index("\n---\n", start)]
    assert "فاضل للطباعة" in section and "لا تُحفظ" in section
    for gone in ("طلب جديد", "حالة الطلب", "قيد المراجعة", "مقبول", "مرفوض"):
        assert gone not in section


def test_blank_route_serves_docx_and_rejects_bad_language():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import io
    import zipfile
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.dependencies import get_current_admin
    from app.job_application_blank_routes import DOCX_TYPE, blank_form_router

    app = FastAPI()
    app.include_router(blank_form_router())
    client = TestClient(app)
    # logged out: the real dependency refuses (no session middleware here, so override only for the logged-in case)
    app.dependency_overrides[get_current_admin] = lambda: object()
    for lang in ("ar", "en", "zh"):
        r = client.get("/applications/blank.docx", params={"lang": lang})
        assert r.status_code == 200 and r.headers["content-type"].startswith(DOCX_TYPE)
        assert r.headers["cache-control"] == "no-store"
        assert f"Job_Application_Form_{lang}.docx" in r.headers["content-disposition"]
        assert zipfile.ZipFile(io.BytesIO(r.content)).testzip() is None
    assert client.get("/applications/blank.docx", params={"lang": "fr"}).status_code == 400
    assert client.get("/applications/blank.docx").status_code == 200  # default language
