"""The termination-evidence READ takes the shared restore gate; only a WRITE takes the exclusive one.

The clearance screen answered 500 for every employee who had a saved leave decision and a carried month: the read
path called leave_write_guard, which takes pg_advisory_xact_lock on the restore key, while the request already held
the SHARED gate on the same key from the middleware connection. The request waited on itself until the 3-second
lock_timeout killed it (LockNotAvailable, measured from the log and pg_stat_activity; Main, 10 Dec 2026).

These tests read the gate choice directly, so they fail on the old code without needing a lock to time out: the
guard is stubbed to record which gate ran, and the first statement after it stops the call.
"""
import inspect
from datetime import date

import pytest

from app import leave_termination_decision
from app.leave_termination_evidence import read_termination_evidence

IDENTITY = dict(actor_id=1, session_id=1, session_version=1, expected_epoch=None)


class _Stop(Exception):
    """Raised by the stub session on the first statement after the gate, so nothing else has to exist."""


class _Dialect:
    name = "sqlite"  # the bounded-workbook wrapper only tunes lock_timeout on PostgreSQL


class _Bind:
    dialect = _Dialect()


class _StubSession:
    def get_bind(self):
        return _Bind()

    def execute(self, *args, **kwargs):
        raise _Stop


def _gates(monkeypatch):
    seen = []
    monkeypatch.setattr("app.write_guards.leave_write_guard", lambda db, **kw: seen.append("exclusive"))
    monkeypatch.setattr("app.leave_policy_store.policy_read_guard", lambda db, **kw: seen.append("shared"))
    return seen


def _call(**over):
    kwargs = dict(selection_id=1, department_id=1, end_work_date=date(2026, 3, 15), current_insurance_years={},
                  age_evaluation_dates={}, release_evaluated_on=date(2026, 3, 18), **IDENTITY)
    kwargs.update(over)
    return read_termination_evidence(_StubSession(), **kwargs)


def test_a_read_takes_the_shared_gate_and_never_the_exclusive_one(monkeypatch):
    seen = _gates(monkeypatch)
    with pytest.raises(_Stop):
        _call()
    assert seen == ["shared"], "the read path took the exclusive restore gate, which deadlocks the request itself"


def test_a_write_still_takes_the_exclusive_gate(monkeypatch):
    seen = _gates(monkeypatch)
    with pytest.raises(_Stop):
        _call(writing=True)
    assert seen == ["exclusive"]


def test_the_saving_path_asks_for_the_exclusive_gate_and_the_clearance_path_does_not():
    """A pin on the two callers: dropping writing=True from the save would let a save run under the shared gate."""
    save_source = inspect.getsource(leave_termination_decision.record_decision)
    assert "writing=True" in save_source
    clearance = inspect.getsource(leave_termination_decision.through_date_information)
    assert "writing=False" in clearance, "the default must stay a read"
    import app.clearance_prefill as clearance_prefill
    assert "writing=True" not in inspect.getsource(clearance_prefill.check_leave_fresh)
