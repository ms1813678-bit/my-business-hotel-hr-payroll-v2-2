"""Retry of login alerts (Telegram and webhook). Mo chose "5 within five minutes" (29 Nov 2026 01:56:28 EET); the
reading used is 5 tries in total. Retry only failures that can fix themselves (network error, timeout, HTTP 429/5xx), bounded lists,
new alerts before due retries, retries lost at exit. Delays are shortened here; nothing sleeps for minutes."""
import io
import json
import logging
import subprocess
import sys
import textwrap
import threading
import time
import urllib.error
from pathlib import Path

import pytest

from app import alert_delivery
from app import login_security as ls
from app import telegram_alerts as tg
from tests.test_login_webhook_async import URL, _Resp

ROOT = Path(__file__).resolve().parents[1]
TOKEN, CHAT = "123:RETRY-TEST-TOKEN", "777"


class _Ok(_Resp):
    def read(self):
        return b'{"ok": true, "result": {}}'


def _http(code):
    return urllib.error.HTTPError(URL, code, "x", {}, io.BytesIO(b"{}"))


def _alert_id(request):
    body = json.loads(request.data)
    return body.get("username") or body.get("text")


class Net:
    """Fake network shared by both transports; `plan(alert_id, attempt_no)` returns None (ok) or an exception."""

    def __init__(self, monkeypatch):
        self.calls, self.plan, self.gate = [], (lambda a, n: None), None
        monkeypatch.setattr(ls.settings, "login_alert_webhook_url", URL, raising=False)
        monkeypatch.setattr(alert_delivery, "RETRY_DELAYS", (0.03, 0.03, 0.03, 0.03))
        monkeypatch.setattr(ls.urllib.request, "urlopen", self.urlopen)

    def urlopen(self, request, timeout=None):
        aid = _alert_id(request)
        attempt = 1 + sum(1 for c in self.calls if c[0] == aid)
        self.calls.append((aid, attempt, json.loads(request.data)))
        if self.gate is not None and aid == "BLOCK":
            assert self.gate.wait(20)
        outcome = self.plan(aid, attempt)
        if outcome is not None:
            raise outcome
        return _Ok()

    def tries(self, aid):
        return [c for c in self.calls if c[0] == aid]


@pytest.fixture(params=["webhook", "telegram"])
def kind(request):
    return request.param


@pytest.fixture
def net(monkeypatch):
    n = Net(monkeypatch)
    yield n
    tg._outbox.reset()
    ls._webhook_outbox.reset()


def send(kind, aid):
    if kind == "webhook":
        return ls.send_login_alert_async("login_success", aid)
    tg._outbox.put_nowait((TOKEN, CHAT, aid))
    return True


def settle(kind, seconds=3.0):
    """Wait until the first tries are done and no retry is waiting."""
    box = ls._webhook_outbox if kind == "webhook" else tg._outbox
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if box.wait_idle(0.05) and box.pending_retries() == 0 and box.unfinished_tasks == 0:
            time.sleep(0.05)
            if box.pending_retries() == 0 and box.unfinished_tasks == 0:
                return True
    return False


def test_two_failures_then_success_delivers_on_the_third_try(kind, net):
    net.plan = lambda a, n: OSError("down") if n < 3 else None
    send(kind, "A")
    assert settle(kind)
    assert [c[1] for c in net.tries("A")] == [1, 2, 3]


def test_five_failures_are_dropped_after_exactly_five_tries(kind, net, caplog):
    caplog.set_level(logging.DEBUG)
    net.plan = lambda a, n: OSError("down for " + URL + TOKEN)
    send(kind, "A")
    assert settle(kind)
    assert len(net.tries("A")) == 5
    assert (tg._outbox if kind == "telegram" else ls._webhook_outbox).pending_retries() == 0
    log = caplog.text
    assert "dropped after 5 tries" in log
    assert TOKEN not in log and URL not in log and "RETRY-TEST" not in log


@pytest.mark.parametrize("code,retried", [(400, False), (401, False), (403, False), (404, False),
                                           (429, True), (500, True), (502, True), (503, True)])
def test_only_failures_that_can_fix_themselves_are_retried(kind, net, code, retried):
    net.plan = lambda a, n: _http(code)
    send(kind, "A")
    assert settle(kind)
    assert len(net.tries("A")) == (5 if retried else 1)


def test_a_timeout_is_retried_and_a_garbage_exception_is_not(kind, net):
    net.plan = lambda a, n: TimeoutError("slow") if a == "T" else ValueError("odd")
    send(kind, "T")
    send(kind, "G")
    assert settle(kind)
    assert len(net.tries("T")) == 5 and len(net.tries("G")) == 1


def test_the_retried_alert_keeps_its_text_and_event_time(kind, net):
    net.plan = lambda a, n: OSError("down") if n < 3 else None
    send(kind, "A")
    assert settle(kind)
    payloads = [c[2] for c in net.tries("A")]
    assert payloads[0] == payloads[1] == payloads[2]  # same text; webhook payload carries the event time


def test_a_new_alert_goes_before_a_due_retry(net):
    net.plan = lambda a, n: OSError("down") if (a == "A" and n == 1) else None
    net.gate = threading.Event()
    monkey_delay = (0.3,)
    alert_delivery.RETRY_DELAYS = monkey_delay
    try:
        ls.send_login_alert_async("login_success", "A")  # fails once, retry due in 0.3 s
        end = time.monotonic() + 5
        while not net.tries("A") and time.monotonic() < end:
            time.sleep(0.01)
        ls.send_login_alert_async("login_success", "BLOCK")  # worker is now stuck inside this try
        end = time.monotonic() + 5
        while not net.tries("BLOCK") and time.monotonic() < end:
            time.sleep(0.01)
        time.sleep(0.45)  # A's retry is due now
        ls.send_login_alert_async("login_success", "C")  # a NEW alert queued after the retry became due
        net.gate.set()
        assert settle("webhook")
    finally:
        alert_delivery.RETRY_DELAYS = (0.03, 0.03, 0.03, 0.03)
    order = [(c[0], c[1]) for c in net.calls]
    assert order.index(("C", 1)) < order.index(("A", 2)), order


def test_retry_list_is_bounded_and_overflow_never_raises(net):
    alert_delivery.RETRY_DELAYS = (30.0,)
    net.plan = lambda a, n: OSError("down")
    try:
        for batch in range(3):
            for i in range(40):
                assert ls.send_login_alert_async("login_success", f"b{batch}-{i}") in (True, False)
            assert ls._webhook_outbox.wait_idle(10)
        assert ls._webhook_outbox.pending_retries() == alert_delivery.QUEUE_LIMIT
    finally:
        alert_delivery.RETRY_DELAYS = (0.03, 0.03, 0.03, 0.03)


def test_wait_for_alerts_does_not_wait_for_pending_retries(kind, net):
    alert_delivery.RETRY_DELAYS = (30.0,)
    net.plan = lambda a, n: OSError("down")
    send(kind, "A")
    t0 = time.monotonic()
    wait = tg.wait_for_alerts if kind == "telegram" else ls.wait_for_webhook_alerts
    assert wait(10) is True and time.monotonic() - t0 < 3
    alert_delivery.RETRY_DELAYS = (0.03, 0.03, 0.03, 0.03)


def test_exit_is_not_held_by_a_waiting_retry():
    t0 = time.monotonic()
    subprocess.run([sys.executable, "-c", textwrap.dedent("""
        from app import alert_delivery, login_security as ls
        def refuse(r, timeout=None):
            raise OSError("down")
        ls.urllib.request.urlopen = refuse
        ls.settings.login_alert_webhook_url = "https://alerts.example.test/hook"
        alert_delivery.RETRY_DELAYS = (60.0,)
        ls.send_login_alert_async("login_success", "x")
    """)], check=True, timeout=25, cwd=ROOT)
    assert time.monotonic() - t0 < 12


@pytest.mark.parametrize("body,retried", [
    (b'{"ok": false, "error_code": 400, "description": "chat not found"}', False),
    (b'{"ok": false, "error_code": 401}', False),
    (b'{"ok": false, "error_code": 429, "parameters": {"retry_after": 1}}', True),
    (b'{"ok": false, "error_code": 502}', True),
    (b"not json", False),
    (b"[]", False),
])
def test_telegram_answer_bodies_decide_retry(monkeypatch, body, retried):
    monkeypatch.setattr(alert_delivery, "RETRY_DELAYS", (0.03, 0.03, 0.03, 0.03))
    n = []

    class R(_Resp):
        def read(self):
            return body

    monkeypatch.setattr(tg.urllib.request, "urlopen", lambda r, timeout=None: (n.append(1), R())[1])
    tg._outbox.put_nowait((TOKEN, CHAT, "X"))
    end = time.monotonic() + 3
    while time.monotonic() < end and not (tg._outbox.wait_idle(0.05) and tg._outbox.pending_retries() == 0 and len(n) >= 1):
        pass
    time.sleep(0.3)
    assert len(n) == (5 if retried else 1)
    tg._outbox.reset()
