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
    analyzer walks further (63 at this head, the same 63 declared; this scan fell from 37 to 28 when four leave route modules stopped typing `writing=True` and took the flag from the request, so the CI analyzer is now the main guard), so this pin is the floor, not the whole guard - and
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
    assert (reaching, declared) == (28, 28), f"the scan now sees {reaching} reaching and {declared} declared"


def test_the_write_flag_comes_from_the_request_method_not_from_a_keyword():
    """Instinct, 10 Dec 2026: `source(..., writing=True)` was typed by a person, so a POST route could be flipped to a read
    and nothing failed. The flag now comes from the request itself."""
    from types import SimpleNamespace

    from app.restore_lock import request_writes

    for method in ("POST", "put", "PATCH", "DELETE"):
        assert request_writes(SimpleNamespace(method=method)) is True
    for method in ("GET", "head", "OPTIONS"):
        assert request_writes(SimpleNamespace(method=method)) is False
    with pytest.raises(ValueError, match="neither a read nor a write"):
        request_writes(SimpleNamespace(method="TRACE"))


def test_the_leave_route_modules_no_longer_take_a_writing_keyword():
    """The four route modules that typed `writing=True` by hand now pass the request. A source pin: weak by itself, and
    the flip it forbids is also impossible by design because nothing there decides it any more."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "app"
    for name in ("leave_annual_settlement_routes", "leave_carry_grant_routes",
                 "leave_month_earning_routes", "leave_zero_decision_routes"):
        source = (root / f"{name}.py").read_text(encoding="utf-8")
        assert re.search(r"writing\s*=\s*(True|False)", source) is None, name
        assert "request_writes(request)" in source, name
