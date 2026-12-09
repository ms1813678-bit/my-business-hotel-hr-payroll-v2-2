"""Device CLI P4: pair, push, pull, sync, status with a state file. Real main routes through an injected transport."""
import hashlib
import io
import json
import os
import stat
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import sync_device_cli as cli
from sqlalchemy import func, select

from app.models import SyncChangeLog
from app.sync_change_log import record_change
from app.sync_device_client import DeviceState
from app.sync_pairing_store import issue_slot
from tests.test_sync_device_client import real, wired  # noqa: F401
from app.sync_device_client import urllib_transport  # noqa: F401
from tests.test_sync_stage4_push import env  # noqa: F401


def settings(device, enabled=True, role="secondary"):
    return SimpleNamespace(sync_enabled=enabled, sync_device_role=role, sync_device_id=device)


class Spy:
    """Transport factory that records every call and forwards to the real routes (or to a canned answer)."""
    def __init__(self, canned=None, boom=None):
        self.calls, self.canned, self.boom = [], canned, boom

    def __call__(self, url):
        def call(method, path, json_body=None, params=None, headers=None):
            self.calls.append((method, path))
            if self.boom:
                raise self.boom
            if self.canned is not None:
                answer = self.canned(method, path)
                if answer is not None:
                    return answer
            return real(method, path, json_body=json_body, params=params, headers=headers)
        return call


def go(argv, env, tmp_path, *, device=None, spy=None, stdin="", **kw):
    out = io.StringIO()
    code = cli.run(argv, settings=kw.pop("settings", None) or settings(device or env.adm),
                   env={"SYNC_DEVICE_STATE": str(tmp_path / "state.json")}, session_factory=env.factory,
                   transport_factory=spy or Spy(), stdin=io.StringIO(stdin), out=out)
    lines = out.getvalue().strip().splitlines()
    return code, (json.loads(lines[-1]) if lines else {}), out.getvalue()


def write_state(tmp_path, device, **kw):
    state = DeviceState(device, "system_admin", "tok-" + device, **kw)
    cli._save(str(tmp_path / "state.json"), state, "http://main")
    return state


def test_pair_stores_a_private_state_file_and_prints_neither_the_code_nor_the_token(wired, tmp_path):
    env = wired
    dev = "dev-" + env.tag
    with env.factory() as db:
        code = issue_slot(db, slot="s-" + env.tag, intended_role="finance", now=datetime.now(timezone.utc), lifetime_minutes=10)
        db.commit()
    c, said, raw = go(["pair", "--url", "http://main", "--slot", "s-" + env.tag, "--code-stdin"], env, tmp_path,
                      device=dev, stdin=code + "\n")
    path = tmp_path / "state.json"
    data = json.loads(path.read_text())
    assert c == 0 and said["kind"] == "applied" and said["role"] == "finance" and data["url"] == "http://main"
    assert code not in raw and data["token"] not in raw
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    c, said, raw = go(["status"], env, tmp_path, device=dev)
    assert c == 0 and said["device_id"] == dev and "token" not in said and data["token"] not in raw


def test_a_wrong_code_exits_1_writes_nothing_and_does_not_echo_the_code(wired, tmp_path):
    env = wired
    c, said, raw = go(["pair", "--url", "http://main", "--slot", "s-x", "--code-stdin"], env, tmp_path,
                      device="dev-" + env.tag, stdin="SECRET-CODE-1\n")
    assert c == 1 and said["reason"] == "pairing_failed" and "SECRET-CODE-1" not in raw
    assert not (tmp_path / "state.json").exists()
    c, said, _ = go(["pair", "--url", "http://main", "--slot", "s-x", "--code-stdin"], env, tmp_path, device="d", stdin="\n")
    assert c == 2 and said["reason"] == "code_required"


@pytest.mark.parametrize("cmd", ["pair", "push", "pull", "sync", "status", "rebaseline"])
@pytest.mark.parametrize("cfg", [dict(enabled=False), dict(role="main")])
def test_a_device_that_is_not_an_enabled_secondary_does_nothing(env, tmp_path, cmd, cfg):
    spy = Spy()
    argv = [cmd] + (["--url", "http://m", "--slot", "s", "--code-stdin"] if cmd == "pair" else [])
    c, said, _ = go(argv, env, tmp_path, spy=spy, stdin="x\n", settings=settings(env.adm, **cfg))
    assert c == 2 and said["reason"] == "not_a_secondary_device" and spy.calls == []
    assert not (tmp_path / "state.json").exists()


def test_setup_problems_exit_2_with_a_fixed_reason(env, tmp_path):
    assert go(["push"], env, tmp_path)[:2] == (2, {"cmd": "push", "kind": "setup", "reason": "not_paired"})
    (tmp_path / "state.json").write_text("{not json")
    assert go(["push"], env, tmp_path)[1]["reason"] == "state_file_unreadable"
    (tmp_path / "state.json").write_text(json.dumps({"device_id": "x"}))
    assert go(["status"], env, tmp_path)[1]["reason"] == "state_file_unreadable"
    write_state(tmp_path, "someone-else")
    assert go(["push"], env, tmp_path)[1]["reason"] == "state_file_is_for_another_device"
    assert go([], env, tmp_path)[0] == 2 and go(["bogus"], env, tmp_path)[0] == 2


def test_sync_pushes_then_pulls_and_saves_the_counter(env, tmp_path, wired):
    env = wired
    with env.factory() as db:     # rows the device already holds; main sees the same hashes, so they count as applied
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="Ann Q")
        db.commit()
        top = db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0   # committed rows of other tests point at records this database lacks
    write_state(tmp_path, env.adm, last_main_seq=top)
    spy = Spy(canned=lambda m, p: (200, {"outcome": "applied", "last_counter": 1, "conflicts": []}) if m == "POST" else None)
    c, said, _ = go(["sync"], env, tmp_path, spy=spy)
    assert c == 0 and said["push"]["kind"] == "applied" and said["pull"]["kind"] == "applied", said
    assert [x[1] for x in spy.calls] == ["/sync/push", "/sync/pull"]
    data = json.loads((tmp_path / "state.json").read_text())
    assert data["last_synced_counter"] == 1 and data["url"] == "http://main"


def test_sync_does_not_pull_when_the_push_was_not_applied(env, tmp_path):
    with env.factory() as db:
        record_change(db, device_id=env.fin, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="x")
        db.rollback()
    state = write_state(tmp_path, env.fin)
    with env.factory() as db:
        record_change(db, device_id=env.fin, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="x")
        spy = Spy(canned=lambda m, p: (200, {"outcome": "returned", "reason": "returned_session"}) if m == "POST" else (200, {}))
        out = io.StringIO()
        c = cli.run(["sync"], settings=settings(env.fin), env={"SYNC_DEVICE_STATE": str(tmp_path / "state.json")},
                    session_factory=lambda: _Borrow(db), transport_factory=spy, out=out)
        db.rollback()
    said = json.loads(out.getvalue().strip().splitlines()[-1])
    assert c == 1 and said["push"]["kind"] == "returned" and "pull" not in said
    assert [x[1] for x in spy.calls] == ["/sync/push"]
    assert json.loads((tmp_path / "state.json").read_text())["last_synced_counter"] == state.last_synced_counter


class _Borrow:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *a):
        return False


@pytest.mark.parametrize("cmd", ["push", "pull", "sync"])
def test_a_network_failure_exits_1_and_leaves_the_state_file_as_it_was(env, tmp_path, cmd):
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.flush()
        write_state(tmp_path, env.adm, last_main_seq=3)
        before = (tmp_path / "state.json").read_text()
        out = io.StringIO()
        c = cli.run([cmd], settings=settings(env.adm), env={"SYNC_DEVICE_STATE": str(tmp_path / "state.json")},
                    session_factory=lambda: _Borrow(db), transport_factory=Spy(boom=ConnectionError("down")), out=out)
        db.rollback()
    assert c == 1 and "down" not in out.getvalue()
    assert json.loads((tmp_path / "state.json").read_text()) == json.loads(before)


def test_a_failed_save_keeps_the_old_file_and_leaves_no_temp_file(tmp_path, monkeypatch):
    path = str(tmp_path / "state.json")
    cli._save(path, DeviceState("d", "finance", "t1"), "http://m")
    old = open(path).read()

    def broken(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        cli._save(path, DeviceState("d", "finance", "t2"), "http://m")
    assert open(path).read() == old and os.listdir(tmp_path) == ["state.json"]


def test_push_alone_saves_the_counter_it_was_told(env, tmp_path):
    write_state(tmp_path, env.adm)
    spy = Spy(canned=lambda m, p: (200, {"outcome": "applied", "last_counter": 7, "conflicts": []}))
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.flush()
        out = io.StringIO()
        c = cli.run(["push"], settings=settings(env.adm), env={"SYNC_DEVICE_STATE": str(tmp_path / "state.json")},
                    session_factory=lambda: _Borrow(db), transport_factory=spy, out=out)
        db.rollback()
    assert c == 0 and json.loads((tmp_path / "state.json").read_text())["last_synced_counter"] == 7
    assert [x[1] for x in spy.calls] == ["/sync/push"]


def test_without_code_stdin_the_code_is_typed_at_a_prompt_and_pairing_saves_the_state(wired, tmp_path, monkeypatch):
    env = wired
    dev = "dev2-" + env.tag
    with env.factory() as db:
        code = issue_slot(db, slot="p-" + env.tag, intended_role="assistant_manager", now=datetime.now(timezone.utc),
                          lifetime_minutes=10)
        db.commit()
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or code)
    c, said, raw = go(["pair", "--url", "http://main", "--slot", "p-" + env.tag], env, tmp_path, device=dev, stdin="not-the-code\n")
    assert c == 0 and asked and code not in raw
    state, url = cli._load(str(tmp_path / "state.json"))
    assert state.device_id == dev and state.role == "assistant_manager" and url == "http://main"


def test_pull_alone_saves_the_new_checkpoint(env, tmp_path):
    write_state(tmp_path, env.adm, last_main_seq=10)
    spy = Spy(canned=lambda m, p: (200, {"protocol_version": 1, "main_epoch": None, "rows": [], "last_main_seq": 15, "has_more": False}))
    c, said, _ = go(["pull"], env, tmp_path, spy=spy)
    assert c == 0 and said["pull"]["kind"] == "applied" and "push" not in said
    assert json.loads((tmp_path / "state.json").read_text())["last_main_seq"] == 15
    assert [x[1] for x in spy.calls] == ["/sync/pull"]


@pytest.mark.parametrize("text", ["null", '"x"', "12", "[]", "true"])
def test_a_state_file_that_is_not_an_object_is_unreadable_not_a_traceback(env, tmp_path, text):
    (tmp_path / "state.json").write_text(text)
    for cmd in ("status", "push", "pull", "sync"):
        c, said, _ = go([cmd], env, tmp_path)
        assert (c, said["reason"]) == (2, "state_file_unreadable")


def test_a_state_path_that_is_a_directory_is_unreadable_for_every_command_including_pair(env, tmp_path):
    (tmp_path / "state.json").mkdir()
    for argv in (["status"], ["push"], ["pair", "--url", "http://m", "--slot", "s", "--code-stdin"]):
        spy = Spy()
        c, said, _ = go(argv, env, tmp_path, spy=spy, stdin="CODE\n")
        assert (c, said["reason"]) == (2, "state_file_unreadable") and spy.calls == []


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x", "", "http://", "main"])
def test_a_bad_main_address_exits_2_with_a_fixed_line_for_pair_and_for_the_other_commands(env, tmp_path, url):
    c, said, raw = go(["pair", "--url", url, "--slot", "s", "--code-stdin"], env, tmp_path,
                      spy=cli.urllib_transport, stdin="CODE\n")
    assert (c, said["reason"]) == (2, "main_address_invalid") and "CODE" not in raw
    write_state(tmp_path, env.adm)
    cli._save(str(tmp_path / "state.json"), cli._load(str(tmp_path / "state.json"))[0], url)
    c, said, _ = go(["push"], env, tmp_path, spy=cli.urllib_transport)
    assert (c, said["reason"]) == (2, "main_address_invalid")


@pytest.mark.parametrize("bad", [dict(token=""), dict(token=None), dict(role="boss"), dict(role=None), dict(device_id=""),
                                 dict(main_epoch=5), dict(last_main_seq=-1), dict(last_synced_counter=True)])
def test_a_state_file_with_an_empty_token_or_a_bad_role_is_unreadable(env, tmp_path, bad):
    data = dict(device_id=env.adm, role="system_admin", token="t", main_epoch=None, last_synced_counter=0,
                last_main_seq=0, url="http://m")
    data.update(bad)
    (tmp_path / "state.json").write_text(json.dumps(data))
    assert go(["status"], env, tmp_path)[:2] == (2, {"cmd": "status", "kind": "setup", "reason": "state_file_unreadable"})


def test_pairing_over_an_existing_state_keeps_the_counters_and_replaces_token_role_and_address(env, tmp_path):
    write_state(tmp_path, env.adm, last_synced_counter=5, last_main_seq=40)
    spy = Spy(canned=lambda m, p: (200, {"token": "NEW-TOKEN", "device_id": env.adm, "role": "finance",
                                        "main_epoch": "e2"}) if p == "/sync/pairing/redeem" else None)
    c, said, raw = go(["pair", "--url", "http://new", "--slot", "s", "--code-stdin"], env, tmp_path, spy=spy, stdin="C\n")
    data = json.loads((tmp_path / "state.json").read_text())
    assert c == 0 and "NEW-TOKEN" not in raw
    assert (data["token"], data["role"], data["url"], data["main_epoch"]) == ("NEW-TOKEN", "finance", "http://new", "e2")
    assert (data["last_synced_counter"], data["last_main_seq"]) == (5, 40)


def test_a_refused_re_pairing_leaves_the_old_state_file_alone(env, tmp_path):
    write_state(tmp_path, env.adm, last_synced_counter=5)
    before = (tmp_path / "state.json").read_text()
    spy = Spy(canned=lambda m, p: (403, {"detail": "pairing failed"}))
    c, said, _ = go(["pair", "--url", "http://m", "--slot", "s", "--code-stdin"], env, tmp_path, spy=spy, stdin="C\n")
    assert c == 1 and (tmp_path / "state.json").read_text() == before


def test_pairing_for_another_device_does_not_inherit_a_counter(env, tmp_path):
    write_state(tmp_path, "someone-else", last_synced_counter=5)
    spy = Spy(canned=lambda m, p: (200, {"token": "T", "device_id": env.adm, "role": "finance"}))
    assert go(["pair", "--url", "http://m", "--slot", "s", "--code-stdin"], env, tmp_path, spy=spy, stdin="C\n")[0] == 0
    assert json.loads((tmp_path / "state.json").read_text())["last_synced_counter"] == 0


def test_the_code_is_read_hidden_when_stdin_is_a_terminal_and_from_stdin_when_piped(env, tmp_path, monkeypatch):
    class Tty(io.StringIO):
        def isatty(self):
            return True
    asked = []
    monkeypatch.setattr("getpass.getpass", lambda prompt="": asked.append(prompt) or "HIDDEN")
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("echoing prompt used on a terminal"))
    seen = []
    spy = Spy(canned=lambda m, p: seen.append(p) or (403, {}))
    out = io.StringIO()
    cli.run(["pair", "--url", "http://m", "--slot", "s"], settings=settings(env.adm), env={"SYNC_DEVICE_STATE": str(tmp_path / "s.json")},
            session_factory=env.factory, transport_factory=spy, stdin=Tty("piped\n"), out=out)
    assert asked == ["Pairing code: "] and "HIDDEN" not in out.getvalue()
    asked.clear()
    cli.run(["pair", "--url", "http://m", "--slot", "s", "--code-stdin"], settings=settings(env.adm),
            env={"SYNC_DEVICE_STATE": str(tmp_path / "s.json")}, session_factory=env.factory, transport_factory=spy,
            stdin=Tty("piped\n"), out=out)
    assert asked == []


def test_a_state_file_that_cannot_be_written_after_pairing_exits_2_without_the_token(env, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise PermissionError("denied /secret/path")
    monkeypatch.setattr(cli, "_save", boom)
    spy = Spy(canned=lambda m, p: (200, {"token": "TOKEN-XYZ", "device_id": env.adm, "role": "finance"}))
    c, said, raw = go(["pair", "--url", "http://m", "--slot", "s", "--code-stdin"], env, tmp_path, spy=spy, stdin="C\n")
    assert (c, said["reason"]) == (2, "state_file_not_writable") and "TOKEN-XYZ" not in raw and "/secret" not in raw


@pytest.mark.parametrize("cmd", ["push", "pull", "sync"])
def test_a_local_database_error_exits_1_with_a_fixed_line_and_no_traceback(env, tmp_path, cmd):
    from sqlalchemy.exc import OperationalError
    write_state(tmp_path, env.adm, last_synced_counter=3)
    before = (tmp_path / "state.json").read_text()

    def broken():
        raise OperationalError("select secret_value", {}, Exception("password=hunter2"))
    out = io.StringIO()
    code = cli.run([cmd], settings=settings(env.adm), env={"SYNC_DEVICE_STATE": str(tmp_path / "state.json")},
                   session_factory=broken, transport_factory=Spy(), stdin=io.StringIO(""), out=out)
    if cmd == "pull":   # pull_once already maps a database error to a refused result; the CLI only reports it
        assert code == 1 and json.loads(out.getvalue())["pull"]["kind"] == "refused"
    else:
        assert code == 1 and json.loads(out.getvalue()) == {"cmd": cmd, "kind": "refused", "reason": "local_error"}
    assert "hunter2" not in out.getvalue() and (tmp_path / "state.json").read_text() == before


# ---- re-pairing waits for the administrator (Mo Q18, Q19): pair prints pending + fingerprint, pair --finish polls

def _revoked(env, tmp_path, counter=5, seq=40):
    """A paired device whose state file holds counters, revoked on main. Returns the old token."""
    from app.sync_device_auth import revoke_with_credential
    write_state(tmp_path, env.adm, last_synced_counter=counter, last_main_seq=seq)
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.adm, revoked_by="system_admin", now=datetime.now(timezone.utc))
        db.commit()


def _new_code(env, slot, role="system_admin"):
    with env.factory() as db:
        code = issue_slot(db, slot=slot, intended_role=role, now=datetime.now(timezone.utc), lifetime_minutes=10)
        db.commit()
    return code


def _approve(env, slot):
    from app.sync_pairing_store import approve_repair
    with env.factory() as db:
        approve_repair(db, slot=slot, now=datetime.now(timezone.utc))
        db.commit()


def test_re_pairing_prints_pending_and_the_fingerprint_keeps_the_old_state_and_finishes_after_approval(wired, tmp_path):
    from app.sync_pairing import fingerprint
    env = wired
    _revoked(env, tmp_path)
    slot = "rp-" + env.tag
    code = _new_code(env, slot)
    old_file = (tmp_path / "state.json").read_text()
    c, said, raw = go(["pair", "--url", "http://main", "--slot", slot, "--code-stdin"], env, tmp_path, stdin=code + "\n")
    pending = tmp_path / "state.json.pending"
    data = json.loads(pending.read_text())
    fp = fingerprint(slot, env.adm, code, hashlib.sha256(data["token"].encode()).hexdigest())
    assert c == 3 and said == {"cmd": "pair", "kind": "pending", "fingerprint": fp}
    assert code not in raw and data["token"] not in raw and code not in pending.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(pending.stat().st_mode) == 0o600
    assert (tmp_path / "state.json").read_text() == old_file                       # the device is still the old one
    c, said, _ = go(["pair", "--finish"], env, tmp_path)                            # not approved yet
    assert c == 3 and said["kind"] == "pending" and said["fingerprint"] == fp and pending.exists()
    _approve(env, slot)
    c, said, raw = go(["pair", "--finish"], env, tmp_path)
    assert c == 0 and said["kind"] == "applied" and said["role"] == "system_admin" and not pending.exists()
    assert data["token"] not in raw
    new = json.loads((tmp_path / "state.json").read_text())
    assert new["token"] == data["token"] and new["token"] != "tok-" + env.adm        # the device's own new token
    assert (new["last_synced_counter"], new["last_main_seq"]) == (5, 40)             # kept
    status, body = real("GET", "/sync/device/ping", headers={"X-Sync-Device": env.adm, "Authorization": "Bearer " + new["token"]})
    assert status == 200 and body["role"] == "system_admin"


def test_a_rejected_or_expired_re_pairing_ends_with_the_generic_refusal_and_removes_the_pending_file(wired, tmp_path):
    from app.sync_pairing_store import reject_repair
    env = wired
    _revoked(env, tmp_path)
    slot = "rj-" + env.tag
    go(["pair", "--url", "http://main", "--slot", slot, "--code-stdin"], env, tmp_path, stdin=_new_code(env, slot) + "\n")
    with env.factory() as db:
        reject_repair(db, slot=slot, now=datetime.now(timezone.utc))
        db.commit()
    c, said, _ = go(["pair", "--finish"], env, tmp_path)
    assert (c, said) == (1, {"cmd": "pair", "kind": "refused", "reason": "pairing_failed"})
    assert not (tmp_path / "state.json.pending").exists()
    assert json.loads((tmp_path / "state.json").read_text())["token"] == "tok-" + env.adm   # nothing changed
    assert go(["pair", "--finish"], env, tmp_path)[1]["reason"] == "no_pending_pairing"


def test_finish_without_a_request_or_with_a_damaged_pending_file_exits_2_and_a_network_error_keeps_it(env, tmp_path):
    assert go(["pair", "--finish"], env, tmp_path)[:2] == (2, {"cmd": "pair", "kind": "setup", "reason": "no_pending_pairing"})
    pending = tmp_path / "state.json.pending"
    for text in ("{not json", "[]", json.dumps({"slot": "s"}),
                 json.dumps({"slot": "s", "device_id": "someone-else", "token": "t", "fingerprint": "1111 2222", "url": "http://m"}),
                 json.dumps({"slot": "s", "device_id": env.adm, "token": "", "fingerprint": "1111 2222", "url": "http://m"})):
        pending.write_text(text)
        assert go(["pair", "--finish"], env, tmp_path)[:2] == (2, {"cmd": "pair", "kind": "setup", "reason": "pending_file_unreadable"})
    pending.write_text(json.dumps({"slot": "s", "device_id": env.adm, "token": "t", "fingerprint": "1111 2222", "url": "http://m"}))
    c, said, _ = go(["pair", "--finish"], env, tmp_path, spy=Spy(boom=OSError("down")))
    assert (c, said["kind"], said["reason"]) == (1, "network", "network_error") and pending.exists()


def test_pair_without_url_and_slot_is_a_setup_error_and_a_first_pairing_still_needs_no_approval(wired, tmp_path):
    env = wired
    assert go(["pair", "--code-stdin"], env, tmp_path, stdin="x\n")[1]["reason"] == "url_and_slot_required"
    dev = "dev3-" + env.tag
    code = _new_code(env, "fp-" + env.tag, role="finance")
    c, said, _ = go(["pair", "--url", "http://main", "--slot", "fp-" + env.tag, "--code-stdin"], env, tmp_path, device=dev,
                    stdin=code + "\n")
    assert c == 0 and said["kind"] == "applied" and not (tmp_path / "state.json.pending").exists()


def test_a_pending_file_that_cannot_be_written_is_a_setup_error_without_the_token(wired, tmp_path, monkeypatch):
    env = wired
    _revoked(env, tmp_path)
    slot = "pw-" + env.tag
    code = _new_code(env, slot)

    def boom(path, data):
        raise PermissionError("denied /secret/path")
    monkeypatch.setattr(cli, "_write_json", boom)
    c, said, raw = go(["pair", "--url", "http://main", "--slot", slot, "--code-stdin"], env, tmp_path, stdin=code + "\n")
    assert (c, said["reason"]) == (2, "state_file_not_writable") and "/secret" not in raw and code not in raw


# ---- P3a: the device remembers why a push did not go through and `status` shows it ----

def _push_with(env, tmp_path, answer, state_kw=None, boom=None):
    write_state(tmp_path, env.fin, **(state_kw or {}))
    with env.factory() as db:
        record_change(db, device_id=env.fin, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="x")
        spy = Spy(boom=boom) if boom else Spy(canned=lambda m, p: answer if m == "POST" else (200, {}))
        out = io.StringIO()
        c = cli.run(["push"], settings=settings(env.fin), env={"SYNC_DEVICE_STATE": str(tmp_path / "state.json")},
                    session_factory=lambda: _Borrow(db), transport_factory=spy, out=out)
        db.rollback()
    return c, json.loads((tmp_path / "state.json").read_text())


@pytest.mark.parametrize("answer,kind,reason", [
    ((200, {"outcome": "returned", "reason": "returned_session"}), "returned", "returned_session"),
    ((422, {"outcome": "refused", "reason": "employee_hours_or_salary_invalid"}), "refused", "employee_hours_or_salary_invalid"),
    ((409, {"outcome": "blocked", "reason": "restore_epoch_changed"}), "blocked", "restore_epoch_changed"),
    ((401, {}), "unauthorized", "unauthorized"),
])
def test_p3a_a_push_that_needs_a_person_is_remembered_with_its_reason_and_status_shows_it(env, tmp_path, answer, kind, reason):
    c, data = _push_with(env, tmp_path, answer)
    assert c == 1 and (data["last_push_kind"], data["last_push_reason"]) == (kind, reason)
    c, said, raw = go(["status"], env, tmp_path, device=env.fin)
    assert c == 0 and said["last_push_kind"] == kind and said["last_push_reason"] == reason and "tok-" not in raw


def test_p3a_an_applied_push_clears_it_and_a_network_error_keeps_it(env, tmp_path):
    stuck = dict(last_push_kind="returned", last_push_reason="returned_session")
    c, data = _push_with(env, tmp_path, (200, {"outcome": "applied", "last_counter": 1}), stuck)
    assert c == 0 and data["last_push_kind"] is None and data["last_push_reason"] is None
    c, data = _push_with(env, tmp_path, None, stuck, boom=OSError("down"))
    assert c == 1 and data["last_push_kind"] == "returned" and data["last_push_reason"] == "returned_session"
    c, said, _ = go(["push"], env, tmp_path, device=env.fin)         # nothing left to send: nothing is stuck any more
    assert c == 0 and json.loads((tmp_path / "state.json").read_text())["last_push_kind"] is None


def test_p3a_main_repeating_returned_pending_keeps_the_original_returned_reason(env, tmp_path):
    stuck = dict(last_push_kind="returned", last_push_reason="returned_session")
    c, data = _push_with(env, tmp_path, (409, {"outcome": "blocked", "reason": "returned_pending"}), stuck)
    assert c == 1 and (data["last_push_kind"], data["last_push_reason"]) == ("returned", "returned_session")
    c, data = _push_with(env, tmp_path, (409, {"outcome": "blocked", "reason": "returned_pending"}))
    assert (data["last_push_kind"], data["last_push_reason"]) == ("blocked", "returned_pending")   # nothing earlier to keep


def test_p3a_a_reason_that_is_not_a_plain_code_is_not_stored(env, tmp_path):
    c, data = _push_with(env, tmp_path, (200, {"outcome": "returned", "reason": "Ann owes <b>5000</b>"}))
    assert (data["last_push_kind"], data["last_push_reason"]) == ("returned", None)


@pytest.mark.parametrize("bad", [dict(last_push_kind="applied"), dict(last_push_kind="x"), dict(last_push_kind=5),
                                 dict(last_push_kind="returned", last_push_reason="Bad Text"),
                                 dict(last_push_kind="returned", last_push_reason=5),
                                 dict(last_push_kind="returned", last_push_reason="a" * 61),
                                 dict(last_push_kind=None, last_push_reason="returned_session")])
def test_p3a_a_state_file_with_a_bad_push_note_is_unreadable(env, tmp_path, bad):
    data = dict(device_id=env.adm, role="system_admin", token="t", main_epoch=None, last_synced_counter=0,
                last_main_seq=0, url="http://m")
    data.update(bad)
    (tmp_path / "state.json").write_text(json.dumps(data))
    assert go(["status"], env, tmp_path)[:2] == (2, {"cmd": "status", "kind": "setup", "reason": "state_file_unreadable"})


def test_p3a_a_new_pairing_clears_the_note(wired, tmp_path):
    env = wired
    _revoked(env, tmp_path)
    data = json.loads((tmp_path / "state.json").read_text())
    data.update(last_push_kind="blocked", last_push_reason="restore_epoch_changed")
    (tmp_path / "state.json").write_text(json.dumps(data))
    slot = "rp-" + env.tag
    code = _new_code(env, slot)
    c, said, _ = go(["pair", "--url", "http://main", "--slot", slot, "--code-stdin"], env, tmp_path, stdin=code + "\n")
    assert c == 3
    _approve(env, slot)
    c, said, _ = go(["pair", "--finish"], env, tmp_path)
    after = json.loads((tmp_path / "state.json").read_text())
    assert c == 0 and after["last_push_kind"] is None and after["last_push_reason"] is None


def test_p3a_the_reason_length_limit_is_60(env, tmp_path):
    c, data = _push_with(env, tmp_path, (200, {"outcome": "returned", "reason": "a" * 60}))
    assert data["last_push_reason"] == "a" * 60
    c, data = _push_with(env, tmp_path, (200, {"outcome": "returned", "reason": "a" * 61}))
    assert data["last_push_reason"] is None


@pytest.fixture()
def wired_rb(wired):
    from tests.test_sync_device_client import app   # the same app object `real` and `wired` use (test_routes_security reloads app.main)
    from app.sync_rebaseline_routes import register_sync_rebaseline_routes
    before = len(app.router.routes)
    register_sync_rebaseline_routes(app, enabled=True)
    try:
        yield wired
    finally:
        del app.router.routes[before:]


def _restored_main(env, epoch="1764331200-ab12cd"):
    from app.models import SystemSetting
    from app.restore_lock import RESTORE_EPOCH_KEY
    from tests.test_sync_stage4_push import Dev, push
    d = Dev(env.adm)
    rows = [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "B1")]
    assert push(env, env.adm, rows).status_code == 200
    with env.factory() as db:
        db.add(SystemSetting(key=RESTORE_EPOCH_KEY, value=epoch, updated_by="test"))
        db.commit()


def test_rebaseline_saves_the_new_numbers_prints_json_and_exits_0(wired_rb, tmp_path):
    env = wired_rb
    _restored_main(env)
    write_state(tmp_path, env.adm, last_synced_counter=1, last_main_seq=9)
    c, said, text = go(["rebaseline"], env, tmp_path)
    assert c == 0 and said == {"cmd": "rebaseline", "kind": "rebaselined", "reason": None, "known_counter": 1,
                               "discarded": [], "discarded_count": 0}, said
    data = json.loads((tmp_path / "state.json").read_text())
    assert data["main_epoch"] == "1764331200-ab12cd" and data["last_main_seq"] == 0 and "tok-" not in text
    c, said, _ = go(["rebaseline"], env, tmp_path)
    assert c == 0 and said["kind"] == "not_needed"


def test_rebaseline_that_needs_a_new_identity_exits_1_lists_names_only_and_keeps_the_state_file(wired_rb, tmp_path):
    env = wired_rb
    _restored_main(env)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="B1", new="SECRET-NAME")
        db.commit()
    write_state(tmp_path, env.adm, last_synced_counter=1, last_main_seq=9)
    before = (tmp_path / "state.json").read_text()
    c, said, text = go(["rebaseline"], env, tmp_path)
    assert c == 1 and said["kind"] == "needs_new_identity" and said["reason"] == "device_has_edits_main_lacks"
    assert said["discarded_count"] == 1 and said["discarded"][0][:2] == ["employees", env.emp_uid] and "SECRET-NAME" not in text
    assert (tmp_path / "state.json").read_text() == before


def test_rebaseline_without_a_state_or_with_an_unreachable_main_changes_nothing(env, tmp_path):
    assert go(["rebaseline"], env, tmp_path)[:2] == (2, {"cmd": "rebaseline", "kind": "setup", "reason": "not_paired"})
    write_state(tmp_path, env.adm, last_synced_counter=3)
    before = (tmp_path / "state.json").read_text()
    c, said, _ = go(["rebaseline"], env, tmp_path, spy=Spy(boom=ConnectionError("x")))
    assert c == 1 and said["kind"] == "network" and (tmp_path / "state.json").read_text() == before


# ---- B4: pinned key at pairing ----

PIN = "ab" * 16


def _pair_args(url="https://192.168.1.20:8443", fp=None):
    return ["pair", "--url", url, "--slot", "s1", "--code-stdin"] + (["--key-fingerprint", fp] if fp else [])


class Kw:
    """Factory that records the address and the pin it was built with, then answers like main would for pairing."""
    def __init__(self, device):
        self.built, self.device = [], device

    def __call__(self, url, **kw):
        self.built.append((url, kw))
        return lambda *a, **k: (200, {"device_id": self.device, "role": "system_admin", "token": "t" * 20, "main_epoch": None})


def _go_pair(env, tmp_path, argv, kw):
    return go(argv, env, tmp_path, spy=kw, stdin="CODE\n")


def test_pairing_to_an_https_address_needs_the_fingerprint_and_stores_it_in_the_state_file(env, tmp_path):
    kw = Kw(env.adm)
    c, said, _ = _go_pair(env, tmp_path, _pair_args(), kw)
    assert (c, said) == (2, {"cmd": "pair", "kind": "setup", "reason": "key_fingerprint_required"}) and kw.built == []
    assert not (tmp_path / "state.json").exists()
    c, said, text = _go_pair(env, tmp_path, _pair_args(fp="AB-" * 15 + "AB"), kw)
    assert c == 0 and said["kind"] == "applied" and kw.built == [("https://192.168.1.20:8443", {"pin": PIN})]
    data = json.loads((tmp_path / "state.json").read_text())
    assert data["pin"] == PIN and data["url"] == "https://192.168.1.20:8443" and "CODE" not in text


@pytest.mark.parametrize("fp,reason", [("zz", "key_fingerprint_invalid"), ("ab" * 15, "key_fingerprint_invalid"),
                                       ("ab" * 40, "key_fingerprint_invalid")])
def test_a_malformed_fingerprint_is_refused_before_any_network_call(env, tmp_path, fp, reason):
    kw = Kw(env.adm)
    c, said, _ = _go_pair(env, tmp_path, _pair_args(fp=fp), kw)
    assert (c, said["reason"]) == (2, reason) and kw.built == []


def test_a_fingerprint_with_a_plain_http_address_is_refused(env, tmp_path):
    kw = Kw(env.adm)
    c, said, _ = _go_pair(env, tmp_path, _pair_args(url="http://127.0.0.1:8000", fp=PIN), kw)
    assert (c, said["reason"]) == (2, "key_fingerprint_needs_https") and kw.built == []


def test_the_real_transport_refuses_a_plain_http_address_that_is_not_this_computer(env, tmp_path):
    c, said, _ = go(_pair_args(url="http://192.168.1.20:8443"), env, tmp_path, stdin="CODE\n", spy=urllib_real())
    assert (c, said["reason"]) == (2, "main_address_invalid")


def urllib_real():
    from app.sync_device_client import urllib_transport
    return urllib_transport


def test_re_pairing_the_same_https_address_keeps_the_pin_and_a_new_address_needs_a_new_one(env, tmp_path):
    kw = Kw(env.adm)
    assert _go_pair(env, tmp_path, _pair_args(fp=PIN), kw)[0] == 0
    kw2 = Kw(env.adm)
    c, said, _ = _go_pair(env, tmp_path, _pair_args(), kw2)
    assert c == 0 and kw2.built == [("https://192.168.1.20:8443", {"pin": PIN})]
    c, said, _ = _go_pair(env, tmp_path, _pair_args(url="https://192.168.1.99:8443"), Kw(env.adm))
    assert (c, said["reason"]) == (2, "key_fingerprint_required")
    other = "cd" * 16
    kw3 = Kw(env.adm)
    assert _go_pair(env, tmp_path, _pair_args(url="https://192.168.1.99:8443", fp=other), kw3)[0] == 0
    assert json.loads((tmp_path / "state.json").read_text())["pin"] == other


def test_every_command_builds_its_transport_with_the_stored_pin_and_status_says_pinned(env, tmp_path):
    write_state(tmp_path, env.adm)
    cli._save(str(tmp_path / "state.json"), DeviceState(env.adm, "system_admin", "tok-" + env.adm), "https://192.168.1.20:8443", PIN)
    seen = []

    def factory(url, **kw):
        seen.append((url, kw))
        return lambda *a, **k: (200, {})
    for cmd in ("pull", "push", "rebaseline"):
        go([cmd], env, tmp_path, spy=factory)
    assert seen and all(s == ("https://192.168.1.20:8443", {"pin": PIN}) for s in seen)
    c, said, _ = go(["status"], env, tmp_path)
    assert said["pinned"] is True and said["url"] == "https://192.168.1.20:8443"
    assert json.loads((tmp_path / "state.json").read_text())["pin"] == PIN        # kept by every save
    write_state(tmp_path, env.adm)
    assert go(["status"], env, tmp_path)[1]["pinned"] is False


def test_a_state_file_with_a_damaged_pin_is_unreadable(env, tmp_path):
    write_state(tmp_path, env.adm)
    data = json.loads((tmp_path / "state.json").read_text())
    for bad in ("nothex", 5, "ab" * 15):
        (tmp_path / "state.json").write_text(json.dumps({**data, "pin": bad}))
        assert go(["status"], env, tmp_path)[1]["reason"] == "state_file_unreadable"


def test_a_pending_re_pairing_keeps_the_pin_from_pair_through_finish(env, tmp_path):
    built = []

    def pending_factory(url, **kw):
        built.append((url, kw))
        return lambda *a, **k: (202, {"status": "pending"})
    c, said, _ = go(_pair_args(fp=PIN), env, tmp_path, spy=pending_factory, stdin="CODE\n")
    assert c == 3 and said["kind"] == "pending"
    pend = json.loads((tmp_path / "state.json.pending").read_text())
    assert pend["pin"] == PIN and pend["url"] == "https://192.168.1.20:8443" and not (tmp_path / "state.json").exists()

    def approved_factory(url, **kw):
        built.append((url, kw))
        return lambda *a, **k: (200, {"device_id": env.adm, "role": "system_admin", "main_epoch": None})
    c, said, _ = go(["pair", "--finish"], env, tmp_path, spy=approved_factory)
    assert c == 0 and said["kind"] == "applied"
    assert built == [("https://192.168.1.20:8443", {"pin": PIN})] * 2
    assert json.loads((tmp_path / "state.json").read_text())["pin"] == PIN and not (tmp_path / "state.json.pending").exists()


def test_a_wrong_pin_over_real_tls_changes_nothing_and_reaches_no_one(env, tmp_path):
    from tests.test_sync_tls_transport import listener
    with listener(tmp_path / "tls") as srv:
        url = f"https://127.0.0.1:{srv.port}"
        wrong = ("0" if srv.fp[0] != "0" else "1") + srv.fp[1:32]
        cli._save(str(tmp_path / "state.json"), DeviceState(env.adm, "system_admin", "tok-" + env.adm, last_synced_counter=3), url, wrong)
        before = (tmp_path / "state.json").read_text()
        for cmd in ("pull", "sync", "rebaseline"):      # (push alone has nothing to send here, so it never calls main)
            c, said, _ = go([cmd], env, tmp_path, spy=urllib_transport)
            assert c == 1, (cmd, said)
        assert (tmp_path / "state.json").read_text() == before
        assert srv.standin.requests == []


def test_an_applied_push_that_recorded_conflicts_does_not_report_plain_success(env, tmp_path, wired):
    """Main, 9 Dec 2026: the session applies and the counter moves, but those edits wait for the administrator. The
    device used to print kind applied and the operator believed the change landed on main."""
    env = wired
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="Ann Q")
        db.commit()
        top = db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0
    write_state(tmp_path, env.adm, last_main_seq=top)
    spy = Spy(canned=lambda m, p: (200, {"outcome": "applied", "last_counter": 1, "conflicts": 2}) if m == "POST" else None)
    c, said, _ = go(["sync"], env, tmp_path, spy=spy)
    assert c == 0, said                                                   # nothing to retry
    assert said["push"]["kind"] == "applied_with_conflicts" and said["push"]["waiting_for_admin"] == 2, said
    assert said["push"]["conflicts"] == 2
    assert [x[1] for x in spy.calls] == ["/sync/push", "/sync/pull"]      # the pull is not blocked by a conflict
    assert json.loads((tmp_path / "state.json").read_text())["last_synced_counter"] == 1


def test_pairing_while_main_is_unreachable_says_network_not_a_traceback(wired, tmp_path):
    """Main, 9 Dec 2026: the laptop tries to pair while the main computer is off. The person must read a network
    answer, not a Python traceback. The --finish branch already caught this; the first pairing did not."""
    c, said, _raw = go(["pair", "--url", "http://main", "--slot", "s-x", "--code-stdin"], wired, tmp_path,
                       spy=Spy(boom=OSError("connection refused")), stdin="ABCD-EFGH")
    assert c == 1 and said["kind"] == "network" and said["reason"] == "network_error", said
    assert not (tmp_path / "state.json").exists()
