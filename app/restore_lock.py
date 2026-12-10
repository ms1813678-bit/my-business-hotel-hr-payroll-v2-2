"""Advisory-lock coordination between backup restores and credential writes.

A restore holds a session-level PostgreSQL advisory lock from before the
security-state snapshot until the post-restore finalization (or the rollback)
finishes. Every credential-mutating transaction first takes a
transaction-level advisory lock on the same key, so a credential write either
completes before the restore snapshot is captured or waits until the restore
is fully done; archived credentials are never usable in between, and no
credential write can land in the half-restored window. The session-level lock
is released automatically when its connection closes, including on a crash.

On non-PostgreSQL backends (unit tests) both helpers are no-ops.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

import psycopg
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.config import settings

# One fixed signed-int64 key shared by the restore lock and every credential
# write lock; the two sides must collide on the same key to exclude each
# other.
RESTORE_LOCK_KEY = 72727272901138

# SystemSetting key holding the current restore epoch. Every successful
# restore bumps it, so a request authenticated against the pre-restore
# database (whose numeric account ids may now belong to DIFFERENT users) is
# refused at the credential write lock instead of mutating the wrong account.
RESTORE_EPOCH_KEY = "restore_epoch"


def read_restore_epoch(db) -> str | None:
    """Current restore epoch, or None when never restored / not PostgreSQL."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return None
    from app.models import SystemSetting

    return db.scalar(select(SystemSetting.value).where(SystemSetting.key == RESTORE_EPOCH_KEY))


def database_is_postgres() -> bool:
    return make_url(settings.database_url).get_backend_name() == "postgresql"


# Sentinel distinguishing "pre-authentication site, no epoch check" from an
# authenticated request whose database had no epoch row yet (None). None is a
# REAL epoch: after the first restore it no longer matches, so the write is
# refused instead of mutating by a stale numeric id.
_NO_EPOCH_CHECK = object()


def _acquire_credential_write_lock(db, *, expected_epoch=_NO_EPOCH_CHECK) -> None:
    """Block this transaction until no restore is in progress.

    Takes a transaction-level advisory lock: it waits while a restore holds
    the session-level lock, then holds the xact-level lock until this
    transaction ends, which makes a newly starting restore wait for this
    write to commit or roll back first.

    When expected_epoch is given (authenticated requests carry the epoch
    observed at authentication time on request.state.restore_epoch), a
    mismatch means a restore finalized between authentication and this
    write, so fail closed with 409 instead of mutating by a stale identity.
    Pre-authentication sites (login, recovery, reauth throttle counters)
    omit expected_epoch: they re-read the account by username inside the
    locked transaction, which is safe because usernames are carried over
    unchanged. Authenticated sites always pass request.state.restore_epoch,
    including None (database never restored): after the first restore that
    None mismatches and the write is refused.
    """
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RESTORE_LOCK_KEY})
    _refuse_stale_epoch(db, expected_epoch)


def _refuse_stale_epoch(db, expected_epoch) -> None:
    """Fail closed with 409 when a restore finalized under the identity this write was authenticated with."""
    if expected_epoch is not _NO_EPOCH_CHECK and read_restore_epoch(db) != expected_epoch:
        raise HTTPException(
            status_code=409,
            detail="اكتمل استرجاع نسخة احتياطية أثناء تنفيذ الطلب، راجع البيانات وأعد المحاولة.",
        )


# The request the current call is serving declared the exclusive gate on its route, or it did not.
#
# One name takes the exclusive credential gate (take_exclusive_credential_gate), so the declaration can be checked where
# the lock is actually taken instead of being inferred from a scan of function names (10 Dec 2026: rename the
# acquisition, do not rename the read guard). An undeclared write route is not a style problem: the middleware already
# holds the shared gate on another connection, so the request waits on itself and answers a busy error after the
# three-second lock timeout on every retry. Failing here names the route instead.
_REQUEST_DECLARATION: ContextVar[bool | None] = ContextVar("restore_gate_request_declared", default=None)
# The gate is re-entrant inside one transaction: the leave confirmation reaches it through five helpers and the
# shift-evidence review through seven, and each nested call used to ask for a lock the same transaction already held
# (10 Dec 2026). The record lives on the session and names the TRANSACTION that took it, so it cannot outlive the
# lock: a commit or rollback starts a new transaction and the next call takes the gate again. A plain flag that only the
# middleware cleared was the bug - outside an HTTP request nothing cleared it, so every later call in that context
# skipped the exclusive gate silently (10 Dec 2026).
_GATE_TRANSACTION_KEY = "exclusive_credential_gate_transaction"


def request_writes(request) -> bool:
    """Whether the request being served writes, from its own method and nothing a handler writes by hand.

    The leave routes passed `writing=True` as a keyword, so a POST route could quietly be switched to a read and no test
    noticed (Instinct, 10 Dec 2026). The flag now comes from the request: POST, PUT, PATCH and DELETE write; GET, HEAD and
    OPTIONS read; any other method is refused by name instead of guessed.
    """
    method = str(getattr(request, "method", "")).upper()
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        return True
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    raise ValueError(f"A request with method {method!r} is neither a read nor a write the gate knows.")


def set_request_gate_declaration(declared: bool):
    """Mark the request being served as declared (True) or not (False); returns the token to reset."""
    return _REQUEST_DECLARATION.set(declared)


def reset_request_gate_declaration(token) -> None:
    _REQUEST_DECLARATION.reset(token)


def take_exclusive_credential_gate(db, *, expected_epoch=_NO_EPOCH_CHECK) -> None:
    """THE exclusive credential/restore gate. Every write path calls this one, and only write paths call it.

    A route that reaches this must declare takes_exclusive_credential_gate, or the middleware's shared lock and this
    exclusive request collide inside the same request. Outside an HTTP request (a script, a migration, a background
    job) there is no request to declare it, and the gate is taken as before.
    """
    transaction = db.get_transaction() if hasattr(db, "get_transaction") else None
    if transaction is not None and db.info.get(_GATE_TRANSACTION_KEY) is transaction:
        # Re-entrant: this transaction already holds the exclusive gate, so a nested call must not queue behind itself.
        # Keyed on the transaction, so the record dies with the lock it describes. The lock is already held, but the
        # epoch is a separate question: a nested call that carries an expected epoch still has to match it, or a stale
        # identity passes on the strength of an earlier call that carried a different one (the department workbook
        # store's epoch refusal went silent this way, found by CI on 615f2ab8, 10 Dec 2026).
        if expected_epoch is not _NO_EPOCH_CHECK and db.get_bind().dialect.name == "postgresql":
            _refuse_stale_epoch(db, expected_epoch)
        return
    declared = _REQUEST_DECLARATION.get()
    if declared is False:
        raise RuntimeError(
            "This route takes the exclusive credential gate without declaring takes_exclusive_credential_gate on its "
            "handler, so it would wait on the restore gate it already holds. Declare it on the route.")
    _acquire_credential_write_lock(db, expected_epoch=expected_epoch)
    if transaction is not None:
        db.info[_GATE_TRANSACTION_KEY] = transaction


# Compatibility name for callers outside an HTTP request (scripts, migrations, tests that take the gate directly): it
# is the same checked acquisition, so there is still exactly one place that takes the exclusive gate.
acquire_credential_write_lock = take_exclusive_credential_gate


def take_shared_credential_gate(db, *, expected_epoch=_NO_EPOCH_CHECK) -> None:
    """The shared half of the same gate, for a READ that reaches a source a write path also reads.

    A read may not take the exclusive gate: the middleware already holds the shared one for this request on another
    connection, so the exclusive request waits on itself and answers 500. That was the fourth layer of one chain on
    10 Dec 2026 - `read_workbook_source` called the exclusive gate unconditionally while the three projections above it
    already followed the caller, and every `/forms/clearance` request in every language answered 500.

    When this transaction already holds the exclusive gate the shared lock is not taken again: the exclusive lock
    covers it, and asking for a second mode on the same key would queue behind a lock this transaction owns. That is
    how the write paths that lock first and read the source later keep exactly the lock they had before.
    """
    transaction = db.get_transaction() if hasattr(db, "get_transaction") else None
    if transaction is not None and db.info.get(_GATE_TRANSACTION_KEY) is transaction:
        _refuse_stale_epoch(db, expected_epoch)
        return
    acquire_authenticated_read_lock(db)
    _refuse_stale_epoch(db, expected_epoch)


def acquire_authenticated_read_lock(db) -> None:
    """Shared gate for authentication/authorization reads (get_current_admin).

    Concurrent requests share the lock, so normal traffic is NOT serialized;
    a restore's exclusive session-level lock makes every authenticated read
    refuse promptly while finalization (or rollback) owns or awaits the gate, so a stale cookie can
    never resolve identity, role or session rows from the half-restored
    window. The caller must end the transaction right after authentication
    (get_current_admin commits) so the shared lock is not held for the whole
    request — that would deadlock the restore route against its own
    authentication.
    """
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    # A request may already own the middleware shared gate on another
    # connection. Never queue a second holder behind an exclusive restore
    # waiter: refuse promptly so the first holder can release its lock.
    acquired = db.scalar(text("SELECT pg_try_advisory_xact_lock_shared(:key)"), {"key": RESTORE_LOCK_KEY})
    if not acquired:
        raise HTTPException(status_code=503,
            detail="النظام مشغول مؤقتًا، أعد المحاولة بعد قليل.",
            headers={"Retry-After": "5"})


def open_direct_connection(*, autocommit: bool = True):
    """A dedicated psycopg connection to the application database."""
    import psycopg

    url = make_url(settings.database_url)
    connection_string = url.render_as_string(hide_password=False)
    connection_string = connection_string.replace("postgresql+psycopg://", "postgresql://", 1)
    return psycopg.connect(connection_string, autocommit=autocommit)


# --- HTTP request gate (closes the auth-before/body-after window) -----------
#
# get_current_admin's shared lock ends when authentication commits, so a
# request admitted just before a restore could still run its page-body queries
# against the half-restored database (confirmed by independent review on
# ee74e6e). This gate holds a SHARED transaction-level advisory lock on
# RESTORE_LOCK_KEY from request start until the response finishes, on a
# dedicated connection:
# - requests admitted before a restore hold the shared lock, so the restore's
#   exclusive session lock waits for them to finish on pre-restore data;
# - requests starting mid-restore block until finalization, then see the
#   finalized state (a stale cookie simply 401s after);
# - readers never serialize each other (shared locks are compatible).
#
# Exemptions are exactly the routes whose own transaction takes the EXCLUSIVE
# credential write lock (a middleware-held shared lock on the same key would
# deadlock their upgrade) and pure static/language-switch paths. Static assets and the language switch are pure reads with no database work, so they never open the gate.
# /health is liveness only and must answer when the database is down.
STATIC_EXEMPT_PREFIXES = ("/static", "/language")


# The route declares it, the gate reads the declaration.
#
# A hand-kept list of paths is the same defect as a guard that matches by name: every new write route has to be
# remembered here, and a forgotten one waits on its own exclusive credential upgrade and answers a busy error after the
# three-second lock timeout - on every retry (the cash-out cancellation, 10 Dec 2026). A route whose transaction takes
# the exclusive credential/restore gate now says so on itself, and the middleware reads the flag from the matched route
# instead of matching URLs (10 Dec 2026).
EXCLUSIVE_GATE_ATTR = "takes_exclusive_credential_gate"


def takes_exclusive_credential_gate(function):
    """Mark a route whose own transaction takes the EXCLUSIVE credential/restore gate."""
    setattr(function, EXCLUSIVE_GATE_ATTR, True)
    return function


def _matched_endpoint(route, scope, depth: int = 0):
    """The endpoint the request matches, or None.

    A router included with include_router is wrapped in fastapi.routing._IncludedRouter, whose matches() reports the
    match but drops the child scope, so the endpoint has to be asked of the router it wraps. Without that, every route
    that lives in its own module (the cash-out routes, the payroll routes) would look undeclared and would wait on its
    own exclusive upgrade - the very deadlock the declaration exists to prevent.
    """
    from starlette.routing import Match

    matches = getattr(route, "matches", None)
    if matches is None:
        return None
    match, child = matches(scope)
    if match is not Match.FULL:
        return None
    endpoint = (child or {}).get("endpoint")
    if endpoint is not None:
        return endpoint
    original = getattr(route, "original_router", None)
    if original is None or depth >= 4:
        return None
    for inner in getattr(original, "routes", ()) or ():
        endpoint = _matched_endpoint(inner, scope, depth + 1)
        if endpoint is not None:
            return endpoint
    return None


# Names and shapes that mean a handler's transaction takes the exclusive gate. `writing=True` is how the leave
# readers switch from the shared gate to the exclusive one, and it was the route the declaration scan missed: the
# review form posted to a route that reached the gate through it and answered 500 (10 Dec 2026).
_GATE_REACH_MARKERS = (
    "take_exclusive_credential_gate",
    "credential_write_guard",
    "leave_write_guard",
    "hr_write_guard",
    "schedule_write_guard",
    "writing=True",
)


def _walk_routes(routes, depth: int = 0):
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None and depth < 4:
            yield from _walk_routes(getattr(original, "routes", ()) or (), depth + 1)
        else:
            yield route


def _endpoint_reaches_gate(endpoint, depth: int = 2) -> bool:
    """True when this handler's own code, or a helper defined beside it, reaches the exclusive credential gate."""
    import ast
    import inspect
    import textwrap

    try:
        source = inspect.getsource(endpoint)
    except (OSError, TypeError):
        return False
    if any(marker in source for marker in _GATE_REACH_MARKERS):
        return True
    if depth <= 0:
        return False
    module = inspect.getmodule(endpoint)
    if module is None:
        return False
    # Resolve each name in the handler's own module globals, so a helper defined beside the handler is followed to its
    # real body. Two levels deep and same-module only: following imported helpers and going deeper flagged a GET page
    # that shares a helper with a write path (10 Dec 2026), and a guard that blocks startup on a false positive is its
    # own outage. The deeper walk is the CI analyzer's job; this one refuses what it can prove.
    names = {n.id for n in ast.walk(ast.parse(textwrap.dedent(source))) if isinstance(n, ast.Name)}
    for name in names:
        helper = getattr(module, name, None)
        if callable(helper) and getattr(helper, "__module__", None) == module.__name__ \
                and helper is not endpoint and _endpoint_reaches_gate(helper, depth - 1):
            return True
    return False


def assert_gate_routes_declared(application) -> None:
    """Refuse to start when a route reaches the exclusive credential gate without declaring it.

    A request-time refusal is a production defect - the user sees a 500 - while the same finding at startup is a build
    defect, caught before anyone uses the screen (10 Dec 2026). The scan reads each handler's own source and the
    helpers defined beside it, which is what caught nothing until `writing=True` was named: the route reached the gate
    through a keyword, not through a guard it called by name.
    """
    problems = []
    for route in _walk_routes(getattr(application, "router", application).routes):
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None or getattr(endpoint, EXCLUSIVE_GATE_ATTR, False):
            continue
        if _endpoint_reaches_gate(endpoint):
            methods = ",".join(sorted(getattr(route, "methods", ()) or ()))
            problems.append(f"{methods} {getattr(route, 'path', '?')} -> {getattr(endpoint, '__name__', '?')}")
    if problems:
        raise RuntimeError(
            "These routes reach the exclusive credential gate without declaring takes_exclusive_credential_gate, so "
            "they would answer 500 instead of waiting on their own lock: " + "; ".join(sorted(problems)))


def route_takes_exclusive_gate(router, scope) -> bool:
    """True when the route this request matches declared the exclusive credential gate."""
    for route in getattr(router, "routes", ()) or ():
        endpoint = _matched_endpoint(route, scope)
        if endpoint is not None:
            return bool(getattr(endpoint, EXCLUSIVE_GATE_ATTR, False))
    return False


def route_declares_exclusive_gate(method: str, path: str) -> bool:
    """True when the route serving this method and path declares the exclusive credential gate.

    For pins and tests: the middleware decides per request, this answers the same question for a path.
    """
    from app.main import app as application

    return route_takes_exclusive_gate(application.router, {
        "type": "http", "method": method, "path": path, "headers": [], "query_string": b"",
        "root_path": "", "scheme": "http", "server": ("testserver", 80),
    })


def restore_gate_exempt(method: str, path: str) -> bool:
    """True only for paths that never open the gate at all.

    Exemption for a route that takes the exclusive credential/restore gate is NOT decided here: the route declares it
    with takes_exclusive_credential_gate and the middleware reads the declaration (route_takes_exclusive_gate). A
    hand-kept path list was the defect: a new write route had to be remembered here, and a forgotten one waited on its
    own exclusive upgrade and answered a busy error after the three-second lock timeout on every retry (the cash-out
    cancellation, 10 Dec 2026).
    """
    if method in ("GET", "HEAD") and path == "/health":
        return True
    return any(path.startswith(prefix) for prefix in STATIC_EXEMPT_PREFIXES)


# Bounded, cancellable gate admission (peer finding on bc74a88): every gated
# request holds a DEDICATED connection, so a long restore must not be able to
# park unbounded connections/locks on the database. At most
# GATE_MAX_WAITERS gate connections exist per worker process; while waiting
# (for a slot or for the lock) the middleware polls for client disconnect
# and aborts within GATE_ACQUIRE_TIMEOUT seconds with a plain 503, closing
# the connection immediately. Try-lock polling replaces the blocking call so
# a cancelled waiter never lingers until the restore finishes.
GATE_MAX_WAITERS = 16
GATE_ACQUIRE_TIMEOUT = 30.0
GATE_POLL_INTERVAL = 0.15

_gate_active = 0


async def _poll_disconnect(receive, buffered: list, interval: float) -> bool:
    """True when the client went away; other messages are buffered for replay."""
    import asyncio

    try:
        message = await asyncio.wait_for(receive(), timeout=interval)
    except asyncio.TimeoutError:
        return False
    if message["type"] == "http.disconnect":
        return True
    buffered.append(message)
    return False


async def _send_database_down(scope, send) -> None:
    from starlette.requests import Request

    from app.database_down import database_down_response

    request = Request(scope)
    cookies = request.cookies.get("my_hr_language", "ar")
    request.state.language = cookies if cookies in {"ar", "en", "zh"} else "ar"
    response = database_down_response(request)
    await response(scope, lambda: None, send)


async def _send_gate_unavailable(send) -> None:
    body = "استرجاع نسخة احتياطية جارٍ، أعد المحاولة بعد قليل.".encode("utf-8")
    await send({"type": "http.response.start", "status": 503, "headers": [
        (b"content-type", b"text/plain; charset=utf-8"), (b"retry-after", b"5"),
        (b"content-length", str(len(body)).encode()),
    ]})
    await send({"type": "http.response.body", "body": body})


class RestoreReadGateMiddleware:
    """Pure ASGI middleware holding the shared restore gate per request."""

    def __init__(self, app, router=None):
        self.app = app
        self.router = router
        self._declared: dict = {}

    def _declared_exclusive(self, scope) -> bool:
        """The matched route's own declaration, cached per path shape (bounded: the cache is dropped when it grows)."""
        key = (scope.get("method", "GET"), scope.get("path", ""))
        known = self._declared.get(key)
        if known is None:
            if self.router is None:
                return False
            known = route_takes_exclusive_gate(self.router, scope)
            if len(self._declared) > 512:
                self._declared.clear()
            self._declared[key] = known
        return known

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not database_is_postgres():
            await self.app(scope, receive, send)
            return
        declared = self._declared_exclusive(scope)
        if declared:
            # Publish the declaration so take_exclusive_credential_gate can refuse an undeclared write route instead of
            # letting it wait on the shared gate this request already holds.
            token = set_request_gate_declaration(True)
            try:
                await self.app(scope, receive, send)
            finally:
                reset_request_gate_declaration(token)
            return
        if restore_gate_exempt(scope.get("method", "GET"), scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        import time

        from starlette.concurrency import run_in_threadpool

        global _gate_active
        buffered: list = []
        deadline = time.monotonic() + GATE_ACQUIRE_TIMEOUT

        # Phase 1: wait for a bounded gate slot (no connection held yet).
        # A disconnect must STILL send a response: the language/security
        # BaseHTTPMiddleware layers outside this gate raise an unhandled
        # NoResponseReturned when the inner app returns silently (peer
        # finding on 4a7d778). Sending to the dead client is harmless — the
        # middleware wrappers swallow it — and the resources are released.
        while _gate_active >= GATE_MAX_WAITERS:
            if time.monotonic() >= deadline:
                await _send_gate_unavailable(send)
                return
            if await _poll_disconnect(receive, buffered, GATE_POLL_INTERVAL):
                await _send_gate_unavailable(send)
                return
        _gate_active += 1
        connection = None
        try:
            # Opened inside the try: a failed connect must still release the gate slot (fail closed, error propagates).
            try:
                connection = open_direct_connection(autocommit=False)
            except psycopg.OperationalError:
                # The database service is not running: say so in a readable page instead of a bare 500.
                await _send_database_down(scope, send)
                return
            # Phase 2: cancellable try-lock loop on the shared gate.
            while True:
                def _try_lock():
                    cursor = connection.execute(
                        "SELECT pg_try_advisory_xact_lock_shared(%s)", (RESTORE_LOCK_KEY,))
                    return cursor.fetchone()[0]

                if await run_in_threadpool(_try_lock):
                    break
                if time.monotonic() >= deadline:
                    await _send_gate_unavailable(send)
                    return
                if await _poll_disconnect(receive, buffered, GATE_POLL_INTERVAL):
                    await _send_gate_unavailable(send)
                    return

            async def replay_receive():
                if buffered:
                    return buffered.pop(0)
                return await receive()

            token = set_request_gate_declaration(False)
            try:
                await self.app(scope, replay_receive, send)
            finally:
                reset_request_gate_declaration(token)
        finally:
            def _release():
                try:
                    connection.rollback()
                finally:
                    connection.close()

            try:
                if connection is not None:
                    await run_in_threadpool(_release)
            finally:
                _gate_active -= 1


@contextmanager
def hold_restore_lock():
    """Hold the session-level restore lock for the whole restore window.

    Yields the dedicated connection so the schema swap can run its
    pg_terminate_backend through it: the termination query already excludes
    the backend it executes on, which keeps this connection (and the lock it
    holds) alive while every other backend is dropped. A blocking lock is
    used on purpose: short credential transactions holding the xact-level
    lock drain first, and a second restore queues behind this one instead of
    racing the schema swap.
    """
    if not database_is_postgres():
        yield None
        return
    connection = open_direct_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", (RESTORE_LOCK_KEY,))
        yield connection
    finally:
        connection.close()
