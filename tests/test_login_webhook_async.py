"""The login webhook alert is delivered in the background (technical default, not an owner decision):
login never waits for it, content is unchanged, failures never raise, the queue is bounded."""
import json
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.alert_isolation import no_alert_retries  # noqa: F401
from app import login_security as ls
from app import main
from app.login_security import (
    FAILED_ATTEMPTS_LIMIT,
    send_login_alert_async,
    wait_for_webhook_alerts,
)
from tests.test_telegram_login_alerts_pg import PASSWORD, WRONG, _csrf, pg_alerts  # noqa: F401

URL = "https://alerts.example.test/hook"
ROOT = Path(__file__).resolve().parents[1]


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def hook(monkeypatch):
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", URL, raising=False)
    sent, gate = [], threading.Event()
    gate.set()

    def fake(request, timeout=None):
        assert gate.wait(20)
        sent.append(json.loads(request.data.decode("utf-8")))
        return _Resp()

    monkeypatch.setattr(ls.urllib.request, "urlopen", fake)
    assert wait_for_webhook_alerts(10)
    return sent, gate


def test_async_returns_at_once_and_content_is_unchanged(hook):
    sent, gate = hook
    gate.clear()
    t0 = time.monotonic()
    assert send_login_alert_async("login_repeated_failures", "u1", failed_attempts=3) is True
    assert time.monotonic() - t0 < 1
    assert sent == []
    gate.set()
    assert wait_for_webhook_alerts(10)
    assert len(sent) == 1
    p = sent[0]
    assert (p["event"], p["username"], p["failed_attempts"]) == ("login_repeated_failures", "u1", 3)
    assert "locked_minutes" not in p   # nothing is locked any more, so the payload must not say so
    assert p["app"] == ls.settings.app_name and "at" in p


def test_no_url_queues_nothing(monkeypatch):
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", "", raising=False)
    assert send_login_alert_async("login_success", "u1") is False


def test_outage_never_raises_and_later_alerts_still_go(hook, monkeypatch):
    sent, gate = hook
    good = ls.urllib.request.urlopen
    monkeypatch.setattr(ls.urllib.request, "urlopen", lambda r, timeout=None: (_ for _ in ()).throw(OSError("down")))
    assert send_login_alert_async("login_success", "u1") is True
    assert wait_for_webhook_alerts(10) and sent == []
    monkeypatch.setattr(ls.urllib.request, "urlopen", good)
    assert send_login_alert_async("login_success", "u2") is True
    assert wait_for_webhook_alerts(10) and [p["username"] for p in sent] == ["u2"]


def test_full_queue_drops_newest_without_raising(hook):
    sent, gate = hook
    gate.clear()
    results = [send_login_alert_async("login_success", f"u{i}") for i in range(ls._WEBHOOK_QUEUE_LIMIT + 10)]
    assert results.count(True) >= ls._WEBHOOK_QUEUE_LIMIT and results[-1] is False
    gate.set()
    assert wait_for_webhook_alerts(20) and len(sent) == results.count(True)


def test_login_route_does_not_wait_for_a_slow_webhook(pg_alerts, hook, monkeypatch):  # noqa: F811
    sent, gate = hook
    monkeypatch.setattr(main, "send_login_alert", send_login_alert_async)
    gate.clear()
    with TestClient(main.app) as client:
        t0 = time.monotonic()
        r = client.post("/login", data={"username": "tg-admin", "password": PASSWORD,
                                        "csrf_token": _csrf(client)}, follow_redirects=False)
        elapsed = time.monotonic() - t0
    assert r.status_code in (302, 303) and elapsed < 5 and not [p for p in sent if "event" in p]
    gate.set()
    assert wait_for_webhook_alerts(10)
    hooks = [p for p in sent if "event" in p]  # Telegram posts share urllib's urlopen; keep webhook ones
    assert [(p["event"], p["username"]) for p in hooks] == [("login_success", "tg-admin")]


def test_lockout_webhook_goes_out_once_per_real_account(pg_alerts, hook, monkeypatch):  # noqa: F811
    sent, _ = hook
    monkeypatch.setattr(main, "send_login_alert", send_login_alert_async)
    with TestClient(main.app) as client:
        for name in ("tg-admin",) * FAILED_ATTEMPTS_LIMIT + ("ghost",) * (FAILED_ATTEMPTS_LIMIT + 1):
            client.post("/login", data={"username": name, "password": WRONG,
                                        "csrf_token": _csrf(client)}, follow_redirects=False)
    assert wait_for_webhook_alerts(10)
    hooks = [p for p in sent if "event" in p]
    assert [(p["event"], p["username"]) for p in hooks] == [("login_repeated_failures", "tg-admin")]


def _run(script, timeout):
    t0 = time.monotonic()
    subprocess.run([sys.executable, "-c", textwrap.dedent(script)], check=True, timeout=timeout, cwd=ROOT)
    return time.monotonic() - t0


def test_exit_drains_a_just_queued_alert(tmp_path):
    out = tmp_path / "got.txt"
    _run(f"""
        import time
        from app import login_security as ls
        class R:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        def slow(request, timeout=None):
            time.sleep(0.5)
            open({str(out)!r}, "w").write(request.data.decode())
            return R()
        ls.urllib.request.urlopen = slow
        ls.settings.login_alert_webhook_url = "https://alerts.example.test/hook"
        ls.send_login_alert_async("login_repeated_failures", "exit-user", failed_attempts=3)
    """, 30)
    assert json.loads(out.read_text())["username"] == "exit-user"


def test_exit_drain_is_bounded_when_the_endpoint_hangs():
    elapsed = _run("""
        import time
        from app import login_security as ls
        ls.urllib.request.urlopen = lambda r, timeout=None: time.sleep(30)
        ls.settings.login_alert_webhook_url = "https://alerts.example.test/hook"
        ls.send_login_alert_async("login_success", "x")
    """, 25)
    assert elapsed < 12


def test_main_wires_the_async_sender_for_both_alert_calls():
    source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert "send_login_alert_async as send_login_alert" in source
    assert source.count("send_login_alert(") == 2  # lockout and success
