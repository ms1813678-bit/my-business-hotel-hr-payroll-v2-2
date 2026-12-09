"""The balance a screen or a document shows, read after the expiry engine has run.

Main's decision (9 Dec 2026): days whose window has closed are not balance and are not spendable from the
moment the window closes. The ledger is the single source of truth, so the exclusion is posted as soon as
the engine can prove it (app.leave_carry_expiry_auto), and every reader then sees the right number without a
second calculation.

Item 15: the number an employee is shown must not wait for someone to press a button. This is the one entry
point the screens and documents use. It runs the same engine the manual route uses (review_carry_expiry
through expire_due_grants) for the one employee being shown, in its own short transaction, then reads the raw
ledger through app.leave_ledger_read, which is deliberately untouched.

Two rules this module keeps:
- the posting transaction is committed and closed before the caller renders anything, so no table lock is
  held while a page or a PDF is built, and the read duration is logged;
- a grant the engine cannot prove is returned as needs_review with the engine's own reason, so the screen can
  say it is waiting for HR instead of quietly showing a number nobody can explain.
"""
import logging
import time
from datetime import date, datetime

from app.leave_carry_expiry_auto import AUTO_REASON_CODE, _PASS_LOCK, expire_due_grants
from app.leave_ledger_read import grouped_ledger_balances, ledger_balance

_LOG = logging.getLogger(__name__)


def _today():
    from app.models import CAIRO_TZ
    return datetime.now(CAIRO_TZ).date()


def _post_one(db, *, employee_id, leave_type_id, day, result):
    """One employee's pass on the session it is given, with the engine's refusals turned into review entries."""
    from app.restore_lock import read_restore_epoch
    from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL

    try:
        db.flush()
        # The same lock the startup pass holds, so a screen opened while the program is starting waits for that pass
        # instead of racing it into a lock timeout that reads as "needs review".
        with _PASS_LOCK:
            one = expire_due_grants(db, as_of=day, reason=AUTO_REASON_CODE, employee_id=employee_id,
                leave_type_id=leave_type_id, system_principal=SYSTEM_EXPIRY_PRINCIPAL,
                expected_epoch=read_restore_epoch(db))
    except Exception as refused:
        # The ledger is left exactly as it was, and the reason travels to the screen.
        db.rollback()
        _LOG.warning('expiry pass failed for employee %s: %s', employee_id, refused)
        result['failed'] = str(refused) or refused.__class__.__name__
        result['needs_review'].append(dict(employee_id=employee_id, leave_type_id=leave_type_id,
            grant_kind='', grant_id='', refused=result['failed']))
        return
    for key in ('posted', 'not_due', 'needs_review'):
        result[key].extend(one[key])


def post_due_expiries(*, employee_ids, leave_type_id=None, as_of=None, commit=True, session_factory=None,
                      db=None):
    """Post every proven exclusion that is due for these employees.

    commit=True (the production path) opens its **own** short session and commits there, so a page render never commits
    the caller's session: an earlier version committed the request session, which broke a test's teardown and could
    leave half a request in the database. The locks are released when that session closes, before anything renders.

    commit=False runs on the session passed in (db=...), which is what a test wants: everything stays in the caller's
    transaction and is rolled back with it.

    Returns {'posted': [...], 'not_due': [...], 'needs_review': [...], 'failed': reason or None}. A failure never raises
    into a page render: it is reported, because a screen that refuses to open tells HR nothing about the grant that
    needs review.
    """
    day = as_of or _today()
    result = dict(posted=[], not_due=[], needs_review=[], failed=None)
    if not commit:
        if db is None:
            raise ValueError('commit=False needs the session to run on.')
        for employee_id in employee_ids:
            _post_one(db, employee_id=employee_id, leave_type_id=leave_type_id, day=day, result=result)
        return result
    from app.db import SessionLocal
    factory = session_factory or SessionLocal
    for employee_id in employee_ids:
        with factory() as own:
            _post_one(own, employee_id=employee_id, leave_type_id=leave_type_id, day=day, result=result)
            own.commit()
    return result


def _review(result):
    return dict(needs_review=result['needs_review'], posted=result['posted'],
                pass_failed=result['failed'])


def expiry_aware_balance(db, *, employee_id, leave_type_id, as_of=None, commit=True, session_factory=None):
    """The balance for one employee and type, read after the expiry engine has run.

    The pass commits in its own session (post_due_expiries), so a request never commits its own session on a read path;
    a test passes commit=False to keep everything in its transaction.
    """
    """(balance, review) for one employee and one leave type, with due exclusions already posted."""
    started = time.monotonic()
    result = post_due_expiries(employee_ids=(employee_id,), leave_type_id=leave_type_id, as_of=as_of,
                               commit=commit, db=db, session_factory=session_factory)
    # The pass may have committed, so the caller must not answer from a stale identity map.
    db.expire_all()
    balance = ledger_balance(db, employee_id, leave_type_id)
    _LOG.info('expiry-aware balance read employee=%s type=%s posted=%s review=%s took_ms=%s',
        employee_id, leave_type_id, len(result['posted']), len(result['needs_review']),
        int((time.monotonic() - started) * 1000))
    return dict(balance=balance, **_review(result))


def expiry_aware_grouped_balances(db, *, employee_ids, as_of=None, commit=True, session_factory=None):
    """The same read for several employees at once, as the employee card shows them."""
    started = time.monotonic()
    employee_ids = tuple(employee_ids)
    result = post_due_expiries(employee_ids=employee_ids, as_of=as_of, commit=commit, db=db,
                               session_factory=session_factory)
    db.expire_all()
    grouped = grouped_ledger_balances(db, employee_ids=list(employee_ids))
    _LOG.info('expiry-aware grouped read employees=%s posted=%s review=%s took_ms=%s',
        len(employee_ids), len(result['posted']), len(result['needs_review']),
        int((time.monotonic() - started) * 1000))
    return dict(grouped=grouped, **_review(result))


def review_count(review):
    """How many grants the engine could not prove: the number the screen shows as waiting for HR."""
    return len(review.get('needs_review') or ())
