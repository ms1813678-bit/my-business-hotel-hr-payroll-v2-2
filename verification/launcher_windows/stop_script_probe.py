"""Windows runner check for scripts/windows/stop.ps1 (synthetic, no application, no data, no database).

Writer proposal, NOT YET RUN on Windows (written on Linux; the first run is the first test).
Builds a fake install in a folder whose name has spaces and square brackets, plus a sibling install in a folder
whose name starts the same (".../app2" next to ".../app"). Each has its own venv; a pythonw.exe from that venv
runs a sleeping stand-in with "app.launcher" on its command line, and each has an app-mode browser window with its
own profile folder. Running the real stop.ps1 of the first install must: end its own stand-in launcher and its own
window; leave the sibling's launcher and window alive. Then the sibling is cleaned up by this script.
Cannot show: how it looks to a person, antivirus, a real application shutdown.
"""
from __future__ import annotations

import http.server
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from app import app_window  # noqa: E402

failed = []


def core(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + (f" | {detail}" if detail else ""), flush=True)
    if not ok:
        failed.append(label)


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"<html><title>probe</title><body>ok</body></html>")

    def log_message(self, *a):
        pass


def ps_json(command):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=90)
    out = r.stdout.strip()
    if not out:
        return []
    data = json.loads(out)
    return data if isinstance(data, list) else [data]


def alive(pid):
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'Y' }} else {{ 'N' }}"],
                       capture_output=True, text=True, timeout=60)
    return r.stdout.strip() == "Y"


def make_install(base: Path, name: str, with_script: bool) -> Path:
    root = base / name
    root.mkdir(parents=True)
    r = subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], capture_output=True, text=True)
    core(f"{name}: venv created", r.returncode == 0, r.stderr[-200:])
    if with_script:
        (root / "scripts" / "windows").mkdir(parents=True)
        shutil.copy(REPO / "scripts" / "windows" / "stop.ps1", root / "scripts" / "windows" / "stop.ps1")
    return root


def start_launcher(root: Path):
    pyw = root / ".venv" / "Scripts" / "pythonw.exe"
    return subprocess.Popen([str(pyw), "-c", "import time; time.sleep(600)", "app.launcher"], close_fds=True)


def window_pids(root: Path):
    profile = str(root / app_window.PROFILE_DIR)
    cmd = ("Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'msedge.exe' -or $_.Name -eq 'chrome.exe') -and $_.CommandLine -and "
           "$_.CommandLine.IndexOf('--user-data-dir=' + '" + profile.replace("'", "''") + "', [System.StringComparison]::OrdinalIgnoreCase) -ge 0 } | "
           "Select-Object -ExpandProperty ProcessId | ConvertTo-Json")
    return ps_json(cmd)


srv = http.server.HTTPServer(("127.0.0.1", 8766), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:8766"
base = Path(tempfile.mkdtemp(prefix="hony stop [probe] "))
mine = make_install(base, "app", True)
sibling = make_install(base, "app2", False)
core("a browser is found", app_window.find_browser() is not None)

my_launcher = start_launcher(mine)
sib_launcher = start_launcher(sibling)
core("own window opened", app_window.open_window(url, install_root=mine))
core("sibling window opened", app_window.open_window(url, install_root=sibling))
time.sleep(8)
my_wins = window_pids(mine)
sib_wins = window_pids(sibling)
core("own window process found by its profile folder", bool(my_wins), str(my_wins))
core("sibling window process found by its profile folder", bool(sib_wins), str(sib_wins))
core("both stand-in launchers running", my_launcher.poll() is None and sib_launcher.poll() is None)

run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                      str(mine / "scripts" / "windows" / "stop.ps1"), "-WaitSeconds", "10"],
                     capture_output=True, text=True, timeout=120)
core("stop.ps1 exited 0", run.returncode == 0, f"rc={run.returncode} {run.stderr.strip()[:300]}")
time.sleep(3)
core("own launcher ended", my_launcher.poll() is not None)
core("own window ended", not any(alive(p) for p in my_wins), str(my_wins))
core("sibling launcher (app2) still running", sib_launcher.poll() is None)
core("sibling window (app2) still running", all(alive(p) for p in sib_wins), str(sib_wins))

for p in (my_launcher, sib_launcher):
    if p.poll() is None:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
for pid in my_wins + sib_wins + window_pids(mine) + window_pids(sibling):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
print("FAILED: " + ", ".join(failed) if failed else "ALL PASS")
sys.exit(1 if failed else 0)
