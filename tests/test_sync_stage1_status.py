"""Device sync stage 1: off by default, no route when off, admin-only status page when on."""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db import Base, get_db
from app.main import app, templates
from app.models import AdminAccount
from app.security import hash_password
from app.sync_status_routes import register_sync_routes
from tests.shared_test_db import file_backed_engine

PW = "Sync-Stage1-Admin-Pass-123!"


def _paths(a):
    found = set()
    for route in a.router.routes:
        inner = getattr(route, "original_router", None)
        found |= {getattr(r, "path", None) for r in (inner.routes if inner is not None else [route])}
    return found


def test_sync_is_off_by_default_and_the_real_app_has_no_sync_route():
    assert Settings.model_fields["sync_enabled"].default is False
    assert "/sync/status" not in _paths(app)


def test_register_does_nothing_when_off_and_adds_the_route_when_on():
    off = FastAPI()
    assert register_sync_routes(off, templates, enabled=False, role="main") is False
    assert "/sync/status" not in _paths(off)
    on = FastAPI()
    assert register_sync_routes(on, templates, enabled=True, role="main") is True
    assert "/sync/status" in _paths(on)
    # The manager's conflict list is part of the same router and exists only when sync is on (9 Dec 2026).
    assert "/sync/conflicts" in _paths(on)


def test_device_role_must_be_main_or_secondary():
    base = dict(database_url="postgresql+psycopg://u:p@127.0.0.1/db", session_secret="x" * 40)
    assert Settings(**base, sync_device_role=" Secondary ").sync_device_role == "secondary"
    # A value typed into .env by hand arrives quoted often enough, and it is the same choice as the bare one.
    assert Settings(**base, sync_device_role='"main"').sync_device_role == "main"
    assert Settings(**base, sync_device_role="'secondary'").sync_device_role == "secondary"
    # The refusal names the value it read: an installer run that stopped here could not say which value it had, and
    # every message after it pointed at the wrong cause (9 Dec 2026).
    with pytest.raises(ValueError) as refused:
        Settings(**base, sync_device_role="primary")
    assert 'primary' in str(refused.value)


@pytest.fixture()
def enabled_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_sync_stage1_status.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add(AdminAccount(username="sync-admin", password_hash=hash_password(PW), role="system_admin", active=True))
        db.add(AdminAccount(username="sync-finance", password_hash=hash_password(PW), role="finance", active=True))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    before = len(app.router.routes)
    register_sync_routes(app, templates, enabled=True, role="secondary")
    try:
        yield factory
    finally:
        del app.router.routes[before:]
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _login(c, username):
    page = c.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    assert c.post("/login", data={"username": username, "password": PW, "csrf_token": token},
                  follow_redirects=False).status_code == 303


def test_status_page_shows_role_and_opens_for_finance_too(enabled_client):
    """decision 25 (Mo, 3 Dec 2026 12:59 "1"): finance writes like HR."""
    with TestClient(app) as anon:
        assert anon.get("/sync/status", follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as finance:
        _login(finance, "sync-finance")
        fin_page = finance.get("/sync/status")
        assert fin_page.status_code == 200 and "حالة المزامنة" in fin_page.text
    with TestClient(app) as admin:
        _login(admin, "sync-admin")
        page = admin.get("/sync/status")
        assert page.status_code == 200 and "حالة المزامنة" in page.text and "جهاز ثانوي" in page.text
        assert page.headers["cache-control"] == "no-store"
        admin.cookies.set("my_hr_language", "en")
        english = admin.get("/sync/status")
        admin.cookies.set("my_hr_language", "zh")
        chinese = admin.get("/sync/status")
    assert "Secondary device" in english.text and "Sync status" in english.text and "جهاز ثانوي" not in english.text
    assert "从设备" in chinese.text and "同步状态" in chinese.text and "جهاز ثانوي" not in chinese.text


_BASE = dict(database_url="postgresql+psycopg://u:p@127.0.0.1/db", session_secret="x" * 40)


@pytest.mark.parametrize("bad", ["", "a" * 65, "has space", "-lead", "dot/slash"])
def test_device_id_shape_is_checked_always(bad):
    with pytest.raises(ValueError):
        Settings(**_BASE, sync_device_id=bad)


def test_device_id_64_chars_is_accepted():
    assert Settings(**_BASE, sync_device_id="a" * 64).sync_device_id == "a" * 64


def test_the_main_device_may_carry_any_name_and_only_the_others_are_kept_off_main():
    """The main device names itself whatever the owner chose; a secondary device may not take the name "main".

    This test used to require the main device to be named exactly "main", which the settings no longer do: the
    installer once wrote a name this check refused and the laptop would not open at all. The rule that matters is
    the other one, and it is asserted below.
    """
    assert Settings(**_BASE, sync_enabled=True, sync_device_role="main", sync_device_id="office-pc").sync_device_id == "office-pc"
    assert Settings(**_BASE, sync_enabled=True, sync_device_role="main").sync_device_id == "main"


def test_enabled_secondary_device_must_not_be_named_main():
    with pytest.raises(ValueError):
        Settings(**_BASE, sync_enabled=True, sync_device_role="secondary")  # default id is main
    assert Settings(**_BASE, sync_enabled=True, sync_device_role="secondary", sync_device_id="fin-pc")


def test_role_and_id_pairing_is_not_enforced_while_sync_is_off():
    assert Settings(**_BASE, sync_device_role="secondary").sync_device_id == "main"
