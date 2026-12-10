"""Pages that only render for a signed-in administrator must still be pure in English and Chinese.

The runtime gate (`scripts/i18n_runtime_gate.py`) crawls the routes that need no data and no session. That left
/schedules, /sync/status, /payroll and /attendance/threeway-review unmeasured, and two merged Arabic paragraphs lived
on pages in that gap for weeks. This file closes the gap inside the suite, so the pages are measured on every run.

Two rules from the night that produced this file:
- A page that answers 500, 404 or an empty body is not a clean page. The status is asserted before the language, and the
  failure names the page, the language and the status.
- A sentence merged with an injected value never matches a catalog key. /settings/audit is checked for stored codes
  (snake_case tokens) in the table cells, and in Arabic for the three sentences themselves.
"""
from __future__ import annotations

import json
import re
from base64 import b64encode

import pytest
from fastapi import Request
from itsdangerous import TimestampSigner

ARABIC = re.compile(r"[\u0600-\u06FF]")
STORED_CODE = re.compile(r"[a-z]+(_[a-z]+){2,}")
SCRIPT = re.compile(r"<script[\s\S]*?</script>", re.I)
# A Jinja comment is not a sentence the page prints. It is still text between two angle brackets, so a comment written
# in English that quotes an Arabic word read as an untranslated sentence and failed the scan (10 Dec 2026).
JINJA_COMMENT = re.compile(r"\{#[\s\S]*?#\}")
CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TAG = re.compile(r"<[^>]+>")

# The page's own heading in each language. A 200 is not proof that the page rendered: a redirect to the sign-in page, a
# wrapper or an empty shell answers 200 too, and one of those was measured as "clean" before.
PAGES = {
    "/schedules": {"en": "Shift schedule", "zh": "排班表"},
    "/sync/status": {"en": "Sync status", "zh": "同步状态"},
    "/payroll": {"en": "Payroll Management", "zh": "工资管理"},
    "/attendance/threeway-review": {"en": "Three-source review", "zh": "三来源审核"},
}
LANGUAGES = ("en", "zh")


@pytest.fixture(scope="module")
def client():
    """The real app on an in-memory database, signed in as an administrator with a live session row.

    Both SessionLocal bindings are replaced: the routes read through app.db.get_db, and app.main keeps its own name for
    the same factory. Swapping one and not the other tests two different databases (the fixture defect of 9 Dec 2026).
    """
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import app.db as appdb
    import app.main as main
    from app.csrf import csrf_protect
    from app.db import Base
    from app.dependencies import ROLE_SYSTEM_ADMIN, get_current_admin
    from app.models import AdminAccount, AdminSession

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    saved = (main.SessionLocal, appdb.SessionLocal)
    main.SessionLocal = appdb.SessionLocal = maker
    with maker() as db:
        db.add(AdminAccount(id=1, username="i18n-purity", password_hash="x", active=True,
                            role=ROLE_SYSTEM_ADMIN, session_version=1, must_change_password=False,
                            pending_credential_reset=False))
        db.add(AdminSession(id="i18n-purity-session", admin_account_id=1))
        db.commit()

    def _signed_in(request: Request):
        # The real dependency sets the restore epoch some screens read, so the stand-in sets it too.
        request.state.restore_epoch = None
        request.state.admin_name = "i18n-purity"
        return AdminAccount(id=1, username="i18n-purity", active=True, role=ROLE_SYSTEM_ADMIN)

    main.app.dependency_overrides[get_current_admin] = _signed_in
    main.app.dependency_overrides[csrf_protect] = lambda: None

    # Device sync is off by default, and /sync/status is only registered when it is on. The Windows installer writes
    # SYNC_ENABLED=true, so the screen exists on the hotel laptop; the gate's app has to ask for it explicitly.
    # The routes this fixture adds are removed again in the teardown: left behind, they made the real app carry a
    # /sync/status that a later file asserts it has not got, and its role="main" beat the secondary role another file
    # registers (found 10 Dec 2026 by running this file before tests/test_sync_stage1_status.py).
    before = len(main.app.routes)
    added_sync_routes = False
    if "/sync/status" not in [getattr(route, "path", "") for route in main.app.routes]:
        from app.sync_status_routes import register_sync_routes

        register_sync_routes(main.app, main.templates, enabled=True, role="main")
        added_sync_routes = True

    try:
        yield TestClient(main.app, raise_server_exceptions=False)
    finally:
        main.SessionLocal, appdb.SessionLocal = saved
        if added_sync_routes:
            del main.app.routes[before:]
        main.app.dependency_overrides.clear()


def session_cookie() -> str:
    """A signed session cookie carrying the live session row the write guards look up."""
    from app.config import settings

    payload = {"admin_session_id": "i18n-purity-session", "admin_session_version": 1}
    raw = b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return TimestampSigner(str(settings.session_secret)).sign(raw).decode("utf-8")


def get(client, path: str, language: str):
    response = client.get(path, headers={"cookie": f"my_hr_language={language}; session={session_cookie()}"})
    where = f"{path} in {language}"
    assert response.status_code == 200, (f"{where} answered {response.status_code}, not 200: a page that did not render is not a clean page. "
                                        f"Body starts: {response.text[:200]}")
    body = SCRIPT.sub("", response.text)
    assert body.strip(), f"{where} answered 200 with an empty body"
    return body


@pytest.mark.parametrize("path", sorted(PAGES))
@pytest.mark.parametrize("language", LANGUAGES)
def test_page_is_pure_in_english_and_chinese(client, path, language):
    body = get(client, path, language)
    landmark = PAGES[path][language]
    assert landmark in body, (f"{path} in {language} answered 200 but does not show its own heading {landmark!r}: "
                              f"this is not that page")
    leftover = ARABIC.findall(body)
    assert not leftover, f"{path} in {language} still carries {len(leftover)} Arabic characters: {''.join(leftover[:40])}"


def test_the_shift_schedule_term_is_written_one_way(client):
    """One screen, one spelling: the nav label and the threeway paragraph name the same thing with the same words.

    OPEN_ITEMS item 9.4: `base.html` said «جدول الورديات» and `threeway_review.html` said «جدول الشيفت» for the same
    screen. Measured on the rendered page rather than the template, because the paragraph is also a catalog key: a
    translation still keyed on the old sentence would leave the page in Arabic in en and zh.
    """
    arabic = get(client, "/attendance/threeway-review", "ar")
    assert "جدول الورديات" in arabic, "the threeway paragraph lost the unified term"
    assert "جدول الشيفت" not in arabic, "the threeway paragraph is back to the second spelling of the same term"
    nav = get(client, "/schedules", "ar")
    assert "جدول الورديات" in nav, "the nav label changed its spelling: unify the two again"


def test_audit_screen_prints_sentences_not_stored_codes(client):
    """A stored code whose action does not match the (action, reason) pair still has to reach the screen as a sentence.

    These three rows are written with an action the reason map does not pair them with, which is the shape that put the
    raw token in a table cell on /settings/audit in all three languages.
    """
    import app.main as main
    from app.models import AuditLog

    with main.SessionLocal() as db:
        db.query(AuditLog).delete()
        for reason in ("main_is_reference", "permission_definition_changed", "full_refresh_requested"):
            db.add(AuditLog(actor="sync", action="sync_scope_changed_v1", entity_type="sync_scope",
                            entity_id="main", reason=reason))
        db.commit()

    for language in LANGUAGES:
        body = get(client, "/settings/audit", language)
        cells = [TAG.sub("", cell).strip() for cell in CELL.findall(body)]
        raw = [cell for cell in cells if STORED_CODE.fullmatch(cell)]
        assert not raw, f"/settings/audit in {language} prints stored codes instead of sentences: {raw}"

    arabic = get(client, "/settings/audit", "ar")
    for sentence in ("الجهاز الرئيسي هو المرجع", "تغيّرت تعريفات الصلاحيات", "طُلب تحديث كامل للبيانات"):
        assert sentence in arabic, f"/settings/audit in ar lost the sentence {sentence!r}"



def test_every_literal_template_sentence_translates_after_the_plugin_text_is_merged():
    """Every Arabic text node that is a plain literal must be a catalog key, in every template.

    The catalog is not one file: each feature module carries its own TEXT and app/threeway_plugins.py merges it into
    EN/ZH when the app starts, so a grep of app/i18n.py alone proves nothing. This scan
    merges the plugin text the same way and then reads the templates.

    Scope, deliberately: only nodes with no Jinja in them. A node that mixes a sentence with an injected value is the
    defect b53230c6 fixed, and it only shows up when the page renders; the render tests above cover the pages that have
    a fixture. This scan closes the other class, a sentence with no key anywhere, across all templates.
    """
    import glob
    import importlib

    import app.i18n as i18n
    from app.threeway_plugins import PLUGIN_MODULES

    for name in PLUGIN_MODULES:
        text = getattr(importlib.import_module(name), "TEXT", None)
        if text:
            i18n.EN.update(text.get("en", {}))
            i18n.ZH.update(text.get("zh", {}))

    leftovers = []
    checked = 0
    for path in sorted(glob.glob("app/templates/*.html")):
        source = open(path, encoding="utf-8").read()
        source = SCRIPT.sub("", source)
        source = JINJA_COMMENT.sub("", source)
        source = re.sub(r"<style[\s\S]*?</style>", "", source, flags=re.I)
        for match in re.finditer(r">([^<>]+)<", source):
            node = " ".join(match.group(1).split())
            if not ARABIC.search(node) or "{{" in node or "{%" in node:
                continue
            checked += 1
            for language in LANGUAGES:
                translated = i18n.translate_html(f"<p>{node}</p>", language)
                if ARABIC.search(translated):
                    leftovers.append(f"{path}: {language}: {node[:80]}")
    # Measured on this tree: 2793 literal Arabic nodes across app/templates/*.html. A drop to the hundreds means the
    # scan stopped reading templates, not that the app got smaller.
    assert checked > 2000, f"the scan only found {checked} literal sentences: it is not reading the templates"
    assert not leftovers, "template sentences with no catalog key:\n" + "\n".join(leftovers[:40])


def test_no_template_prints_a_raw_employee_name():
    """Mo, 1 Dec 2026: names are entered in Arabic and the Latin spelling is what the English and Chinese pages print.
    A template asks for the spelling through the person_name filter; the only raw full_name left is HR's own input field
    on the employees screen, where the Arabic name is what is being edited ."""
    from pathlib import Path

    offenders = []
    for template in Path("app/templates").rglob("*.html"):
        for number, line in enumerate(template.read_text(encoding="utf-8").splitlines(), 1):
            if ".full_name" in line and 'name="full_name"' not in line and "full_name_latin" not in line:
                offenders.append(f"{template.name}:{number}")
    assert offenders == [], offenders
