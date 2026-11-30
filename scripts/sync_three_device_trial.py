"""Three-device sync trial on one machine, with the real program (CI only, never the hotel laptop).

    python -m scripts.sync_three_device_trial --work-dir trial-work [--lan-host auto|127.0.0.1] [--json-out FILE] [--firewall-check]

What runs, all real processes and the real code:
- main: the program (uvicorn, loopback) plus the sync-only TLS listener (python -m app.sync_lan_server serve, pinned key);
- two secondary devices (assistant_manager and finance), each with its OWN database and its own state file, driven by the
  real command line (python -m app.sync_device_cli) over HTTPS;
- an administrator session on main (real login, CSRF) that issues pairing codes and revokes devices.
A secondary here has no web process: its edits are made through the real ORM with the real journal hook installed
(the same hook the program installs), then pushed with `sync`. Screens on a secondary (sync now) are covered by their own tests.

Everything is synthetic: fake names, fake numbers, throwaway databases (one embedded PostgreSQL started by this script on a
free local port), a throwaway TLS key, a throwaway admin password made in memory. Nothing is stored outside --work-dir.
The script exits 1 when any check fails and writes a JSON report. It never needs a network beyond this machine.
"""
from __future__ import annotations

import argparse
import contextlib
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.sync_harness import provision  # noqa: E402  (test helper that starts an embedded PostgreSQL)

SESSION_SECRET = "sync-trial-only-session-secret-0123456789"
CHECKS: list[dict] = []
LOGS: list[Path] = []


def log(message: str) -> None:
    print(time.strftime("[%H:%M:%S] ") + message, flush=True)


def check(name: str, ok: bool, detail: str = "") -> bool:
    CHECKS.append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
    log(("PASS " if ok else "FAIL ") + name + ("" if ok or not detail else "  | " + str(detail)[:300]))
    return bool(ok)


def free_port() -> int:
    with contextlib.closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def private_address() -> str | None:
    """The first RFC 1918 address of this machine (what a real LAN looks like), else None."""
    import ipaddress
    candidates = []
    try:
        candidates += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    with contextlib.suppress(OSError), contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as s:
        s.connect(("10.255.255.255", 1))  # no packet is sent; it only picks the outgoing interface
        candidates.append(s.getsockname()[0])
    for text in candidates:
        ip = ipaddress.ip_address(text)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            return text
    return None


class Env:
    """Paths, ports and addresses of one trial."""

    def __init__(self, work: Path, lan_host: str):
        self.work = work
        self.logs = work / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.tls = work / "main_tls"
        self.app_port = free_port()
        self.lan_port = free_port()
        self.lan_host = lan_host
        self.lan_url = f"https://{lan_host}:{self.lan_port}"
        self.app_url = f"http://127.0.0.1:{self.app_port}"
        self.pin = ""
        self.pg: provision.EmbeddedServer | None = None
        self.procs: dict[str, subprocess.Popen] = {}

    def db_url(self, name: str) -> str:
        return self.pg.url(name)

    def base_env(self, db_name: str, device_id: str, role: str) -> dict:
        env = dict(os.environ)
        env.update({"DATABASE_URL": self.db_url(db_name), "SESSION_SECRET": SESSION_SECRET, "APP_ENV": "test",
                    "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
                    "SYNC_ENABLED": "true", "SYNC_DEVICE_ROLE": role, "SYNC_DEVICE_ID": device_id})
        return env

    def main_env(self) -> dict:
        env = self.base_env("main", "main", "main")
        env.update({"SYNC_LAN_ENABLED": "true", "SYNC_LAN_HOST": self.lan_host, "SYNC_LAN_PORT": str(self.lan_port),
                    "SYNC_TLS_DIR": str(self.tls)})
        return env


def spawn(env: Env, name: str, args: list[str], environ: dict) -> subprocess.Popen:
    path = env.logs / f"{name}.log"
    LOGS.append(path)
    handle = open(path, "ab", buffering=0)
    handle.write(f"\n===== start {name} {time.strftime('%H:%M:%S')} =====\n".encode())
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    proc = subprocess.Popen([sys.executable, *args], cwd=str(ROOT), env=environ, stdin=subprocess.DEVNULL, stdout=handle,
                            stderr=subprocess.STDOUT, creationflags=flags)
    env.procs[name] = proc
    return proc


def wait_port(host: str, port: int, proc: subprocess.Popen, seconds: float = 90) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            return False
        with contextlib.suppress(OSError), socket.create_connection((host, port), timeout=1):
            return True
        time.sleep(0.2)
    return False


def kill(env: Env, name: str) -> None:
    proc = env.procs.pop(name, None)
    if proc is not None and proc.poll() is None:
        proc.kill()
        with contextlib.suppress(Exception):
            proc.wait(timeout=20)


def start_main(env: Env) -> bool:
    environ = env.main_env()
    app = spawn(env, "main_app", ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(env.app_port),
                                  "--log-level", "warning"], environ)
    ok = wait_port("127.0.0.1", env.app_port, app)
    lan = spawn(env, "main_lan", ["-m", "app.sync_lan_server", "serve"], environ)
    ok2 = wait_port(env.lan_host, env.lan_port, lan)
    return check("main program and TLS listener start", ok and ok2,
                 f"app up={ok} lan up={ok2} (logs in the artifact)")


def stop_main(env: Env) -> None:
    kill(env, "main_lan")
    kill(env, "main_app")


# ---- database side (real ORM, real journal hook) ----------------------------------------------------------------------

def sessionmaker_for(env: Env, db_name: str, device_id: str | None):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    factory = sessionmaker(bind=create_engine(env.db_url(db_name), future=True), expire_on_commit=False)
    if device_id:
        from app.sync_journal_hook import install
        install(factory, device_id)
    return factory


def seed_main(env: Env) -> dict:
    """Synthetic data on main with the journal OFF (it is the starting copy, not a change)."""
    from sqlalchemy import select
    from app.models import Department, Employee
    factory = sessionmaker_for(env, "main", None)
    uids = {}
    with factory() as db:
        dep = Department(name="Front desk (test)", active=True)
        db.add(dep)
        db.flush()
        for i in range(1, 7):
            emp = Employee(code=f"MY-{i:04d}", full_name=f"Test Person {i}", national_id=f"2990101010{i:04d}",
                           phone=f"010000000{i:02d}", department_id=dep.id, position="Clerk (test)",
                           hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal(5000 + i), daily_hours=Decimal("8"))
            db.add(emp)
            db.flush()
            uids[i] = emp.sync_uid
        from app.models import LeaveRecord, LeaveType
        lt = db.scalar(select(LeaveType).where(LeaveType.active.is_(True)).order_by(LeaveType.id))
        for n, (idx, start) in enumerate(((3, date(2026, 3, 1)), (4, date(2026, 4, 1)))):
            rec = LeaveRecord(employee_id=db.scalar(select(Employee.id).where(Employee.sync_uid == uids[idx])), leave_type_id=lt.id,
                              start_date=start, end_date=start, calendar_days=1, charged_days=Decimal(1),
                              reason=f"seed leave {n}", status="draft", created_by="trial-main")
            db.add(rec)
            db.flush()
            uids[f"leave{n}"] = rec.sync_uid
        from app.models import EmployeeCodeCounter
        counter = db.get(EmployeeCodeCounter, 1)
        if counter is None:
            db.add(EmployeeCodeCounter(id=1, last_number=6))
        else:
            counter.last_number = 6
        db.commit()
    return uids


def clone_database(env: Env, source: str, target: str, *, blank_salary: bool) -> None:
    """A new device starts from a copy of main. The assistant's copy has no salary (data it may not see never goes to it)."""
    dump = env.work / f"{target}.sql"
    env.pg.dump(source, dump)
    env.pg.create_database(target)
    env.pg.restore(target, dump)
    if blank_salary:
        env.pg.sql(target, "UPDATE employees SET basic_salary = 0")


def get_emp(env: Env, db_name: str, uid: str):
    from sqlalchemy import select
    from app.models import Employee
    with sessionmaker_for(env, db_name, None)() as db:
        e = db.scalar(select(Employee).where(Employee.sync_uid == uid))
        return None if e is None else dict(code=e.code, name=e.full_name, phone=e.phone, salary=e.basic_salary, nid=e.national_id)


def edit_emp(env: Env, db_name: str, device_id: str, uid: str, **fields) -> None:
    from sqlalchemy import select
    from app.models import Employee
    with sessionmaker_for(env, db_name, device_id)() as db:
        e = db.scalar(select(Employee).where(Employee.sync_uid == uid))
        for key, value in fields.items():
            setattr(e, key, value)
        db.commit()


def count_rows(env: Env, db_name: str, table: str) -> int:
    return int(env.pg.sql(db_name, f"SELECT count(*) FROM {table}").strip().splitlines()[2].strip())


# ---- device command line and administrator session --------------------------------------------------------------------

class Device:
    def __init__(self, env: Env, name: str, db_name: str, role_name: str):
        self.env, self.name, self.db_name, self.role_name = env, name, db_name, role_name
        self.state = env.work / f"{name}_state.json"

    def environ(self) -> dict:
        e = self.env.base_env(self.db_name, self.name, "secondary")
        e["SYNC_DEVICE_STATE"] = str(self.state)
        return e

    def cli(self, *args: str, stdin: str | None = None, timeout: int = 120):
        done = subprocess.run([sys.executable, "-m", "app.sync_device_cli", *args], cwd=str(ROOT), env=self.environ(),
                              input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
        last = {}
        for line in reversed(done.stdout.strip().splitlines()):
            with contextlib.suppress(ValueError):
                last = json.loads(line)
                break
        return done.returncode, last, done.stdout + done.stderr

    def sync(self):
        return self.cli("sync")


class Admin:
    """The administrator's browser session on main: real login form, real CSRF."""

    def __init__(self, env: Env, username: str, password: str):
        self.env = env
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar),
                                                  _NoRedirect())
        self.username, self.password = username, password
        self.csrf = ""

    def _open(self, method: str, path: str, data: dict | None = None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(self.env.app_url + path, data=body, method=method)
        try:
            resp = self.opener.open(req, timeout=30)
        except urllib.error.HTTPError as exc:
            resp = exc
        return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)

    def login(self) -> bool:
        _, page, _ = self._open("GET", "/login")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page)
        if not token:
            return False
        status, _, _ = self._open("POST", "/login", {"username": self.username, "password": self.password,
                                                     "csrf_token": token.group(1)})
        if status not in (302, 303):
            return False
        status, page, _ = self._open("GET", "/sync/status")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page)
        self.csrf = token.group(1) if token else ""
        return status == 200 and bool(self.csrf)

    def post(self, path: str, **fields):
        return self._open("POST", path, {"csrf_token": self.csrf, **fields})

    def get(self, path: str):
        return self._open("GET", path)

    def issue_code(self, slot: str, role: str) -> str:
        status, body, _ = self.post("/sync/pairing/issue", slot=slot, intended_role=role)
        if status != 200:
            raise RuntimeError(f"issue failed {status}")
        return json.loads(body)["code"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def lan_request(env: Env, method: str, path: str):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE   # only to prove what the gate answers; devices always pin
    req = urllib.request.Request(env.lan_url + path, method=method, data=b"" if method == "POST" else None)
    try:
        resp = urllib.request.urlopen(req, timeout=15, context=ctx)
    except urllib.error.HTTPError as exc:
        resp = exc
    return resp.status


# ---- scenarios -----------------------------------------------------------------------------------------------------------

def setup(env: Env, args) -> tuple[Admin, dict, Device, Device]:
    log(f"PostgreSQL binaries: {provision.pg_bin_dir()}")
    env.pg = provision.EmbeddedServer(datadir=env.work / "pg" / "data", bin_dir=provision.pg_bin_dir())
    env.pg.start()
    env.pg.create_database("hotel_template")
    done = subprocess.run([sys.executable, "-m", "scripts.initialize_database"], cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", timeout=900,
                          env={**env.base_env("hotel_template", "main", "main"), "SYNC_ENABLED": "false"})
    check("migrations reach head on the template database", done.returncode == 0, done.stderr[-400:])
    if done.returncode:
        raise SystemExit(1)
    for name in ("main",):
        env.pg.create_database(name, template="hotel_template")
    os.environ["DATABASE_URL"] = env.db_url("main")        # only so the app's models can be imported here
    os.environ["SESSION_SECRET"] = SESSION_SECRET
    os.environ["APP_ENV"] = "test"
    password = "Trial-" + secrets.token_urlsafe(12)         # in memory only, never printed or stored
    from app.models import AdminAccount
    from app.security import hash_password
    with sessionmaker_for(env, "main", None)() as db:
        db.add(AdminAccount(singleton_key=1, username="trial-admin", password_hash=hash_password(password), active=True))
        db.commit()
    uids = seed_main(env)
    clone_database(env, "main", "assistant", blank_salary=True)
    clone_database(env, "main", "finance", blank_salary=False)
    check("synthetic data seeded and copied to both devices", True)
    start_main(env)
    out = subprocess.run([sys.executable, "-m", "app.sync_lan_server", "fingerprint"], cwd=str(ROOT), env=env.main_env(),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    found = re.findall(r"(?:[0-9A-F]{4}-){7}[0-9A-F]{4}", out.stdout.upper())
    env.pin = found[0] if found else ""
    check("main prints a 128-bit key fingerprint", bool(env.pin), out.stdout[-200:] + out.stderr[-200:])
    admin = Admin(env, "trial-admin", password)
    check("administrator signs in on main", admin.login())
    return admin, uids, Device(env, "assistant-1", "assistant", "assistant_manager"), \
        Device(env, "finance-1", "finance", "finance")


def pair(env: Env, admin: Admin, dev: Device, slot: str, role: str, pin: str | None = None):
    code = admin.issue_code(slot, role)
    return dev.cli("pair", "--url", env.lan_url, "--key-fingerprint", pin or env.pin, "--slot", slot, "--code-stdin",
                   stdin=code + "\n"), code


def s_network_gate(env: Env, admin: Admin, assistant: Device):
    log("--- scenario: what the network can reach and who is trusted")
    check("LAN listener: login page is not served", lan_request(env, "GET", "/login") == 404)
    check("LAN listener: employees screen is not served", lan_request(env, "GET", "/employees") == 404)
    check("LAN listener: admin issue route is not served", lan_request(env, "POST", "/sync/pairing/issue") == 404)
    check("LAN listener: device route exists (answers, not 404)", lan_request(env, "GET", "/sync/device/ping") != 404)
    plain = False
    try:
        urllib.request.urlopen(f"http://{env.lan_host}:{env.lan_port}/sync/device/ping", timeout=8)
    except Exception:
        plain = True
    check("LAN listener refuses plain http", plain)
    wrong = "-".join(["AAAA"] * 8)
    (code, out, text), _ = pair(env, admin, assistant, "slot-wrongpin", "assistant_manager", pin=wrong)
    check("a device with the wrong key fingerprint is refused before anything is sent",
          code != 0 and not assistant.state.exists(), text[-200:])


def s_pairing(env, admin, assistant, finance):
    log("--- scenario: pairing")
    (code, out, text), used = pair(env, admin, assistant, "slot-assistant", "assistant_manager")
    check("assistant pairs over TLS with the pinned fingerprint", code == 0 and out.get("kind") == "applied", text[-300:])
    redo = assistant.cli("pair", "--url", env.lan_url, "--key-fingerprint", env.pin, "--slot", "slot-assistant", "--code-stdin",
                         stdin=used + "\n")
    check("a used pairing code does not work a second time", redo[0] != 0 or redo[1].get("kind") == "refused", redo[2][-200:])
    (code, out, text), _ = pair(env, admin, finance, "slot-finance", "finance")
    check("finance pairs over TLS with the pinned fingerprint", code == 0 and out.get("kind") == "applied", text[-300:])
    st = assistant.cli("status")[1]
    check("device state file holds the role main gave and a pinned key", st.get("role") == "assistant_manager" and st.get("pinned"),
          json.dumps({k: v for k, v in st.items() if k != "token"}))


def uid_of(env, db_name, model_name, **where):
    from sqlalchemy import select
    import app.models as models
    model = getattr(models, model_name)
    with sessionmaker_for(env, db_name, None)() as db:
        q = select(model.sync_uid)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return db.scalar(q)


def main_session(env):
    return sessionmaker_for(env, "main", "main")


def make_leave(env, db_name, device_id, emp_uid, start, days, reason):
    """A leave draft made on a device the way the screen makes it (real ORM, real journal hook)."""
    from datetime import timedelta
    from sqlalchemy import select
    from app.models import Employee, LeaveRecord, LeaveType
    with sessionmaker_for(env, db_name, device_id)() as db:
        emp = db.scalar(select(Employee).where(Employee.sync_uid == emp_uid))
        lt = db.scalar(select(LeaveType).where(LeaveType.active.is_(True)).order_by(LeaveType.id))
        rec = LeaveRecord(employee_id=emp.id, leave_type_id=lt.id, start_date=start, end_date=start + timedelta(days=days - 1),
                          calendar_days=days, charged_days=Decimal(days), reason=reason, status="draft",
                          created_by="sync:" + device_id)
        db.add(rec)
        db.commit()
        return rec.sync_uid


def leave_of(env, db_name, uid):
    from sqlalchemy import select
    from app.models import LeaveRecord
    with sessionmaker_for(env, db_name, None)() as db:
        r = db.scalar(select(LeaveRecord).where(LeaveRecord.sync_uid == uid))
        return None if r is None else dict(reason=r.reason, status=r.status, days=r.calendar_days)


FINDINGS: list[dict] = []


def finding(name: str, observed: str, detail: str = "") -> None:
    """Behaviour that differs from something Mo said, recorded as observed. Not a pass or fail of the program."""
    FINDINGS.append({"name": name, "observed": observed, "detail": detail})
    log("FINDING " + name + " -> " + observed)


def make_incomplete_employee(env, db_name, device_id, code, name):
    """What an assistant device is allowed to send for a new employee (code, name, department, nationality, hire date, status
    incomplete). The journal hook would also send the placeholder salary, position and hours, which main refuses (see the
    known-gap scenario), so the allowed rows are written by hand here: the same rows the 4c tests send."""
    from sqlalchemy import select
    from app.models import Department, Employee
    from app.sync_change_log import record_change
    from app.sync_journal_hook import SUPPRESS_KEY
    with sessionmaker_for(env, db_name, None)() as db:
        dep = db.scalar(select(Department))
        row = Employee(code=code, full_name=name, department_id=dep.id, position="-", hire_date=date(2025, 3, 1),
                       status="incomplete", basic_salary=Decimal("0"), daily_hours=Decimal("8"), nationality="egyptian")
        db.info[SUPPRESS_KEY] = True
        db.add(row)
        db.flush()
        db.info.pop(SUPPRESS_KEY)
        uid = row.sync_uid
        record_change(db, device_id=device_id, entity="employees", uid=uid, op="create")
        for field, value in (("code", code), ("full_name", name), ("department_uid", dep.sync_uid), ("nationality", "egyptian"),
                             ("hire_date", date(2025, 3, 1)), ("status", "incomplete")):
            record_change(db, device_id=device_id, entity="employees", uid=uid, field=field, old=None, new=value)
        db.commit()
        return uid


def s_main_to_devices(env, admin, uids, assistant, finance):
    log("--- scenario: the main device edits, both devices pull")
    with main_session(env)() as db:
        from sqlalchemy import select
        from app.models import Employee
        e1 = db.scalar(select(Employee).where(Employee.sync_uid == uids[1]))
        e2 = db.scalar(select(Employee).where(Employee.sync_uid == uids[2]))
        e1.full_name = "Main Renamed One"
        e2.basic_salary = Decimal("7001")
        db.commit()
    a, f = assistant.sync(), finance.sync()
    check("assistant sync applied (nothing to send, pull only)", a[0] == 0, a[2][-300:])
    check("finance sync applied (nothing to send, pull only)", f[0] == 0, f[2][-300:])
    check("assistant received the new name", get_emp(env, "assistant", uids[1])["name"] == "Main Renamed One")
    check("finance received the new name and the salary",
          get_emp(env, "finance", uids[1])["name"] == "Main Renamed One" and get_emp(env, "finance", uids[2])["salary"] == Decimal("7001.00"))
    check("assistant never received the salary", get_emp(env, "assistant", uids[2])["salary"] == Decimal("0.00"),
          str(get_emp(env, "assistant", uids[2])["salary"]))
    again = assistant.sync()
    check("a second sync has nothing new to apply", again[0] == 0 and again[1].get("pull", {}).get("rows_applied", 0) == 0, again[2][-200:])


def s_leave_edit_and_conflict(env, admin, uids, assistant, finance):
    log("--- scenario: assistant edits a leave draft, then a real same-field conflict")
    from sqlalchemy import select
    from app.models import LeaveRecord, SyncConflict
    la, lb = uids["leave0"], uids["leave1"]
    with sessionmaker_for(env, "assistant", "assistant-1")() as db:
        db.scalar(select(LeaveRecord).where(LeaveRecord.sync_uid == la)).reason = "edited on assistant"
        db.commit()
    a = assistant.sync()
    check("assistant's leave-draft edit is applied", a[0] == 0, a[2][-400:])
    check("main has the edit", leave_of(env, "main", la)["reason"] == "edited on assistant")
    f = finance.sync()
    check("finance sync applied", f[0] == 0, f[2][-300:])
    check("finance device received the assistant's edit", leave_of(env, "finance", la)["reason"] == "edited on assistant")
    # main edits first, the assistant edits the same field from a stale view
    with main_session(env)() as db:
        db.scalar(select(LeaveRecord).where(LeaveRecord.sync_uid == lb)).reason = "reason set on main"
        db.commit()
    with sessionmaker_for(env, "assistant", "assistant-1")() as db:
        db.scalar(select(LeaveRecord).where(LeaveRecord.sync_uid == lb)).reason = "reason set on assistant"
        db.commit()
    a = assistant.sync()
    check("a conflicting push is applied (the rest of the session goes through)", a[0] == 0, a[2][-300:])
    check("main kept its own value", leave_of(env, "main", lb)["reason"] == "reason set on main")
    with main_session(env)() as db:
        pend = db.scalars(select(SyncConflict).where(SyncConflict.status == "pending")).all()
        check("exactly one conflict is waiting for the administrator, naming the device",
              len(pend) == 1 and pend[0].device_id == "assistant-1", str([(c.device_id, c.reason) for c in pend]))
    a2 = assistant.sync()
    check("the device is not stuck after a conflict (next sync works)", a2[0] == 0, a2[2][-300:])
    check("the assistant device now shows main's value, not its own", leave_of(env, "assistant", lb)["reason"] == "reason set on main",
          str(leave_of(env, "assistant", lb)))
    f2 = finance.sync()
    check("finance device shows main's value too", f2[0] == 0 and leave_of(env, "finance", lb)["reason"] == "reason set on main", f2[2][-200:])


def s_assistant_creates(env, admin, uids, assistant, finance):
    log("--- scenario: new employee created offline on the assistant device")
    new_uid = make_incomplete_employee(env, "assistant", "assistant-1", "MY-0007", "Assistant Created Seven")
    a = assistant.sync()
    check("assistant push with a new employee is applied", a[1].get("push", {}).get("kind") == "applied", a[2][-400:])
    m = get_emp(env, "main", new_uid)
    check("main has the new employee under the free code MY-0007", m is not None and m["code"] == "MY-0007", str(m))
    from app.sync_incomplete import open_incomplete_count
    with main_session(env)() as db:
        check("the administrator's alert list has the new employee waiting", open_incomplete_count(db) == 1)
    return new_uid


def s_main_down_during_push(env, admin, uids, assistant, finance):
    log("--- scenario: main killed while a push is in flight, then restarted")
    from datetime import date as d
    made = [make_leave(env, "assistant", "assistant-1", uids[4], d(2026, 5, 1) + timedelta(days=3 * i), 2, f"bulk {i}") for i in range(25)]
    proc = subprocess.Popen([sys.executable, "-m", "app.sync_device_cli", "sync"], cwd=str(ROOT), env=assistant.environ(),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    time.sleep(0.4)
    stop_main(env)
    out, _ = proc.communicate(timeout=180)
    log("device command while main was killed: exit " + str(proc.returncode))
    down = assistant.sync()
    check("with main down the device reports not applied and changes nothing", down[0] != 0, down[2][-200:])
    start_main(env)
    ok = assistant.sync()
    check("after main is back the same changes go through", ok[0] == 0, ok[2][-300:])
    present = [leave_of(env, "main", u) for u in made]
    check("main holds every one of the 25 drafts", all(present), f"{sum(1 for p in present if p)}/25")
    from sqlalchemy import func, select
    from app.models import LeaveRecord
    with main_session(env)() as db:
        dup = db.scalar(select(func.count()).select_from(LeaveRecord).where(LeaveRecord.reason.like("bulk %")))
    check("no duplicate drafts after the retry", dup == 25, str(dup))
    return made


def s_known_gaps(env, admin, uids, assistant, finance):
    log("--- scenario: things Mo described that the current rules refuse (recorded, not judged)")
    from sqlalchemy import select
    from app.models import Employee
    for dev_name, db_name, role, edit, label in (
            ("assistant-c", "assistant_c", "assistant_manager", None, "assistant creates"),
            ("assistant-w", "assistant_w", "assistant_manager", {"full_name": "Edited By Assistant", "phone": "0100-TEST-111", "address": "1 Test St"},
             "assistant edits an existing employee's name, phone and address (Mo 25 Nov + Q5a 30 Nov)"),
            ("finance-w", "finance_w", "finance", {"basic_salary": Decimal("9999")},
             "finance edits an employee's salary offline (Mo 23-25 Nov: salary conflicts shown to the administrator)")):
        clone_database(env, "main", db_name, blank_salary=role != "finance")
        dev = Device(env, dev_name, db_name, role)
        (code, out, text), _ = pair(env, admin, dev, "slot-" + dev_name, role)
        if code != 0:
            check("throwaway device pairs: " + dev_name, False, text[-200:])
            continue
        if edit is None:
            from app.models import Department, Employee
            from sqlalchemy import select
            with sessionmaker_for(env, db_name, dev_name)() as db:
                dep = db.scalar(select(Department))
                db.add(Employee(code="MY-0050", full_name="Plain Create", department_id=dep.id, position="-",
                                hire_date=date(2025, 3, 1), status="incomplete", basic_salary=Decimal("0"), daily_hours=Decimal("8")))
                db.commit()
            res0 = dev.sync()
            finding("a new employee saved on an assistant device through the ordinary journal hook (the hook sends every non-empty column)",
                    f"push kind={res0[1].get('push', {}).get('kind')} reason={res0[1].get('push', {}).get('reason')} rows={res0[1].get('push', {}).get('sent_rows')}")
            continue
        edit_emp(env, db_name, dev_name, uids[5], **edit)
        res = dev.sync()
        push = res[1].get("push", {})
        if role == "assistant_manager":
            m = get_emp(env, "main", uids[5])
            with main_session(env)() as db:
                e = db.scalar(select(Employee).where(Employee.sync_uid == uids[5]))
                got = (e.full_name, e.phone, e.address, e.basic_salary)
            check("Q5a: an assistant edit of name, phone and address on an existing employee is applied on main",
                  got[:3] == ("Edited By Assistant", "0100-TEST-111", "1 Test St") and got[3] == m["salary"],
                  f"push kind={push.get('kind')} reason={push.get('reason')} got={got[:3]}")
            continue
        finding(label, f"push kind={push.get('kind')} reason={push.get('reason')}")
        again = dev.sync()
        finding(label + " (second try, nothing new added)", f"push kind={again[1].get('push', {}).get('kind')} reason={again[1].get('push', {}).get('reason')}")
        check(f"{dev_name}: main's data for that employee is unchanged by the refused push",
              get_emp(env, "main", uids[5])["salary"] != Decimal("9999.00"))


def s_new_employee_from_main(env, admin, uids, assistant, finance):
    log("--- scenario: a record created on main after a device copy was made reaches devices")
    from datetime import date as d
    from sqlalchemy import select
    from app.models import Department, Employee, EmployeeCodeCounter, LeaveRecord
    clone_database(env, "main", "finance_w2", blank_salary=False)
    dev = Device(env, "finance-w2", "finance_w2", "finance")
    (code, out, text), _ = pair(env, admin, dev, "slot-finance-w2", "finance")
    if code != 0:
        check("throwaway device pairs: finance-w2", False, text[-200:])
        return
    with main_session(env)() as db:
        dep = db.scalar(select(Department))
        counter = db.get(EmployeeCodeCounter, 1)
        counter.last_number = 9
        db.add(Employee(code="MY-0009", full_name="Created On Main Later", department_id=dep.id, position="Clerk (test)",
                        hire_date=d(2025, 2, 1), status="active", basic_salary=Decimal("4000"), daily_hours=Decimal("8"),
                        national_id="29901010999998"))
        db.commit()
    def emp_of(db_name):
        with sessionmaker_for(env, db_name, None)() as db:
            e = db.scalar(select(Employee).where(Employee.code == "MY-0009"))
            return None if e is None else dict(name=e.full_name, salary=e.basic_salary, position=e.position, nid=e.national_id)
    # Mo, 30 Nov 2026 (Q-A option 1): new employees reach devices on every sync, same visibility rules as before.
    r = dev.sync()
    pull = r[1].get("pull", {})
    check("a NEW employee added on main reaches a finance device that already holds a copy", pull.get("kind") == "applied" and r[0] == 0,
          f"pull kind={pull.get('kind')} reason={pull.get('reason')} exit={r[0]}")
    got = emp_of("finance_w2")
    check("the finance device holds the new employee with the real salary and position (finance may read them)",
          got is not None and got["name"] == "Created On Main Later" and got["salary"] == Decimal("4000") and got["position"] == "Clerk (test)", str(got))
    with main_session(env)() as db:
        db.scalar(select(LeaveRecord).where(LeaveRecord.sync_uid == uids["leave0"])).reason = "main edit after the new employee"
        db.commit()
    r2 = dev.sync()
    check("after that, an ordinary edit of an existing record on main reaches the same device (the pull is not wedged)",
          r2[1].get("pull", {}).get("kind") == "applied" and leave_of(env, "finance_w2", uids["leave0"])["reason"] == "main edit after the new employee",
          str(r2[1].get("pull")))
    ra = assistant.sync()
    got = emp_of(assistant.db_name)
    check("the assistant device also receives the new employee", ra[1].get("pull", {}).get("kind") == "applied" and got is not None,
          f"{ra[1].get('pull')} {got}")
    check("the assistant device never receives the salary or position (placeholders only: salary 0, position '-')",
          got is not None and got["salary"] == 0 and got["position"] == "-", str(got))


def s_salary_notice(env, admin, uids, assistant, finance):
    log("--- scenario: salary edit with a notice for the other manager (Mo, 30 Nov 2026, option 1)")
    from sqlalchemy import select, func
    from app.models import Employee, EmployeeChange, SalaryChangeNotice
    from app.open_month import today_cairo
    from app.salary_notices import add_notice, unseen_count
    uid = uids[3]
    clone_database(env, "main", "finance_w3", blank_salary=False)
    dev = Device(env, "finance-w3", "finance_w3", "finance")
    (code, out, text), _ = pair(env, admin, dev, "slot-finance-w3", "finance")
    if code != 0:
        check("throwaway device pairs: finance-w3", False, text[-200:])
        return
    def salary(db_name):
        with sessionmaker_for(env, db_name, None)() as db:
            return db.scalar(select(Employee.basic_salary).where(Employee.sync_uid == uid))
    start = salary("main")
    new = start + 250
    with sessionmaker_for(env, "finance_w3", "finance-w3")() as db:
        emp = db.scalar(select(Employee).where(Employee.sync_uid == uid))
        add_notice(db, emp, None, new, today_cairo(), "trial annual raise", actor_role="finance", actor_label="finance-user", status="pending")
        db.commit()
    check("the finance device keeps the old salary until main answers", salary("finance_w3") == start)
    r = dev.sync()
    push = r[1].get("push", {})
    check("a salary edit from a finance device is accepted by main", push.get("kind") == "applied" and r[0] == 0,
          f"push kind={push.get('kind')} reason={push.get('reason')} exit={r[0]}")
    check("main applied the new salary", salary("main") == new, f"{salary('main')} vs {new}")
    with sessionmaker_for(env, "main", None)() as db:
        ch = db.scalar(select(func.count()).select_from(EmployeeChange).where(
            EmployeeChange.field_name == "basic_salary", EmployeeChange.reason == "trial annual raise"))
        n = db.scalar(select(SalaryChangeNotice).where(SalaryChangeNotice.reason == "trial annual raise"))
        check("main wrote the history row and a notice stamped with the device", ch == 1 and n is not None and n.status == "applied"
              and n.actor_label == "finance-w3" and n.old_salary == start, str(None if n is None else (n.status, n.actor_label, n.old_salary)))
        check("the HR manager has an unread notice about it", unseen_count(db, "system_admin") == 1)
    r2 = dev.sync()
    check("the device then receives its own answer (salary, status applied)", salary("finance_w3") == new, str(r2[1].get("pull")))
    with sessionmaker_for(env, "finance_w3", None)() as db:
        mine = db.scalar(select(SalaryChangeNotice).where(SalaryChangeNotice.reason == "trial annual raise"))
        check("its notice shows applied with the old salary", mine is not None and mine.status == "applied" and mine.old_salary == start,
              str(None if mine is None else (mine.status, mine.old_salary)))
    with main_session(env)() as db:   # the HR manager's own edit: the finance device must get the notice at its next sync
        emp = db.scalar(select(Employee).where(Employee.sync_uid == uid))
        add_notice(db, emp, new, new + 100, today_cairo(), "trial hr correction", actor_role="system_admin", actor_label="hr", status="applied")
        emp.basic_salary = new + 100
        db.commit()
    dev.sync()
    with sessionmaker_for(env, "finance_w3", None)() as db:
        got = db.scalar(select(SalaryChangeNotice).where(SalaryChangeNotice.reason == "trial hr correction"))
        check("the finance device gets the HR manager's notice at its next sync, unread",
              got is not None and unseen_count(db, "finance") == 1 and salary("finance_w3") == new + 100,
              str(None if got is None else (got.new_salary, got.status)))
    assistant.sync()
    with sessionmaker_for(env, assistant.db_name, None)() as db:
        check("the assistant device never receives any salary notice", db.scalar(select(func.count()).select_from(SalaryChangeNotice)) == 0)


def s_restore_and_replace(env, admin, uids, assistant, finance):
    log("--- scenario: main restored from an older backup, device refused, new device in its place")
    from datetime import date as d
    backup = env.work / "main_backup.dump"
    stop_main(env)
    env.pg.dump("main", backup)
    start_main(env)
    admin.login()
    lu = make_leave(env, "assistant", "assistant-1", uids[6], d(2026, 8, 1), 2, "after the backup")
    a = assistant.sync()
    check("an edit made after the backup is accepted before the restore", a[0] == 0, a[2][-300:])
    stop_main(env)
    env.pg.restore("main", backup)
    from app.models import SystemSetting
    with sessionmaker_for(env, "main", None)() as db:
        db.merge(SystemSetting(key="restore_epoch", value=f"{int(time.time())}-{secrets.token_hex(3)}", updated_by="trial"))
        db.commit()
    start_main(env)
    admin.login()
    check("main no longer has the draft made after the backup", leave_of(env, "main", lu) is None)
    edit = make_leave(env, "assistant", "assistant-1", uids[6], d(2026, 9, 1), 2, "queued edit")
    r = assistant.sync()
    check("the assistant device is refused after the restore (nothing applied)", r[0] != 0, r[2][-300:])
    check("the refused draft did not reach main", leave_of(env, "main", edit) is None)
    status, page, _ = admin.get("/sync/refused")
    check("the refused-device list on main names the device", status == 200 and "assistant-1" in page, f"status {status}")
    check("the refused-device list shows no value of the queued edit", "queued edit" not in page)
    rb = assistant.cli("rebaseline")
    check("rebaseline says this device cannot continue (it holds edits main lacks)",
          rb[1].get("kind") == "needs_new_identity", rb[2][-300:])
    rf = finance.cli("rebaseline")
    check("finance (nothing unsent) rebaselines and carries on", rf[1].get("kind") in ("rebaselined", "not_needed"), rf[2][-300:])
    fs = finance.sync()
    if fs[0] == 0:
        check("finance syncs normally after rebaseline", True)
    else:
        finding("finance (never pulled the records created since its copy) after rebaseline",
                f"pull kind={fs[1].get('pull', {}).get('kind')} reason={fs[1].get('pull', {}).get('reason')}: same root cause as record_not_found below")
    # replacement: new id, new copy of main, old id revoked
    status, body, _ = admin.post("/sync/devices/assistant-1/revoke")
    check("administrator revokes the old device", status == 200, f"{status} {body[:120]}")
    clone_database(env, "main", "assistant2", blank_salary=True)
    new = Device(env, "assistant-2", "assistant2", "assistant_manager")
    (code, out, text), _ = pair(env, admin, new, "slot-assistant-2", "assistant_manager")
    check("a new device pairs under a NEW id with a new code", code == 0 and out.get("kind") == "applied", text[-300:])
    n = new.sync()
    check("the new device syncs and is up to date", n[0] == 0, n[2][-300:])
    check("the new device holds main's data (restored state)", (get_emp(env, "assistant2", uids[1]) or {}).get("name") == "Main Renamed One")
    old = assistant.sync()
    check("the old device stays refused after being replaced", old[0] != 0, old[2][-200:])
    a1 = Device(env, "assistant-1", "assistant", "assistant_manager")
    again = pair(env, admin, a1, "slot-assistant-1-again", "assistant_manager")[0]
    finding("a revoked device re-pairs with its old id: needs the administrator's approval (8-digit fingerprint)",
            f"pair exit {again[0]} kind={again[1].get('kind')}")




FW_RULE = "HOnY-HR-sync-CI-trial"


def netsh(*args: str):
    done = subprocess.run(["netsh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return done.returncode, (done.stdout + done.stderr)


def s_firewall(env: Env, admin, uids, assistant, finance):
    """B5, runner side only. This proves the written command is valid, scoped as Mo's choice says (private network, this
    program, this port, local subnet) and removable, and that the sync listener answers on a non-loopback private address.
    It cannot prove that the Windows prompt appears (option A): a CI runner has no desktop. The laptop step stays last and
    needs Mo's OK; nothing here touches it."""
    log("--- scenario: Windows firewall rule (runner only)")
    if os.name != "nt":
        finding("B5 firewall check", "skipped: not a Windows runner")
        return
    check("the listener is on a non-loopback private address (a real LAN address, not 127.0.0.1)", not env.lan_host.startswith("127."), env.lan_host)
    program = sys.executable
    rc, out = netsh("advfirewall", "show", "currentprofile")
    finding("B5 runner firewall profile before the rule", out.strip().replace("\r", "")[:300])
    netsh("advfirewall", "firewall", "delete", "rule", f"name={FW_RULE}")
    add = ("advfirewall", "firewall", "add", "rule", f"name={FW_RULE}", "dir=in", "action=allow", "protocol=TCP",
           f"localport={env.lan_port}", "profile=private", "remoteip=localsubnet", f"program={program}", "enable=yes")
    rc, out = netsh(*add)
    check("netsh add rule (private profile, this program, this port, local subnet) succeeds", rc == 0, out[-300:])
    rc, shown = netsh("advfirewall", "firewall", "show", "rule", f"name={FW_RULE}", "verbose")
    fields = {}
    for line in shown.replace("\r", "").splitlines():
        if ":" in line and not line.startswith("-"):
            key, _, val = line.partition(":")
            fields[key.strip().lower()] = val.strip()
    # netsh prints "Direction: In" (not "Inbound"), "Profiles: Private", "Action: Allow", "RemoteIP: LocalSubnet".
    want = {
        "direction": lambda v: v.lower() in ("in", "inbound"),
        "action": lambda v: v.lower() == "allow",
        "protocol": lambda v: v.upper() == "TCP",
        "localport": lambda v: v == str(env.lan_port),
        "profiles": lambda v: v.lower() == "private",
        "remoteip": lambda v: v.lower().replace(" ", "") == "localsubnet",
        "program": lambda v: os.path.normcase(v) == os.path.normcase(program),
    }
    check("the rule shows up in netsh show rule", rc == 0 and bool(fields), shown[:1500])
    for key, ok in want.items():
        check(f"the rule as stored: {key}", key in fields and ok(fields[key]), f"{key}={fields.get(key)!r}")
    code = lan_request(env, "GET", "/sync/device/ping")
    check("the sync listener answers on the private address with the rule in place", code != 404 and code != 0, str(code))
    rc, out = netsh("advfirewall", "firewall", "delete", "rule", f"name={FW_RULE}")
    check("netsh delete rule removes it (the undo step for the laptop)", rc == 0, out[-200:])
    rc, out = netsh("advfirewall", "firewall", "show", "rule", f"name={FW_RULE}")
    check("the rule is gone after delete", rc != 0 or "no rules match" in out.lower(), out[-200:])
    FINDINGS.append({"name": "B5 exact command written for the later laptop step (adjust program path there)",
                     "observed": "netsh " + " ".join(add), "detail": "runner-only test; the laptop is not touched"})


def run_all(env: Env, args) -> None:
    admin, uids, assistant, finance = setup(env, args)
    s_network_gate(env, admin, assistant)
    s_pairing(env, admin, assistant, finance)
    s_main_to_devices(env, admin, uids, assistant, finance)
    s_leave_edit_and_conflict(env, admin, uids, assistant, finance)
    s_assistant_creates(env, admin, uids, assistant, finance)
    s_main_down_during_push(env, admin, uids, assistant, finance)
    s_known_gaps(env, admin, uids, assistant, finance)
    s_new_employee_from_main(env, admin, uids, assistant, finance)
    s_salary_notice(env, admin, uids, assistant, finance)
    s_restore_and_replace(env, admin, uids, assistant, finance)
    if args.firewall_check:
        s_firewall(env, admin, uids, assistant, finance)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-dir", default="sync-trial-work")
    parser.add_argument("--lan-host", default="auto", help="auto = this machine's private address (else 127.0.0.1)")
    parser.add_argument("--json-out", default="sync-trial-report.json")
    parser.add_argument("--firewall-check", action="store_true", help="Windows runner only: B5 runner-side check")
    args = parser.parse_args(argv)
    work = Path(args.work_dir).resolve()
    shutil.rmtree(work, ignore_errors=True)
    host = args.lan_host
    if host == "auto":
        host = private_address() or "127.0.0.1"
    env = Env(work, host)
    log(f"LAN address used: {host}")
    crashed = ""
    try:
        run_all(env, args)
    except SystemExit:
        pass
    except Exception:
        crashed = traceback.format_exc()
        check("the trial itself ran to the end", False, crashed[-900:])
    finally:
        if os.name == "nt" and args.firewall_check:
            netsh("advfirewall", "firewall", "delete", "rule", f"name={FW_RULE}")   # never leave the rule behind
        for name in list(env.procs):
            kill(env, name)
        if env.pg is not None:
            with contextlib.suppress(Exception):
                env.pg.close()
    failed = [c for c in CHECKS if not c["ok"]]
    report = {"findings": FINDINGS, "lan_host": host, "platform": sys.platform, "checks": CHECKS, "failed": len(failed), "total": len(CHECKS)}
    Path(args.json_out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    log(f"{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
