"""Device side of sync, part P4: a command line for a secondary install. No screen, no route, no migration, no timer.

    python -m app.sync_device_cli pair --url http://MAIN:8000 --slot SLOT --code-stdin
    python -m app.sync_device_cli push | pull | sync | status | rebaseline

Needs SYNC_ENABLED=true, SYNC_DEVICE_ROLE=secondary and this device's own SYNC_DEVICE_ID in .env, and the device's own
database. The credential and counters live in one state file (SYNC_DEVICE_STATE, default ./sync_device_state.json), written
atomically and, on POSIX, readable by its owner only. The pairing code is read from stdin or typed at a prompt, never from the
command line (a command line shows in process lists). Output is one JSON line with a kind and a reason code, never a value,
a code or a token. Exit codes: 0 done, 1 not applied (main said no, or the network is down), 2 wrong setup or misuse,
3 a re-pairing waits for the administrator.

Writer defaults (not Mo decisions): `sync` pushes first and pulls only if the push was applied or had nothing to send, because
a pull would overwrite a local edit that main has not accepted yet. The main address is stored in the state file at pairing.
Pinned-key TLS is a later patch: use http only on a trusted hotel LAN until then.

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

from app.sync_device_client import (APPLIED, DeviceClientError, DeviceState, PendingPairing, finish_pairing, note_push, push_once,
                                    start_pairing, urllib_transport)
from app.sync_device_pull import pull_once
from app.sync_device_rebaseline import REBASELINED, NOT_NEEDED, rebaseline_once

DEFAULT_STATE = "sync_device_state.json"


class Setup(Exception):
    """Wrong setup or misuse. The text is fixed and safe to print."""


def _state_path(env):
    return env.get("SYNC_DEVICE_STATE") or DEFAULT_STATE


def _save(path, state, url):
    data = json.loads(state.to_json())
    data["url"] = url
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
    try:
        with open(path) as handle:
            data = json.loads(handle.read())
        if not isinstance(data, dict):
            raise ValueError
        url = data.pop("url")
        if not isinstance(url, str):
            raise ValueError
        return DeviceState.from_json(json.dumps(data)), url
    except FileNotFoundError:
        raise Setup("not_paired") from None
    except (ValueError, KeyError, TypeError, OSError, DeviceClientError):
        raise Setup("state_file_unreadable") from None


def _check_settings(settings):
    if not settings.sync_enabled or settings.sync_device_role != "secondary":
        raise Setup("not_a_secondary_device")


def _transport(factory, url):
    try:
        return factory(url)
    except (DeviceClientError, ValueError, OSError):
        raise Setup("main_address_invalid") from None


def _ask_code(stdin, from_stdin):
    if from_stdin:
        return stdin.readline().strip()
    if hasattr(stdin, "isatty") and stdin.isatty():
        return getpass.getpass("Pairing code: ").strip()      # hidden while typed
    return input("Pairing code: ").strip()


def _old_state(path):
    """The existing state file of this device, or None when there is none. An unreadable one stops the command."""
    try:
        return _load(path)[0]
    except Setup as exc:
        if str(exc) != "not_paired":
            raise
        return None


def _activate(path, state, old, url):
    if old is not None and old.device_id == state.device_id:
        state = replace(state, last_synced_counter=old.last_synced_counter, last_main_seq=old.last_main_seq)
    try:
        _save(path, state, url)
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
            pending = PendingPairing.from_json(json.dumps(data))
            if not isinstance(url, str) or pending.device_id != settings.sync_device_id:
                raise ValueError
        except FileNotFoundError:
            raise Setup("no_pending_pairing") from None
        except (ValueError, KeyError, TypeError, OSError, DeviceClientError):
            raise Setup("pending_file_unreadable") from None
        transport = _transport(transport_factory, url)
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
        state = _activate(path, answer, old, url)
        os.unlink(pending_path)
        _say(out, cmd="pair", kind=APPLIED, device_id=state.device_id, role=state.role)
        return 0
    if args.url is None or args.slot is None:
        raise Setup("url_and_slot_required")
    transport = _transport(transport_factory, args.url)
    old = _old_state(path)
    code = _ask_code(stdin, args.code_stdin)
    if not code:
        raise Setup("code_required")
    try:
        result = start_pairing(transport, slot=args.slot, code=code, device_id=settings.sync_device_id)
    except DeviceClientError:
        _say(out, cmd="pair", kind="refused", reason="pairing_failed")
        return 1
    if isinstance(result, PendingPairing):
        try:
            _write_json(pending_path, {**json.loads(result.to_json()), "url": args.url})
        except OSError:
            raise Setup("state_file_not_writable") from None
        _say(out, cmd="pair", kind="pending", fingerprint=result.fingerprint)
        return 3
    state = _activate(path, result, old, args.url)
    _say(out, cmd="pair", kind=APPLIED, device_id=state.device_id, role=state.role)
    return 0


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
        state, url = _load(path)
        if state.device_id != settings.sync_device_id:
            raise Setup("state_file_is_for_another_device")
        if args.cmd == "status":
            data = {k: v for k, v in asdict(state).items() if k != "token"}
            _say(out, cmd="status", url=url, **data)
            return 0
        transport = _transport(transport_factory, url)
        if args.cmd == "rebaseline":
            res = rebaseline_once(transport, session_factory, state)
            if res.kind == REBASELINED:
                _save(path, state, url)
            _say(out, cmd="rebaseline", kind=res.kind, reason=res.reason, known_counter=res.known_counter,
                 discarded=[list(x) for x in res.discarded], discarded_count=res.discarded_count)
            return 0 if res.kind in (REBASELINED, NOT_NEEDED) else 1
        code = 0
        results = {}
        if args.cmd in ("push", "sync"):
            with session_factory() as db:
                res = push_once(transport, db, state)
                db.rollback()   # the push only reads the local log
            note_push(state, res)
            results["push"] = asdict(res)
            _save(path, state, url)   # the counter moves only on an applied answer
            if res.kind != APPLIED:
                code = 1
        if args.cmd == "pull" or (args.cmd == "sync" and code == 0):
            res = pull_once(transport, session_factory, state)   # a fresh session per page
            results["pull"] = asdict(res)
            _save(path, state, url)
            if res.kind != APPLIED:
                code = 1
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
