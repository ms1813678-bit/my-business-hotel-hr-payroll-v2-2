"""The answer a request gets once its session is gone (batch 45 item 3).

6 Dec 2026 (batch 45 item 3): a browser form POST after the session ended used to land on a dead 403 page
and lose everything typed. The form now goes to /login?expired=1&next=<screen>, an API/scripted call keeps the 401
it already relied on, and the next= screen is used after sign-in only when it is a safe same-site path.
reviewer3 flagged the behaviour as uncovered; this file covers it. Tests only: no app change.

Synthetic data only. Runs on an in-memory SQLite database with a real login, like test_forms_screens.
"""
import re
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, AdminSession
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Session-Expiry-Test-Password-123!"
HTML = {"accept": "text/html,application/xhtml+xml"}
EXPIRED_MESSAGE = "انتهت جلستك قبل حفظ ما كتبته، ولم تُحفظ البيانات المدخلة. سجّل الدخول من جديد وأعد إدخالها."


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_session_expiry_answers.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add(AdminAccount(username="expiry-admin", password_hash=hash_password(PASSWORD), active=True,
                            role="system_admin"))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as test_client:
            test_client.factory = factory
            yield test_client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def csrf_token(page):
    match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    assert match, "every signed-in form page carries a csrf token"
    return match.group(1)


def sign_in(client):
    page = client.get("/login")
    response = client.post("/login", data={"username": "expiry-admin", "password": PASSWORD,
                                           "csrf_token": csrf_token(page)}, follow_redirects=False)
    assert response.status_code == 303
    return csrf_token(client.get("/employees"))


def end_the_session(client):
    """Delete the server-side session row: the signed cookie survives, the session does not."""
    with client.factory() as db:
        db.query(AdminSession).delete()
        db.commit()


def test_browser_form_post_after_the_session_ended_returns_the_login_page_with_its_screen(client):
    token = sign_in(client)
    end_the_session(client)
    response = client.post("/departments", data={"name": "Expiry Dept", "csrf_token": token},
                           headers=HTML, follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/login?expired=1&next=")
    assert unquote(location.split("next=", 1)[1]) == "/departments"
    # The answer cleared the session with it, so the next browser page is the plain login page, not the reason page.
    following = client.get("/employees", headers=HTML, follow_redirects=False)
    assert following.status_code == 303 and following.headers["location"] == "/login"


def test_browser_form_post_keeps_the_query_string_of_the_screen(client):
    token = sign_in(client)
    end_the_session(client)
    response = client.post("/departments?month=2026-12&stored=1", data={"name": "Expiry Dept", "csrf_token": token},
                           headers=HTML, follow_redirects=False)
    assert response.status_code == 303
    assert unquote(response.headers["location"].split("next=", 1)[1]) == "/departments?month=2026-12&stored=1"


def test_scripted_read_still_gets_401(client):
    sign_in(client)
    end_the_session(client)
    page = client.get("/employees", headers={"accept": "application/json"}, follow_redirects=False)
    assert page.status_code == 401
    assert page.headers.get("www-authenticate") == "Session"


def test_scripted_post_still_gets_401(client):
    token = sign_in(client)
    end_the_session(client)
    # A POST from a script (no text/html accept) keeps the 401, never a redirect it cannot follow.
    scripted = client.post("/departments", data={"name": "Expiry Dept", "csrf_token": token},
                           headers={"accept": "application/json"}, follow_redirects=False)
    assert scripted.status_code == 401
    assert scripted.headers.get("www-authenticate") == "Session"


@pytest.mark.parametrize("unsafe", [
    "//evil.example/employees",
    "/\\evil.example/employees",
    "/employees%0ALocation: https://evil.example",
    "/employees%0DLocation: https://evil.example",
    "https://evil.example/employees",
    "javascript:alert(1)",
    "employees",
])
def test_unsafe_next_is_refused_after_sign_in(client, unsafe):
    page = client.get("/login")
    response = client.post("/login?next=" + unsafe, data={"username": "expiry-admin", "password": PASSWORD,
                                                          "csrf_token": csrf_token(page)}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_safe_local_next_returns_the_screen_after_sign_in(client):
    page = client.get("/login")
    response = client.post("/login?next=%2Femployees%3Fmonth%3D2026-12", data={
        "username": "expiry-admin", "password": PASSWORD, "csrf_token": csrf_token(page)}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/employees?month=2026-12"


def test_login_page_explains_the_expired_session(client):
    page = client.get("/login?expired=1")
    assert page.status_code == 200
    assert EXPIRED_MESSAGE in page.text
    assert EXPIRED_MESSAGE not in client.get("/login").text
