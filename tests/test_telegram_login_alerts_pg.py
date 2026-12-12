"""Login alerts through the real login route and the real Telegram transport on migrated PostgreSQL.

Only the network call (urllib.request.urlopen) is replaced. No real bot, token or chat is used.
Policy under test. Mo's words: voice note Thu 26 Nov 2026 19:12 EET (the lock is per employee: 3 wrong
tries lock for 1 hour) and message Sun 22 Nov 2026 02:26 EET (every login sends him an alert at once, a
lockout too). Writer defaults, not Mo's words: alerts only for names matching a real account.
"""
import json
import re
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from alembic import command
from app import db as app_db
from app import main, telegram_alerts
from app.db import engine as configured
from app.login_security import FAILED_ATTEMPTS_LIMIT, LOCKOUT_MINUTES
from app.models import AdminAccount
from app.security import hash_password
from app.telegram_alerts import save_config, wait_for_alerts

PASSWORD = "Synthetic-Telegram-Alert-Pass-5j!"
WRONG = "Wrong-Synthetic-Telegram-Pass-5j!"
FAKE_TOKEN = "123456:FAKE-TEST-TOKEN-NOT-REAL"
FAKE_CHAT = "424242"


@pytest.fixture
def pg_alerts(monkeypatch):
    if configured.dialect.name != "postgresql":
        pytest.skip("Actual migrated PostgreSQL required")
    schema = "tg_alert_" + uuid.uuid4().hex[:12]
    with configured.begin() as c:
        c.execute(text("CREATE SCHEMA " + schema))
    engine = create_engine(configured.url, connect_args={"options": "-csearch_path=" + schema})
    try:
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with engine.begin() as c:
            cfg.attributes["connection"] = c
            command.upgrade(cfg, "head")
        factory = sessionmaker(engine, autoflush=False)
        with factory.begin() as db:
            db.add(AdminAccount(username="tg-admin", password_hash=hash_password(PASSWORD),
                                active=True, role="system_admin"))
        with factory.begin() as db:
            save_config(db, bot_token=FAKE_TOKEN, chat_id=FAKE_CHAT, enabled=True,
                        language="en", actor="test")
        monkeypatch.setattr(main, "SessionLocal", factory)
        monkeypatch.setattr(app_db, "SessionLocal", factory)
        monkeypatch.setattr(main, "send_login_alert", lambda *a, **k: True)
        sent = []

        class _Resp:
            def read(self):
                return b'{"ok": true, "result": {}}'
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake_urlopen(request, timeout=None):
            sent.append((request.full_url, json.loads(request.data.decode("utf-8"))))
            return _Resp()

        monkeypatch.setattr(telegram_alerts.urllib.request, "urlopen", fake_urlopen)
        yield factory, sent
    finally:
        engine.dispose()
        with configured.begin() as c:
            c.execute(text("DROP SCHEMA " + schema + " CASCADE"))


def _csrf(client):
    page = client.get("/login")
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)


def _login_nowait(client, username, password):
    return client.post("/login", data={"username": username, "password": password,
                                       "csrf_token": _csrf(client)}, follow_redirects=False)


def _login(client, username, password):
    response = _login_nowait(client, username, password)
    assert wait_for_alerts(10)  # alerts are delivered by a background worker
    return response


def test_success_login_sends_one_alert_to_bound_chat_only(pg_alerts):
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        r = _login(client, "tg-admin", PASSWORD)
    assert r.status_code in (302, 303)
    assert len(sent) == 1
    url, payload = sent[0]
    assert url.endswith("/sendMessage")
    assert payload["chat_id"] == FAKE_CHAT
    assert re.fullmatch(
        r'Login alert - .+: successful sign-in for user "tg-admin" at \d{4}-\d{2}-\d{2} \d{2}:\d{2}\. '
        r"If this was not you, change the password immediately\.",
        payload["text"],
    ), payload["text"]
    assert PASSWORD not in payload["text"] and FAKE_TOKEN not in payload["text"]


def test_failed_login_alone_sends_nothing(pg_alerts):
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        for _ in range(FAILED_ATTEMPTS_LIMIT - 1):
            assert _login(client, "tg-admin", WRONG).status_code == 401
    assert sent == []


def test_repeated_failures_send_exactly_one_alert_with_the_count(pg_alerts):
    assert (FAILED_ATTEMPTS_LIMIT, LOCKOUT_MINUTES) == (3, 60)
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        codes = [_login(client, "tg-admin", WRONG).status_code for _ in range(FAILED_ATTEMPTS_LIMIT)]
        assert codes == [401, 401, 401]
        # The account is not locked: the right password signs in, and that sign-in is its own alert.
        assert _login(client, "tg-admin", PASSWORD).status_code == 303
    assert len(sent) == 2
    assert "is not locked" in sent[0][1]["text"] and "successful sign-in" in sent[1][1]["text"]
    body = sent[0][1]["text"]
    assert re.fullmatch(
        r'Security alert - .+: 3 consecutive failed sign-in attempts for user "tg-admin" at '
        r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}\. The account is not locked; sign-in from the same address is slower "
        r"after each attempt\. If this was not you, change the password\.",
        body,
    ), body
    assert WRONG not in body and PASSWORD not in body


@pytest.mark.parametrize("language,pattern", [
    ("ar", (r"تنبيه أمني - .+: 3 محاولات فاشلة متتالية لاسم المستخدم «tg-admin» في "
           r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}\. الحساب غير مقفول، لكن الدخول من نفس الجهاز أصبح أبطأ بعد كل محاولة\."
           r" إذا لم تكن أنت، غيّر كلمة المرور\.")),
    ("zh", (r"安全提醒 - .+:用户“tg-admin”于 \d{4}-\d{2}-\d{2} \d{2}:\d{2} 连续 3 次登录失败。"
           r"账户未被锁定,但同一地址的登录会逐次变慢。如果不是本人操作,请更改密码。")),
])
def test_repeated_failures_text_in_each_ui_language(pg_alerts, language, pattern):
    factory, sent = pg_alerts
    with factory.begin() as db:
        save_config(db, bot_token=FAKE_TOKEN, chat_id=FAKE_CHAT, enabled=True,
                    language=language, actor="test")
    with TestClient(main.app) as client:
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            _login(client, "tg-admin", WRONG)
    assert len(sent) == 1
    assert re.fullmatch(pattern, sent[0][1]["text"]), sent[0][1]["text"]


def test_unknown_name_never_alerts_even_when_locked(pg_alerts):
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        for _ in range(FAILED_ATTEMPTS_LIMIT + 2):
            _login(client, "ghost-name", WRONG)
    assert sent == []


def test_disabled_or_unbound_sends_nothing(pg_alerts):
    factory, sent = pg_alerts
    with factory.begin() as db:
        save_config(db, bot_token=FAKE_TOKEN, chat_id=FAKE_CHAT, enabled=False,
                    language="en", actor="test")
    with TestClient(main.app) as client:
        assert _login(client, "tg-admin", PASSWORD).status_code in (302, 303)
    assert sent == []
    with factory.begin() as db:
        save_config(db, bot_token=FAKE_TOKEN, chat_id="", enabled=True, language="en", actor="test")
    with TestClient(main.app) as client:
        assert _login(client, "tg-admin", PASSWORD).status_code in (302, 303)
    assert sent == []


def test_telegram_outage_never_blocks_or_breaks_sign_in(pg_alerts, monkeypatch):
    def boom(request, timeout=None):
        raise OSError("network down")

    monkeypatch.setattr(telegram_alerts.urllib.request, "urlopen", boom)
    with TestClient(main.app) as client:
        assert _login(client, "tg-admin", PASSWORD).status_code in (302, 303)
        # the repeated-failure path also survives the outage
    with TestClient(main.app) as client:
        codes = [_login(client, "tg-admin", WRONG).status_code for _ in range(FAILED_ATTEMPTS_LIMIT)]
    assert codes == [401, 401, 401]          # counted, alerted, never locked


def test_slow_telegram_never_blocks_login_and_alert_still_arrives(pg_alerts, monkeypatch):
    """Technical default: delivery is in the background, login does not wait for the network."""
    import threading
    import time

    _, sent = pg_alerts
    started, release = threading.Event(), threading.Event()
    original = telegram_alerts.urllib.request.urlopen

    def slow(request, timeout=None):
        started.set()
        assert release.wait(15)
        return original(request, timeout=timeout)

    monkeypatch.setattr(telegram_alerts.urllib.request, "urlopen", slow)
    with TestClient(main.app) as client:
        t0 = time.monotonic()
        response = _login_nowait(client, "tg-admin", PASSWORD)
        elapsed = time.monotonic() - t0
    assert response.status_code in (302, 303)
    assert started.wait(5), "background worker never tried to send"
    assert elapsed < 5, "login waited for the blocked network call"
    assert sent == []
    release.set()
    assert wait_for_alerts(10)
    assert len(sent) == 1 and "successful sign-in" in sent[0][1]["text"]


def test_alerts_after_an_outage_still_go_out_in_order(pg_alerts, monkeypatch):
    _, sent = pg_alerts
    original = telegram_alerts.urllib.request.urlopen
    monkeypatch.setattr(telegram_alerts.urllib.request, "urlopen",
                        lambda request, timeout=None: (_ for _ in ()).throw(OSError("down")))
    with TestClient(main.app) as client:
        assert _login(client, "tg-admin", PASSWORD).status_code in (302, 303)
    assert sent == []
    monkeypatch.setattr(telegram_alerts.urllib.request, "urlopen", original)
    with TestClient(main.app) as client:
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            _login(client, "tg-admin", WRONG)
    assert len(sent) == 1 and "is not locked" in sent[0][1]["text"]


def test_full_queue_drops_without_raising_or_blocking(pg_alerts, monkeypatch):
    import threading

    _, sent = pg_alerts
    release = threading.Event()
    original = telegram_alerts.urllib.request.urlopen

    def slow(request, timeout=None):
        assert release.wait(15)
        return original(request, timeout=timeout)

    monkeypatch.setattr(telegram_alerts.urllib.request, "urlopen", slow)
    results = [telegram_alerts.send_login_event_async("login_success", "tg-admin")
               for _ in range(telegram_alerts._QUEUE_LIMIT + 10)]
    assert results.count(True) >= telegram_alerts._QUEUE_LIMIT
    assert results[-1] is False  # newest dropped, no exception
    release.set()
    assert wait_for_alerts(20)
    assert len(sent) == results.count(True)


def test_queued_alert_is_drained_at_normal_program_exit(tmp_path):
    """Technical default: at exit the worker gets a short drain, so a just-queued alert is not lost."""
    import subprocess
    import sys
    import textwrap

    out = tmp_path / "delivered.txt"
    script = textwrap.dedent(f"""
        import time
        from app import telegram_alerts as t
        def slow_send(token, chat_id, text):
            time.sleep(0.5)
            open({str(out)!r}, "w", encoding="utf-8").write(token + "|" + chat_id + "|" + text)
            return True
        t.send_message = slow_send
        t._ensure_worker()
        t._outbox.put_nowait(("TOK", "CHAT", "lockout alert text"))
    """)
    subprocess.run([sys.executable, "-c", script], check=True, timeout=30,
                   cwd=Path(__file__).resolve().parents[1])
    assert out.read_text(encoding="utf-8") == "TOK|CHAT|lockout alert text"


def test_exit_drain_is_bounded_when_network_hangs(tmp_path):
    import subprocess
    import sys
    import textwrap
    import time

    script = textwrap.dedent("""
        import time
        from app import telegram_alerts as t
        t.send_message = lambda *a: time.sleep(30)
        t._ensure_worker()
        t._outbox.put_nowait(("TOK", "CHAT", "x"))
    """)
    t0 = time.monotonic()
    subprocess.run([sys.executable, "-c", script], check=True, timeout=25,
                   cwd=Path(__file__).resolve().parents[1])
    assert time.monotonic() - t0 < 12
