"""A route that reaches the exclusive credential gate without declaring it stops the application from starting.

The request-time refusal is a production defect: the clerk sees a 500. The same finding at startup is a build defect,
and it is what keeps a route like `POST /leave/month-review/earning/{c}/{e}/review` from reaching a user before anyone
notices - it reached the gate through `writing=True`, not through a guard it called by name (Main, 10 Dec 2026).
"""
import pytest
from fastapi import FastAPI

from app.restore_lock import (
    assert_gate_routes_declared,
    route_declares_exclusive_gate,
    take_exclusive_credential_gate,
    takes_exclusive_credential_gate,
)


def _app(declare: bool) -> FastAPI:
    """A tiny app whose handler reaches the gate through a helper defined beside it, the way the leave routes do."""
    application = FastAPI()

    def writer(db, *, writing=False):
        if writing:
            take_exclusive_credential_gate(db)

    def handler():
        writer(object(), writing=True)
        return {"ok": True}

    if declare:
        handler = takes_exclusive_credential_gate(handler)
    application.post("/synthetic/review")(handler)
    return application


def test_an_undeclared_route_stops_the_application_from_starting():
    with pytest.raises(RuntimeError, match="without declaring"):
        assert_gate_routes_declared(_app(declare=False))


def test_the_declared_route_starts():
    assert_gate_routes_declared(_app(declare=True))


def test_the_real_application_passes_its_own_check():
    import app.main as main

    assert_gate_routes_declared(main.app)


def test_the_month_earning_review_route_declares_the_gate():
    """The form on leave_month_earning.html posts here; without the declaration the screen answered 500."""
    assert route_declares_exclusive_gate(
        "POST", "/leave/month-review/earning/c/7/review"), "the review route reaches the gate through writing=True"


def test_every_route_this_scan_can_see_is_declared_and_the_count_is_pinned():
    """The count is pinned so a route that stops being detected also fails here, not only a new undeclared one.

    This scan resolves a handler's own body and the helpers defined beside it, two levels deep: 37 routes. The CI
    analyzer walks further (63 at this head, the same 63 declared), so this pin is the floor, not the whole guard - and
    the deeper walk is not copied here because following imported helpers flagged a GET page that shares a helper with
    a write path (10 Dec 2026).
    """
    import app.main as main
    from app.restore_lock import EXCLUSIVE_GATE_ATTR, _endpoint_reaches_gate, _walk_routes

    reaching, declared = 0, 0
    undeclared = []
    for route in _walk_routes(main.app.router.routes):
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None or not _endpoint_reaches_gate(endpoint):
            continue
        reaching += 1
        if getattr(endpoint, EXCLUSIVE_GATE_ATTR, False):
            declared += 1
        else:
            undeclared.append(f"{','.join(sorted(getattr(route, 'methods', ()) or ()))} {route.path}")
    assert undeclared == [], "routes reach the exclusive gate without declaring it: " + ", ".join(undeclared)
    assert (reaching, declared) == (37, 37), f"the scan now sees {reaching} reaching and {declared} declared"
