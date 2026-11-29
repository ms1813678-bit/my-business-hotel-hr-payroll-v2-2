"""Device side of sync, part P1 (build order item 5): pair, build a push from the device's own change log, send it, read
the answer. Service code only: no screen, no route, no migration, no background loop.

The transport is injected (a callable), so tests drive the real main routes in one process and a real install passes
`urllib_transport(base_url)`. Everything the device must remember between runs lives in `DeviceState`, which the caller
stores (writer default: a small JSON file next to the .env; not a table, because a table needs a migration).

Rules kept here (writer defaults unless marked):
- One push is one session; nothing is marked as sent unless main answers "applied" (rule 6, all or nothing).
- An answer that is not "applied" leaves the counter where it was, so the next push resends the same rows.
- Answers are read into a short result that holds a reason and counters, never a field value.
- The token and the pairing code are never put in a result, an error text or a log line.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

from sqlalchemy import select

from app.models import SyncChangeLog

PROTOCOL_VERSION = 1
VALID_ROLES = ("system_admin", "finance", "assistant_manager")
MAX_ROWS = 1000          # same cap as POST /sync/push
APPLIED, RETURNED, REFUSED, BLOCKED, UNAUTHORIZED, NETWORK = (
    "applied", "returned", "refused", "blocked", "unauthorized", "network")


ATTENTION_KINDS = (RETURNED, REFUSED, BLOCKED, UNAUTHORIZED)


class DeviceClientError(ValueError):
    """A local misuse or a pairing failure. The text never carries the code or the token."""


@dataclass
class DeviceState:
    device_id: str
    role: str
    token: str
    main_epoch: str | None = None
    last_synced_counter: int = 0
    last_main_seq: int = 0
    # The last push answer that needs a person (returned, refused, blocked, unauthorized): shown by `status` so a stuck
    # device says why. Cleared by an applied push and by a new pairing. Writer default; no text, codes only.
    last_push_kind: str | None = None
    last_push_reason: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "DeviceState":
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) - set(cls.__dataclass_fields__):
            raise DeviceClientError("device state file is not in the expected form")
        try:
            state = cls(**data)
        except TypeError:
            raise DeviceClientError("device state file is not in the expected form") from None
        ok = (isinstance(state.device_id, str) and state.device_id
              and isinstance(state.token, str) and state.token
              and state.role in VALID_ROLES
              and (state.main_epoch is None or isinstance(state.main_epoch, str))
              and type(state.last_synced_counter) is int and state.last_synced_counter >= 0
              and type(state.last_main_seq) is int and state.last_main_seq >= 0
              and (state.last_push_kind is None or state.last_push_kind in ATTENTION_KINDS)
              and (state.last_push_reason is None or (isinstance(state.last_push_reason, str)
                                                      and re.fullmatch(r"[a-z0-9_]{1,60}", state.last_push_reason)))
              and (state.last_push_reason is None or state.last_push_kind is not None))
        if not ok:
            raise DeviceClientError("device state file is not in the expected form")
        return state

    def __repr__(self):  # never print the token
        return f"DeviceState(device_id={self.device_id!r}, role={self.role!r}, last_synced_counter={self.last_synced_counter})"


@dataclass(frozen=True)
class PushResult:
    kind: str
    reason: str | None = None
    sent_rows: int = 0
    last_counter: int | None = None
    conflicts: int = 0


def urllib_transport(base_url: str, *, timeout: float = 30.0):
    """Stdlib HTTP transport: transport(method, path, json_body=None, params=None, headers=None) -> (status, dict).
    Only http and https are accepted. Pinned-key TLS is a later patch (P6); until then use it on a trusted LAN only."""
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise DeviceClientError("main address must start with http:// or https://")
    root = base_url.rstrip("/")

    def call(method, path, json_body=None, params=None, headers=None):
        url = root + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = None if json_body is None else json.dumps(json_body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:   # noqa: S310 (scheme checked above)
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read() or b"{}")
            except ValueError:
                return exc.code, {}
    return call


def _auth(state: DeviceState) -> dict:
    return {"X-Sync-Device": state.device_id, "Authorization": "Bearer " + state.token}


def pair(transport, *, slot: str, code: str, device_id: str) -> DeviceState:
    """Redeem the one-time code the administrator typed into main. Any failure raises one fixed message."""
    status, body = transport("POST", "/sync/pairing/redeem", json_body={"slot": slot, "code": code, "device_id": device_id})
    if status != 200 or not isinstance(body, dict) or not body.get("token") or body.get("device_id") != device_id:
        raise DeviceClientError("pairing failed")
    return DeviceState(device_id=device_id, role=str(body.get("role")), token=body["token"],
                       main_epoch=body.get("main_epoch"))


@dataclass
class PendingPairing:
    """A RE-pairing that main parked until the administrator approves it (Mo Q19). Holds the device's own token (main only
    ever saw its hash) and the fingerprint to compare with the main screen. Stored by the caller; never printed."""
    slot: str
    device_id: str
    token: str
    fingerprint: str

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "PendingPairing":
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) != set(cls.__dataclass_fields__) or \
                not all(isinstance(v, str) and v for v in data.values()):
            raise DeviceClientError("pending pairing file is not in the expected form")
        return cls(**data)

    def __repr__(self):
        return f"PendingPairing(slot={self.slot!r}, device_id={self.device_id!r})"


def start_pairing(transport, *, slot: str, code: str, device_id: str):
    """Redeem the code. Returns a DeviceState (first pairing: main made the token) or a PendingPairing (a re-pairing waits
    for the administrator). The device always sends the hash of its own fresh token; main uses it only for a re-pairing."""
    from app.sync_pairing import fingerprint
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    status, body = transport("POST", "/sync/pairing/redeem", json_body={
        "slot": slot, "code": code, "device_id": device_id,
        "token_hash": token_hash})
    if status == 202 and isinstance(body, dict) and body.get("status") == "pending":
        return PendingPairing(slot=slot, device_id=device_id, token=token, fingerprint=fingerprint(slot, device_id, code, token_hash))
    if status != 200 or not isinstance(body, dict) or not body.get("token") or body.get("device_id") != device_id:
        raise DeviceClientError("pairing failed")
    return DeviceState(device_id=device_id, role=str(body.get("role")), token=body["token"], main_epoch=body.get("main_epoch"))


def finish_pairing(transport, pending: PendingPairing):
    """One poll. Returns 'pending' or a DeviceState (approved: the token is the device's own). Anything else is the one
    generic failure (rejected, expired, unknown)."""
    status, body = transport("POST", "/sync/pairing/status", json_body={
        "slot": pending.slot, "device_id": pending.device_id, "token": pending.token})
    if status == 202:
        return "pending"
    if status != 200 or not isinstance(body, dict) or body.get("device_id") != pending.device_id:
        raise DeviceClientError("pairing failed")
    return DeviceState(device_id=pending.device_id, role=str(body.get("role")), token=pending.token,
                       main_epoch=body.get("main_epoch"))


def build_push_body(db, state: DeviceState, *, limit: int = MAX_ROWS) -> dict:
    """The device's own log rows after the last counter main applied, oldest first, in main's request shape."""
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        raise DeviceClientError("limit must be 1 to %d" % MAX_ROWS)
    rows = db.scalars(select(SyncChangeLog).where(
        SyncChangeLog.origin_device_id == state.device_id,
        SyncChangeLog.origin_counter > state.last_synced_counter)
        .order_by(SyncChangeLog.origin_counter).limit(limit)).all()
    return {"protocol_version": PROTOCOL_VERSION, "device_epoch": state.main_epoch,
            "device_last_synced_counter": state.last_synced_counter,
            "rows": [{"origin_device_id": r.origin_device_id, "origin_counter": r.origin_counter,
                      "prev_hash": r.prev_hash, "row_hash": r.row_hash, "op": r.op, "entity": r.entity, "uid": r.uid,
                      "field": r.field, "old_value": r.old_value, "new_value": r.new_value,
                      "local_time": r.local_time, "restore_epoch": r.restore_epoch} for r in rows]}


def send_push(transport, state: DeviceState, body: dict) -> PushResult:
    """Send one session. Updates `state` only on 'applied'. An empty session is not sent."""
    rows = body["rows"]
    if not rows:
        return PushResult(APPLIED, "nothing_to_send", 0, state.last_synced_counter)
    try:
        status, answer = transport("POST", "/sync/push", json_body=body, headers=_auth(state))
    except (OSError, urllib.error.URLError):
        return PushResult(NETWORK, "network_error", len(rows))
    answer = answer if isinstance(answer, dict) else {}
    outcome, reason = answer.get("outcome"), answer.get("reason")
    if status == 200 and outcome == APPLIED:
        last = answer.get("last_counter")
        if type(last) is not int or last < state.last_synced_counter:
            return PushResult(REFUSED, "answer_not_understood", len(rows))
        state.last_synced_counter = last
        # The device never adopts an epoch from a push answer: only an explicit rebaseline after the administrator's
        # restore decision may change it (rule 9, later patch), so a restored main cannot be followed silently.
        found = answer.get("conflicts")
        return PushResult(APPLIED, None, len(rows), last, len(found) if isinstance(found, list) else int(found or 0))
    if status == 401:
        return PushResult(UNAUTHORIZED, "unauthorized", len(rows))
    if status == 200 and outcome == RETURNED:
        return PushResult(RETURNED, reason, len(rows))
    if status == 409 or outcome == "blocked":
        return PushResult(BLOCKED, reason, len(rows))
    return PushResult(REFUSED, reason or "not_acceptable", len(rows))


def note_push(state: DeviceState, res: PushResult) -> None:
    """Remember why the device is stuck. Applied clears it; a network error changes nothing; a main that only repeats
    'returned_pending' keeps the original returned reason (that answer says a returned session is still waiting)."""
    if res.kind == APPLIED:
        state.last_push_kind = state.last_push_reason = None
    elif res.kind == NETWORK:
        return
    elif res.kind == BLOCKED and res.reason == "returned_pending" and state.last_push_kind == RETURNED:
        return
    else:
        reason = res.reason if isinstance(res.reason, str) and re.fullmatch(r"[a-z0-9_]{1,60}", res.reason) else None
        state.last_push_kind, state.last_push_reason = res.kind, reason


def push_once(transport, db, state: DeviceState, *, limit: int = MAX_ROWS) -> PushResult:
    return send_push(transport, state, build_push_body(db, state, limit=limit))
