"""Restoring an OLDER archive must keep the CURRENT Telegram binding (bot, chat, enabled, language) and must
not revive the archive's one-time bind nonce. Uses the real security capture/finalize on migrated PostgreSQL,
same harness and safety rules as test_g5t_restore_security_real_pg (swap simulated by rewriting security rows)."""
import json

from sqlalchemy import select

from app import backup_workflow as BW
from app import models as M
from app.db import SessionLocal
from tests.test_g5t_restore_security_real_pg import (  # noqa: F401
    acct,
    clean_security_tables,
    pytestmark,
    run_finalize,
    wipe_security,
)

CURRENT = {"bot_token": "123456:FAKE-CURRENT", "bot_username": "current_bot", "chat_id": "777",
           "enabled": False, "language": "zh", "bind_nonce": "", "bind_nonce_used": True}
ARCHIVE = {"bot_token": "123456:FAKE-ARCHIVE", "bot_username": "old_bot", "chat_id": "111",
           "enabled": True, "language": "ar", "bind_nonce": "LIVE-OLD-NONCE",
           "bind_nonce_expires_at": "2999-01-01T00:00:00+00:00", "bind_nonce_used": False}


def _case(current, archive):
    with SessionLocal.begin() as db:
        acct(db, "admin", "system_admin", "H_NEW")
        if current is not None:
            db.add(M.SystemSetting(key="telegram_alerts", value=json.dumps(current), updated_by="sys"))
    with SessionLocal() as db:
        snap = BW._capture_security_state(db)
    wipe_security()
    with SessionLocal.begin() as db:
        acct(db, "admin", "system_admin", "H_OLD")
        if archive is not None:
            db.add(M.SystemSetting(key="telegram_alerts", value=json.dumps(archive), updated_by="sys"))
    return snap


def _telegram():
    with SessionLocal() as db:
        return json.loads(db.get(M.SystemSetting, "telegram_alerts").value)


def test_current_binding_survives_restore_of_older_archive(tmp_path):
    run_finalize(_case(CURRENT, ARCHIVE), tmp_path)
    tg = _telegram()
    for key in ("bot_token", "bot_username", "chat_id", "enabled", "language"):
        assert tg[key] == CURRENT[key], key
    assert tg["bind_nonce"] == "" and tg["bind_nonce_used"] is True


def test_archive_nonce_is_never_revived_when_no_current_binding(tmp_path):
    run_finalize(_case(None, ARCHIVE), tmp_path)
    tg = _telegram()
    assert tg["bind_nonce"] == "" and tg["bind_nonce_used"] is True
    assert tg["chat_id"] == "111"  # documented: the archive's own historical chat stays


def test_restore_without_any_telegram_setting_does_not_invent_one(tmp_path):
    run_finalize(_case(None, None), tmp_path)
    with SessionLocal() as db:
        assert db.get(M.SystemSetting, "telegram_alerts") is None
        assert not [s for s in db.scalars(select(M.SystemSetting)) if "telegram" in s.key and s.value]
