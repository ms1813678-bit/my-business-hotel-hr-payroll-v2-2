"""Item 6 (a), Q6.1 option 2: pair a new device in place of a refused one, and pair a new device. Main device, system admin only."""
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app, templates
from app.models import AuditLog, SyncDeviceState, SyncPairingSlot
from app.sync_device_pair_routes import register_sync_device_pair_routes, suggest_name
from tests.test_sync_step3_refused_list import _login, _paths, _refuse, lst  # noqa: F401
from tests.test_sync_stage4_push import env  # noqa: F401

CODE = re.compile(r'font-family:monospace;text-align:center">([^<]+)<')
ON = SimpleNamespace(sync_enabled=True, sync_device_role="main", sync_device_id="main", sync_lan_enabled=False, sync_tls_dir="x")


@pytest.fixture()
def pair(lst):  # noqa: F811
    before = len(app.router.routes)
    assert register_sync_device_pair_routes(app, templates, ON)
    try:
        yield lst
    finally:
        del app.router.routes[before:]


def _token(c, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text).group(1)


def test_routes_exist_on_an_enabled_main_device_only():
    for kw, expected in ((dict(sync_enabled=True, sync_device_role="main"), True), (dict(sync_enabled=True, sync_device_role="secondary"), False),
                         (dict(sync_enabled=False, sync_device_role="main"), False)):
        probe = FastAPI()
        assert register_sync_device_pair_routes(probe, templates, SimpleNamespace(**kw, sync_device_id="main")) is expected
        assert ("/sync/devices/new" in _paths(probe)) is expected


def test_finance_opens_what_hr_opens_and_the_assistant_stays_out(pair):
    """decision 25 (Mo, 3 Dec 2026 12:59 "1"): finance writes like HR, so finance opens the pairing screens; the assistant is still refused."""
    path = "/sync/devices/replace/" + pair.fin
    with TestClient(app) as anon:
        assert anon.get(path, follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as c:
        _login(c, pair.fin_user)
        assert c.get(path).status_code == 200 and c.get("/sync/devices/new").status_code == 200
        assert c.post(path, data={"csrf_token": "x", "new_device_id": "fin-2"}).status_code == 403  # CSRF still required
    with TestClient(app) as c:
        _login(c, pair.asst_user)
        assert c.get(path).status_code == 403 and c.get("/sync/devices/new").status_code == 403
        assert c.post(path, data={"csrf_token": "x", "new_device_id": "asst-2"}).status_code == 403
        assert c.post("/sync/devices/new", data={"csrf_token": "x", "new_device_id": "n-1", "intended_role": "finance"}).status_code == 403


def test_a_post_without_the_csrf_token_changes_nothing(pair):
    with TestClient(app) as c:
        _login(c, pair.admin)
        r = c.post("/sync/devices/replace/" + pair.fin, data={"new_device_id": "fin-new"})
        assert r.status_code == 403
    with pair.factory() as db:
        assert db.get(SyncDeviceState, pair.fin).status == "active" and db.get(SyncPairingSlot, "fin-new") is None


def test_replace_shows_a_suggested_name_and_the_old_role_then_issues_a_one_time_code_and_revokes_the_old_device(pair):
    path = "/sync/devices/replace/" + pair.fin
    with TestClient(app) as c:
        _login(c, pair.admin)
        page = c.get(path)
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
        assert 'value="fin-' in page.text and "مدير المالية" in page.text
        name = "fin-replace-" + pair.tag
        r = c.post(path, data={"csrf_token": _token(c, path), "new_device_id": name})
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        code = CODE.search(r.text).group(1)
        assert len(code) >= 8 and name in r.text
        assert code not in c.get(path).text and code not in c.get("/sync/refused").text
    with pair.factory() as db:
        assert db.get(SyncDeviceState, pair.fin).status == "revoked" and db.get(SyncDeviceState, pair.fin).credential_hash is None
        slot = db.get(SyncPairingSlot, name)
        assert slot is not None and slot.intended_role == "finance" and code not in slot.record_json
        rows = db.scalars(select(AuditLog).where(AuditLog.action.like("sync_%"))).all()
        assert {"sync_device_revoked", "sync_pairing_issued", "sync_device_replacement_started"} <= {r.action for r in rows}
        assert all(code not in (r.new_value or "") for r in rows)
        # the code really pairs a new device with the old role, under the new name
        from app.sync_device_auth import redeem_with_credential
        from app.sync_pairing import OK
        result, token = redeem_with_credential(db, slot=name, device_id=name, typed=code, now=datetime.now(timezone.utc),
                                               max_failures=5, reserved=("main",))
        assert result == OK and token and db.get(SyncDeviceState, name).role == "finance"
        db.rollback()


def test_a_taken_invalid_or_reserved_name_is_refused_and_nothing_changes(pair):
    path = "/sync/devices/replace/" + pair.fin
    with TestClient(app) as c:
        _login(c, pair.admin)
        tok = _token(c, path)
        for bad in (pair.asst, "main", "has space", "-x", "x" * 65, "../x"):
            r = c.post(path, data={"csrf_token": tok, "new_device_id": bad})
            assert r.status_code in (422, 400), (bad, r.status_code)
            assert not CODE.search(r.text)
    with pair.factory() as db:
        assert db.get(SyncDeviceState, pair.fin).status == "active"
        assert db.scalars(select(AuditLog).where(AuditLog.action == "sync_pairing_issued")).first() is None


def test_an_unknown_device_gives_404(pair):
    with TestClient(app) as c:
        _login(c, pair.admin)
        assert c.get("/sync/devices/replace/nope-" + pair.tag).status_code == 404


def test_pair_a_new_device_takes_a_role_and_revokes_nothing(pair):
    with TestClient(app) as c:
        _login(c, pair.admin)
        tok = _token(c, "/sync/devices/new")
        name = "asst-new-" + pair.tag
        bad = c.post("/sync/devices/new", data={"csrf_token": tok, "new_device_id": name, "intended_role": "root"})
        assert bad.status_code == 422
        r = c.post("/sync/devices/new", data={"csrf_token": tok, "new_device_id": name, "intended_role": "assistant_manager"})
        assert r.status_code == 200 and CODE.search(r.text)
    with pair.factory() as db:
        assert db.get(SyncPairingSlot, name).intended_role == "assistant_manager"
        assert all(d.status == "active" for d in db.scalars(select(SyncDeviceState)).all())


def test_suggestion_raises_the_number_until_the_name_is_free(pair):
    with pair.factory() as db:
        db.add(SyncDeviceState(device_id="box-2", role="finance", credential_hash=None))
        db.flush()
        assert suggest_name(db, "box-1") == "box-3" and suggest_name(db, "box") == "box-3" and suggest_name(db, "main-1", "main") == "main-2"
        db.rollback()


def test_the_status_page_lists_devices_with_the_replace_button_only_for_a_refused_one(pair):
    from app.sync_status_routes import register_sync_routes
    before = len(app.router.routes)
    _refuse(pair)
    register_sync_routes(app, templates, enabled=True, role="main")
    try:
        with TestClient(app) as c:
            _login(c, pair.admin)
            text = c.get("/sync/status").text
    finally:
        del app.router.routes[before:]
    assert pair.fin in text and pair.asst in text and "مرفوض بعد استرجاع نسخة" in text
    assert text.count('href="/sync/devices/replace/') == 1 and 'href="/sync/devices/replace/%s"' % pair.fin in text
    assert 'href="/sync/devices/new"' in text


def test_resubmitting_the_pair_form_does_not_kill_the_code_just_shown(pair):
    """G-F5: a refresh or a double click re-sends the form; the earlier code must stay the valid one."""
    with TestClient(app) as c:
        _login(c, pair.admin)
        page = c.get("/sync/devices/new")
        tok = _token(c, "/sync/devices/new")
        import re as _re
        key = _re.search(r'name="submission_key" value="([0-9a-f]{32})"', page.text).group(1)
        name = "asst-dup-" + pair.tag
        data = {"csrf_token": tok, "submission_key": key, "new_device_id": name, "intended_role": "assistant_manager"}
        first = c.post("/sync/devices/new", data=data)
        assert first.status_code == 200 and CODE.search(first.text)
        with pair.factory() as db:
            before = db.get(SyncPairingSlot, name).record_json
        second = c.post("/sync/devices/new", data=data, follow_redirects=False)
        assert second.status_code == 303 and second.headers["location"] == "/sync/status"
        with pair.factory() as db:
            assert db.get(SyncPairingSlot, name).record_json == before
