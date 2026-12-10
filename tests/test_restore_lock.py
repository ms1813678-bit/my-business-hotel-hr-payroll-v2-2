"""Restore write-exclusion: lock helpers are inert off PostgreSQL, and the
restore window plus every credential-mutating path stay wired to one key."""
import inspect

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import backup_workflow, restore_lock
from app.db import Base


def _sqlite_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_lock_helpers_noop_on_sqlite(monkeypatch):
    monkeypatch.setattr(restore_lock, "database_is_postgres", lambda: False)
    db = _sqlite_session()
    try:
        restore_lock.acquire_credential_write_lock(db)  # must not raise
        with restore_lock.hold_restore_lock() as connection:
            assert connection is None
    finally:
        db.close()


def test_restore_holds_one_session_lock_across_swap_and_finalize():
    source = inspect.getsource(backup_workflow.restore_backup)
    assert "hold_restore_lock" in source
    assert "swap_connection=lock_connection" in source
    # The lock must wrap the finalize AND the rollback restore, not just the
    # snapshot: both _restore_archive_contents calls sit inside the context.
    assert source.index("hold_restore_lock") < source.index("_finalize_restored_security")
    assert source.index("_restore_archive_contents(pre_restore_path") > source.index("hold_restore_lock")
    assert "pg_advisory_lock" in inspect.getsource(restore_lock.hold_restore_lock)


def test_schema_swap_runs_on_the_lock_connection():
    """The terminate query excludes the backend it executes on, so running it
    on the lock connection keeps the lock alive; a second connection would be
    terminated and the lock silently lost."""
    source = inspect.getsource(backup_workflow._restore_archive_contents)
    assert "_replace_public_schema(swap_connection)" in source
    terminate = inspect.getsource(backup_workflow._replace_public_schema)
    assert "pid <> pg_backend_pid()" in terminate


def test_every_credential_write_path_takes_the_xact_lock():
    import app.main as main

    source = inspect.getsource(main)
    # No text count of call sites here: it broke on the rename (take_exclusive_credential_gate, 10 Dec 2026) and it
    # guards less than it claims. Which routes reach the gate is pinned by name in tests/test_gate_audit_repo.py, so a
    # route that stops reaching it fails there.
    assert "take_exclusive_credential_gate(db" in source
    lock_source = inspect.getsource(restore_lock._acquire_credential_write_lock)
    assert restore_lock.acquire_credential_write_lock is restore_lock.take_exclusive_credential_gate
    assert "pg_advisory_xact_lock" in lock_source
    assert "RESTORE_LOCK_KEY" in lock_source


def test_the_department_projection_takes_the_exclusive_gate_only_for_a_writer(monkeypatch):
    """The gate follows the caller: a screen that only reads takes the shared restore gate, a writer takes the exclusive one.

    `_manual_department_projection` took `leave_write_guard` unconditionally, so the clearance screen (a read, reached
    through the confirmed projection from clearance_prefill) asked for the exclusive credential gate from inside a route
    that never declared it and answered 500 on every route in every language (Instinct, 10 Dec 2026). The gate is now chosen
    by the `writing` flag the caller passes, as in `leave_source_reconciliation` and the confirmed projection above it.
    """
    from datetime import date

    from app import department_preparation_workflow as workflow
    from app import leave_policy_store

    calls = []
    monkeypatch.setattr(workflow, "leave_write_guard", lambda db, **identity: calls.append("exclusive"))
    monkeypatch.setattr(leave_policy_store, "policy_read_guard", lambda db, **identity: calls.append("shared"))
    # The guard runs before any group is read, so an empty review set proves the guard choice without a database.
    monkeypatch.setattr(workflow, "read_manual_opening_group", lambda db, group_id, **identity: [])
    selection = dict(group_ids=("a" * 64,), department_id=1, month_start=date(2026, 3, 1), policy=None,
                     current_insurance_years=(), age_evaluation_dates=(), actor_id=1, session_id=1,
                     session_version=1, expected_epoch=0)

    with pytest.raises(ValueError):
        workflow._manual_department_projection(db=None, **selection)
    assert calls == ["shared"]

    calls.clear()
    with pytest.raises(ValueError):
        workflow._manual_department_projection(db=None, writing=True, **selection)
    assert calls == ["exclusive"]
