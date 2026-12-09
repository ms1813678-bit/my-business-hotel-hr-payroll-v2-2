"""The balance a screen or a document shows, read after the expiry pass has run, plus the grants it marked due.

Main's decision (9 Dec 2026): the automatic pass shows, it does not record. Days whose window has closed stay in the
ledger until HR records the reviewed exclusion, because the carry window is HR's decision for each employee; what the
pass adds is a visible mark with the day the grant became due, so the number on the screen is never lowered by a
machine and never silently unexplained.

This is the one entry point the screens and documents use. It runs the same engine the manual route uses
(review_carry_expiry, through mark_due_grants) for the employee being shown, in its own short transaction, then reads
the raw ledger through app.leave_ledger_read, which is deliberately untouched.

Three rules this module keeps:
- the marking transaction is committed and closed before the caller renders anything, so no table lock is held while a
  page or a PDF is built, and the read duration is logged;
- the balance is the raw ledger. Nothing here deducts a day, ever;
- a grant the engine cannot prove is returned as needs_review with the engine's own reason, so the screen can say it is
  waiting for HR instead of showing a number nobody can explain.
"""
import logging
import time
from datetime import date, datetime

from app.leave_carry_expiry_auto import _PASS_LOCK, mark_due_grants
from app.leave_ledger_read import grouped_ledger_balances, ledger_balance

_LOG = logging.getLogger(__name__)

# How long a screen waits for the startup pass before it says "preparing" instead of showing a number (Main, 9 Dec
# 2026): the pass finishes in seconds, so a screen opened during a start waits for it. A wrong number is worse than
# "wait a moment", and the raw ledger is never a fallback.
LOCK_WAIT_SECONDS = 10.0
LOCK_RETRY_PAUSE = 0.2


def _lock_is_busy(refused):
    """True when the refusal is the pass lock being held by another pass, not a defect in the engine."""
    name = refused.__class__.__name__
    if name in ("LockNotAvailable", "OperationalError"):
        return True
    text = str(refused).lower()
    return "locknotavailable" in text or "lock timeout" in text or "could not obtain lock" in text


def _today():
    from app.models import CAIRO_TZ
    return datetime.now(CAIRO_TZ).date()


def _mark_one(db, *, employee_id, leave_type_id, day, result):
    """One employee's pass on the session it is given, with the engine's refusals turned into review entries."""
    from app.restore_lock import read_restore_epoch
    from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL, SYSTEM_EXPIRY_PURPOSE, ensure_system_principal

    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            db.flush()
            # The same lock the startup pass holds, so a screen opened while the program is starting waits for that pass
            # instead of racing it into a lock timeout that reads as "needs review".
            with _PASS_LOCK:
                ensure_system_principal(db, name=SYSTEM_EXPIRY_PRINCIPAL, purpose=SYSTEM_EXPIRY_PURPOSE)
                one = mark_due_grants(db, as_of=day, employee_id=employee_id, leave_type_id=leave_type_id,
                    system_principal=SYSTEM_EXPIRY_PRINCIPAL, expected_epoch=read_restore_epoch(db))
            break
        except Exception as refused:
            db.rollback()
            if _lock_is_busy(refused) and time.monotonic() < deadline:
                time.sleep(LOCK_RETRY_PAUSE)
                continue
            if _lock_is_busy(refused):
                # Still running after the whole wait: say so and show no number at all. Never the raw ledger: a wrong
                # number is worse than "wait a moment" (Main, 9 Dec 2026).
                _LOG.warning('expiry pass still busy for employee %s after %ss', employee_id, LOCK_WAIT_SECONDS)
                result['preparing'] = True
                return
            # A real failure is not a grant waiting for HR: the two messages are different and must not merge.
            _LOG.warning('expiry pass failed for employee %s: %s', employee_id, refused)
            result['failed'] = str(refused) or refused.__class__.__name__
            return
    for key in ('due', 'not_due', 'needs_review'):
        result[key].extend(one[key])


def mark_due_expiries(*, employee_ids, leave_type_id=None, as_of=None, commit=True, session_factory=None,
                      db=None):
    """Mark every proven due grant for these employees. Nothing is recorded and no day is deducted.

    commit=True (the production path) opens its **own** short session and commits there, so a page render never commits
    the caller's session: an earlier version committed the request session, which broke a test's teardown and could
    leave half a request in the database. The locks are released when that session closes, before anything renders.

    commit=False runs on the session passed in (db=...), which is what a test wants: everything stays in the caller's
    transaction and is rolled back with it.

    Returns {'due': [...], 'not_due': [...], 'needs_review': [...], 'failed': reason or None,
    'preparing': True when the pass lock was still held after the wait}. A failure never raises into a page render: it
    is reported, because a screen that refuses to open tells HR nothing about the grant that needs review.
    """
    day = as_of or _today()
    result = dict(due=[], not_due=[], needs_review=[], failed=None, preparing=False)
    if not commit:
        if db is None:
            raise ValueError('commit=False needs the session to run on.')
        for employee_id in employee_ids:
            _mark_one(db, employee_id=employee_id, leave_type_id=leave_type_id, day=day, result=result)
        return result
    from app.db import SessionLocal
    factory = session_factory or SessionLocal
    for employee_id in employee_ids:
        with factory() as own:
            _mark_one(own, employee_id=employee_id, leave_type_id=leave_type_id, day=day, result=result)
            own.commit()
    return result


def _review(result):
    return dict(needs_review=result['needs_review'], due=result['due'],
                pass_failed=result['failed'], preparing=bool(result.get('preparing')))


def expiry_aware_balance(db, *, employee_id, leave_type_id, as_of=None, commit=True, session_factory=None):
    """The balance for one employee and type, read after the expiry pass has marked what is due.

    The balance is the raw ledger: no automatic pass deducts a day. The marks travel in the review dict so the screen
    can say "due for exclusion since <date>" above the button that records it.

    The pass commits in its own session (mark_due_expiries), so a request never commits its own session on a read path;
    a test passes commit=False to keep everything in its transaction.
    """
    started = time.monotonic()
    result = mark_due_expiries(employee_ids=(employee_id,), leave_type_id=leave_type_id, as_of=as_of,
                               commit=commit, db=db, session_factory=session_factory)
    if result.get('preparing'):
        # No balance at all: the screen says "preparing" instead of printing a number whose marks are not known yet.
        return dict(balance=None, **_review(result))
    # The pass may have committed, so the caller must not answer from a stale identity map.
    db.expire_all()
    balance = ledger_balance(db, employee_id, leave_type_id)
    _LOG.info('expiry-aware balance read employee=%s type=%s due=%s review=%s took_ms=%s',
        employee_id, leave_type_id, len(result['due']), len(result['needs_review']),
        int((time.monotonic() - started) * 1000))
    return dict(balance=balance, **_review(result))


def expiry_aware_grouped_balances(db, *, employee_ids, as_of=None, commit=True, session_factory=None):
    """The same read for several employees at once, as the employee card shows them."""
    started = time.monotonic()
    employee_ids = tuple(employee_ids)
    result = mark_due_expiries(employee_ids=employee_ids, as_of=as_of, commit=commit, db=db,
                               session_factory=session_factory)
    if result.get('preparing'):
        return dict(grouped=None, **_review(result))
    db.expire_all()
    grouped = grouped_ledger_balances(db, employee_ids=list(employee_ids))
    _LOG.info('expiry-aware grouped read employees=%s due=%s review=%s took_ms=%s',
        len(employee_ids), len(result['due']), len(result['needs_review']),
        int((time.monotonic() - started) * 1000))
    return dict(grouped=grouped, **_review(result))


def review_count(review):
    """How many grants the engine could not prove: the number the screen shows as waiting for HR."""
    return len(review.get('needs_review') or ())


def due_count(review):
    """How many grants are marked due for exclusion and waiting for the manager's reviewed decision."""
    return len(review.get('due') or ())
