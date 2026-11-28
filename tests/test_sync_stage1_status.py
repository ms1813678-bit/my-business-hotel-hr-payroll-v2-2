"""Device sync stage 1: off by default, no route when off, admin-only status page when on."""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.db import Base, get_db
from app.main import app, templates
from app.models import AdminAccount
from app.security import hash_password
from app.sync_status_routes import register_sync_routes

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


def test_device_role_must_be_main_or_secondary():
    base = dict(database_url="postgresql+psycopg://u:p@127.0.0.1/db", session_secret="x" * 40)
    assert Settings(**base, sync_device_role=" Secondary ").sync_device_role == "secondary"
    with pytest.raises(ValueError):
        Settings(**base, sync_device_role="primary")


@pytest.fixture()
def enabled_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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


def test_status_page_is_admin_only_and_shows_role(enabled_client):
    with TestClient(app) as anon:
        assert anon.get("/sync/status", follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as finance:
        _login(finance, "sync-finance")
        assert finance.get("/sync/status", follow_redirects=False).status_code in (303, 401, 403)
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
