"""Open the program in its own window (no tabs, no address bar), not in a normal browser tab.

Uses the Microsoft Edge (built into Windows 10/11) or Google Chrome "app mode" (``--app=URL``).
That gives its own taskbar entry and window, with a separate profile folder under ``var`` so it
never touches the user's normal browser profile or tabs. No new dependency and no download.
If neither browser is found, the caller falls back to the default browser.

Only 127.0.0.1 URLs are opened. Nothing here reads or writes application data.
"""
from __future__ import annotations

import os
import re
import subprocess
from urllib.parse import urlparse

PROFILE_DIR = os.path.join("var", "window-profile")
_RELATIVE = (
    os.path.join("Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join("Google", "Chrome", "Application", "chrome.exe"),
)


def candidate_paths(environ=None) -> list[str]:
    env = os.environ if environ is None else environ
    roots = [env.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    return [os.path.join(r, rel) for rel in _RELATIVE for r in roots if r]


def find_browser(environ=None, exists=os.path.isfile) -> str | None:
    for path in candidate_paths(environ):
        if exists(path):
            return path
    return None


_LOCAL_URL = re.compile(r"^http://(127\.0\.0\.1|localhost):\d{1,5}(/[A-Za-z0-9._~/-]*)?$", re.ASCII)


def is_local_url(url: str) -> bool:
    """Strict: plain http, loopback host, a port, and a plain path. Anything odd is refused."""
    try:
        if not isinstance(url, str) or _LOCAL_URL.fullmatch(url) is None:
            return False
        p = urlparse(url)
        return p.hostname in ("127.0.0.1", "localhost") and p.port is not None and p.username is None
    except ValueError:
        return False


def build_command(browser: str, url: str, profile_dir: str) -> list[str]:
    return [browser, f"--app={url}", f"--user-data-dir={profile_dir}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1366,850"]


def start_window(url: str, *, install_root=None, environ=None, exists=os.path.isfile,
                 popen=subprocess.Popen):
    """Start the app window and return its process, or None (caller uses the default browser)."""
    if not is_local_url(url):
        return None
    browser = find_browser(environ, exists)
    if browser is None:
        return None
    root = os.fspath(install_root) if install_root is not None else os.getcwd()
    try:
        return popen(build_command(browser, url, os.path.join(root, PROFILE_DIR)), close_fds=True)
    except OSError:
        return None


def open_window(url: str, **kwargs) -> bool:
    """Return True if an app window was started; False means the caller should use the default browser."""
    return start_window(url, **kwargs) is not None
