"""The pairing screen's three refusals are read in the page's language, on the page.

The thirteenth screen that branches on an error code was the only one with no render measurement: the pairing routes
mount only on the main device with SYNC_ENABLED=true (`serves_devices`), so the suite's default app has no
/sync/devices/new and nothing could ask it for a page. That is a harness gap, not a product gap, and this file closes it
by registering the real router and signing in the way the app signs a person in: a cookie signed with the session
secret, carrying the username, the session version and a live server-side session row. No auth dependency is
overridden, so the request goes through the real `require_system_admin` and the real `csrf_protect`; the CSRF token in
the form is the one the session carries.

Each refusal is asserted on the page, in all three languages: Arabic reads Arabic, English and Chinese carry no Arabic
character. The three sentences are the ones the template prints for `name`, `taken` and `role`.
"""
from __future__ import annotations

import json
from base64 import b64encode
from types import SimpleNamespace

import pytest
from itsdangerous import TimestampSigner

ARABIC = __import__("re").compile(r"[\u0600-\u06FF]")

CSRF = "pair-screen-csrf-token"

# The sentence the template prints for each refusal, in the language of the page. The Arabic is the template's own text;
# the other two are the catalog's entries for it.
SENTENCES = {
    "name": {
        "ar": "اسم الجهاز غير صالح. استخدم حروفا إنجليزية وأرقاما وشرطة فقط.",
        "en": "The device name is not valid. Use English letters, digits and dashes only.",
        "zh": "设备名称无效。只能使用英文字母、数字和连字符。",
    },
    "taken": {
        "ar": "هذا الاسم مستخدم من قبل. اختر اسما جديدا.",
        "en": "This name is already used. Choose a new name.",
        "zh": "此名称已被使用。请选择新名称。",
    },
    "role": {
        "ar": "الدور غير صالح.",
        "en": "The role is not valid.",
        "zh": "角色无效。",
    },
}
LANGUAGES = ("ar", "en", "zh")

# The refusals are posted as forms. `name` fails the device-id shape, `taken` collides with a device already stored, and
# `role` names a role no visibility rule knows.
FORMS = {
    "name": {"new_device_id": "bad name!", "intended_role": "assistant_manager"},
    "taken": {"new_device_id": "taken-1", "intended_role": "assistant_manager"},
    "role": {"new_device_id": "assistant-9", "intended_role": "no_such_role"},
}


@pytest.fixture(scope="module")
def client():
    """The real app, on an in-memory database, with the pairing router mounted and a signed-in session."""
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import app.db as appdb
    import app.main as main
    from app.db import Base
    from app.dependencies import ROLE_SYSTEM_ADMIN
    from app.models import AdminAccount, AdminSession, SyncDeviceState
    from app.sync_device_pair_routes import register_sync_device_pair_routes

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    saved = (main.SessionLocal, appdb.SessionLocal)
    main.SessionLocal = appdb.SessionLocal = maker
    with maker() as db:
        db.add(AdminAccount(id=1, username="pair-admin", password_hash="x", active=True,
                            role=ROLE_SYSTEM_ADMIN, session_version=1, must_change_password=False,
                            pending_credential_reset=False))
        db.add(AdminSession(id="pair-session", admin_account_id=1))
        db.add(SyncDeviceState(device_id="taken-1", role="assistant_manager", status="active"))
        db.commit()

    # Sync is off in the default settings, and the pairing routes only exist on the main device with it on. The router
    # is mounted here rather than in the app so this file does not depend on the hotel's environment.
    settings = SimpleNamespace(sync_enabled=True, sync_device_role="main", sync_device_id="main",
                               sync_lan_enabled=False)
    before = len(main.app.routes)
    mounted = register_sync_device_pair_routes(main.app, main.templates, settings)
    try:
        assert mounted, "the pairing router did not mount on a main device with sync enabled"
        yield TestClient(main.app, raise_server_exceptions=False)
    finally:
        main.SessionLocal, appdb.SessionLocal = saved
        del main.app.routes[before:]


def session_cookie() -> str:
    """The session the app itself would set: username, version, live session id, and the CSRF token it carries."""
    from app.config import settings

    payload = {"admin_username": "pair-admin", "admin_session_version": 1, "admin_session_id": "pair-session",
               "_csrf_token": CSRF}
    raw = b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return TimestampSigner(str(settings.session_secret)).sign(raw).decode("utf-8")


def post_refusal(client, refusal: str, language: str):
    response = client.post("/sync/devices/new", data=dict(FORMS[refusal], csrf_token=CSRF),
                           headers={"cookie": f"my_hr_language={language}; session={session_cookie()}"})
    where = f"the {refusal} refusal in {language}"
    assert response.status_code == 422, (f"{where} answered {response.status_code}, not 422: the form accepted a device "
                                         f"it should refuse. Body starts: {response.text[:300]}")
    return where, response.text


@pytest.mark.parametrize("refusal", sorted(SENTENCES))
@pytest.mark.parametrize("language", LANGUAGES)
def test_each_refusal_is_read_in_the_language_of_the_page(client, refusal, language):
    where, body = post_refusal(client, refusal, language)
    sentence = SENTENCES[refusal][language]
    assert sentence in body, (f"{where} does not print {sentence!r}: the refusal is not translated on the page, or the "
                              f"page is not the pairing screen. Body starts: {body[:300]}")
    if language == "ar":
        assert ARABIC.search(body), f"{where} lost the Arabic page itself"
    else:
        leftover = ARABIC.findall(body)
        assert not leftover, f"{where} still carries {len(leftover)} Arabic characters: {''.join(leftover[:40])}"


def test_the_form_opens_on_a_signed_in_session_and_names_the_new_device(client):
    """The GET half: the page renders for a signed-in administrator, so the three refusals above are posted at a screen
    that exists rather than at a 404 that happens to answer 422 on the POST."""
    response = client.get("/sync/devices/new", headers={"cookie": f"my_hr_language=ar; session={session_cookie()}"})
    assert response.status_code == 200, response.text[:300]
    assert "ربط جهاز جديد" in response.text
    assert 'name="csrf_token"' in response.text
