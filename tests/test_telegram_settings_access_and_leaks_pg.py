"""Telegram settings: only the system administrator can see or change them, and neither the bot token
nor the binding nonce ever reaches logs, error pages, other pages or the audit trail.
Synthetic accounts and a fake token only."""
import json
import logging
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.alert_isolation import no_alert_retries  # noqa: F401
from app import main, telegram_alerts as tg
from app.models import AdminAccount, AuditLog
from app.security import hash_password
from app.telegram_alerts import get_config
from tests.test_telegram_login_alerts_pg import FAKE_CHAT, FAKE_TOKEN, PASSWORD, WRONG, pg_alerts  # noqa: F401

POSTS = ("/settings/telegram", "/settings/telegram/bind-link", "/settings/telegram/bind-confirm",
         "/settings/telegram/test")


def _add(factory, username, role):
    with factory.begin() as db:
        db.add(AdminAccount(username=username, password_hash=hash_password(PASSWORD), active=True, role=role))


def _sign_in(client, username):
    page = client.get("/login")
    tok = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    r = client.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": tok},
                    follow_redirects=False)
    assert r.status_code in (302, 303)


def _csrf(client):
    page = client.get("/settings/password")
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)


def _config(factory):
    with factory() as db:
        return get_config(db)


def _issue_nonce(factory):
    with factory.begin() as db:
        return tg.generate_bind_nonce(db, actor="test")


@pytest.mark.parametrize("role", ["finance", "assistant_manager"])
def test_other_roles_cannot_see_the_telegram_block_token_chat_or_nonce(pg_alerts, role):  # noqa: F811
    factory, _ = pg_alerts
    nonce = _issue_nonce(factory)
    with factory.begin() as db:
        tg._save_record(db, {**(tg._load_record(db) or {}), "bot_username": "synbot"}, "test")
    _add(factory, "syn-" + role, role)
    with TestClient(main.app) as client:
        _sign_in(client, "syn-" + role)
        for url in ("/settings/password", "/settings"):
            body = client.get(url).text
            assert 'id="telegram-settings"' not in body
            for secret in (FAKE_TOKEN, nonce, FAKE_CHAT, "synbot", "t.me/"):
                assert secret not in body, (url, secret)


@pytest.mark.parametrize("role", ["finance", "assistant_manager"])
@pytest.mark.parametrize("url", POSTS)
def test_other_roles_cannot_change_anything(pg_alerts, role, url):  # noqa: F811
    factory, sent = pg_alerts
    before = _config(factory)
    _add(factory, "syn-" + role, role)
    with TestClient(main.app) as client:
        _sign_in(client, "syn-" + role)
        r = client.post(url, data={"csrf_token": _csrf(client), "bot_token": "999:EVIL", "chat_id": "666",
                                   "language": "zh", "enabled": "", "current_password": PASSWORD},
                        follow_redirects=False)
    assert r.status_code in (401, 403), (url, r.status_code)
    after = _config(factory)
    assert after == before and after["bot_token"] == FAKE_TOKEN and after["chat_id"] == FAKE_CHAT
    assert after["enabled"] is True
    assert not [m for m in sent if "EVIL" in json.dumps(m)]
    with factory() as db:
        assert db.query(AuditLog).filter(AuditLog.action.like("telegram%")).count() == 0


def test_signed_out_visitor_cannot_post(pg_alerts):  # noqa: F811
    with TestClient(main.app) as client:
        for url in POSTS:
            r = client.post(url, data={"bot_token": "999:EVIL"}, follow_redirects=False)
            assert r.status_code in (303, 307, 401, 403, 400, 422) and "/settings/password?tg=saved" not in r.headers.get("location", "")


# --- no token / nonce leak ---------------------------------------------------------------------

def _all_text(factory, caplog, capsys, bodies):
    out, err = capsys.readouterr()
    with factory() as db:
        audit = db.execute(text("SELECT coalesce(old_value,'')||coalesce(new_value,'')||coalesce(reason,'') "
                                "FROM audit_logs")).scalars().all()
    return "\n".join(bodies + [caplog.text, out, err] + list(audit))


def test_token_and_nonce_never_leak_through_flows_logs_errors_or_audit(pg_alerts, monkeypatch, caplog, capsys):  # noqa: F811
    factory, sent = pg_alerts
    caplog.set_level(logging.DEBUG)
    nonce_box = []

    def boom(request, timeout=None):  # a network error whose text carries the request URL
        raise OSError("connect failed for " + request.full_url)

    bodies = []
    with TestClient(main.app, raise_server_exceptions=False) as client:
        _sign_in(client, "tg-admin")
        form = {"csrf_token": _csrf(client), "current_password": PASSWORD, "chat_id": "", "language": "en",
                "enabled": "on"}
        # token verified through a failing network: error page path
        monkeypatch.setattr(tg.urllib.request, "urlopen", boom)
        r = client.post("/settings/telegram", data={**form, "bot_token": "777:SYNTH-NEW-TOKEN"},
                        follow_redirects=True)
        bodies.append(r.text)
        assert "777:SYNTH-NEW-TOKEN" not in r.text
        for url in ("/settings/telegram/test", "/settings/telegram/bind-confirm", "/settings/telegram/bind-link"):
            bodies.append(client.post(url, data=form, follow_redirects=True).text)
            if url.endswith("bind-link"):  # the nonce issued by the route itself
                nonce_box.append(_config(factory)["bind_nonce"])
        nonce_box.append(_issue_nonce(factory))
        bodies.append(client.post("/settings/telegram/bind-confirm", data=form, follow_redirects=True).text)
        # a wrong-password attempt and a lockout also produce pages and alerts
        bodies.append(client.post("/settings/telegram/test", data={**form, "current_password": WRONG},
                                  follow_redirects=True).text)
        # alert delivery failing in the background
        tg.send_login_event_async("login_success", "tg-admin")
        tg.wait_for_alerts(10)
    assert len(nonce_box) == 2 and all(nonce_box)
    blob = _all_text(factory, caplog, capsys, bodies)
    for secret in (FAKE_TOKEN, "777:SYNTH-NEW-TOKEN", "SYNTH-NEW-TOKEN", PASSWORD, WRONG):
        assert secret not in blob, secret
    # the nonce may appear only to the system administrator inside the bind link (a rendered page),
    # never in logs, stdout/stderr or the audit trail
    out_of_pages = _all_text(factory, caplog, capsys, [])
    assert not [n for n in nonce_box if n in out_of_pages]
    assert "Traceback" not in blob


def test_admin_page_shows_the_nonce_only_inside_the_bind_link_and_never_the_token(pg_alerts):  # noqa: F811
    factory, _ = pg_alerts
    with factory.begin() as db:
        tg._save_record(db, {**(tg._load_record(db) or {}), "bot_username": "synbot"}, "test")
    nonce = _issue_nonce(factory)
    with TestClient(main.app) as client:
        _sign_in(client, "tg-admin")
        body = client.get("/settings/password").text
    assert FAKE_TOKEN not in body and "SYNTH" not in body
    assert body.count(nonce) == 1 and "t.me/synbot?start=" + nonce in body


def test_successful_save_and_bind_never_put_token_or_chat_id_in_audit_logs_or_other_pages(  # noqa: F811
        pg_alerts, monkeypatch, caplog, capsys):
    factory, _ = pg_alerts
    caplog.set_level(logging.DEBUG)
    new_token, new_chat = "888:SYNTH-SAVED-TOKEN", "31415926"
    nonce_box = []

    class Ok:
        def __init__(self, body):
            self.body = body

        def read(self):
            return json.dumps(self.body).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(request, timeout=None):
        if request.full_url.endswith("/getMe"):
            return Ok({"ok": True, "result": {"username": "synbot"}})
        if request.full_url.endswith("/getUpdates"):
            return Ok({"ok": True, "result": [{"message": {"text": "/start " + nonce_box[-1],
                                                           "chat": {"id": int(new_chat), "type": "private"}}}]})
        return Ok({"ok": True, "result": {}})

    monkeypatch.setattr(tg.urllib.request, "urlopen", fake)
    pages = {}
    _add(factory, "syn-finance-x", "finance")
    with TestClient(main.app) as client:
        _sign_in(client, "tg-admin")
        form = {"csrf_token": _csrf(client), "current_password": PASSWORD, "chat_id": "", "language": "en",
                "enabled": "on"}
        r = client.post("/settings/telegram", data={**form, "bot_token": new_token}, follow_redirects=True)
        assert "tg=saved" in str(r.url) or "saved" in r.text.lower() or r.status_code == 200
        assert _config(factory)["bot_token"] == new_token
        client.post("/settings/telegram/bind-link", data=form, follow_redirects=True)
        nonce_box.append(_config(factory)["bind_nonce"])
        client.post("/settings/telegram/bind-confirm", data=form, follow_redirects=True)
        assert _config(factory)["chat_id"] == new_chat
        client.post("/settings/telegram/test", data=form, follow_redirects=True)
        pages["admin"] = client.get("/settings/password").text
        pages["admin_hub"] = client.get("/settings").text
    with TestClient(main.app) as client:
        _sign_in(client, "syn-finance-x")
        for url in ("/settings/password", "/settings", "/"):
            pages["finance" + url] = client.get(url).text
    out, err = capsys.readouterr()
    with factory() as db:
        rows = db.execute(text("SELECT action, coalesce(old_value,'')||'|'||coalesce(new_value,'')||'|'||"
                               "coalesce(reason,'') FROM audit_logs")).all()
    actions = {a for a, _ in rows}
    assert {"telegram_alerts_configured", "telegram_bind_link_created", "telegram_alerts_chat_bound"} <= actions
    sinks = "\n".join([caplog.text, out, err] + [v for _, v in rows])
    for secret in (new_token, "SYNTH-SAVED-TOKEN", FAKE_TOKEN, new_chat, nonce_box[0]):
        assert secret not in sinks, secret
    for name, body in pages.items():
        assert new_token not in body and "SYNTH-SAVED-TOKEN" not in body and FAKE_TOKEN not in body, name
        if name.startswith("finance"):
            assert new_chat not in body and nonce_box[0] not in body, name
    assert pages["admin"].count(new_chat) >= 1  # the administrator sees the bound chat id on the page
