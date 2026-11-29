"""Shared background outbox for login alerts (Telegram and webhook).

Technical defaults, written by the implementer, NOT decisions by the owner:
- Login never waits for the network: callers only queue; one daemon worker delivers.
- The waiting queue is bounded (newest dropped when full) and so is the retry list.
- A failed try that may fix itself (network error, timeout, HTTP 429 or 5xx) is tried again after
  RETRY_DELAYS seconds (5 tries in total within five minutes, see below). Other failures (bad token,
  wrong chat, HTTP 4xx) are not retried. A new alert is always delivered before a due retry.
- Retries wait in memory only. A process exit loses them; the exit drain covers first tries only.
- A retried alert keeps the text it was built with (the true event time). After a timeout it may arrive
  twice. Nothing here logs a token, a chat id, a URL or an alert text.
"""
from __future__ import annotations

import collections
import logging
import queue
import threading
import time
from typing import Callable

OK, RETRY, DROP = "ok", "retry", "drop"
QUEUE_LIMIT = 50
# Mo, Sun 29 Nov 2026 01:56:28 EET, WhatsApp reply (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUyQUZGMTY2RjM1NkNBMjA1RDNBNzM1NERDMzhEQjEA)
# to the 01:27:30 question about failed alerts: "5 خلال خمس دقائق" = 5 attempts within five minutes.
# Reading used here (implementer's, to be confirmed): 5 tries IN TOTAL, the first one included. Tries start at
# 0, 15, 60, 150 and 270 s. Each try is capped at 5 s (Telegram) or 3 s (webhook), so the last try ends
# before 290 s, inside the five minutes.
RETRY_DELAYS: tuple[float, ...] = (15.0, 45.0, 90.0, 120.0)  # waits after tries 1, 2, 3 and 4

_log = logging.getLogger("app.alerts")


class Outbox:
    def __init__(self, name: str, deliver: Callable[[object], str], *, limit: int = QUEUE_LIMIT):
        self.name = name
        self._deliver = deliver
        self._limit = limit
        self._cond = threading.Condition()
        self._new: collections.deque = collections.deque()
        self._retry: list[tuple[float, int, object, int]] = []  # (due, seq, item, tries_done)
        self._seq = 0
        self._busy = False
        self.thread: threading.Thread | None = None

    # -- producer side -------------------------------------------------------------------------
    def put_nowait(self, item) -> None:
        """Queue an item; raises queue.Full when the waiting queue is full. Never blocks."""
        with self._cond:
            if len(self._new) >= self._limit:
                raise queue.Full
            self._new.append(item)
            self._ensure_worker_locked()
            self._cond.notify_all()

    def ensure_worker(self) -> None:
        with self._cond:
            self._ensure_worker_locked()

    def _ensure_worker_locked(self) -> None:
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, name=self.name, daemon=True)
            self.thread.start()

    # -- state ---------------------------------------------------------------------------------
    @property
    def unfinished_tasks(self) -> int:
        """First tries still waiting or running. Pending retries are NOT counted (see pending_retries)."""
        with self._cond:
            return len(self._new) + (1 if self._busy else 0)

    def pending_retries(self) -> int:
        with self._cond:
            return len(self._retry)

    def wait_idle(self, timeout: float = 10.0) -> bool:
        end = time.monotonic() + timeout
        with self._cond:
            while self._new or self._busy:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(min(left, 0.05))
        return True

    def reset(self) -> None:
        """Forget waiting retries (test isolation)."""
        with self._cond:
            self._retry.clear()
            self._cond.notify_all()

    # -- worker --------------------------------------------------------------------------------
    def _next(self):
        with self._cond:
            while True:
                if self._new:
                    item, tries = self._new.popleft(), 0
                    break
                now = time.monotonic()
                due = [r for r in self._retry if r[0] <= now]
                if due:
                    entry = min(due)
                    self._retry.remove(entry)
                    item, tries = entry[2], entry[3]
                    break
                self._cond.wait(max(0.0, min(r[0] for r in self._retry) - now) if self._retry else None)
            self._busy = True
        return item, tries

    def _loop(self) -> None:
        while True:
            item, tries = self._next()
            try:
                try:
                    result = self._deliver(item)
                except Exception:  # noqa: BLE001 - alerting must never kill the worker
                    result = DROP
                tries += 1
                if result == RETRY:
                    delays = RETRY_DELAYS
                    with self._cond:
                        if tries <= len(delays) and len(self._retry) < self._limit:
                            self._seq += 1
                            self._retry.append((time.monotonic() + delays[tries - 1], self._seq, item, tries))
                        else:
                            _log.warning("%s alert dropped after %d tries", self.name, tries)
                elif result == DROP:
                    _log.warning("%s alert dropped (not retryable)", self.name)
            finally:
                with self._cond:
                    self._busy = False
                    self._cond.notify_all()
