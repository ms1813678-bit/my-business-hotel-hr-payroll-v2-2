"""Edge inputs of the alert settings: odd tokens and chat ids, webhook URL scheme, and a config change
while an alert is already queued. Synthetic values only."""
import json
import threading

import pytest

from tests.alert_isolation import no_alert_retries  # noqa: F401
from app import login_security as ls
from app import telegram_alerts as tg
from tests.test_login_webhook_async import _Resp
from tests.test_telegram_login_alerts_pg import FAKE_CHAT, FAKE_TOKEN, pg_alerts  # noqa: F401


class _Ok(_Resp):
    def read(self):
        return b'{"ok": true, "result": {"username": "synbot"}}'


@pytest.fixture
def urls(monkeypatch):
    seen = []

    def fake(request, timeout=None):
        seen.append((request.full_url, request.get_method(), request.data))
        return _Ok()

    monkeypatch.setattr(tg.urllib.request, "urlopen", fake)
    return seen


@pytest.mark.parametrize("token", ["1:A/../deleteWebhook", "1:A?x=1#y", "1:A B", "1:A\nB", "1:A%2FB", "1:é"])
def test_a_hostile_token_cannot_change_the_api_path_or_host(urls, token):
    tg._api_call(token, "getMe", {})
    url, method, _ = urls[0]
    assert method == "POST" and url.startswith("https://api.telegram.org/bot")
    assert url.endswith("/getMe") and url.count("/") == 4, url  # scheme://host/bot<token>/method
    assert "?" not in url and "#" not in url and "\n" not in url and " " not in url


def test_token_with_outer_whitespace_is_trimmed_everywhere(urls):
    assert tg.verify_token("  " + FAKE_TOKEN + "\n") == "synbot"
    assert urls[0][0] == f"https://api.telegram.org/bot{FAKE_TOKEN}/getMe"
    assert tg.send_message(f" {FAKE_TOKEN} ", " 42 ", "hi") is True
    assert json.loads(urls[1][2])["chat_id"] == "42"


@pytest.mark.parametrize("token,chat", [("", "1"), ("  ", "1"), (FAKE_TOKEN, ""), (FAKE_TOKEN, "   ")])
def test_missing_token_or_chat_sends_nothing(urls, token, chat):
    assert tg.send_message(token, chat, "x") is False and urls == []


@pytest.mark.parametrize("chat", ["abc", "-100123456", "@channel", "1" * 50, "0"])
def test_odd_chat_ids_are_sent_as_text_and_failures_never_raise(urls, monkeypatch, chat):
    assert tg.send_message(FAKE_TOKEN, chat, "x") is True
    assert json.loads(urls[0][2])["chat_id"] == chat
    monkeypatch.setattr(tg.urllib.request, "urlopen", lambda r, timeout=None: (_ for _ in ()).throw(OSError("x")))
    assert tg.send_message(FAKE_TOKEN, chat, "x") is False


def test_telegram_answer_not_ok_or_not_json_is_a_failure(monkeypatch):
    class R(_Resp):
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

    for body in (b'{"ok": false}', b"not json", b"[]", b'{"ok": true}'.replace(b"true", b"0")):
        monkeypatch.setattr(tg.urllib.request, "urlopen", lambda r, timeout=None, b=body: R(b))
        assert tg.send_message(FAKE_TOKEN, "1", "x") is False


@pytest.mark.parametrize("value", ["", "   ", None])
def test_blank_webhook_url_means_no_webhook(monkeypatch, value):
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", value, raising=False)
    assert ls._webhook_request("login_success", "u", None) is None
    assert ls.send_login_alert("login_success", "u") is False


@pytest.mark.parametrize("url", ["http://hook.example.test/a", "https://hook.example.test/a?k=v"])
def test_http_and_https_webhook_urls_are_used_as_given(monkeypatch, url):
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", "  " + url + " ", raising=False)
    assert ls._webhook_request("login_success", "u", None).full_url == url


@pytest.mark.parametrize("url", ["file:///etc/hostname", "ftp://hook.example.test/a"])
def test_non_http_webhook_schemes_are_refused(monkeypatch, url):
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", url, raising=False)
    assert ls._webhook_request("login_success", "u", None) is None


def test_a_queued_alert_keeps_the_destination_it_had_when_it_was_queued(pg_alerts, monkeypatch):  # noqa: F811
    """Worker is blocked on alert 1. Alert 2 is queued behind it. The config then changes (for example a
    restore). Alert 2 must still go to the destination that was current when it was queued."""
    factory, _ = pg_alerts
    gate, entered, got = threading.Event(), threading.Event(), []

    def fake(request, timeout=None):
        entered.set()
        assert gate.wait(20)
        body = json.loads(request.data)
        got.append((request.full_url, body["chat_id"], body["text"]))
        return _Ok()

    monkeypatch.setattr(tg.urllib.request, "urlopen", fake)
    assert tg.send_login_event_async("login_success", "first-user") is True
    assert entered.wait(10)  # the worker now holds alert 1 inside the network call
    assert tg.send_login_event_async("login_success", "second-user") is True  # queued behind it
    with factory.begin() as db:
        tg.save_config(db, bot_token="555:OTHER-TOKEN", chat_id="999", enabled=False, language="en", actor="t")
    gate.set()
    assert tg.wait_for_alerts(10)
    old_url = f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"
    assert [(u, c) for u, c, _ in got] == [(old_url, FAKE_CHAT), (old_url, FAKE_CHAT)]
    assert '"first-user"' in got[0][2] and '"second-user"' in got[1][2]
    assert tg.send_login_event_async("login_success", "third-user") is False  # disabled now: nothing queued
