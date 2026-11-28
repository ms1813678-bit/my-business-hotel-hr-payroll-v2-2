"""Migration 0086 and models: device state, conflicts, returned sessions (PostgreSQL).

Every test uses its own random device id and digest and deletes what it wrote, so a rerun in the same
database passes. (The sync change log itself is append-only; these three tables are not.)
"""
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import SyncConflict, SyncDeviceState, SyncReturnedSession

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
EMP = str(uuid.uuid4())


@pytest.fixture()
def device():
    dev = "dev-" + uuid.uuid4().hex[:12]
    yield dev
    with SessionLocal.begin() as db:
        for model in (SyncConflict, SyncReturnedSession):
            db.execute(delete(model).where(model.device_id.like(dev + "%")))
        db.execute(delete(SyncDeviceState).where(SyncDeviceState.device_id.like(dev + "%")))


def test_device_state_defaults_and_counter_checks(device):
    with SessionLocal.begin() as db:
        db.add(SyncDeviceState(device_id=device, role="finance"))
    with SessionLocal() as db:
        row = db.get(SyncDeviceState, device)
        assert row.status == "active" and row.last_counter_received == 0
        assert row.last_main_seq_acked == 0 and row.last_received_at is None
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.add(SyncDeviceState(device_id=device + "y", role="finance", last_counter_received=-1))
        db.flush()
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.add(SyncDeviceState(device_id=device + "z", role="bogus_role"))
        db.flush()


def test_conflict_is_unique_per_device_counter_and_keeps_both_values(device):
    kw = dict(device_id=device, origin_counter=7, entity="employees", uid=EMP,
              field="full_name", reason="same_field_changed",
              device_old_value="A", device_new_value="B", main_value="Z", received_at=T0)
    with SessionLocal.begin() as db:
        db.add(SyncConflict(**kw))
    with SessionLocal() as db:
        row = db.scalar(select(SyncConflict).where(SyncConflict.device_id == device))
        assert row.status == "pending" and row.main_value == "Z" and row.device_new_value == "B"
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.add(SyncConflict(**kw))  # same (device, counter): a decision can only be recorded once
        db.flush()
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.add(SyncConflict(**{**kw, "origin_counter": 8, "reason": "invented"}))
        db.flush()


def test_returned_session_digest_is_unique_and_stores_the_warning_as_given(device):
    digest = uuid.uuid4().hex + uuid.uuid4().hex
    warning = '{"entity": "employees", "field": "basic_salary", "origin_counter": 2, "reason": "hidden_field"}'
    kw = dict(device_id=device, session_digest=digest, row_count=2, warning_json=warning, received_at=T0)
    with SessionLocal.begin() as db:
        db.add(SyncReturnedSession(**kw))
    with SessionLocal() as db:
        row = db.scalar(select(SyncReturnedSession).where(SyncReturnedSession.device_id == device))
        assert row.status == "returned" and row.warning_json == warning
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.add(SyncReturnedSession(**{**kw, "device_id": device + "x"}))  # same digest replayed
        db.flush()
