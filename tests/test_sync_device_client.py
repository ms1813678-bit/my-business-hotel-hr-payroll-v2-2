"""Device client P1: pair, build a push from the device's own log, send it, read the answer. Real main routes, one process."""
import hashlib
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import app
from app.models import Employee, SyncChangeLog
from app.sync_change_log import record_change
from app.sync_device_client import (APPLIED, BLOCKED, NETWORK, REFUSED, RETURNED, UNAUTHORIZED, DeviceClientError,
                                    DeviceState, build_push_body, pair, send_push, urllib_transport)
from app.sync_pairing_routes import register_sync_pairing_routes
from app.sync_pairing_store import issue_slot
from app.sync_pull_routes import register_sync_pull_routes
from tests.test_sync_stage4_push import env  # noqa: F401


@pytest.fixture
def wired(env):
    before = len(app.router.routes)
    register_sync_pairing_routes(app, enabled=True, main_device_id="main-hook")
    register_sync_pull_routes(app, enabled=True, main_device_id="main-hook")
    try:
        yield env
    finally:
        del app.router.routes[before:]


def real(method, path, json_body=None, params=None, headers=None):
    with TestClient(app) as c:
        r = c.request(method, path, json=json_body, params=params, headers=headers)
        return r.status_code, r.json()


def st(device, **kw):
    return DeviceState(device_id=device, role="system_admin", token="tok-" + device, **kw)


def edit(env, device, old, new, entity_uid=None):
    """Rows the device would hold: written to the log, read back as a push body, then rolled back (the log is
    append-only and main here is the same database)."""
    state = st(device)
    with env.factory() as db:
        record_change(db, device_id=device, entity="employees", uid=entity_uid or env.emp_uid, field="full_name",
                      old=old, new=new)
        body = build_push_body(db, state)
        db.rollback()
    return state, body


def name_now(env):
    with env.factory() as db:
        return db.scalar(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid))


def test_pair_with_the_shown_code_gives_a_working_credential_and_a_wrong_code_gives_one_fixed_message(wired):
    env = wired
    with env.factory() as db:
        code = issue_slot(db, slot="slot-" + env.tag, intended_role="finance", now=datetime.now(timezone.utc),
                          lifetime_minutes=10)
        db.commit()
    with pytest.raises(DeviceClientError) as bad:
        pair(real, slot="slot-" + env.tag, code="000000-wrong", device_id="dev-" + env.tag)
    assert str(bad.value) == "pairing failed" and "wrong" not in str(bad.value)
    state = pair(real, slot="slot-" + env.tag, code=code, device_id="dev-" + env.tag)
    assert state.role == "finance" and state.token and state.last_synced_counter == 0
    status, body = real("GET", "/sync/device/ping", headers={"X-Sync-Device": state.device_id,
                                                              "Authorization": "Bearer " + state.token})
    assert status == 200 and body["device_id"] == state.device_id
    assert state.token not in repr(state)


def test_a_device_edit_is_pushed_applied_and_the_counter_moves_only_then(wired):
    env = wired
    state, body = edit(env, env.adm, "Ann", "Ann Q")
    assert len(body["rows"]) == 1 and body["rows"][0]["origin_counter"] == 1 and state.last_synced_counter == 0
    gone = send_push(lambda *a, **k: (_ for _ in ()).throw(ConnectionError("down")), state, body)
    assert gone.kind == NETWORK and state.last_synced_counter == 0 and name_now(env) == "Ann"
    res = send_push(real, state, body)
    assert res.kind == APPLIED and res.last_counter == 1 and res.sent_rows == 1
    assert state.last_synced_counter == 1 and name_now(env) == "Ann Q"


def test_resending_an_applied_session_changes_nothing(wired):
    env = wired
    state, body = edit(env, env.adm, "Ann", "Ann R")
    assert send_push(real, state, body).kind == APPLIED
    with env.factory() as db:
        before = db.scalar(select(func.count()).select_from(SyncChangeLog))
    again = send_push(real, st(env.adm), body)
    assert again.kind == APPLIED and name_now(env) == "Ann R"
    with env.factory() as db:
        assert db.scalar(select(func.count()).select_from(SyncChangeLog)) == before


def test_a_session_main_returns_is_not_marked_sent(wired):
    env = wired
    state = st(env.fin, )
    state.role = "finance"
    with env.factory() as db:
        record_change(db, device_id=env.fin, entity="employees", uid=env.emp_uid, field="position", old="clerk", new="boss")
        body = build_push_body(db, state)
        db.rollback()
    res = send_push(real, state, body)
    assert res.kind == RETURNED and state.last_synced_counter == 0 and name_now(env) == "Ann"
    assert "Ann" not in json.dumps(res.__dict__)


def test_a_bad_token_is_unauthorized_and_nothing_moves(wired):
    env = wired
    state, body = edit(env, env.adm, "Ann", "Ann T")
    state.token = "wrong"
    res = send_push(real, state, body)
    assert res.kind == UNAUTHORIZED and state.last_synced_counter == 0 and name_now(env) == "Ann"


@pytest.mark.parametrize("status,answer,kind", [
    (409, {"outcome": "refused", "reason": "device_epoch_newer"}, BLOCKED),
    (409, {"outcome": "blocked", "reason": "returned_pending"}, BLOCKED),
    (422, {"outcome": "refused", "reason": "broken_chain"}, REFUSED),
    (500, {}, REFUSED),
    (200, {"outcome": "applied", "last_counter": 0}, REFUSED),     # lower than the device already had: not understood
    (200, {"outcome": "applied"}, REFUSED),
    (200, ["not", "a", "dict"], REFUSED),
])
def test_every_other_answer_leaves_the_counter_and_reports_a_reason_only(status, answer, kind):
    state = st("d1", last_synced_counter=5)
    body = {"rows": [{"origin_counter": 6}]}
    res = send_push(lambda *a, **k: (status, answer), state, body)
    assert res.kind == kind and state.last_synced_counter == 5


def test_an_empty_session_is_not_sent():
    state = st("d2", last_synced_counter=3)
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("sent"))  # noqa: E731
    res = send_push(boom, state, {"rows": []})
    assert res.kind == APPLIED and res.sent_rows == 0 and res.last_counter == 3


def test_build_push_body_takes_only_this_devices_rows_after_the_counter_in_order_and_honours_the_limit(env):
    with env.factory() as db:
        for n in range(3):
            record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="a", new="b%d" % n)
        record_change(db, device_id=env.fin, entity="employees", uid=env.emp_uid, field="full_name", old="a", new="x")
        full = build_push_body(db, st(env.adm))
        after = build_push_body(db, st(env.adm, last_synced_counter=1))
        capped = build_push_body(db, st(env.adm), limit=2)
        for bad in (0, 1001, "2"):
            with pytest.raises(DeviceClientError):
                build_push_body(db, st(env.adm), limit=bad)
        db.rollback()
    assert [r["origin_counter"] for r in full["rows"]] == [1, 2, 3] and {r["origin_device_id"] for r in full["rows"]} == {env.adm}
    assert [r["origin_counter"] for r in after["rows"]] == [2, 3] and after["device_last_synced_counter"] == 1
    assert [r["origin_counter"] for r in capped["rows"]] == [1, 2]
    assert full["protocol_version"] == 1 and full["rows"][1]["prev_hash"] == full["rows"][0]["row_hash"]


def test_state_file_round_trip_refuses_unknown_keys_and_hides_the_token():
    state = st("d3", main_epoch="1-ab", last_synced_counter=4)
    assert DeviceState.from_json(state.to_json()) == state
    with pytest.raises(DeviceClientError):
        DeviceState.from_json(json.dumps({**json.loads(state.to_json()), "extra": 1}))
    with pytest.raises(DeviceClientError):
        DeviceState.from_json(json.dumps({**json.loads(state.to_json()), "last_synced_counter": -1}))
    assert "tok-d3" not in repr(state)


@pytest.mark.parametrize("url", ["ftp://x", "file:///etc/passwd", "javascript:1", "http://", "x.y"])
def test_transport_accepts_only_http_and_https(url):
    with pytest.raises(DeviceClientError):
        urllib_transport(url)


def test_pairing_refuses_an_answer_for_another_device_or_without_a_token():
    for status, body in ((200, {"device_id": "other", "role": "finance", "token": "t"}),
                         (200, {"device_id": "d9", "role": "finance"}), (403, {"detail": "pairing failed"})):
        with pytest.raises(DeviceClientError):
            pair(lambda *a, **k: (status, body), slot="s", code="c", device_id="d9")


def test_a_push_answer_never_changes_the_device_epoch():
    state = st("d4", main_epoch="1-ab", last_synced_counter=1)
    res = send_push(lambda *a, **k: (200, {"outcome": "applied", "last_counter": 2, "main_epoch": "9-ff", "conflicts": []}),
                    state, {"rows": [{"origin_counter": 2}]})
    assert res.kind == APPLIED and state.last_synced_counter == 2 and state.main_epoch == "1-ab"


@pytest.mark.parametrize("conflicts,count", [([{"entity": "employees"}, {"entity": "employees"}], 2), (3, 3), ([], 0), (None, 0)])
def test_an_applied_answer_with_conflicts_still_advances_the_counter(conflicts, count):
    """Instinct keeps a conflicted row in its log, so the device chain must move on (never resend it)."""
    state = st("d5", last_synced_counter=1)
    res = send_push(lambda *a, **k: (200, {"outcome": "applied", "last_counter": 4, "conflicts": conflicts}),
                    state, {"rows": [{"origin_counter": 2}, {"origin_counter": 3}, {"origin_counter": 4}]})
    assert res.kind == APPLIED and res.conflicts == count and state.last_synced_counter == 4


@pytest.mark.parametrize("bad", [dict(token=""), dict(token=None), dict(token=5), dict(role="boss"), dict(role=None),
                                 dict(device_id=""), dict(main_epoch=5), dict(last_main_seq=-1),
                                 dict(last_main_seq=True), dict(last_synced_counter=True)])
def test_state_file_needs_a_token_a_valid_role_and_sane_types(bad):
    good = dict(device_id="d1", role="finance", token="t", main_epoch=None, last_synced_counter=0, last_main_seq=0)
    assert DeviceState.from_json(json.dumps(good)).role == "finance"
    with pytest.raises(DeviceClientError):
        DeviceState.from_json(json.dumps({**good, **bad}))
    with pytest.raises(DeviceClientError):
        DeviceState.from_json(json.dumps({"device_id": "d1"}))     # missing fields: also the fixed error, not TypeError


def test_start_pairing_sends_only_the_hash_of_its_own_token_and_reads_pending_and_approved():
    import hashlib
    from app.sync_device_client import PendingPairing, finish_pairing, start_pairing
    from app.sync_pairing import fingerprint
    sent = []

    def transport(method, path, json_body=None, params=None, headers=None):
        sent.append((path, json_body))
        if path == "/sync/pairing/redeem":
            return 202, {"status": "pending", "slot": "s1"}
        return 202, {"status": "pending"} if len(sent) < 3 else (200, {"device_id": "d1", "role": "finance", "main_epoch": "e1"})
    p = start_pairing(transport, slot="s1", code="ABCD-EFGH", device_id="d1")
    assert isinstance(p, PendingPairing) and p.fingerprint == fingerprint("s1", "d1", "ABCD-EFGH", hashlib.sha256(p.token.encode()).hexdigest())
    body = sent[0][1]
    assert body["token_hash"] == hashlib.sha256(p.token.encode()).hexdigest() and p.token not in json.dumps(body)
    assert finish_pairing(transport, p) == "pending"
    assert sent[1][1] == {"slot": "s1", "device_id": "d1", "token": p.token}
    assert "token" not in repr(p) and p.token not in repr(p)
    p2 = start_pairing(transport, slot="s1", code="ABCD-EFGH", device_id="d1")
    assert p2.token != p.token                                                     # a fresh token for every attempt


def test_finish_pairing_returns_the_device_own_token_after_approval_and_one_error_for_the_rest():
    from app.sync_device_client import PendingPairing, finish_pairing
    p = PendingPairing(slot="s1", device_id="d1", token="own", fingerprint="1111 2222")
    state = finish_pairing(lambda *a, **k: (200, {"device_id": "d1", "role": "finance", "main_epoch": "e"}), p)
    assert (state.token, state.role, state.main_epoch) == ("own", "finance", "e")
    for answer in ((403, {"detail": "pairing failed"}), (200, {"device_id": "other", "role": "finance"}), (200, []), (500, {})):
        with pytest.raises(DeviceClientError) as bad:
            finish_pairing(lambda *a, **k: answer, p)
        assert str(bad.value) == "pairing failed"


@pytest.mark.parametrize("bad", ["[]", "{}", '{"slot":"s","device_id":"d","token":"","fingerprint":"1"}',
                                 '{"slot":"s","device_id":"d","token":"t","fingerprint":"1","extra":"x"}',
                                 '{"slot":1,"device_id":"d","token":"t","fingerprint":"1"}'])
def test_a_pending_pairing_file_must_have_exactly_four_non_empty_texts(bad):
    from app.sync_device_client import PendingPairing
    with pytest.raises(DeviceClientError):
        PendingPairing.from_json(bad)


def test_start_pairing_refusals_are_one_fixed_message():
    from app.sync_device_client import start_pairing
    for answer in ((403, {"detail": "pairing failed"}), (200, {"device_id": "d1"}), (200, {"token": "t", "device_id": "x"}),
                   (202, {"status": "weird"}), (202, [])):
        with pytest.raises(DeviceClientError) as bad:
            start_pairing(lambda *a, **k: answer, slot="s1", code="ABCD-EFGH", device_id="d1")
        assert str(bad.value) == "pairing failed"
