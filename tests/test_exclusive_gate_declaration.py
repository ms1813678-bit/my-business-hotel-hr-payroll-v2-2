"""Pin: a route that takes the exclusive credential/restore gate declares it, and the gate reads the declaration.

The old design kept a hand-written list of exempt paths in restore_lock.py. A new write route had to be remembered in
that list, and a forgotten one held the middleware's SHARED gate while its own transaction asked for the EXCLUSIVE lock
on the same key: the request waited on itself and answered a busy error after the three-second lock timeout, on every
retry (the cash-out cancellation, 10 Dec 2026). The route now says so on itself with takes_exclusive_credential_gate
and the middleware reads the matched route's flag instead of matching URLs.
"""

import ast
import re
from pathlib import Path

from app.restore_lock import (
    EXCLUSIVE_GATE_ATTR,
    reset_request_gate_declaration,
    restore_gate_exempt,
    route_takes_exclusive_gate,
    set_request_gate_declaration,
    take_exclusive_credential_gate,
    takes_exclusive_credential_gate,
)

APP = Path(__file__).resolve().parent.parent / "app"
ROUTE_METHODS = {"get", "post", "put", "patch", "delete"}
# A handler that calls one of these in its own body takes the exclusive credential lock inside the request.
# take_exclusive_credential_gate is the ONE name that takes the exclusive credential/restore gate (Main, 10 Dec 2026:
# name the acquisition, not the read guard). The role guards reach it through write_guards.credential_write_guard.
DIRECT_PRIMITIVES = {
    "take_exclusive_credential_gate",
    "leave_write_guard",
    "hr_write_guard",
    "schedule_write_guard",
}


def _scope(method, path):
    return {"type": "http", "method": method, "path": path, "headers": [], "query_string": b"",
            "root_path": "", "scheme": "http", "server": ("testserver", 80)}


def _routes():
    import app.main as main

    def walk(routes, depth=0):
        for route in routes:
            original = getattr(route, "original_router", None)
            if original is not None and depth < 4:
                yield from walk(getattr(original, "routes", ()) or (), depth + 1)
            else:
                yield route

    return list(walk(main.app.router.routes))


def _handlers():
    """(file, name, lineno, marked, called names) for every route handler in app/."""
    for path in sorted(APP.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            methods = {getattr((d.func if isinstance(d, ast.Call) else d), "attr", None)
                       for d in node.decorator_list} & ROUTE_METHODS
            if not methods:
                continue
            marked = any(getattr((d.func if isinstance(d, ast.Call) else d), "id", None)
                         == "takes_exclusive_credential_gate" for d in node.decorator_list)
            calls = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            calls |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
            yield path.name, node.name, node.lineno, marked, calls


def test_every_handler_that_takes_the_credential_lock_directly_declares_it():
    """A name scan is the weak half of the guard: it misses a route that reaches the gate through a helper.

    Following helper bodies transitively flagged two hundred handlers, because a helper named `page` or `save` in one
    module is not the same function as its namesake in another (tried 10 Dec 2026, reverted). The strong half is the
    request-time refusal below, plus the re-entrancy tests: a route that reaches the gate through any depth of helper
    either declares it or is refused, and a declared route's nested calls are no-ops.
    """
    missing = [f"{f}:{line} {name}" for f, name, line, marked, calls in _handlers()
               if not marked and calls & DIRECT_PRIMITIVES]
    assert not missing, "route takes the exclusive credential lock without declaring it: " + ", ".join(missing)
    missing = [f"{f}:{line} {name}" for f, name, line, marked, calls in _handlers()
               if not marked and calls & DIRECT_PRIMITIVES]
    assert not missing, "route takes the exclusive credential lock without declaring it: " + ", ".join(missing)


def test_a_declaration_is_read_through_an_included_router():
    """The cash-out routes live in their own module and are included with include_router.

    fastapi wraps such a router in _IncludedRouter, whose matches() drops the child scope. Reading only the top-level
    routes would leave every module route looking undeclared, so the cancel screen would wait on its own gate again.
    """
    import app.main as main

    router = main.app.router
    assert route_takes_exclusive_gate(router, _scope("POST", "/leave/cash-out/5/confirm"))
    assert route_takes_exclusive_gate(router, _scope("POST", "/leave/cash-out/5/review"))
    assert route_takes_exclusive_gate(
        router, _scope("POST", "/leave/cash-out/5/receipts/" + "a" * 64 + "/cancel"))
    assert not route_takes_exclusive_gate(router, _scope("GET", "/leave/cash-out/5"))


def test_the_cancel_route_declares_the_gate_it_takes():
    """The cancel route is the one that broke: it takes leave_write_guard through cancel_cash_out."""
    import app.main as main
    from app.leave_cash_out_routes import cash_out_router

    routes = [r for r in cash_out_router(main.templates).routes if r.path.endswith("/cancel")]
    assert len(routes) == 1
    assert getattr(routes[0].endpoint, EXCLUSIVE_GATE_ATTR) is True


def test_no_route_is_exempt_without_declaring_it():
    """Every route either opens the gate or declares that it takes the exclusive one: nothing in between."""
    problems = []
    for route in _routes():
        path = getattr(route, "path", None)
        endpoint = getattr(route, "endpoint", None)
        if not path or endpoint is None:
            continue
        if path.startswith(("/static", "/language")) or path == "/health":
            continue
        declared = bool(getattr(endpoint, EXCLUSIVE_GATE_ATTR, False))
        for method in sorted(getattr(route, "methods", ()) or ()):
            if method in ("HEAD", "OPTIONS"):
                continue
            if declared and restore_gate_exempt(method, re.sub(r"\{[^}]+\}", "7", path)):
                problems.append(f"{method} {path} is declared and also static-exempt")
            if not declared and restore_gate_exempt(method, re.sub(r"\{[^}]+\}", "7", path)):
                problems.append(f"{method} {path} is exempt without a declaration")
    assert not problems, problems


def test_static_paths_and_health_stay_exempt():
    assert restore_gate_exempt("GET", "/health")
    assert restore_gate_exempt("GET", "/static/app.css")
    assert restore_gate_exempt("GET", "/language/ar")
    assert not restore_gate_exempt("GET", "/leave")
    assert not restore_gate_exempt("POST", "/leave/cash-out/5/confirm")
    assert not restore_gate_exempt("POST", "/settings/password")


def test_the_decorator_marks_the_function_it_is_given():
    def handler():
        return None

    assert takes_exclusive_credential_gate(handler) is handler
    assert getattr(handler, EXCLUSIVE_GATE_ATTR) is True


def test_a_route_without_the_mark_is_not_reported_as_declared():
    import app.main as main

    assert not route_takes_exclusive_gate(main.app.router, _scope("GET", "/does-not-exist"))
    assert not route_takes_exclusive_gate(main.app.router, _scope("GET", "/leave"))


def test_the_gate_refuses_an_undeclared_route_inside_a_request():
    """The real completeness check: the acquisition knows whether the request declared it.

    A name-based scan can miss a route that reaches the gate through a helper. This cannot: the call happens inside the
    request, and the middleware published whether the matched route declared the gate. Undeclared means the request
    would wait on the shared lock it already holds, so it fails here with the reason instead of a busy error later.
    """
    import pytest

    token = set_request_gate_declaration(False)
    try:
        with pytest.raises(RuntimeError, match="takes_exclusive_credential_gate"):
            take_exclusive_credential_gate(None)
    finally:
        reset_request_gate_declaration(token)


def test_the_gate_is_taken_normally_outside_a_request(monkeypatch):
    """A script or a migration has no route to declare: the gate is taken as before."""
    import app.restore_lock as lock

    calls = []
    monkeypatch.setattr(lock, "_acquire_credential_write_lock",
                        lambda db, *, expected_epoch=lock._NO_EPOCH_CHECK: calls.append((db, expected_epoch)))
    lock.take_exclusive_credential_gate("db-sentinel")
    assert calls == [("db-sentinel", lock._NO_EPOCH_CHECK)]


def test_the_gate_is_taken_on_a_declared_route(monkeypatch):
    import app.restore_lock as lock

    calls = []
    monkeypatch.setattr(lock, "_acquire_credential_write_lock",
                        lambda db, *, expected_epoch=lock._NO_EPOCH_CHECK: calls.append(db))
    token = set_request_gate_declaration(True)
    try:
        lock.take_exclusive_credential_gate("db-sentinel")
    finally:
        reset_request_gate_declaration(token)
    assert calls == ["db-sentinel"]


class _Session:
    """A session stand-in: the gate records the transaction that took it, so the record dies with the lock."""

    def __init__(self):
        self.info = {}
        self._transaction = object()

    def get_transaction(self):
        return self._transaction

    def commit(self):
        self._transaction = object()


def test_a_second_acquisition_in_the_same_transaction_is_a_no_op(monkeypatch):
    """The gate is re-entrant inside one transaction: the leave confirmation reaches it through five helpers.

    Each nested call used to ask for a lock the same transaction already held, so a route that reached the gate through
    a helper answered 500 (Main, 10 Dec 2026).
    """
    import app.restore_lock as lock

    taken = []
    monkeypatch.setattr(lock, "_acquire_credential_write_lock", lambda db, expected_epoch=None: taken.append(db))
    session = _Session()
    token = lock.set_request_gate_declaration(True)
    try:
        lock.take_exclusive_credential_gate(session)
        lock.take_exclusive_credential_gate(session)
        lock.take_exclusive_credential_gate(session)
    finally:
        lock.reset_request_gate_declaration(token)
    assert len(taken) == 1, "the gate was taken more than once inside one transaction"


def test_a_new_transaction_takes_the_gate_again(monkeypatch):
    """The record is keyed on the transaction, so it cannot outlive the lock it describes."""
    import app.restore_lock as lock

    taken = []
    monkeypatch.setattr(lock, "_acquire_credential_write_lock", lambda db, expected_epoch=None: taken.append(db))
    session = _Session()
    token = lock.set_request_gate_declaration(True)
    try:
        lock.take_exclusive_credential_gate(session)
        session.commit()                      # the lock is released here, so the next call has to take it again
        lock.take_exclusive_credential_gate(session)
    finally:
        lock.reset_request_gate_declaration(token)
    assert len(taken) == 2, "the gate was skipped in a fresh transaction"


def test_a_direct_call_outside_http_does_not_let_the_next_one_skip_the_gate(monkeypatch):
    """A script, a job or a direct call has no middleware to clear anything, and nothing may be cleared.

    The first version of the re-entrancy kept a plain flag that only the middleware reset, so outside HTTP the first
    call left it set and every later call in that context skipped the exclusive gate silently - the restore blocker no
    longer stopped a mutation (Main, 10 Dec 2026). Two direct calls on two sessions must both take the lock.
    """
    import app.restore_lock as lock

    taken = []
    monkeypatch.setattr(lock, "_acquire_credential_write_lock", lambda db, expected_epoch=None: taken.append(db))
    assert lock._REQUEST_DECLARATION.get() is None, "this test has to run outside a request"
    lock.take_exclusive_credential_gate(_Session())
    lock.take_exclusive_credential_gate(_Session())
    assert len(taken) == 2, "a direct call left the gate open for the next one"


def test_an_undeclared_route_is_still_refused_even_with_re_entrancy(monkeypatch):
    """Re-entrancy must not swallow the declaration: the first call in an undeclared request still fails."""
    import pytest

    import app.restore_lock as lock

    monkeypatch.setattr(lock, "_acquire_credential_write_lock", lambda db, expected_epoch=None: None)
    token = lock.set_request_gate_declaration(False)
    try:
        with pytest.raises(RuntimeError, match="without declaring"):
            lock.take_exclusive_credential_gate(_Session())
    finally:
        lock.reset_request_gate_declaration(token)


def test_the_gate_is_taken_again_for_a_parallel_request(monkeypatch):
    """The record lives on the session, not on the thread: a second request takes the lock for real."""
    import threading

    import app.restore_lock as lock

    taken = []
    monkeypatch.setattr(lock, "_acquire_credential_write_lock", lambda db, expected_epoch=None: taken.append(db))
    token = lock.set_request_gate_declaration(True)
    try:
        lock.take_exclusive_credential_gate(_Session())
        assert len(taken) == 1

        def parallel_request():
            inner = lock.set_request_gate_declaration(True)
            try:
                lock.take_exclusive_credential_gate(_Session())
            finally:
                lock.reset_request_gate_declaration(inner)

        worker = threading.Thread(target=parallel_request)
        worker.start()
        worker.join(timeout=10)
        assert not worker.is_alive()
    finally:
        lock.reset_request_gate_declaration(token)
    assert len(taken) == 2, "the parallel request reused the first request's gate instead of waiting for it"


def test_the_five_deep_routes_declare_the_gate():
    """The routes whose transaction reaches the gate through five to seven helpers, checked on the real app table."""
    from app.restore_lock import route_declares_exclusive_gate

    for method, path in (
        ("POST", "/leave/records/7/confirm"),
        ("POST", "/ai/approve"),
        ("POST", "/attendance/shift-evidence/c/7/review"),
        ("POST", "/attendance/shift-evidence/c/7/confirm"),
        ("POST", "/leave/month-review/earning/c/7/confirm"),
    ):
        assert route_declares_exclusive_gate(method, path), f"{method} {path} reaches the gate without declaring it"
