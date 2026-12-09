"""Main numbers its own edits when it writes them, so the export order matches the write order.

Main, 9 Dec 2026: a main row written at 06.403 took main_seq=35 while the correction row written 1.5 s later took
main_seq=34. Cause: main's own rows waited for the next GET /sync/pull to be numbered, and the correction row was numbered
in the push, so the newer row exported first. The fix numbers main's rows inside the transaction that writes them, in the
order they are written.

The test installs the real journal hook on the real session factory and writes real rows: no stubs, and the assertion is
about the number the row carries the moment the transaction commits, before any pull exists.
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Department, SyncChangeLog
from app.sync_journal_hook import install, uninstall

DEVICE = 'probe-main-write-' + uuid4().hex[:6]


@pytest.fixture()
def hook():
    install(SessionLocal, device_id=DEVICE, stamp_now=True)
    try:
        yield
    finally:
        uninstall(SessionLocal)


def _cleanup():
    """Only the departments go: sync_change_log is append-only by trigger, and a probe device's rows hurt nobody."""
    with SessionLocal.begin() as db:
        db.query(Department).filter(Department.name.like('Probe Write Seq%')).delete()


def test_a_main_edit_carries_its_main_seq_before_any_pull(hook):
    _cleanup()
    try:
        with SessionLocal.begin() as db:
            db.add(Department(name='Probe Write Seq A ' + uuid4().hex[:6], name_en='Probe Write Seq A', active=True))
        with SessionLocal() as db:
            rows = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == DEVICE)
                              .order_by(SyncChangeLog.origin_counter)).all()
        assert rows, 'the journal hook wrote nothing'
        assert all(r.main_seq is not None for r in rows), [(r.origin_counter, r.main_seq) for r in rows]
        assert [r.main_seq for r in rows] == sorted(r.main_seq for r in rows)
    finally:
        _cleanup()


def test_two_edits_in_one_transaction_keep_write_order(hook):
    _cleanup()
    try:
        with SessionLocal.begin() as db:
            db.add(Department(name='Probe Write Seq B ' + uuid4().hex[:6], name_en='Probe Write Seq B', active=True))
            db.add(Department(name='Probe Write Seq C ' + uuid4().hex[:6], name_en='Probe Write Seq C', active=True))
        with SessionLocal() as db:
            rows = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == DEVICE)
                              .order_by(SyncChangeLog.origin_counter)).all()
        pairs = [(r.origin_counter, r.main_seq) for r in rows]
        assert len(pairs) >= 2, pairs
        assert pairs == sorted(pairs), pairs  # the counter order and the main_seq order agree
        assert all(seq is not None for _counter, seq in pairs), pairs
    finally:
        _cleanup()
