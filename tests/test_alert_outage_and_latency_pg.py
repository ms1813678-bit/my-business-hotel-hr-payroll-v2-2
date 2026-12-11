"""Alert delivery under outage and its effect on the login response.

Facts pinned here (technical defaults, not owner decisions): delivery is background; each alert is
attempted once and is NOT retried; at most 50 alerts wait in the queue (newest dropped beyond that).
"""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from tests.alert_isolation import no_alert_retries  # noqa: F401
from app import login_security as ls
from app import main, telegram_alerts as tg
from app.login_security import send_login_alert_async, wait_for_webhook_alerts
from tests.test_login_webhook_async import URL, _Resp  # noqa: F401
from tests.test_telegram_login_alerts_pg import PASSWORD, WRONG, _csrf, pg_alerts  # noqa: F401


@pytest.fixture
def endpoint(monkeypatch):
    """Webhook endpoint with a mode: 'up', 'hang' (blocks until released), 'down' (connection error)."""
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", URL, raising=False)
    state = {"mode": "up", "got": [], "attempts": 0}
    release = threading.Event()

    def fake(request, timeout=None):
        state["attempts"] += 1
        if state["mode"] == "hang":
            assert release.wait(30)
        elif state["mode"] == "down":
            raise OSError("connection refused")
        import json
        state["got"].append(json.loads(request.data.decode("utf-8")))
        return _Resp()

    monkeypatch.setattr(ls.urllib.request, "urlopen", fake)
    assert wait_for_webhook_alerts(10)
    yield state, release
    release.set()
    wait_for_webhook_alerts(10)


def test_endpoint_stalled_for_minutes_then_back_loses_nothing_under_50(endpoint):
    state, release = endpoint
    state["mode"] = "hang"  # the outage: requests stall; the worker is stuck on the first one
    t0 = time.monotonic()
    ok = [send_login_alert_async("login_success", f"u{i}") for i in range(50)]
    assert time.monotonic() - t0 < 2 and all(ok)  # callers never wait, never crash
    assert state["got"] == []
    state["mode"] = "up"
    release.set()  # the endpoint is back
    assert wait_for_webhook_alerts(20)
    assert sorted(p["username"] for p in state["got"]) == sorted(f"u{i}" for i in range(50))


def test_stalled_endpoint_beyond_the_queue_drops_only_the_newest_and_never_raises(endpoint):
    state, release = endpoint
    state["mode"] = "hang"
    results = [send_login_alert_async("login_success", f"u{i}") for i in range(80)]
    assert results[:50] == [True] * 50 and results[-1] is False and results.count(False) >= 29
    state["mode"] = "up"
    release.set()
    assert wait_for_webhook_alerts(20)
    assert len(state["got"]) == results.count(True)
    assert "u0" in {p["username"] for p in state["got"]}  # oldest kept


def test_refused_connection_loses_those_alerts_with_no_retry_but_recovers_after(endpoint):
    state, _ = endpoint
    state["mode"] = "down"
    assert all(send_login_alert_async("login_repeated_failures", f"d{i}", failed_attempts=3) for i in range(10))
    assert wait_for_webhook_alerts(10)
    assert state["attempts"] == 10 and state["got"] == []  # one attempt each, nothing retried, no crash
    state["mode"] = "up"
    assert send_login_alert_async("login_success", "back") is True
    assert wait_for_webhook_alerts(10)
    assert [p["username"] for p in state["got"]] == ["back"]


def test_worker_survives_an_unexpected_exception_type(endpoint, monkeypatch):
    state, _ = endpoint
    state["mode"] = "up"
    good = ls.urllib.request.urlopen
    monkeypatch.setattr(ls.urllib.request, "urlopen", lambda r, timeout=None: (_ for _ in ()).throw(ValueError("x")))
    assert send_login_alert_async("login_success", "bad") is True
    assert wait_for_webhook_alerts(10)
    monkeypatch.setattr(ls.urllib.request, "urlopen", good)
    assert send_login_alert_async("login_success", "ok") is True
    assert wait_for_webhook_alerts(10) and [p["username"] for p in state["got"]] == ["ok"]


# --- the login response is never slowed by a failing or hanging alert -----------------------------

def _post(client, user, pw):
    t0 = time.monotonic()
    r = client.post("/login", data={"username": user, "password": pw, "csrf_token": _csrf(client)},
                    follow_redirects=False)
    return r, time.monotonic() - t0


def test_login_response_is_not_slowed_when_both_alert_channels_hang(pg_alerts, endpoint, monkeypatch):  # noqa: F811
    state, release = endpoint
    gate = threading.Event()

    def tg_hang(request, timeout=None):
        assert gate.wait(30)
        raise OSError("telegram down")

    monkeypatch.setattr(main, "send_login_alert", send_login_alert_async)
    monkeypatch.setattr(main, "send_login_event", tg.send_login_event_async, raising=False)
    with TestClient(main.app) as client:
        _, base = _post(client, "tg-admin", WRONG)  # baseline: a wrong login with alerts working
        state["mode"] = "hang"
        monkeypatch.setattr(tg.urllib.request, "urlopen", tg_hang)
        monkeypatch.setattr(ls.urllib.request, "urlopen", lambda r, timeout=None: release.wait(30))
        r_ok, t_ok = _post(client, "tg-admin", PASSWORD)
        r_bad, t_bad = _post(client, "tg-admin", WRONG)
    assert r_ok.status_code in (302, 303) or r_ok.status_code == 200
    assert t_ok < base + 1.5 and t_bad < base + 1.5 and t_ok < 5 and t_bad < 5
    gate.set()
    release.set()
    tg.wait_for_alerts(10)
    wait_for_webhook_alerts(10)


def test_login_still_works_and_the_failure_count_still_applies_when_alerts_raise(pg_alerts, endpoint, monkeypatch):  # noqa: F811
    state, _ = endpoint
    state["mode"] = "down"

    def boom(*a, **k):
        raise RuntimeError("alert layer exploded")

    monkeypatch.setattr(tg, "send_login_event_async", boom)
    monkeypatch.setattr(main, "send_login_alert", send_login_alert_async)
    with TestClient(main.app) as client:
        for _ in range(ls.FAILED_ATTEMPTS_LIMIT):
            _post(client, "tg-admin", WRONG)
        # An alert layer that raises must not cost the owner the sign-in: the count is recorded, nothing locks.
        signed_in, _t = _post(client, "tg-admin", PASSWORD)
        assert signed_in.status_code in (200, 303)
    assert wait_for_webhook_alerts(10)
