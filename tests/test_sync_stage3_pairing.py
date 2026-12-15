"""Sync stage 3: pairing endpoints and device credential. Off by default; JSON only; token stored as a hash."""
import hashlib
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app import sync_pairing_routes as routes
from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, SyncDeviceState, SyncPairingSlot
from app.security import hash_password
from app.sync_pairing_routes import register_sync_pairing_routes
from tests.shared_test_db import file_backed_engine

PW = "Sync-Stage3-Admin-Pass-123!"


def _paths(a):
    found = set()
    for route in a.router.routes:
        inner = getattr(route, "original_router", None)
        found |= {getattr(r, "path", None) for r in (inner.routes if inner is not None else [route])}
    return found


def test_off_by_default_no_route_in_real_app_and_register_adds_nothing_when_off():
    assert not any(p and p.startswith(("/sync/pairing", "/sync/device")) for p in _paths(app))
    off = FastAPI()
    assert register_sync_pairing_routes(off, enabled=False, main_device_id="main") is False
    assert not any(p and p.startswith("/sync/") for p in _paths(off))
    on = FastAPI()
    assert register_sync_pairing_routes(on, enabled=True, main_device_id="main") is True
    assert {"/sync/pairing/issue", "/sync/pairing/redeem", "/sync/device/ping"} <= _paths(on)


@pytest.fixture()
def env(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_sync_stage3_pairing.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        for name, role in (("s3-admin", "system_admin"), ("s3-finance", "finance")):
            db.add(AdminAccount(username=name, password_hash=hash_password(PW), role=role, active=True))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    before = len(app.router.routes)
    from app.main import templates
    register_sync_pairing_routes(app, enabled=True, main_device_id="main", templates=templates)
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
    home = c.get("/")  # the token is renewed at sign-in; the logout form on any page carries the new one
    return re.search(r'name="csrf_token" value="([^"]+)"', home.text).group(1)


def _issue(admin, csrf, slot="s1", role="finance"):
    r = admin.post("/sync/pairing/issue", data={"slot": slot, "intended_role": role, "csrf_token": csrf})
    assert r.status_code == 200, r.text
    return r.json()["code"]


def _redeem(c, slot="s1", device="fin-pc", code="x"):
    return c.post("/sync/pairing/redeem", json={"slot": slot, "device_id": device, "code": code})


def _auth(device, token):
    return {"X-Sync-Device": device, "Authorization": "Bearer " + token}


def test_issue_is_admin_only_needs_csrf_and_valid_input(env):
    """Pairing a device is infrastructure like backup/restore: system-admin only (3 Dec 2026 20:08)."""
    with TestClient(app) as anon:
        assert anon.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "finance"},
                         follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as fin:
        fcsrf = _login(fin, "s3-finance")
        assert fin.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "finance", "csrf_token": fcsrf},
                        follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as admin:
        csrf = _login(admin, "s3-admin")
        assert admin.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "finance"}).status_code == 403
        assert admin.post("/sync/pairing/issue", data={"slot": "bad slot!", "intended_role": "finance",
                                                       "csrf_token": csrf}).status_code == 422
        assert admin.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "root",
                                                       "csrf_token": csrf}).status_code == 422
        r = admin.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "finance", "csrf_token": csrf})
        body = r.json()
        assert r.headers["cache-control"] == "no-store"
        assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", body["code"]) and body["expires_in_minutes"] == 10


def test_pair_then_ping_and_token_is_stored_only_as_hash(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        code = _issue(admin, _login(admin, "s3-admin"))
        r = _redeem(dev, code=code)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        body = r.json()
        assert body["role"] == "finance" and body["device_id"] == "fin-pc" and len(body["token"]) >= 40
        with env() as db:
            st = db.get(SyncDeviceState, "fin-pc")
            assert st.credential_hash and st.credential_hash != body["token"] and len(st.credential_hash) == 64
            assert body["token"] not in db.get(SyncPairingSlot, "s1").record_json
        ok = dev.get("/sync/device/ping", headers=_auth("fin-pc", body["token"]))
        assert ok.status_code == 200 and ok.json() == {"device_id": "fin-pc", "role": "finance"}
        for headers in ({}, {"X-Sync-Device": "fin-pc"}, {"Authorization": "Bearer " + body["token"]},
                        _auth("fin-pc", body["token"] + "x"), _auth("other", body["token"]),
                        _auth("fin-pc", ""), {"X-Sync-Device": "fin-pc", "Authorization": "Basic abc"}):
            assert dev.get("/sync/device/ping", headers=headers).status_code == 401


def test_code_is_single_use(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        code = _issue(admin, _login(admin, "s3-admin"))
        assert _redeem(dev, code=code).status_code == 200
        assert _redeem(dev, device="other-pc", code=code).status_code == 403


def test_every_failure_has_the_same_answer(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        code = _issue(admin, _login(admin, "s3-admin"))
        answers = {
            "wrong": _redeem(dev, code="AAAA-AAAA"),
            "unknown slot": _redeem(dev, slot="nope", code=code),
            "bad slot": _redeem(dev, slot="a b", code=code),
            "reserved id": _redeem(dev, device="main", code=code),
            "bad id": _redeem(dev, device="../x", code=code),
            "long code": _redeem(dev, code="A" * 100),
        }
        for name, r in answers.items():
            assert (r.status_code, r.json()) == (403, {"detail": "pairing failed"}), name
        # none of the refusals above used up the real code (reserved/bad ids stop before the check)
        assert _redeem(dev, code=code).status_code == 200


def test_already_paired_device_is_refused_and_code_not_consumed(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        assert _redeem(dev, code=_issue(admin, csrf)).status_code == 200
        second = _issue(admin, csrf, role="assistant_manager")
        assert _redeem(dev, code=second).status_code == 403          # same device id again
        assert _redeem(dev, device="asst-pc", code=second).status_code == 200  # code was not consumed
        with env() as db:
            assert db.get(SyncDeviceState, "fin-pc").role == "finance"


def test_wrong_codes_lock_the_slot(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        code = _issue(admin, _login(admin, "s3-admin"))
        for _ in range(routes.PAIRING_MAX_FAILURES):
            assert _redeem(dev, code="AAAA-AAAA").status_code == 403
        assert _redeem(dev, code=code).status_code == 403
        with env() as db:
            assert db.get(SyncDeviceState, "fin-pc") is None


def test_revoke_blocks_the_device_and_clears_the_hash(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        token = _redeem(dev, code=_issue(admin, csrf)).json()["token"]
        assert dev.get("/sync/device/ping", headers=_auth("fin-pc", token)).status_code == 200
        assert admin.post("/sync/devices/fin-pc/revoke", data={}).status_code == 403  # no csrf
        assert admin.post("/sync/devices/nope/revoke", data={"csrf_token": csrf}).status_code == 404
        r = admin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf})
        assert r.status_code == 200 and r.json()["status"] == "revoked"
        assert dev.get("/sync/device/ping", headers=_auth("fin-pc", token)).status_code == 401
        with env() as db:
            st = db.get(SyncDeviceState, "fin-pc")
            assert st.status == "revoked" and st.credential_hash is None and st.revoked_by == "s3-admin"
    with TestClient(app) as fin:
        fcsrf = _login(fin, "s3-finance")
        assert fin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": fcsrf},
                        follow_redirects=False).status_code in (303, 401, 403)


def test_authenticate_unit_refuses_hashless_and_revoked(env):
    from app.sync_device_auth import authenticate, hash_token
    with env() as db:
        db.add(SyncDeviceState(device_id="d1", role="finance", status="active"))
        db.add(SyncDeviceState(device_id="d2", role="finance", status="revoked", credential_hash=hash_token("t")))
        db.commit()
        assert authenticate(db, "d1", "t") is None        # paired before stage 3: no credential
        assert authenticate(db, "d2", "t") is None        # revoked
        assert authenticate(db, "d3", "t") is None
        assert authenticate(db, "d1", "no-such-device") is None   # the dummy comparison value never matches a device
        assert authenticate(db, None, "t") is None and authenticate(db, "d1", None) is None
        assert db.scalars(select(SyncDeviceState)).all()


def test_postgresql_pair_ping_revoke_roll_back_cleanly():
    """Same flow on the real PostgreSQL schema (migration 0088 columns), inside a transaction that is rolled back."""
    from datetime import datetime, timezone
    import uuid
    from app.db import engine
    from app.sync_device_auth import authenticate, redeem_with_credential, revoke_with_credential
    from app.sync_pairing_store import issue_slot
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL only")
    now = datetime.now(timezone.utc)
    conn = engine.connect()
    outer = conn.begin()
    try:
        db = sessionmaker(bind=conn, join_transaction_mode="create_savepoint")()
        slot, dev = "pg-" + uuid.uuid4().hex[:8], "dev-" + uuid.uuid4().hex[:8]
        code = issue_slot(db, slot=slot, intended_role="assistant_manager", now=now, lifetime_minutes=10)
        result, token = redeem_with_credential(db, slot=slot, device_id=dev, typed=code, now=now, max_failures=5,
                                               reserved=("main",))
        assert result == "ok" and authenticate(db, dev, token).role == "assistant_manager"
        assert authenticate(db, dev, token + "x") is None
        revoke_with_credential(db, device_id=dev, revoked_by="t", now=now)
        assert authenticate(db, dev, token) is None
    finally:
        outer.rollback()
        conn.close()


def test_malformed_redeem_bodies_get_the_uniform_403(env):
    with TestClient(app) as dev:
        for raw in (b"not json", b"{}", b'{"slot": 1}', b'{"slot":"s1","device_id":"d","code":5}', b""):
            r = dev.post("/sync/pairing/redeem", content=raw, headers={"content-type": "application/json"})
            assert r.status_code == 403 and r.json() == {"detail": "pairing failed"}


def test_audit_rows_for_issue_redeem_and_revoke_and_no_secret_in_them(env):
    from app.models import AuditLog
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        code = _issue(admin, csrf)
        assert _redeem(dev, code="WRONG-ONE").status_code == 403
        token = _redeem(dev, code=code).json()["token"]
        assert admin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf}).status_code == 200
        with env() as db:
            rows = db.scalars(select(AuditLog).where(AuditLog.entity_type == "sync_device").order_by(AuditLog.id)).all()
            assert [(r.action, r.actor, r.entity_id) for r in rows] == [
                ("sync_pairing_issued", "s3-admin", "s1"), ("sync_device_paired", "device:fin-pc", "fin-pc"),
                ("sync_device_revoked", "s3-admin", "fin-pc")]
            blob = " ".join(str(v) for r in rows for v in (r.old_value, r.new_value, r.reason))
            assert code not in blob and token not in blob and code.replace("-", "") not in blob


def test_second_revoke_is_ok_and_keeps_the_first_stamp_and_adds_no_audit_row(env):
    from app.models import AuditLog
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        _redeem(dev, code=_issue(admin, csrf))
        assert admin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf}).status_code == 200
        with env() as db:
            first = db.get(SyncDeviceState, "fin-pc").revoked_at
            db.get(SyncDeviceState, "fin-pc").revoked_by = "first-admin"
            db.commit()
        assert admin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf}).status_code == 200
        with env() as db:
            st = db.get(SyncDeviceState, "fin-pc")
            assert st.revoked_by == "first-admin" and st.revoked_at == first and st.credential_hash is None
            assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "sync_device_revoked")) == 1


def test_every_pairing_failure_runs_one_scrypt(env, monkeypatch):
    from app import sync_pairing as sp
    calls = []
    real = sp._hash
    monkeypatch.setattr(sp, "_hash", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        code = _issue(admin, csrf)
        calls.clear()
        _redeem(dev, slot="no-slot", code="ABCD-EFGH")             # missing slot
        assert len(calls) == 1
        calls.clear(); _redeem(dev, code="shape")                  # malformed code
        assert len(calls) == 1
        calls.clear(); _redeem(dev, code="ABCD-EFGH")              # wrong
        assert len(calls) == 1
        calls.clear(); assert _redeem(dev, code=code).status_code == 200
        assert len(calls) == 1
        calls.clear(); _redeem(dev, device="other", code=code)     # used
        assert len(calls) == 1
        for _ in range(6):
            _redeem(dev, slot="s9", code="ABCD-EFGH")
        code2 = _issue(admin, csrf, slot="s2")
        for _ in range(5):
            _redeem(dev, slot="s2", code="ABCD-EFGH")
        calls.clear(); _redeem(dev, slot="s2", code=code2)         # locked
        assert len(calls) == 1


HASH = hashlib.sha256(b"dev-own-token").hexdigest()


def _repair(dev, code, slot="s1", device="fin-pc", token_hash=HASH, last_counter=None):
    body = {"slot": slot, "device_id": device, "code": code, "token_hash": token_hash}
    if last_counter is not None:
        body["last_counter"] = last_counter
    return dev.post("/sync/pairing/redeem", json=body)


def _status(dev, token="dev-own-token", slot="s1", device="fin-pc"):
    return dev.post("/sync/pairing/status", json={"slot": slot, "device_id": device, "token": token})


def _revoked_pair(admin, dev, csrf):
    old = _redeem(dev, code=_issue(admin, csrf)).json()["token"]
    assert admin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf}).status_code == 200
    return old


def test_a_revoked_device_waits_for_the_administrator_and_only_the_approve_button_activates_it(env):
    """Mo Q18/Q19: the correct code parks the request; no token; the admin sees the fingerprint and approves."""
    from app import sync_pairing
    from app.models import AuditLog
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        old = _revoked_pair(admin, dev, csrf)
        code = _issue(admin, csrf, role="assistant_manager")
        r = _repair(dev, code)
        assert r.status_code == 202 and r.json() == {"status": "pending", "slot": "s1"} and "token" not in r.text
        assert dev.get("/sync/device/ping", headers=_auth("fin-pc", "dev-own-token")).status_code == 401
        assert dev.get("/sync/device/ping", headers=_auth("fin-pc", old)).status_code == 401
        assert _status(dev).status_code == 202
        page = admin.get("/sync/pairing/pending")
        fp = sync_pairing.fingerprint("s1", "fin-pc", code, hashlib.sha256(b"dev-own-token").hexdigest())
        assert page.status_code == 200 and fp in page.text and "fin-pc" in page.text
        assert "مدير الموارد البشرية" not in page.text.split("fin-pc")[1][:200]
        assert "مساعد المدير" in page.text                                   # the role picked, in the app's own label
        assert admin.post("/sync/pairing/s1/approve", data={}).status_code in (400, 403)   # CSRF needed
        assert _status(dev).status_code == 202
        ok = admin.post("/sync/pairing/s1/approve", data={"csrf_token": csrf}, follow_redirects=False)
        assert ok.status_code == 303 and ok.headers["location"] == "/sync/pairing/pending"
        done = _status(dev)
        assert done.status_code == 200 and done.json()["role"] == "assistant_manager" and "token" not in done.text
        ping = dev.get("/sync/device/ping", headers=_auth("fin-pc", "dev-own-token"))
        assert ping.status_code == 200 and ping.json()["role"] == "assistant_manager"
        assert dev.get("/sync/device/ping", headers=_auth("fin-pc", old)).status_code == 401
        assert admin.post("/sync/pairing/s1/approve", data={"csrf_token": csrf}).status_code == 404   # once only
        assert fp not in admin.get("/sync/pairing/pending").text
        with env() as db:
            rows = db.scalars(select(AuditLog).where(AuditLog.entity_type == "sync_device").order_by(AuditLog.id)).all()
            tail = [(r.actor, r.action, r.new_value) for r in rows][-3:]
            assert tail == [("device:fin-pc", "sync_device_repair_requested", None),
                            ("s3-admin", "sync_device_repair_approved", "assistant_manager"),
                            ("device:fin-pc", "sync_device_repaired", "finance>assistant_manager")]
            blob = " ".join(str(v) for r in rows for v in (r.old_value, r.new_value, r.reason, r.actor))
            assert old not in blob and "dev-own-token" not in blob and HASH not in blob and code not in blob and fp not in blob


ID_IN_USE = "المعرّف ده مستخدم على جهاز قديم. استخدم معرّف جديد للجهاز الجديد."


def test_a_formatted_laptop_reusing_an_id_that_already_pushed_is_refused_not_parked(env):
    """9 Dec 2026: a replacement PC with an empty log that reuses the old id restarts at counter 1 while main holds
    rows 1..N, so the first push becomes a conflict row and the device still says it succeeded. SYNC_DESIGN 249-251 says
    such a pairing is refused for good; before this test the code parked it as a repair and the admin approved it."""
    from app.models import AuditLog, SyncDeviceState
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        old = _revoked_pair(admin, dev, csrf)                    # fin-pc paired, then revoked
        with env() as db:
            db.get(SyncDeviceState, "fin-pc").last_counter_received = 5   # main applied rows 1..5 from this id
            db.commit()
        code = _issue(admin, csrf, role="assistant_manager")
        r = _repair(dev, code, last_counter=0)                   # a formatted laptop: its own log is empty
        assert r.status_code == 409
        assert r.json() == {"status": "device_id_in_use", "detail": ID_IN_USE}
        assert _status(dev).status_code == 403                   # nothing parked, so nothing for the admin to approve
        assert admin.post("/sync/pairing/s1/approve", data={"csrf_token": csrf}).status_code == 404
        with env() as db:
            state = db.get(SyncDeviceState, "fin-pc")
            assert state.status == "revoked" and state.last_counter_received == 5   # untouched
            assert dev.get("/sync/device/ping", headers=_auth("fin-pc", old)).status_code == 401
            last = db.scalars(select(AuditLog).where(AuditLog.entity_type == "sync_device").order_by(AuditLog.id.desc())).first()
            assert (last.actor, last.action, last.entity_id) == ("device:fin-pc", "sync_device_id_in_use", "fin-pc")
        # The same machine re-pairing with its own counter is the recovery path and still parks for the admin.
        code2 = _issue(admin, csrf, role="assistant_manager")
        assert _repair(dev, code2, last_counter=5).status_code == 202


def test_a_rejected_re_pairing_activates_nothing_and_the_device_gets_the_generic_refusal(env):
    from app.models import AuditLog
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        _revoked_pair(admin, dev, csrf)
        code = _issue(admin, csrf, role="assistant_manager")
        assert _repair(dev, code).status_code == 202
        assert admin.post("/sync/pairing/s1/reject", data={}).status_code in (400, 403)
        r = admin.post("/sync/pairing/s1/reject", data={"csrf_token": csrf}, follow_redirects=False)
        assert r.status_code == 303
        refused = _status(dev)
        assert refused.status_code == 403 and refused.json() == {"detail": "pairing failed"}
        assert dev.get("/sync/device/ping", headers=_auth("fin-pc", "dev-own-token")).status_code == 401
        assert _repair(dev, code).status_code == 403                                  # the code is burnt
        assert admin.post("/sync/pairing/s1/approve", data={"csrf_token": csrf}).status_code == 404
        assert admin.post("/sync/pairing/s1/reject", data={"csrf_token": csrf}).status_code == 404
        with env() as db:
            last = db.scalars(select(AuditLog).where(AuditLog.entity_type == "sync_device").order_by(AuditLog.id.desc())).first()
            assert (last.actor, last.action, last.entity_id) == ("s3-admin", "sync_device_repair_rejected", "fin-pc")


def test_approve_reject_and_the_page_are_for_the_system_admin_only_and_odd_slots_are_404(env):
    """Approving a pairing request enrolls a machine: system-admin only (3 Dec 2026 20:08)."""
    with TestClient(app) as admin, TestClient(app) as dev, TestClient(app) as fin, TestClient(app) as anon:
        csrf = _login(admin, "s3-admin")
        _revoked_pair(admin, dev, csrf)
        _repair(dev, _issue(admin, csrf))
        fcsrf = _login(fin, "s3-finance")
        for client, token in ((fin, fcsrf), (anon, "x")):
            for path in ("/sync/pairing/s1/approve", "/sync/pairing/s1/reject"):
                assert client.post(path, data={"csrf_token": token}, follow_redirects=False).status_code in (303, 401, 403)
            assert client.get("/sync/pairing/pending", follow_redirects=False).status_code in (303, 401, 403)
        assert _status(dev).status_code == 202                                           # still waiting
        for slot in ("nope", "bad slot", "a" * 70):
            assert admin.post(f"/sync/pairing/{slot}/approve", data={"csrf_token": csrf}).status_code in (404, 422)


def test_a_re_pairing_request_without_the_devices_own_hash_or_for_an_active_device_gets_the_generic_403(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        _redeem(dev, code=_issue(admin, csrf))
        code = _issue(admin, csrf)
        assert _repair(dev, code).status_code == 403                 # still active: revoke first
        admin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf})
        for bad in (None, "", "x" * 64, "A" * 64):
            assert _repair(dev, code, token_hash=bad).status_code == 403
        assert _repair(dev, code).status_code == 202                 # the code was not used up by the refusals


def test_the_status_poll_gives_one_generic_answer_for_every_failure(env):
    with TestClient(app) as admin, TestClient(app) as dev:
        csrf = _login(admin, "s3-admin")
        _revoked_pair(admin, dev, csrf)
        _repair(dev, _issue(admin, csrf))
        generic = {"detail": "pairing failed"}
        for kw in (dict(token="wrong"), dict(device="other-pc"), dict(slot="s9"), dict(slot="bad slot")):
            r = _status(dev, **kw)
            assert r.status_code == 403 and r.json() == generic
        assert dev.post("/sync/pairing/status", content=b"not json").json() == generic
        assert dev.post("/sync/pairing/status", json={"slot": "s1"}).json() == generic
        assert _status(dev, token="t" * 201).json() == generic


@pytest.mark.parametrize("action", ["sync_device_repaired", "sync_device_repair_requested", "sync_device_repair_approved",
                                    "sync_device_repair_rejected", "sync_device_rebaseline_asked"])
def test_re_pairing_audit_actions_have_a_label_in_all_three_languages(action):
    from app.audit_display import ACTION_LABELS
    from app.i18n import translate_text
    label = ACTION_LABELS.get(action, action)
    assert label != action
    assert translate_text(label, "en") != label and translate_text(label, "zh") != label
    assert not any("a" <= ch.lower() <= "z" for ch in translate_text(label, "zh"))   # Chinese stays pure
    assert not any("\u0600" <= ch <= "\u06ff" for ch in translate_text(label, "en"))  # English stays pure


def test_the_approval_page_is_pure_in_english_and_chinese():
    import re as _re
    from app.i18n import translate_html
    html = open("app/templates/sync_repair_pending.html", encoding="utf-8").read()
    html = html.replace("{% extends 'base.html' %}", "").replace("{% block content %}", "")
    html = _re.sub(r"\{%.*?%\}|\{\{.*?\}\}", "", html, flags=_re.S)
    for lang, forbidden in (("en", _re.compile("[\u0600-\u06ff]")), ("zh", _re.compile("[A-Za-z]{3,}|[\u0600-\u06ff]"))):
        text = _re.sub(r"<[^>]+>", " ", translate_html(html, lang))
        text = _re.sub(r"\s+", " ", text)
        assert not forbidden.search(text), (lang, text)
