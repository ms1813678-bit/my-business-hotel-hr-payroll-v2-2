"""Ledger 5هـ: red banner and one Telegram message after 3 days without a good backup."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import backup_alert, telegram_alerts
from app.db import Base
from app.models import BackupRun, SystemSetting
from tests.test_dashboard_alerts import client, login, set_backup_root  # noqa: F401

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine)() as session:
        yield session


def _run(db, days_ago, status="success"):
    db.add(BackupRun(backup_type="daily", status=status, initiated_by="t",
                     created_at=NOW - timedelta(days=days_ago)))
    db.commit()


def _telegram(monkeypatch, sent, ok=True, configured=True):
    cfg = {"enabled": True, "bot_token": "T" if configured else "", "chat_id": "1" if configured else "",
           "language": "ar"}
    monkeypatch.setattr(telegram_alerts, "get_config", lambda _db: cfg)
    monkeypatch.setattr(telegram_alerts, "send_message",
                        lambda token, chat, text: (sent.append(text) or ok))


def test_threshold_is_three_days(db):
    _run(db, 2)
    assert backup_alert.days_since_success(db, NOW) == 2
    assert not backup_alert.is_stale(2)
    assert backup_alert.is_stale(3)
    assert not backup_alert.is_stale(None)


def test_sends_once_when_stale_then_waits(db, monkeypatch):
    sent = []
    _telegram(monkeypatch, sent)
    _run(db, 4)
    assert backup_alert.notify_if_stale(db, NOW) is True
    assert len(sent) == 1 and "4" in sent[0]
    assert backup_alert.notify_if_stale(db, NOW + timedelta(hours=5)) is False
    assert backup_alert.notify_if_stale(db, NOW + timedelta(hours=21)) is True
    assert len(sent) == 2


def test_no_send_when_fresh(db, monkeypatch):
    sent = []
    _telegram(monkeypatch, sent)
    _run(db, 2)
    assert backup_alert.notify_if_stale(db, NOW) is False
    assert sent == []


def test_failed_send_is_not_recorded_so_next_run_retries(db, monkeypatch):
    sent = []
    _telegram(monkeypatch, sent, ok=False)
    _run(db, 5)
    assert backup_alert.notify_if_stale(db, NOW) is False
    assert db.get(SystemSetting, backup_alert.LAST_SENT_KEY) is None
    _telegram(monkeypatch, sent, ok=True)
    assert backup_alert.notify_if_stale(db, NOW) is True


def test_unconfigured_telegram_sends_nothing_and_does_not_raise(db, monkeypatch):
    sent = []
    _telegram(monkeypatch, sent, configured=False)
    _run(db, 6)
    assert backup_alert.notify_if_stale(db, NOW) is False
    assert sent == []


def test_exception_is_swallowed(db, monkeypatch):
    _run(db, 6)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(telegram_alerts, "get_config", boom)
    assert backup_alert.notify_if_stale(db, NOW) is False


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_message_in_all_three_languages(lang):
    text = telegram_alerts.build_alert("backup_stale", "", lang, days=4)
    assert "4" in text and "{" not in text


def test_banner_red_at_three_days(client):  # noqa: F811
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as s:
        s.add(BackupRun(backup_type="manual", status="success", initiated_by="t",
                        created_at=datetime.now(timezone.utc) - timedelta(days=3, hours=1)))
        s.commit()
    page = client.get("/")
    assert "alert-panel-danger" in page.text
    assert "آخر نسخة احتياطية ناجحة منذ" in page.text


def test_banner_not_red_at_two_days(client):  # noqa: F811
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as s:
        s.add(BackupRun(backup_type="manual", status="success", initiated_by="t",
                        created_at=datetime.now(timezone.utc) - timedelta(days=2, hours=1)))
        s.commit()
    page = client.get("/")
    assert "alert-panel-danger" not in page.text


def test_run_backup_alerts_after_three_failed_attempts(monkeypatch, tmp_path):
    import contextlib
    import sys
    from types import SimpleNamespace

    from scripts.backup import run_backup

    calls = {"create": 0, "notify": 0}

    @contextlib.contextmanager
    def fake_begin():
        yield object()

    def fake_create(db, backup_type, actor):
        calls["create"] += 1
        return SimpleNamespace(status="failed", error_message="drive missing")

    def fake_notify(db):
        calls["notify"] += 1
        return True

    monkeypatch.setattr(run_backup, "ROOT", tmp_path)
    monkeypatch.setattr(run_backup, "SessionLocal", SimpleNamespace(begin=fake_begin))
    monkeypatch.setattr(run_backup, "create_backup", fake_create)
    monkeypatch.setattr(run_backup.time, "sleep", lambda s: None)
    monkeypatch.setattr(backup_alert, "notify_if_stale", fake_notify)
    monkeypatch.setattr(sys, "argv", ["run_backup", "--type", "daily"])
    assert run_backup.main() == 1
    assert calls == {"create": 3, "notify": 1}
