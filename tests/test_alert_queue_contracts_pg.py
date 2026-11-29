"""Queue and thread contracts of both alert senders: the caller never blocks, the worker is a daemon,
the queue is bounded (newest dropped, no blocking put), and exit never waits for a hung endpoint."""
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from tests.alert_isolation import no_alert_retries  # noqa: F401
from app import login_security as ls
from app import telegram_alerts as tg
from tests.test_login_webhook_async import URL, _Resp
from tests.test_telegram_login_alerts_pg import pg_alerts  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def _burst(send, count):
    """Run the sends on a helper thread so a blocking put fails the test instead of hanging it."""
    results = []
    worker = threading.Thread(target=lambda: [results.append(send(f"u{i}")) for i in range(count)], daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive(), "sender blocked on a full queue"
    return results


@pytest.fixture
def hang(monkeypatch):
    """Both transports stall until released."""
    monkeypatch.setattr(ls.settings, "login_alert_webhook_url", URL, raising=False)
    release = threading.Event()

    def stall(request, timeout=None):
        assert release.wait(30)
        raise OSError("released")

    monkeypatch.setattr(tg.urllib.request, "urlopen", stall)
    monkeypatch.setattr(ls.urllib.request, "urlopen", stall)
    yield release
    release.set()
    tg.wait_for_alerts(10)
    ls.wait_for_webhook_alerts(10)


def test_telegram_caller_returns_at_once_while_the_endpoint_hangs(pg_alerts, hang):  # noqa: F811
    t0 = time.monotonic()
    assert tg.send_login_event_async("login_success", "tg-admin") is True
    assert time.monotonic() - t0 < 1.5  # a synchronous send would wait for the stalled call


def test_telegram_full_queue_never_blocks_and_drops_the_newest(pg_alerts, hang):  # noqa: F811
    results = _burst(lambda n: tg.send_login_event_async("login_success", n), tg._QUEUE_LIMIT + 30)
    assert results[0] is True and results[-1] is False
    assert tg._QUEUE_LIMIT <= results.count(True) <= tg._QUEUE_LIMIT + 1  # +1: one already taken by the worker


def test_webhook_full_queue_never_blocks_and_drops_the_newest(hang):
    results = _burst(lambda n: ls.send_login_alert_async("login_success", n), ls._WEBHOOK_QUEUE_LIMIT + 30)
    assert results[0] is True and results[-1] is False
    assert ls._WEBHOOK_QUEUE_LIMIT <= results.count(True) <= ls._WEBHOOK_QUEUE_LIMIT + 1


def test_both_workers_are_daemon_threads(pg_alerts, hang):  # noqa: F811
    assert tg.send_login_event_async("login_success", "tg-admin") is True
    assert ls.send_login_alert_async("login_success", "u") is True
    assert tg._outbox.thread is not None and tg._outbox.thread.daemon and tg._outbox.thread.is_alive()
    assert ls._webhook_outbox.thread is not None and ls._webhook_outbox.thread.daemon and ls._webhook_outbox.thread.is_alive()


def test_telegram_exit_with_a_hung_endpoint_is_bounded_by_the_drain():
    t0 = time.monotonic()
    subprocess.run([sys.executable, "-c", textwrap.dedent("""
        import time
        from app import telegram_alerts as tg
        tg.urllib.request.urlopen = lambda r, timeout=None: time.sleep(30)
        tg._outbox.put_nowait(("T", "C", "text"))
        tg._ensure_worker()
    """)], check=True, timeout=25, cwd=ROOT)
    assert time.monotonic() - t0 < 12  # a non-daemon worker would keep the process for the full 30 s
