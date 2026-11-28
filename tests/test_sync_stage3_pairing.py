"""Sync stage 3: pairing endpoints and device credential. Off by default; JSON only; token stored as a hash."""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import sync_pairing_routes as routes
from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, SyncDeviceState, SyncPairingSlot
from app.security import hash_password
from app.sync_pairing_routes import register_sync_pairing_routes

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
def env(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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
    register_sync_pairing_routes(app, enabled=True, main_device_id="main")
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
    with TestClient(app) as anon:
        assert anon.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "finance"},
                         follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as fin:
        csrf = _login(fin, "s3-finance")
        assert fin.post("/sync/pairing/issue", data={"slot": "s1", "intended_role": "finance", "csrf_token": csrf},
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
        csrf = _login(fin, "s3-finance")
        assert fin.post("/sync/devices/fin-pc/revoke", data={"csrf_token": csrf},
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
