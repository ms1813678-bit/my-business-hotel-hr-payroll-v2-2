"""Re-pairing needs the administrator (Mo Q18 fingerprint, Q19 approve button), store level on PostgreSQL.

The parked request, the fingerprint, approve and reject, expiry, no token while pending, first pairing unchanged,
the lockout unchanged. Rolled back after each test."""
import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import sync_pairing as pairing
from app.db import SessionLocal
from app.models import SyncDeviceState, SyncPairingSlot
from app.sync_change_log import SyncLogError
from app.sync_device_auth import redeem_with_credential
from app.sync_pairing_store import (PENDING, approve_repair, issue_slot, pending_repairs, redeem, reject_repair,
                                    repair_status, revoke_device)

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)
TOKEN = "device-own-token-1"
H = hashlib.sha256(TOKEN.encode()).hexdigest()


@pytest.fixture()
def db():
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture()
def slot():
    return "slot-" + uuid.uuid4().hex[:12]


@pytest.fixture()
def device():
    return "dev-" + uuid.uuid4().hex[:12]


def revoked_device(db, slot, device, role="finance"):
    shown = issue_slot(db, slot=slot, intended_role=role, now=T0, lifetime_minutes=10)
    redeem(db, slot=slot, device_id=device, typed=shown, now=T0, max_failures=5)
    st = db.get(SyncDeviceState, device)
    st.last_counter_received, st.last_main_seq_acked, st.credential_hash = 7, 9, "x" * 64
    revoke_device(db, device_id=device, revoked_by="system_admin", now=T0)


def held_counter(db, device):
    """The counter main already holds for the device. A re-pairing that arrives behind it is refused for good by
    redeem() (SYNC_DESIGN 249-251); these tests are about parking, so they redeem with the counter the device really has."""
    st = db.get(SyncDeviceState, device)
    return st.last_counter_received if st is not None else 0


def park(db, slot, device, role="assistant_manager", now=T0 + 5 * MIN, credential_hash=H):
    code = issue_slot(db, slot=slot, intended_role=role, now=now, lifetime_minutes=10)
    # The device redeems with the counter main already holds for it. A re-pairing that arrives behind main's counter is
    # refused for good by redeem() (SYNC_DESIGN 249-251), which is the rule under test elsewhere - not the parking these
    # tests are about (Main, 9 Dec 2026).
    return code, redeem(db, slot=slot, device_id=device, typed=code, now=now, max_failures=5,
                        credential_hash=credential_hash, device_counter=held_counter(db, device))


@pytest.mark.parametrize("new_role", ["assistant_manager", "finance", "system_admin"])
def test_1_happy_path_parks_then_approve_activates_with_the_role_chosen_and_keeps_the_counters(db, slot, device, new_role):
    revoked_device(db, slot, device)
    code, result = park(db, slot, device, role=new_role)
    assert result == (PENDING, None)
    st = db.get(SyncDeviceState, device)                       # nothing changed while the request waits
    assert (st.status, st.role, st.credential_hash) == ("revoked", "finance", "x" * 64)
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=T0 + 6 * MIN) == "pending"
    shown = pending_repairs(db, now=T0 + 6 * MIN)
    mine = [p for p in shown if p["slot"] == slot]
    assert len(mine) == 1 and mine[0]["device_id"] == device and mine[0]["role"] == new_role
    assert mine[0]["fingerprint"] == pairing.fingerprint(slot, device, code, H)
    later = T0 + 7 * MIN
    assert approve_repair(db, slot=slot, now=later) == (device, "finance", new_role)
    st = db.get(SyncDeviceState, device)
    assert (st.role, st.status, st.revoked_by, st.revoked_at, st.paired_at) == (new_role, "active", None, None, later)
    assert st.credential_hash == H and st.credential_issued_at == later         # the device's own credential
    assert (st.last_counter_received, st.last_main_seq_acked) == (7, 9)          # kept, not reset
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=later) == "approved"
    assert not [p for p in pending_repairs(db, now=later) if p["slot"] == slot]
    with pytest.raises(SyncLogError):
        approve_repair(db, slot=slot, now=later)                                  # approved once only


def test_2_a_rejected_request_activates_nothing_burns_the_code_and_gets_the_generic_answer(db, slot, device):
    revoked_device(db, slot, device)
    code, _ = park(db, slot, device)
    assert reject_repair(db, slot=slot, now=T0 + 6 * MIN) == device
    st = db.get(SyncDeviceState, device)
    assert (st.status, st.credential_hash) == ("revoked", "x" * 64)
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=T0 + 6 * MIN) is None
    with pytest.raises(SyncLogError):
        approve_repair(db, slot=slot, now=T0 + 6 * MIN)
    with pytest.raises(SyncLogError):
        reject_repair(db, slot=slot, now=T0 + 6 * MIN)
    result, dev = redeem(db, slot=slot, device_id=device, typed=code, now=T0 + 6 * MIN, max_failures=5, credential_hash=H)
    assert (result, dev) == (pairing.USED, None)                                  # the code is burnt


def test_3_no_action_the_request_dies_at_the_codes_normal_expiry(db, slot, device):
    revoked_device(db, slot, device)
    park(db, slot, device, now=T0 + 5 * MIN)                                      # code lives until T0 + 15 min
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=T0 + 14 * MIN) == "pending"
    late = T0 + 16 * MIN
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=late) is None
    assert not [p for p in pending_repairs(db, now=late) if p["slot"] == slot]
    with pytest.raises(SyncLogError):
        approve_repair(db, slot=slot, now=late)
    with pytest.raises(SyncLogError):
        reject_repair(db, slot=slot, now=late)
    assert db.get(SyncDeviceState, device).status == "revoked"


def test_4_a_first_pairing_is_unchanged_code_only_and_a_token_is_made_by_main(db, slot, device):
    shown = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    result, token = redeem_with_credential(db, slot=slot, device_id=device, typed=shown, now=T0, max_failures=5)
    assert result == pairing.OK and token                                         # no credential hash, no approval
    st = db.get(SyncDeviceState, device)
    assert (st.status, st.role) == ("active", "finance") and st.credential_hash
    assert not [p for p in pending_repairs(db, now=T0) if p["slot"] == slot]
    # a credential hash on a first pairing is ignored: main still makes the token
    other = "dev-" + uuid.uuid4().hex[:12]
    shown2 = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    result, token2 = redeem_with_credential(db, slot=slot, device_id=other, typed=shown2, now=T0, max_failures=5,
                                            credential_hash=H)
    assert result == pairing.OK and token2 and db.get(SyncDeviceState, other).credential_hash != H


def test_5_no_token_is_released_while_the_request_waits(db, slot, device):
    revoked_device(db, slot, device)
    code = issue_slot(db, slot=slot, intended_role="finance", now=T0 + MIN, lifetime_minutes=10)
    result, token = redeem_with_credential(db, slot=slot, device_id=device, typed=code, now=T0 + MIN, max_failures=5,
                                           credential_hash=H, device_counter=held_counter(db, device))
    assert (result, token) == (PENDING, None)
    st = db.get(SyncDeviceState, device)
    assert st.status == "revoked" and st.credential_hash == "x" * 64


def test_a_re_pairing_without_the_devices_own_credential_hash_is_refused_and_the_code_is_not_used(db, slot, device):
    revoked_device(db, slot, device)
    code = issue_slot(db, slot=slot, intended_role="finance", now=T0 + MIN, lifetime_minutes=10)
    for bad in (None, "", "short", "G" * 64, "A" * 64, 5):
        with pytest.raises(SyncLogError):
            with db.begin_nested():            # the route rolls back on the error; a savepoint does the same here
                redeem(db, slot=slot, device_id=device, typed=code, now=T0 + MIN, max_failures=5, credential_hash=bad,
                       device_counter=held_counter(db, device))
    assert redeem(db, slot=slot, device_id=device, typed=code, now=T0 + MIN, max_failures=5, credential_hash=H,
                  device_counter=held_counter(db, device))[0] == PENDING


def test_6_the_fingerprint_binds_slot_device_code_and_credential_and_ignores_how_the_code_was_typed(db):
    H2 = hashlib.sha256(b"another-token").hexdigest()
    fp = pairing.fingerprint
    base = fp("slot1", "dev-a", "ABCD-EFGH", H)
    assert re.fullmatch(r"\d{4} \d{4}", base)
    assert base == fp("slot1", "dev-a", "abcd efgh", H) == fp("slot1", "dev-a", "ABCDEFGH", H)
    assert len({base, fp("slot1", "dev-b", "ABCD-EFGH", H), fp("slot2", "dev-a", "ABCD-EFGH", H),
                fp("slot1", "dev-a", "ABCD-EFGJ", H), fp("slot1", "dev-a", "ABCD-EFGH", H2)}) == 5
    digest = hashlib.sha256(("sync-pairing-fpslot1dev-aABCDEFGH" + H).encode()).digest()
    assert base.replace(" ", "") == "%08d" % (int.from_bytes(digest, "big") % 10 ** 8)      # the specified formula
    for bad in ("", None, 5):
        with pytest.raises(pairing.PairingError):
            fp(bad, "dev-a", "ABCD-EFGH", H)
        with pytest.raises(pairing.PairingError):
            fp("slot1", bad, "ABCD-EFGH", H)
    for bad in ("", None, "x" * 64, H.upper(), H + "0", H[:-1]):
        with pytest.raises(pairing.PairingError):
            fp("slot1", "dev-a", "ABCD-EFGH", bad)


def test_the_parked_fingerprint_follows_the_credential_the_device_sent(db, slot, device):
    revoked_device(db, slot, device)
    H2 = hashlib.sha256(b"someone-elses-token").hexdigest()
    code, _ = park(db, slot, device, credential_hash=H2)
    parked = next(p for p in pending_repairs(db, now=T0 + 6 * MIN) if p["slot"] == slot)["fingerprint"]
    assert parked == pairing.fingerprint(slot, device, code, H2) and parked != pairing.fingerprint(slot, device, code, H)


def test_the_parked_fingerprint_is_the_one_the_device_computes_for_its_own_device_id(db, slot, device):
    revoked_device(db, slot, device)
    code, _ = park(db, slot, device)
    parked = next(p for p in pending_repairs(db, now=T0 + 6 * MIN) if p["slot"] == slot)["fingerprint"]
    assert parked == pairing.fingerprint(slot, device, code, H)
    assert parked != pairing.fingerprint(slot, device + "x", code, H)


def test_8_wrong_codes_count_and_lock_as_before_and_do_not_wipe_a_parked_request(db, slot, device):
    revoked_device(db, slot, device)
    park(db, slot, device)
    for _ in range(2):
        assert redeem(db, slot=slot, device_id=device, typed="WRONG-CODE", now=T0 + 6 * MIN, max_failures=5)[0] == pairing.USED
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=T0 + 6 * MIN) == "pending"
    # lockout unchanged on a fresh code: 5 wrong tries lock it, then even the right code is refused
    code = issue_slot(db, slot=slot + "-l", intended_role="finance", now=T0, lifetime_minutes=10)
    for _ in range(5):
        assert redeem(db, slot=slot + "-l", device_id=device + "l", typed="WRONG-CODE", now=T0, max_failures=5)[0] == pairing.WRONG
    assert redeem(db, slot=slot + "-l", device_id=device + "l", typed=code, now=T0, max_failures=5)[0] == pairing.LOCKED


def test_a_new_code_for_the_slot_replaces_an_older_parked_request(db, slot, device):
    revoked_device(db, slot, device)
    park(db, slot, device)
    issue_slot(db, slot=slot, intended_role="finance", now=T0 + 6 * MIN, lifetime_minutes=10)
    assert not [p for p in pending_repairs(db, now=T0 + 6 * MIN) if p["slot"] == slot]
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=T0 + 6 * MIN) is None


def test_the_status_check_needs_the_matching_device_and_token(db, slot, device):
    revoked_device(db, slot, device)
    park(db, slot, device)
    other = hashlib.sha256(b"someone-else").hexdigest()
    assert repair_status(db, slot=slot, device_id=device, credential_hash=other, now=T0 + 6 * MIN) is None
    assert repair_status(db, slot=slot, device_id=device + "x", credential_hash=H, now=T0 + 6 * MIN) is None
    assert repair_status(db, slot=slot + "x", device_id=device, credential_hash=H, now=T0 + 6 * MIN) is None
    assert repair_status(db, slot=slot, device_id=device, credential_hash=None, now=T0 + 6 * MIN) is None
    with pytest.raises(SyncLogError):                       # a wrong device id cannot be approved through another's slot
        approve_repair(db, slot=slot, now=T0 + 6 * MIN, device_id=device + "x")


def test_approve_needs_the_device_to_still_be_revoked_and_locks_its_row(db, slot, device):
    from sqlalchemy import event
    revoked_device(db, slot, device)
    park(db, slot, device)
    db.get(SyncDeviceState, device).status = "active"        # something else activated it meanwhile
    db.flush()
    with pytest.raises(SyncLogError):
        approve_repair(db, slot=slot, now=T0 + 6 * MIN)
    db.get(SyncDeviceState, device).status = "revoked"
    db.flush()
    seen = []

    def listener(c, cur, st, p, ctx, many):
        seen.append(st)
    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", listener)
    try:
        approve_repair(db, slot=slot, now=T0 + 6 * MIN)
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert any("sync_device_states" in q and "FOR UPDATE" in q for q in seen)
    assert any("sync_pairing_slots" in q and "FOR UPDATE" in q for q in seen)


def test_status_approved_answers_only_while_the_device_is_active_with_that_credential(db, slot, device):
    revoked_device(db, slot, device)
    park(db, slot, device)
    later = T0 + 7 * MIN
    approve_repair(db, slot=slot, now=later)
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=later) == "approved"
    st = db.get(SyncDeviceState, device)
    st.credential_hash = "y" * 64                      # the credential on main is no longer the one the device sent
    db.flush()
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=later) is None
    st.credential_hash = H
    st.status = "revoked"                              # revoked again after approval
    db.flush()
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=later) is None
    st.status, st.credential_hash = "active", None
    db.flush()
    assert repair_status(db, slot=slot, device_id=device, credential_hash=H, now=later) is None
