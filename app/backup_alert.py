"""Backup-failure alert (ledger 5هـ): red dashboard banner and one Telegram message.

Mo's choice (WhatsApp 2026-11-29 18:25, wamid ...QTUyOEUxOTg2RTczN0Q4QjJCM0I4QjZDMTFEMjAzMUIA):
when no backup has succeeded for 3 days, show a red banner on the home page and
send a Telegram message. The 3-day threshold was proposed by the assistant and
not changed by Mo. The Telegram message is sent at most once per 20 hours so a
broken drive does not send a message on every scheduled run.
Alerting never breaks a backup run: every problem is swallowed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BackupRun, SystemSetting

STALE_DAYS = 3
RESEND_AFTER = timedelta(hours=20)
LAST_SENT_KEY = "backup_stale_alert_last_sent"

# The sentence the dashboard and the backup page show while the backup is stale. Mo's own sentence is not decided
# yet (Main, 7 Dec 2026), so this is the approved generic sentence and swapping it is this one line.
STALE_WARNING = "تعذر إكمال العملية."


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def days_since_success(db: Session, now: datetime | None = None) -> int | None:
    """Whole days since the last successful backup; None when there never was one."""
    now = now or datetime.now(timezone.utc)
    last = db.scalars(
        select(BackupRun).where(BackupRun.status == "success")
        .order_by(BackupRun.created_at.desc(), BackupRun.id.desc()).limit(1)
    ).first()
    if last is None:
        return None
    return max(0, (now - _aware(last.created_at)).days)


def is_stale(days: int | None) -> bool:
    return days is not None and days >= STALE_DAYS


def alert_due(db: Session, now: datetime) -> bool:
    row = db.get(SystemSetting, LAST_SENT_KEY)
    if row is None or not (row.value or "").strip():
        return True
    try:
        last = _aware(datetime.fromisoformat(row.value.strip()))
    except ValueError:
        return True
    return now - last >= RESEND_AFTER


def notify_if_stale(db: Session, now: datetime | None = None) -> bool:
    """Send the Telegram message when the backup is stale and none was sent recently."""
    try:
        from app import telegram_alerts

        now = now or datetime.now(timezone.utc)
        days = days_since_success(db, now)
        if not is_stale(days) or not alert_due(db, now):
            return False
        config = telegram_alerts.get_config(db)
        if not config["enabled"] or not config["bot_token"] or not config["chat_id"]:
            return False
        text = telegram_alerts.build_alert("backup_stale", "", config["language"], days=days)
        if not telegram_alerts.send_message(config["bot_token"], config["chat_id"], text):
            return False
        row = db.get(SystemSetting, LAST_SENT_KEY)
        if row is None:
            row = SystemSetting(key=LAST_SENT_KEY, value="", updated_by="backup-alert")
            db.add(row)
        row.value = now.isoformat()
        row.updated_by = "backup-alert"
        db.flush()
        return True
    except Exception:
        return False
