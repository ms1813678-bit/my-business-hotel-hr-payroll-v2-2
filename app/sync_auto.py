"""Step 2 of device sync (group B2, source: lead's relay): the sync-now button and an automatic sync every 30 minutes,
08:00 to 18:00 Cairo time, only on a secondary device, only while main answers. Outside those hours: the button only.

Sync needs PostgreSQL: the program runs on PostgreSQL on this computer only, SQLite is for the tests, and device
sync (locks, ordering, retries) is only proven on PostgreSQL.

One function does the work for the CLI, the button and the timer (sync_device_cli.sync_cycle). Writer defaults, Mo not asked:
- Slots are the :00 and :30 marks from 08:00 to 18:00 inclusive, Cairo clock, every day of the week. The timer looks at the clock every
  minute; a slot runs once, and one missed while the computer slept still runs if it is under 30 minutes old.
- 'Only while main is reachable': the run is attempted; an unreachable main is a network answer, changes nothing and waits for
  the next slot. There is no separate probe.
- Runs never overlap (one lock); a press while a run is going answers 'busy' and starts nothing.
- The last-result record lives in memory only; after a restart the page says nothing has run yet.
"""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.models import AuditLog, SyncChangeLog
from app.sync_device_client import (APPLIED, BLOCKED, NETWORK, REFUSED, RETURNED, UNAUTHORIZED,
                                    DeviceClientError, urllib_transport)
from app.sync_device_cli import Setup, _check_settings, _load_all, _save, _state_path, _transport, sync_cycle

CAIRO = ZoneInfo("Africa/Cairo")
INTERVAL_MINUTES = 30
FIRST_HOUR = 8
LAST_HOUR = 18


def is_slot(local: datetime) -> bool:
    minutes = local.hour * 60 + local.minute
    return minutes % INTERVAL_MINUTES == 0 and FIRST_HOUR * 60 <= minutes <= LAST_HOUR * 60 and local.second == 0


def next_slot(now: datetime) -> datetime:
    """The first slot strictly after `now` (an aware datetime), as an aware Cairo datetime."""
    local = now.astimezone(CAIRO).replace(second=0, microsecond=0)
    candidate = local - timedelta(minutes=local.minute % INTERVAL_MINUTES) + timedelta(minutes=INTERVAL_MINUTES)
    for _ in range(2 * 24 * 60 // INTERVAL_MINUTES + 2):
        if is_slot(candidate):
            return candidate
        candidate += timedelta(minutes=INTERVAL_MINUTES)
    raise AssertionError("no slot found")   # pragma: no cover


def latest_slot(now: datetime) -> datetime:
    """The most recent slot at or before `now` (aware), as an aware Cairo datetime."""
    local = now.astimezone(CAIRO).replace(second=0, microsecond=0)
    candidate = local - timedelta(minutes=local.minute % INTERVAL_MINUTES)
    for _ in range(2 * 24 * 60 // INTERVAL_MINUTES + 2):
        if is_slot(candidate):
            return candidate
        candidate -= timedelta(minutes=INTERVAL_MINUTES)
    raise AssertionError("no slot found")   # pragma: no cover


def due_slot(now: datetime, last_slot: datetime | None) -> datetime | None:
    """The slot to run now, or None. A slot is due once its time has come and it has not been run; a slot missed while the computer
    slept still runs, once, if it is less than one interval old (so a resume at 10:47 runs the 10:30 slot, a resume at 20:00 runs
    nothing). `last_slot` is the marker of the last slot attempted, whatever the outcome."""
    slot = latest_slot(now)
    if now.astimezone(CAIRO) - slot >= timedelta(minutes=INTERVAL_MINUTES):
        return None
    if last_slot is not None and slot <= last_slot:
        return None
    return slot


class SyncRunner:
    def __init__(self, settings, env, session_factory, transport_factory=urllib_transport, clock=None):
        self.settings, self.env, self.session_factory, self.transport_factory = settings, env, session_factory, transport_factory
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self.last_kind = None        # applied, partial, refused, network, attention, setup, busy
        self.last_reason = None      # why a refused push was refused (a code), for the page to name
        self.last_detail = None      # main's own sentence for that refusal, when it sent one
        self.last_record = None      # (entity, field) of the row main named, when it named one
        self.last_ok = None          # aware datetime of the last applied sync
        self.last_at = None
        self.last_slot = latest_slot(self.clock())   # a start at 10:12 does not run the 10:00 slot

    def run_once(self):
        """One sync. Returns 'applied', 'partial', 'refused', 'network', 'attention', 'setup' or 'busy'. Never raises,
        never prints.

        A pull that applies counts as a sync: the pull only runs after the push applied, so that is the 'applied' answer,
        which is the one that moves the last-successful-sync time. 'partial' is the case decision 16 names: the data was
        sent but the updates could not be received, so it is not counted as a successful sync.
        """
        if not self._lock.acquire(blocking=False):
            return "busy"
        try:
            kind = self._run()
            self.last_kind, self.last_at = kind, self.clock()
            if kind == "applied":
                self.last_ok = self.last_at
            if kind != "refused":
                self.last_reason = self.last_detail = self.last_record = None
            return kind
        finally:
            self._lock.release()

    def _run(self):
        try:
            _check_settings(self.settings)
            path = _state_path(self.env)
            state, url, pin = _load_all(path)
            if state.device_id != self.settings.sync_device_id:
                return "setup"
            transport = _transport(self.transport_factory, url, pin)
            code, results = sync_cycle("sync", path, state, url, pin, transport, self.session_factory)
        except (Setup, DeviceClientError):
            return "setup"
        except Exception:   # a local database or file problem: one fixed answer, no text
            return "attention"
        push = results.get("push") or {}
        pull = results.get("pull") or {}
        if push.get("kind") in (REFUSED, BLOCKED, RETURNED, UNAUTHORIZED):
            # Main refused this session (422), stopped it (409: restore guard, repair in progress, a value the database
            # rejected), returned it as a change this device may not make, or refused the device itself (401, it has to
            # be paired again). All of them need a person, and all of them now carry the reason: a generic "tell the
            # manager" told nobody what was wrong (16 Dec 2026).
            self.last_reason = push.get("reason")
            self.last_detail = push.get("detail")
            record = push.get("record")
            self.last_record = tuple(record) if isinstance(record, (list, tuple)) and len(record) == 2 else None
            return "refused"
        if code == 0:
            return "applied"
        if push.get("kind") == APPLIED and pull and pull.get("kind") != APPLIED:
            # Decision 16: what went up arrived, what was due down did not. Its own answer, not a plain failure.
            return "partial"
        kinds = [r.get("kind") for r in results.values()]
        return "network" if kinds and kinds[-1] == NETWORK else "attention"

    def refresh_scope(self):
        """The button behind the permission-definition banner: send what is pending, then ask for everything again.

        9 Dec 2026. The order is the whole point: one ordinary sync runs first, so any change written on this
        device reaches main before the cursor moves, and the manager is told nothing is lost. Only when that sync
        applied does the pull cursor go back to zero and the audit row that clears the banner get written; the next
        sync then pulls the whole definition again. A sync that did not apply changes nothing here.
        """
        kind = self.run_once()
        if kind != "applied":
            return kind
        try:
            path = _state_path(self.env)
            state, url, pin = _load_all(path)
            state.last_main_seq = 0
            _save(path, state, url, pin)
        except (Setup, DeviceClientError):
            return "setup"
        except Exception:
            return "attention"
        try:
            with self.session_factory() as db:
                db.add(AuditLog(actor="sync", action="sync_scope_refreshed", entity_type="sync_scope",
                                entity_id=self.settings.sync_device_id[:80], reason="full_refresh_requested"))
                db.commit()
        except Exception:
            return "attention"
        return "applied"

    def unsent(self):
        """How many local change rows main has not applied yet, or None when the device is not set up."""
        try:
            state, _url, _pin = _load_all(_state_path(self.env))
            with self.session_factory() as db:
                n = db.scalar(select(func.count()).select_from(SyncChangeLog).where(
                    SyncChangeLog.origin_device_id == state.device_id,
                    SyncChangeLog.origin_counter > state.last_synced_counter))
                db.rollback()
            return int(n or 0)
        except Exception:
            return None

    def snapshot(self):
        now = self.clock()
        return dict(last_ok=self.last_ok, last_kind=self.last_kind, last_reason=self.last_reason,
                    last_detail=self.last_detail, last_record=self.last_record,
                    last_at=self.last_at, unsent=self.unsent(), next_run=next_slot(now))


TICK_SECONDS = 60


async def auto_loop(runner: SyncRunner, sleep=asyncio.sleep, tick: float = TICK_SECONDS):
    """Wake every minute, run one sync off the event loop when a slot is due and not yet run, repeat. A long sleep would drift or
    skip a slot when the computer suspends; a one-minute look at the clock does not. Cancelled with the app."""
    while True:
        slot = due_slot(runner.clock(), runner.last_slot)
        if slot is not None:
            runner.last_slot = slot
            await asyncio.to_thread(runner.run_once)
        await sleep(tick)


def serves_auto_sync(settings) -> bool:
    return bool(settings.sync_enabled and settings.sync_device_role == "secondary")
