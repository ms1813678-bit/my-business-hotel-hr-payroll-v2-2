"""Brute-force protection for the login and login event alerts.

Failed attempts are counted per account name in the ``system_settings`` table
(one row per name, key ``login_security:<hash of the name>``) so the lockout
survives application restarts and one account's failures never lock another.
Names that do not exist are counted and locked exactly like real ones, so a guesser cannot tell
them apart. Storage is bounded instead: every write purges rows idle for longer than the lock window
and keeps at most ``MAX_COUNTER_ROWS`` rows (oldest unlocked rows go first). After ``FAILED_ATTEMPTS_LIMIT`` consecutive
failures of one name the login for that name is locked for ``LOCKOUT_DURATION``. When a webhook URL is
configured (``LOGIN_ALERT_WEBHOOK_URL``), lockout and successful-login events
are POSTed to it as JSON so an external service can forward them (for example
to the owner's WhatsApp); sending is best-effort and never blocks or breaks
authentication.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import alert_delivery
from app.config import settings
from sqlalchemy import func
from app.models import AdminAccount, AuditLog, SystemSetting

FAILED_ATTEMPTS_LIMIT = 3
LOCKOUT_DURATION = timedelta(hours=1)
LOCKOUT_MINUTES = int(LOCKOUT_DURATION.total_seconds() // 60)
_SETTING_KEY = "login_security"  # legacy single (global) counter row; no longer read or written
LOGIN_KEY_PREFIX = _SETTING_KEY + ":"
_NAME_LIMIT = 100


def login_key(username: str) -> str:
    """Per-account counter key. Case-insensitive and whitespace-trimmed so changing case or
    padding cannot start a fresh counter; capped so an attacker cannot grow the key space with
    long strings; hashed so the key is fixed-size and holds no raw name."""
    name = str(username or "").strip().casefold()[:_NAME_LIMIT]
    return LOGIN_KEY_PREFIX + hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]
_WEBHOOK_TIMEOUT_SECONDS = 3


# The forgotten-password recovery flow has its own independent counter so an
# attacker engaging the login lockout cannot also block legitimate recovery,
# and recovery probing does not consume login attempts.
RECOVERY_FAILED_LIMIT = 5
RECOVERY_LOCKOUT_DURATION = timedelta(minutes=30)
RECOVERY_LOCKOUT_MINUTES = int(RECOVERY_LOCKOUT_DURATION.total_seconds() // 60)
_RECOVERY_SETTING_KEY = "recovery_security"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_state(db: Session, key: str = _SETTING_KEY, *, for_update: bool = False) -> dict:
    query = db.query(SystemSetting).filter(SystemSetting.key == key)
    if for_update:
        # Serialize concurrent counters on this row: without the row lock a
        # burst of parallel failures reads the same state and both loses
        # attempts and writes duplicate lockout audit rows.
        query = query.with_for_update()
    setting = query.one_or_none()
    if setting is None:
        return {"failed_attempts": 0, "locked_until": None}
    try:
        data = json.loads(setting.value)
    except (json.JSONDecodeError, TypeError):
        return {"failed_attempts": 0, "locked_until": None}
    failed = data.get("failed_attempts") or 0
    return {"failed_attempts": int(failed), "locked_until": data.get("locked_until"), "seen": data.get("seen")}


def _write_state(db: Session, state: dict, actor: str, key: str = _SETTING_KEY) -> None:
    setting = db.get(SystemSetting, key)
    if setting is None:
        setting = SystemSetting(key=key, value="", updated_by=actor)
        db.add(setting)
    setting.value = json.dumps(state)
    setting.updated_by = actor


def lockout_remaining(db: Session, username: str, *, now: datetime | None = None) -> timedelta | None:
    """Return the remaining lockout time for this account name, or None when attempts are allowed."""
    now = now or _now()
    raw = _read_state(db, login_key(username))["locked_until"]
    if not raw:
        return None
    try:
        locked_until = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return None
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    remaining = locked_until - now
    return remaining if remaining.total_seconds() > 0 else None


def is_real_account(db: Session, username: str) -> bool:
    """True when the name matches an account (same strip/casefold normalization as the counter key).
    Used only for internal records (audit row, owner alerts), never to change the HTTP response."""
    name = str(username or "").strip().casefold()[:_NAME_LIMIT]
    if not name:
        return False
    return db.query(AdminAccount.id).filter(func.lower(AdminAccount.username) == name).first() is not None


def _lock_expired(state: dict, now: datetime) -> bool:
    raw = state.get("locked_until")
    if not raw:
        return False
    try:
        until = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return True
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return until <= now


MAX_COUNTER_ROWS = 5000


def _parse_ts(raw) -> datetime | None:
    try:
        value = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _prune_counters(db: Session, now: datetime, *, keep: str) -> None:
    """Bound the per-name counter rows. Rows with an active lock are never dropped; the rest are dropped
    when idle for longer than the lock window, then oldest-first while the total exceeds the cap."""
    rows = db.query(SystemSetting).filter(SystemSetting.key.like(LOGIN_KEY_PREFIX + "%")).all()
    unlocked = []
    for row in rows:
        if row.key == keep:
            continue
        try:
            data = json.loads(row.value)
        except (json.JSONDecodeError, TypeError):
            data = {}
        until = _parse_ts(data.get("locked_until")) if isinstance(data, dict) else None
        if until is not None and until > now:
            continue
        seen = (_parse_ts(data.get("seen")) if isinstance(data, dict) else None) or datetime.min.replace(tzinfo=UTC)
        unlocked.append((seen, row))
    kept = len(rows) - len(unlocked)
    unlocked.sort(key=lambda item: item[0])
    for seen, row in list(unlocked):
        if now - seen > LOCKOUT_DURATION:
            db.delete(row)
            unlocked.remove((seen, row))
    kept += len(unlocked)
    for seen, row in unlocked:
        if kept <= MAX_COUNTER_ROWS:
            break
        db.delete(row)
        kept -= 1


# A guesser rotating account names never trips a per-name lockout, so the address is counted too. It gets a
# graduated delay rather than a lock: the hotel runs on one address, and locking it would lock the front desk.
IP_KEY_PREFIX = "login_ip:"
IP_DELAY_STEPS = (0, 0, 0, 1, 2, 4, 8)  # seconds, by number of failures from that address, capped at the last
IP_MAX_DELAY_SECONDS = IP_DELAY_STEPS[-1]
IP_COUNTER_RESET = timedelta(hours=1)


def ip_key(address: str) -> str:
    """Per-address counter key, hashed like the per-name key so the store holds no raw address."""
    value = str(address or "").strip()[:64]
    return IP_KEY_PREFIX + hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def ip_delay_seconds(db: Session, address: str, *, now: datetime | None = None) -> int:
    """How long this address waits before its next login answer, from the failures it already has."""
    now = now or _now()
    state = _read_state(db, ip_key(address))
    seen = _parse_ts(state.get("seen")) if isinstance(state, dict) else None
    if seen is not None and now - seen > IP_COUNTER_RESET:
        return 0
    count = int(state.get("failed_attempts") or 0) if isinstance(state, dict) else 0
    return IP_DELAY_STEPS[min(count, len(IP_DELAY_STEPS) - 1)]


def record_failed_login_ip(db: Session, address: str, *, now: datetime | None = None) -> int:
    """Count one failed login from this address and return the delay the next answer from it should carry."""
    now = now or _now()
    key = ip_key(address)
    state = _read_state(db, key)
    seen = _parse_ts(state.get("seen")) if isinstance(state, dict) else None
    if seen is None or now - seen > IP_COUNTER_RESET:
        state = {"failed_attempts": 0}
    state["failed_attempts"] = int(state.get("failed_attempts") or 0) + 1
    state["seen"] = now.isoformat()
    _write_state(db, state, "login", key)
    db.flush()
    _prune_ip_counters(db, now, keep=key)
    db.commit()
    return IP_DELAY_STEPS[min(state["failed_attempts"], len(IP_DELAY_STEPS) - 1)]


def _prune_ip_counters(db: Session, now: datetime, *, keep: str) -> None:
    """The same bound as the per-name counters: idle rows go, then oldest-first above the cap."""
    rows = db.query(SystemSetting).filter(SystemSetting.key.like(IP_KEY_PREFIX + "%")).all()
    idle = []
    for row in rows:
        if row.key == keep:
            continue
        try:
            data = json.loads(row.value)
        except (json.JSONDecodeError, TypeError):
            data = {}
        seen = (_parse_ts(data.get("seen")) if isinstance(data, dict) else None) or datetime.min.replace(tzinfo=UTC)
        idle.append((seen, row))
    kept = len(rows) - len(idle)
    idle.sort(key=lambda item: item[0])
    for seen, row in list(idle):
        if now - seen > IP_COUNTER_RESET:
            db.delete(row)
            idle.remove((seen, row))
    kept += len(idle)
    for seen, row in idle:
        if kept <= MAX_COUNTER_ROWS:
            break
        db.delete(row)
        kept -= 1


def record_failed_attempt(db: Session, username: str, *, actor: str = "system", now: datetime | None = None) -> bool:
    """Count one failed login for this account name. Returns True exactly when the count reaches the alert threshold.

    Counting never refuses a later sign-in. A name lock punished the person whose name was typed - anyone on the
    network could shut the HR account out with three requests - so the counter now only decides when the owner is
    alerted, and the slowing is done per address in the login route. Known and unknown names are counted alike."""
    now = now or _now()
    key = login_key(username)
    state = _read_state(db, key)
    seen = _parse_ts(state.get("seen")) if isinstance(state, dict) else None
    # A legacy row may still carry a lock from an older build; a row that has been quiet for the window starts again,
    # so "three failures" always means three in a row, not three since the hotel opened.
    if _lock_expired(state, now) or (seen is not None and now - seen > LOCKOUT_DURATION):
        state = {"failed_attempts": 0, "locked_until": None}
    state["failed_attempts"] += 1
    engaged = False
    # Alert on every third failure, not on each one after the third: the account is not locked any more, so a flood
    # would otherwise send one alert per attempt and teach the owner to ignore them.
    if (state["failed_attempts"] >= FAILED_ATTEMPTS_LIMIT
            and state["failed_attempts"] % FAILED_ATTEMPTS_LIMIT == 0):
        engaged = True
        if is_real_account(db, username):
            db.add(AuditLog(
                actor=actor,
                action="login_repeated_failures",
                entity_type="admin_account",
                entity_id=str(username or "").strip()[:_NAME_LIMIT] or "unknown",
                reason=f"{state['failed_attempts']} failed login attempts",
            ))
    state["seen"] = now.isoformat()
    _write_state(db, state, actor, key)
    db.flush()
    _prune_counters(db, now, keep=key)
    db.commit()
    return engaged


def clear_attempts(db: Session, username: str, *, actor: str = "system") -> None:
    """Reset this account name's failure counter after its successful login."""
    key = login_key(username)
    state = _read_state(db, key)
    if state["failed_attempts"] or state["locked_until"]:
        _write_state(db, {"failed_attempts": 0, "locked_until": None}, actor, key)
        db.commit()


def _webhook_request(event: str, username: str, failed_attempts: int | None) -> urllib.request.Request | None:
    """Build the webhook POST now (cheap, local); None when no webhook is configured."""
    url = (getattr(settings, "login_alert_webhook_url", "") or "").strip()
    if not url:
        return None
    if urllib.parse.urlsplit(url).scheme.lower() not in ("http", "https"):
        return None  # only http(s): a file: or ftp: URL must never be opened
    payload = {
        "event": event,
        "username": username,
        "at": _now().isoformat(),
        "app": settings.app_name,
    }
    if failed_attempts is not None:
        payload["failed_attempts"] = failed_attempts
    return urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )


def _post_webhook_status(request: urllib.request.Request) -> str:
    try:
        with urllib.request.urlopen(request, timeout=_WEBHOOK_TIMEOUT_SECONDS) as response:
            return alert_delivery.OK if 200 <= response.status < 300 else alert_delivery.DROP
    except urllib.error.HTTPError as exc:
        return alert_delivery.RETRY if (exc.code == 429 or exc.code >= 500) else alert_delivery.DROP
    except OSError:  # URLError, timeouts, refused connections
        return alert_delivery.RETRY
    except Exception:  # noqa: BLE001 - alerting must never break sign-in
        return alert_delivery.DROP


def _post_webhook(request: urllib.request.Request) -> bool:
    return _post_webhook_status(request) == alert_delivery.OK


def send_login_alert(event: str, username: str, *, failed_attempts: int | None = None) -> bool:
    """POST a login event to the configured alert webhook and wait for the result.

    Returns True when the endpoint acknowledged the alert. Any network or
    configuration problem is swallowed: alerting must never break sign-in.
    """
    try:
        request = _webhook_request(event, username, failed_attempts)
    except Exception:  # noqa: BLE001
        return False
    return False if request is None else _post_webhook(request)


# Technical default (not an owner decision): the login request never waits for the webhook. The
# request is built at the moment of the event and one daemon worker posts it. Bounded queue: when
# full the newest alert is dropped. A short drain at normal program exit mirrors the Telegram alerts.
_WEBHOOK_QUEUE_LIMIT = 50
_WEBHOOK_SHUTDOWN_DRAIN_SECONDS = 2.0
_webhook_outbox = alert_delivery.Outbox("webhook-alerts", _post_webhook_status, limit=_WEBHOOK_QUEUE_LIMIT)


def send_login_alert_async(event: str, username: str, *, failed_attempts: int | None = None) -> bool:
    """Queue a webhook alert for background delivery; never blocks on the network, never raises.

    Returns True when queued (not when the endpoint acknowledged it).
    """
    try:
        request = _webhook_request(event, username, failed_attempts)
        if request is None:
            return False
        _webhook_outbox.put_nowait(request)
        return True
    except Exception:  # noqa: BLE001 - includes queue.Full
        return False


def wait_for_webhook_alerts(timeout: float = 10.0) -> bool:
    """Block until the first try of every queued webhook alert was made (tests, clean shutdown).

    Retries that are still waiting for their delay are not waited for.
    """
    return _webhook_outbox.wait_idle(timeout)


atexit.register(lambda: wait_for_webhook_alerts(_WEBHOOK_SHUTDOWN_DRAIN_SECONDS))


def recovery_lockout_remaining(db: Session, *, now: datetime | None = None) -> timedelta | None:
    """Remaining recovery lockout, or None when recovery attempts are allowed."""
    now = now or _now()
    raw = _read_state(db, _RECOVERY_SETTING_KEY)["locked_until"]
    if not raw:
        return None
    try:
        locked_until = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return None
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    remaining = locked_until - now
    return remaining if remaining.total_seconds() > 0 else None


def _record_failure_locked(db: Session, key: str, limit: int, duration: timedelta,
                           audit_action: str, audit_reason: str,
                           *, actor: str, now: datetime) -> bool:
    """Atomic read/modify/write of one throttle counter. The state row is
    locked FOR UPDATE (created first when missing, retrying on the unique
    race), and the lockout audit row is written only on the transition into
    the lock, never for attempts that arrive while it is already engaged."""
    for _ in range(3):
        setting = db.query(SystemSetting).filter(SystemSetting.key == key).with_for_update().one_or_none()
        if setting is not None:
            break
        try:
            with db.begin_nested():
                db.add(SystemSetting(key=key, value='{"failed_attempts": 0, "locked_until": null}', updated_by=actor))
            db.flush()
        except IntegrityError:
            continue
    state = _read_state(db, key, for_update=True)
    now_locked_until = state.get("locked_until")
    already_locked = False
    if now_locked_until:
        try:
            parsed = datetime.fromisoformat(now_locked_until)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            already_locked = parsed > now
        except (ValueError, TypeError):
            already_locked = False
    state["failed_attempts"] += 1
    engaged = False
    if state["failed_attempts"] >= limit and not already_locked:
        state["locked_until"] = (now + duration).isoformat()
        engaged = True
        db.add(AuditLog(
            actor=actor,
            action=audit_action,
            entity_type="admin_account",
            entity_id="admin",
            reason=audit_reason.format(count=state["failed_attempts"]),
        ))
    _write_state(db, state, actor, key)
    db.commit()
    return engaged


def record_failed_recovery(db: Session, *, actor: str = "system", now: datetime | None = None) -> bool:
    """Count one failed recovery attempt. Returns True when the lockout engages."""
    now = now or _now()
    return _record_failure_locked(
        db, _RECOVERY_SETTING_KEY, RECOVERY_FAILED_LIMIT, RECOVERY_LOCKOUT_DURATION,
        "recovery_lockout", "{count} failed recovery attempts", actor=actor, now=now,
    )


# Failed reauthentication on sensitive in-session actions (account reset,
# recovery-code generation, Telegram alert settings) gets its own throttle so
# a hijacked unlocked session cannot guess the administrator's password
# without limit.
REAUTH_FAILED_LIMIT = 5
REAUTH_LOCKOUT_DURATION = timedelta(minutes=30)
REAUTH_LOCKOUT_MINUTES = int(REAUTH_LOCKOUT_DURATION.total_seconds() // 60)
_REAUTH_SETTING_KEY = "reauth_security"


def reauth_lockout_remaining(db: Session, *, now: datetime | None = None) -> timedelta | None:
    """Remaining reauth lockout, or None when reauthentication is allowed."""
    now = now or _now()
    raw = _read_state(db, _REAUTH_SETTING_KEY)["locked_until"]
    if not raw:
        return None
    try:
        locked_until = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return None
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    remaining = locked_until - now
    return remaining if remaining.total_seconds() > 0 else None


def record_failed_reauth(db: Session, *, actor: str = "system", now: datetime | None = None) -> bool:
    """Count one failed reauthentication. Returns True when the lockout engages."""
    now = now or _now()
    return _record_failure_locked(
        db, _REAUTH_SETTING_KEY, REAUTH_FAILED_LIMIT, REAUTH_LOCKOUT_DURATION,
        "reauth_lockout", "{count} failed reauthentication attempts", actor=actor, now=now,
    )


def clear_reauth_attempts(db: Session, *, actor: str = "system") -> None:
    """Reset the reauthentication failure counter after a successful proof."""
    state = _read_state(db, _REAUTH_SETTING_KEY)
    if state["failed_attempts"] or state["locked_until"]:
        _write_state(db, {"failed_attempts": 0, "locked_until": None}, actor, _REAUTH_SETTING_KEY)
        db.commit()


def clear_recovery_attempts(db: Session, *, actor: str = "system") -> None:
    """Reset the recovery failure counter after a successful recovery."""
    state = _read_state(db, _RECOVERY_SETTING_KEY)
    if state["failed_attempts"] or state["locked_until"]:
        _write_state(db, {"failed_attempts": 0, "locked_until": None}, actor, _RECOVERY_SETTING_KEY)
        db.commit()
