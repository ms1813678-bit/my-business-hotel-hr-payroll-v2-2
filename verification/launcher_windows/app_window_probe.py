"""Windows runner check that app/app_window.py opens a real Edge/Chrome app-mode window.

Synthetic: serves a tiny local page on 127.0.0.1:8765 (not the application, no data, no database).
Checks: a browser is found, closing the window with the X button (CloseMainWindow) makes launcher.watch_window stop the synthetic server, a process starts with --app=<url> and our own profile folder, the profile
folder appears, and the process is ended again. Not testable here: how the window looks or whether a
person sees it (runner has no interactive desktop view).
"""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from app import app_window, launcher  # noqa: E402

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


url = "http://127.0.0.1:8765"
srv = http.server.HTTPServer(("127.0.0.1", 8765), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
root = Path(tempfile.mkdtemp(prefix="hony-window-"))
browser = app_window.find_browser()
core("Edge or Chrome found at a known path", browser is not None, str(browser))
if browser:
    started = []
    real = subprocess.Popen

    def spy(cmd, **kw):
        p = real(cmd, **kw)
        started.append(p)
        return p

    core("open_window reports started", app_window.open_window(url, install_root=root, popen=spy))
    profile = root / app_window.PROFILE_DIR
    ok = False
    for _ in range(30):
        if profile.exists():
            ok = True
            break
        time.sleep(1)
    core("own profile folder created under install root", ok, str(profile))
    ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                         "Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'msedge.exe' -or $_.Name -eq 'chrome.exe') -and $_.CommandLine -like '*--app=" + url +
                         "*' } | Select-Object -ExpandProperty ProcessId | ConvertTo-Json"],
                        capture_output=True, text=True, timeout=60)
    parsed = json.loads(ps.stdout) if ps.stdout.strip() else []
    pids = parsed if isinstance(parsed, list) else [parsed]
    core("a browser process with --app=url is running", bool(pids), f"pids={pids}")
    # Close the window the way a user does (the X button = WM_CLOSE to the main window, via CloseMainWindow),
    # not by killing the process. watch_window (the launcher's close-stops-program rule) must then fire
    # and stop the synthetic server. This also catches a browser that keeps running in the background
    # after its last window closes (the process would never exit and the stop would never fire).
    proc = started[0] if started else None
    stopped = threading.Event()
    if proc is not None:
        core("window process stays alive after start (not a hand-off exit)", proc.poll() is None,
             f"exit={proc.poll()}")
        threading.Thread(target=launcher.watch_window,
                         args=(proc, lambda: (stopped.set(), srv.shutdown(), srv.server_close())),
                         daemon=True).start()
        time.sleep(launcher.MIN_WINDOW_SECONDS + 1)
        core("no stop fired before the window was closed", not stopped.is_set())
        core("window process still alive right before the close", proc.poll() is None, f"exit={proc.poll()}")
        closer = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "$p = Get-Process -Id " + str(proc.pid) + " -ErrorAction Stop; "
             "for ($i = 0; $i -lt 30 -and $p.MainWindowHandle -eq 0; $i++) { Start-Sleep 1; $p.Refresh() }; "
             "if ($p.MainWindowHandle -eq 0) { 'NOHANDLE'; exit 3 }; "
             "if ($p.CloseMainWindow()) { 'CLOSED' } else { 'REFUSED'; exit 4 }"],
            capture_output=True, text=True, timeout=90)
        core("X-button close was delivered to the app window", closer.returncode == 0,
             f"rc={closer.returncode} {closer.stdout.strip()} {closer.stderr.strip()[:200]}")
        fired = stopped.wait(30)
        core("closing the window triggered the stop", fired,
             "" if fired else f"window process alive={proc.poll() is None} (alive means it kept running after the window closed)")
        core("window process ended after the close", proc.poll() is not None, f"exit={proc.poll()}")
        time.sleep(1)
        import socket
        with socket.socket() as sk:
            sk.settimeout(1)
            core("synthetic server is down after window close", sk.connect_ex(("127.0.0.1", 8765)) != 0)
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
print("FAILED: " + ", ".join(failed) if failed else "ALL PASS")
sys.exit(1 if failed else 0)
