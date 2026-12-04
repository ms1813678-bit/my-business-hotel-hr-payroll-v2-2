"""The lockout alert for a real account, through the real login route, in each alert language."""
import re

import pytest
from fastapi.testclient import TestClient

from app import main
from app.login_security import FAILED_ATTEMPTS_LIMIT
from app.telegram_alerts import get_config, save_config
from tests.test_telegram_login_alerts_pg import FAKE_CHAT, FAKE_TOKEN, PASSWORD, WRONG, _login, pg_alerts  # noqa: F401

ARABIC = re.compile("[\u0600-\u06FF]")
CJK = re.compile("[\u4e00-\u9fff]")
LATIN = re.compile("[A-Za-z]")


def _lock(factory, sent, language):
    with factory.begin() as db:
        save_config(db, bot_token=FAKE_TOKEN, chat_id=FAKE_CHAT, enabled=True, language=language, actor="test")
    with TestClient(main.app) as client:
        codes = [_login(client, "tg-admin", WRONG).status_code for _ in range(FAILED_ATTEMPTS_LIMIT)]
        # further tries on the locked account, wrong or right, send nothing more
        assert _login(client, "tg-admin", PASSWORD).status_code == 429
        assert _login(client, "tg-admin", WRONG).status_code == 429
    assert codes == [401, 401, 429]
    assert len(sent) == 1
    return sent[0][1]["text"]


def test_lockout_alert_arabic(pg_alerts):  # noqa: F811
    text = _lock(*pg_alerts, "ar")
    assert "إيقاف الدخول مؤقتًا لمدة 60 دقيقة" in text and "3 محاولات فاشلة" in text and "«tg-admin»" in text
    stripped = text.replace("tg-admin", "")
    assert ARABIC.search(stripped) and not CJK.search(text)


def test_lockout_alert_english(pg_alerts):  # noqa: F811
    text = _lock(*pg_alerts, "en")
    assert "locked for 60 minutes after 3 consecutive failed attempts" in text and '"tg-admin"' in text
    assert not ARABIC.search(text) and not CJK.search(text)


def test_lockout_alert_chinese(pg_alerts):  # noqa: F811
    text = _lock(*pg_alerts, "zh")
    assert "连续 3 次登录失败,已锁定 60 分钟" in text and "“tg-admin”" in text
    assert not ARABIC.search(text)


def test_language_follows_the_saved_setting_and_defaults_to_arabic(pg_alerts):  # noqa: F811
    factory, sent = pg_alerts
    with factory() as db:
        assert get_config(db)["language"] == "en"
    with factory.begin() as db:
        save_config(db, bot_token=FAKE_TOKEN, chat_id=FAKE_CHAT, enabled=True, language="fr", actor="test")
    with factory() as db:
        assert get_config(db)["language"] == "ar"
