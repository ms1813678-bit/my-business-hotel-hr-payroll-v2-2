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


def post_due_expiries(db, *, employee_ids, leave_type_id=None, as_of=None, commit=True):
    """Post every proven exclusion that is due for these employees, then release the locks.

    The pass runs on the caller's session: pending work is flushed first (the engine needs a clean
    transaction), and the transaction is committed before the caller renders anything, so no table lock is
    held while a page or a PDF is built. commit=False keeps everything in the caller's transaction, which is
    what a test wants.

    Returns {'posted': [...], 'not_due': [...], 'needs_review': [...], 'failed': reason or None}. A failure
    never raises into a page render: it is reported, because a screen that refuses to open tells HR nothing
    about the grant that needs review.
    """
    from app.restore_lock import read_restore_epoch
    from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL

    day = as_of or _today()
    result = dict(posted=[], not_due=[], needs_review=[], failed=None)
    for employee_id in employee_ids:
        try:
            db.flush()
            # The same lock the startup pass holds, so a screen opened while the program is starting waits for that
            # pass instead of racing it into a lock timeout that reads as "needs review".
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
            continue
        if commit:
            db.commit()
        for key in ('posted', 'not_due', 'needs_review'):
            result[key].extend(one[key])
    return result


def _review(result):
    return dict(needs_review=result['needs_review'], posted=result['posted'],
                pass_failed=result['failed'])


def expiry_aware_balance(db, *, employee_id, leave_type_id, as_of=None, commit=True):
    """Not wired into a request yet.

    A first attempt called this from the leave request route and the employee card. Committing inside a request
    session broke a test's teardown and a module-level name made the leave screen answer 500 on every draft (CI
    run on f7e61efb). The read itself is proven by tests/test_leave_expiry_balance_read.py; the wiring needs the
    pass to run in its own session, committed there, so the caller's session is never committed on a read path.
    """
    """(balance, review) for one employee and one leave type, with due exclusions already posted."""
    started = time.monotonic()
    result = post_due_expiries(db, employee_ids=(employee_id,), leave_type_id=leave_type_id, as_of=as_of,
                               commit=commit)
    # The pass may have committed, so the caller must not answer from a stale identity map.
    db.expire_all()
    balance = ledger_balance(db, employee_id, leave_type_id)
    _LOG.info('expiry-aware balance read employee=%s type=%s posted=%s review=%s took_ms=%s',
        employee_id, leave_type_id, len(result['posted']), len(result['needs_review']),
        int((time.monotonic() - started) * 1000))
    return dict(balance=balance, **_review(result))


def expiry_aware_grouped_balances(db, *, employee_ids, as_of=None, commit=True):
    """The same read for several employees at once, as the employee card shows them."""
    started = time.monotonic()
    employee_ids = tuple(employee_ids)
    result = post_due_expiries(db, employee_ids=employee_ids, as_of=as_of, commit=commit)
    db.expire_all()
    grouped = grouped_ledger_balances(db, employee_ids=list(employee_ids))
    _LOG.info('expiry-aware grouped read employees=%s posted=%s review=%s took_ms=%s',
        len(employee_ids), len(result['posted']), len(result['needs_review']),
        int((time.monotonic() - started) * 1000))
    return dict(grouped=grouped, **_review(result))


def review_count(review):
    """How many grants the engine could not prove: the number the screen shows as waiting for HR."""
    return len(review.get('needs_review') or ())
