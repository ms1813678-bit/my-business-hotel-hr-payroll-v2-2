"""Rebaseline after a restore of main: what main answers, when the device may continue, and the wedge scenarios."""
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, SyncChangeLog, SyncDeviceState
from app.sync_change_log import record_change
from app.sync_device_client import NETWORK, REFUSED, UNAUTHORIZED, DeviceState
from app.sync_device_rebaseline import (MAX_LISTED, NEEDS_NEW_IDENTITY, NOT_NEEDED, REBASELINED, RebaseResult,
                                        rebaseline_once)
from app.sync_pairing_store import issue_slot, redeem
from app.sync_pull_routes import register_sync_pull_routes
from app.sync_rebaseline_routes import register_sync_rebaseline_routes
from tests.test_sync_device_client import real
from tests.test_sync_stage4_push import Dev, env, push  # noqa: F401
from tests.test_sync_stage4_pull import _set_epoch

E1 = "1764331200-ab12cd"
E2 = "1764417600-cd34ef"


@pytest.fixture()
def reb(env):
    before = len(app.router.routes)
    register_sync_rebaseline_routes(app, enabled=True)
    register_sync_pull_routes(app, enabled=True, main_device_id="main-hook")
    try:
        yield env
    finally:
        del app.router.routes[before:]


def hdr(dev):
    return {"X-Sync-Device": dev, "Authorization": "Bearer tok-" + dev}


def synced(env, n, epoch=None, dev=None):
    """The device made n edits and main accepted them (same database, so the 'device log' holds them too)."""
    dev = dev or env.adm
    d = Dev(dev)
    rows = [d.row("set", "employees", env.emp_uid, "full_name", "Ann" if i == 0 else "N%d" % i, "N%d" % (i + 1), epoch=epoch)
            for i in range(n)]
    r = push(env, dev, rows, device_epoch=epoch)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    return d


def main_forgets(env, keep, dev=None):
    """Main was restored from a backup that only knew the device up to counter `keep`."""
    with env.factory() as db:
        db.get(SyncDeviceState, dev or env.adm).last_counter_received = keep
        db.commit()


def state(env, **kw):
    s = DeviceState(env.adm, "system_admin", "tok-" + env.adm, **kw)
    return s


def run(env, st, transport=real):
    return rebaseline_once(transport, env.factory, st)


def canned(answer, status=200):
    return lambda *a, **k: (status, answer)


def good(**over):
    a = {"protocol_version": 1, "main_epoch": E1, "known_counter": 0, "tail_hash": None}
    a.update(over)
    return a


# ---- main: POST /sync/rebaseline ----

def test_main_answers_epoch_known_counter_and_tail_hash_and_writes_one_names_only_audit_row(reb):
    env = reb
    synced(env, 2)
    _set_epoch(env.factory, E1)
    code, body = real("POST", "/sync/rebaseline", headers=hdr(env.adm))
    assert code == 200 and set(body) == {"protocol_version", "main_epoch", "known_counter", "tail_hash"}
    with env.factory() as db:
        tail = db.scalar(select(SyncChangeLog.row_hash).where(SyncChangeLog.origin_device_id == env.adm,
                                                              SyncChangeLog.origin_counter == 2))
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "sync_device_rebaseline_asked",
                                                  AuditLog.entity_id == env.adm)).all()
    assert (body["protocol_version"], body["main_epoch"], body["known_counter"], body["tail_hash"]) == (1, E1, 2, tail)
    assert len(audit) == 1 and audit[0].new_value == "2" and audit[0].actor == "device:" + env.adm


def test_main_answers_null_tail_for_a_device_it_holds_nothing_of_and_other_devices_are_not_mixed_in(reb):
    env = reb
    from tests.test_sync_stage4_push import leave_session
    _, _, rows = leave_session(env, env.asst)
    assert push(env, env.asst, rows).status_code == 200
    code, body = real("POST", "/sync/rebaseline", headers=hdr(env.adm))
    assert code == 200 and body["known_counter"] == 0 and body["tail_hash"] is None and body["main_epoch"] is None


def test_main_refuses_without_a_token_with_a_wrong_token_and_for_a_revoked_device(reb):
    env = reb
    assert real("POST", "/sync/rebaseline")[0] == 401
    assert real("POST", "/sync/rebaseline", headers={"X-Sync-Device": env.adm, "Authorization": "Bearer nope"})[0] == 401
    from app.sync_device_auth import revoke_with_credential
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.adm, revoked_by="system_admin", now=datetime.now(timezone.utc))
        db.commit()
    assert real("POST", "/sync/rebaseline", headers=hdr(env.adm))[0] == 401
    with env.factory() as db:
        assert not db.scalars(select(AuditLog).where(AuditLog.action == "sync_device_rebaseline_asked")).all()


# ---- device: the decision ----

def test_a_device_that_holds_nothing_main_lacks_adopts_the_new_epoch_and_the_counter_and_restarts_its_pull(reb):
    env = reb
    synced(env, 2)
    _set_epoch(env.factory, E1)
    st = state(env, last_synced_counter=2, last_main_seq=40, last_push_kind="blocked", last_push_reason="device_epoch_older_decision_needed")
    res = run(env, st)
    assert res == RebaseResult(REBASELINED, None, 2)
    assert (st.main_epoch, st.last_synced_counter, st.last_main_seq, st.last_push_kind, st.last_push_reason) == (E1, 2, 0, None, None)


def test_wedge_a_state_counter_ahead_of_main_is_pulled_back_to_what_main_holds(reb):
    env = reb
    synced(env, 2)
    st = state(env, last_synced_counter=9)            # damaged or edited state file: claims more than main holds
    res = run(env, st)
    assert res.kind == REBASELINED and st.last_synced_counter == 2


def test_wedge_a_stale_epoch_in_the_state_file_is_repaired_and_the_next_push_and_pull_work(reb):
    env = reb
    d = synced(env, 2)
    _set_epoch(env.factory, E1)                       # main was restored: its epoch is new, the device's is None
    st = state(env, last_synced_counter=2)
    assert push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name", "N2", "N3")],
                device_epoch=None, device_last_synced_counter=2).status_code == 409
    d.counter, d.prev = 2, d.prev                     # that refused row was never kept: rebuild it below
    assert run(env, st).kind == REBASELINED and st.main_epoch == E1
    d2 = Dev(env.adm)
    d2.counter = 2
    with env.factory() as db:
        d2.prev = db.scalar(select(SyncChangeLog.row_hash).where(SyncChangeLog.origin_device_id == env.adm,
                                                                  SyncChangeLog.origin_counter == 2))
    ok = push(env, env.adm, [d2.row("set", "employees", env.emp_uid, "full_name", "N2", "N3", epoch=E1)],
              device_epoch=E1, device_last_synced_counter=st.last_synced_counter)
    assert ok.status_code == 200 and ok.json()["outcome"] == "applied", ok.text
    code, _ = real("GET", "/sync/pull", params={"since": st.last_main_seq, "limit": 10, "device_epoch": E1}, headers=hdr(env.adm))
    assert code == 200


def test_rebaseline_twice_gives_the_same_state(reb):
    env = reb
    synced(env, 2)
    _set_epoch(env.factory, E1)
    st = state(env, last_synced_counter=2, last_main_seq=7)
    assert run(env, st).kind == REBASELINED
    first = (st.main_epoch, st.last_synced_counter, st.last_main_seq)
    assert run(env, st).kind == NOT_NEEDED and first == (st.main_epoch, st.last_synced_counter, st.last_main_seq)


def test_a_device_holding_edits_main_lacks_cannot_continue_and_gets_a_names_only_list_and_nothing_changes(reb):
    env = reb
    synced(env, 3)                                    # the device made 3 edits; the restored main only knows 1
    main_forgets(env, 1)
    _set_epoch(env.factory, E1)
    st = state(env, last_synced_counter=1, last_main_seq=5)
    before = (st.main_epoch, st.last_synced_counter, st.last_main_seq)
    res = run(env, st)
    assert (res.kind, res.reason, res.known_counter, res.discarded_count) == (NEEDS_NEW_IDENTITY, "device_has_edits_main_lacks", 1, 2)
    assert [(e, u, f, c) for e, u, f, c in res.discarded] == [("employees", env.emp_uid, "full_name", 2),
                                                              ("employees", env.emp_uid, "full_name", 3)]
    assert "N3" not in json.dumps(res.discarded) and "N2" not in json.dumps(res.discarded)    # no value ever
    assert (st.main_epoch, st.last_synced_counter, st.last_main_seq) == before


def test_a_long_list_is_capped_but_the_count_is_exact(reb):
    env = reb
    with env.factory() as db:
        for i in range(MAX_LISTED + 5):
            record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="a%d" % i, new="a%d" % (i + 1))
        db.flush()
        db.get(SyncDeviceState, env.adm).last_counter_received = 0
        db.commit()
    _set_epoch(env.factory, E1)
    res = run(env, state(env))
    assert res.kind == NEEDS_NEW_IDENTITY and res.discarded_count == MAX_LISTED + 5 and len(res.discarded) == MAX_LISTED


def test_wedge_recovery_for_a_device_that_cannot_continue_is_a_new_device_id_on_the_same_main(reb):
    env = reb
    synced(env, 3)
    main_forgets(env, 1)
    _set_epoch(env.factory, E1)
    assert run(env, state(env, last_synced_counter=1)).kind == NEEDS_NEW_IDENTITY
    new = "new-" + env.tag
    from app.sync_device_auth import hash_token
    with env.factory() as db:     # the pairing itself (code, role by admin) is covered in test_sync_stage3_pairing
        db.add(SyncDeviceState(device_id=new, role="system_admin", credential_hash=hash_token("tok-" + new)))
        db.commit()
    token = "tok-" + new
    d = Dev(new)
    r = TestClient(app).post("/sync/push", json=dict(protocol_version=1, device_epoch=E1, device_last_synced_counter=0,
                                                     rows=[d.row("set", "employees", env.emp_uid, "full_name", "N1", "Fresh", epoch=E1)]),
                             headers={"X-Sync-Device": new, "Authorization": "Bearer " + token})
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text


def test_nothing_points_to_a_restore_so_nothing_changes_even_with_pending_rows(reb):
    env = reb
    synced(env, 2)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="N2", new="Pending")
        db.commit()
    st = state(env, last_synced_counter=2, last_main_seq=9)
    res = run(env, st)
    assert (res.kind, res.known_counter) == (NOT_NEEDED, 2) and (st.last_synced_counter, st.last_main_seq, st.main_epoch) == (2, 9, None)


@pytest.mark.parametrize("answer,reason", [
    (good(known_counter=5, tail_hash="a" * 64), "main_holds_more_than_device"),     # the device log has 2 rows
])
def test_a_main_that_holds_more_than_the_device_log_leaves_the_state_alone(reb, answer, reason):
    env = reb
    synced(env, 2)
    st = state(env, last_synced_counter=2, last_main_seq=3)
    res = run(env, st, canned(answer))
    assert (res.kind, res.reason) == (NEEDS_NEW_IDENTITY, reason) and (st.last_synced_counter, st.main_epoch) == (2, None)


def test_a_tail_hash_that_differs_from_the_device_row_means_the_histories_differ(reb):
    env = reb
    synced(env, 2)
    st = state(env, last_synced_counter=2)
    res = run(env, st, canned(good(known_counter=2, tail_hash="b" * 64)))
    assert (res.kind, res.reason) == (NEEDS_NEW_IDENTITY, "history_differs") and st.main_epoch is None


@pytest.mark.parametrize("answer", [
    None, [], "x", {}, good(protocol_version=2), good(protocol_version=True), good(main_epoch="E1"), good(main_epoch=5),
    good(known_counter=-1), good(known_counter=True), good(known_counter="1"), good(known_counter=1, tail_hash=None),
    good(known_counter=0, tail_hash="a" * 64), good(known_counter=1, tail_hash="A" * 64), good(known_counter=1, tail_hash="a" * 63),
    good(known_counter=1, tail_hash=5), good(known_counter=-1, tail_hash="a" * 64), good(known_counter=True, tail_hash="a" * 64),
    good(known_counter="1", tail_hash="a" * 64), good(known_counter=1.0, tail_hash="a" * 64)])
def test_a_main_answer_that_is_not_exactly_the_expected_shape_changes_nothing(reb, answer):
    env = reb
    st = state(env, last_synced_counter=4, last_main_seq=3)
    res = run(env, st, canned(answer))
    assert (res.kind, res.reason) == (REFUSED, "answer_not_understood") and (st.last_synced_counter, st.last_main_seq, st.main_epoch) == (4, 3, None)


def test_network_error_unauthorized_and_other_statuses_change_nothing(reb):
    env = reb
    st = state(env, last_synced_counter=4, last_main_seq=3)

    def down(*a, **k):
        raise ConnectionError("down")
    assert run(env, st, down).kind == NETWORK
    assert run(env, st, canned({}, 401)).kind == UNAUTHORIZED
    assert run(env, st, canned(good(), 500)).kind == REFUSED
    assert (st.last_synced_counter, st.last_main_seq, st.main_epoch) == (4, 3, None)


def test_rebaseline_after_a_re_pairing_still_works_the_counters_are_the_ones_main_holds(reb):
    env = reb
    synced(env, 2)
    _set_epoch(env.factory, E1)
    st = state(env, last_synced_counter=2)
    assert run(env, st).kind == REBASELINED
    from app.sync_device_auth import revoke_with_credential
    from app.sync_pairing_store import approve_repair
    import hashlib
    own = "own-token-" + env.tag
    h = hashlib.sha256(own.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.adm, revoked_by="system_admin", now=now)
        code = issue_slot(db, slot="rb-" + env.tag, intended_role="system_admin", now=now, lifetime_minutes=10)
        # Redeem with the counter main already holds: a re-pairing that arrives behind it is refused for good
        # (SYNC_DESIGN 249-251), and this test is about the rebaseline that follows the re-pairing (Main, 9 Dec 2026).
        held = db.scalar(select(SyncDeviceState.last_counter_received).where(SyncDeviceState.device_id == env.adm))
        redeem(db, slot="rb-" + env.tag, device_id=env.adm, typed=code, now=now, max_failures=5, credential_hash=h,
               device_counter=held or 0)
        approve_repair(db, slot="rb-" + env.tag, now=now)
        db.commit()
    s2 = DeviceState(env.adm, "system_admin", own, main_epoch=st.main_epoch, last_synced_counter=st.last_synced_counter)
    code2, body = real("POST", "/sync/rebaseline", headers={"X-Sync-Device": env.adm, "Authorization": "Bearer " + own})
    assert code2 == 200 and body["known_counter"] == 2 and s2.last_synced_counter == 2


def test_the_listing_cap_is_two_hundred():
    assert MAX_LISTED == 200


def test_main_answers_are_never_cached(reb):
    env = reb
    with TestClient(app) as c:
        r = c.post("/sync/rebaseline", headers=hdr(env.adm))
        bad = c.post("/sync/rebaseline", headers={"X-Sync-Device": env.adm, "Authorization": "Bearer nope"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert bad.status_code == 401
