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
import http.client
import ipaddress
import json
import re
import secrets
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

from sqlalchemy import select

from app.models import SyncChangeLog
from app.sync_tls import normalize_pin, pin_matches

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
    # The permission definition the last applied answer was built from (app.sync_visibility.scope_version). When main
    # sends a different one, rows this device never received were filtered out in between, and the sync screen asks the
    # manager for a full refresh instead of leaving the device quietly short of a column (9 Dec 2026).
    scope_version: str | None = None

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
    # What main said in its own words when it named one, and which row it named: the device page prints main's sentence
    # when it has one (it is the most exact answer) and otherwise a sentence of its own (16 Dec 2026).
    detail: str | None = None
    record: tuple[str, str] | None = None


class PinMismatch(OSError):
    """The server's certificate is not the pinned one. Raised before anything is sent. An OSError, so every caller treats it as
    'main not reachable' and changes nothing; the transport also writes one fixed line to stderr."""


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def urllib_transport(base_url: str, *, pin: str | None = None, timeout: float = 30.0):
    """Stdlib transport: transport(method, path, json_body=None, params=None, headers=None) -> (status, dict). No redirects.
    https needs `pin` (see app/sync_tls.py): the server certificate must match it, checked right after the handshake and
    BEFORE any byte of the request, token included, is sent. Names and certificate authorities are not trusted. Plain http is
    allowed to this computer only (localhost, 127.x, ::1): there is no plain fallback to another machine (B4)."""
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise DeviceClientError("main address must start with http:// or https://")
    secure = parts.scheme == "https"
    if secure and (pin is None or normalize_pin(pin) != pin):
        raise DeviceClientError("a main key fingerprint is required for https")
    if not secure and not _is_loopback(parts.hostname):
        raise DeviceClientError("plain http is allowed only on this computer; use https with the key fingerprint")
    if not secure and pin is not None:
        raise DeviceClientError("a key fingerprint belongs to an https address")
    root = base_url.rstrip("/")
    host, port = parts.hostname, parts.port

    def connection():
        if not secure:
            return http.client.HTTPConnection(host, port, timeout=timeout)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE          # identity is the pin, not a name or an authority
        context.minimum_version = ssl.TLSVersion.TLSv1_2

        class Pinned(http.client.HTTPSConnection):
            def connect(self):
                super().connect()
                der = self.sock.getpeercert(binary_form=True)
                if not pin_matches(pin, der):
                    self.close()
                    sys.stderr.write("main key does not match the pinned fingerprint; nothing was sent\n")
                    raise PinMismatch("main key does not match the pinned fingerprint")
        return Pinned(host, port, timeout=timeout, context=context)

    def call(method, path, json_body=None, params=None, headers=None):
        target = urllib.parse.urlsplit(root).path + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = None if json_body is None else json.dumps(json_body).encode("utf-8")
        conn = connection()
        try:
            conn.request(method, target, body=data, headers={"Content-Type": "application/json", **(headers or {})})
            resp = conn.getresponse()
            raw = resp.read()
            status = resp.status
        except http.client.HTTPException as exc:
            raise OSError("bad answer from main") from exc
        finally:
            conn.close()
        try:
            return status, json.loads(raw or b"{}")
        except ValueError:
            return status, {}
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


class DeviceIdInUse(DeviceClientError):
    """Instinct refused the id because an older device already pushed under it. The sentence is main's own wording."""

    def __init__(self, sentence):
        super().__init__("pairing refused: device id in use")
        self.sentence = sentence


def start_pairing(transport, *, slot: str, code: str, device_id: str, last_counter: int = 0):
    """Redeem the code. Returns a DeviceState (first pairing: main made the token) or a PendingPairing (a re-pairing waits
    for the administrator). The device always sends the hash of its own fresh token; main uses it only for a re-pairing."""
    from app.sync_pairing import fingerprint
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    status, body = transport("POST", "/sync/pairing/redeem", json_body={
        "slot": slot, "code": code, "device_id": device_id,
        "token_hash": token_hash, "last_counter": int(last_counter or 0)})
    if status == 409 and isinstance(body, dict) and body.get("status") == "device_id_in_use":
        raise DeviceIdInUse(str(body.get("detail") or ""))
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


def _record_snapshots(db, rows):
    """uid -> this device's whole copy of every record the session touches, encoded like a change value.

    The device cannot know which of its rows main will refuse as an edit on a record main deleted, so every record the
    session touches travels with its whole copy. Instinct keeps it with the conflict, and an accepted undelete rebuilds the
    record from it (9 Dec 2026, decision (c)). A record this device does not hold is left out: there is nothing
    to send, and the accept stays closed with a clear reason instead of rebuilding half a record.
    """
    from app.snapshot_codec import SnapshotCodecError, encode_snapshot
    from app.sync_uid import ENTITIES
    from app.sync_journal_hook import _loggable
    out = {}
    for r in rows:
        entity, uid = r.entity, r.uid
        if uid in out or entity not in ENTITIES:
            continue
        model = ENTITIES[entity]
        obj = db.scalar(select(model).where(model.sync_uid == uid))
        if obj is None:
            continue
        values = {}
        for column in _loggable(entity):
            value = getattr(obj, column, None)
            if value is not None:
                values[column] = value
        if not values:
            continue
        try:
            out[uid] = encode_snapshot(entity, uid, values).decode("utf-8")
        except SnapshotCodecError:
            continue   # a record whose values the codec refuses travels without a copy, and the accept stays closed
    return out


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
            "record_snapshots": _record_snapshots(db, rows),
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
    detail = answer.get("detail") if isinstance(answer.get("detail"), str) else None
    record = None
    counter = answer.get("origin_counter")
    if type(counter) is int:
        for row in rows:
            if row.get("origin_counter") == counter:
                record = (row.get("entity"), row.get("field"))
                break
    if status == 401:
        return PushResult(UNAUTHORIZED, "unauthorized", len(rows), detail=detail, record=record)
    if status == 200 and outcome == RETURNED:
        return PushResult(RETURNED, reason, len(rows), detail=detail, record=record)
    if status == 409 or outcome == "blocked":
        # A 409 is a refusal by main too (a restore guard, a repair in progress, a value the database rejected): the
        # person at the device has to see why just as much as for a 422 (16 Dec 2026).
        return PushResult(BLOCKED, reason, len(rows), detail=detail, record=record)
    return PushResult(REFUSED, reason or "not_acceptable", len(rows), detail=detail, record=record)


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
