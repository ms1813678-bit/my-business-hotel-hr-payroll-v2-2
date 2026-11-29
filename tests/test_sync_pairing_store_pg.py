"""Pairing storage and device revocation (PostgreSQL), rolled back after each test."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import sync_pairing as pairing
from app.db import SessionLocal
from app.models import SyncDeviceState, SyncPairingSlot
from app.sync_change_log import SyncLogError
from app.sync_pairing_store import issue_slot, redeem, revoke_device

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)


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


def test_issue_stores_only_a_hash_and_redeem_creates_the_device_once(db, slot, device):
    shown = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    assert shown.replace("-", "") not in db.get(SyncPairingSlot, slot).record_json  # the code itself is never stored
    assert redeem(db, slot=slot, device_id=device, typed=shown, now=T0 + MIN, max_failures=3) == (pairing.OK, device)
    state = db.get(SyncDeviceState, device)
    assert state.role == "finance" and state.status == "active"
    result, dev = redeem(db, slot=slot, device_id=device + "x", typed=shown, now=T0 + 2 * MIN, max_failures=3)
    assert (result, dev) == (pairing.USED, None) and db.get(SyncDeviceState, device + "x") is None


def test_reissue_invalidates_the_older_code(db, slot, device):
    first = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    second = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    assert first != second
    assert redeem(db, slot=slot, device_id=device, typed=first, now=T0 + MIN, max_failures=5)[0] == pairing.WRONG
    assert redeem(db, slot=slot, device_id=device, typed=second, now=T0 + MIN, max_failures=5) == (pairing.OK, device)


def test_failures_lock_the_slot_and_no_device_is_created(db, slot, device):
    issue_slot(db, slot=slot, intended_role="assistant_manager", now=T0, lifetime_minutes=10)
    for _ in range(3):
        assert redeem(db, slot=slot, device_id=device, typed="WXYZ-2222", now=T0, max_failures=3)[0] == pairing.WRONG
    assert redeem(db, slot=slot, device_id=device, typed="WXYZ-2222", now=T0, max_failures=3)[0] == pairing.LOCKED
    assert db.get(SyncDeviceState, device) is None


def test_expired_code_is_refused(db, slot, device):
    shown = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    result, dev = redeem(db, slot=slot, device_id=device, typed=shown, now=T0 + 11 * MIN, max_failures=3)
    assert (result, dev) == (pairing.EXPIRED, None) and db.get(SyncDeviceState, device) is None


def test_unknown_slot_is_wrong_and_creates_nothing(db, slot, device):
    assert redeem(db, slot=slot, device_id=device, typed="WXYZ-2222", now=T0, max_failures=3) == (pairing.WRONG, None)
    assert db.get(SyncDeviceState, device) is None


def test_revoke_stamps_who_and_when_and_needs_an_aware_clock(db, slot, device):
    shown = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    redeem(db, slot=slot, device_id=device, typed=shown, now=T0, max_failures=3)
    with pytest.raises(SyncLogError):
        revoke_device(db, device_id=device, revoked_by="system_admin", now=datetime(2026, 11, 28, 10, 0))
    with pytest.raises(SyncLogError):
        revoke_device(db, device_id=device, revoked_by="", now=T0)
    state = revoke_device(db, device_id=device, revoked_by="system_admin", now=T0 + timedelta(hours=1))
    assert (state.status, state.revoked_by, state.revoked_at) == ("revoked", "system_admin", T0 + timedelta(hours=1))
    with pytest.raises(SyncLogError):
        revoke_device(db, device_id=device + "nope", revoked_by="system_admin", now=T0)


def test_an_active_device_is_never_paired_again_and_the_role_never_changes(db, slot, device):
    shown = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    redeem(db, slot=slot, device_id=device, typed=shown, now=T0, max_failures=3)
    again = issue_slot(db, slot=slot, intended_role="assistant_manager", now=T0, lifetime_minutes=10)
    with pytest.raises(SyncLogError):
        redeem(db, slot=slot, device_id=device, typed=again, now=T0, max_failures=3)
    state = db.get(SyncDeviceState, device)
    assert state.role == "finance" and state.status == "active"


@pytest.mark.parametrize("role", ["system_admin", "finance", "assistant_manager"])
def test_an_active_device_of_any_role_is_refused_and_the_code_is_not_consumed(db, slot, device, role):
    shown = issue_slot(db, slot=slot, intended_role=role, now=T0, lifetime_minutes=10)
    redeem(db, slot=slot, device_id=device, typed=shown, now=T0, max_failures=3)
    again = issue_slot(db, slot=slot, intended_role="finance", now=T0, lifetime_minutes=10)
    with pytest.raises(SyncLogError):
        with db.begin_nested():                     # the route rolls back on the error; a savepoint does the same here
            redeem(db, slot=slot, device_id=device, typed=again, now=T0, max_failures=3, credential_hash="a" * 64)
    other = "dev-" + uuid.uuid4().hex[:12]
    assert redeem(db, slot=slot, device_id=other, typed=again, now=T0, max_failures=3)[0] == pairing.OK
