"""Housekeeping for the server-side session table.

Main, 6 Dec 2026 (batch 45 item 3): the session table must not grow one row per sign-in forever.

A session row ends by being deleted — logout, an administrator terminating it, a password change or an account
change all delete it — so the row itself is the end marker and no separate ended_at is needed. What does grow is
the row of a session nobody ever ended: a browser that was closed, a cookie that expired. The signed cookie lives
eight hours (SessionMiddleware max_age in app/main.py), so a row whose last_seen_at is older than the retention
window can never authenticate again and is removed at the next sign-in.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import AdminSession

# Longer than the eight-hour cookie by a wide margin: a week of sign-in history for the sessions screen, then gone.
SESSION_RETENTION_DAYS = 7


def prune_sessions(db: Session, *, now: datetime | None = None, keep_days: int = SESSION_RETENTION_DAYS) -> int:
    """Delete session rows that can no longer authenticate. Returns how many rows went."""
    moment = now or datetime.now(timezone.utc)
    cutoff = moment - timedelta(days=keep_days)
    result = db.execute(delete(AdminSession).where(AdminSession.last_seen_at < cutoff))
    return int(result.rowcount or 0)
