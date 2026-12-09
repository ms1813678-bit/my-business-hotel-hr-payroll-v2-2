"""Device side of sync, part P4: a command line for a secondary install. No screen, no route, no migration, no timer.

    python -m app.sync_device_cli pair --url https://MAIN:8443 --key-fingerprint XXXX-XXXX-... --slot SLOT --code-stdin
    python -m app.sync_device_cli push | pull | sync | status | rebaseline

Needs SYNC_ENABLED=true, SYNC_DEVICE_ROLE=secondary and this device's own SYNC_DEVICE_ID in .env, and the device's own
database. The credential and counters live in one state file (SYNC_DEVICE_STATE, default ./sync_device_state.json), written
atomically and, on POSIX, readable by its owner only. The pairing code is read from stdin or typed at a prompt, never from the
command line (a command line shows in process lists). Output is one JSON line with a kind and a reason code, never a value,
a code or a token. Exit codes: 0 done, 1 not applied (main said no, or the network is down), 2 wrong setup or misuse,
3 a re-pairing waits for the administrator.

Writer defaults (not Mo decisions): `sync` pushes first and pulls only if the push was applied or had nothing to send, because
a pull would overwrite a local edit that main has not accepted yet. The main address is stored in the state file at pairing.
Transport (B4): an https address needs --key-fingerprint (shown on main by `python -m app.sync_lan_server fingerprint`, 128 or
256 bits, dashes and spaces ignored). It is pinned in the state file and the device then accepts only a server whose certificate
matches it, checked before anything is sent. Plain http works to this computer only (localhost). Re-pairing the same https
address keeps the pinned fingerprint; a new address needs it typed again.

Re-pairing a revoked device needs the administrator (Mo Q18, Q19): `pair` prints kind pending and an 8-digit fingerprint
(exit 3) and keeps the device's own token in <state file>.pending (mode 0600, never printed). The administrator compares the
digits with the main screen and presses approve; then `pair --finish` (one poll, run it again until it answers) activates the
device. A rejection or an expired request answers with the one generic refusal and removes the pending file; start again with
a new code. A first pairing is unchanged: the code alone is enough.

Re-pairing: `pair` over an existing state file of the SAME device keeps that device's last_synced_counter and last_main_seq and
replaces the token, role and main address. The counter must never go back to 0: main keeps this device's old log rows, so a
device that restarts at 0 is refused as a duplicate (needs repairing-v3 on main, where redeem keeps its counters too). An
unreadable existing state file stops `pair` before any network call (exit 2), so the code is not used up and the counter is
not lost; move or fix the file first. If the new state cannot be written after main accepted the code, the code is spent: the
administrator issues a new one.

New hardware pairs under a NEW device id (rule a, writer default, Mo not yet asked): re-pairing keeps the device id, its counter
and its change-log rows, so it is only for the same machine and the same database. A replacement PC with an empty log that
reuses the old id is refused by main for good (it restarts at counter 1 while main holds rows 1..N). Use a new SYNC_DEVICE_ID, and
have the administrator revoke the old one. On Windows os.chmod is skipped: the file is only as private as its folder.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import tempfile
from dataclasses import asdict, replace

from sqlalchemy.exc import SQLAlchemyError

from app.sync_device_client import (APPLIED, DeviceClientError, DeviceIdInUse, DeviceState, PendingPairing, finish_pairing,
                                    note_push, push_once, start_pairing, urllib_transport)
from app.sync_device_pull import pull_once
from app.sync_tls import normalize_pin
from app.sync_device_rebaseline import REBASELINED, NOT_NEEDED, rebaseline_once

DEFAULT_STATE = "sync_device_state.json"


class Setup(Exception):
    """Wrong setup or misuse. The text is fixed and safe to print."""


def _state_path(env):
    return env.get("SYNC_DEVICE_STATE") or DEFAULT_STATE


def _save(path, state, url, pin=None):
    data = json.loads(state.to_json())
    data["url"] = url
    if pin is not None:
        data["pin"] = pin       # main's key fingerprint (public), pinned at pairing (B4)
    _write_json(path, data)


def _pending_path(path):
    return path + ".pending"


def _write_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".sync_state_")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(data, sort_keys=True))
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _load(path):
    return _load_all(path)[:2]


def _load_all(path):
    """(state, url, pin or None)."""
    try:
        with open(path) as handle:
            data = json.loads(handle.read())
        if not isinstance(data, dict):
            raise ValueError
        url = data.pop("url")
        pin = data.pop("pin", None)
        if not isinstance(url, str) or (pin is not None and normalize_pin(pin) != pin):
            raise ValueError
        return DeviceState.from_json(json.dumps(data)), url, pin
    except FileNotFoundError:
        raise Setup("not_paired") from None
    except (ValueError, KeyError, TypeError, OSError, DeviceClientError):
        raise Setup("state_file_unreadable") from None


def _check_settings(settings):
    if not settings.sync_enabled or settings.sync_device_role != "secondary":
        raise Setup("not_a_secondary_device")


def _transport(factory, url, pin=None):
    try:
        return factory(url) if pin is None else factory(url, pin=pin)
    except (DeviceClientError, ValueError, OSError):
        raise Setup("main_address_invalid") from None


def _ask_code(stdin, from_stdin):
    if from_stdin:
        return stdin.readline().strip()
    if hasattr(stdin, "isatty") and stdin.isatty():
        return getpass.getpass("Pairing code: ").strip()      # hidden while typed
    return input("Pairing code: ").strip()


def _old_all(path):
    """(state, url, pin) of this device's existing state file, or (None, None, None). An unreadable one stops the command."""
    try:
        return _load_all(path)
    except Setup as exc:
        if str(exc) != "not_paired":
            raise
        return None, None, None


def _old_state(path):
    """The existing state file of this device, or None when there is none. An unreadable one stops the command."""
    try:
        return _load(path)[0]
    except Setup as exc:
        if str(exc) != "not_paired":
            raise
        return None


def _pin_for(args_fp, url, old_url, old_pin):
    """The key fingerprint to pin for this address (B4). https needs one: the typed fingerprint, or, when re-pairing the SAME
    address, the one already pinned. http carries none (the real transport allows it to this computer only)."""
    https = url.lower().startswith("https://")
    if args_fp is not None:
        pin = normalize_pin(args_fp)
        if pin is None:
            raise Setup("key_fingerprint_invalid")
        if not https:
            raise Setup("key_fingerprint_needs_https")
        return pin
    if not https:
        return None
    if old_pin is not None and old_url == url:
        return old_pin
    raise Setup("key_fingerprint_required")


def _activate(path, state, old, url, pin=None):
    if old is not None and old.device_id == state.device_id:
        state = replace(state, last_synced_counter=old.last_synced_counter, last_main_seq=old.last_main_seq)
    try:
        _save(path, state, url, pin)
    except OSError:
        raise Setup("state_file_not_writable") from None
    return state


def _pair(args, path, settings, transport_factory, stdin, out):
    pending_path = _pending_path(path)
    if args.finish:
        try:
            with open(pending_path) as handle:
                data = json.loads(handle.read())
            url = data.pop("url")
            pin = data.pop("pin", None)
            pending = PendingPairing.from_json(json.dumps(data))
            if not isinstance(url, str) or pending.device_id != settings.sync_device_id or \
                    (pin is not None and normalize_pin(pin) != pin):
                raise ValueError
        except FileNotFoundError:
            raise Setup("no_pending_pairing") from None
        except (ValueError, KeyError, TypeError, OSError, DeviceClientError):
            raise Setup("pending_file_unreadable") from None
        transport = _transport(transport_factory, url, pin)
        old = _old_state(path)
        try:
            answer = finish_pairing(transport, pending)
        except DeviceClientError:
            os.unlink(pending_path)       # rejected, expired or unknown: the request is dead, start again with a new code
            _say(out, cmd="pair", kind="refused", reason="pairing_failed")
            return 1
        except OSError:
            _say(out, cmd="pair", kind="network", reason="network_error")   # main unreachable: keep waiting
            return 1
        if answer == "pending":
            _say(out, cmd="pair", kind="pending", fingerprint=pending.fingerprint)
            return 3
        state = _activate(path, answer, old, url, pin)
        os.unlink(pending_path)
        _say(out, cmd="pair", kind=APPLIED, device_id=state.device_id, role=state.role)
        return 0
    if args.url is None or args.slot is None:
        raise Setup("url_and_slot_required")
    old, old_url, old_pin = _old_all(path)
    pin = _pin_for(args.key_fingerprint, args.url, old_url, old_pin)
    transport = _transport(transport_factory, args.url, pin)
    code = _ask_code(stdin, args.code_stdin)
    if not code:
        raise Setup("code_required")
    try:
        result = start_pairing(transport, slot=args.slot, code=code, device_id=settings.sync_device_id,
                               last_counter=(old.last_synced_counter if old else 0))
    except DeviceIdInUse as refusal:
        # The id is spent on main: a device that starts at counter 1 would replay rows main has applied. Pick a new id.
        _say(out, cmd="pair", kind="refused", reason="device_id_in_use", message=refusal.sentence)
        return 1
    except DeviceClientError:
        _say(out, cmd="pair", kind="refused", reason="pairing_failed")
        return 1
    except OSError:
        # The main computer is not reachable: its server is closed, or the certificate is not the pinned one. This is the
        # ordinary hotel case (the laptop tries to pair while main is off), and it must read as a network problem, not
        # as a Python traceback (Main, 9 Dec 2026). Same shape as the --finish branch above.
        _say(out, cmd="pair", kind="network", reason="network_error")
        return 1
    if isinstance(result, PendingPairing):
        try:
            _write_json(pending_path, {**json.loads(result.to_json()), "url": args.url,
                                         **({"pin": pin} if pin else {})})
        except OSError:
            raise Setup("state_file_not_writable") from None
        _say(out, cmd="pair", kind="pending", fingerprint=result.fingerprint)
        return 3
    state = _activate(path, result, old, args.url, pin)
    _say(out, cmd="pair", kind=APPLIED, device_id=state.device_id, role=state.role)
    return 0


APPLIED_WITH_CONFLICTS = "applied_with_conflicts"


def sync_cycle(cmd, path, state, url, pin, transport, session_factory):
    """push, pull or sync (push, then pull only if the push applied). One function for the CLI, the button and the timer.
    Returns (exit code, results). A refused or unreachable step changes nothing but what the step itself records."""
    code = 0
    results = {}
    if cmd in ("push", "sync"):
        with session_factory() as db:
            res = push_once(transport, db, state)
            db.rollback()   # the push only reads the local log
        note_push(state, res)
        results["push"] = asdict(res)
        _save(path, state, url, pin)   # the counter moves only on an applied answer
        if res.kind == APPLIED and res.conflicts:
            # The session applied and the counter moved, but these edits were recorded on main as conflicts and the
            # business rows kept main's values. Saying "applied" alone tells the operator the edit landed when it did not
            # (Main, 9 Dec 2026). Exit stays 0: re-sending the same rows would be wrong, and the pull still runs.
            results["push"]["kind"] = APPLIED_WITH_CONFLICTS
            results["push"]["waiting_for_admin"] = res.conflicts
        if res.kind != APPLIED:
            code = 1
    if cmd == "pull" or (cmd == "sync" and code == 0):
        res = pull_once(transport, session_factory, state)   # a fresh session per page
        results["pull"] = asdict(res)
        _save(path, state, url, pin)
        if res.kind != APPLIED:
            code = 1
    return code, results


def _say(out, **fields):
    out.write(json.dumps(fields, sort_keys=True) + "\n")


def run(argv, *, settings, env, session_factory, transport_factory=urllib_transport, stdin=None, out=None):
    out = out or sys.stdout
    stdin = stdin if stdin is not None else sys.stdin
    parser = argparse.ArgumentParser(prog="sync_device_cli", add_help=True)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pair")
    p.add_argument("--url")
    p.add_argument("--slot")
    p.add_argument("--code-stdin", action="store_true")
    p.add_argument("--finish", action="store_true")
    p.add_argument("--key-fingerprint")
    for name in ("push", "pull", "sync", "status", "rebaseline"):
        sub.add_parser(name)
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    path = _state_path(env)
    try:
        _check_settings(settings)
        if args.cmd == "pair":
            return _pair(args, path, settings, transport_factory, stdin, out)
        state, url, pin = _load_all(path)
        if state.device_id != settings.sync_device_id:
            raise Setup("state_file_is_for_another_device")
        if args.cmd == "status":
            data = {k: v for k, v in asdict(state).items() if k != "token"}
            _say(out, cmd="status", url=url, pinned=pin is not None, **data)
            return 0
        transport = _transport(transport_factory, url, pin)
        if args.cmd == "rebaseline":
            res = rebaseline_once(transport, session_factory, state)
            if res.kind == REBASELINED:
                _save(path, state, url, pin)
            _say(out, cmd="rebaseline", kind=res.kind, reason=res.reason, known_counter=res.known_counter,
                 discarded=[list(x) for x in res.discarded], discarded_count=res.discarded_count)
            return 0 if res.kind in (REBASELINED, NOT_NEEDED) else 1
        code, results = sync_cycle(args.cmd, path, state, url, pin, transport, session_factory)
        _say(out, cmd=args.cmd, **results)
        return code
    except Setup as exc:
        _say(out, cmd=getattr(args, "cmd", None), kind="setup", reason=str(exc))
        return 2
    except (SQLAlchemyError, DeviceClientError):   # a local database problem or a client misuse: one fixed line, no text
        _say(out, cmd=getattr(args, "cmd", None), kind="refused", reason="local_error")
        return 1


def main(argv=None):   # pragma: no cover (wiring only, run() is what the tests drive)
    from app.config import settings
    from app.db import SessionLocal
    return run(sys.argv[1:] if argv is None else argv, settings=settings, env=os.environ, session_factory=SessionLocal)


if __name__ == "__main__":   # pragma: no cover
    sys.exit(main())
