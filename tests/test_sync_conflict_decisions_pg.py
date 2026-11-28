"""apply_decision on a real SyncConflict row (PostgreSQL), rolled back after each test."""
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuditLog, SyncConflict
from app.sync_conflict_decisions import apply_decision

T0 = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
EMP = str(uuid.uuid4())


@pytest.fixture()
def db():
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


def make(db, **over):
    kw = dict(device_id="dev-" + uuid.uuid4().hex[:12], origin_counter=3, entity="employees", uid=EMP,
              field="full_name", reason="same_field_changed", device_old_value="A", device_new_value="B",
              main_value="Z", received_at=T0)
    kw.update(over)
    row = SyncConflict(**kw)
    db.add(row)
    db.flush()
    return row


def test_accept_applies_once_and_the_second_decision_is_a_no_op(db):
    row = make(db)
    seen = []
    out = apply_decision(db, row.id, decision="accept", decided_by="system_admin", now=T0,
                         apply_op=lambda d, op, as_decided=False: seen.append((op.new_value, as_decided)))
    assert out.status == "accepted" and seen == [("B", True)]
    again = apply_decision(db, row.id, decision="reject", decided_by="someone_else", now=T0,
                           apply_op=lambda d, op, as_decided=False: seen.append("again"))
    assert again.status == "accepted" and again.decided_by == "system_admin" and seen == [("B", True)]
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "sync_conflict_decision",
                                              AuditLog.entity_id == str(row.id))).all()
    assert len(audit) == 1 and audit[0].new_value == "accept"
    assert "B" not in audit[0].reason and "Z" not in audit[0].reason


def test_failed_apply_leaves_the_conflict_pending(db):
    row = make(db)

    def boom(d, op, as_decided=False):
        raise ValueError("business rule refused")
    with pytest.raises(ValueError):
        apply_decision(db, row.id, decision="accept", decided_by="system_admin", now=T0, apply_op=boom)
    assert db.get(SyncConflict, row.id).status == "pending"
