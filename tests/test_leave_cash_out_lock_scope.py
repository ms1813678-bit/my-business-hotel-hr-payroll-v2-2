"""One employee's cash-out serializes with itself and with nobody else.

The table locks this replaced (SHARE ROW EXCLUSIVE on leave_cash_outs and audit_logs) made one clerk's cash-out block
every other clerk's, and the write gate's 3 s lock_timeout turned that into a busy answer for work on a different
employee (Main, 10 Dec 2026). Real migrated PostgreSQL: the lock is a PostgreSQL advisory lock keyed by the employee.
"""
import inspect

from sqlalchemy import text

from app import leave_cash_out
from app.db import engine
from app.leave_cash_out import _employee_lock


def _free(conn, sql, params=None):
    """Run one lock attempt in a savepoint with a 300 ms timeout; report whether it was free."""
    conn.execute(text("SELECT set_config('lock_timeout', '300ms', true)"))
    try:
        with conn.begin_nested():
            conn.execute(text(sql), params or {})
        return True
    except Exception as exc:  # noqa: BLE001 - the sqlstate is the assertion
        assert getattr(getattr(exc, 'orig', None), 'sqlstate', None) == '55P03', exc
        return False


def _key(employee_id):
    return {'key': f'leave_cash_out:{employee_id}'}


def test_two_different_employees_never_wait_for_each_other():
    with engine.connect() as first, engine.connect() as second:
        first.begin()
        _employee_lock(first, 910001)
        second.begin()
        assert _free(second, 'SELECT pg_advisory_xact_lock(hashtext(:key))', _key(910002)), \
            'a second employee must not wait for the first'
        second.rollback()
        second.begin()
        assert not _free(second, 'SELECT pg_advisory_xact_lock(hashtext(:key))', _key(910001)), \
            'the same employee still serializes'
        second.rollback()
        first.rollback()


def test_the_cash_out_lock_reserves_no_table():
    with engine.connect() as first, engine.connect() as second:
        first.begin()
        _employee_lock(first, 910003)
        second.begin()
        assert _free(second, 'LOCK TABLE leave_cash_outs, audit_logs IN SHARE ROW EXCLUSIVE MODE NOWAIT'), \
            "one employee's cash-out must not reserve the cash-out or audit tables"
        second.rollback()
        first.rollback()


def test_the_shared_locks_take_the_employee_lock_and_no_table_lock():
    source = inspect.getsource(leave_cash_out._locks)
    assert '_employee_lock(db, employee_id)' in source
    assert 'LOCK TABLE' not in source, 'the table locks are what made two employees conflict'


def test_the_cancel_route_is_exempt_from_the_restore_request_gate():
    """The request gate holds a shared restore lock for the whole request on its own connection.

    The cancellation takes the exclusive credential gate inside its transaction, so without its own exemption the
    request waited on itself and answered "someone else is working on this employee" after the three-second lock
    timeout, every time (Main's cancel screen, 10 Dec 2026). The review and confirm paths are exempt for the same
    reason; a new write path that forgets this must fail here.
    """
    from app.restore_lock import route_declares_exclusive_gate

    receipt = 'a' * 64
    assert route_declares_exclusive_gate('POST', f'/leave/cash-out/5/receipts/{receipt}/cancel')
    assert route_declares_exclusive_gate('POST', '/leave/cash-out/5/review')
    assert route_declares_exclusive_gate('POST', '/leave/cash-out/5/confirm')
    # The read screen keeps the gate: it takes no exclusive lock.
    assert not route_declares_exclusive_gate('GET', '/leave/cash-out/5')
    # A malformed receipt id still resolves to the cancel route (the path pattern is the route's), and the route
    # refuses it with a blank-reason/invalid-id 400 before it does any work; declaring the gate there is harmless.
    assert route_declares_exclusive_gate('POST', '/leave/cash-out/5/receipts/not-a-digest/cancel')
